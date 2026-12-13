import { useAlgorithms, useJobs } from "@/api/client";
import { JobListItem } from "./JobListItem";

interface JobListProps {
  selectedJobId: string | null;
  onSelectJob: (jobId: string) => void;
}

export function JobList({ selectedJobId, onSelectJob }: JobListProps) {
  const { data, isLoading, error } = useJobs();
  const { data: algorithms } = useAlgorithms();

  if (error) return <p className="p-3 text-xs text-destructive">Couldn’t load jobs</p>;
  if (!data?.jobs.length) {
    return (
      <p className="p-3 text-xs text-[var(--color-muted-foreground)]">
        {isLoading ? "Loading jobs…" : "No jobs yet"}
      </p>
    );
  }

  const jobs = [...data.jobs].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
  return (
    <ul>
      {jobs.map((job) => (
        <JobListItem
          key={job.id}
          job={job}
          algorithm={
            algorithms?.algorithms.find((item) => item.id === job.algorithm)?.name ?? job.algorithm
          }
          isSelected={job.id === selectedJobId}
          onSelect={() => onSelectJob(job.id)}
        />
      ))}
    </ul>
  );
}
