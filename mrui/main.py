import json
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Timer, current_thread
from typing import Annotated, Literal

import h5py
import numpy as np
import torch
from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from huey import SqliteHuey
from mr2.data import IData, KData
from pydantic import BaseModel, ValidationError
from starlette.background import BackgroundTask
from starlette.middleware.gzip import GZipMiddleware

from mrui.algorithms import ALGORITHMS, params_adapter
from mrui.algorithms.base import (
    DensityCompensationParams,
    DownloadFormat,
    read_encoding,
    trajectory,
)
from mrui.deps import get_huey, get_settings
from mrui.job_status import WAITING, JobStatus
from mrui.jobs import run_reconstruction_job_task
from mrui.models import (
    AlgorithmInfo,
    AlgorithmsResponse,
    CreateJobResponse,
    Job,
    JobsListResponse,
    ParameterField,
)
from mrui.script import reconstruction_script
from mrui.settings import Settings
from mrui.storage import (
    delete_job,
    ensure_io_directories,
    existing_input,
    list_jobs_from_disk,
    load_job,
    locked_job,
    save_job,
    valid_path_component,
    worker_active,
)


class HealthResponse(BaseModel):
    status: str


api_router = APIRouter(prefix="/api")


def _annotate_availability(job: Job, settings: Settings) -> Job:
    """Annotate a job with input/result file availability flags."""
    inputs_dir = Path(settings.inputs_dir)
    results_dir = Path(settings.results_dir)
    input_path = existing_input(inputs_dir, job.id, job.input_filename)
    result_path = results_dir / f"{job.id}.h5"
    return job.model_copy(
        update={
            "input_available": input_path is not None,
            "result_available": job.status == JobStatus.FINISHED
            and result_path.exists(),
        }
    )


def _resolve_batch_indices(batch: str | None, batch_dims: tuple[int, ...]) -> list[int]:
    """Parse and validate batch indices against the available batch dimensions."""
    if not batch_dims:
        return []

    if batch is None:
        return [0] * len(batch_dims)

    parts = [part.strip() for part in batch.split(",") if part.strip()]
    if len(parts) != len(batch_dims):
        raise HTTPException(status_code=400, detail="invalid batch length")
    try:
        batch_indices = [int(part) for part in parts]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid batch indices") from exc

    for idx, dim in zip(batch_indices, batch_dims, strict=True):
        if idx < 0 or idx >= dim:
            raise HTTPException(status_code=400, detail="batch index out of range")
    return batch_indices


def _load_result(result_file: Path) -> IData:
    try:
        return IData.from_file(result_file)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="failed to load result") from exc


def _load_image(job: Job, settings: Settings) -> tuple[Job, IData]:
    result_file = Path(settings.results_dir) / f"{job.id}.h5"
    if not result_file.exists():
        raise HTTPException(status_code=404, detail="result missing")

    idata = _load_result(result_file)
    result_shape = list(idata.shape)
    if job.result_shape != result_shape:
        job = job.model_copy(update={"result_shape": result_shape})

    return job, idata


def _load_rss_volume(job: Job, settings: Settings) -> torch.Tensor:
    _, idata = _load_image(job, settings)
    return idata.rss().detach().cpu().float().contiguous()


def _load_job(job_id: str, settings: Settings) -> Job:
    metadata_path = Path(settings.results_dir) / f"{job_id}.json"
    if not metadata_path.exists():
        raise HTTPException(status_code=404, detail="job not found")
    return load_job(metadata_path)


def _load_finished_job(job_id: str, settings: Settings) -> Job:
    job = _load_job(job_id, settings)
    if job.status != JobStatus.FINISHED:
        raise HTTPException(status_code=409, detail="job not finished")
    return job


def _current_job(job_id: str, results_dir: Path, huey: SqliteHuey) -> Job | None:
    """Recover abandoned jobs without overwriting a concurrent worker update."""
    with locked_job(results_dir, job_id) as current:
        if current is None:
            return None
        if current.status in WAITING and (
            current.cancel_requested
            or (current.queue_task_id and huey.is_revoked(current.queue_task_id))
        ):
            current.status = JobStatus.CANCELED
            current.cancel_requested = True
        elif current.status == JobStatus.STARTED and not worker_active(
            results_dir, job_id
        ):
            current.status = (
                JobStatus.STOPPED if current.cancel_requested else JobStatus.FAILED
            )
            if not current.cancel_requested:
                current.error = "Worker exited during reconstruction"
            (results_dir / f"{job_id}.running").unlink(missing_ok=True)
            (results_dir / f"{job_id}.h5").unlink(missing_ok=True)
        else:
            return current
        current.stage = None
        current.iteration = None
        save_job(current, results_dir)
        return current


def _cleanup_temp_dir(path: Path) -> None:
    """Remove a temporary export directory and all of its contents."""
    shutil.rmtree(path, ignore_errors=True)


@api_router.get("/health", response_model=HealthResponse, operation_id="health")
def health() -> HealthResponse:
    """Return API health status."""
    return HealthResponse(status="ok")


@api_router.get(
    "/algorithms",
    response_model=AlgorithmsResponse,
    operation_id="list_algorithms",
)
def list_algorithms() -> AlgorithmsResponse:
    """Return available reconstruction algorithms and their default params."""
    algorithms: list[AlgorithmInfo] = []
    for algorithm in ALGORITHMS:
        model = algorithm.params_model
        defaults = model()
        schema = model.model_json_schema()
        fields = []
        for key, prop in schema["properties"].items():
            if key in {"algorithm", "pulseq_filename", "noise_filename"}:
                continue
            if "$ref" in prop:
                prop = schema["$defs"][prop["$ref"].split("/")[-1]] | prop
            # Custom forms handle structured settings such as lists or nested models.
            if prop.get("type") not in {"number", "integer", "boolean", "string"}:
                continue
            if "enum" in prop and prop["type"] != "string":
                continue
            fields.append(
                ParameterField.model_validate(
                    {
                        "key": key,
                        "shared": key in DensityCompensationParams.model_fields,
                        **prop,
                    }
                )
            )
        algorithms.append(
            AlgorithmInfo(
                id=defaults.algorithm,
                name=algorithm.name,
                description=algorithm.description,
                default_params=defaults,
                fields=fields,
            )
        )
    return AlgorithmsResponse(algorithms=algorithms)


@api_router.post("/jobs", response_model=CreateJobResponse, operation_id="create_job")
def create_job(
    file: Annotated[UploadFile | None, File()] = None,
    source_job_id: Annotated[uuid.UUID | None, Form()] = None,
    pulseq_file: Annotated[UploadFile | None, File()] = None,
    noise_file: Annotated[UploadFile | None, File()] = None,
    name: Annotated[str | None, Form()] = None,
    algorithm: Annotated[str, Form()] = "direct_reconstruction",
    params: Annotated[str | None, Form()] = None,
    settings: Settings = Depends(get_settings),
) -> CreateJobResponse:
    """Submit either a file or a source_job_id for a new independent job.

    Supply fresh algorithm settings as JSON in params. A source job supplies
    only files. PyPulseq and uploaded noise reuse its corresponding files
    unless replacements are uploaded. Omit filenames from params.
    """
    job_id = str(uuid.uuid4())
    inputs_dir = Path(settings.inputs_dir)
    results_dir = Path(settings.results_dir)
    ensure_io_directories(inputs_dir, results_dir)

    source = None
    if (file is None) == (source_job_id is None):
        raise HTTPException(422, "Provide exactly one of file or source_job_id")
    if file is not None:
        input_filename = Path(file.filename or "upload.bin").name
    else:
        try:
            source = load_job(results_dir / f"{source_job_id}.json")
        except FileNotFoundError as exc:
            raise HTTPException(404, "Source job not found") from exc
        if source.id != str(source_job_id):
            raise HTTPException(422, "Invalid source job")
        input_filename = source.input_filename

    job_name = name.strip() if name and name.strip() else Path(input_filename).stem

    job_dir = inputs_dir / job_id
    output_path = results_dir / f"{job_id}.h5"

    parsed_params: dict[str, object] = {}
    if params:
        try:
            parsed = json.loads(params)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="invalid params") from exc
        if not isinstance(parsed, dict):
            raise HTTPException(status_code=400, detail="params must be an object")
        parsed_params = parsed

    parsed_params.setdefault("algorithm", algorithm)
    files = {input_filename: file}
    for key, upload, fallback, required in (
        (
            "pulseq_filename",
            pulseq_file,
            "trajectory.seq",
            parsed_params.get("trajectory_calculator") == "pypulseq",
        ),
        (
            "noise_filename",
            noise_file,
            "noise.h5",
            parsed_params.get("prewhitening") == "upload",
        ),
    ):
        if parsed_params.pop(key, None):
            raise HTTPException(422, f"Omit {key} from params")
        if upload is not None:
            filename = Path(upload.filename or fallback).name
        elif source and required:
            filename = getattr(source.params, key)
        else:
            continue
        if filename:
            if filename in files:
                raise HTTPException(400, "Input filenames must differ")
            parsed_params[key] = filename
            files[filename] = upload

    try:
        params_model = params_adapter.validate_python(parsed_params)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()[0]["msg"]) from exc
    if params_model.algorithm != algorithm:
        raise HTTPException(status_code=400, detail="algorithm mismatch")

    job_dir.mkdir()
    try:
        for filename, upload in files.items():
            if not valid_path_component(filename):
                raise HTTPException(422, "Invalid input filename")
            target = job_dir / filename
            if upload is not None:
                with upload.file, target.open("xb") as stream:
                    shutil.copyfileobj(upload.file, stream)
            else:
                original = existing_input(inputs_dir, str(source_job_id), filename)
                if original is None:
                    raise HTTPException(404, f"Source file missing: {filename}")
                try:
                    target.hardlink_to(original)
                except OSError:
                    shutil.copyfile(original, target)
        try:
            encoding = read_encoding(
                job_dir / input_filename, params_model.trajectory_calculator
            )
        except (ValueError, IndexError, OSError, SyntaxError, TypeError) as exc:
            raise HTTPException(422, "Cannot read measurement header") from exc
    except Exception as exc:
        delete_job(results_dir=results_dir, inputs_dir=inputs_dir, job_id=job_id)
        if isinstance(exc, FileNotFoundError):
            raise HTTPException(404, "Source file missing") from exc
        raise

    task = run_reconstruction_job_task.s(
        job_id=job_id,
        input_path=str(job_dir / input_filename),
        output_path=str(output_path),
    )
    job = Job(
        id=job_id,
        name=job_name,
        status=JobStatus.QUEUED,
        algorithm=algorithm,
        params=params_model,
        result_shape=None,
        queue_task_id=task.id,
        available_formats=list(DownloadFormat),
        created_at=datetime.now(tz=timezone.utc),
        input_filename=input_filename,
        encoding=encoding,
        input_available=True,
        result_available=False,
        log_messages=[],
    )
    save_job(job, results_dir)

    try:
        get_huey().enqueue(task)
    except Exception:
        with locked_job(results_dir, job_id) as current:
            if current is not None and current.status in WAITING:
                current.status = JobStatus.FAILED
                current.error = "Could not queue reconstruction"
                save_job(current, results_dir)
        raise
    return CreateJobResponse(job=job)


@api_router.get("/jobs", response_model=JobsListResponse, operation_id="list_jobs")
def list_jobs(
    settings: Settings = Depends(get_settings),
    huey: SqliteHuey = Depends(get_huey),
) -> JobsListResponse:
    """List all jobs with current availability and queue-revocation status."""
    jobs = list_jobs_from_disk(Path(settings.results_dir))
    results_dir = Path(settings.results_dir)
    updated_jobs: list[Job] = []
    for job in jobs:
        current = job
        if job.status in WAITING or job.status == JobStatus.STARTED:
            current = _current_job(job.id, results_dir, huey)
        if current is not None:
            updated_jobs.append(_annotate_availability(current, settings))
    return JobsListResponse(jobs=updated_jobs)


@api_router.get(
    "/jobs/{job_id}",
    response_model=Job,
    operation_id="get_job_detail",
)
def get_job_detail(
    job_id: str,
    settings: Settings = Depends(get_settings),
    huey: SqliteHuey = Depends(get_huey),
) -> Job:
    """Return details for a single job."""
    results_dir = Path(settings.results_dir)
    job = _current_job(job_id, results_dir, huey)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    job = _annotate_availability(job, settings)
    if (
        job.status == JobStatus.FINISHED
        and job.result_available
        and job.result_shape is None
    ):
        job, _ = _load_image(job, settings)
    return job


@api_router.get(
    "/jobs/{job_id}/volume",
    response_class=Response,
    operation_id="get_job_volume",
)
def get_job_volume(
    job_id: str,
    batch: str | None = None,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Return one RSS volume as raw float32 bytes for the requested batch index."""
    job = _load_finished_job(job_id, settings)
    rss_volume = _load_rss_volume(job, settings)
    batch_indices = _resolve_batch_indices(batch, rss_volume.shape[:-3])
    selection = tuple(batch_indices) + (slice(None), slice(None), slice(None))
    volume = rss_volume[selection].to(dtype=torch.float32).contiguous()

    headers = {
        "X-Volume-Shape": ",".join(str(dim) for dim in volume.shape),
        "X-Dtype": "float32",
        "X-Order": "C",
        "X-Batch-Index": ",".join(str(idx) for idx in batch_indices),
    }
    return Response(
        content=volume.numpy().tobytes(order="C"),
        media_type="application/octet-stream",
        headers=headers,
    )


ImageComponent = Literal["magnitude", "phase", "real", "imaginary"]


def _display_values(
    data: torch.Tensor, axis: int, component: ImageComponent, coil: int | None
) -> torch.Tensor:
    """Combine coils only for magnitude. RSS has no phase."""
    if coil is None:
        if component == "magnitude":
            return torch.linalg.vector_norm(data, dim=axis).float()
        if data.shape[axis] != 1:
            raise HTTPException(400, "Select a coil to view complex components")
        coil = 0
    if not 0 <= coil < data.shape[axis]:
        raise HTTPException(400, "Coil index out of range")
    values = data.select(axis, coil)
    match component:
        case "magnitude":
            return values.abs().float()
        case "phase":
            return values.angle().float()
        case "real":
            return values.real.float()
        case "imaginary":
            return (
                values.imag.float()
                if values.is_complex()
                else torch.zeros_like(values).float()
            )


@api_router.get(
    "/jobs/{job_id}/slice",
    response_class=Response,
    operation_id="get_job_slice",
)
def get_job_slice(
    job_id: str,
    orientation: str,
    index: int,
    batch: str | None = None,
    settings: Settings = Depends(get_settings),
    component: ImageComponent = "magnitude",
    coil: int | None = None,
) -> Response:
    """Return one 2D image slice as raw float32 bytes for the requested orientation."""
    job = _load_finished_job(job_id, settings)

    axis = {"yx": 0, "zx": 1, "zy": 2}.get(orientation)
    if axis is None:
        raise HTTPException(status_code=400, detail="invalid orientation")

    # MR2 stores (..., coils, z, y, x). Select the plane before combining coils.
    result_file = Path(settings.results_dir) / f"{job.id}.h5"
    if not result_file.exists():
        raise HTTPException(status_code=404, detail="result missing")
    with h5py.File(result_file, "r") as result:
        data = result["data"]
        if not isinstance(data, h5py.Dataset):
            raise HTTPException(status_code=500, detail="Invalid MR2 image data")
        shape = tuple(job.result_shape or data.shape)
        batch_indices = _resolve_batch_indices(batch, shape[:-4])
        if not 0 <= index < shape[axis - 3]:
            raise HTTPException(status_code=400, detail="slice index out of range")
        spatial: list[int | slice] = [slice(None)] * 3
        spatial[axis] = index
        if data.shape == shape:
            plane = torch.from_numpy(data[(*batch_indices, slice(None), *spatial)])
        else:
            # MR2 can store repeated axes as singletons.
            _, image = _load_image(job, settings)
            plane = image.data.expand(shape)[(*batch_indices, slice(None), *spatial)]
        payload = _display_values(plane, 0, component, coil)

    headers = {
        "X-Slice-Shape": ",".join(str(dim) for dim in payload.shape),
        "X-Dtype": "float32",
        "X-Order": "C",
        "X-Batch-Index": ",".join(str(idx) for idx in batch_indices),
        "X-Orientation": orientation,
        "X-Slice-Index": str(index),
    }

    return Response(
        content=payload.numpy().tobytes(order="C"),
        media_type="application/octet-stream",
        headers=headers,
    )


class WindowStatsResponse(BaseModel):
    p01: float
    p99: float
    robust: tuple[float, float]
    extent: tuple[float, float]
    histogram: list[int]
    spacing: tuple[float, float, float]
    batch_labels: list[str]


@api_router.get(
    "/jobs/{job_id}/window-stats",
    response_model=WindowStatsResponse,
    operation_id="get_window_stats",
)
def get_window_stats(
    job_id: str,
    batch: str | None = None,
    settings: Settings = Depends(get_settings),
    component: ImageComponent = "magnitude",
    coil: int | None = None,
) -> WindowStatsResponse:
    """Return intensity distribution and geometry for the selected display component."""
    job = _load_finished_job(job_id, settings)
    _, image = _load_image(job, settings)
    batch_dims = image.shape[:-4]
    indices = _resolve_batch_indices(batch, batch_dims)
    labels = []
    for axis, size in enumerate(batch_dims):
        names = [
            name
            for name, counter in image.header.idx.items()
            if size > 1
            and counter.ndim >= len(image.shape) - axis
            and counter.shape[axis - len(image.shape)] == size
        ]
        labels.append(names[0].capitalize() if len(names) == 1 else f"Dim {axis + 1}")

    # Keep one intensity window across the slices of a 2D stack.
    selection = tuple(
        slice(None) if label == "Slice" else i
        for i, label in zip(indices, labels, strict=True)
    )
    data = image.data.expand(image.shape)[selection]
    values = _display_values(data, -4, component, coil).numpy()
    finite = values[np.isfinite(values)]
    if not finite.size:
        finite = np.array([0.0])
    lo, p001, p01, p99, p999, hi = np.percentile(finite, [0, 0.1, 1, 99, 99.9, 100])
    if lo == hi:
        hi = lo + max(1.0, abs(lo) * 0.01)
    if p01 == p99:
        p01, p99 = lo, hi
    if p001 == p999:
        p001, p999 = lo, hi
    histogram, _ = np.histogram(finite, bins=128, range=(lo, hi))
    z, y, x = image.header.resolution.zyx
    spacing = (float(z) * 1000, float(y) * 1000, float(x) * 1000)
    return WindowStatsResponse(
        p01=float(p01),
        p99=float(p99),
        robust=(float(p001), float(p999)),
        extent=(float(lo), float(hi)),
        histogram=histogram.tolist(),
        spacing=spacing,
        batch_labels=labels,
    )


@api_router.post(
    "/jobs/{job_id}/abort",
    response_model=Job,
    operation_id="abort_job",
)
def abort_job(
    job_id: str,
    settings: Settings = Depends(get_settings),
    huey: SqliteHuey = Depends(get_huey),
) -> Job:
    """Abort a queued or running job and persist cancel metadata."""
    results_dir = Path(settings.results_dir)
    with locked_job(results_dir, job_id) as job:
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        if job.status in WAITING:
            job.status = JobStatus.CANCELED
        elif job.status != JobStatus.STARTED:
            raise HTTPException(status_code=409, detail="job is not abortable")
        job.cancel_requested = True
        save_job(job, results_dir)

    if job.status == JobStatus.CANCELED and job.queue_task_id:
        huey.revoke_by_id(job.queue_task_id, revoke_once=True)
    return _annotate_availability(job, settings)


@api_router.get(
    "/jobs/{job_id}/download",
    response_class=FileResponse,
    operation_id="download_job_result",
)
def download_job_result(
    job_id: str,
    format: DownloadFormat = DownloadFormat.H5,
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Download a finished reconstruction result file."""
    job = _load_finished_job(job_id, settings)

    results_dir = Path(settings.results_dir)
    result_file = results_dir / f"{job_id}.h5"
    if not result_file.exists():
        raise HTTPException(status_code=404, detail="result missing")

    if format == DownloadFormat.H5:
        filename = f"{job.name}.h5"
        return FileResponse(
            result_file,
            filename=filename,
            media_type="application/octet-stream",
        )

    idata = _load_result(result_file)
    export_dir = Path(tempfile.mkdtemp(prefix="mrui-export-"))
    basename = Path(job.name).name or "result"

    if format == DownloadFormat.NPY:
        export_path = export_dir / f"{basename}.npy"
        np.save(export_path, idata.data.detach().cpu().numpy())
        return FileResponse(
            export_path,
            filename=export_path.name,
            media_type="application/octet-stream",
            background=BackgroundTask(_cleanup_temp_dir, export_dir),
        )

    if format == DownloadFormat.NII:
        export_path = export_dir / f"{basename}.nii"
        idata.to_nifti(export_path)
        return FileResponse(
            export_path,
            filename=export_path.name,
            media_type="application/octet-stream",
            background=BackgroundTask(_cleanup_temp_dir, export_dir),
        )

    if format == DownloadFormat.DICOM:
        dicom_dir = export_dir / "dicom"
        idata.to_dicom_folder(dicom_dir, series_description=job.name)
        zip_path = Path(
            shutil.make_archive(
                str(export_dir / f"{basename}_dicom"),
                "zip",
                root_dir=dicom_dir,
            )
        )
        return FileResponse(
            zip_path,
            filename=f"{job.name}.dicom.zip",
            media_type="application/zip",
            background=BackgroundTask(_cleanup_temp_dir, export_dir),
        )

    raise HTTPException(status_code=400, detail="unsupported download format")


def _input_path(job: Job, settings: Settings, filename: str | None) -> Path:
    if not filename:
        raise HTTPException(status_code=404, detail="input missing")
    path = existing_input(Path(settings.inputs_dir), job.id, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="input missing")
    return path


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
    path = _input_path(job, settings, job.input_filename)
    if _cached_input:
        if _cached_input[0] == path:
            return _cached_input[1]
        _cached_input[2].cancel()
        _cached_input = None

    try:
        encoding = job.encoding or read_encoding(path, job.params.trajectory_calculator)
        calculator = trajectory(path, encoding.trajectory, job.params.pulseq_filename)
        raw = KData.from_file(path, trajectory=calculator)
    except Exception as exc:
        raise HTTPException(422, "Cannot read input data or trajectory") from exc

    tensors = (raw.data, raw.traj.kz, raw.traj.ky, raw.traj.kx)
    if sum(t.untyped_storage().nbytes() for t in tensors) <= _CACHE_BYTES:
        timer = Timer(_CACHE_SECONDS, _expire_input)
        timer.daemon = True
        _cached_input = (path, raw, timer)
        timer.start()
    return raw


def _grid_axes(
    raw: KData, indices: tuple[int, ...]
) -> tuple[np.ndarray, np.ndarray] | None:
    """Only map separable readouts with unique, in-bounds grid coordinates."""
    traj = raw.traj
    if traj.kz.shape[-2:] != (1, 1) or traj.ky.shape[-1] != 1 or traj.kx.shape[-2] != 1:
        return None

    matrix = raw.header.encoding_matrix
    axes = []
    for coord, size in ((traj.ky, matrix.y), (traj.kx, matrix.x), (traj.kz, matrix.z)):
        values = coord.expand(*raw.data.shape[:-2], -1, -1)[indices].numpy().ravel()
        rounded = np.rint(values)
        if not np.all(np.abs(values - rounded) <= traj.grid_detection_tolerance):
            return None
        positions = rounded.astype(np.int64) + size // 2
        if (
            positions.min() < 0
            or positions.max() >= size
            or np.unique(positions).size != positions.size
        ):
            return None
        axes.append(positions)
    if (len(axes[0]), len(axes[1])) != raw.data.shape[-2:]:
        return None
    return axes[0], axes[1]


def _encode_samples(
    magnitude: np.ndarray, plane: np.ndarray, peak: float
) -> list[np.ndarray]:
    """Map -80..0 dB relative to the plane peak and -pi..pi to grayscale."""
    if peak > 0:
        magnitude /= peak
    log_magnitude = 1 + np.log10(np.maximum(magnitude, 1e-4)) / 4
    phase = (np.angle(plane) / np.pi + 1) / 2
    return [log_magnitude, phase]


@api_router.get(
    "/jobs/{job_id}/kspace",
    response_class=Response,
    operation_id="get_job_kspace",
)
def get_job_kspace(
    job_id: str,
    coil: int = 0,
    partition: int = 0,
    batch: str | None = None,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Return one input plane as consecutive log magnitude, phase and optional mask arrays."""
    job = _load_job(job_id, settings)
    with _kspace_lock:
        raw = _load_kdata(job, settings)
        *batches, coils, partitions, rows, columns = raw.data.shape
        indices = (*_resolve_batch_indices(batch, tuple(batches)), coil, partition)
        if not (0 <= coil < coils and 0 <= partition < partitions):
            raise HTTPException(400, "Coil or partition out of range")

        samples = raw.data[indices].numpy()
        samples = np.where(np.isfinite(samples), samples, 0)
        axes = _grid_axes(raw, indices)
        if axes is None:
            y, x = np.arange(rows), np.arange(columns)
        else:
            y, x = axes
            rows, columns = raw.header.encoding_matrix.y, raw.header.encoding_matrix.x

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
            "shape": [*raw.data.shape[:-2], rows, columns],
            "display": display,
            "indices": indices,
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


@api_router.get(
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
        raw = _load_kdata(_load_job(job_id, settings), settings)
        *batches, coils, partitions, rows, columns = raw.data.shape
        indices = _resolve_batch_indices(batch, tuple(batches))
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


@api_router.get(
    "/jobs/{job_id}/input",
    response_class=FileResponse,
    operation_id="download_job_input",
)
def download_job_input(
    job_id: str,
    kind: Literal["data", "noise", "pulseq"] = "data",
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Download one of the files uploaded with this job."""
    job = _load_job(job_id, settings)
    filename = {
        "data": job.input_filename,
        "noise": job.params.noise_filename,
        "pulseq": job.params.pulseq_filename,
    }[kind]
    input_path = _input_path(job, settings, filename)
    return FileResponse(
        input_path, filename=filename, media_type="application/octet-stream"
    )


@api_router.get(
    "/jobs/{job_id}/script", response_class=Response, operation_id="download_job_script"
)
def download_job_script(
    job_id: str,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Download a standalone MRtwo reconstruction script."""
    job = _load_job(job_id, settings)
    encoding = job.encoding or read_encoding(
        _input_path(job, settings, job.input_filename), job.params.trajectory_calculator
    )
    return Response(
        reconstruction_script(job, encoding),
        media_type="text/x-python",
        headers={"Content-Disposition": 'attachment; filename="reconstruct.py"'},
    )


@api_router.delete(
    "/jobs/{job_id}",
    status_code=204,
    operation_id="delete_job",
)
def delete_job_endpoint(
    job_id: str,
    settings: Settings = Depends(get_settings),
    huey: SqliteHuey = Depends(get_huey),
) -> Response:
    """Delete a terminal-state job and its associated files."""
    results_dir = Path(settings.results_dir)
    job = _current_job(job_id, results_dir, huey)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    if job.status in WAITING or job.status == JobStatus.STARTED:
        raise HTTPException(status_code=409, detail="job not deletable")

    delete_job(
        results_dir=results_dir,
        inputs_dir=Path(settings.inputs_dir),
        job_id=job_id,
    )
    return Response(status_code=204)


app = FastAPI(title="mrui")
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.include_router(api_router)
