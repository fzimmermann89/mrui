import { useFormContext } from "react-hook-form";
import { Input } from "@/components/ui/input";
import type { CustomFormProps } from "./registry";
import { SettingLabel } from "@/components/ui/label";
import type { AlgorithmParams } from "@/types";

type SenseParams = Extract<AlgorithmParams, { algorithm: "sense" }>;

export function SenseForm({ fields }: CustomFormProps) {
  const { register } = useFormContext<{ params: SenseParams }>();

  return (
    <>
      <div className="space-y-1.5">
        <SettingLabel
          htmlFor="regularization"
          hint={fields.find((field) => field.key === "regularization")?.description}
        >
          Regularization (λ)
        </SettingLabel>
        <Input
          id="regularization"
          type="number"
          required
          min={0}
          step="any"
          {...register("params.regularization", { valueAsNumber: true })}
        />
      </div>
      <div className="space-y-1.5">
        <SettingLabel htmlFor="iterations" hint={fields.find((field) => field.key === "iterations")?.description}>
          Iterations
        </SettingLabel>
        <Input
          id="iterations"
          type="number"
          required
          min={1}
          step={1}
          {...register("params.iterations", { valueAsNumber: true })}
        />
      </div>
    </>
  );
}
