"""Reconstruct a series and match independent voxel signals to an MRtwo dictionary."""

from dataclasses import dataclass, replace
from typing import Callable, Literal, Self

import torch
from mr2.data import IData, KData
from mr2.data.IHeader import ImageIdx
from mr2.operators import DictionaryMatchOp
from mr2.operators.models import (
    MOLLI,
    InversionRecovery,
    MonoExponentialDecay,
    SaturationRecovery,
)
from pydantic import Field, model_validator

from mrui.algorithms.images import IMAGES_BY_ID
from mrui.reconstruction.base import (
    AlgorithmParamsBase,
    ReconstructionAlgorithm,
    ReconstructionContext,
)
from mrui.reconstruction.preprocessing import separate_slice_stacks


@dataclass(frozen=True)
class SignalSpec:
    label: str
    model: Callable
    parameter: str
    timing: Literal["te", "ti"] | None
    grid: Literal["decay", "t1"]
    fixed: tuple[str, ...] = ()


SIGNAL_MODELS = {
    "t2": SignalSpec("T2 decay", MonoExponentialDecay, "T2", "te", "decay"),
    "t2star": SignalSpec("T2* decay", MonoExponentialDecay, "T2*", "te", "decay"),
    "inversion": SignalSpec(
        "T1 inversion recovery", InversionRecovery, "T1", "ti", "t1"
    ),
    "saturation": SignalSpec(
        "T1 saturation recovery", SaturationRecovery, "T1", None, "t1"
    ),
    "molli": SignalSpec("T1 MOLLI", MOLLI, "T1", "ti", "t1", ("molli_c",)),
}


class QuantitativeParams(AlgorithmParamsBase, frozen=True, extra="allow"):
    algorithm: Literal["quantitative"] = "quantitative"
    reconstruction: str = Field(
        default="direct_reconstruction",
        title="Image reconstruction",
        json_schema_extra={"enum": list(IMAGES_BY_ID)},
    )
    signal_model: str = Field(
        default="t2",
        json_schema_extra={
            "enum": list(SIGNAL_MODELS),
            "option_labels": {key: spec.label for key, spec in SIGNAL_MODELS.items()},
            "option_fields": {
                key: [f"{spec.grid}_min_ms", f"{spec.grid}_max_ms", *spec.fixed]
                for key, spec in SIGNAL_MODELS.items()
            },
        },
    )
    matching: Literal["magnitude", "complex"] = Field(
        default="magnitude",
        description="Magnitude uses absolute signals. Complex assumes stable phase across frames and uses one coil reference.",
    )
    series_dim: int = Field(
        default=0,
        ge=0,
        title="Series axis",
        description="Zero-based time axis before coils and spatial dimensions. Complete 2D stacks separate into frames and slices.",
    )
    times_ms: str = Field(
        default="",
        title="Acquisition times (ms)",
        description="Comma-separated times in frame order. Leave blank for header TE or TI in contrast order. Enter saturation times explicitly.",
    )
    decay_min_ms: float = Field(
        default=5, gt=0, allow_inf_nan=False, title="Minimum decay time (ms)"
    )
    decay_max_ms: float = Field(
        default=500, gt=0, allow_inf_nan=False, title="Maximum decay time (ms)"
    )
    t1_min_ms: float = Field(
        default=100, gt=0, allow_inf_nan=False, title="Minimum T1 (ms)"
    )
    t1_max_ms: float = Field(
        default=4000, gt=0, allow_inf_nan=False, title="Maximum T1 (ms)"
    )
    samples: int = Field(default=256, ge=2, le=8192, title="Grid samples")
    spacing: Literal["linear", "logarithmic"] = "logarithmic"
    molli_c: float = Field(
        default=1.5,
        gt=0,
        allow_inf_nan=False,
        title="Fixed MOLLI c",
        description="Correction factor c = B/A − 1. The model uses T1* = T1/c.",
    )

    @model_validator(mode="before")
    @classmethod
    def validate_reconstruction(cls, values: dict) -> dict:
        # Keep a flat job and script. Only the selected solver may supply extra fields.
        values = dict(values)
        name = values.get("reconstruction", "direct_reconstruction")
        if name == "direct":  # Early mapping jobs included unused SENSE defaults.
            name = "direct_reconstruction"
            values.pop("iterations", None)
            values.pop("regularization", None)
        if not isinstance(name, str) or name not in IMAGES_BY_ID:
            raise ValueError("Choose a registered image reconstruction")
        model = IMAGES_BY_ID[name].params_model
        options = {
            key: value
            for key, value in values.items()
            if key != "algorithm"
            and (key in model.model_fields or key not in cls.model_fields)
        }
        settings = model.model_validate(options)
        return {
            **values,
            "reconstruction": name,
            **settings.model_dump(exclude={"algorithm"}),
        }

    def image_settings(self) -> AlgorithmParamsBase:
        model = IMAGES_BY_ID[self.reconstruction].params_model
        return model.model_validate(
            self.model_dump(include=set(model.model_fields) - {"algorithm"})
        )

    @model_validator(mode="after")
    def validate_grid(self) -> Self:
        if self.signal_model not in SIGNAL_MODELS:
            raise ValueError("Choose a registered signal model")
        if self.decay_min_ms >= self.decay_max_ms or self.t1_min_ms >= self.t1_max_ms:
            raise ValueError("Grid minimum must be smaller than maximum")
        return self

    @property
    def map_labels(self) -> list[str]:
        parameter = SIGNAL_MODELS[self.signal_model].parameter
        return [f"{parameter} (ms)", "Amplitude (a.u.)", "Relative residual (unitless)"]


def acquisition_times(kdata: KData, params: QuantitativeParams) -> torch.Tensor:
    """Only infer times for a complete, ordered contrast series."""
    axis = params.series_dim
    if axis >= len(kdata.shape) - 4 or kdata.shape[axis] < 2:
        raise ValueError("Choose a series axis with at least two frames")
    count = kdata.shape[axis]
    idx = ImageIdx.from_acqidx(kdata.header.acq_info.idx)
    dim = axis - len(kdata.shape)
    varying = {}
    for name, counter in idx.items():
        if counter.ndim < -dim or counter.size(dim) == 1:
            continue
        rows = counter.movedim(dim, -1).reshape(-1, count)
        if (rows == rows[:, :1]).all():
            continue
        if (
            name == "slice"
            or rows[0].unique().numel() != count
            or (rows != rows[0]).any()
        ):
            raise ValueError("Series axis mixes slices or inconsistent frame indices")
        varying[name] = rows[0]
    if len(varying) > 1:
        raise ValueError("Multiple acquisition counters vary along the series axis")
    if params.times_ms.strip():
        values = [float(t) for t in params.times_ms.split(",")]
        times = torch.tensor(values) / 1000
    else:
        timing = SIGNAL_MODELS[params.signal_model].timing
        if timing is None:
            raise ValueError("Enter saturation times in frame order (ms)")
        contrast = varying.get("contrast")
        if contrast is None or not torch.equal(contrast.cpu(), torch.arange(count)):
            raise ValueError(
                "Enter acquisition times in frame order. Header timing requires ordered contrast indices starting at zero."
            )
        times = torch.as_tensor(getattr(kdata.header, timing)).squeeze()
    if (
        times.shape != (count,)
        or not times.isfinite().all()
        or (times < 0).any()
        or times.unique().numel() < 2
    ):
        raise ValueError(
            f"Provide {count} finite, nonnegative times in frame order (ms), with at least two distinct values"
        )
    return times.to(kdata.data.real)


def match_signals(
    signals: torch.Tensor, times: torch.Tensor, params: QuantitativeParams
) -> torch.Tensor:
    """Fit signals in seconds. Return relaxation (ms), amplitude magnitude and relative residual."""
    spec = SIGNAL_MODELS[params.signal_model]
    lo, hi = (
        (params.decay_min_ms, params.decay_max_ms)
        if spec.grid == "decay"
        else (params.t1_min_ms, params.t1_max_ms)
    )
    bounds = times.new_tensor([lo, hi]) / 1000
    if params.spacing == "logarithmic":
        bounds = bounds.log()
    grid = torch.linspace(
        bounds[0], bounds[1], params.samples, device=times.device, dtype=times.dtype
    )
    if params.spacing == "logarithmic":
        grid = grid.exp()

    model = spec.model(times)
    fixed = [times.new_tensor(getattr(params, key)) for key in spec.fixed]

    def simulate(
        amplitude: torch.Tensor, relaxation: torch.Tensor
    ) -> tuple[torch.Tensor]:
        (curve,) = model(amplitude, *fixed, relaxation)
        return (curve.abs() if params.matching == "magnitude" else curve,)

    # Limit both the similarity matrix and the simulated fits for large volumes.
    batch_size = min(4096, 2**20 // params.samples)
    matcher = DictionaryMatchOp(
        simulate, index_of_scaling_parameter=0, batch_size=batch_size
    )
    matcher.append(times.new_tensor(1), grid)
    maps = []
    for batch in signals.flatten(1).split(batch_size, dim=1):
        if params.matching == "magnitude":
            batch = batch.abs()
        amplitude, relaxation = matcher(batch)
        (fit,) = simulate(amplitude, relaxation)
        norm = torch.linalg.vector_norm(batch, dim=0)
        residual = torch.linalg.vector_norm(batch - fit, dim=0) / norm.clamp_min(
            torch.finfo(norm.dtype).tiny
        )
        values = torch.stack((relaxation * 1000, amplitude.abs(), residual))
        maps.append(torch.where(norm == 0, 0, values))
    return torch.cat(maps, dim=1).reshape(3, *signals.shape[1:])


def map_series(
    kdata: KData,
    params: QuantitativeParams,
    context: ReconstructionContext,
    reconstruct_images: Callable[[KData, ReconstructionContext], IData],
) -> IData:
    kdata = separate_slice_stacks(kdata)
    axis = params.series_dim
    times = acquisition_times(kdata, params)
    complex_fit = params.matching == "complex"
    if complex_fit and params.csm_algorithm == "none" and kdata.shape[-4] > 1:
        raise ValueError("Complex matching requires coil combination or a single coil")
    # A common sensitivity map preserves frame-to-frame sign and phase.
    frame = 0
    if complex_fit and params.csm_algorithm != "none":
        # Avoid estimating sensitivities at a signal null.
        dims = tuple(i for i in range(kdata.data.ndim) if i != axis)
        frame = int(torch.linalg.vector_norm(kdata.data, dim=dims).argmax())
    index = (slice(None),) * axis + (slice(frame, frame + 1),)
    if complex_fit:
        context = replace(context, reference=index)
    image = reconstruct_images(kdata, context)
    # Position can distinguish slices even when the slice counter is absent.
    header = image.header
    dim = axis - len(image.shape)
    for coordinate in header.position.zyx:
        if coordinate.ndim >= -dim and not torch.allclose(
            coordinate, coordinate.narrow(dim, 0, 1), atol=1e-6
        ):
            raise ValueError("Series frames have different image positions")
    rotation = header.orientation.as_matrix()
    if rotation.ndim >= 2 - dim and not torch.allclose(
        rotation, rotation.narrow(dim - 2, 0, 1), atol=1e-4
    ):
        raise ValueError("Series frames have different image orientations")
    context.progress("Matching dictionary", None)
    signals = image.data.expand(image.shape)
    if not complex_fit:
        signals = torch.linalg.vector_norm(signals, dim=-4, keepdim=True)
    maps = match_signals(signals.movedim(axis, 0), times, params)
    header = replace(image[index].header, te=[], ti=[])
    return IData(data=maps.movedim(0, axis), header=header)


class QuantitativeAlgorithm(ReconstructionAlgorithm[QuantitativeParams]):
    name = "Quantitative mapping"
    description = "Reconstruct a series and fit T1, T2 or T2* by dictionary matching."
    params_model = QuantitativeParams

    def requires_calibration(self, params: QuantitativeParams) -> bool:
        return IMAGES_BY_ID[params.reconstruction].needs_calibration

    def run(
        self,
        kdata: KData,
        params: QuantitativeParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        solver = IMAGES_BY_ID[params.reconstruction]
        settings = params.image_settings()
        return map_series(
            kdata, params, context, lambda data, ctx: solver.run(data, settings, ctx)
        )
