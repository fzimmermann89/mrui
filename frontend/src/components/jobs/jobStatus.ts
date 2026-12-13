import type { Job, JobStatus } from "@/types";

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

export function isActive(job: Job) {
  return ["queued", "deferred", "scheduled", "started"].includes(job.status);
}

export function jobStatus(job: Job) {
  if (job.status === "finished" && !job.result_available) return "Result missing";
  if (job.status !== "started") return labels[job.status];
  if (job.cancel_requested) return "Stopping…";
  const stage = job.stage ?? labels.started;
  return job.iteration != null && "iterations" in job.params
    ? `${stage} ${job.iteration}/${job.params.iterations}`
    : stage;
}
