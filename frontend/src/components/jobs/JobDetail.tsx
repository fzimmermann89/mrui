import { Activity, type ReactNode, useState } from "react";
import { isActive, jobStatus } from "@/lib/jobStatus";
import { useJob, useJobs, useAlgorithms, useAbortJob } from "@/api/client";
import { Columns2, RotateCcw, Download, ChevronDown, Loader2, AlertCircle, FileText, ScrollText } from "lucide-react";
import { getDownloadUrl, getInputDownloadUrl, getScriptDownloadUrl } from "@/api/client";
import { JobsButton } from "@/components/layout/MainLayout";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { isVisible, optionLabel } from "@/components/algorithms/registry";
import { VolumeViewer } from "@/components/viewer/VolumeViewer";
import { KSpaceViewer } from "@/components/viewer/KSpaceViewer";
import type { AlgorithmInfo, AlgorithmParams, Job, SignalModel } from "@/types";

interface JobDetailProps {
  jobId: string;
  onReconstruct: (job: Job) => void;
}

function formatParamLabel(key: string): string {
  return key.replace(/_/g, " ").replace(/^\w/, (char) => char.toUpperCase());
}

function describeSignal({ model, ...values }: SignalModel, algorithm?: AlgorithmInfo) {
  const signal = algorithm?.signal_models.find((item) => item.model === model);
  const rows = [{ label: "Signal model", value: signal?.label ?? model }];
  for (const [key, value] of Object.entries(values)) {
    const field = signal?.parameters.find((item) => item.key === key);
    rows.push({
      label: field?.title ?? key,
      value: typeof value === "number" ? String(value)
        : `${value.minimum}–${value.maximum}, ${value.samples} ${value.spacing}`,
    });
  }
  return rows;
}

function describeParams(params: AlgorithmParams, algorithms: AlgorithmInfo[]) {
  const algorithm = algorithms.find((item) => item.id === params.algorithm);
  const solver = params.algorithm === "quantitative"
    ? algorithms.find((item) => item.id === params.reconstruction)
    : undefined;
  const rows = Object.entries(params)
    .filter(([key, value]) => key !== "algorithm" && value != null && key !== "signal_model")
    .flatMap(([key, value]) => {
      const field = algorithm?.fields.find((field) => field.key === key)
        ?? solver?.fields.find((field) => field.group !== "postprocessing" && field.key === key);
      if (!field && solver?.fields.some((item) => item.key === key)) return [];
      if (field && !isVisible(field, params)) return [];
      const post = field?.group === "postprocessing";
      if (post && value === "none") return [];
      if (key === "times_ms" && !String(value).trim()) return { label: "Acquisition times", value: "From header" };
      return {
        label: post ? `Postprocessing / ${field.title}` : field?.title ?? formatParamLabel(key),
        value: key === "reconstruction" && solver
          ? solver.name
          : field?.enum ? optionLabel(field, String(value)) : String(value),
      };
    });
  if (params.algorithm === "quantitative") rows.push(...describeSignal(params.signal_model, algorithm));
  return rows;
}

export function JobDetail({ jobId, onReconstruct }: JobDetailProps) {
  const { data: job, isLoading, error } = useJob(jobId);
  const { data: algorithmsData } = useAlgorithms();
  const { data: jobs } = useJobs();
  const [compareId, setCompareId] = useState("");
  const abortJob = useAbortJob();
  const [raw, setRaw] = useState(false);
  const [showLogs, setShowLogs] = useState(false);

  if (isLoading) {
    return (
      <div className="h-full flex items-center justify-center">
        <Loader2 className="h-5 w-5 animate-spin text-[var(--color-muted-foreground)]" />
      </div>
    );
  }

  if (error || !job) {
    return (
      <div className="h-full flex items-center justify-center text-[var(--color-destructive)] gap-2 text-sm">
        <JobsButton />
        <AlertCircle className="h-4 w-4" />
        Failed to load job
      </div>
    );
  }

  const isFinished = job.status === "finished";
  const isFailed = job.status === "failed";
  const hasResult = isFinished && job.result_available !== false;

  const showRaw = !showLogs && raw && job.input_available;
  const showImage = !showRaw && !showLogs && hasResult && !!job.result_shape;

  const candidates = (jobs?.jobs ?? [])
    .filter(
      (other) =>
        other.id !== job.id &&
        other.status === "finished" &&
        other.result_available &&
        other.input_filename === job.input_filename &&
        other.result_shape?.join() === job.result_shape?.join(),
    )
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
  const comparison = candidates.find((other) => other.id === compareId);

  const algorithms = algorithmsData?.algorithms ?? [];
  const algorithmInfo = algorithms.find((alg) => alg.id === job.algorithm);
  const algorithmName = algorithmInfo?.name ?? job.algorithm;
  const algorithmDescription = algorithmInfo?.description;
  const paramRows = describeParams(job.params, algorithms);

  const date = new Date(job.created_at);
  const timeStr = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const dateStr = date.toLocaleDateString([], { month: "short", day: "numeric" });

  const logs = job.log_messages?.join("\n") ?? "";

  const renderHeader = (controls?: ReactNode) => (
    <header className="job-header shrink-0 min-h-11 px-3 py-1 border-b flex flex-wrap items-center gap-x-2 gap-y-1 bg-[var(--color-background)] text-xs text-[var(--color-muted-foreground)]">
      <div className="job-meta flex items-center min-w-0 gap-2">
        <JobsButton />
        <h2 className="text-sm font-medium truncate min-w-0 text-[var(--color-foreground)]" title={job.name}>
          {job.name}
        </h2>
        <TooltipProvider delayDuration={200}>
          <Tooltip>
            <TooltipTrigger asChild>
              <span tabIndex={0} className="truncate cursor-help hover:text-[var(--color-foreground)]">
                {algorithmName}
              </span>
            </TooltipTrigger>
            <TooltipContent side="bottom" className="text-xs max-w-[min(360px,95vw)]">
              <div className="space-y-1">
                {algorithmDescription && (
                  <p className="text-[var(--color-muted-foreground)] text-xs">{algorithmDescription}</p>
                )}
                {paramRows.length > 0 && (
                  <div className="space-y-0.5 pt-1 mt-1 border-t border-[var(--color-border)]">
                    {paramRows.map((row) => (
                      <div key={row.label} className="flex items-center justify-between gap-2 text-xs">
                        <span className="text-[var(--color-muted-foreground)]">{row.label}</span>
                        <span className="font-mono">{row.value}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>

        <time dateTime={job.created_at} className="hidden 2xl:block shrink-0 tabular-nums">
          {dateStr} {timeStr}
        </time>
        {job.input_available && (
          <a
            href={getInputDownloadUrl(jobId)}
            download
            title={`Download ${job.input_filename}`}
            className="hidden 2xl:flex shrink-0 hover:underline"
          >
            <FileText size={13} className="shrink-0" />
          </a>
        )}
      </div>
      {job.input_available && (
        <div className="flex rounded bg-[var(--color-muted)] p-0.5">
          {[false, true].map((kspace) => (
            <button
              key={String(kspace)}
              className="rounded px-2 h-6 font-medium aria-pressed:bg-brand aria-pressed:text-white"
              aria-pressed={!showLogs && raw === kspace}
              onClick={() => {
                setShowLogs(false);
                setRaw(kspace);
              }}
            >
              {kspace ? "K-space" : hasResult ? "Image" : "Status"}
            </button>
          ))}
        </div>
      )}
      {controls}
      <div className="job-actions ml-auto flex items-center gap-1 shrink-0">
        {hasResult && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant={comparison ? "secondary" : "ghost"}
                size="sm"
                className="h-6 px-2 text-xs gap-1"
                disabled={!showImage}
                title="Compare results"
                aria-label="Compare results"
              >
                <Columns2 className="w-3 h-3" />
                <span className="tablet-up">Compare</span>
                <ChevronDown className="w-2.5 h-2.5 opacity-50" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-w-80 max-h-72 overflow-y-auto">
              {comparison && (
                <DropdownMenuItem className="text-xs" onSelect={() => setCompareId("")}>
                  Stop comparing
                </DropdownMenuItem>
              )}
              <p className="px-2 py-1 text-xs text-[var(--color-muted-foreground)]">
                {candidates.length
                  ? "Same filename and result shape"
                  : "No other results with this filename and shape"}
              </p>
              {candidates.map((other) => (
                <DropdownMenuItem
                  key={other.id}
                  className="text-xs"
                  disabled={other.id === compareId}
                  onSelect={() => setCompareId(other.id)}
                >
                  <span className="truncate">
                    {other.name} <span className="ml-2 opacity-70">{other.algorithm}</span>
                  </span>
                  <span className="ml-auto shrink-0">{new Date(other.created_at).toLocaleString()}</span>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        {job.input_available && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onReconstruct(job)}
            className="h-6 px-2 text-xs gap-1"
            title="Reconstruct again"
            aria-label="Reconstruct again"
          >
            <RotateCcw className="w-3 h-3" />
            <span className="tablet-up">Reconstruct again</span>
          </Button>
        )}
        {(isFinished || isFailed) && (
          <Button
            variant={showLogs ? "secondary" : "ghost"}
            size="sm"
            onClick={() => setShowLogs(!showLogs)}
            className="h-6 px-2 text-xs font-medium gap-1"
            disabled={!logs}
            title="Toggle logs"
          >
            <ScrollText className="w-3 h-3" />
            <span className="tablet-up">Logs</span>
          </Button>
        )}

        {isFinished && hasResult && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                className="h-6 px-2 text-xs font-medium gap-1 text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]"
              >
                <Download aria-label="Export" className="w-3 h-3" />
                <span className="tablet-up">Export</span>
                <ChevronDown className="w-2.5 h-2.5 opacity-50" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-[100px]">
              <DropdownMenuItem asChild className="text-xs">
                <a href={getDownloadUrl(jobId, "h5")} download>
                  HDF5
                </a>
              </DropdownMenuItem>
              <DropdownMenuItem asChild className="text-xs">
                <a href={getDownloadUrl(jobId, "npy")} download>
                  NumPy
                </a>
              </DropdownMenuItem>
              <DropdownMenuItem asChild className="text-xs">
                <a href={getDownloadUrl(jobId, "nii")} download>
                  NIfTI
                </a>
              </DropdownMenuItem>
              <DropdownMenuItem asChild className="text-xs">
                <a href={getDownloadUrl(jobId, "dicom")} download>
                  DICOM (zip)
                </a>
              </DropdownMenuItem>
              <DropdownMenuItem asChild className="text-xs">
                <a href={getScriptDownloadUrl(jobId)} download>Python script</a>
              </DropdownMenuItem>
              {job.input_available && (
                <DropdownMenuItem asChild className="text-xs">
                  <a href={getInputDownloadUrl(jobId)} download>Input file</a>
                </DropdownMenuItem>
              )}
              {job.params.noise_filename && (
                <DropdownMenuItem asChild className="text-xs">
                  <a href={getInputDownloadUrl(jobId, "noise")} download>Noise file</a>
                </DropdownMenuItem>
              )}
              {job.params.pulseq_filename && (
                <DropdownMenuItem asChild className="text-xs">
                  <a href={getInputDownloadUrl(jobId, "pulseq")} download>Pulseq file</a>
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </header>
  );

  const renderStatus = () => {
    return (
      <div className="flex-1 overflow-hidden relative">
        {showLogs ? (
          <div className="absolute inset-0 bg-[var(--color-background)] z-10 p-3 overflow-auto">
            <pre className="text-xs font-mono whitespace-pre-wrap break-all text-[var(--color-foreground)] leading-relaxed">
              {logs}
            </pre>
          </div>
        ) : hasResult ? (
          <div className="h-full flex flex-col items-center justify-center text-[var(--color-muted-foreground)] gap-2">
            <Loader2 className="h-6 w-6 animate-spin" />
            <p className="text-sm">Preparing result...</p>
          </div>
        ) : isFinished ? (
          <div className="h-full flex flex-col items-center justify-center text-[var(--color-muted-foreground)] gap-2">
            <AlertCircle className="h-6 w-6 opacity-40" />
            <p className="text-sm">The result file is no longer available.</p>
          </div>
        ) : isActive(job) ? (
          <div className="h-full flex flex-col items-center justify-center text-[var(--color-muted-foreground)] gap-2">
            {job.iteration != null && "iterations" in job.params && typeof job.params.iterations === "number" ? (
              <progress aria-label="Reconstruction iterations" className="w-56 h-2 accent-primary" value={job.iteration} max={job.params.iterations} />
            ) : (
              <Loader2 className="h-6 w-6 animate-spin" />
            )}
            <p role="status" className="text-sm">{jobStatus(job)}</p>
            {job.cancel_requested ? (
              <p className="text-xs">Waiting for the current operation to finish.</p>
            ) : (
              <Button size="sm" variant="outline" disabled={abortJob.isPending} onClick={() => abortJob.mutate(job.id)}>
                Cancel job
              </Button>
            )}
            {abortJob.isError && abortJob.variables === job.id && !job.cancel_requested && (
              <p className="text-sm text-destructive">Could not cancel this job. Try again.</p>
            )}
          </div>
        ) : isFailed ? (
          <div className="h-full flex flex-col items-center justify-center text-[var(--color-destructive)] p-6 gap-2">
            <AlertCircle className="h-6 w-6" />
            <p className="text-sm font-medium">Reconstruction {job.status}</p>
            {job.error && (
              <div className="w-full max-w-2xl mt-2 bg-[var(--color-destructive)]/5 rounded border border-[var(--color-destructive)]/20 p-3 overflow-auto max-h-[50vh]">
                <pre className="text-xs font-mono whitespace-pre-wrap break-all text-[var(--color-destructive)]">
                  {job.error}
                </pre>
              </div>
            )}
          </div>
        ) : (
          <div className="h-full flex items-center justify-center text-[var(--color-muted-foreground)]">
            <p className="text-sm">{jobStatus(job)}</p>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="h-full flex flex-col @container/job">
      {hasResult && job.result_shape && (
        <Activity mode={showImage ? "visible" : "hidden"}>
          <VolumeViewer
            key={jobId}
            job={job}
            comparison={comparison}
            resultShape={job.result_shape}
            renderHeader={showImage ? renderHeader : () => null}
          />
        </Activity>
      )}
      {!showImage && !showRaw && renderHeader()}
      {showRaw && <KSpaceViewer jobId={jobId} renderHeader={renderHeader} />}
      {!showImage && !showRaw && renderStatus()}
    </div>
  );
}
