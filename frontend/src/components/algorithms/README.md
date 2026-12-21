# Algorithm forms

[AlgorithmFields](AlgorithmFields.tsx) builds the form from the Python parameter model.
Use Pydantic `Field(json_schema_extra={"labels": {"fast": "Fast mode"}, "visible_when": {"mode": ["local"]}})`
to name choices or show a field only for specific settings.
For a custom layout or behavior, register a component in [customForms](registry.ts).
Reuse `renderField` for standard controls, as [LowRankForm](LowRankForm.tsx) does, or bind your own inputs to `params.<key>`.
The parent form handles preprocessing and postprocessing.

[SignalFields](SignalFields.tsx) reads model choices and parameter defaults from
`signal_models` and renders `grid_fields` with the same controls. Add models in
[signals.py](../../../../mrui/algorithms/signals.py). Each model change replaces
`params.signal_model` so only the selected model's settings reach the API.
