import type { Point } from "./transform";

export async function fetchSamples(jobId: string, indices: number[], signal: AbortSignal) {
  const params = new URLSearchParams({
    coil: String(indices.at(-2) ?? 0),
    partition: String(indices.at(-1) ?? 0),
  });
  if (indices.length > 2) params.set("batch", indices.slice(0, -2).join(","));
  const response = await fetch(`/api/jobs/${jobId}/trajectory?${params}`, { signal });
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Input unavailable" : "Cannot read input data or trajectory");
  }
  const meta: {
    shape: number[];
    indices: number[];
    display: Point;
    projection: boolean;
    subsampled: boolean;
  } = JSON.parse(response.headers.get("X-Trajectory")!);
  const buffer = await response.arrayBuffer();
  const count = meta.display[0] * meta.display[1];
  const points = new Float32Array(buffer, 0, 2 * count);
  const values = new Uint8Array(buffer, points.byteLength);

  let extent = 0;
  for (const value of points) {
    if (Number.isFinite(value)) extent = Math.max(extent, Math.abs(value));
  }
  // Use one pixel per k-space unit where possible, with zero at the center pixel.
  const center = Math.min(511, Math.ceil(extent));
  const scale = extent > center ? center / extent : 1;
  const side = 2 * center + 1;
  const size = side * side;
  const pixels = new Uint8Array(3 * size);
  for (let i = 0; i < count; i++) {
    const x = Math.round(center + points[2 * i] * scale);
    const y = Math.round(center - points[2 * i + 1] * scale);
    const index = y * side + x;
    if (!Number.isFinite(index) || values[i] < pixels[index]) continue;
    pixels[index] = values[i];
    pixels[size + index] = values[count + i];
    pixels[2 * size + index] = 255;
  }
  return {
    shape: meta.shape,
    indices: meta.indices,
    display: [side, side] as Point,
    stride: [1, 1] as Point,
    origin: [0, 0] as Point,
    cartesian: false,
    mask: true,
    pixels,
    center,
    scale,
    projection: meta.projection,
    subsampled: meta.subsampled,
  };
}
