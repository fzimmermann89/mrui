from typing import Literal

from mr2.data import IData, KData

from mrui.reconstruction.base import (
    DensityCompensationParams,
    ReconstructionAlgorithm,
    ReconstructionContext,
)
from mrui.reconstruction.image import reconstruct_images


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
        return reconstruct_images(kdata, params, context)
