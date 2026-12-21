import { Controller, useFormContext, useWatch } from "react-hook-form";
import { Input } from "@/components/ui/input";
import { SettingLabel } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { AlgorithmInfo } from "@/types";
import { customForms, isVisible, optionLabel } from "./registry";

interface Props {
  algorithm: AlgorithmInfo;
  algorithms: AlgorithmInfo[];
  embeddedTrajectory: boolean;
}

export function AlgorithmFields({ algorithm, algorithms, embeddedTrajectory }: Props) {
  const CustomForm = customForms[algorithm.default_params.algorithm];
  const { control, register } = useFormContext();
  const params = useWatch({ control, name: "params" });
  const preprocessing = algorithm.fields.filter((field) => field.group === "preprocessing");
  const specific = algorithm.fields.filter((field) => field.group === "solver");
  const postprocessing = algorithm.fields.filter((field) => field.group === "postprocessing");

  const steps = postprocessing.filter((field) => !field.visible_when);

  function renderField(parameter: AlgorithmInfo["fields"][number]) {
    if (!isVisible(parameter, params)) return null;
    const { key, title, type, enum: choices, minimum, maximum, description } = parameter;
    const name = `params.${key}`;
    const numeric = type === "integer" || type === "number";
    return (
      <div key={key} className="min-w-0 space-y-1.5">
        <SettingLabel
          htmlFor={name}
          hint={
            embeddedTrajectory && key === "trajectory_calculator"
              ? "MR2 files already contain the sample coordinates."
              : description
          }
        >
          {title}
        </SettingLabel>
        {embeddedTrajectory && key === "trajectory_calculator" ? (
          <Input id={name} value="From MR2 file" readOnly />
        ) : choices ? (
          <Controller
            control={control}
            name={name}
            render={({ field }) => (
              <Select onValueChange={field.onChange} value={field.value}>
                <SelectTrigger id={name}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {choices.map((choice) => (
                    <SelectItem key={choice} value={choice}>
                      {optionLabel(parameter, choice)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          />
        ) : type === "boolean" ? (
          <input id={name} type="checkbox" {...register(name)} />
        ) : (
          <Input
            id={name}
            type={numeric ? "number" : "text"}
            required={numeric}
            step={type === "integer" ? 1 : "any"}
            min={minimum ?? undefined}
            max={maximum ?? undefined}
            {...register(name, { valueAsNumber: numeric })}
          />
        )}
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-x-4 gap-y-3 @sm:grid-cols-2">
      {preprocessing.map(renderField)}
      {(CustomForm || specific.length > 0) && (
        <div className="col-span-full grid grid-cols-subgrid gap-y-3">
          {CustomForm ? (
            <CustomForm algorithm={algorithm} algorithms={algorithms} fields={specific} renderField={renderField} />
          ) : specific.map(renderField)}
        </div>
      )}
      {postprocessing.length > 0 && (
        <fieldset className="col-span-full grid min-w-0 grid-cols-1 gap-x-4 gap-y-3 rounded-lg border bg-[var(--color-sidebar)] p-3 @sm:grid-cols-2">
          <legend className="px-1 text-sm font-medium">Postprocessing</legend>
          {steps.length === 1 ? postprocessing.map(renderField) : steps.map((step) => (
            <div key={step.key} className="grid min-w-0 content-start gap-y-3">
              {renderField(step)}
              {postprocessing.filter((field) => field.visible_when?.[step.key]).map(renderField)}
            </div>
          ))}
        </fieldset>
      )}
    </div>
  );
}
