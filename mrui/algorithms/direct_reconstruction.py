from typing import Literal

from mr2.algorithms.reconstruction import DirectReconstruction
from mr2.data import IData, KData

from mrui.reconstruction.base import (
    DensityCompensationParams,
    ReconstructionAlgorithm,
    ReconstructionContext,
    coil_sensitivities,
    density_weights,
)


class DirectReconstructionParams(DensityCompensationParams, frozen=True):
    algorithm: Literal["direct_reconstruction"] = "direct_reconstruction"


class DirectReconstructionAlgorithm(
    ReconstructionAlgorithm[DirectReconstructionParams]
):
    name = "Direct reconstruction"
    description = "Uses the adjoint Fourier transform with optional coil combination."
    params_model = DirectReconstructionParams

    def run(
        self,
        kdata: KData,
        params: DirectReconstructionParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        reconstruction = DirectReconstruction(
            kdata,
            dcf=density_weights(kdata, params),
            csm=coil_sensitivities(params.csm_algorithm, context.calibration or kdata),
        )
        return reconstruction.to(kdata.data.device)(kdata)
