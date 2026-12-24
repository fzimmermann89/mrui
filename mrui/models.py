from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from mrui.algorithms import AlgorithmParams
from mrui.algorithms.signals import Grid
from mrui.job_status import JobStatus
from mrui.reconstruction.input import Encoding


class DownloadFormat(str, Enum):
    """Available download formats."""

    NPY = "npy"
    NII = "nii"
    H5 = "h5"
    DICOM = "dicom"


class ParameterField(BaseModel):
    key: str
    group: Literal["preprocessing", "solver", "postprocessing"]
    labels: dict[str, str] | None = None
    visible_when: dict[str, list[str]] | None = None
    title: str
    type: Literal["integer", "number", "string", "boolean"]
    description: str | None = None
    minimum: float | None = None
    maximum: float | None = None
    enum: list[str] | None = None


class SignalParameter(BaseModel):
    key: str
    title: str
    description: str | None
    grid: Grid | None
    fixed: float | None
    fit: bool


class SignalInfo(BaseModel):
    model: str
    label: str
    parameters: list[SignalParameter]


class AlgorithmInfo(BaseModel):
    """Algorithm metadata for the UI."""

    id: str
    name: str
    description: str
    default_params: AlgorithmParams
    fields: list[ParameterField]
    signal_models: list[SignalInfo] = []
    grid_fields: list[ParameterField] = []


class AlgorithmsResponse(BaseModel):
    """Available reconstruction algorithms."""

    algorithms: list[AlgorithmInfo]


class Job(BaseModel):
    """Persistent job metadata used by the API."""

    id: str
    name: str
    status: JobStatus
    params: AlgorithmParams
    result_shape: list[int] | None
    created_at: datetime
    encoding: Encoding
    input_filename: str
    input_available: bool = True
    result_available: bool = True
    log_messages: list[str] = Field(default_factory=list)
    error: str | None = None
    queue_task_id: str | None = None
    cancel_requested: bool = False
    stage: str | None = None
    iteration: int | None = None

    @computed_field
    @property
    def algorithm(self) -> str:
        return self.params.algorithm

    @computed_field
    @property
    def available_formats(self) -> list[DownloadFormat]:
        return list(DownloadFormat)


class JobsListResponse(BaseModel):
    """Jobs list response."""

    jobs: list[Job]


class CreateJobResponse(BaseModel):
    """Job creation response."""

    job: Job
