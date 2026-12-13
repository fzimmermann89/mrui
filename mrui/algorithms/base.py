from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable, Generic, Literal, Self, TypeVar
from xml.etree import ElementTree

import h5py
from mr2.data import CsmData, DcfData, IData, KData
from mr2.data.acq_filters import is_coil_calibration_acquisition
from mr2.data.traj_calculators import (
    KTrajectoryCalculator,
    KTrajectoryCartesian,
    KTrajectoryIsmrmrd,
    KTrajectoryPulseq,
)
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mrui.algorithms.preprocessing import load_noise, preprocess


class DownloadFormat(str, Enum):
    """Available download formats."""

    NPY = "npy"
    NII = "nii"
    H5 = "h5"
    DICOM = "dicom"


def _encoding_field(path: Path, field: str) -> str | None:
    # MRtwo reads the last measurement by default.
    if not h5py.is_hdf5(path):
        return None
    with h5py.File(path) as file:
        xml = file.get(f"{list(file)[-1]}/xml")
        if not isinstance(xml, h5py.Dataset):
            return None
        header = ElementTree.fromstring(xml[0])
        return header.findtext("{*}encoding/" + field)


class TrajectoryCalculator(str, Enum):
    AUTO = "auto"
    ISMRMRD = "ismrmrd"
    CARTESIAN = "cartesian"
    PYPULSEQ = "pypulseq"

    def resolve(
        self, *, task: "ReconstructionTask", pulseq_filename: str | None
    ) -> KTrajectoryCalculator | KTrajectoryIsmrmrd:
        match self:
            case TrajectoryCalculator.AUTO:
                if _encoding_field(task.input_path, "{*}trajectory") == "cartesian":
                    return KTrajectoryCartesian()
                return KTrajectoryIsmrmrd()
            case TrajectoryCalculator.ISMRMRD:
                return KTrajectoryIsmrmrd()
            case TrajectoryCalculator.CARTESIAN:
                return KTrajectoryCartesian()
            case TrajectoryCalculator.PYPULSEQ:
                if not pulseq_filename:
                    raise ValueError(
                        "pulseq_filename must be provided for pypulseq trajectory"
                    )
                pulseq_path = (
                    task.input_path.parent
                    / f"{task.job_id}_{Path(pulseq_filename).name}"
                )
                return KTrajectoryPulseq(pulseq_path)


class CsmAlgorithm(str, Enum):
    WALSH = "walsh"
    INATI = "inati"
    ESPIRIT = "espirit"
    NONE = "none"

    def resolve(self, kdata: KData) -> Callable | CsmData | None:
        match self:
            case CsmAlgorithm.WALSH:
                return CsmData.from_idata_walsh
            case CsmAlgorithm.INATI:
                return CsmData.from_idata_inati
            case CsmAlgorithm.ESPIRIT:
                return CsmData.from_kdata_espirit(kdata)
            case CsmAlgorithm.NONE:
                return None


class AlgorithmParamsBase(BaseModel, frozen=True):
    """Base class for algorithm parameter models."""

    algorithm: str
    model_config = ConfigDict(extra="forbid")
    device: Literal["cpu", "cuda"] = "cpu"
    prewhitening: Literal["off", "embedded", "upload"] = Field(
        default="off", title="Noise prewhitening"
    )
    noise_filename: str | None = None
    compressed_coils: int = Field(
        default=0,
        ge=0,
        title="Compressed coils",
        description="Set to 0 to keep all coils.",
    )
    trajectory_calculator: TrajectoryCalculator = Field(
        default=TrajectoryCalculator.AUTO,
        title="Trajectory",
    )
    pulseq_filename: str | None = None
    csm_algorithm: CsmAlgorithm = Field(
        default=CsmAlgorithm.WALSH,
        title="Coil sensitivity maps",
    )

    @model_validator(mode="after")
    def validate_uploads(self) -> Self:
        if (self.trajectory_calculator == TrajectoryCalculator.PYPULSEQ) != bool(
            self.pulseq_filename
        ):
            raise ValueError("Provide a Pulseq file only for a PyPulseq trajectory")
        if (self.prewhitening == "upload") != bool(self.noise_filename):
            raise ValueError("Select uploaded noise and provide a noise file together")
        return self


class DensityCompensationParams(AlgorithmParamsBase, frozen=True):
    dcf: Literal["voronoi", "pipe"] = Field(
        default="voronoi", title="Density compensation"
    )
    dcf_iterations: int = Field(default=10, ge=1, title="Pipe–Menon iterations")

    def density_weights(self, kdata: KData) -> DcfData:
        if self.dcf == "pipe":
            return DcfData.from_traj_pipe(
                kdata.traj, kdata.header.encoding_matrix, self.dcf_iterations
            )
        return DcfData.from_traj_voronoi(kdata.traj)


@dataclass(frozen=True, slots=True)
class ReconstructionTask:
    """Inputs required to run a reconstruction algorithm."""

    job_id: str
    input_path: Path
    output_path: Path
    calibration: KData | None = None
    progress: Callable[[str, int | None], None] = lambda stage, iteration: None


@dataclass(frozen=True, slots=True)
class ReconstructionResult:
    """Result metadata from a reconstruction run."""

    result_shape: tuple[int, ...]
    output_path: Path


ParamsT = TypeVar("ParamsT", bound=AlgorithmParamsBase)


def _separate_slice_stacks(image: IData) -> IData:
    """Expose repeated 2D stacks without sorting or guessing missing frames."""
    if len(image.shape) != 5 or image.shape[-3] != 1:
        return image
    slices = image.header.idx.slice.flatten()
    count = slices.unique().numel()
    if not 1 < count < image.shape[0] or slices.numel() % count:
        return image
    stacks = slices.reshape(-1, count)
    if (stacks != stacks[0]).any():
        return image
    for name, counter in image.header.idx.items():
        if name == "slice" or counter.numel() == 1:
            continue
        if counter.numel() != slices.numel():
            return image
        values = counter.reshape(-1, count)
        if (values != values[:, :1]).any():
            return image
    return image.rearrange("(b s) c z y x -> b s c z y x", s=count)


class ReconstructionAlgorithm(ABC, Generic[ParamsT]):
    needs_calibration = False
    name: str
    description: str
    params_model: type[ParamsT]

    @property
    def id(self) -> str:
        return self.params_model.model_validate({}).algorithm

    def __call__(
        self, task: ReconstructionTask, params: AlgorithmParamsBase
    ) -> ReconstructionResult:
        if not isinstance(params, self.params_model):
            raise TypeError(f"{self.id} expects {self.params_model.__name__}")
        task.progress("Loading data", None)
        trajectory = params.trajectory_calculator.resolve(
            task=task, pulseq_filename=params.pulseq_filename
        )
        kdata = KData.from_file(task.input_path, trajectory=trajectory)
        calibration = task.calibration
        # Keep calibration-only lines out of the measured image data.
        if (
            params.csm_algorithm == CsmAlgorithm.ESPIRIT or self.needs_calibration
        ) and (
            _encoding_field(task.input_path, "{*}parallelImaging/{*}calibrationMode")
            == "embedded"
        ):
            task.progress("Loading calibration", None)
            calibration = KData.from_file(
                task.input_path,
                trajectory=trajectory,
                acquisition_filter_criterion=is_coil_calibration_acquisition,
            )
        task.progress("Preprocessing", None)
        noise = None
        if params.prewhitening == "embedded":
            noise = load_noise(task.input_path)
        elif params.noise_filename:
            noise = load_noise(
                task.input_path.parent
                / f"{task.job_id}_{Path(params.noise_filename).name}"
            )
        kdata, calibration = preprocess(
            kdata,
            calibration,
            noise=noise,
            compressed_coils=params.compressed_coils,
            device=params.device,
        )
        task = replace(task, calibration=calibration)
        task.progress("Reconstructing", None)
        idata = _separate_slice_stacks(self.run(task, kdata, params).cpu())
        task.progress("Saving result", None)
        task.output_path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=task.output_path.parent) as directory:
            temporary = Path(directory) / "result.h5"
            idata.save_as_mr2(temporary)
            temporary.replace(task.output_path)
        return ReconstructionResult(tuple(idata.shape), task.output_path)

    @abstractmethod
    def run(self, task: ReconstructionTask, kdata: KData, params: ParamsT) -> IData:
        """Reconstruct already loaded k-space without reading or writing files."""
