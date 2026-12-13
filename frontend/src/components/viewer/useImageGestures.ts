import { useRef, useState, type PointerEvent } from "react";
import { useWheelStep } from "./useWheelStep";
import type { Navigation } from "./ViewerControls";

import { type Point, box, pixel, regionWindow, zoomOffset } from "./transform";

type Drag = {
  action: "window" | "pan" | "zoom" | "region";
  start: Point;
  pixel: Point;
  rect: DOMRect;
  zoom: number;
  pan: Point;
  range: Point;
  moved: boolean;
};

interface Options {
  width: number;
  height: number;
  image?: Float32Array;
  navigation: Navigation;
  zoom: number;
  onZoom: (zoom: number) => void;
  range: Point;
  onWindow: (range: Point) => void;
  onPick: (point: Point) => void;
  space: boolean;
}

export function useImageGestures({
  width,
  height,
  image,
  navigation,
  zoom,
  onZoom,
  range,
  onWindow,
  onPick,
  space,
}: Options) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const drag = useRef<Drag | null>(null);
  const [hover, setHover] = useState<Point | null>(null);
  const [region, setRegion] = useState<ReturnType<typeof box> | null>(null);
  const [offset, setOffset] = useState<Point>([0, 0]);
  if (zoom === 1 && (offset[0] !== 0 || offset[1] !== 0)) setOffset([0, 0]);
  const limit = (1 - 1 / zoom) / 2;
  const pan = offset.map((n) => Math.max(-limit, Math.min(limit, n))) as Point;

  function zoomAt(next: number, x: number, y: number, rect: DOMRect, from: number, [px, py]: Point) {
    const target = Math.min(16, Math.max(1, next));
    setOffset(zoomOffset(x, y, rect, from, target, [px, py]));
    onZoom(target);
  }

  const viewport = useWheelStep(
    (delta) => {
      const next = navigation.index + delta;
      if (next >= 0 && next < navigation.count) navigation.onChange(next);
    },
    (event) => {
      if (!canvas.current) return;
      const dy = event.deltaY * (event.deltaMode === 1 ? 16 : 1);
      zoomAt(
        zoom * Math.exp(-dy * 0.002),
        event.clientX,
        event.clientY,
        canvas.current.getBoundingClientRect(),
        zoom,
        pan,
      );
    },
  );

  function onPointerDown(e: PointerEvent<HTMLCanvasElement>) {
    if (!e.isPrimary || e.button > 2) return;
    e.preventDefault();
    e.currentTarget.focus({ preventScroll: true });
    e.currentTarget.setPointerCapture(e.pointerId);
    const rect = e.currentTarget.getBoundingClientRect();
    const action =
      e.button === 2 ? "zoom" : e.button === 1 || space ? "pan" : e.shiftKey ? "region" : "window";
    drag.current = {
      action,
      start: [e.clientX, e.clientY],
      pixel: pixel(e.clientX, e.clientY, rect, width, height),
      rect,
      zoom,
      pan,
      range,
      moved: false,
    };
    setHover(null);
  }

  function onPointerMove(e: PointerEvent<HTMLCanvasElement>) {
    const d = drag.current;
    if (!d) {
      setHover(pixel(e.clientX, e.clientY, e.currentTarget.getBoundingClientRect(), width, height));
      return;
    }
    const [x, y] = d.start;
    const dx = e.clientX - x;
    const dy = e.clientY - y;
    if (!d.moved && Math.hypot(dx, dy) < 3) return;
    d.moved = true;
    switch (d.action) {
      case "window": {
        const [low, high] = d.range;
        const center = (high + low) / 2 + (dy * (high - low)) / 250;
        const half = ((high - low) * Math.exp(dx / 220)) / 2;
        onWindow([center - half, center + half]);
        break;
      }
      case "pan":
        setOffset([d.pan[0] + dx / d.rect.width, d.pan[1] + dy / d.rect.height]);
        break;
      case "zoom":
        zoomAt(d.zoom * Math.exp(-dy / 180), x, y, d.rect, d.zoom, d.pan);
        break;
      case "region":
        setRegion(box(d.pixel, pixel(e.clientX, e.clientY, d.rect, width, height)));
    }
  }

  function onPointerUp(e: PointerEvent<HTMLCanvasElement>) {
    const d = drag.current;
    if (!d || !e.isPrimary) return;
    if (!d.moved && d.action === "window") onPick(d.pixel);
    if (d.moved && d.action === "region" && image) {
      const bounds = box(d.pixel, pixel(e.clientX, e.clientY, d.rect, width, height));
      const limits = regionWindow(image, width, bounds);
      if (limits) onWindow(limits);
    }
    clear();
  }

  function clear() {
    drag.current = null;
    setRegion(null);
  }

  return {
    canvas,
    viewport,
    hover,
    region,
    pan,
    handlers: {
      onPointerDown,
      onPointerMove,
      onPointerUp,
      onLostPointerCapture: clear,
      onContextMenu: (e: React.MouseEvent) => e.preventDefault(),
      onPointerLeave: () => setHover(null),
      onDoubleClick: () => onZoom(1),
    },
  };
}
