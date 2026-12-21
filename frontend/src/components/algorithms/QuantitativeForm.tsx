import { useFormContext, useWatch } from "react-hook-form";
import { SettingLabel } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { AlgorithmFields } from "./AlgorithmFields";
import { SignalFields } from "./SignalFields";
import { mappingSolverFields, type CustomFormProps } from "./registry";

export function QuantitativeForm({ algorithm: mapping, algorithms, fields, renderField }: CustomFormProps) {
  const { getValues, setValue } = useFormContext();
  const reconstruction = useWatch({ name: "params.reconstruction" });
  const selector = fields.find(({ key }) => key === "reconstruction");
  const solvers = algorithms.filter(({ id }) => selector?.enum?.includes(id));
  const solver = solvers.find(({ id }) => id === reconstruction);
  const solverFields = solver ? mappingSolverFields(mapping, solver) : [];

  function changeSolver(id: string) {
    const next = solvers.find((item) => item.id === id);
    if (!next || next === solver) return;
    // Keep mapping and shared settings, but reset solver-specific values to their own defaults.
    const params = { ...getValues("params") };
    for (const { key, group } of solverFields) {
      if (group === "solver" || !(key in next.default_params)) delete params[key];
    }
    const keys = new Set(mappingSolverFields(mapping, next).map(({ key }) => key));
    const defaults = Object.fromEntries(Object.entries(next.default_params).filter(([key]) => keys.has(key)));
    setValue("params", { ...defaults, ...params, reconstruction: id }, { shouldDirty: true });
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
      {fields.filter(({ key }) => key !== "reconstruction").map(renderField)}
      <SignalFields mapping={mapping} renderField={renderField} />
    </>
  );
}
