import { useFormContext, useWatch } from "react-hook-form";
import { SettingLabel } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { AlgorithmFields } from "./AlgorithmFields";
import type { CustomFormProps } from "./registry";

export function QuantitativeForm({ algorithms, fields, renderField }: CustomFormProps) {
  const { getValues, setValue } = useFormContext();
  const [reconstruction, model] = useWatch({ name: ["params.reconstruction", "params.signal_model"] });
  const selector = fields.find(({ key }) => key === "reconstruction");
  const solvers = algorithms.filter(({ id }) => selector?.enum?.includes(id));
  const solver = solvers.find(({ id }) => id === reconstruction);
  const mappingKeys = new Set(algorithms.find(({ id }) => id === "quantitative")?.fields.map(({ key }) => key));
  const solverFields = solver?.fields.filter(({ key }) => !mappingKeys.has(key)) ?? [];
  const options = fields.find(({ key }) => key === "signal_model")?.option_fields ?? {};
  const conditional = new Set(Object.values(options).flat());
  const visible = fields.filter(({ key }) =>
    key !== "reconstruction" && (!conditional.has(key) || options[model]?.includes(key)),
  );

  function changeSolver(id: string) {
    const next = solvers.find((item) => item.id === id);
    if (!next || next === solver) return;
    // Keep mapping and shared settings, but reset solver-specific values to their own defaults.
    const params = { ...getValues("params") };
    for (const { key, shared } of solverFields) {
      if (!shared || !(key in next.default_params)) delete params[key];
    }
    setValue("params", { ...next.default_params, ...params, reconstruction: id }, { shouldDirty: true });
  }

  return (
    <>
      <div className="col-span-full space-y-1.5">
        <SettingLabel htmlFor="params.reconstruction" hint={solver?.description}>
          {selector?.title}
        </SettingLabel>
        <Select value={reconstruction} onValueChange={changeSolver}>
          <SelectTrigger id="params.reconstruction"><SelectValue /></SelectTrigger>
          <SelectContent>
            {solvers.map(({ id, name }) => (
              <SelectItem key={id} value={id}>{name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {solver && solverFields.length > 0 && (
        <div className="col-span-full">
          <AlgorithmFields
            key={solver.id}
            algorithms={algorithms}
            algorithm={{ ...solver, fields: solverFields }}
            embeddedTrajectory={false}
          />
        </div>
      )}
      {visible.map(renderField)}
    </>
  );
}
