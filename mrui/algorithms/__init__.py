"""Register each reconstruction once for the API, forms and worker."""

from typing import TYPE_CHECKING, Annotated, Union

from pydantic import Field, TypeAdapter

from mrui.algorithms.direct_reconstruction import DirectReconstructionAlgorithm
from mrui.algorithms.grappa import GrappaAlgorithm
from mrui.algorithms.low_rank import LowRankAlgorithm
from mrui.algorithms.quantitative import QuantitativeAlgorithm
from mrui.algorithms.sense import SenseAlgorithm
from mrui.algorithms.snraware import SnrAwareAlgorithm
from mrui.algorithms.tgv import TgvAlgorithm
from mrui.algorithms.tv import TvAlgorithm
from mrui.algorithms.wavelet import WaveletAlgorithm
from mrui.reconstruction.base import AlgorithmParamsBase

ALGORITHMS = (
    DirectReconstructionAlgorithm(),
    SenseAlgorithm(),
    QuantitativeAlgorithm(),
    WaveletAlgorithm(),
    GrappaAlgorithm(),
    TvAlgorithm(),
    TgvAlgorithm(),
    LowRankAlgorithm(),
    SnrAwareAlgorithm(),
)
_BY_ID = {algorithm.id: algorithm for algorithm in ALGORITHMS}


def get_algorithm(algorithm_id: str):
    return _BY_ID[algorithm_id]


if TYPE_CHECKING:
    AlgorithmParams = AlgorithmParamsBase
else:
    _models = tuple(algorithm.params_model for algorithm in ALGORITHMS)
    AlgorithmParams = Annotated[Union[_models], Field(discriminator="algorithm")]

params_adapter = TypeAdapter(AlgorithmParams)
