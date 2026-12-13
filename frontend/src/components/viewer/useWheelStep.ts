import { useEffect, useRef } from "react";

export function useWheelStep(step: (delta: number) => void, zoom?: (event: WheelEvent) => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    function wheel(event: WheelEvent) {
      if (!event.deltaY || (event.ctrlKey && !zoom)) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.ctrlKey) zoom?.(event);
      else step(Math.sign(event.deltaY));
    }
    node.addEventListener("wheel", wheel, { passive: false });
    return () => node.removeEventListener("wheel", wheel);
  }, [step, zoom]);
  return ref;
}
