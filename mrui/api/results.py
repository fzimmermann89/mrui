import shutil
import tempfile
from pathlib import Path
from typing import Literal

import h5py
import numpy as np
import torch
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from mr2.data import IData
from pydantic import BaseModel
from starlette.background import BackgroundTask

from mrui.algorithms.quantitative import QuantitativeParams
from mrui.api.common import batch_indices_for, require_job
from mrui.deps import get_settings
from mrui.job_status import JobStatus
from mrui.models import DownloadFormat, Job
from mrui.settings import Settings

router = APIRouter()


def _load_finished_job(job_id: str, settings: Settings) -> Job:
    job = require_job(job_id, settings)
    if job.status != JobStatus.FINISHED:
        raise HTTPException(status_code=409, detail="job not finished")
    return job


def _result_path(job: Job, settings: Settings) -> Path:
    path = Path(settings.results_dir) / f"{job.id}.h5"
    if not path.is_file():
        raise HTTPException(404, "result missing")
    return path


def _load_result(result_file: Path) -> IData:
    try:
        return IData.from_file(result_file)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="failed to load result") from exc


@router.get(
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
    image = _load_result(_result_path(job, settings))
    batch_indices = batch_indices_for(batch, image.shape[:-4])
    data = image.data.expand(image.shape)[tuple(batch_indices)]
    volume = _display_values(data, -4, "magnitude", None).contiguous()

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


@router.get(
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
    result_file = _result_path(job, settings)
    with h5py.File(result_file, "r") as result:
        data = result["data"]
        if not isinstance(data, h5py.Dataset):
            raise HTTPException(status_code=500, detail="Invalid MR2 image data")
        shape = tuple(job.result_shape or data.shape)
        batch_indices = batch_indices_for(batch, shape[:-4])
        if not 0 <= index < shape[axis - 3]:
            raise HTTPException(status_code=400, detail="slice index out of range")
        spatial: list[int | slice] = [slice(None)] * 3
        spatial[axis] = index
        if data.shape == shape:
            plane = torch.from_numpy(data[(*batch_indices, slice(None), *spatial)])
        else:
            # MR2 can store repeated axes as singletons.
            image = _load_result(result_file)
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
    map_labels: list[str]
    map_axis: int | None


@router.get(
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
    image = _load_result(_result_path(job, settings))
    batch_dims = image.shape[:-4]
    indices = batch_indices_for(batch, batch_dims)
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

    map_labels = []
    map_axis = None
    if isinstance(job.params, QuantitativeParams):
        map_axis = job.params.series_dim
        labels[map_axis] = "Map"
        map_labels = job.params.map_labels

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
        map_labels=map_labels,
        map_axis=map_axis,
    )


@router.get(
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

    result_file = _result_path(job, settings)
    basename = Path(job.name).name or "result"
    if format == DownloadFormat.H5:
        return FileResponse(
            result_file,
            filename=f"{basename}.h5",
            media_type="application/octet-stream",
        )

    image = _load_result(result_file)
    directory = tempfile.TemporaryDirectory(prefix="mrui-export-")
    target = Path(directory.name)
    try:
        if format == DownloadFormat.DICOM:
            image.to_dicom_folder(target / "dicom", series_description=job.name)
            path = Path(
                shutil.make_archive(
                    str(target / "dicom"), "zip", root_dir=target / "dicom"
                )
            )
        else:
            path = target / f"result.{format.value}"
            if format == DownloadFormat.NPY:
                np.save(path, image.data.detach().cpu().numpy())
            else:
                image.to_nifti(path)
        suffix = "dicom.zip" if format == DownloadFormat.DICOM else format.value
        return FileResponse(
            path,
            filename=f"{basename}.{suffix}",
            media_type="application/zip"
            if format == DownloadFormat.DICOM
            else "application/octet-stream",
            background=BackgroundTask(directory.cleanup),
        )
    except Exception:
        directory.cleanup()
        raise
