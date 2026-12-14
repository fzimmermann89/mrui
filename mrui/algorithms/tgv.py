from typing import Literal

import torch
from mr2.algorithms.optimizers import pdhg
from mr2.data import IData, KData
from mr2.operators import (
    FiniteDifferenceOp,
    IdentityOp,
    LinearOperatorMatrix,
    SymmetrizedGradientOp,
    ZeroOp,
)
from mr2.operators.functionals import L2NormSquared, L21Norm
from pydantic import Field

from mrui.reconstruction.base import (
    ReconstructionAlgorithm,
    ReconstructionContext,
    RegularizedParams,
)
from mrui.reconstruction.initialization import initial_image


class TgvParams(RegularizedParams, frozen=True):
    algorithm: Literal["tgv"] = "tgv"
    second_order_ratio: float = Field(
        default=2.0,
        ge=0,
        allow_inf_nan=False,
        title="Second-order weight ratio",
        description="Scales the penalty on changes in the image gradient relative to the first-order penalty.",
    )


class TgvAlgorithm(ReconstructionAlgorithm[TgvParams]):
    name = "TGV"
    description = "Second-order total generalized variation preserves edges and smooth intensity changes."
    params_model = TgvParams

    def run(
        self,
        kdata: KData,
        params: TgvParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        op, image, weight, dims = initial_image(context, kdata, params)
        # MRtwo's tgv_reconstruction example, with the scan's encoding in place of the 2D FFT.
        gradient = FiniteDifferenceOp(dims, mode="forward")
        symmetric = SymmetrizedGradientOp(dims, mode="backward")
        zero = ZeroOp()
        operator = LinearOperatorMatrix(
            (
                (op, zero),
                (gradient, -IdentityOp()),
                (zero, symmetric),
            )
        )
        fidelity = 0.5 * L2NormSquared(target=kdata.data)
        first_order = L21Norm(group_dim=0, weight=weight)
        second_order = L21Norm(
            group_dim=(0, 1), weight=weight * params.second_order_ratio
        )

        # Account for non-unitary encoding and 3D gradients when choosing PDHG steps.
        norm = op.operator_norm(torch.randn_like(image), dim=None).amax()
        step = 0.95 / (norm.square() + 8 * len(dims) + 2).sqrt()
        result, _ = pdhg(
            primal_stepsize=step,
            dual_stepsize=step,
            f=fidelity | first_order | second_order,
            g=None,
            operator=operator,
            initial_values=(image, torch.zeros_like(gradient(image)[0])),
            max_iterations=params.iterations,
            callback=lambda status: context.progress(
                "PDHG", status["iteration_number"] + 1
            ),
        )
        return IData.from_tensor_and_kheader(result, kdata.header)
