import type { ComponentType, ReactNode } from "react";
import type { AlgorithmParams, AlgorithmInfo } from "@/types";
import { LowRankForm } from "./LowRankForm";

// Only algorithms with custom settings need an entry here.
export type CustomFormProps = {
  fields: AlgorithmInfo["fields"];
  renderField: (field: AlgorithmInfo["fields"][number]) => ReactNode;
};
export const customForms: Partial<Record<AlgorithmParams["algorithm"], ComponentType<CustomFormProps>>> = {
  low_rank: LowRankForm,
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
