"""Shared coil transforms and slice ordering."""

from pathlib import Path

import h5py
import ismrmrd
import torch
from mr2.data import IData, KData, KNoise
from mr2.data.acq_filters import is_noise_acquisition
from mr2.data.IHeader import ImageIdx
from mr2.operators import PCACompressionOp


def load_noise(path: Path) -> KNoise:
    """Read flagged scans from the last ISMRMRD measurement or an MR2 KNoise file."""
    try:
        if h5py.is_hdf5(path):
            return KNoise.from_file(path)
        scans = []
        with (
            path.open("rb") as stream,
            ismrmrd.serialization.ProtocolDeserializer(stream) as reader,
        ):
            for obj in reader.deserialize():
                if isinstance(obj, ismrmrd.xsd.ismrmrdHeader):
                    scans.clear()
                elif isinstance(obj, ismrmrd.Acquisition) and is_noise_acquisition(obj):
                    scans.append(torch.as_tensor(obj.data))
        if not scans:
            raise ValueError("No noise scans found")
        return KNoise(torch.cat(scans, dim=-1)[None, :, None, None, :])
    except Exception as exc:
        raise ValueError(
            "Prewhitening requires ISMRMRD noise scans or an MR2 noise measurement. "
            f"Could not load noise: {exc}"
        ) from exc


def preprocess(
    kdata: KData,
    calibration: KData | None = None,
    *,
    noise: KNoise | None = None,
    compressed_coils: int = 0,
    device: str = "cpu",
) -> tuple[KData, KData | None]:
    """Whiten before PCA and apply the same coil basis to any calibration lines."""
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA was selected but is unavailable on this worker")
    coils = kdata.data.shape[-4]
    if not 0 <= compressed_coils <= coils:
        raise ValueError(f"Compressed coil count must be between 0 and {coils}")
    kdata = kdata.to(device=device)
    if calibration is not None:
        if calibration.data.shape[-4] != coils:
            raise ValueError("Calibration and imaging coil counts must match")
        calibration = calibration.to(device=device, dtype=kdata.data.dtype)

    if noise is not None:
        if noise.data.ndim < 4 or noise.data.shape[-4] != coils:
            raise ValueError(f"Noise measurement must have {coils} coils")
        # Pool acquisitions into one covariance estimate, independent of image batches.
        samples = noise.data.movedim(-4, 0).flatten(1).to(kdata.data)
        if samples.shape[1] < coils or not samples.isfinite().all():
            raise ValueError("Noise measurement has insufficient or non-finite samples")
        covariance = (samples @ samples.mH) / samples.shape[1]
        factor, info = torch.linalg.cholesky_ex(covariance)
        if info.item() or not factor.isfinite().all():
            raise ValueError("Noise covariance is singular or invalid")

        def whiten(data: KData) -> KData:
            values = torch.linalg.solve_triangular(
                factor, data.data.flatten(-3), upper=False
            )
            return KData(data.header, values.reshape_as(data.data), data.traj)

        kdata = whiten(kdata)
        if calibration is not None:
            calibration = whiten(calibration)

    if compressed_coils:
        # Calibration can have a different spatial shape, so transform only the coil axis.
        pca = PCACompressionOp(
            kdata.data.movedim(-4, -1).reshape(-1, coils), compressed_coils
        )

        def compress(data: KData) -> KData:
            (values,) = pca(data.data.movedim(-4, -1))
            return KData(data.header, values.movedim(-1, -4), data.traj)

        kdata = compress(kdata)
        if calibration is not None:
            calibration = compress(calibration)
    return kdata, calibration


def separate_slice_stacks[T: (IData, KData)](data: T) -> T:
    """Restore (frame, slice) for complete 2D stacks acquired in the same order."""
    if len(data.shape) != 5 or data.shape[-3] != 1:
        return data
    idx = (
        ImageIdx.from_acqidx(data.header.acq_info.idx)
        if isinstance(data, KData)
        else data.header.idx
    )
    slices = idx.slice.flatten()
    count = slices.unique().numel()
    if (
        slices.numel() != data.shape[0]
        or not 1 < count < slices.numel()
        or slices.numel() % count
    ):
        return data
    stacks = slices.reshape(-1, count)
    if (stacks != stacks[0]).any():
        return data
    for name, counter in idx.items():
        if name == "slice" or counter.numel() == 1:
            continue
        if counter.numel() != slices.numel():
            return data
        values = counter.reshape(-1, count)
        if (values != values[:, :1]).any():
            return data
    return data.rearrange("(b s) c z y x -> b s c z y x", s=count)


def image_scale(image: torch.Tensor) -> torch.Tensor:
    """Reference intensity in scanner units, shared across slices and contrasts."""
    values = image.abs().flatten()
    return (
        values[:: 1 + values.numel() // 1_000_000]
        .quantile(0.99)
        .clamp_min(torch.finfo(values.dtype).eps)
    )
