from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from mrui.algorithms import AlgorithmParams
from mrui.algorithms.base import DownloadFormat, Encoding
from mrui.job_status import JobStatus


class ParameterField(BaseModel):
    key: str
    shared: bool
    title: str
    type: Literal["integer", "number", "string", "boolean"]
    description: str | None = None
    minimum: float | None = None
    maximum: float | None = None
    enum: list[str] | None = None


class AlgorithmInfo(BaseModel):
    """Algorithm metadata for the UI."""

    id: str
    name: str
    description: str
    default_params: AlgorithmParams
    fields: list[ParameterField]


class AlgorithmsResponse(BaseModel):
    """Available reconstruction algorithms."""

    algorithms: list[AlgorithmInfo]


class Job(BaseModel):
    """Persistent job metadata used by the API."""

    id: str
    name: str
    status: JobStatus
    algorithm: str
    params: AlgorithmParams
    result_shape: list[int] | None
    available_formats: list[DownloadFormat]
    created_at: datetime
    encoding: Encoding | None = None
    input_filename: str
    input_available: bool = True
    result_available: bool = True
    log_messages: list[str] = Field(default_factory=list)
    error: str | None = None
    queue_task_id: str | None = None
    cancel_requested: bool = False
    stage: str | None = None
    iteration: int | None = None


class JobsListResponse(BaseModel):
    """Jobs list response."""

    jobs: list[Job]


class CreateJobResponse(BaseModel):
    """Job creation response."""

    job: Job
