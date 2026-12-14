from typing import Literal

from mr2.data import IData, KData
from pydantic import Field

from mrui.reconstruction.base import (
    DensityCompensationParams,
    ReconstructionAlgorithm,
    ReconstructionContext,
)
from mrui.reconstruction.image import reconstruct_images


class SenseSettings(DensityCompensationParams, frozen=True):
    regularization: float = Field(
        default=0.01,
        title="Regularization (λ)",
        ge=0,
        allow_inf_nan=False,
        description="Higher values suppress noise but can reduce fine detail. Zero disables Tikhonov regularization.",
    )
    iterations: int = Field(
        default=10,
        ge=1,
        description="Maximum number of solver steps. More steps can improve convergence but take longer.",
    )


class SenseParams(SenseSettings, frozen=True):
    algorithm: Literal["sense"] = "sense"


class SenseAlgorithm(ReconstructionAlgorithm[SenseParams]):
    name = "Iterative SENSE"
    description = "Uses Tikhonov regularization to control noise amplification."
    params_model = SenseParams

    def run(
        self,
        kdata: KData,
        params: SenseParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        return reconstruct_images(
            kdata,
            params,
            context,
            iterations=params.iterations,
            regularization=params.regularization,
        )
