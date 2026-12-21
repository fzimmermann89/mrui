from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Generic, Literal, Self, TypeVar
from xml.etree import ElementTree

import h5py
import torch
from mr2.data import CsmData, DcfData, IData, KData
from mr2.data.acq_filters import is_coil_calibration_acquisition
from mr2.data.traj_calculators import (
    KTrajectoryCalculator,
    KTrajectoryCartesian,
    KTrajectoryIsmrmrd,
    KTrajectoryPulseq,
)
from pydantic import ConfigDict, Field, model_validator

from mrui.reconstruction.clahe import enhance_contrast
from mrui.reconstruction.postprocessing import (
    ClaheParams,
    DenoisingParams,
    denoise_image,
)
from mrui.reconstruction.preprocessing import (
    load_noise,
    preprocess,
    separate_slice_stacks,
)


@dataclass(frozen=True)
class Encoding:
    """ISMRMRD choices that must be known before MRtwo loads the acquisitions."""

    trajectory: str
    embedded_calibration: bool = False


def read_encoding(path: Path, trajectory: str) -> Encoding:
    """Read the first encoding of the last measurement, as KData.from_file does."""
    if not h5py.is_hdf5(path):
        return Encoding("ismrmrd" if trajectory == "auto" else trajectory)
    with h5py.File(path) as file:
        if "class_name" in file.attrs and "py_module" in file.attrs:
            return Encoding("mr2")
        xml = file.get(f"{list(file)[-1]}/xml") if len(file) else None
        if not isinstance(xml, h5py.Dataset):
            raise ValueError("Missing ISMRMRD header")
        encoding = ElementTree.fromstring(xml[0]).find("{*}encoding")
    if encoding is None:
        raise ValueError("Missing ISMRMRD encoding")
    if trajectory == "auto":
        trajectory = (
            "cartesian"
            if encoding.findtext("{*}trajectory") == "cartesian"
            else "ismrmrd"
        )
    embedded = encoding.findtext("{*}parallelImaging/{*}calibrationMode") == "embedded"
    return Encoding(trajectory, embedded)


class CommonParams(DenoisingParams, frozen=True):
    """Base class for algorithm parameter models."""

    algorithm: str
    model_config = ConfigDict(extra="forbid")
    device: Literal["cpu", "cuda"] = Field(
        default="cpu",
        json_schema_extra={"labels": {"cpu": "CPU", "cuda": "CUDA"}},
        description="CUDA runs reconstruction on an NVIDIA GPU on the server. Use CPU if no GPU is available.",
    )
    prewhitening: Literal["off", "embedded", "upload"] = Field(
        default="off",
        title="Noise prewhitening",
        json_schema_extra={
            "labels": {
                "embedded": "Embedded noise scans",
                "upload": "Upload noise file",
            }
        },
        description="Use noise scans from the input or a separate measurement to reduce correlated noise between coils.",
    )
    noise_filename: str | None = None
    compressed_coils: int = Field(
        default=0,
        ge=0,
        title="Compressed coils",
        description="Enter the number of virtual coils to keep after PCA compression. Zero keeps all acquired coils.",
    )
    trajectory_calculator: Literal["auto", "ismrmrd", "cartesian", "pypulseq"] = Field(
        default="auto",
        title="Trajectory",
        json_schema_extra={
            "labels": {
                "auto": "Automatic",
                "ismrmrd": "From file",
                "pypulseq": "PyPulseq",
            }
        },
        description="Automatic uses the Cartesian grid if declared in the HDF5 header. Otherwise it reads stored coordinates. PyPulseq requires a sequence file.",
    )
    pulseq_filename: str | None = None
    csm_algorithm: Literal["walsh", "inati", "espirit", "none"] = Field(
        default="walsh",
        title="Coil sensitivity maps",
        json_schema_extra={"labels": {"espirit": "ESPIRiT"}},
        description="Walsh and Inati estimate maps from coil images. ESPIRiT uses central k-space. None keeps coils separate.",
    )

    def postprocessing_steps(self) -> tuple[Callable, ...]:
        steps: list[Callable] = []
        if self.post_denoiser != "none":
            steps.append(denoise_image)
        if isinstance(self, ClaheParams) and self.post_equalization == "clahe":
            steps.append(enhance_contrast)
        return tuple(steps)

    @model_validator(mode="after")
    def validate_uploads(self) -> Self:
        if (self.trajectory_calculator == "pypulseq") != bool(self.pulseq_filename):
            raise ValueError("Provide a Pulseq file only for a PyPulseq trajectory")
        if (self.prewhitening == "upload") != bool(self.noise_filename):
            raise ValueError("Select uploaded noise and provide a noise file together")
        return self


class AlgorithmParamsBase(ClaheParams, CommonParams, frozen=True):
    """Image reconstructions also support contrast enhancement."""


class RegularizedParams(AlgorithmParamsBase, frozen=True):
    cg_tolerance: float = Field(
        default=1e-6,
        ge=0,
        lt=1,
        title="CG initialization tolerance",
        description="Stop the initial CG solve when the relative residual falls below this value. Zero disables early stopping.",
    )
    regularization: float = Field(
        default=0.005,
        ge=0,
        allow_inf_nan=False,
        description="Higher values favor a sparser or smoother image. Reduce the weight to preserve more fine detail.",
    )
    iterations: int = Field(
        default=60,
        ge=1,
        description="Number of PDHG updates. Increase if the reconstruction has not converged.",
    )


class DensityCompensationParams(AlgorithmParamsBase, frozen=True):
    dcf: Literal["voronoi", "pipe"] = Field(
        default="voronoi",
        title="Density compensation",
        json_schema_extra={"labels": {"pipe": "Pipe–Menon"}},
        description="Weight samples by local spacing with Voronoi or estimate weights iteratively with Pipe–Menon.",
    )
    dcf_iterations: int = Field(
        default=10,
        ge=1,
        title="Pipe–Menon iterations",
        json_schema_extra={"visible_when": {"dcf": ["pipe"]}},
        description="More iterations refine density weights and increase preprocessing time.",
    )


def density_weights(kdata: KData, params: DensityCompensationParams) -> DcfData:
    if params.dcf == "pipe":
        return DcfData.from_traj_pipe(
            kdata.traj, kdata.header.encoding_matrix, params.dcf_iterations
        )
    return DcfData.from_traj_voronoi(kdata.traj)


@dataclass(frozen=True, slots=True)
class ReconstructionContext:
    """Optional calibration lines and progress reporting for an in-memory run."""

    calibration: KData | None = None
    progress: Callable[[str, int | None], None] = lambda stage, iteration: None
    csm_reference: tuple[slice, ...] | None = None


def coil_sensitivities(
    method: str, kdata: KData, context: ReconstructionContext
) -> Callable | CsmData | None:
    """Estimate coil maps per image or share a reference frame across a series."""
    reference = context.csm_reference
    if method == "espirit":
        calibration = context.calibration or kdata
        if reference:
            # A separate calibration may already be shared across the series.
            axis = len(reference) - 1
            dim = axis - len(kdata.shape)
            if calibration.shape[:-4] == kdata.shape[:-4]:
                calibration = calibration[reference]
            elif len(calibration.shape) >= -dim and calibration.shape[dim] != 1:
                raise ValueError(
                    "ESPIRiT calibration must share one reference across frames"
                )
        return CsmData.from_kdata_espirit(calibration)
    if method == "none":
        return None
    estimate = {"walsh": CsmData.from_idata_walsh, "inati": CsmData.from_idata_inati}[
        method
    ]
    if reference:
        return lambda image: estimate(image[reference])
    return estimate


def trajectory(
    input_path: Path, name: str, pulseq_filename: str | None
) -> KTrajectoryCalculator | KTrajectoryIsmrmrd | None:
    if name == "mr2":
        return None
    if name == "pypulseq" and pulseq_filename:
        return KTrajectoryPulseq(input_path.with_name(Path(pulseq_filename).name))
    if name == "cartesian":
        return KTrajectoryCartesian()
    if name == "ismrmrd":
        return KTrajectoryIsmrmrd()
    raise ValueError(f"Invalid trajectory or missing sequence: {name}")


ParamsT = TypeVar("ParamsT", bound=CommonParams)


def reconstruct(
    input_path: Path,
    params: ParamsT,
    run: Callable[[KData, ParamsT, ReconstructionContext], IData],
    *,
    encoding: Encoding,
    needs_calibration: bool = False,
    postprocess: tuple[Callable, ...] = (),
    progress: Callable[[str, int | None], None] = ReconstructionContext().progress,
) -> IData:
    """Load and prepare one measurement, then run the selected solver."""
    progress("Loading data", None)
    calculator = trajectory(input_path, encoding.trajectory, params.pulseq_filename)
    kdata = KData.from_file(input_path, trajectory=calculator)
    calibration = None
    if encoding.embedded_calibration and (
        params.csm_algorithm == "espirit" or needs_calibration
    ):
        progress("Loading calibration", None)
        calibration = KData.from_file(
            input_path,
            trajectory=calculator,
            acquisition_filter_criterion=is_coil_calibration_acquisition,
        )
    progress("Preprocessing", None)
    noise = None
    if params.prewhitening == "embedded":
        noise = load_noise(input_path)
    elif params.noise_filename:
        noise = load_noise(input_path.with_name(Path(params.noise_filename).name))
    kdata, calibration = preprocess(
        kdata,
        calibration,
        noise=noise,
        compressed_coils=params.compressed_coils,
        device=params.device,
    )
    progress("Reconstructing", None)
    context = ReconstructionContext(calibration, progress)
    # Repeat randomized norm estimates without changing the caller's RNG state.
    devices = [kdata.data.device] if kdata.data.is_cuda else []
    with torch.random.fork_rng(devices=devices):
        torch.default_generator.manual_seed(0)
        if kdata.data.is_cuda:
            torch.cuda.manual_seed(0)
        image = run(kdata, params, context)
        for step in postprocess:
            image = step(image, params, kdata.shape[-4], progress)
    return separate_slice_stacks(image.cpu())


class ReconstructionAlgorithm(ABC, Generic[ParamsT]):
    needs_calibration = False
    name: str
    description: str
    params_model: type[ParamsT]

    @property
    def id(self) -> str:
        return self.params_model.model_validate({}).algorithm

    def requires_calibration(self, params: ParamsT) -> bool:
        return self.needs_calibration

    def __call__(
        self,
        input_path: Path,
        params: CommonParams,
        *,
        encoding: Encoding | None = None,
        progress: Callable[[str, int | None], None] = ReconstructionContext().progress,
    ) -> IData:
        if not isinstance(params, self.params_model):
            raise TypeError(f"{self.id} expects {self.params_model.__name__}")
        return reconstruct(
            input_path,
            params,
            self.run,
            postprocess=params.postprocessing_steps()
            if isinstance(params, AlgorithmParamsBase)
            else (),
            encoding=encoding
            or read_encoding(input_path, params.trajectory_calculator),
            needs_calibration=self.requires_calibration(params),
            progress=progress,
        )

    @abstractmethod
    def run(
        self,
        kdata: KData,
        params: ParamsT,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        """Reconstruct prepared k-space in memory."""
