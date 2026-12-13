import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";

interface Plane {
  shape: number[];
  indices: number[];
  display: [number, number];
  cartesian: boolean;
  pixels: Uint8Array;
}

async function fetchPlane(jobId: string, selection: string, signal: AbortSignal): Promise<Plane> {
  const response = await fetch(`/api/jobs/${jobId}/kspace?${selection}`, { signal });
  if (!response.ok) {
    throw new Error(
      response.status === 404 ? "Input unavailable" : "Cannot read input data or trajectory",
    );
  }
  return {
    ...JSON.parse(response.headers.get("X-Kspace")!),
    pixels: new Uint8Array(await response.arrayBuffer()),
  };
}

function PlaneView({ jobId }: { jobId: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [selection, setSelection] = useState("");
  const [phase, setPhase] = useState(false);
  const { data, error, isFetching } = useQuery({
    queryKey: ["kspace", jobId, selection],
    queryFn: ({ signal }) => fetchPlane(jobId, selection, signal),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });

  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!data || !context) return;
    const [height, width] = data.display;
    const image = context.createImageData(width, height);
    const offset = phase ? width * height : 0;
    for (let i = 0; i < width * height; i++) {
      const value = data.pixels[offset + i];
      image.data[4 * i] = image.data[4 * i + 1] = image.data[4 * i + 2] = value;
      image.data[4 * i + 3] = 255;
    }
    context.putImageData(image, 0, 0);
  }, [data, phase]);

  if (error) return <p role="alert">{error.message}</p>;
  if (!data) return <p>Loading input…</p>;

  const [rows, columns] = data.shape.slice(-2);
  const sizes = data.shape.slice(0, -2);
  const labels = [
    ...sizes.slice(0, -2).map((_, i) => (sizes.length === 3 ? "Batch / slice" : `Batch ${i + 1}`)),
    "Coil",
    "Partition",
  ];
  return (
    <>
      <form
        className="flex flex-wrap items-center gap-3 mb-2"
        onSubmit={(event) => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          const indices = labels.map((label) => Number(fields.get(label) ?? 1) - 1);
          setSelection(
            new URLSearchParams({
              batch: indices.slice(0, -2).join(","),
              coil: String(indices.at(-2)),
              partition: String(indices.at(-1)),
            }).toString(),
          );
        }}
      >
        {sizes.map(
          (size, i) =>
            size > 1 && (
              <label key={labels[i]}>
                {labels[i]}{" "}
                <input
                  name={labels[i]}
                  type="number"
                  min={1}
                  max={size}
                  defaultValue={1}
                  required
                  className="w-16 border rounded px-1 py-1"
                />{" "}
                / {size}
              </label>
            ),
        )}
        {sizes.some((size) => size > 1) && (
          <Button size="sm" variant="secondary" disabled={isFetching}>
            Show
          </Button>
        )}
        <select
          className="ml-auto bg-[var(--color-background)]"
          aria-label="Display"
          value={phase ? "phase" : "log"}
          onChange={(e) => setPhase(e.target.value === "phase")}
        >
          <option value="log">Log magnitude (−80 to 0 dB)</option>
          <option value="phase">Phase (−π to π)</option>
        </select>
      </form>
      <canvas
        ref={canvas}
        width={data.display[1]}
        height={data.display[0]}
        className="w-full h-[min(60dvh,640px)] bg-black object-contain [image-rendering:pixelated]"
      />
      <p aria-live="polite" className="mt-2 text-[var(--color-muted-foreground)]">
        {sizes.map((size, i) => size > 1 && `${labels[i]} ${data.indices[i] + 1}, `)}
        {isFetching
          ? "Loading…"
          : data.cartesian
            ? "Cartesian k-space (ky × kx)"
            : "Sample order (readouts × samples)"}
        {"  "}
        {rows} × {columns}
        {(rows !== data.display[0] || columns !== data.display[1]) && " (subsampled)"}
      </p>
    </>
  );
}

export function KSpaceViewer({ jobId }: { jobId: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        size="sm"
        variant="ghost"
        className="h-6 px-2"
        onClick={() => {
          setOpen(true);
          dialog.current?.showModal();
        }}
      >
        K-space
      </Button>
      <dialog
        ref={dialog}
        onKeyDown={(event) => event.stopPropagation()}
        onClose={() => setOpen(false)}
        aria-label="Raw k-space"
        className="m-auto w-3xl max-w-[95vw] rounded-lg p-4 bg-[var(--color-background)] text-[var(--color-foreground)] backdrop:bg-black/60"
      >
        <div className="flex items-center justify-between mb-3">
          <h2 className="font-semibold">Raw k-space</h2>
          <button aria-label="Close" onClick={() => dialog.current?.close()}>
            <X size={16} />
          </button>
        </div>
        {open && <PlaneView jobId={jobId} />}
      </dialog>
    </>
  );
}
