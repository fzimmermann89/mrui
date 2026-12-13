import { Ban, Trash2 } from "lucide-react";
import { useAbortJob, useDeleteJob } from "@/api/client";
import type { Job, JobStatus } from "@/types";

interface JobListItemProps {
  job: Job;
  algorithm: string;
  isSelected: boolean;
  onSelect: () => void;
}

const labels: Record<JobStatus, string> = {
  started: "Running",
  finished: "Complete",
  failed: "Failed",
  stopped: "Stopped",
  canceled: "Canceled",
  queued: "Queued",
  deferred: "Deferred",
  scheduled: "Scheduled",
};

function formatTime(date: Date) {
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleDateString([], { month: "short", day: "numeric" });
}

export function JobListItem({ job, algorithm, isSelected, onSelect }: JobListItemProps) {
  const abortJob = useAbortJob();
  const deleteJob = useDeleteJob();
  const active = ["queued", "deferred", "scheduled", "started"].includes(job.status);
  const action = active ? abortJob : deleteJob;
  const missing = job.status === "finished" && !job.result_available;
  const status = missing ? "Result missing" : labels[job.status];
  const date = new Date(job.created_at);

  return (
    <li className="job-item group flex items-center" aria-current={isSelected || undefined}>
      <button
        type="button"
        onClick={onSelect}
        className="min-w-0 flex-1 text-left py-2.5 pl-3"
        title={job.name}
      >
        <span className="block truncate font-medium">{job.name}</span>
        <span className="mt-0.5 flex items-baseline gap-2 text-xs text-[var(--color-muted-foreground)]">
          <span className="truncate">{algorithm}</span>
          {job.status === "finished" && !missing ? (
            <time className="shrink-0 tabular-nums" dateTime={job.created_at} title={date.toLocaleString()}>
              {formatTime(date)}
            </time>
          ) : (
            <span className={active ? "text-[var(--color-accent)]" : "text-destructive"}>{status}</span>
          )}
        </span>
      </button>
      <button
        type="button"
        title={active ? "Abort" : "Delete"}
        aria-label={`${active ? "Abort" : "Delete"} ${job.name}`}
        disabled={action.isPending}
        onClick={() => action.mutate(job.id)}
        className="mr-1 p-2 text-[var(--color-muted-foreground)] hover:text-destructive [@media(hover:hover)]:opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
      >
        {active ? <Ban size={14} /> : <Trash2 size={14} />}
      </button>
    </li>
  );
}
