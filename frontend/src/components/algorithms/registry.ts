import type { ComponentType } from "react";
import type { AlgorithmParams } from "@/types";
import { SenseForm } from "./SenseForm";

// Only algorithms with custom settings need an entry here.
export const customForms: Partial<Record<AlgorithmParams["algorithm"], ComponentType>> = {
  sense: SenseForm,
};

const optionLabels: Record<string, string> = {
  auto: "Automatic",
  espirit: "ESPIRiT",
  ismrmrd: "From file",
  pypulseq: "PyPulseq",
};

export function optionLabel(choice: string) {
  return optionLabels[choice] ?? choice.charAt(0).toUpperCase() + choice.slice(1);
}
