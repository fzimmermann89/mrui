import { type RefObject, useLayoutEffect } from "react";
import { getColormapLut, type ColormapName } from "./colormaps";
import type { Point } from "./transform";

export function usePlaneCanvas(
  canvas: RefObject<HTMLCanvasElement | null>,
  image: Float32Array | undefined,
  width: number,
  height: number,
  [low, high]: Point,
  colormap: ColormapName,
  invert: boolean,
) {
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
}
