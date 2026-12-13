from __future__ import annotations

import logging
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path
from tempfile import TemporaryDirectory
from traceback import format_exception

from huey.api import Task

from mrui.algorithms import get_algorithm
from mrui.job_status import WAITING, JobStatus
from mrui.queue import huey
from mrui.storage import locked_job, save_job


class _ListHandler(logging.Handler):
    def __init__(self, messages: list[str]) -> None:
        super().__init__()
        self._messages = messages

    def emit(self, record: logging.LogRecord) -> None:
        self._messages.append(self.format(record))


class _Canceled(Exception):
    pass


@huey.task(context=True)
def run_reconstruction_job_task(
    *, job_id: str, input_path: str, output_path: str, task: Task
) -> None:
    output = Path(output_path)
    directory = output.parent
    marker = directory / f"{job_id}.running"
    with locked_job(directory, job_id) as job:
        if job is None or job.status not in WAITING or job.queue_task_id != task.id:
            return
        if job.cancel_requested:
            job.status = JobStatus.CANCELED
            save_job(job, directory)
            return
        running = marker.open("w")
        flock(running, LOCK_EX | LOCK_NB)
        job.status = JobStatus.STARTED
        job.stage = "Starting"
        save_job(job, directory)

    def progress(stage: str, iteration: int | None) -> None:
        with locked_job(directory, job_id) as current:
            if (
                current is None
                or current.status != JobStatus.STARTED
                or current.cancel_requested
            ):
                raise _Canceled
            current.stage = stage
            current.iteration = iteration
            save_job(current, directory)

    with running:
        messages: list[str] = []
        handler = _ListHandler(messages)
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        )
        logger = logging.getLogger()
        previous_level = logger.level
        logger.addHandler(handler)
        if previous_level > logging.INFO:
            logger.setLevel(logging.INFO)
        result = None
        failure = None
        try:
            image = get_algorithm(job.algorithm)(
                Path(input_path), job.params, encoding=job.encoding, progress=progress
            )
            progress("Saving result", None)
            with TemporaryDirectory(dir=directory) as temporary:
                path = Path(temporary) / "result.h5"
                image.save_as_mr2(path)
                path.replace(output)
            result = tuple(image.shape)
        except _Canceled:
            pass
        except Exception as exc:
            failure = exc
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous_level)

        # An abort can arrive during an opaque solver call, save, or exception.
        with locked_job(directory, job_id) as current:
            marker.unlink(missing_ok=True)
            if current is None or current.status != JobStatus.STARTED:
                return
            current.log_messages = messages
            current.stage = None
            current.iteration = None
            if current.cancel_requested:
                output.unlink(missing_ok=True)
                current.status = JobStatus.STOPPED
            elif failure is not None:
                current.status = JobStatus.FAILED
                current.error = "".join(format_exception(failure))
            elif result is not None:
                current.status = JobStatus.FINISHED
                current.result_shape = list(result)
            save_job(current, directory)
        if failure is not None and not current.cancel_requested:
            raise failure
