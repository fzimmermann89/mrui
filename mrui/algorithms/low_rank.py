"""Global and local low-rank reconstruction of image series."""

from typing import Literal

from mr2.algorithms.reconstruction import LowRankReconstruction
from mr2.data import IData, KData
from pydantic import Field

from mrui.reconstruction.base import (
    DensityCompensationParams,
    ReconstructionAlgorithm,
    ReconstructionContext,
    coil_sensitivities,
    density_weights,
)
from mrui.reconstruction.preprocessing import image_scale, separate_slice_stacks


class LowRankParams(DensityCompensationParams, frozen=True):
    algorithm: Literal["low_rank"] = "low_rank"
    mode: Literal["global", "local"] = Field(
        default="global",
        description="Global shares structure across the full image. Local compares corresponding patches across frames.",
    )
    series_dim: int = Field(
        default=0,
        ge=0,
        title="Series axis",
        description="Zero-based axis of frames, echoes or contrasts before the coil and spatial axes. Slices stay independent.",
    )
    patch_size: int = Field(
        default=8,
        ge=1,
        title="Local patch size",
        json_schema_extra={"visible_when": {"mode": ["local"]}},
        description="Side length in pixels for 2D patches or voxels for 3D patches. Only used in Local mode.",
    )
    stride: int = Field(
        default=0,
        ge=0,
        title="Local patch stride",
        json_schema_extra={"visible_when": {"mode": ["local"]}},
        description="Zero uses disjoint patches. Smaller steps increase overlap and may require less regularization.",
    )
    regularization: float = Field(
        default=0.02,
        ge=0,
        allow_inf_nan=False,
        description="Nuclear norm weight relative to the 99th percentile of the direct image magnitude. Retune when changing patch size or overlap.",
    )
    iterations: int = Field(
        default=60, ge=1, description="Maximum number of PDHG iterations."
    )


class LowRankAlgorithm(ReconstructionAlgorithm[LowRankParams]):
    name = "Low rank"
    description = "Reconstruct related frames, echoes or contrasts together, globally or in local patches."
    params_model = LowRankParams

    def run(
        self,
        kdata: KData,
        params: LowRankParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        kdata = separate_slice_stacks(kdata)
        axis = params.series_dim
        if axis >= len(kdata.shape) - 4 or kdata.shape[axis] < 2:
            raise ValueError(
                "Select a series axis with at least two frames, echoes or contrasts."
            )
        slices = kdata.header.acq_info.idx.slice
        if (slices != slices.narrow(axis, 0, 1)).any():
            raise ValueError(
                "The series axis mixes different slices. Select a frame, echo or contrast axis."
            )

        patch = stride = None
        if params.mode == "local":
            ndim = 3 if kdata.header.recon_matrix.z > 1 else 2
            patch = (params.patch_size,) * ndim
            stride = (params.stride or params.patch_size,) * ndim

        reconstruction = LowRankReconstruction(
            kdata,
            csm=coil_sensitivities(params.csm_algorithm, kdata, context),
            dcf=density_weights(kdata, params),
            series_dim=axis,
            regularization_weight=params.regularization,
            patch_size=patch,
            stride=stride,
            max_iterations=params.iterations,
            callback=lambda status: context.progress(
                "PDHG", status["iteration_number"] + 1
            ),
        ).to(kdata.data.device)
        reconstruction.regularization_weight *= float(
            image_scale(reconstruction.direct_reconstruction(kdata).data)
        )
        return reconstruction(kdata)
