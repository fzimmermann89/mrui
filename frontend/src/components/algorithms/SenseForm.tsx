import { useFormContext } from "react-hook-form";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { AlgorithmParams } from "@/types";

type SenseParams = Extract<AlgorithmParams, { algorithm: "sense" }>;

export function SenseForm() {
  const { register } = useFormContext<{ params: SenseParams }>();

  return (
    <>
      <div className="space-y-1.5">
        <Label htmlFor="regularization">Regularization (λ)</Label>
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
        <Label htmlFor="iterations">Iterations</Label>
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
