from fastapi import APIRouter
from pydantic import BaseModel

from mrui.algorithms import ALGORITHMS
from mrui.algorithms.quantitative import QuantitativeParams
from mrui.algorithms.signals import SIGNAL_MODELS, Grid, SignalParams
from mrui.models import (
    AlgorithmInfo,
    AlgorithmsResponse,
    ParameterField,
    SignalInfo,
    SignalParameter,
)
from mrui.reconstruction.base import DensityCompensationParams
from mrui.reconstruction.denoising import score_weights
from mrui.reconstruction.postprocessing import PostprocessingParams

router = APIRouter()


def _fields(model: type[BaseModel]) -> list[ParameterField]:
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
        if "const" in prop or any(
            "const" in schema["properties"][parent]
            and schema["properties"][parent]["const"] not in choices
            for parent, choices in prop.get("visible_when", {}).items()
        ):
            continue
        if key in PostprocessingParams.model_fields:
            group = "postprocessing"
        elif key in DensityCompensationParams.model_fields:
            group = "preprocessing"
        else:
            group = "solver"
        if "score-qmri" in prop.get("enum", ()) and not score_weights().is_file():
            prop["enum"].remove("score-qmri")
        fields.append(
            ParameterField.model_validate({"group": group, "key": key, **prop})
        )
    return fields


def _signal_info(signal: SignalParams) -> SignalInfo:
    fields = type(signal).model_json_schema()["properties"]
    parameters = []
    for key, value in signal.parameters.items():
        field = fields[key]
        fit = isinstance(value, Grid)
        parameters.append(
            SignalParameter(
                key=key,
                title=field["title"],
                description=field.get("description"),
                fit=fit,
                grid=value if fit else field.get("grid"),
                fixed=field.get("fixed") if fit else value,
            )
        )
    return SignalInfo(model=signal.model, label=signal.label, parameters=parameters)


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
        mapping = isinstance(defaults, QuantitativeParams)
        algorithms.append(
            AlgorithmInfo(
                id=defaults.algorithm,
                name=algorithm.name,
                description=algorithm.description,
                default_params=defaults,
                fields=_fields(model),
                signal_models=[_signal_info(cls()) for cls in SIGNAL_MODELS]
                if mapping
                else [],
                grid_fields=_fields(Grid) if mapping else [],
            )
        )
    return AlgorithmsResponse(algorithms=algorithms)
