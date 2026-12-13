"""Common encoding and intensity scale for regularized reconstructions."""

import torch
from mr2.algorithms.reconstruction import DirectReconstruction
from mr2.data import KData
from mr2.operators import LinearOperator

from mrui.algorithms.base import ReconstructionContext, coil_sensitivities


def encoding(context: ReconstructionContext, kdata: KData, csm: str) -> LinearOperator:
    recon = DirectReconstruction(
        kdata, csm=coil_sensitivities(csm, context.calibration or kdata)
    )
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
