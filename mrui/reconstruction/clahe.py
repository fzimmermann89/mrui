"""Contrast-limited adaptive histogram equalization for reconstructed images."""

from collections.abc import Callable

import torch
import torch.nn.functional as F
from mr2.data import IData

from mrui.reconstruction.postprocessing import ClaheParams


def clahe(data: torch.Tensor, tile_size: int, clip_limit: float) -> torch.Tensor:
    """Equalize each RSS plane and apply the same gain to all coils."""
    if clip_limit == 1:
        return data
    magnitude = torch.linalg.vector_norm(data, dim=-4, keepdim=True)
    h, w = data.shape[-2:]
    tile = min(tile_size, h, w)
    rows, cols = (h + tile - 1) // tile, (w + tile - 1) // tile
    bins = 256
    y, x = torch.meshgrid(
        (torch.arange(h, device=data.device) + 0.5) * (2 / (rows * tile)) - 1,
        (torch.arange(w, device=data.device) + 0.5) * (2 / (cols * tile)) - 1,
        indexing="ij",
    )
    gains = []
    for planes in magnitude.reshape(-1, h, w).float().split(16):
        peak = planes.amax(dim=(-2, -1), keepdim=True)
        normalized = planes / peak.clamp_min(torch.finfo(planes.dtype).tiny)
        padded = F.pad(
            normalized, (0, cols * tile - w, 0, rows * tile - h), mode="reflect"
        )
        tiles = padded.unfold(1, tile, tile).unfold(2, tile, tile).flatten(-2)
        hist = planes.new_zeros(len(planes), rows, cols, bins)
        hist.scatter_add_(
            -1, (tiles * bins).long().clamp_max(bins - 1), torch.ones_like(tiles)
        )
        hist /= tile**2
        # Redistribute excess in proportion to the space left below the cap.
        cap = clip_limit / bins
        hist.clamp_max_(cap)
        excess = (1 - hist.sum(-1, keepdim=True)).clamp_min(0)
        hist += (cap - hist) * (excess / (clip_limit - 1 + excess))
        # Interpolate between neighboring tiles and intensity bins. Anchor zero at zero.
        cdf = F.pad(hist.cumsum(-1), (1, 0))
        intensity = (2 * normalized - 1) * (bins / (bins + 1))
        grid = torch.stack((intensity, x.expand_as(planes), y.expand_as(planes)), -1)
        mapped = F.grid_sample(
            cdf[:, None], grid[:, None], padding_mode="border", align_corners=False
        )[:, 0, 0]
        gains.append(torch.where(normalized > 0, mapped / normalized, 1))
    return data * torch.cat(gains).reshape_as(magnitude)


@torch.no_grad()
def enhance_contrast(
    image: IData, params: ClaheParams, coils: int, progress: Callable
) -> IData:
    if params.post_equalization == "none":
        return image
    progress("CLAHE", None)
    data = clahe(image.data, params.post_clahe_tile_size, params.post_clahe_clip_limit)
    return IData(data=data, header=image.header)
