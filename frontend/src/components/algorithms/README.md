# Algorithm forms

[AlgorithmFields](AlgorithmFields.tsx) builds the form from the Python parameter model.
For conditional fields or a different layout, register a component in [customForms](registry.ts).
Reuse `renderField` for standard controls, as [LowRankForm](LowRankForm.tsx) does, or bind your own inputs to `params.<key>`.
The parent form handles shared settings.

[SignalFields](SignalFields.tsx) reads model choices and parameter defaults from
`signal_models` and renders `grid_fields` with the same controls. Add models in
[signals.py](../../../../mrui/algorithms/signals.py). Each model change replaces
`params.signal_model` so only the selected model's settings reach the API.
