export type Point = [number, number];

export function pixel(x: number, y: number, rect: DOMRect, width: number, height: number): Point {
  return [
    Math.min(width - 1, Math.max(0, Math.floor(((x - rect.left) / rect.width) * width))),
    Math.min(height - 1, Math.max(0, Math.floor(((y - rect.top) / rect.height) * height))),
  ];
}

export function box([x, y]: Point, [u, v]: Point) {
  return { x: Math.min(x, u), y: Math.min(y, v), w: Math.abs(x - u) + 1, h: Math.abs(y - v) + 1 };
}

// Keep the pixel under the pointer fixed as the scale changes.
export function zoomOffset(
  x: number,
  y: number,
  rect: DOMRect,
  from: number,
  target: number,
  [px, py]: Point,
): Point {
  const scale = from / target - 1;
  return [
    px + ((x - rect.left) / rect.width - 0.5 + px) * scale,
    py + ((y - rect.top) / rect.height - 0.5 + py) * scale,
  ];
}

export function regionWindow(
  image: Float32Array,
  width: number,
  { x, y, w, h }: ReturnType<typeof box>,
): Point | null {
  const values: number[] = [];
  for (let j = y; j < y + h; j++)
    for (let i = x; i < x + w; i++) {
      const v = image[j * width + i];
      if (Number.isFinite(v)) values.push(v);
    }
  values.sort((a, b) => a - b);
  const trim = Math.floor(values.length * 0.01);
  const low = values[trim],
    high = values[values.length - 1 - trim];
  return high > low ? [low, high] : null;
}
