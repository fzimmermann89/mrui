"""Reconstruct a series and match independent voxel signals to an MRtwo dictionary."""

from dataclasses import replace
from math import prod
from typing import Callable, Literal, Self

import torch
from mr2.data import IData, KData
from mr2.data.IHeader import ImageIdx
from mr2.operators import DictionaryMatchOp
from pydantic import Field, model_validator

from mrui.algorithms.images import IMAGES_BY_ID
from mrui.algorithms.signals import SignalModel, T2Params
from mrui.reconstruction.base import (
    AlgorithmParamsBase,
    ReconstructionAlgorithm,
    ReconstructionContext,
)
from mrui.reconstruction.preprocessing import separate_slice_stacks


def checked_times(times: torch.Tensor, fitted: int) -> torch.Tensor:
    if (
        not times.isfinite().all()
        or (times < 0).any()
        or times.unique().numel() <= fitted
    ):
        raise ValueError(
            f"Provide finite, nonnegative times with at least {fitted + 1} distinct values"
        )
    return times


def parse_times_ms(text: str, fitted: int) -> torch.Tensor:
    try:
        values = [float(t) for t in text.split(",")]
    except ValueError as exc:
        raise ValueError(
            "Enter comma-separated acquisition times in ms, for example 10,20,40"
        ) from exc
    return checked_times(torch.tensor(values) / 1000, fitted)


class QuantitativeParams(AlgorithmParamsBase, frozen=True, extra="allow"):
    algorithm: Literal["quantitative"] = "quantitative"
    reconstruction: str = Field(
        default="direct_reconstruction",
        title="Image reconstruction",
        json_schema_extra={"enum": list(IMAGES_BY_ID)},
    )
    signal_model: SignalModel = T2Params()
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

    @model_validator(mode="before")
    @classmethod
    def validate_settings(cls, values: object) -> object:
        if not isinstance(values, dict):
            return values
        name = values.get("reconstruction", "direct_reconstruction")
        if not isinstance(name, str) or name not in IMAGES_BY_ID:
            raise ValueError("Choose a registered image reconstruction")
        # Read jobs saved before per-model grids were introduced.
        if isinstance(values.get("signal_model"), str) and "samples" in values:
            values = cls.upgrade_signal_settings(values.copy())

        # Only the selected solver may supply extra fields in the flat job settings.
        model = IMAGES_BY_ID[name].params_model
        options = {
            key: value
            for key, value in values.items()
            if key != "algorithm"
            and (key in model.model_fields or key not in cls.model_fields)
        }
        settings = model.model_validate(options)
        return {**values, **settings.model_dump(exclude={"algorithm"})}

    @staticmethod
    def upgrade_signal_settings(values: dict) -> dict:
        name = values["signal_model"]
        signal = {"model": name}
        decay = name in ("t2", "t2star")
        prefix = "decay" if decay else "t1"
        signal["decay_constant" if decay else "t1"] = {
            "minimum": values.get(f"{prefix}_min_ms"),
            "maximum": values.get(f"{prefix}_max_ms"),
            "samples": values.pop("samples"),
            "spacing": values.pop("spacing", "logarithmic"),
        }
        for key in ("decay_min_ms", "decay_max_ms", "t1_min_ms", "t1_max_ms"):
            values.pop(key, None)
        c = values.pop("molli_c", None)
        if name == "molli" and c is not None:
            signal["c"] = c
        values["signal_model"] = signal
        return values

    def image_settings(self) -> AlgorithmParamsBase:
        model = IMAGES_BY_ID[self.reconstruction].params_model
        return model.model_validate(
            self.model_dump(include=set(model.model_fields) - {"algorithm"})
        )

    @model_validator(mode="after")
    def validate_mapping(self) -> Self:
        if self.times_ms.strip():
            parse_times_ms(self.times_ms, len(self.signal_model.grids))
        elif self.signal_model.timing is None:
            raise ValueError("Enter saturation times in frame order (ms)")
        return self

    @property
    def map_labels(self) -> list[str]:
        fields = type(self.signal_model).model_fields
        names = [fields[key].title or key for key in self.signal_model.grids]
        return [*names, "Amplitude (a.u.)", "Relative residual (unitless)"]


def series_contrasts(kdata: KData, axis: int) -> torch.Tensor | None:
    """Reject mixed series and return the contrast order if this is a contrast axis."""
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
    return varying.get("contrast")


def acquisition_times(kdata: KData, params: QuantitativeParams) -> torch.Tensor:
    """Only infer times for a complete, ordered contrast series."""
    contrast = series_contrasts(kdata, params.series_dim)
    count = kdata.shape[params.series_dim]
    if params.times_ms.strip():
        times = parse_times_ms(params.times_ms, len(params.signal_model.grids))
    else:
        timing = params.signal_model.timing
        if timing is None:
            raise ValueError("Enter saturation times in frame order (ms)")
        if contrast is None or not torch.equal(contrast.cpu(), torch.arange(count)):
            raise ValueError(
                "Enter acquisition times in frame order. Header timing requires ordered contrast indices starting at zero."
            )
        times = checked_times(
            torch.as_tensor(getattr(kdata.header, timing)).squeeze(),
            len(params.signal_model.grids),
        )
    if times.shape != (count,):
        raise ValueError(f"Provide {count} acquisition times in frame order (ms)")
    return times.to(kdata.data.real)


def match_signals(
    signals: torch.Tensor, times: torch.Tensor, params: QuantitativeParams
) -> torch.Tensor:
    """Return fitted parameters in declaration order, amplitude and relative residual."""
    signal = params.signal_model
    model = signal.build(times)
    grids = signal.grids
    fixed = {
        key: times.new_tensor(value)
        for key, value in signal.parameters.items()
        if key not in grids
    }
    entries = prod(grid.samples for grid in grids.values())

    def simulate(amplitude: torch.Tensor, *values: torch.Tensor) -> tuple[torch.Tensor]:
        fitted = dict(zip(grids, values, strict=True))
        (curve,) = model(amplitude, **fixed, **fitted)
        return (curve.abs() if params.matching == "magnitude" else curve,)

    # Limit both the similarity matrix and the simulated fits for large volumes.
    batch_size = min(4096, 2**20 // entries)
    matcher = DictionaryMatchOp(
        simulate, index_of_scaling_parameter=0, batch_size=batch_size
    )
    axes = [grid.values(times) for grid in grids.values()]
    matcher.append(times.new_tensor(1), *torch.meshgrid(*axes, indexing="ij"))
    maps = []
    for batch in signals.flatten(1).split(batch_size, dim=1):
        if params.matching == "magnitude":
            batch = batch.abs()
        amplitude, *fitted = matcher(batch)
        (fit,) = simulate(amplitude, *fitted)
        norm = torch.linalg.vector_norm(batch, dim=0)
        residual = torch.linalg.vector_norm(batch - fit, dim=0) / norm.clamp_min(
            torch.finfo(norm.dtype).tiny
        )
        values = torch.stack((*fitted, amplitude.abs(), residual))
        maps.append(torch.where(norm == 0, 0, values))
    return torch.cat(maps, dim=1).reshape(len(grids) + 2, *signals.shape[1:])


def map_series(
    kdata: KData,
    params: QuantitativeParams,
    context: ReconstructionContext,
    reconstruct_images: Callable[[KData, ReconstructionContext], IData],
) -> IData:
    kdata = separate_slice_stacks(kdata)
    if context.calibration is not None:
        context = replace(
            context, calibration=separate_slice_stacks(context.calibration)
        )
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
        context = replace(context, csm_reference=index)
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
