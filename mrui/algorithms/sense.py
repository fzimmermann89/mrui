from typing import Literal

from mr2.algorithms.reconstruction import RegularizedIterativeSENSEReconstruction
from mr2.data import IData, KData
from pydantic import Field

from mrui.reconstruction.base import (
    DensityCompensationParams,
    ReconstructionAlgorithm,
    ReconstructionContext,
    coil_sensitivities,
    density_weights,
)


class SenseParams(DensityCompensationParams, frozen=True):
    algorithm: Literal["sense"] = "sense"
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
        reconstruction = RegularizedIterativeSENSEReconstruction(
            kdata,
            dcf=density_weights(kdata, params),
            csm=coil_sensitivities(params.csm_algorithm, context.calibration or kdata),
            n_iterations=params.iterations,
            regularization_weight=kdata.data.real.new_tensor(params.regularization),
        )
        return reconstruction.to(kdata.data.device)(kdata)
