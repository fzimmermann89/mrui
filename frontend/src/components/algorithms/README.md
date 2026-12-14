# Algorithm forms

[AlgorithmFields](AlgorithmFields.tsx) builds the form from the Python parameter model.
For conditional fields or a different layout, register a component in [customForms](registry.ts).
Reuse `renderField` for standard controls, as [LowRankForm](LowRankForm.tsx) does, or bind your own inputs to `params.<key>`.
The parent form handles shared settings.
