import type { ComponentType, ReactNode } from "react";
import type { AlgorithmParams, AlgorithmInfo } from "@/types";
import { LowRankForm } from "./LowRankForm";
import { QuantitativeForm } from "./QuantitativeForm";

// Only algorithms with custom settings need an entry here.
export type CustomFormProps = {
  algorithms: AlgorithmInfo[];
  fields: AlgorithmInfo["fields"];
  renderField: (field: AlgorithmInfo["fields"][number]) => ReactNode;
};
export const customForms: Partial<Record<AlgorithmParams["algorithm"], ComponentType<CustomFormProps>>> = {
  low_rank: LowRankForm,
  quantitative: QuantitativeForm,
};

const optionLabels: Record<string, string> = {
  cpu: "CPU",
  cuda: "CUDA",
  embedded: "Embedded noise scans",
  upload: "Upload noise file",
  pipe: "Pipe–Menon",
  auto: "Automatic",
  espirit: "ESPIRiT",
  ismrmrd: "From file",
  pypulseq: "PyPulseq",
};

export function optionLabel(choice: string) {
  return optionLabels[choice] ?? choice.charAt(0).toUpperCase() + choice.slice(1);
}

export function hiddenOptionFields(fields: AlgorithmInfo["fields"], params: Record<string, unknown>) {
  const hidden = new Set<string>();
  for (const { key, option_fields: options } of fields) {
    if (!options) continue;
    const active = options[String(params[key])] ?? [];
    for (const field of Object.values(options).flat()) {
      if (!active.includes(field)) hidden.add(field);
    }
  }
  return hidden;
}
