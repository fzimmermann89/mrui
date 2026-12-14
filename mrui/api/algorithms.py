from fastapi import APIRouter

from mrui.algorithms import ALGORITHMS
from mrui.models import AlgorithmInfo, AlgorithmsResponse, ParameterField
from mrui.reconstruction.base import DensityCompensationParams

router = APIRouter()


@router.get(
    "/algorithms",
    response_model=AlgorithmsResponse,
    operation_id="list_algorithms",
)
def list_algorithms() -> AlgorithmsResponse:
    """Return available reconstruction algorithms and their default params."""
    algorithms: list[AlgorithmInfo] = []
    for algorithm in ALGORITHMS:
        model = algorithm.params_model
        defaults = model()
        schema = model.model_json_schema()
        fields = []
        for key, prop in schema["properties"].items():
            if key in {"algorithm", "pulseq_filename", "noise_filename"}:
                continue
            if "$ref" in prop:
                prop = schema["$defs"][prop["$ref"].split("/")[-1]] | prop
            # Custom forms handle structured settings such as lists or nested models.
            if prop.get("type") not in {"number", "integer", "boolean", "string"}:
                continue
            if "enum" in prop and prop["type"] != "string":
                continue
            fields.append(
                ParameterField.model_validate(
                    {
                        "key": key,
                        "shared": key in DensityCompensationParams.model_fields,
                        **prop,
                    }
                )
            )
        algorithms.append(
            AlgorithmInfo(
                id=defaults.algorithm,
                name=algorithm.name,
                description=algorithm.description,
                default_params=defaults,
                fields=fields,
            )
        )
    return AlgorithmsResponse(algorithms=algorithms)
