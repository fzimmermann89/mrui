"""Register each reconstruction once for the API, forms and worker."""

from typing import TYPE_CHECKING, Annotated, Union

from pydantic import Field, TypeAdapter

from mrui.algorithms.cardiac_mrf import CardiacMRFAlgorithm
from mrui.algorithms.images import IMAGE_ALGORITHMS
from mrui.algorithms.quantitative import QuantitativeAlgorithm
from mrui.reconstruction.base import AlgorithmParamsBase, ReconstructionAlgorithm

ALGORITHMS = (*IMAGE_ALGORITHMS, QuantitativeAlgorithm(), CardiacMRFAlgorithm())
_BY_ID = {}
for algorithm in ALGORITHMS:
    if algorithm.id in _BY_ID:
        raise ValueError(f"Duplicate algorithm ID: {algorithm.id}")
    _BY_ID[algorithm.id] = algorithm


def get_algorithm(algorithm_id: str) -> ReconstructionAlgorithm:
    return _BY_ID[algorithm_id]


if TYPE_CHECKING:
    AlgorithmParams = AlgorithmParamsBase
else:
    _models = tuple(algorithm.params_model for algorithm in ALGORITHMS)
    AlgorithmParams = Annotated[Union[_models], Field(discriminator="algorithm")]

params_adapter = TypeAdapter(AlgorithmParams)
