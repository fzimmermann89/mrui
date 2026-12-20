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
    image_scale,
)
from mrui.reconstruction.denoising import make_denoiser
from mrui.reconstruction.initialization import encoding


class PnPParams(AlgorithmParamsBase, frozen=True):
    algorithm: Literal["pnp_admm"] = "pnp_admm"
    denoiser: Literal["snraware", "score-qmri"] = Field(
        default="snraware",
        description="Apply this denoiser to the complex image at every ADMM step.",
    )
    input_mode: Literal["complex"] = "complex"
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
        title="CG tolerance",
        description="Absolute residual tolerance for each CG solve.",
    )


class PnPAlgorithm(ReconstructionAlgorithm[PnPParams]):
    postprocessing = False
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
        # The thesis starts and ends with a data-consistent CG solve.
        (x,) = cg(
            system,
            rhs,
            max_iterations=params.cg_iterations,
            tolerance=params.cg_tolerance,
        )
        denoise = make_denoiser(
            params,
            image_scale(x),
            kdata.shape[-4] == 1 or params.csm_algorithm == "none",
        )
        u = torch.zeros_like(x)
        for iteration in range(1, params.iterations + 1):
            context.progress("ADMM", iteration)
            z = denoise(x + u)
            (x,) = cg(
                system,
                rhs + rho * (z - u),
                initial_value=x,
                max_iterations=params.cg_iterations,
                tolerance=params.cg_tolerance,
            )
            u = u + x - z
        return IData.from_tensor_and_kheader(x, kdata.header)
