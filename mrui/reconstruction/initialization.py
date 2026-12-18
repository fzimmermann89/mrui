"""Build the encoding operator, estimate image scale and initialize iterative solvers."""

import torch
from mr2.algorithms.optimizers import cg
from mr2.algorithms.reconstruction import DirectReconstruction
from mr2.data import KData
from mr2.operators import LinearOperator

from mrui.reconstruction.base import (
    ReconstructionContext,
    RegularizedParams,
    coil_sensitivities,
)


def encoding(context: ReconstructionContext, kdata: KData, csm: str) -> LinearOperator:
    recon = DirectReconstruction(kdata, csm=coil_sensitivities(csm, kdata, context))
    if recon.csm_op is None:
        return recon.fourier_op
    return recon.fourier_op @ recon.csm_op


def image_scale(image: torch.Tensor) -> torch.Tensor:
    """Reference intensity in scanner units, shared across slices and contrasts."""
    values = image.abs().flatten()
    return (
        values[:: 1 + values.numel() // 1_000_000]
        .quantile(0.99)
        .clamp_min(torch.finfo(values.dtype).eps)
    )


def initial_image(
    context: ReconstructionContext, kdata: KData, params: RegularizedParams
):
    op = encoding(context, kdata, params.csm_algorithm)
    (rhs,) = op.H(kdata.data)
    # MRtwo takes an absolute tolerance. Scale it to the initial residual.
    tolerance = params.cg_tolerance * float(rhs.norm())
    (image,) = cg(op.gram, rhs, max_iterations=5, tolerance=tolerance)
    dims = (-2, -1) if image.shape[-3] == 1 else (-3, -2, -1)
    return op, image, params.regularization * image_scale(image), dims
