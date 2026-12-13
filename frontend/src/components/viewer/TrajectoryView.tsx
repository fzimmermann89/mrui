import { useEffect, useRef, useState, type PointerEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { IndexControl } from "./ViewerControls";
import { useWheelStep } from "./useWheelStep";

interface Props {
  jobId: string;
  batch: number[];
  partition: number;
}

interface Trajectory {
  display: [number, number];
  projection: boolean;
  readouts: number;
  subsampled: boolean;
  points: Float32Array;
}

const size = 1024;
const center = size / 2;

async function fetchTrajectory(url: string, signal: AbortSignal): Promise<Trajectory> {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error("Cannot read trajectory");
  const points = new Float32Array(await response.arrayBuffer());
  let extent = 0;
  for (const value of points) {
    if (Number.isFinite(value)) extent = Math.max(extent, Math.abs(value));
  }
  // Map both axes to the same canvas scale, with positive ky pointing up.
  const scale = (center - 48) / (extent || 1);
  for (let i = 0; i < points.length; i += 2) {
    points[i] = center + points[i] * scale;
    points[i + 1] = center - points[i + 1] * scale;
  }
  return { ...JSON.parse(response.headers.get("X-Trajectory")!), points };
}

function Plot({ data }: { data: Trajectory }) {
  const background = useRef<HTMLCanvasElement>(null);
  const highlight = useRef<HTMLCanvasElement>(null);
  const [index, setIndex] = useState(0);
  const { display: [count, samples], points } = data;
  const wheel = useWheelStep((delta) => setIndex(Math.max(0, Math.min(count - 1, index + delta))));

  useEffect(() => {
    const ctx = background.current!.getContext("2d")!;
    ctx.clearRect(0, 0, size, size);
    ctx.fillStyle = "#475569";
    ctx.fillRect(0, center, size, 1);
    ctx.fillRect(center, 0, 1, size);
    ctx.fillStyle = "#cbd5e1";
    ctx.font = "26px sans-serif";
    ctx.fillText("kx", size - 37, center - 10);
    ctx.fillText("ky", center + 10, 28);
    ctx.fillStyle = "rgba(203, 213, 225, 0.6)";
    for (let i = 0; i < points.length; i += 2) {
      ctx.fillRect(points[i] - 1, points[i + 1] - 1, 2, 2);
    }
  }, [points]);

  useEffect(() => {
    const ctx = highlight.current!.getContext("2d")!;
    ctx.clearRect(0, 0, size, size);
    ctx.fillStyle = "#3b82f6";
    const start = index * samples * 2;
    for (let i = start; i < start + samples * 2; i += 2) {
      ctx.fillRect(points[i] - 3, points[i + 1] - 3, 6, 6);
    }
  }, [points, samples, index]);

  function selectNearest(event: PointerEvent<HTMLCanvasElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = size / rect.width;
    const x = (event.clientX - rect.left) * ratio;
    const y = (event.clientY - rect.top) * ratio;
    let closest = (10 * ratio) ** 2;
    let next = index;
    for (let i = 0; i < points.length; i += 2) {
      const distance = (points[i] - x) ** 2 + (points[i + 1] - y) ** 2;
      if (distance < closest) {
        closest = distance;
        next = Math.floor(i / (2 * samples));
      }
    }
    setIndex(next);
  }

  return (
    <div className="relative flex h-full min-h-0 flex-col">
      <div ref={wheel} className="grid min-h-0 flex-1 place-items-center bg-black [container-type:size]">
        <div className="relative size-[min(100cqw,100cqh)]">
          <canvas ref={background} width={size} height={size} className="size-full" />
          <canvas
            ref={highlight}
            width={size}
            height={size}
            aria-label="Readout in k-space"
            className="absolute inset-0 size-full cursor-crosshair touch-none"
            onPointerMove={selectNearest}
            onPointerDown={selectNearest}
          />
        </div>
      </div>
      <div className="absolute bottom-2 left-2 flex items-center gap-3 rounded bg-[var(--color-background)] text-[var(--color-foreground)] px-2 py-1 text-[11px]">
        <IndexControl
          label={count < data.readouts ? "Sampled readout" : "Readout"}
          count={count}
          index={index}
          onChange={setIndex}
        />
        {data.projection && <span>kx–ky projection</span>}
        {data.subsampled && count === data.readouts && <span>Subsampled</span>}
      </div>
    </div>
  );
}

export function TrajectoryView({ jobId, batch, partition }: Props) {
  const params = new URLSearchParams({ partition: String(partition) });
  if (batch.length) params.set("batch", batch.join(","));
  const url = `/api/jobs/${jobId}/trajectory?${params}`;
  const { data, error, refetch } = useQuery({
    queryKey: ["trajectory", jobId, batch, partition],
    queryFn: ({ signal }) => fetchTrajectory(url, signal),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });
  if (error) return (
    <p role="alert" className="text-center p-4">
      {error.message}
      <button className="ml-2 underline" onClick={() => void refetch()}>Retry</button>
    </p>
  );
  if (!data) return <p>Loading trajectory…</p>;
  return <Plot key={url} data={data} />;
}
