import type { ComponentType, ReactNode } from "react";
import type { AlgorithmParams, AlgorithmInfo } from "@/types";
import { LowRankForm } from "./LowRankForm";
import { QuantitativeForm } from "./QuantitativeForm";

// Only algorithms with custom settings need an entry here.
export type CustomFormProps = {
  algorithm: AlgorithmInfo;
  algorithms: AlgorithmInfo[];
  fields: AlgorithmInfo["fields"];
  renderField: (field: AlgorithmInfo["fields"][number]) => ReactNode;
};
export const customForms: Partial<Record<AlgorithmParams["algorithm"], ComponentType<CustomFormProps>>> = {
  low_rank: LowRankForm,
  quantitative: QuantitativeForm,
};

type ParameterField = AlgorithmInfo["fields"][number];

export function optionLabel(field: ParameterField, choice: string) {
  return field.labels?.[choice] ?? choice.charAt(0).toUpperCase() + choice.slice(1);
}

export function isVisible(field: ParameterField, params: Record<string, unknown>) {
  return Object.entries(field.visible_when ?? {}).every(([key, choices]) => choices.includes(String(params[key])));
}

// Mapping owns postprocessing and any fields shared with its image solver.
export function mappingSolverFields(mapping: AlgorithmInfo, solver: AlgorithmInfo) {
  const keys = new Set(mapping.fields.map(({ key }) => key));
  return solver.fields.filter(({ key, group }) => group !== "postprocessing" && !keys.has(key));
}

export function visibleParams(params: AlgorithmParams, algorithms: AlgorithmInfo[]) {
  const algorithm = algorithms.find((item) => item.id === params.algorithm);
  const solver = params.algorithm === "quantitative"
    ? algorithms.find((item) => item.id === params.reconstruction)
    : undefined;
  const fields = [...(algorithm?.fields ?? [])];
  if (algorithm && solver) fields.push(...mappingSolverFields(algorithm, solver));
  const hidden = new Set(fields.filter((field) => !isVisible(field, params)).map(({ key }) => key));
  return Object.entries(params).filter(([key]) => key !== "algorithm" && !hidden.has(key));
}
