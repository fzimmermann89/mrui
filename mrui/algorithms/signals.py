"""Signal models for dictionary matching. Parameter values use the displayed units."""

from math import prod
from typing import TYPE_CHECKING, Annotated, Callable, ClassVar, Literal, Self, Union

import torch
from mr2.operators.models import (
    MOLLI,
    InversionRecovery,
    MonoExponentialDecay,
    SaturationRecovery,
)
from pydantic import BaseModel, Field, PositiveFloat, model_validator


class Grid(BaseModel, frozen=True, extra="forbid", allow_inf_nan=False):
    minimum: float = Field(gt=0)
    maximum: float = Field(gt=0)
    samples: int = Field(default=256, ge=2, le=8192)
    spacing: Literal["linear", "logarithmic"] = "logarithmic"

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.minimum >= self.maximum:
            raise ValueError("Grid minimum must be smaller than maximum")
        return self

    def values(self, like: torch.Tensor) -> torch.Tensor:
        bounds = like.new_tensor([self.minimum, self.maximum])
        logarithmic = self.spacing == "logarithmic"
        if logarithmic:
            bounds = bounds.log()
        values = torch.linspace(
            bounds[0], bounds[1], self.samples, device=like.device, dtype=like.dtype
        )
        return values.exp() if logarithmic else values


class SignalParams(BaseModel, frozen=True, extra="forbid", allow_inf_nan=False):
    model: str
    label: ClassVar[str]
    timing: ClassVar[Literal["te", "ti"] | None]
    operator: ClassVar[Callable]

    @property
    def parameters(self) -> dict[str, Grid | float]:
        return {key: value for key, value in self if key != "model"}

    @property
    def grids(self) -> dict[str, Grid]:
        return {
            key: value
            for key, value in self.parameters.items()
            if isinstance(value, Grid)
        }

    @model_validator(mode="after")
    def check_dictionary(self) -> Self:
        if not self.grids:
            raise ValueError("Select at least one parameter to fit")
        if prod(grid.samples for grid in self.grids.values()) > 65536:
            raise ValueError(
                "Reduce grid samples to at most 65536 parameter combinations"
            )
        return self

    def build(self, times: torch.Tensor) -> Callable:
        # All relaxation times and model delays use the same unit (ms).
        return self.operator(times * 1000)


class T2Params(SignalParams, frozen=True):
    model: Literal["t2"] = "t2"
    label = "T2 decay"
    timing = "te"
    operator = MonoExponentialDecay
    decay_constant: Grid = Field(default=Grid(minimum=5, maximum=500), title="T2 (ms)")


class T2StarParams(SignalParams, frozen=True):
    model: Literal["t2star"] = "t2star"
    label = "T2* decay"
    timing = "te"
    operator = MonoExponentialDecay
    decay_constant: Grid = Field(default=Grid(minimum=5, maximum=500), title="T2* (ms)")


class InversionParams(SignalParams, frozen=True):
    model: Literal["inversion"] = "inversion"
    label = "T1 inversion recovery"
    timing = "ti"
    operator = InversionRecovery
    t1: Grid = Field(default=Grid(minimum=100, maximum=4000), title="T1 (ms)")


class SaturationParams(SignalParams, frozen=True):
    model: Literal["saturation"] = "saturation"
    label = "T1 saturation recovery"
    timing = None
    operator = SaturationRecovery
    t1: Grid = Field(default=Grid(minimum=100, maximum=4000), title="T1 (ms)")


class MOLLIParams(SignalParams, frozen=True):
    model: Literal["molli"] = "molli"
    label = "T1 MOLLI"
    timing = "ti"
    operator = MOLLI
    t1: Grid | PositiveFloat = Field(
        default=Grid(minimum=100, maximum=4000),
        title="T1 (ms)",
        json_schema_extra={"fixed": 1000.0},
    )
    c: Grid | PositiveFloat = Field(
        default=1.5,
        title="MOLLI c (unitless)",
        description="Correction factor c = B/A − 1. The model uses T1* = T1/c.",
        json_schema_extra={
            "grid": Grid(
                minimum=0.8, maximum=2, samples=40, spacing="linear"
            ).model_dump()
        },
    )


SIGNAL_MODELS = (T2Params, T2StarParams, InversionParams, SaturationParams, MOLLIParams)
if TYPE_CHECKING:
    SignalModel = SignalParams
else:
    SignalModel = Annotated[Union[SIGNAL_MODELS], Field(discriminator="model")]
