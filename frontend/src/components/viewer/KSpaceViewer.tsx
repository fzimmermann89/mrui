import { useEffect, useEffectEvent, type ReactNode, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { IndexControl, ViewerToolbar, WindowControls, type Preset } from "./ViewerControls";
import { useImageGestures } from "./useImageGestures";
import { fetchSamples } from "./trajectorySamples";
import { TrajectoryView } from "./TrajectoryView";
import type { Point } from "./transform";
import { usePlaneCanvas } from "./usePlaneCanvas";
import type { ColormapName } from "./colormaps";

type RenderHeader = (controls?: ReactNode) => ReactNode;

type Layout = "readouts" | "samples" | "trajectory";
type Plane = RawPlane | Awaited<ReturnType<typeof fetchSamples>>;

interface RawPlane {
  shape: number[];
  indices: number[];
  display: Point;
  stride: Point;
  origin: Point;
  cartesian: boolean;
  mask?: boolean;
  pixels: Uint8Array;
}

async function fetchPlane(jobId: string, indices: number[], signal: AbortSignal): Promise<Plane> {
  const params = new URLSearchParams();
  if (indices.length) {
    params.set("batch", indices.slice(0, -2).join(","));
    params.set("coil", String(indices.at(-2)));
    params.set("partition", String(indices.at(-1)));
  }
  const response = await fetch(`/api/jobs/${jobId}/kspace?${params}`, { signal });
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Input unavailable" : "Cannot read input data or trajectory");
  }
  return {
    ...JSON.parse(response.headers.get("X-Kspace")!),
    pixels: new Uint8Array(await response.arrayBuffer()),
  };
}

function decodePlane(plane: Plane, phase: boolean) {
  const size = plane.display[0] * plane.display[1];
  const image = new Float32Array(size);
  const histogram = Array<number>(256).fill(0);
  const extent: Point = phase ? [-Math.PI, Math.PI] : [-80, 0];
  const value = (bin: number) => extent[0] + (bin / 255) * (extent[1] - extent[0]);
  let count = 0;
  for (let i = 0; i < size; i++) {
    if (plane.mask && !plane.pixels[2 * size + i]) {
      image[i] = NaN;
      continue;
    }
    const bin = plane.pixels[(phase ? size : 0) + i];
    image[i] = value(bin);
    histogram[bin]++;
    count++;
  }
  function percentile(q: number) {
    let n = Math.floor(q * count);
    return value(histogram.findIndex((frequency) => (n -= frequency) < 0));
  }
  function limits(q: number): Point {
    const low = percentile(q);
    const high = percentile(1 - q);
    return low < high ? [low, high] : extent;
  }
  return { image, histogram, extent, auto: phase ? extent : limits(0.01), robust: limits(0.001) };
}

export function KSpaceViewer({ jobId, renderHeader }: { jobId: string; renderHeader: RenderHeader }) {
  const [layout, setLayout] = useState<Layout>("readouts");
  const [selection, setSelection] = useState<number[]>([]);
  const [requested, setRequested] = useState(selection);
  const [previous, setPrevious] = useState<Plane>();
  useEffect(() => {
    if (selection === requested) return;
    const timer = setTimeout(() => setRequested(selection), 120);
    return () => clearTimeout(timer);
  }, [selection, requested]);

  const samples = layout === "samples";
  const query = useQuery<Plane>({
    queryKey: ["kspace", jobId, requested, samples],
    queryFn: ({ signal }) => (samples ? fetchSamples : fetchPlane)(jobId, requested, signal),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });
  // Keep the last readable plane and its controls available after a failed request.
  if (query.data && query.data !== previous) setPrevious(query.data);
  const plane = query.data ?? previous;
  const busy = selection !== requested || query.isFetching;

  return (
    <section aria-label="K-space viewer" className="relative flex flex-col flex-1 min-h-0 bg-black text-xs">
      {!plane && renderHeader()}
      {plane && (
        <PlaneView
          layout={layout}
          setLayout={setLayout}
          renderHeader={renderHeader}
          jobId={jobId}
          plane={plane}
          indices={selection.length ? selection : plane.indices}
          onChange={setSelection}
          dimmed={busy || query.isError}
        />
      )}
      {busy ? (
        <Loader2
          className="absolute right-3 bottom-3 text-white animate-spin"
          size={16}
          aria-label="Loading K-space"
        />
      ) : (
        query.error && (
          <div role="alert" className="absolute inset-0 m-auto w-fit h-fit bg-black/80 p-2 text-white">
            {query.error.message}
            <button className="underline ml-2" onClick={() => void query.refetch()}>
              Retry
            </button>
          </div>
        )
      )}
    </section>
  );
}

function PlaneView({
  layout,
  setLayout,
  renderHeader,
  jobId,
  plane,
  indices,
  onChange,
  dimmed,
}: {
  jobId: string;
  layout: Layout;
  setLayout: (layout: Layout) => void;
  renderHeader: RenderHeader;
  plane: Plane;
  indices: number[];
  onChange: (indices: number[]) => void;
  dimmed: boolean;
}) {
  const [phase, setPhase] = useState(false);
  const trajectory = layout === "trajectory" && !plane.cartesian;
  const samples = "center" in plane ? plane : null;
  const [expanded, setExpanded] = useState(false);
  const [colormap, setColormap] = useState<ColormapName>("gray");
  const [invert, setInvert] = useState(false);
  const [smooth, setSmooth] = useState(false);
  const [setting, changeRange] = useState<Preset | Point>("full");
  const stats = useMemo(() => decodePlane(plane, phase), [plane, phase]);
  const range =
    typeof setting !== "string"
      ? setting
      : setting === "auto"
        ? stats.auto
        : setting === "robust"
          ? stats.robust
          : stats.extent;
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState<Point>([0, 0]);
  const [space, setSpace] = useState(false);
  const coil = indices.length - 2;
  const [axis, setAxis] = useState(() =>
    plane.shape[coil] > 1 ? coil : plane.shape.slice(0, -2).findIndex((size) => size > 1),
  );
  const [height, width] = plane.display;
  const [rows, columns] = plane.shape.slice(-2);
  const controls = indices.map((index, i) => ({
    label: i === coil ? "Coil" : i === coil + 1 ? "k2" : `Dim ${i + 1}`,
    index,
    count: plane.shape[i],
    onChange: (next: number) => {
      if (next !== index) onChange(indices.map((value, j) => (j === i ? next : value)));
    },
  }));
  const navigation = controls[axis] ?? controls[coil];

  const handleKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey) return;
    const target = event.target;
    if (
      !(target instanceof HTMLElement) ||
      target.closest("select,textarea,[contenteditable=true],[role=menu]")
    )
      return;
    const editing = target instanceof HTMLInputElement;
    if (!editing) {
      if (event.key === "Escape") setExpanded(false);
      if (event.key === "f") setExpanded(!expanded);
      if (event.key === "i") setInvert(!invert);
      if (event.key === "a") changeRange("auto");
    }
    if (trajectory) return;

    if (event.key === " " && !editing && !target.matches("button:focus-visible")) {
      event.preventDefault();
      setSpace(true);
      return;
    }
    const vertical = event.key === "ArrowUp" || event.key === "ArrowDown";
    if (!vertical && event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    if (editing && (!vertical || !target.closest("[data-axis]"))) return;
    const secondary =
      controls[coil + 1].count > 1 && axis !== coil + 1
        ? controls[coil + 1]
        : controls.find((c) => c !== navigation && c.count > 1);
    const control = vertical ? navigation : (secondary ?? navigation);
    const delta = event.key === "ArrowUp" || event.key === "ArrowLeft" ? -1 : 1;
    const next = control.index + delta;
    if (next >= 0 && next < control.count) control.onChange(next);
    event.preventDefault();
  });
  useEffect(() => {
    const down = (event: KeyboardEvent) => handleKey(event);
    const clear = () => setSpace(false);
    const up = (event: KeyboardEvent) => {
      if (event.key === " ") clear();
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", clear);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", clear);
    };
  }, []);

  function changeZoom(next: number) {
    if (next === 1) setOffset([0, 0]);
    setZoom(next);
  }

  const { canvas, viewport, pan, hover, handlers } = useImageGestures({
    width,
    height,
    navigation,
    zoom,
    offset,
    setOffset,
    range,
    onZoom: changeZoom,
    onWindow: changeRange,
    space,
    image: stats.image,
  });

  usePlaneCanvas(canvas, stats.image, width, height, range, colormap, invert);

  function sampleLabel([x, y]: Point) {
    const index = y * width + x;
    function coordinate(axis: 0 | 1, position: number, size: number) {
      const first = plane.origin[axis] + position * plane.stride[axis];
      const last = Math.min(first + plane.stride[axis], size) - 1;
      const offset = plane.cartesian ? -Math.floor(size / 2) : 1;
      return first === last ? first + offset : `${first + offset}…${last + offset}`;
    }
    const row = coordinate(0, y, rows);
    const column = coordinate(1, x, columns);
    const sample = stats.image[index];
    const value = !Number.isFinite(sample)
      ? "Missing"
      : phase
        ? `${sample.toFixed(2)} rad`
        : `${sample.toFixed(1)} dB`;
    if (samples) {
      const kx = (x - samples.center) / samples.scale;
      const ky = (samples.center - y) / samples.scale;
      return `ky ${+ky.toFixed(2)}, kx ${+kx.toFixed(2)}  ${value}`;
    }
    return `${row}, ${column}  ${value}`;
  }

  const aspect = samples ? 1 : columns / rows;
  return (
    <div className={`flex flex-col min-h-0 bg-black ${expanded ? "fixed inset-0 z-50" : "flex-1"}`}>
      {renderHeader(
        <ViewerToolbar
          zoom={zoom}
          setZoom={changeZoom}
          expanded={expanded}
          onExpand={() => setExpanded(!expanded)}
          hideZoom={trajectory}
        >
          <select
            aria-label="K-space component"
            disabled={trajectory}
            title="Magnitude in dB relative to the plane peak, phase in radians"
            className="w-24 bg-[var(--color-background)] text-xs py-1 disabled:opacity-40"
            value={phase ? "phase" : "magnitude"}
            onChange={(event) => {
              setPhase(event.target.value === "phase");
              changeRange("full");
            }}
          >
            <option value="magnitude">Magnitude</option>
            <option value="phase">Phase (rad)</option>
          </select>
          {[coil, coil + 1, ...indices.slice(0, -2).map((_, i) => i)].map(
            (i) =>
              controls[i].count > 1 && (
                <fieldset
                  key={i}
                  data-axis={i}
                  disabled={trajectory && i === coil}
                  onFocus={() => setAxis(i)}
                  onWheelCapture={() => setAxis(i)}
                  className={`border-b disabled:opacity-40 disabled:pointer-events-none ${axis === i ? "border-brand" : "border-transparent"}`}
                >
                  <IndexControl {...controls[i]} />
                </fieldset>
              ),
          )}
          {!plane.cartesian && (
            <select
              aria-label="K-space layout"
              className="w-24 bg-[var(--color-background)] text-xs py-1"
              value={layout}
              onChange={(event) => {
                setLayout(event.target.value as Layout);
                changeZoom(1);
              }}
            >
              <option value="readouts">Readouts</option>
              <option value="samples">Samples</option>
              <option value="trajectory">Trajectory</option>
            </select>
          )}
        </ViewerToolbar>,
      )}
      {trajectory && (
        <div className="flex-1 min-h-0 text-slate-300" style={{ opacity: dimmed ? 0.3 : 1 }}>
          <TrajectoryView
            jobId={jobId}
            batch={plane.indices.slice(0, -2)}
            partition={plane.indices[coil + 1]}
          />
        </div>
      )}
      <div
        className="relative flex flex-1 min-w-0 min-h-0 text-slate-200 [color-scheme:dark] @container"
        hidden={trajectory}
      >
        <div
          ref={viewport}
          className="relative flex-1 min-w-0 min-h-0 grid place-items-center overflow-hidden [container-type:size]"
        >
          <canvas
            ref={canvas}
            width={width}
            height={height}
            aria-label="Raw K-space"
            tabIndex={0}
            className="block touch-none outline-none"
            style={{
              width: plane.cartesian || samples ? `min(100cqw, ${100 * aspect}cqh)` : "100cqw",
              height: plane.cartesian || samples ? `min(100cqh, ${100 / aspect}cqw)` : "100cqh",
              transform: `scale(${zoom}) translate(${pan[0] * 100}%, ${pan[1] * 100}%)`,
              imageRendering: smooth ? "auto" : "pixelated",
              opacity: dimmed ? 0.3 : 1,
            }}
            {...handlers}
          />
          <div className="absolute inset-0 pointer-events-none font-mono text-[11px] text-slate-300 [text-shadow:0_1px_3px_black,0_0_3px_black]">
            <span className="absolute bottom-2 left-3">
              {samples ? (
                <>
                  {samples.projection ? "kx–ky projection" : "kx–ky samples"}
                  {samples.subsampled && " (subsampled)"}
                </>
              ) : (
                <>
                  {plane.cartesian ? "ky × kx" : "Readouts × samples"} {rows} × {columns}
                </>
              )}
            </span>
            {hover && !dimmed && <span className="absolute top-2 left-3">{sampleLabel(hover)}</span>}
          </div>
        </div>
        <WindowControls
          range={range}
          stats={stats}
          colormap={colormap}
          onColormap={setColormap}
          invert={invert}
          onInvert={() => setInvert(!invert)}
          smooth={smooth}
          onSmooth={() => setSmooth(!smooth)}
          magnitude={false}
          unit={phase ? "rad" : "dB"}
          preset={typeof setting === "string" ? setting : "manual"}
          onPreset={changeRange}
          onChange={changeRange}
        />
      </div>
    </div>
  );
}
