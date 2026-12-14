import { useWatch } from "react-hook-form";
import type { CustomFormProps } from "./registry";

export function QuantitativeForm({ fields, renderField }: CustomFormProps) {
  const [reconstruction, model] = useWatch({ name: ["params.reconstruction", "params.signal_model"] });
  const decay = model === "t2" || model === "t2star";
  const visible = fields.filter(({ key }) => {
    if (key === "iterations" || key === "regularization") return reconstruction === "sense";
    if (key.startsWith("decay_")) return decay;
    if (key.startsWith("t1_")) return !decay;
    if (key === "molli_c") return model === "molli";
    return true;
  });
  return (
    <>
      {visible.filter(({ key }) => key === "reconstruction").map(renderField)}
      {visible.filter(({ key }) => key !== "reconstruction").map(renderField)}
    </>
  );
}
