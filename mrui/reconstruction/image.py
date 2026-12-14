"""Direct and CG-SENSE image formation."""

from mr2.algorithms.reconstruction import (
    DirectReconstruction,
    RegularizedIterativeSENSEReconstruction,
)
from mr2.data import IData, KData

from mrui.reconstruction.base import (
    DensityCompensationParams,
    ReconstructionContext,
    coil_sensitivities,
    density_weights,
)


def reconstruct_images(
    kdata: KData,
    params: DensityCompensationParams,
    context: ReconstructionContext,
    *,
    iterations: int | None = None,
    regularization: float = 0,
    reference: tuple[slice, ...] | None = None,
) -> IData:
    calibration = context.calibration or kdata
    if reference and params.csm_algorithm == "espirit":
        dim = len(reference) - 1 - len(kdata.shape)
        if calibration.shape[:-4] == kdata.shape[:-4]:
            calibration = calibration[reference]
        elif len(calibration.shape) >= -dim and calibration.shape[dim] != 1:
            raise ValueError(
                "ESPIRiT calibration must share one reference across frames"
            )
    csm = coil_sensitivities(params.csm_algorithm, calibration)
    if reference and callable(csm):
        estimate = csm

        def reference_maps(image: IData):
            return estimate(image[reference])

        csm = reference_maps
    dcf = density_weights(kdata, params)
    if iterations is None:
        reconstruction = DirectReconstruction(kdata, dcf=dcf, csm=csm)
    else:
        reconstruction = RegularizedIterativeSENSEReconstruction(
            kdata,
            dcf=dcf,
            csm=csm,
            n_iterations=iterations,
            regularization_weight=kdata.data.real.new_tensor(regularization),
        )
    return reconstruction.to(kdata.data.device)(kdata)
