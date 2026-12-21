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
