import { useState, useCallback, useRef, useEffect } from "react";
import { useMutation } from "@tanstack/react-query";
import { useForm, FormProvider, useWatch } from "react-hook-form";
import { Upload, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAlgorithms, useCreateJob } from "@/api/client";
import { cn } from "@/lib/utils";
import { AlgorithmFields } from "@/components/algorithms/AlgorithmFields";
import type { AlgorithmParams } from "@/types";

interface FormValues {
  name: string;
  params?: AlgorithmParams;
}

interface NewJobFormProps {
  onSuccess: (jobId: string) => void;
}

function isPulseqSelected(params: AlgorithmParams | undefined): boolean {
  return params?.trajectory_calculator === "pypulseq";
}

export function NewJobForm({ onSuccess }: NewJobFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [pulseqFile, setPulseqFile] = useState<File | null>(null);
  const embeddedTrajectory = file?.name.toLowerCase().endsWith(".mr2") ?? false;

  const { data: algorithmsData, isLoading: algorithmsLoading } = useAlgorithms();
  const createJob = useCreateJob();

  const methods = useForm<FormValues>({
    defaultValues: {
      name: "",
    },
  });

  const { register, handleSubmit, setValue, getValues } = methods;

  const algorithms = algorithmsData?.algorithms ?? [];
  const selectedParams = useWatch({ control: methods.control, name: "params" });
  const algorithmInfo = algorithms.find((item) => item.id === selectedParams?.algorithm);
  const firstAlgorithm = algorithms[0];

  useEffect(() => {
    if (!algorithmInfo && firstAlgorithm) {
      setValue("params", structuredClone(firstAlgorithm.default_params));
    }
  }, [algorithmInfo, firstAlgorithm, setValue]);

  const handleFileChange = useCallback(
    (selectedFile: File | null) => {
      setFile(selectedFile);
      if (selectedFile?.name.toLowerCase().endsWith(".mr2")) {
        setPulseqFile(null);
        setValue("params.trajectory_calculator", "auto");
      }
      if (selectedFile) {
        const nameWithoutExt = selectedFile.name.replace(/\.[^/.]+$/, "");
        const currentName = getValues("name");
        if (!currentName || currentName === file?.name.replace(/\.[^/.]+$/, "")) {
          setValue("name", nameWithoutExt);
        }
      }
    },
    [file, getValues, setValue],
  );

  const example = useMutation({
    mutationFn: async () => {
      const response = await fetch("/api/examples/shepp-logan.mr2");
      if (!response.ok) throw new Error("Failed to load the example");
      return new File([await response.blob()], "shepp-logan.mr2");
    },
    onSuccess: (input) => {
      if (!file) handleFileChange(input);
    },
  });

  function handleAlgorithmChange(id: string) {
    const algorithm = algorithms.find((item) => item.id === id);
    if (!algorithm) return;
    setValue("params", structuredClone(algorithm.default_params), { shouldDirty: true });
    setPulseqFile(null);
  }

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setIsDragging(false);
      const droppedFile = e.dataTransfer.files[0];
      if (droppedFile) {
        handleFileChange(droppedFile);
      }
    },
    [handleFileChange],
  );

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
  }, []);

  const onSubmit = async (data: FormValues) => {
    if (!file || !data.params) return;

    const formData = new FormData();
    formData.append("file", file);
    formData.append("algorithm", data.params.algorithm);
    if (data.name.trim()) {
      formData.append("name", data.name.trim());
    }

    if (pulseqFile && isPulseqSelected(data.params)) {
      formData.append("pulseq_file", pulseqFile);
    }
    formData.append("params", JSON.stringify(data.params));

    try {
      const result = await createJob.mutateAsync(formData);
      onSuccess(result.job.id);
    } catch {
      // Error handled by mutation
    }
  };

  return (
    <div className="max-w-lg mx-auto p-5">
      <h2 className="text-lg font-semibold mb-6">New reconstruction</h2>

      <FormProvider {...methods}>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".h5,.ismrmrd,.mr2,.mrd"
              onChange={(e) => handleFileChange(e.target.files?.[0] || null)}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              onDrop={handleDrop}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              className={cn(
                "flex items-center justify-center gap-2 w-full border border-dashed rounded-md py-6 px-3 text-sm hover:border-brand",
                isDragging ? "border-brand bg-brand/5" : "border-[var(--color-input)]",
              )}
            >
              <Upload size={17} className="shrink-0 text-[var(--color-accent)]" />
              <span className="truncate">{file?.name ?? "Choose or drop an ISMRMRD or MR2 file"}</span>
            </button>
            {!file && (
              <Button
                type="button"
                variant="link"
                size="sm"
                disabled={example.isPending}
                onClick={() => example.mutate()}
              >
                {example.isPending ? "Loading example…" : example.isError ? "Retry Shepp–Logan example" : "Use Shepp–Logan example"}
              </Button>
            )}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="name">Job name</Label>
            <Input id="name" {...register("name")} placeholder="Defaults to the file name" />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="algorithm">Algorithm</Label>
            <Select
              value={algorithmInfo?.id ?? ""}
              onValueChange={handleAlgorithmChange}
              disabled={algorithmsLoading || algorithms.length === 0}
            >
              <SelectTrigger id="algorithm">
                <SelectValue placeholder="Select algorithm" />
              </SelectTrigger>
              <SelectContent>
                {algorithms.map((alg) => (
                  <SelectItem key={alg.id} value={alg.id}>
                    {alg.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {algorithmInfo && (
              <p className="text-xs text-[var(--color-muted-foreground)]">{algorithmInfo.description}</p>
            )}
            {algorithms.length === 0 && !algorithmsLoading && (
              <p className="text-xs text-[var(--color-muted-foreground)]">No algorithms available</p>
            )}
          </div>

          {algorithmInfo && selectedParams && (
            <AlgorithmFields
              key={algorithmInfo.id}
              algorithm={algorithmInfo}
              embeddedTrajectory={embeddedTrajectory}
            />
          )}

          {isPulseqSelected(selectedParams) && (
            <div className="space-y-1.5">
              <Label htmlFor="pulseq">Pulseq sequence (.seq)</Label>
              <Input
                id="pulseq"
                type="file"
                accept=".seq"
                onChange={(event) => setPulseqFile(event.target.files?.[0] ?? null)}
              />
            </div>
          )}

          <Button
            type="submit"
            disabled={
              !file ||
              !algorithmInfo ||
              createJob.isPending ||
              !selectedParams ||
              (isPulseqSelected(selectedParams) && !pulseqFile)
            }
            className="w-full"
          >
            {createJob.isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin mr-2" />
                Submitting...
              </>
            ) : (
              "Run reconstruction"
            )}
          </Button>

          {createJob.isError && (
            <p className="text-sm text-[var(--color-destructive)] text-center">
              {createJob.error?.message || "Failed to create job"}
            </p>
          )}
        </form>
      </FormProvider>
    </div>
  );
}
