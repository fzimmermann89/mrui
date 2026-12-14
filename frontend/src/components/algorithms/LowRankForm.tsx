import { useWatch } from "react-hook-form";
import type { CustomFormProps } from "./registry";

export function LowRankForm({ fields, renderField }: CustomFormProps) {
  const [mode, patchSize] = useWatch({ name: ["params.mode", "params.patch_size"] });
  const isPatchField = (key: string) => key === "patch_size" || key === "stride";

  return (
    <>
      {fields.filter(({ key }) => !isPatchField(key)).map(renderField)}
      {mode === "local" &&
        fields
          .filter(({ key }) => isPatchField(key))
          .map((field) => renderField(field.key === "stride" ? { ...field, maximum: patchSize } : field))}
    </>
  );
}
