from typing import Literal

from mr2.algorithms.optimizers import pdhg
from mr2.data import IData, KData
from mr2.operators import (
    FiniteDifferenceOp,
    ProximableFunctionalSeparableSum,
)
from mr2.operators.functionals import L2NormSquared, L21Norm

from mrui.reconstruction.base import (
    ReconstructionAlgorithm,
    ReconstructionContext,
    RegularizedParams,
)
from mrui.reconstruction.initialization import initial_image


class TvParams(RegularizedParams, frozen=True):
    algorithm: Literal["tv"] = "tv"


class TvAlgorithm(ReconstructionAlgorithm[TvParams]):
    name = "TV"
    description = "Total variation reduces noise while preserving sharp edges."
    params_model = TvParams

    def run(
        self,
        kdata: KData,
        params: TvParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        op, image, weight, dims = initial_image(context, kdata, params)
        (result,) = pdhg(
            f=ProximableFunctionalSeparableSum(
                L2NormSquared(target=kdata.data), L21Norm(group_dim=0, weight=weight)
            ),
            g=None,
            operator=op % FiniteDifferenceOp(dims),
            initial_values=(image,),
            max_iterations=params.iterations,
            callback=lambda status: context.progress(
                "PDHG", status["iteration_number"] + 1
            ),
        )
        return IData.from_tensor_and_kheader(result, kdata.header)
