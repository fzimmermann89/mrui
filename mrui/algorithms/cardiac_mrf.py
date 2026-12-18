"""Cardiac fingerprinting for the PTB 15-heartbeat in-vivo protocol."""

from dataclasses import replace
from typing import ClassVar, Literal

import torch
from mr2.algorithms.reconstruction import RegularizedIterativeSENSEReconstruction
from mr2.data import CsmData, IData, KData
from mr2.operators import AveragingOp, DictionaryMatchOp
from mr2.operators.models import CardiacFingerprinting
from pydantic import Field

from mrui.reconstruction.base import (
    AlgorithmParamsBase,
    ReconstructionAlgorithm,
    ReconstructionContext,
)


class CardiacMRFParams(AlgorithmParamsBase, frozen=True):
    algorithm: Literal["cardiac_mrf"] = "cardiac_mrf"
    csm_algorithm: Literal["inati", "walsh"] = Field(
        default="inati",
        title="Coil sensitivity maps",
        description="Estimate one set of maps from all heartbeats to preserve phase across frames.",
    )
    iterations: int = Field(
        default=10,
        ge=1,
        title="SENSE iterations",
        description="Maximum number of conjugate gradient steps per frame.",
    )
    series_dim: ClassVar[int] = 0
    map_labels: ClassVar = ["T1 (ms)", "T2 (ms)", "Amplitude (a.u.)"]


class CardiacMRFAlgorithm(ReconstructionAlgorithm[CardiacMRFParams]):
    name = "Cardiac MRF"
    description = "Fit T1 and T2 from one PTB in-vivo slice with 15 heartbeats, 47 spirals per beat and 30/50/80 ms T2 preparation."
    params_model = CardiacMRFParams

    def run(
        self,
        kdata: KData,
        params: CardiacMRFParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        times = kdata.header.acq_info.acquisition_time_stamp.squeeze()
        if (
            kdata.shape[:-4] != (1,)
            or kdata.shape[-3:-1] != (1, 705)
            or times.shape != (705,)
            or not (times.diff() > 0).all()
        ):
            raise ValueError(
                "Cardiac MRF requires one slice with 705 time-ordered spirals (15 heartbeats of 47 readouts)."
            )
        if len(kdata.header.te) != 1 or len(kdata.header.tr) != 1:
            raise ValueError(
                "Cardiac MRF requires a single TE and TR in the measurement header."
            )

        # Use the same three overlapping windows per beat for data and dictionary.
        windows = (
            47 * torch.arange(15)[:, None, None] + torch.arange(47).unfold(0, 20, 10)
        ).flatten(0, 1)
        model = AveragingOp(dim=0, idx=windows) @ CardiacFingerprinting(
            times.cpu(),
            echo_time=float(kdata.header.te[0]),
            repetition_time=float(kdata.header.tr[0]),
            t2_prep_echo_times=(0.03, 0.05, 0.08),
        )
        context.progress("Reconstructing cardiac frames", None)
        estimate = (
            CsmData.from_kdata_inati
            if params.csm_algorithm == "inati"
            else CsmData.from_kdata_walsh
        )
        csm = estimate(kdata, downsampled_size=64)
        frames = kdata[..., windows, :]
        reconstruction = RegularizedIterativeSENSEReconstruction(
            frames, csm=csm, n_iterations=params.iterations
        )
        image = reconstruction.to(kdata.data.device)(frames)

        # PTB in-vivo dictionary grid, in seconds.
        context.progress("Matching cardiac fingerprints", None)
        matcher = DictionaryMatchOp(
            model, index_of_scaling_parameter=0, batch_size=1024
        )
        matcher.append(
            torch.tensor(1.0),
            torch.arange(0.05, 2, 0.05)[:, None],
            torch.arange(0.01, 0.15, 0.01)[None, :],
        )
        amplitude, t1, t2 = matcher.to(image.data.device)(image.data)
        maps = torch.stack((1000 * t1, 1000 * t2, amplitude.abs()))
        return IData(data=maps, header=replace(image[:1].header, te=[], ti=[]))
