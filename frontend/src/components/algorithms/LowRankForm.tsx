import { useWatch } from "react-hook-form";
import type { CustomFormProps } from "./registry";

export function LowRankForm({ fields, renderField }: CustomFormProps) {
  const patchSize = useWatch({ name: "params.patch_size" });
  return fields.map((field) =>
    renderField(field.key === "stride" ? { ...field, maximum: patchSize } : field)
  );
}
