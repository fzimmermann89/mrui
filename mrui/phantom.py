from math import cos, radians, sin

import torch
from mr2.data import KData, KHeader, KTrajectory, SpatialDimension
from mr2.data.AcqInfo import AcqIdx, AcqInfo
from mr2.operators import FastFourierOp
from mr2.phantoms.coils import birdcage_2d


def shepp_logan() -> KData:
    """Simulate a fully sampled four-coil modified Shepp–Logan phantom."""
    size = 128
    matrix = SpatialDimension(z=1, y=size, x=size)
    fov = SpatialDimension(z=0.005, y=0.24, x=0.24)
    grid = torch.arange(-size // 2, size // 2, dtype=torch.float32)
    y, x = torch.meshgrid(-grid * 2 / size, grid * 2 / size, indexing="ij")
    image = torch.zeros_like(x)
    # Intensity, semi-axes, center and counterclockwise rotation in degrees.
    for intensity, a, b, cx, cy, angle in (
        (1.0, 0.69, 0.92, 0, 0, 0),
        (-0.8, 0.6624, 0.874, 0, -0.0184, 0),
        (-0.2, 0.11, 0.31, 0.22, 0, -18),
        (-0.2, 0.16, 0.41, -0.22, 0, 18),
        (0.1, 0.21, 0.25, 0, 0.35, 0),
        (0.1, 0.046, 0.046, 0, 0.1, 0),
        (0.1, 0.046, 0.046, 0, -0.1, 0),
        (0.1, 0.046, 0.023, -0.08, -0.605, 0),
        (0.1, 0.023, 0.023, 0, -0.606, 0),
        (0.1, 0.023, 0.046, 0.06, -0.605, 0),
    ):
        c, s = cos(radians(angle)), sin(radians(angle))
        u = (x - cx) * c + (y - cy) * s
        v = (y - cy) * c - (x - cx) * s
        image[(u / a) ** 2 + (v / b) ** 2 <= 1] += intensity

    (data,) = FastFourierOp()(image * birdcage_2d(4, matrix))
    return KData(
        header=KHeader(
            acq_info=AcqInfo(idx=AcqIdx(k1=torch.arange(size).view(1, 1, 1, size, 1))),
            recon_matrix=matrix,
            encoding_matrix=matrix,
            recon_fov=fov,
            encoding_fov=fov,
        ),
        data=data,
        traj=KTrajectory(
            kz=torch.zeros(1, 1, 1, 1, 1),
            ky=grid.view(1, 1, 1, size, 1),
            kx=grid.view(1, 1, 1, 1, size),
        ),
    )
