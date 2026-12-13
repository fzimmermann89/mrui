from __future__ import annotations

import logging
from pathlib import Path
from traceback import format_exception

from mrui.algorithms import AlgorithmParams, get_algorithm
from mrui.algorithms.base import ReconstructionResult, ReconstructionTask
from mrui.job_status import JobStatus
from mrui.queue import huey
from mrui.storage import load_job, update_job


class _ListHandler(logging.Handler):
    def __init__(self, messages: list[str]) -> None:
        super().__init__()
        self._messages = messages

    def emit(self, record: logging.LogRecord) -> None:
        self._messages.append(self.format(record))


def run_reconstruction_job(
    *,
    job_id: str | None = None,
    input_path: str,
    output_path: str,
    params: AlgorithmParams,
) -> ReconstructionResult:
    """Run a reconstruction algorithm and persist result metadata.

    Parameters
    ----------
    job_id
        Job identifier.
    input_path
        Input file path.
    output_path
        Output file path.
    params
        Typed algorithm params model.

    Returns
    -------
    Reconstruction result metadata.
    """

    resolved_job_id = job_id or Path(output_path).stem
    task = ReconstructionTask(
        job_id=resolved_job_id,
        input_path=Path(input_path),
        output_path=Path(output_path),
    )
    log_messages: list[str] = []
    handler = _ListHandler(log_messages)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    logger = logging.getLogger()
    previous_level = logger.level
    logger.addHandler(handler)
    if previous_level > logging.INFO:
        logger.setLevel(logging.INFO)
    try:
        result = get_algorithm(params.algorithm)(task, params)
    except Exception as exc:
        update_job(
            results_dir=Path(output_path).parent,
            job_id=resolved_job_id,
            status=JobStatus.FAILED,
            error="".join(format_exception(exc)),
            log_messages=log_messages,
        )
        raise
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)

    stored_job = load_job(Path(output_path).parent / f"{resolved_job_id}.json")
    if stored_job.cancel_requested:
        update_job(
            results_dir=Path(output_path).parent,
            job_id=resolved_job_id,
            status=JobStatus.STOPPED,
            error="Aborted by user",
            log_messages=log_messages,
        )
        return result

    update_job(
        results_dir=Path(output_path).parent,
        job_id=resolved_job_id,
        status=JobStatus.FINISHED,
        result_shape=result.result_shape,
        error=None,
        log_messages=log_messages,
    )
    return result


@huey.task(context=True)
def run_reconstruction_job_task(
    *,
    job_id: str,
    input_path: str,
    output_path: str,
    # Accept queued jobs created before parameters were read from job metadata.
    algorithm_id: str | None = None,
    params_payload: dict[str, object] | None = None,
    task: object | None = None,
) -> None:
    output_parent = Path(output_path).parent
    job = load_job(output_parent / f"{job_id}.json")
    if job.cancel_requested:
        update_job(
            results_dir=output_parent,
            job_id=job_id,
            status=JobStatus.CANCELED,
            error="Aborted by user",
        )
        return

    queue_task_id = getattr(task, "id", None)
    update_job(
        results_dir=output_parent,
        job_id=job_id,
        status=JobStatus.STARTED,
        queue_task_id=queue_task_id,
    )

    run_reconstruction_job(
        job_id=job_id,
        input_path=input_path,
        output_path=output_path,
        params=job.params,
    )
