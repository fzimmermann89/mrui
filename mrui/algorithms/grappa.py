from typing import Literal

from mr2.algorithms.reconstruction import GrappaReconstruction
from mr2.data import IData, KData
from pydantic import Field

from mrui.algorithms.base import (
    AlgorithmParamsBase,
    ReconstructionAlgorithm,
    ReconstructionTask,
)


class GrappaParams(AlgorithmParamsBase, frozen=True):
    algorithm: Literal["grappa"] = "grappa"
    kernel_radius: int = Field(
        default=2,
        ge=1,
        le=4,
        title="Kernel radius",
        description="A radius of 2 uses 5 samples per axis.",
    )
    regularization: float = Field(default=0.01, ge=0, allow_inf_nan=False)


class GrappaAlgorithm(ReconstructionAlgorithm[GrappaParams]):
    needs_calibration = True
    name = "GRAPPA"
    description = (
        "Fills missing Cartesian samples using fully sampled central calibration data."
    )
    params_model = GrappaParams

    def run(
        self, task: ReconstructionTask, kdata: KData, params: GrappaParams
    ) -> IData:
        width = 2 * params.kernel_radius + 1
        kernel = (1 if kdata.header.encoding_matrix.z == 1 else width, width, width)
        recon = GrappaReconstruction(
            kdata,
            (task.calibration or kdata).acs(),
            kernel,
            regularization=params.regularization,
            csm=params.csm_algorithm.resolve(task.calibration or kdata),
        )
        return recon(kdata)
