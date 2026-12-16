import { Ban, Trash2 } from "lucide-react";
import { useAbortJob, useDeleteJob } from "@/api/client";
import type { Job } from "@/types";
import { isActive, jobStatus } from "@/lib/jobStatus";

interface JobListItemProps {
  job: Job;
  algorithm: string;
  isSelected: boolean;
  onSelect: () => void;
}

function formatTime(date: Date) {
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleDateString([], { month: "short", day: "numeric" });
}

export function JobListItem({ job, algorithm, isSelected, onSelect }: JobListItemProps) {
  const abortJob = useAbortJob();
  const deleteJob = useDeleteJob();
  const active = isActive(job);
  const action = active ? abortJob : deleteJob;
  const problem = job.status === "failed" || (job.status === "finished" && !job.result_available);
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
          {job.status === "finished" && job.result_available ? (
            <time className="shrink-0 tabular-nums" dateTime={job.created_at} title={date.toLocaleString()}>
              {formatTime(date)}
            </time>
          ) : (
            <span className={active ? "text-[var(--color-accent)]" : problem ? "text-destructive" : ""}>
              {jobStatus(job)}
            </span>
          )}
        </span>
      </button>
      <button
        type="button"
        title={active ? "Cancel" : "Delete"}
        aria-label={`${active ? "Cancel" : "Delete"} ${job.name}`}
        disabled={action.isPending || (active && job.cancel_requested)}
        onClick={() => action.mutate(job.id)}
        className="mr-1 p-2 text-[var(--color-muted-foreground)] hover:text-destructive [@media(hover:hover)]:opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
      >
        {active ? <Ban size={14} /> : <Trash2 size={14} />}
      </button>
    </li>
  );
}
