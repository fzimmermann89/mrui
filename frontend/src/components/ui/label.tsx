import * as React from "react";
import * as LabelPrimitive from "@radix-ui/react-label";
import { cva, type VariantProps } from "class-variance-authority";
import { Hint } from "./tooltip";
import { cn } from "@/lib/utils";

const labelVariants = cva(
  "text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70"
);

const Label = React.forwardRef<
  React.ComponentRef<typeof LabelPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof LabelPrimitive.Root> &
    VariantProps<typeof labelVariants>
>(({ className, ...props }, ref) => (
  <LabelPrimitive.Root
    ref={ref}
    className={cn(labelVariants(), className)}
    {...props}
  />
));
Label.displayName = LabelPrimitive.Root.displayName;

export function SettingLabel({
  htmlFor,
  children,
  hint,
}: {
  htmlFor: string;
  children: React.ReactNode;
  hint?: string | null;
}) {
  if (!hint) return <Label htmlFor={htmlFor}>{children}</Label>;
  return (
    <Hint text={hint}>
      <Label
        htmlFor={htmlFor}
        tabIndex={0}
        className="cursor-help underline decoration-dotted decoration-current/40 underline-offset-4"
      >
        {children}
      </Label>
    </Hint>
  );
}

export { Label };
