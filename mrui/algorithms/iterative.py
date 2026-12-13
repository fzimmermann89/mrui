"""Common encoding and intensity scale for regularized reconstructions."""

import torch
from mr2.algorithms.reconstruction import DirectReconstruction
from mr2.data import KData
from mr2.operators import LinearOperator

from mrui.algorithms.base import CsmAlgorithm, ReconstructionTask


def encoding(
    task: ReconstructionTask, kdata: KData, csm: CsmAlgorithm
) -> LinearOperator:
    recon = DirectReconstruction(kdata, csm=csm.resolve(task.calibration or kdata))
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
