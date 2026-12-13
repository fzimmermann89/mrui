from pathlib import Path

from fastapi import HTTPException

from mrui.models import Job
from mrui.settings import Settings
from mrui.storage import existing_input, load_job


def require_job(job_id: str, settings: Settings) -> Job:
    metadata_path = Path(settings.results_dir) / f"{job_id}.json"
    if not metadata_path.exists():
        raise HTTPException(status_code=404, detail="job not found")
    return load_job(metadata_path)


def require_input(job: Job, settings: Settings, filename: str | None) -> Path:
    if not filename:
        raise HTTPException(status_code=404, detail="input missing")
    path = existing_input(Path(settings.inputs_dir), job.id, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="input missing")
    return path


def batch_indices_for(batch: str | None, batch_dims: tuple[int, ...]) -> list[int]:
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
