import { Controller, useFormContext, useWatch } from "react-hook-form";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { AlgorithmInfo } from "@/types";
import { customForms, optionLabel } from "./registry";

interface Props {
  algorithm: AlgorithmInfo;
  embeddedTrajectory: boolean;
}

export function AlgorithmFields({ algorithm, embeddedTrajectory }: Props) {
  const CustomForm = customForms[algorithm.default_params.algorithm];
  const { control, register } = useFormContext();
  const dcf = useWatch({ control, name: "params.dcf" });
  const fields = algorithm.fields.filter(({ key, shared }) => {
    if (key === "dcf_iterations") return dcf === "pipe";
    if (key === "trajectory_calculator") return !embeddedTrajectory;
    return shared || !CustomForm;
  });

  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {fields.map(({ key, title, type, enum: choices, minimum, maximum, description }) => {
        const name = `params.${key}`;
        const numeric = type === "integer" || type === "number";
        return (
          <div className={fields.length === 1 ? "space-y-1.5 sm:col-span-2" : "space-y-1.5"} key={key}>
            <Label htmlFor={name}>{title}</Label>
            {choices ? (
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
                          {optionLabel(choice)}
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
            {description && <p className="text-xs text-[var(--color-muted-foreground)]">{description}</p>}
          </div>
        );
      })}
      {CustomForm && <CustomForm />}
    </div>
  );
}
