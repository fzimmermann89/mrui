from typing import Literal

from mr2.algorithms.reconstruction import DirectReconstruction
from mr2.data import IData, KData

from mrui.algorithms.base import (
    DensityCompensationParams,
    ReconstructionAlgorithm,
    ReconstructionTask,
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
        self, task: ReconstructionTask, kdata: KData, params: DirectReconstructionParams
    ) -> IData:
        reconstruction = DirectReconstruction(
            kdata,
            dcf=params.density_weights(kdata),
            csm=params.csm_algorithm.resolve(task.calibration or kdata),
        )
        return reconstruction.to(kdata.data.device)(kdata)
