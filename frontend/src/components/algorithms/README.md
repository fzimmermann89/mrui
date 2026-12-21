# Algorithm forms

[AlgorithmFields](AlgorithmFields.tsx) builds the form from the Python parameter model.
Use `json_schema_extra` for option `labels` and `visible_when` conditions, as in [density compensation](../../../../mrui/reconstruction/base.py).

For custom layouts, register a component in [customForms](registry.ts).
Reuse `renderField` as [LowRankForm](LowRankForm.tsx) does, or bind inputs to `params.<key>`.
The parent form handles preprocessing and postprocessing.

[SignalFields](SignalFields.tsx) reads model choices and parameter defaults from
`signal_models` and renders `grid_fields` with the same controls. Add models in
[signals.py](../../../../mrui/algorithms/signals.py). Each model change replaces
`params.signal_model` so only the selected model's settings reach the API.
