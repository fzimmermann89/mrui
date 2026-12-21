"""Single-pass denoisers for complex MRI planes."""

from collections.abc import Callable
from math import log
from os import getenv
from pathlib import Path
from tempfile import TemporaryDirectory

import torch
import torch.nn.functional as F
from mr2.nn.nets import SNRAware, UNet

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


def snraware_denoise(
    model: SNRAware, image: torch.Tensor, sigma: torch.Tensor
) -> torch.Tensor:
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


def score_weights() -> Path:
    return Path(
        getenv("MRUI_SCORE_QMRI_WEIGHTS", ".weights/score-qmri.pt")
    ).expanduser()


def score_denoiser(
    sigma: torch.Tensor, kind: int, sharp: bool
) -> Callable[[torch.Tensor], torch.Tensor]:
    """Build the fixed EDM prediction for the five-scale score-qmri EMA checkpoint."""
    path = score_weights()
    if not path.is_file():
        raise FileNotFoundError(
            "Set MRUI_SCORE_QMRI_WEIGHTS to the score-qmri EMA checkpoint (run 829982)."
        )
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    spec = checkpoint["cli_config"]["model"]
    unet = UNet(**spec["unet"]["init_args"])
    embedding = torch.nn.Embedding(14, 64)
    mlp = torch.nn.Sequential(
        torch.nn.Linear(128, 128), torch.nn.SiLU(), torch.nn.Linear(128, 128)
    )
    # Match the original state dict without importing the training framework.
    model = torch.nn.ModuleDict(
        {
            "unet": unet,
            "cond_mlp": torch.nn.ModuleDict({"kind_embed": embedding, "mlp": mlp}),
        }
    )
    model.load_state_dict(checkpoint["ema"]["shadow"])
    model.eval().to(sigma.device)

    # Sigma and contrast are constant for every slice and ADMM update.
    freq = torch.exp(torch.arange(32, device=sigma.device) * (-log(10000) / 31))
    angle = sigma.log() / 4 * freq
    cond = mlp(torch.cat((angle.sin(), angle.cos(), embedding.weight[kind])))
    sigma_data = spec["diffusion"]["sigma_data"]
    denom = sigma.square() + sigma_data**2
    skip = sigma_data**2 / denom
    out = sigma * sigma_data / denom.sqrt()

    def predict(image: torch.Tensor) -> torch.Tensor:
        h, w = image.shape[-2:]
        dy, dx = (-h) % 16, (-w) % 16
        padding = (dx // 2, dx - dx // 2, dy // 2, dy - dy // 2)
        planes = image.reshape(-1, h, w)
        result = []
        for batch in planes.split(4):
            channels = torch.view_as_real(batch).movedim(-1, 1).float()
            padded = F.pad(
                channels, padding, mode="reflect" if min(h, w) > 8 else "replicate"
            )
            raw = unet(padded * denom.rsqrt(), cond=cond.expand(len(batch), -1))
            pred = raw.chunk(2, dim=1)[int(sharp)]
            clean = skip * padded + out * pred
            clean = clean[..., dy // 2 : dy // 2 + h, dx // 2 : dx // 2 + w]
            result.append(torch.complex(clean[:, 0], clean[:, 1]))
        return torch.cat(result).reshape_as(image).to(image.dtype)

    return predict


def make_denoiser(
    denoiser: str,
    noise_percent: float,
    scale: torch.Tensor,
    *,
    coilwise: bool,
    contrast: str,
    output_head: str,
    input_mode: str = "complex",
) -> Callable[[torch.Tensor], torch.Tensor]:
    """Keep the original image scale across slices and solver iterations."""
    sigma = scale.new_tensor(noise_percent / 100, dtype=torch.float32)
    if denoiser == "snraware":
        model = load_snraware().to(scale.device)
        return lambda image: snraware_denoise(model, image, sigma * scale)

    if denoiser != "score-qmri":
        raise ValueError(f"Unknown denoiser: {denoiser}")
    magnitude = input_mode == "magnitude"
    # DatasetKind indices in the score-qmri training checkpoint.
    if magnitude:
        kind = {"t1w": 9, "t2w": 10, "flair": 11, "m0": 13}[contrast]
    elif contrast == "m0":
        kind = 12
    else:
        kind = {"t1w": 0, "t2w": 2, "flair": 4}[contrast] + int(not coilwise)
    predict = score_denoiser(sigma, kind, output_head == "sharp")

    def denoise(image: torch.Tensor) -> torch.Tensor:
        if magnitude:
            image = image.abs().to(image.dtype)
        clean = predict(image / scale) * scale
        if magnitude:
            return clean.real.clamp_min(0).to(image.dtype)
        return clean

    return denoise
