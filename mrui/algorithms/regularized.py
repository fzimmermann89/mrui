"""Wavelet, TV and TGV reconstructions via PDHG."""

from typing import Literal

import torch
from mr2.algorithms.optimizers import cg, pdhg
from mr2.data import IData, KData
from mr2.operators import (
    FiniteDifferenceOp,
    IdentityOp,
    LinearOperatorMatrix,
    ProximableFunctionalSeparableSum,
    SymmetrizedGradientOp,
    WaveletOp,
    ZeroOp,
    ZeroPadOp,
)
from mr2.operators.functionals import L1Norm, L2NormSquared, L21Norm
from pydantic import Field

from mrui.algorithms.base import (
    AlgorithmParamsBase,
    ReconstructionAlgorithm,
    ReconstructionContext,
)
from mrui.algorithms.iterative import encoding, image_scale


class RegularizedParams(AlgorithmParamsBase, frozen=True):
    regularization: float = Field(
        default=0.005,
        ge=0,
        allow_inf_nan=False,
        description="Higher values favor a sparser or smoother image. Reduce the weight to preserve more fine detail.",
    )
    iterations: int = Field(
        default=60,
        ge=1,
        description="Number of PDHG updates. Increase if the reconstruction has not converged.",
    )


class WaveletParams(RegularizedParams, frozen=True):
    algorithm: Literal["wavelet"] = "wavelet"


class TvParams(RegularizedParams, frozen=True):
    algorithm: Literal["tv"] = "tv"


class TgvParams(RegularizedParams, frozen=True):
    algorithm: Literal["tgv"] = "tgv"
    second_order_ratio: float = Field(
        default=2.0,
        ge=0,
        allow_inf_nan=False,
        title="Second-order weight ratio",
        description="Scales the penalty on changes in the image gradient relative to the first-order penalty.",
    )


def initial_image(
    context: ReconstructionContext, kdata: KData, params: RegularizedParams
):
    op = encoding(context, kdata, params.csm_algorithm)
    (rhs,) = op.H(kdata.data)
    (image,) = cg(op.gram, rhs, max_iterations=5, tolerance=0)
    dims = (-2, -1) if image.shape[-3] == 1 else (-3, -2, -1)
    return op, image, params.regularization * image_scale(image), dims


class WaveletAlgorithm(ReconstructionAlgorithm[WaveletParams]):
    name = "Wavelet"
    description = "Promotes sparse wavelet coefficients in each slice or 3D volume."
    params_model = WaveletParams

    def run(
        self,
        kdata: KData,
        params: WaveletParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        op, image, weight, dims = initial_image(context, kdata, params)
        shape = image.shape[-len(dims) :]
        padded = tuple(n + n % 2 for n in shape)
        wavelet = WaveletOp(padded, dims, wavelet_name="db2") @ ZeroPadOp(
            dims, shape, padded
        )
        (result,) = pdhg(
            f=ProximableFunctionalSeparableSum(
                L2NormSquared(target=kdata.data), L1Norm(weight=weight)
            ),
            g=None,
            operator=op % wavelet,
            initial_values=(image,),
            max_iterations=params.iterations,
            callback=lambda status: context.progress(
                "PDHG", status["iteration_number"] + 1
            ),
        )
        return IData.from_tensor_and_kheader(result, kdata.header)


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
