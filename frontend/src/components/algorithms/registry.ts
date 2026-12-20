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

const optionLabels: Record<string, string> = {
  snraware: "SNRAware-small",
  "score-qmri": "score-qmri",
  t1w: "T1-weighted",
  t2w: "T2-weighted",
  flair: "FLAIR",
  m0: "M0",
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

export const denoiserFields = ["denoiser", "noise_percent", "contrast", "input_mode", "output_head"];

export function showDenoiserField(key: string, denoiser: string) {
  if (key === "denoiser") return true;
  if (key === "noise_percent") return denoiser !== "none";
  return denoiser === "score-qmri";
}
