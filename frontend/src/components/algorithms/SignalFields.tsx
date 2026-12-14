import { useFormContext, useWatch } from "react-hook-form";
import { SettingLabel } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { AlgorithmInfo } from "@/types";
import type { CustomFormProps } from "./registry";

type Props = Pick<CustomFormProps, "renderField"> & { mapping: AlgorithmInfo };

export function SignalFields({ mapping, renderField }: Props) {
  const { setValue, unregister } = useFormContext();
  const values = useWatch({ name: "params.signal_model" });
  const signal = mapping.signal_models.find(({ model }) => model === values?.model);
  const fitted = signal?.parameters.filter(({ key }) => typeof values[key] === "object").length;

  function changeModel(model: string) {
    const next = mapping.signal_models.find((item) => item.model === model);
    if (!next || next === signal) return;
    const defaults = next.parameters.map(({ key, fit, grid, fixed }) => [key, fit ? grid : fixed]);
    unregister("params.signal_model");
    setValue("params.signal_model", { model, ...Object.fromEntries(defaults) }, { shouldDirty: true });
  }

  return (
    <>
      <div className="col-span-full space-y-1.5">
        <SettingLabel htmlFor="params.signal_model.model">Signal model</SettingLabel>
        <Select value={values?.model} onValueChange={changeModel}>
          <SelectTrigger id="params.signal_model.model"><SelectValue /></SelectTrigger>
          <SelectContent>
            {mapping.signal_models.map(({ model, label }) => (
              <SelectItem key={model} value={model}>{label}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {signal?.parameters.map(({ key, title, description, grid, fixed }) => {
        const path = `signal_model.${key}`;
        const fit = typeof values[key] === "object";
        return (
          <fieldset key={`${signal.model}.${key}`} className="col-span-full grid grid-cols-subgrid gap-y-3">
            <legend className="text-sm font-medium">{title}</legend>
            {grid && fixed != null && (
              <div className="col-span-full">
                <Select
                  value={fit ? "fit" : "fixed"}
                  onValueChange={(mode) => {
                    unregister(`params.${path}`);
                    setValue(`params.${path}`, mode === "fit" ? grid : fixed, { shouldDirty: true });
                  }}
                >
                  <SelectTrigger aria-label={`${title} mode`}><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="fit">Fit on grid</SelectItem>
                    <SelectItem value="fixed" disabled={fit && fitted === 1}>Fixed value</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            )}
            {fit ? mapping.grid_fields.map((field) => renderField({ ...field, key: `${path}.${field.key}` }))
              : renderField({ key: path, shared: false, type: "number", title: "Fixed value", description })}
          </fieldset>
        );
      })}
    </>
  );
}
