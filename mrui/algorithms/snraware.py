"""Plug-and-play ADMM using the thesis SNRAware-small inference convention."""

from os import getenv
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import torch
import torch.nn.functional as F
from mr2.algorithms.optimizers import cg
from mr2.data import IData, KData
from mr2.nn.nets import SNRAware
from pydantic import Field

from mrui.reconstruction.base import (
    AlgorithmParamsBase,
    ReconstructionAlgorithm,
    ReconstructionContext,
)
from mrui.reconstruction.initialization import encoding, image_scale


class SnrAwareParams(AlgorithmParamsBase, frozen=True):
    algorithm: Literal["snraware"] = "snraware"
    iterations: int = Field(
        default=3,
        ge=1,
        title="ADMM iterations",
        description="Each iteration denoises the image and fits it back to the measured data.",
    )
    noise_percent: float = Field(
        default=2.0,
        ge=0.001,
        allow_inf_nan=False,
        title="Noise level (%)",
        description="Noise as a percentage of the initial image’s 99th percentile magnitude. Higher values increase denoising.",
    )


TILE, OVERLAP = 64, 16
STRIDE = TILE - OVERLAP


def load_snraware() -> SNRAware:
    """Load converted weights or cache the verified Microsoft checkpoint in MRtwo format."""
    path = Path(
        getenv("MRUI_SNRAWARE_WEIGHTS", ".weights/snraware_small.pt")
    ).expanduser()
    model = SNRAware(variant="small")
    if path.is_file():
        model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
        return model.eval()

    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        checkpoint = Path(directory) / "snraware_small_model.pts"
        torch.hub.download_url_to_file(
            "https://huggingface.co/microsoft/SNRAware/resolve/"
            "2e42c3d3581fabb9b7472f65b04417ae9112a368/small/snraware_small_model.pts",
            str(checkpoint),
            hash_prefix="08a78f0e61e7657356edfa6f37f1e3e97b6fa380fe41a357584e05123d7caed5",
            progress=False,
        )
        source = torch.jit.load(str(checkpoint), map_location="cpu")
        model.load_state_dict(model.convert_state_dict(source.state_dict()))
        converted = Path(directory) / "snraware_small.pt"
        torch.save(model.state_dict(), converted)
        converted.replace(path)
    return model.eval()


def _indices(size: int, device: torch.device) -> torch.Tensor:
    # Symmetric padding includes the boundary pixel, unlike torch's reflect.
    i = torch.arange(-OVERLAP, size + (-size) % STRIDE, device=device) % (2 * size)
    return torch.where(i < size, i, 2 * size - i - 1)


def denoise(model: SNRAware, image: torch.Tensor, sigma: torch.Tensor) -> torch.Tensor:
    """Pack each plane as a sequence of overlapping patches with g = 1."""
    h, w = image.shape[-2:]
    rows, cols = _indices(h, image.device), _indices(w, image.device)
    ramp = torch.arange(1, TILE + 1, device=image.device).float()
    ramp = torch.minimum(ramp, ramp.flip(0)).clamp_max(OVERLAP) / OVERLAP
    weights = (ramp[:, None] * ramp).flatten()[:, None]
    shape = (rows.numel(), cols.numel())
    count = ((shape[0] - OVERLAP) // STRIDE) * ((shape[1] - OVERLAP) // STRIDE)
    total = F.fold(weights.expand(-1, count), shape, TILE, stride=STRIDE)
    planes = []
    for plane in image.reshape(-1, h, w):
        padded = (plane / sigma).index_select(0, rows).index_select(1, cols)
        channels = torch.stack(
            (padded.real, padded.imag, torch.ones_like(padded.real))
        ).float()
        patches = F.unfold(channels, TILE, stride=STRIDE).view(3, TILE, TILE, count)
        output = model(patches.permute(0, 3, 1, 2).unsqueeze(0).contiguous())
        values = output[0].permute(0, 2, 3, 1).reshape(2, -1, count)
        merged = (
            F.fold((values * weights).flatten(0, 1), shape, TILE, stride=STRIDE) / total
        )
        restored = merged[:, OVERLAP : OVERLAP + h, OVERLAP : OVERLAP + w]
        planes.append(torch.complex(restored[0], restored[1]) * sigma)
    return torch.stack(planes).reshape_as(image).to(image.dtype)


class SnrAwareAlgorithm(ReconstructionAlgorithm[SnrAwareParams]):
    name = "Plug-and-play (SNRAware-small)"
    description = "Alternates data consistency with pretrained denoising of each complex image plane."
    params_model = SnrAwareParams

    @torch.no_grad()
    def run(
        self,
        kdata: KData,
        params: SnrAwareParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        model = load_snraware().to(kdata.data.device)

        op = encoding(context, kdata, params.csm_algorithm)
        (rhs,) = op.H(kdata.data)
        rho = 0.1
        system = op.gram + rho
        # The thesis starts and ends with a data-consistent CG solve.
        (x,) = cg(system, rhs, max_iterations=30, tolerance=1e-6)
        sigma = image_scale(x) * (params.noise_percent / 100)
        u = torch.zeros_like(x)
        for iteration in range(1, params.iterations + 1):
            context.progress("ADMM", iteration)
            z = denoise(model, x + u, sigma)
            (x,) = cg(
                system,
                rhs + rho * (z - u),
                initial_value=x,
                max_iterations=30,
                tolerance=1e-6,
            )
            u = u + x - z
        return IData.from_tensor_and_kheader(x, kdata.header)
