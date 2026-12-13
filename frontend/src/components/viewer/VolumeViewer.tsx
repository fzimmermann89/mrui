import { type ReactNode, useState, useRef, useEffect, useEffectEvent } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Columns2, CircleHelp, Maximize, Minimize, ZoomIn, ZoomOut } from "lucide-react";
import { type Display, fetchWindowStats } from "@/api/client";
import type { Point } from "./transform";
import type { Job, Orientation } from "@/types";
import type { ColormapName } from "./colormaps";
import { SliceCanvas } from "./SliceCanvas";
import { ViewerHelp } from "./ViewerHelp";
import { IndexControl, WindowControls, type Preset } from "./ViewerControls";

interface VolumeViewerProps {
  job: Job;
  comparison?: Job;
  resultShape: number[];
  renderHeader: (controls: ReactNode) => ReactNode;
}

const planes: Orientation[] = ["yx", "zx", "zy"];
const button =
  "inline-flex items-center gap-1.5 px-2.5 h-7 rounded text-xs font-medium hover:bg-[var(--color-muted)] disabled:opacity-30 aria-pressed:bg-brand aria-pressed:text-white";

function useWindowStats(jobId: string | undefined, batch: number[], display: Display) {
  return useQuery({
    queryKey: ["window", jobId, display, batch],
    queryFn: ({ signal }) => fetchWindowStats(jobId!, batch, display, signal),
    enabled: !!jobId,
    staleTime: Infinity,
    placeholderData: keepPreviousData,
  });
}

export function VolumeViewer({ job, comparison, resultShape, renderHeader }: VolumeViewerProps) {
  const size = resultShape.slice(-3);
  const batchDims = resultShape.slice(0, -4);
  const [batch, setBatch] = useState(() => batchDims.map(() => 0));
  const [position, setPosition] = useState(() => size.map((n) => Math.floor(n / 2)));
  const [view, setView] = useState<Orientation | "linked">(planes[size.indexOf(1)] ?? "yx");
  const [colormap, setColormap] = useState<ColormapName>("gray");
  const [windows, setWindows] = useState<Record<string, Preset | Point>>({});
  const [offsets, setOffsets] = useState<Partial<Record<Orientation, Point>>>({});
  const [statsBatch, setStatsBatch] = useState(batch);
  const [zoom, updateZoom] = useState(1);
  const [expanded, setExpanded] = useState(false);
  const [display, setDisplay] = useState<Display>({ component: "magnitude" });
  const [invert, setInvert] = useState(false);
  const [smooth, setSmooth] = useState(false);
  const [overlays, setOverlays] = useState(true);
  const [crosshair, setCrosshair] = useState(true);
  const [help, setHelp] = useState(false);
  const [space, setSpace] = useState(false);
  const activeAxis = useRef(0);
  const coils = resultShape.at(-4) ?? 1;
  const stats = useWindowStats(job.id, statsBatch, display);
  const other = useWindowStats(comparison?.id, statsBatch, display);
  const labels = stats.data?.batch_labels ?? [];
  const spacing = stats.data?.spacing ?? [1, 1, 1];

  const linked = view === "linked";
  const stackAxis = labels.indexOf("Slice");
  const is3D = size.every((n) => n > 1);
  const scrollBatch = !is3D && stackAxis < 0 ? batchDims.map((n) => n > 1).lastIndexOf(true) : stackAxis;
  const activePlanes = linked ? planes : [view];

  function setZoom(next: number) {
    if (next === 1) setOffsets({});
    updateZoom(next);
  }

  function changeBatch(axis: number, index: number) {
    const next = batch.map((value, i) => (i === axis ? index : value));
    setBatch(next);
    if (axis !== stackAxis) setStatsBatch(next.map((v, i) => (i === stackAxis ? 0 : v)));
  }

  function resetWindows() {
    setWindows({});
    if (stats.isError) void stats.refetch();
    if (comparison && other.isError) void other.refetch();
  }

  function changeDisplay(next: Display) {
    setDisplay(next);
    resetWindows();
  }

  function step(axis: number, delta: number) {
    if (axis < 0) return;
    const next = batch[axis] + delta;
    if (next >= 0 && next < batchDims[axis]) changeBatch(axis, next);
  }

  const handleKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.key === " " && event.type === "keyup") {
      setSpace(false);
      return;
    }
    if (event.type === "keyup" || event.ctrlKey || event.altKey || event.metaKey || event.defaultPrevented)
      return;
    if (help) {
      if (event.key === "?") setHelp(false);
      return;
    }
    if (
      event.target instanceof HTMLElement &&
      event.target.closest("input,select,textarea,[contenteditable=true],[role=menu]")
    )
      return;
    const key = event.key.toLowerCase();
    if (event.repeat && !key.startsWith("arrow") && key !== " ") return;
    switch (key) {
      case " ":
        if (event.target instanceof HTMLButtonElement && event.target.matches(":focus-visible")) return;
        setSpace(true);
        break;
      case "?":
        setHelp(true);
        break;
      case "escape":
        setExpanded(false);
        break;
      case "a":
        resetWindows();
        break;
      case "i":
        setInvert(!invert);
        break;
      case "f":
        setExpanded(!expanded);
        break;
      case "h":
        setOverlays(!overlays);
        break;
      case "c":
        setCrosshair(!crosshair);
        break;
      case "l":
        if (is3D) setView(linked ? planes[activeAxis.current] : "linked");
        break;
      case "r":
        setZoom(1);
        setSmooth(false);
        resetWindows();
        setInvert(false);
        setColormap("gray");
        setOverlays(true);
        setCrosshair(true);
        setPosition(size.map((n) => Math.floor(n / 2)));
        break;
      case "arrowup":
      case "arrowdown": {
        const delta = key === "arrowup" ? -1 : 1;
        if (!is3D) step(scrollBatch, delta);
        else {
          const axis = linked ? activeAxis.current : planes.indexOf(view);
          setPosition(
            position.map((n, i) => (i === axis ? Math.max(0, Math.min(size[i] - 1, n + delta)) : n)),
          );
        }
        break;
      }
      case "arrowleft":
      case "arrowright":
        step(
          batchDims.findIndex((n, i) => n > 1 && i !== scrollBatch),
          key === "arrowleft" ? -1 : 1,
        );
        break;
      default:
        return;
    }
    event.preventDefault();
  });
  useEffect(() => {
    const key = (e: KeyboardEvent) => handleKey(e);
    const blur = () => setSpace(false);
    window.addEventListener("keydown", key);
    window.addEventListener("keyup", key);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("keyup", key);
      window.removeEventListener("blur", blur);
    };
  }, []);

  function renderPane(current: Job, windowStats: typeof other) {
    let message;
    if (current.id !== job.id) {
      if (other.isError || stats.isError) message = "Geometry unavailable";
      else if (!stats.data || stats.isPlaceholderData || !other.data || other.isPlaceholderData)
        message = "Checking geometry…";
      else if (
        other.data.batch_labels.join() !== labels.join() ||
        spacing.some((value, i) => !(value > 0) || Math.abs(value - other.data.spacing[i]) > 1e-5 * value)
      )
        message = "Voxel spacing or batch axes differ";
    }

    const low = windowStats.data?.p01 ?? 0;
    const high = windowStats.data?.p99 ?? 1;
    const autoRange: [number, number] = display.component === "phase" ? [-Math.PI, Math.PI] : [low, high];
    const ranges: Record<Preset, [number, number]> = {
      auto: autoRange,
      full: windowStats.data?.extent ?? autoRange,
      robust: windowStats.data?.robust ?? autoRange,
      zero: [0, windowStats.data?.robust[1] || high],
    };
    const setting = windows[current.id] ?? "auto";
    const windowRange = typeof setting === "string" ? ranges[setting] : setting;
    function changeWindow(next: Preset | Point) {
      setWindows({ ...windows, [current.id]: next });
      if (windowStats.isError && typeof next === "string") void windowStats.refetch();
    }

    return (
      <div key={current.id} className="flex flex-1 min-w-0 flex-col bg-black">
        {comparison && (
          <div className="truncate px-3 py-1 text-xs text-slate-300" title={new Date(current.created_at).toLocaleString()}>
            {current.name} <span className="ml-2 text-slate-400">{current.algorithm}</span>
          </div>
        )}
        {message ? (
          <p role="status" className="m-auto p-3 text-xs text-amber-300">
            {message}
          </p>
        ) : (
          <div className="relative flex flex-1 min-w-0 min-h-0 bg-black text-slate-200 [color-scheme:dark] @container">
            <div
              className={`grid flex-1 min-w-0 min-h-0 gap-px bg-white/10 ${linked ? "grid-cols-2 grid-rows-2 md:grid-cols-[1.65fr_1fr]" : "grid-cols-1 grid-rows-1"}`}
            >
              {activePlanes.map((plane) => {
                const axis = planes.indexOf(plane);
                const stack = !is3D && scrollBatch >= 0;
                return (
                  <SliceCanvas
                    key={plane}
                    display={display}
                    onActivate={() => {
                      activeAxis.current = axis;
                    }}
                    onZoom={setZoom}
                    onWindow={changeWindow}
                    smooth={smooth}
                    invert={invert}
                    overlays={overlays}
                    crosshair={crosshair}
                    space={space}
                    jobId={current.id}
                    comparing={!!comparison}
                    offset={offsets[plane] ?? [0, 0]}
                    onPan={(offset) => setOffsets({ ...offsets, [plane]: offset })}
                    orientation={plane}
                    batch={batch}
                    position={position}
                    spacing={spacing}
                    dimensions={!linked || axis === 0 ? size : undefined}
                    showSpacing={!!windowStats.data}
                    linked={linked}
                    onPosition={setPosition}
                    zoom={zoom}
                    colormap={colormap}
                    windowRange={windowRange}
                    axis={axis}
                    navigation={{
                      label: stack ? (labels[scrollBatch] ?? `Dim ${scrollBatch + 1}`) : "ZYX"[axis],
                      index: stack ? batch[scrollBatch] : position[axis],
                      count: stack ? batchDims[scrollBatch] : size[axis],
                      onChange: (i) =>
                        stack
                          ? changeBatch(scrollBatch, i)
                          : setPosition(position.map((v, j) => (j === axis ? i : v))),
                    }}
                  />
                );
              })}
            </div>
            <WindowControls
              range={windowRange}
              colormap={colormap}
              onColormap={setColormap}
              onChange={changeWindow}
              stats={windowStats.data}
              invert={invert}
              onInvert={() => setInvert(!invert)}
              smooth={smooth}
              onSmooth={() => setSmooth(!smooth)}
              magnitude={display.component === "magnitude"}
              preset={typeof setting === "string" ? setting : "manual"}
              onPreset={changeWindow}
            />
            {windowStats.isError && (
              <span role="alert" className="absolute top-2 left-3 text-xs text-amber-300">
                Auto window unavailable
              </span>
            )}
          </div>
        )}
      </div>
    );
  }

  return (
    <section
      className={`flex flex-col bg-black ${expanded ? "fixed inset-0 z-50" : "relative h-full"}`}
      aria-label="Image viewer"
    >
      {renderHeader(
        <div className="flex items-center flex-wrap gap-2 max-w-full text-[var(--color-foreground)]">
          <select
            aria-label="Image component"
            className="bg-[var(--color-background)] text-xs py-1"
            value={display.component}
            onChange={(event) => {
              const component = event.target.value as Display["component"];
              changeDisplay({
                component,
                coil: coils > 1 && component !== "magnitude" ? (display.coil ?? 0) : display.coil,
              });
            }}
          >
            <option value="magnitude">Magnitude</option>
            <option value="phase">Phase (rad)</option>
            <option value="real">Real</option>
            <option value="imaginary">Imaginary</option>
          </select>
          {coils > 1 && (
            <select
              aria-label="Coil"
              className="bg-[var(--color-background)] text-xs py-1"
              value={display.coil ?? "rss"}
              onChange={(event) =>
                changeDisplay(
                  event.target.value === "rss"
                    ? { component: "magnitude" }
                    : { ...display, coil: Number(event.target.value) },
                )
              }
            >
              <option value="rss">RSS</option>
              {Array.from({ length: coils }, (_, i) => (
                <option key={i} value={i}>
                  Coil {i + 1}
                </option>
              ))}
            </select>
          )}
          {is3D && (
            <div className="flex gap-1">
              {planes.map((plane) => (
                <button
                  key={plane}
                  className={button}
                  aria-pressed={plane === view}
                  onClick={() => setView(plane)}
                >
                  {plane.toUpperCase()}
                </button>
              ))}
              <button
                className={button}
                aria-pressed={linked}
                onClick={() => setView("linked")}
                title="Inspect the same voxel in all three planes"
              >
                <Columns2 size={14} /> Linked
              </button>
            </div>
          )}
          {batchDims.map(
            (count, axis) =>
              count > 1 &&
              (is3D || axis !== scrollBatch) && (
                <IndexControl
                  key={axis}
                  label={labels[axis] ?? `Dim ${axis + 1}`}
                  count={count}
                  index={batch[axis]}
                  onChange={(i) => changeBatch(axis, i)}
                />
              ),
          )}
          <div className="ml-auto flex items-center gap-0.5">
            <button
              className={button}
              title="Zoom out"
              disabled={zoom === 1}
              onClick={() => setZoom(Math.max(1, zoom / 1.5))}
            >
              <ZoomOut size={15} />
            </button>
            <button className={button} title="Fit image" onClick={() => setZoom(1)}>
              {zoom === 1 ? "Fit" : `${+zoom.toFixed(2)}×`}
            </button>
            <button
              className={button}
              title="Zoom in"
              disabled={zoom >= 16}
              onClick={() => setZoom(Math.min(16, zoom * 1.5))}
            >
              <ZoomIn size={15} />
            </button>
            <button
              className={button}
              title="Viewer controls (?)"
              aria-label="Viewer controls"
              onClick={() => setHelp(true)}
            >
              <CircleHelp size={15} />
            </button>
            <button
              className={button}
              title={expanded ? "Exit full view (Esc)" : "Expand viewer"}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? <Minimize size={15} /> : <Maximize size={15} />}
            </button>
          </div>
        </div>,
      )}
      <div className="flex flex-1 min-h-0 gap-px bg-white/20">
        {renderPane(job, stats)}
        {comparison && renderPane(comparison, other)}
      </div>
      {help && <ViewerHelp onClose={() => setHelp(false)} />}
    </section>
  );
}
