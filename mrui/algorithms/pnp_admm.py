"""Plug-and-play ADMM with a fixed denoiser scale."""

from typing import Literal

import torch
from mr2.algorithms.optimizers import cg
from mr2.data import IData, KData
from pydantic import Field

from mrui.reconstruction.base import (
    AlgorithmParamsBase,
    ReconstructionAlgorithm,
    ReconstructionContext,
)
from mrui.reconstruction.denoising import make_denoiser
from mrui.reconstruction.initialization import encoding
from mrui.reconstruction.postprocessing import (
    Contrast,
    NoisePercent,
    OutputHead,
    denoiser_labels,
)
from mrui.reconstruction.preprocessing import image_scale


class PnPParams(AlgorithmParamsBase, frozen=True):
    algorithm: Literal["pnp_admm"] = "pnp_admm"
    denoiser: Literal["snraware", "score-qmri"] = Field(
        default="snraware",
        json_schema_extra={"labels": denoiser_labels},
        description="Apply this denoiser to the complex image at every ADMM step.",
    )
    noise_percent: NoisePercent = 2.0
    contrast: Contrast = Field(
        default="t2w", json_schema_extra={"visible_when": {"denoiser": ["score-qmri"]}}
    )
    output_head: OutputHead = Field(
        default="sharp",
        json_schema_extra={"visible_when": {"denoiser": ["score-qmri"]}},
    )
    iterations: int = Field(
        default=3,
        ge=1,
        title="ADMM iterations",
        description="Each iteration denoises the image and fits it back to the measured data.",
    )
    rho: float = Field(
        default=0.1,
        gt=0,
        allow_inf_nan=False,
        title="ADMM penalty (ρ)",
        description="Higher values give more weight to the denoiser during the data fit.",
    )
    cg_iterations: int = Field(
        default=30,
        ge=1,
        title="CG iterations",
        description="Maximum steps in each data consistency solve.",
    )
    cg_tolerance: float = Field(
        default=1e-6,
        ge=0,
        allow_inf_nan=False,
        lt=1,
        title="CG tolerance",
        description="Relative residual tolerance for each CG solve.",
    )


class PnPAlgorithm(ReconstructionAlgorithm[PnPParams]):
    name = "PnP-ADMM"
    description = "Alternates data consistency with pretrained denoising of each complex image plane."
    params_model = PnPParams

    @torch.no_grad()
    def run(
        self,
        kdata: KData,
        params: PnPParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        op = encoding(context, kdata, params.csm_algorithm)
        (rhs,) = op.H(kdata.data)
        rho = params.rho
        system = op.gram + rho

        def solve(b: torch.Tensor, initial: torch.Tensor | None = None) -> torch.Tensor:
            (result,) = cg(
                system,
                b,
                initial_value=initial,
                max_iterations=params.cg_iterations,
                tolerance=params.cg_tolerance * float(b.norm()),
            )
            return result

        x = solve(rhs)
        denoise = make_denoiser(
            params.denoiser,
            params.noise_percent,
            image_scale(x),
            coilwise=kdata.shape[-4] == 1 or x.shape[-4] > 1,
            contrast=params.contrast,
            output_head=params.output_head,
        )
        u = torch.zeros_like(x)
        for iteration in range(1, params.iterations + 1):
            context.progress("ADMM", iteration)
            z = denoise(x + u)
            x = solve(rhs + rho * (z - u), x)
            u = u + x - z
        return IData.from_tensor_and_kheader(x, kdata.header)
