import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from huey import SqliteHuey
from pydantic import ValidationError

from mrui.algorithms import params_adapter
from mrui.api.common import require_input, require_job
from mrui.deps import get_huey, get_settings
from mrui.job_status import WAITING, JobStatus
from mrui.jobs import run_reconstruction_job_task
from mrui.models import CreateJobResponse, Job, JobsListResponse
from mrui.reconstruction.denoising import score_weights
from mrui.reconstruction.input import read_encoding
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

router = APIRouter()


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


def _store_inputs(
    directory: Path, files: dict[str, UploadFile | None], source_id: uuid.UUID | None
) -> None:
    """Each entry is a new upload or a file reused from the source job."""
    for filename, upload in files.items():
        if not valid_path_component(filename):
            raise HTTPException(422, "Invalid input filename")
        target = directory / filename
        if upload is not None:
            with upload.file, target.open("xb") as stream:
                shutil.copyfileobj(upload.file, stream)
            continue
        original = existing_input(directory.parent, str(source_id), filename)
        if original is None:
            raise HTTPException(404, f"Source file missing: {filename}")
        try:
            target.hardlink_to(original)
        except OSError:
            try:
                shutil.copyfile(original, target)
            except FileNotFoundError as exc:
                raise HTTPException(404, f"Source file missing: {filename}") from exc


@router.post("/jobs", response_model=CreateJobResponse, operation_id="create_job")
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
    unless replacements are uploaded. Omit filenames and the algorithm ID from params.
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

    if "algorithm" in parsed_params:
        raise HTTPException(422, "Send algorithm only as a form field")
    parsed_params["algorithm"] = algorithm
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

    if (
        "score-qmri"
        in (params_model.post_denoiser, getattr(params_model, "denoiser", None))
        and not score_weights().is_file()
    ):
        raise HTTPException(
            422, "The score-qmri checkpoint is unavailable on this server"
        )

    job_dir.mkdir()
    try:
        _store_inputs(job_dir, files, source_job_id)
        try:
            encoding = read_encoding(
                job_dir / input_filename, params_model.trajectory_calculator
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except (BadZipFile, IndexError, OSError, SyntaxError, TypeError) as exc:
            raise HTTPException(422, "Cannot read measurement header") from exc
    except Exception:
        shutil.rmtree(job_dir)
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
        params=params_model,
        result_shape=None,
        queue_task_id=task.id,
        created_at=datetime.now(tz=timezone.utc),
        input_filename=input_filename,
        encoding=encoding,
        result_available=False,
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


@router.get("/jobs", response_model=JobsListResponse, operation_id="list_jobs")
def list_jobs(
    settings: Settings = Depends(get_settings),
    huey: SqliteHuey = Depends(get_huey),
) -> JobsListResponse:
    """List all jobs with current availability and queue-revocation status."""
    results_dir = Path(settings.results_dir)
    jobs = list_jobs_from_disk(results_dir)
    updated_jobs: list[Job] = []
    for job in jobs:
        current = job
        if job.status in WAITING or job.status == JobStatus.STARTED:
            current = _current_job(job.id, results_dir, huey)
        if current is not None:
            updated_jobs.append(_annotate_availability(current, settings))
    return JobsListResponse(jobs=updated_jobs)


@router.get(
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
    return _annotate_availability(job, settings)


@router.post(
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


@router.get(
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
    job = require_job(job_id, settings)
    filename = {
        "data": job.input_filename,
        "noise": job.params.noise_filename,
        "pulseq": job.params.pulseq_filename,
    }[kind]
    input_path = require_input(job, settings, filename)
    return FileResponse(
        input_path, filename=filename, media_type="application/octet-stream"
    )


@router.get(
    "/jobs/{job_id}/script", response_class=Response, operation_id="download_job_script"
)
def download_job_script(
    job_id: str,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Download a standalone MRtwo reconstruction script."""
    job = require_job(job_id, settings)
    return Response(
        reconstruction_script(job),
        media_type="text/x-python",
        headers={"Content-Disposition": 'attachment; filename="reconstruct.py"'},
    )


@router.delete(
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
