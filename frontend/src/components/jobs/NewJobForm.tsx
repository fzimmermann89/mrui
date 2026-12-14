import { useState, useCallback, useRef, useEffect } from "react";
import { useForm, FormProvider, useWatch } from "react-hook-form";
import { Upload, Loader2 } from "lucide-react";
import { JobsButton } from "@/components/layout/MainLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label, SettingLabel } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAlgorithms, useCreateJob } from "@/api/client";
import { cn } from "@/lib/utils";
import { hiddenOptionFields } from "@/components/algorithms/registry";
import { AlgorithmFields } from "@/components/algorithms/AlgorithmFields";
import { downloadZenodoFile } from "./zenodo";
import type { AlgorithmParams, Job } from "@/types";

interface FormValues {
  name: string;
  params?: AlgorithmParams;
  pulseq?: FileList;
  noise?: FileList;
}

interface NewJobFormProps {
  source: Job | null;
  onSuccess: (jobId: string) => void;
}

function isPulseqSelected(params: AlgorithmParams | undefined): boolean {
  return params?.trajectory_calculator === "pypulseq";
}

export function NewJobForm({ source, onSuccess }: NewJobFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const [link, setLink] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const [download, setDownload] = useState<AbortController | null>(null);
  useEffect(() => () => download?.abort(), [download]);

  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const embeddedTrajectory = (source?.input_filename ?? file?.name)?.toLowerCase().endsWith(".mr2") ?? false;

  const { data: algorithmsData, isLoading: algorithmsLoading } = useAlgorithms();
  const createJob = useCreateJob();

  const methods = useForm<FormValues>({
    defaultValues: {
      name: source?.name ?? "",
      params: source ? { ...source.params, noise_filename: null, pulseq_filename: null } : undefined,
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
      download?.abort();
      setLink("");
      setDownloadError("");
      setFile(selectedFile);
      if (selectedFile?.name.toLowerCase().endsWith(".mr2")) {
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
    [download, file, getValues, setValue],
  );

  async function loadZenodo() {
    const controller = new AbortController();
    setDownload(controller);
    setDownloadError("");
    try {
      const measurement = await downloadZenodoFile(link, controller.signal);
      if (!controller.signal.aborted) handleFileChange(measurement);
    } catch (error) {
      if (!controller.signal.aborted && error instanceof Error) setDownloadError(error.message);
    } finally {
      setDownload(null);
    }
  }

  function handleAlgorithmChange(id: string) {
    const algorithm = algorithms.find((item) => item.id === id);
    if (!algorithm) return;
    const shared = algorithm.fields.filter(({ shared }) => shared).map(({ key }) => key);
    const retained = Object.entries(getValues("params") ?? {}).filter(([key]) => shared.includes(key));
    setValue("params", { ...algorithm.default_params, ...Object.fromEntries(retained) }, { shouldDirty: true });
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
    if (link || !data.params) return;

    const formData = new FormData();
    if (source) formData.append("source_job_id", source.id);
    else if (file) formData.append("file", file);
    else return;
    const { algorithm, ...params } = data.params;
    formData.append("algorithm", algorithm);
    if (data.name.trim()) {
      formData.append("name", data.name.trim());
    }

    const pulseq = data.pulseq?.[0];
    const noise = data.noise?.[0];
    if (pulseq) formData.append("pulseq_file", pulseq);
    if (noise) formData.append("noise_file", noise);
    const hidden = hiddenOptionFields(algorithmInfo?.fields ?? [], params);
    const active = Object.entries(params).filter(([key]) => !hidden.has(key));
    formData.append("params", JSON.stringify(Object.fromEntries(active)));

    try {
      const result = await createJob.mutateAsync(formData);
      onSuccess(result.job.id);
    } catch {
      // Error handled by mutation
    }
  };

  return (
    <div className="@container max-w-xl mx-auto p-4">
      <FormProvider {...methods}>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-3">
          <div className="flex flex-col gap-2 @sm:flex-row @sm:items-center @sm:justify-between">
            <div className="flex items-center gap-2">
              <JobsButton />
              <h2 className="text-lg font-semibold">New reconstruction</h2>
            </div>
            <Button
              type="submit"
              disabled={
                !!link ||
                (!file && !source) ||
                !algorithmInfo ||
                createJob.isPending ||
                !selectedParams
              }
              className="w-full @sm:w-44"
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
          </div>

          {source ? (
            <p className="truncate text-sm" title={source.input_filename}>{source.input_filename}</p>
          ) : (
            <div>
              <input
                ref={fileInputRef}
                type="file"
                accept=".h5,.ismrmrd,.mr2,.mrd"
                onChange={(e) => {
                  handleFileChange(e.target.files?.[0] ?? null);
                  e.target.value = "";
                }}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                onDrop={handleDrop}
                onDragOver={handleDragOver}
                onDragLeave={handleDragLeave}
                className={cn(
                  "flex items-center justify-center gap-2 w-full border border-dashed rounded-md p-3 text-sm hover:border-brand",
                  isDragging ? "border-brand bg-brand/5" : "border-[var(--color-input)]",
                )}
              >
                <Upload size={17} className="shrink-0 text-[var(--color-accent)]" />
                <span className="truncate">{file?.name ?? "Choose or drop an ISMRMRD or MR2 file"}</span>
              </button>
              <div className="mt-2 flex gap-2">
                <Input
                  className="min-w-0"
                  aria-label="Public Zenodo file link"
                  placeholder="Or paste a public Zenodo file link"
                  value={link}
                  disabled={!!download || createJob.isPending}
                  onChange={(event) => {
                    setLink(event.target.value.trim());
                    setDownloadError("");
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      if (link) void loadZenodo();
                    }
                  }}
                />
                <Button
                  type="button"
                  variant="outline"
                  className="w-20 shrink-0"
                  disabled={!link || createJob.isPending}
                  onClick={() => download ? download.abort() : loadZenodo()}
                >
                  {download ? "Cancel" : "Load"}
                </Button>
              </div>
              {downloadError && (
                <p role="alert" className="mt-1 text-xs text-[var(--color-destructive)]">
                  {downloadError}
                </p>
              )}
            </div>
          )}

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
              <p className="min-h-8 text-xs text-[var(--color-muted-foreground)]">{algorithmInfo.description}</p>
            )}
            {algorithms.length === 0 && !algorithmsLoading && (
              <p className="text-xs text-[var(--color-muted-foreground)]">No algorithms available</p>
            )}
          </div>

          {algorithmInfo && selectedParams && (
            <AlgorithmFields
              key={algorithmInfo.id}
              algorithm={algorithmInfo}
              algorithms={algorithms}
              embeddedTrajectory={embeddedTrajectory}
            />
          )}

          <div className="grid grid-cols-1 gap-x-4 gap-y-3 empty:hidden @sm:grid-cols-2">
            {isPulseqSelected(selectedParams) && (
              <div className="min-w-0 space-y-1.5">
                <SettingLabel
                  htmlFor="pulseq"
                  hint="Use the sequence that produced this scan. PyPulseq calculates sample coordinates from it."
                >
                  Pulseq sequence (.seq)
                </SettingLabel>
                <Input
                  id="pulseq"
                  type="file"
                  accept=".seq"
                  required={!source?.params.pulseq_filename}
                  {...register("pulseq", { shouldUnregister: true })}
                />
                {source?.params.pulseq_filename && (
                  <p className="text-xs break-all">Using {source.params.pulseq_filename} unless replaced</p>
                )}
              </div>
            )}

            {selectedParams?.prewhitening === "upload" && (
              <div className="min-w-0 space-y-1.5 @sm:col-start-2">
                <SettingLabel
                  htmlFor="noise"
                  hint="Use a noise measurement from the same receiver setup with the same coils in the same order."
                >
                  Noise measurement
                </SettingLabel>
                <Input
                  id="noise"
                  type="file"
                  accept=".h5,.ismrmrd,.mrd,.mr2"
                  required={!source?.params.noise_filename}
                  {...register("noise", { shouldUnregister: true })}
                />
                {source?.params.noise_filename && (
                  <p className="text-xs break-all">Using {source.params.noise_filename} unless replaced</p>
                )}
              </div>
            )}
          </div>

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
