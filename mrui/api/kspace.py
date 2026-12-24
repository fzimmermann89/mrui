import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Timer, current_thread

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from mr2.data import KData
from starlette.background import BackgroundTask

from mrui.api.common import batch_indices_for, require_input, require_job
from mrui.deps import get_settings
from mrui.models import Job
from mrui.reconstruction.input import load_kdata, trajectory
from mrui.settings import Settings

router = APIRouter()

# Hold this lock through rendering so only one measurement is in use at a time.
_kspace_lock = Lock()
_cached_input: tuple[Path, KData, Timer] | None = None
_CACHE_BYTES = 256 * 1024**2
_CACHE_SECONDS = 60


def _expire_input() -> None:
    global _cached_input
    with _kspace_lock:
        if _cached_input and _cached_input[2] is current_thread():
            _cached_input = None


def _load_kdata(job: Job, settings: Settings) -> KData:
    """Load an immutable job input under _kspace_lock."""
    global _cached_input
    path = require_input(job, settings, job.input_filename)
    if _cached_input:
        if _cached_input[0] == path:
            return _cached_input[1]
        _cached_input[2].cancel()
        _cached_input = None

    try:
        calculator = trajectory(
            path, job.encoding.trajectory, job.params.pulseq_filename
        )
        raw = load_kdata(path, calculator)
    except Exception as exc:
        raise HTTPException(422, "Cannot read input data or trajectory") from exc

    tensors = (raw.data, raw.traj.kz, raw.traj.ky, raw.traj.kx)
    if sum(t.untyped_storage().nbytes() for t in tensors) <= _CACHE_BYTES:
        timer = Timer(_CACHE_SECONDS, _expire_input)
        timer.daemon = True
        _cached_input = (path, raw, timer)
        timer.start()
    return raw


@router.get(
    "/jobs/{job_id}/kspace.mr2",
    response_class=FileResponse,
    operation_id="download_kspace",
)
def download_kspace(
    job_id: str, settings: Settings = Depends(get_settings)
) -> FileResponse:
    """Download the imaging samples and resolved trajectory before preprocessing."""
    job = require_job(job_id, settings)
    filename = f"{Path(job.input_filename).stem}.mr2"
    if job.encoding.trajectory == "mr2":
        return FileResponse(
            require_input(job, settings, job.input_filename), filename=filename
        )
    directory = TemporaryDirectory(prefix="mrui-kspace-")
    path = Path(directory.name) / "kspace.mr2"
    try:
        with _kspace_lock:
            raw = _load_kdata(job, settings)
            # KData.traj holds the coordinates. The calculator cannot be serialized.
            replace(raw, header=replace(raw.header, trajectory=None)).save_as_mr2(path)
        return FileResponse(
            path,
            filename=filename,
            media_type="application/octet-stream",
            background=BackgroundTask(directory.cleanup),
        )
    except Exception:
        directory.cleanup()
        raise


def _grid_axes(
    raw: KData, indices: tuple[int, ...]
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Locate Cartesian lines by (kz, ky), independent of MRtwo's packing."""
    traj = raw.traj
    if (
        traj.kz.shape[-1] != 1
        or traj.ky.shape[-1] != 1
        or traj.kx.shape[-3:-1] != (1, 1)
    ):
        return None

    matrix = raw.header.encoding_matrix
    axes = []
    for coord, size in ((traj.kz, matrix.z), (traj.ky, matrix.y), (traj.kx, matrix.x)):
        values = coord.expand(*raw.data.shape[:-3], -1, -1, -1)[indices].numpy()
        rounded = np.rint(values)
        if not np.all(np.abs(values - rounded) <= traj.grid_detection_tolerance):
            return None
        positions = rounded.astype(np.int64) + size // 2
        if positions.min() < 0 or positions.max() >= size:
            return None
        axes.append(positions)
    z, y, x = axes
    z, y = np.broadcast_arrays(z[..., 0], y[..., 0])
    x = x.ravel()
    if (
        z.shape != raw.data.shape[-3:-1]
        or x.size != raw.data.shape[-1]
        or np.unique(x).size != x.size
        or np.unique(z * matrix.y + y).size != z.size
    ):
        return None
    return z, y, x


def _encode_samples(
    magnitude: np.ndarray, plane: np.ndarray, peak: float
) -> list[np.ndarray]:
    """Map -80..0 dB relative to the plane peak and -pi..pi to grayscale."""
    if peak > 0:
        magnitude /= peak
    log_magnitude = 1 + np.log10(np.maximum(magnitude, 1e-4)) / 4
    phase = (np.angle(plane) / np.pi + 1) / 2
    return [log_magnitude, phase]


@router.get(
    "/jobs/{job_id}/kspace",
    response_class=Response,
    operation_id="get_job_kspace",
)
def get_job_kspace(
    job_id: str,
    coil: int = 0,
    partition: int | None = None,
    batch: str | None = None,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Return one input plane as consecutive log magnitude, phase and optional mask arrays."""
    job = require_job(job_id, settings)
    with _kspace_lock:
        raw = _load_kdata(job, settings)
        *batches, coils, partitions, rows, columns = raw.data.shape
        indices = (*batch_indices_for(batch, tuple(batches)), coil)
        if not 0 <= coil < coils:
            raise HTTPException(400, "Coil out of range")
        axes = _grid_axes(raw, indices)
        if axes is not None:
            partitions, rows, columns = raw.header.encoding_matrix.zyx
        if partition is None:
            partition = partitions // 2 if axes is not None else 0
        if not 0 <= partition < partitions:
            raise HTTPException(400, "Partition out of range")

        data = raw.data[indices].numpy()
        if axes is None:
            samples = data[partition]
            y, x = np.arange(rows), np.arange(columns)
        else:
            z, y, x = axes
            selected = z == partition
            samples, y = data[selected], y[selected]
        samples = np.where(np.isfinite(samples), samples, 0)

        dy, dx = (rows + 1023) // 1024, (columns + 1023) // 1024
        display = ((rows + dy - 1) // dy, (columns + dx - 1) // dx)
        bins = np.ix_(y // dy, x // dx)
        # Keep the strongest acquired sample and its phase in each block.
        # Taking every nth point could miss all lines of an accelerated scan.
        amplitudes = np.abs(samples)
        magnitude = np.full(display, -1, dtype=amplitudes.dtype)
        plane = np.zeros(display, dtype=samples.dtype)
        if dy == dx == 1:
            magnitude[bins] = amplitudes
            plane[bins] = samples
        else:
            np.maximum.at(magnitude, bins, amplitudes)
            i, j = np.nonzero(amplitudes == magnitude[bins])
            plane[y[i] // dy, x[j] // dx] = samples[i, j]
        acquired = magnitude >= 0
        metadata = {
            "shape": [*batches, coils, partitions, rows, columns],
            "display": display,
            "indices": (*indices, partition),
            "cartesian": axes is not None,
            "stride": [dy, dx],
            "origin": [0, 0],
            "mask": not acquired.all(),
        }
        pixels = _encode_samples(magnitude, plane, magnitude.max())
        if metadata["mask"]:
            pixels.append(acquired)
        return Response(
            np.rint(np.stack(pixels) * 255).astype(np.uint8).tobytes(),
            media_type="application/octet-stream",
            headers={"X-Kspace": json.dumps(metadata)},
        )


@router.get(
    "/jobs/{job_id}/trajectory",
    response_class=Response,
    operation_id="get_job_trajectory",
)
def get_job_trajectory(
    job_id: str,
    partition: int = 0,
    batch: str | None = None,
    coil: int | None = None,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Return interleaved little-endian float32 kx, ky pairs in readout order.

    X-Trajectory gives display [readouts, samples per readout], original readouts,
    subsampled and projection (varying kz). With coil, it includes the input shape
    and selected batch, coil and partition indices. Two uint8 arrays follow the
    pairs in the same order: magnitude (-80..0 dB relative to the full selected
    plane peak), then phase (-pi..pi).
    """
    with _kspace_lock:
        raw = _load_kdata(require_job(job_id, settings), settings)
        *batches, coils, partitions, rows, columns = raw.data.shape
        indices = batch_indices_for(batch, tuple(batches))
        if not 0 <= partition < partitions:
            raise HTTPException(400, "Partition out of range")

        if coil is not None and not 0 <= coil < coils:
            raise HTTPException(400, "Coil out of range")

        kx, ky, kz = (
            axis.expand(raw.data.shape)[*indices, coil or 0, partition].numpy()
            for axis in (raw.traj.kx, raw.traj.ky, raw.traj.kz)
        )
        projection = bool(kz.min() != kz.max())
        # Keep every readout where possible. A fixed row stride can alias
        # interleaved spokes, so sample without replacement on very large planes.
        limit = 262144
        count = min(rows, limit // min(columns, 8))
        samples = min(columns, limit // count)
        readouts = (
            np.sort(np.random.default_rng(0).choice(rows, count, replace=False))
            if count < rows
            else np.arange(rows)
        )
        positions = np.linspace(0, columns - 1, samples, dtype=int)
        selection = np.ix_(readouts, positions)
        points = np.stack((kx[selection], ky[selection]), axis=-1)
        metadata = {
            "display": [count, samples],
            "projection": projection,
            "readouts": rows,
            "subsampled": samples < columns or count < rows,
        }
        body = points.astype("<f4", copy=False).tobytes()
        if coil is not None:
            selected = (*indices, coil, partition)
            plane = raw.data[selected].numpy()
            # Bound temporary magnitudes even for large, non-contiguous planes.
            peak = 0.0
            for block in np.nditer(
                plane, flags=["external_loop", "buffered"], buffersize=limit
            ):
                amplitudes = np.abs(block)
                peak = max(
                    peak, amplitudes.max(where=np.isfinite(amplitudes), initial=0)
                )
            values = plane[selection]
            values[~np.isfinite(values)] = 0
            pixels = _encode_samples(np.abs(values), values, peak)
            body += np.rint(np.stack(pixels) * 255).astype(np.uint8).tobytes()
            metadata.update(shape=list(raw.data.shape), indices=selected)
        return Response(
            body,
            media_type="application/octet-stream",
            headers={"X-Trajectory": json.dumps(metadata)},
        )
