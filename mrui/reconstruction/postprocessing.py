"""Optional image processing after reconstruction and before quantitative fitting."""

from collections.abc import Callable
from typing import Annotated, Literal

import torch
from mr2.data import IData
from pydantic import BaseModel, Field, JsonValue

from mrui.reconstruction.denoising import make_denoiser
from mrui.reconstruction.preprocessing import image_scale

denoiser_labels: dict[str, JsonValue] = {
    "snraware": "SNRAware-small",
    "score-qmri": "score-qmri",
}
NoisePercent = Annotated[
    float,
    Field(
        ge=0.001,
        allow_inf_nan=False,
        title="Noise level (%)",
        description="Noise as a percentage of the image’s 99th percentile magnitude. Higher values increase denoising.",
    ),
]
Contrast = Annotated[
    Literal["t2w", "t1w", "flair", "m0"],
    Field(
        title="Contrast",
        description="Select the acquired image contrast for score-qmri conditioning.",
        json_schema_extra={
            "labels": {
                "t1w": "T1-weighted",
                "t2w": "T2-weighted",
                "flair": "FLAIR",
                "m0": "M0",
            }
        },
    ),
]
OutputHead = Annotated[
    Literal["standard", "sharp"],
    Field(
        title="Output",
        description="Standard uses the main EDM prediction. Sharp uses the auxiliary head trained with SSIM and L1.",
    ),
]


class PostprocessingParams(BaseModel, frozen=True):
    post_denoiser: Literal["none", "snraware", "score-qmri"] = Field(
        default="none",
        title="Denoiser",
        description="Denoise each reconstructed image plane once, before any quantitative fit.",
        json_schema_extra={"labels": denoiser_labels},
    )
    post_noise_percent: NoisePercent = Field(
        default=2.0,
        json_schema_extra={
            "visible_when": {"post_denoiser": ["snraware", "score-qmri"]}
        },
    )
    post_contrast: Contrast = Field(
        default="t2w",
        json_schema_extra={"visible_when": {"post_denoiser": ["score-qmri"]}},
    )
    post_input_mode: Literal["complex", "magnitude"] = Field(
        default="complex",
        title="Denoiser input",
        description="Complex preserves phase. Magnitude discards phase before denoising.",
        json_schema_extra={"visible_when": {"post_denoiser": ["score-qmri"]}},
    )
    post_output_head: OutputHead = Field(
        default="sharp",
        json_schema_extra={"visible_when": {"post_denoiser": ["score-qmri"]}},
    )


@torch.no_grad()
def postprocess(
    image: IData,
    params: PostprocessingParams,
    coils: int,
    progress: Callable[[str, int | None], None],
) -> IData:
    if params.post_denoiser == "none":
        return image
    progress("Denoising", None)
    denoise = make_denoiser(
        params.post_denoiser,
        params.post_noise_percent,
        image_scale(image.data),
        coilwise=coils == 1 or image.data.shape[-4] > 1,
        contrast=params.post_contrast,
        input_mode=params.post_input_mode,
        output_head=params.post_output_head,
    )
    return IData(data=denoise(image.data), header=image.header)
