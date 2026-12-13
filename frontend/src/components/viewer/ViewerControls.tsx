import { type ReactNode, useRef, useState } from "react";
import { Hint } from "@/components/ui/tooltip";
import { useWheelStep } from "./useWheelStep";
import { ChevronLeft, ChevronRight, CircleHelp, Contrast, Maximize, Minimize, ZoomIn, ZoomOut } from "lucide-react";
import { getColormapLut, getColormapNames, type ColormapName } from "./colormaps";

export interface Navigation {
  label: string;
  index: number;
  count: number;
  onChange: (index: number) => void;
}

function NumberField({
  label,
  value,
  onChange,
  onStep,
}: {
  label: string;
  value: number;
  onStep: (delta: number) => void;
  onChange: (value: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <Hint text={`${label}. Type a value, scroll or use ↑ and ↓.`}>
      <input
        aria-label={label}
        className="w-full bg-transparent text-center font-mono text-xs focus:bg-white/10 rounded"
        inputMode="decimal"
        value={draft ?? (Number.isInteger(value) ? value : Number(value.toPrecision(4)))}
        onFocus={(event) => event.currentTarget.select()}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => {
          if (draft?.trim() && Number.isFinite(Number(draft))) onChange(Number(draft));
          setDraft(null);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowUp" || event.key === "ArrowDown") {
            event.preventDefault();
            setDraft(null);
            onStep(event.key === "ArrowUp" ? -1 : 1);
          }
          if (event.key === "Enter") event.currentTarget.blur();
          if (event.key === "Escape") {
            event.stopPropagation();
            setDraft(null);
            event.currentTarget.select();
          }
        }}
      />
    </Hint>
  );
}

export function IndexControl({ label, count, index, onChange }: Navigation) {
  const step = (delta: number) => onChange(Math.max(0, Math.min(count - 1, index + delta)));
  const ref = useWheelStep(step);
  if (count < 2) return null;
  return (
    <div
      ref={ref}
      className="index-control inline-flex items-center gap-1 text-[11px] tabular-nums text-[var(--color-muted-foreground)]"
    >
      <span className="font-medium text-[var(--color-foreground)]">{label}</span>
      <Hint text={`Previous ${label}`}>
        <button
          aria-label={`Previous ${label}`}
          disabled={!index}
          className="disabled:opacity-30 p-1 hover:text-[var(--color-foreground)]"
          onClick={() => step(-1)}
        >
          <ChevronLeft size={14} />
        </button>
      </Hint>
      <div className="w-9 text-[var(--color-foreground)] bg-[var(--color-muted)] rounded">
        <NumberField
          label={label}
          value={index + 1}
          onStep={step}
          onChange={(n) => {
            if (Number.isInteger(n) && n > 0 && n <= count) onChange(n - 1);
          }}
        />
      </div>
      / {count}
      <Hint text={`Next ${label}`}>
        <button
          aria-label={`Next ${label}`}
          disabled={index === count - 1}
          className="disabled:opacity-30 p-1 hover:text-[var(--color-foreground)]"
          onClick={() => step(1)}
        >
          <ChevronRight size={14} />
        </button>
      </Hint>
    </div>
  );
}

function ZoomControls({ zoom, setZoom }: { zoom: number; setZoom: (zoom: number) => void }) {
  const button =
    "inline-flex items-center px-2.5 h-7 rounded text-xs font-medium hover:bg-[var(--color-muted)] disabled:opacity-30";
  return (
    <>
      <Hint text="Zoom out" keys="−">
        <button
          className={button}
          aria-label="Zoom out"
          disabled={zoom === 1}
          onClick={() => setZoom(Math.max(1, zoom / 1.5))}
        >
          <ZoomOut size={15} />
        </button>
      </Hint>
      <Hint text="Fit and center the image" keys="0">
        <button
          className={`${button} w-16 justify-center tabular-nums`}
          aria-label="Fit image"
          onClick={() => setZoom(1)}
        >
          {zoom === 1 ? "Fit" : `${+zoom.toFixed(2)}×`}
        </button>
      </Hint>
      <Hint text="Zoom in" keys="+">
        <button
          className={button}
          aria-label="Zoom in"
          disabled={zoom >= 16}
          onClick={() => setZoom(Math.min(16, zoom * 1.5))}
        >
          <ZoomIn size={15} />
        </button>
      </Hint>
    </>
  );
}

function WindowLimit({
  label,
  value,
  step,
  onChange,
}: {
  label: string;
  value: number;
  step: number;
  onChange: (value: number) => void;
}) {
  const adjust = (delta: number) => onChange(value + delta * step);
  const ref = useWheelStep(adjust);
  return (
    <div ref={ref} className="w-20 rounded hover:bg-white/10 py-1">
      <NumberField label={label} value={value} onChange={onChange} onStep={(delta) => adjust(-delta)} />
    </div>
  );
}

export type Preset = "auto" | "full" | "robust" | "zero";

interface WindowProps {
  range: [number, number];
  stats?: Pick<import("@/api/client").WindowStats, "extent" | "histogram">;
  colormap: ColormapName;
  invert: boolean;
  preset: Preset | "manual";
  onChange: (range: [number, number]) => void;
  onColormap: (name: ColormapName) => void;
  onPreset: (preset: Preset) => void;
  onInvert: () => void;
  magnitude: boolean;
  unit?: string;
  smooth: boolean;
  onSmooth: () => void;
}

export function WindowControls({
  range: [low, high],
  stats,
  colormap,
  invert,
  preset,
  onChange,
  onColormap,
  onPreset,
  onInvert,
  magnitude,
  unit,
  smooth,
  onSmooth,
}: WindowProps) {
  const [open, setOpen] = useState(false);
  const drag = useRef<{ y: number; low: number; high: number; scale: number; part: string } | null>(null);
  const step = (high - low) / 50;
  const lut = getColormapLut(colormap);
  const stops = Array.from({ length: 13 }, (_, i) => {
    const offset = Math.round(((invert ? 12 - i : i) * 255) / 12) * 4;
    return `rgb(${lut[offset]} ${lut[offset + 1]} ${lut[offset + 2]})`;
  });
  const [min, max] = stats?.extent ?? [low, high];
  const bottom = Math.min(min, low);
  const span = Math.max(max, high) - bottom;
  const percent = (n: number) => (100 * (n - bottom)) / span + "%";
  const counts = stats?.histogram ?? [];
  const peak = Math.log1p(Math.max(1, ...counts));
  const points = counts
    .map((n, i) => `${(100 * Math.log1p(n)) / peak},${100 * (1 - (i + 0.5) / counts.length)}`)
    .join(" ");

  return (
    <div className="absolute right-2 top-2 z-20 flex flex-col items-end max-h-full overflow-y-auto @min-[600px]:static @min-[600px]:self-center @min-[600px]:mr-2">
      <Hint text="Adjust contrast and choose a colormap">
        <button
          className="p-2 rounded bg-black/70 @min-[600px]:hidden"
          aria-label="Window and colormap"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <Contrast size={16} />
        </button>
      </Hint>
      <div
        role="group"
        aria-label="Intensity window"
        className={`${open ? "flex" : "hidden"} @min-[600px]:flex flex-col items-center gap-1 text-xs bg-black/90 py-1 rounded`}
      >
        <Hint text="Map intensities to colors without changing the data">
          <select
            aria-label="Colormap"
            className="w-20 rounded px-1 py-1 bg-black hover:bg-white/10 capitalize cursor-pointer"
            value={colormap}
            onChange={(event) => onColormap(event.target.value as ColormapName)}
          >
            {getColormapNames().map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </Hint>

        <WindowLimit
          label="Window maximum"
          value={high}
          step={step}
          onChange={(n) => {
            if (n > low) onChange([low, n]);
          }}
        />
        <div
          title="Drag the limits or move the window. Double-click to reset."
          className="relative my-2 h-[clamp(5rem,32dvh,19rem)] w-16 touch-none cursor-ns-resize select-none"
          onDoubleClick={() => onPreset("auto")}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            const rect = event.currentTarget.getBoundingClientRect();
            const value = bottom + ((rect.bottom - event.clientY) * span) / rect.height;
            const margin = Math.min((high - low) / 3, (10 * span) / rect.height);
            const part = value >= high - margin ? "high" : value <= low + margin ? "low" : "both";
            drag.current = { y: event.clientY, low, high, scale: span / rect.height, part };
            event.currentTarget.setPointerCapture(event.pointerId);
          }}
          onLostPointerCapture={() => {
            drag.current = null;
          }}
          onPointerMove={(event) => {
            const start = drag.current;
            if (!start || !event.buttons) return;
            const delta = (start.y - event.clientY) * start.scale;
            const min = start.low + (start.part === "high" ? 0 : delta);
            const max = start.high + (start.part === "low" ? 0 : delta);
            if (max > min) onChange([min, max]);
          }}
        >
          {unit && <span className="absolute right-0 bottom-1 z-10 text-[11px] text-slate-300">{unit}</span>}
          <svg
            aria-hidden="true"
            className="absolute left-4 w-12 fill-slate-500/75"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            style={{ bottom: percent(min), height: (100 * (max - min)) / span + "%" }}
          >
            <polygon points={`0,100 ${points} 0,0`} />
          </svg>
          <div
            className="absolute inset-y-0 w-3 border border-white/25"
            style={{
              background: `linear-gradient(to top, ${stops.map((color, i) => color + " " + percent(low + ((high - low) * i) / 12)).join(",")})`,
            }}
          />
          {[low, high].map((n, i) => (
            <div
              key={i}
              style={{ bottom: percent(n) }}
              className="absolute -left-1 right-0 h-px bg-brand-light pointer-events-none"
            >
              <div className="absolute -top-0.5 h-1.5 w-5 rounded-sm bg-brand-light" />
            </div>
          ))}
        </div>
        <WindowLimit
          label="Window minimum"
          value={low}
          step={step}
          onChange={(n) => {
            if (n < high) onChange([n, high]);
          }}
        />
        <Hint
          text={`Auto uses the 1st and 99th percentiles or ±π for phase. Robust clips 0.1% at each end. Full shows the entire range.${magnitude ? " Zero starts at 0." : ""}`}
          keys="A for Auto"
        >
          <select
            className="w-20 rounded bg-black hover:bg-white/10 px-1 py-1 text-blue-400"
            aria-label="Window preset"
            value={preset}
            onChange={(event) => onPreset(event.target.value as Preset)}
          >
            {preset === "manual" && (
              <option disabled value="manual">
                Manual
              </option>
            )}
            <option value="auto">Auto</option>
            <option value="full">Full</option>
            <option value="robust">Robust</option>
            {magnitude && <option value="zero">Zero</option>}
          </select>
        </Hint>
        <Hint text="Reverse the colormap" keys="I">
          <button
            className="rounded px-2 py-1 hover:bg-white/10 aria-pressed:text-blue-400"
            aria-pressed={invert}
            onClick={onInvert}
          >
            Invert
          </button>
        </Hint>
        <Hint text="Smooth the display without changing pixel values" keys="S">
          <button
            className="rounded px-2 py-1 hover:bg-white/10 aria-pressed:text-blue-400"
            aria-pressed={smooth}
            onClick={onSmooth}
          >
            Smooth
          </button>
        </Hint>
      </div>
    </div>
  );
}

interface ToolbarProps {
  children: ReactNode;
  zoom: number;
  setZoom: (zoom: number) => void;
  expanded: boolean;
  onExpand: () => void;
  onHelp: () => void;
  hideZoom?: boolean;
}

export function ViewerToolbar({ children, zoom, setZoom, expanded, onExpand, onHelp, hideZoom }: ToolbarProps) {
  return (
    <div className="viewer-toolbar flex items-center min-w-0 flex-1 text-[var(--color-foreground)]">
      <div className="viewer-selectors flex flex-1 min-w-0 items-center gap-2 overflow-x-auto whitespace-nowrap [&>*]:shrink-0">
        {children}
      </div>
      <div className="flex shrink-0 items-center gap-0.5">
        <Hint text="Viewer controls" keys="?">
          <button
            className="px-2.5 h-7 rounded hover:bg-[var(--color-muted)]"
            aria-label="Viewer controls"
            onClick={onHelp}
          >
            <CircleHelp size={15} />
          </button>
        </Hint>
        {!hideZoom && <ZoomControls zoom={zoom} setZoom={setZoom} />}
        <Hint text={expanded ? "Exit full view" : "Expand viewer"} keys={expanded ? "Esc" : "F"}>
          <button
            className="px-2.5 h-7 rounded hover:bg-[var(--color-muted)]"
            aria-label={expanded ? "Exit full view" : "Expand viewer"}
            onClick={onExpand}
          >
            {expanded ? <Minimize size={15} /> : <Maximize size={15} />}
          </button>
        </Hint>
      </div>
    </div>
  );
}
