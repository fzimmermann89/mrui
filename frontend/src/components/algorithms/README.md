# Algorithm forms

[AlgorithmFields](AlgorithmFields.tsx) builds the form from the Python parameter model.
For conditional fields or a different layout, register a component in [customForms](registry.ts).
Reuse `renderField` for standard controls, as [LowRankForm](LowRankForm.tsx) does, or bind your own inputs to `params.<key>`.
The parent form handles shared settings.

For a select field, `option_labels` maps stored values to display names.
Use `option_fields` to list the settings that apply to each choice. The form,
submission and job details omit fields belonging only to inactive choices.
See [QuantitativeParams](../../../../mrui/algorithms/quantitative.py) for an example.
