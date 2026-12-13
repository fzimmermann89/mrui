from __future__ import annotations

import shutil
from contextlib import contextmanager, suppress
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path
from tempfile import TemporaryDirectory

from mrui.models import Job


def job_metadata_path(results_dir: Path, job_id: str) -> Path:
    """Return the JSON metadata path for a job."""

    return results_dir / f"{job_id}.json"


def valid_path_component(name: str) -> bool:
    return (
        name not in ("", ".", "..") and Path(name).name == name and "\x00" not in name
    )


def existing_input(inputs_dir: Path, job_id: str, filename: str) -> Path | None:
    """Only serve regular files inside the job's own directory."""
    if not valid_path_component(job_id) or not valid_path_component(filename):
        return None
    directory = inputs_dir / job_id
    path = directory / filename
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    return path


def ensure_io_directories(inputs_dir: Path, results_dir: Path) -> None:
    """Ensure inputs and results directories exist."""

    inputs_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)


def save_job(job: Job, results_dir: Path) -> None:
    """Replace the metadata only after the new JSON is fully written."""
    results_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=results_dir) as directory:
        temporary = Path(directory) / "job.json"
        temporary.write_text(
            job.model_dump_json(indent=2, exclude_computed_fields=True),
            encoding="utf-8",
        )
        temporary.replace(job_metadata_path(results_dir, job.id))


def load_job(metadata_path: Path) -> Job:
    return Job.model_validate_json(metadata_path.read_bytes())


def list_jobs_from_disk(results_dir: Path) -> list[Job]:
    """Load all job metadata records from the results directory."""

    if not results_dir.exists():
        return []
    jobs: list[Job] = []
    for metadata_path in results_dir.glob("*.json"):
        try:
            jobs.append(load_job(metadata_path))
        except (ValueError, FileNotFoundError):
            continue
    return jobs


@contextmanager
def locked_job(results_dir: Path, job_id: str):
    """Serialize short read-modify-write operations across API and worker processes."""
    if not results_dir.exists():
        yield None
        return
    # The JSON inode changes on each atomic replace, so lock a stable file.
    with (results_dir / ".jobs.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        path = job_metadata_path(results_dir, job_id)
        try:
            job = load_job(path)
        except FileNotFoundError:
            job = None
        yield job


def worker_active(results_dir: Path, job_id: str) -> bool:
    """The OS releases the worker's lock even if it exits mid-reconstruction."""
    try:
        with (results_dir / f"{job_id}.running").open() as marker:
            flock(marker, LOCK_EX | LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def delete_job(
    *,
    results_dir: Path,
    inputs_dir: Path,
    job_id: str,
) -> None:
    """Delete job metadata and associated files."""

    if not valid_path_component(job_id):
        raise ValueError("Invalid job ID")
    metadata_path = job_metadata_path(results_dir, job_id)
    result_path = results_dir / f"{job_id}.h5"
    metadata_path.unlink(missing_ok=True)
    result_path.unlink(missing_ok=True)
    with suppress(FileNotFoundError):
        shutil.rmtree(inputs_dir / job_id)
