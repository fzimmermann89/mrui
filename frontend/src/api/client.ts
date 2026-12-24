import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { isActive } from "@/lib/jobStatus";
import type {
  Job,
  JobsListResponse,
  AlgorithmsResponse,
  CreateJobResponse,
  DownloadFormat,
} from "@/types";

export interface SliceMetadata {
  shape: [number, number];
  dtype: "float32";
  order: string;
  batchIndex: number[];
  orientation: "yx" | "zx" | "zy";
  sliceIndex: number;
}

const API_BASE = "/api";

// Fetch all jobs
async function fetchJobs(): Promise<JobsListResponse> {
  const res = await fetch(`${API_BASE}/jobs`);
  if (res.status === 401) window.location.reload();
  if (!res.ok) throw new Error("Failed to fetch jobs");
  return res.json();
}

// Fetch single job details
async function fetchJob(jobId: string): Promise<Job> {
  const res = await fetch(`${API_BASE}/jobs/${jobId}`);
  if (!res.ok) throw new Error("Failed to fetch job");
  return res.json();
}

// Fetch available algorithms
async function fetchAlgorithms(): Promise<AlgorithmsResponse> {
  const res = await fetch(`${API_BASE}/algorithms`);
  if (!res.ok) throw new Error("Failed to fetch algorithms");
  return res.json();
}

// Create a new job
async function createJob(formData: FormData): Promise<CreateJobResponse> {
  const res = await fetch(`${API_BASE}/jobs`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    const error = await res.text();
    throw new Error(error || "Failed to create job");
  }
  return res.json();
}

async function abortJob(jobId: string): Promise<Job> {
  const res = await fetch(`${API_BASE}/jobs/${jobId}/abort`, { method: "POST" });
  if (!res.ok) {
    const error = await res.text();
    throw new Error(error || "Failed to abort job");
  }
  return res.json();
}

async function deleteJob(jobId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/jobs/${jobId}`, { method: "DELETE" });
  if (!res.ok) {
    const error = await res.text();
    throw new Error(error || "Failed to delete job");
  }
}

export type Display = {
  component: "magnitude" | "phase" | "real" | "imaginary";
  coil?: number;
};

function displayParams(batch: number[], {component, coil}: Display) {
  const params = new URLSearchParams({component});
  if (coil !== undefined) params.set("coil", String(coil));
  if (batch.length) params.set("batch", batch.join(","));
  return params;
}

export async function fetchSlice(
  jobId: string,
  orientation: "yx" | "zx" | "zy",
  index: number,
  batchIndices: number[],
  display: Display,
  signal?: AbortSignal
): Promise<{ data: Float32Array; metadata: SliceMetadata }> {
  const params = displayParams(batchIndices, display);
  params.set("orientation", orientation);
  params.set("index", String(index));
  const url = `${API_BASE}/jobs/${jobId}/slice?${params.toString()}`;
  const res = await fetch(url, { signal });
  if (!res.ok) {
    if (res.status === 409) throw new Error("Job not finished");
    throw new Error("Failed to fetch slice");
  }

  const shapeHeader = res.headers.get("X-Slice-Shape") || "";
  const order = res.headers.get("X-Order") || "C";
  const batchIndexHeader = res.headers.get("X-Batch-Index") || "";
  const orientationHeader = (res.headers.get("X-Orientation") || "yx") as
    | "yx"
    | "zx"
    | "zy";
  const sliceIndexHeader = parseInt(res.headers.get("X-Slice-Index") || "0", 10);

  const shape = shapeHeader.split(",").map(Number).filter((n) => !isNaN(n));
  if (shape.length !== 2) {
    throw new Error("Invalid slice shape header");
  }

  const buffer = await res.arrayBuffer();
  const data = new Float32Array(buffer);

  const metadata: SliceMetadata = {
    shape: [shape[0], shape[1]],
    dtype: "float32",
    order,
    batchIndex: batchIndexHeader
      .split(",")
      .map(Number)
      .filter((n) => !isNaN(n)),
    orientation: orientationHeader,
    sliceIndex: Number.isFinite(sliceIndexHeader) ? sliceIndexHeader : index,
  };

  return { data, metadata };
}

export type WindowStats = import("@/types/generated").components["schemas"]["WindowStatsResponse"];

export async function fetchWindowStats(
  jobId: string,
  batchIndices: number[],
  display: Display,
  signal?: AbortSignal
): Promise<WindowStats> {
  const params = displayParams(batchIndices, display);
  const url = `${API_BASE}/jobs/${jobId}/window-stats?${params}`;
  const res = await fetch(url, { signal });
  if (!res.ok) {
    throw new Error("Failed to fetch window stats");
  }
  return res.json();
}

// Download result file
export function getDownloadUrl(jobId: string, format: DownloadFormat): string {
  return `${API_BASE}/jobs/${jobId}/download?format=${format}`;
}

export function getScriptDownloadUrl(jobId: string): string {
  return `${API_BASE}/jobs/${jobId}/script`;
}

export function getKSpaceDownloadUrl(jobId: string): string {
  return `${API_BASE}/jobs/${jobId}/kspace.mr2`;
}

export function getInputDownloadUrl(jobId: string, kind: "data" | "noise" | "pulseq" = "data"): string {
  return `${API_BASE}/jobs/${jobId}/input?kind=${kind}`;
}

// React Query hooks

export function useJobs() {
  return useQuery({
    queryKey: ["jobs"],
    queryFn: fetchJobs,
    refetchOnWindowFocus: true,
    refetchInterval: ({ state }) => state.data?.jobs.some(isActive) ? 3000 : false,
    staleTime: 1000,
  });
}

export function useJob(jobId: string | undefined) {
  return useQuery({
    queryKey: ["job", jobId],
    queryFn: () => fetchJob(jobId!),
    enabled: !!jobId,
    refetchOnWindowFocus: true,
    refetchInterval: ({ state }) => state.data && isActive(state.data) ? 2000 : false,
    staleTime: 500,
  });
}

export function useAlgorithms() {
  return useQuery({
    queryKey: ["algorithms"],
    queryFn: fetchAlgorithms,
    staleTime: 60000, // Algorithms don't change often
  });
}

export function useCreateJob() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: createJob,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
}

export function useAbortJob() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: abortJob,
    onSettled: (_data, _error, jobId) => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["job", jobId] });
    },
  });
}

export function useDeleteJob() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: deleteJob,
    onSuccess: (_data, jobId) => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["job", jobId] });
    },
  });
}
