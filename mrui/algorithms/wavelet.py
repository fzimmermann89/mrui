from typing import Literal

from mr2.algorithms.optimizers import pdhg
from mr2.data import IData, KData
from mr2.operators import (
    ProximableFunctionalSeparableSum,
    WaveletOp,
    ZeroPadOp,
)
from mr2.operators.functionals import L1Norm, L2NormSquared

from mrui.reconstruction.base import (
    ReconstructionAlgorithm,
    ReconstructionContext,
    RegularizedParams,
)
from mrui.reconstruction.initialization import initial_image


class WaveletParams(RegularizedParams, frozen=True):
    algorithm: Literal["wavelet"] = "wavelet"


class WaveletAlgorithm(ReconstructionAlgorithm[WaveletParams]):
    name = "Wavelet"
    description = "Promotes sparse wavelet coefficients in each slice or 3D volume."
    params_model = WaveletParams

    def run(
        self,
        kdata: KData,
        params: WaveletParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        op, image, weight, dims = initial_image(context, kdata, params)
        shape = image.shape[-len(dims) :]
        padded = tuple(n + n % 2 for n in shape)
        wavelet = WaveletOp(padded, dims, wavelet_name="db2") @ ZeroPadOp(
            dims, shape, padded
        )
        (result,) = pdhg(
            f=ProximableFunctionalSeparableSum(
                L2NormSquared(target=kdata.data), L1Norm(weight=weight)
            ),
            g=None,
            operator=op % wavelet,
            initial_values=(image,),
            max_iterations=params.iterations,
            callback=lambda status: context.progress(
                "PDHG", status["iteration_number"] + 1
            ),
        )
        return IData.from_tensor_and_kheader(result, kdata.header)
