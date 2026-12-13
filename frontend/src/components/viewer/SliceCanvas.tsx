import { useLayoutEffect } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { fetchSlice, type Display } from "@/api/client";
import type { Orientation } from "@/types";
import { getColormapLut, type ColormapName } from "./colormaps";
import type { Point } from "./transform";
import { useImageGestures } from "./useImageGestures";
import { IndexControl, type Navigation } from "./ViewerControls";

interface SliceProps {
  jobId: string;
  orientation: Orientation;
  axis: number;
  batch: number[];
  position: number[];
  spacing: number[];
  dimensions?: number[];
  showSpacing: boolean;
  linked: boolean;
  onPosition: (position: number[]) => void;
  zoom: number;
  offset: Point;
  onPan: (offset: Point) => void;
  comparing: boolean;
  colormap: ColormapName;
  windowRange: [number, number];
  navigation: Navigation;
  display: Display;
  invert: boolean;
  smooth: boolean;
  crosshair: boolean;
  overlays: boolean;
  space: boolean;
  onZoom: (zoom: number) => void;
  onWindow: (range: [number, number]) => void;
  onActivate: () => void;
}

export function SliceCanvas({
  jobId,
  orientation,
  axis,
  batch,
  position,
  spacing,
  dimensions,
  showSpacing,
  linked,
  onPosition,
  zoom,
  offset,
  onPan,
  comparing,
  colormap,
  windowRange: [low, high],
  navigation,
  display,
  invert,
  smooth,
  crosshair,
  overlays,
  space,
  onZoom,
  onWindow,
  onActivate,
}: SliceProps) {
  const index = position[axis];
  const [row, column] = [0, 1, 2].filter((i) => i !== axis);
  const query = useQuery({
    queryKey: ["slice", jobId, orientation, display, index, batch],
    queryFn: ({ signal }) => fetchSlice(jobId, orientation, index, batch, display, signal),
    staleTime: Infinity,
    gcTime: 5000,
    placeholderData: comparing ? undefined : keepPreviousData,
  });
  const image = query.data?.data;
  const [height, width] = query.data?.metadata.shape ?? [1, 1];
  const aspect = (width * spacing[column]) / (height * spacing[row]) || width / height;
  const { canvas, viewport, pan, hover, region, handlers } = useImageGestures({
    width,
    height,
    image,
    navigation,
    zoom,
    offset,
    setOffset: onPan,
    onZoom,
    space,
    range: [low, high],
    onWindow,
    onPick: (xy) => onPosition(point(xy)),
  });

  useLayoutEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context || !image || image.length !== width * height) return;
    const frame = context.createImageData(width, height);
    const pixels = new Uint32Array(frame.data.buffer);
    const colors = new Uint32Array(getColormapLut(colormap).buffer);
    const scale = 255 / (high - low);
    for (let i = 0; i < image.length; i++) {
      if (!Number.isFinite(image[i])) continue;
      const level = Math.round((image[i] - low) * scale);
      pixels[i] = colors[Math.max(0, Math.min(255, invert ? 255 - level : level))];
    }
    context.putImageData(frame, 0, 0);
  }, [canvas, image, width, height, colormap, low, high, invert]);

  function point([x, y]: [number, number]) {
    const voxel = [...position];
    voxel[column] = x;
    voxel[row] = y;
    return voxel;
  }

  const busy = query.isPending || query.isPlaceholderData;
  const sample = hover && !busy && image ? image[hover[1] * width + hover[0]] : undefined;

  return (
    <div
      onPointerEnter={onActivate}
      className={`relative flex flex-col min-h-0 min-w-0 bg-black ${linked && axis === 0 ? "col-span-2 md:col-span-1 md:row-span-2" : ""}`}
    >
      <div className="pointer-events-none absolute top-2 inset-x-3 z-10 flex items-center justify-between gap-2 font-mono text-[11px] text-slate-300 [text-shadow:0_1px_3px_black,0_0_3px_black]">
        {overlays && linked && <span>{orientation.toUpperCase()}</span>}
        {overlays && sample !== undefined && hover && (
          <span className="truncate">
            XYZ{" "}
            {point(hover)
              .reverse()
              .map((v) => v + 1)
              .join(", ")}{" "}
            {display.component === "phase" ? sample.toFixed(3) + " rad" : sample.toPrecision(5)}
          </span>
        )}
        {busy && <Loader2 className="animate-spin" size={14} aria-label="Loading slice" />}
      </div>
      <div
        ref={viewport}
        className="relative flex-1 min-h-0 grid place-items-center overflow-hidden [container-type:size]"
      >
        {query.isError ? (
          <button className="text-xs underline" onClick={() => void query.refetch()}>
            Retry loading slice
          </button>
        ) : (
          <div
            className={`relative ${busy ? "opacity-30 pointer-events-none" : ""}`}
            style={{
              width: `min(100cqw, ${100 * aspect}cqh)`,
              aspectRatio: aspect,
              transform:
                zoom === 1 ? undefined : `scale(${zoom}) translate(${pan[0] * 100}%, ${pan[1] * 100}%)`,
            }}
          >
            <canvas
              ref={canvas}
              width={width}
              height={height}
              aria-label={`${orientation.toUpperCase()} image`}
              tabIndex={-1}
              className="block h-full w-full touch-none outline-none"
              style={{
                cursor: space ? "grab" : "crosshair",
                imageRendering: smooth ? "auto" : "pixelated",
              }}
              {...handlers}
            />
            {region && (
              <div
                className="pointer-events-none absolute border border-blue-400 bg-blue-400/10"
                style={{
                  left: (region.x / width) * 100 + "%",
                  top: (region.y / height) * 100 + "%",
                  width: (region.w / width) * 100 + "%",
                  height: (region.h / height) * 100 + "%",
                }}
              />
            )}
            {linked && crosshair && !busy && (
              <>
                <div
                  className="absolute inset-y-0 w-px bg-brand-light/80 pointer-events-none"
                  style={{ left: `${(100 * (position[column] + 0.5)) / width}%` }}
                />
                <div
                  className="absolute inset-x-0 h-px bg-brand-light/80 pointer-events-none"
                  style={{ top: `${(100 * (position[row] + 0.5)) / height}%` }}
                />
              </>
            )}
          </div>
        )}
        {overlays && dimensions && (
          <div className="absolute bottom-2 left-3 pointer-events-none text-[11px] leading-4 text-slate-300 tabular-nums [text-shadow:0_1px_3px_black,0_0_3px_black]">
            {dimensions.slice().reverse().join(" × ")}
            {showSpacing && (
              <div>
                {spacing
                  .slice()
                  .reverse()
                  .map((v) => +v.toFixed(3))
                  .join(" × ")}{" "}
                mm
              </div>
            )}
          </div>
        )}
      </div>
      {navigation.count > 1 && (
        <div className="flex flex-wrap items-center gap-1 px-2 py-1.5">
          <IndexControl {...navigation} />
          <input
            type="range"
            min={1}
            max={navigation.count}
            value={navigation.index + 1}
            aria-label={`${navigation.label} position`}
            className="flex-1 min-w-0 h-1 accent-brand-light cursor-pointer"
            onChange={(event) => navigation.onChange(event.target.valueAsNumber - 1)}
          />
        </div>
      )}
    </div>
  );
}
