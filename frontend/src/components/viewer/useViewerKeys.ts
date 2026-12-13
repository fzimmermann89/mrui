import { useEffect, useEffectEvent, useState } from "react";

interface ViewerActions {
  zoom: number;
  setZoom: (zoom: number) => void;
  autoWindow: () => void;
  invert: () => void;
  smooth: () => void;
  magnitude: () => void;
  phase: () => void;
  reset: () => void;
  step?: (delta: number) => void;
  stepFrame?: (delta: number) => void;
  extra?: Record<string, (() => void) | undefined>;
}

export function useViewerKeys(viewer: ViewerActions | null) {
  const [expanded, setExpanded] = useState(false);
  const onExpand = () => setExpanded(!expanded);
  const [space, setSpace] = useState(false);
  const [help, setHelp] = useState(false);

  const handleKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    if (help) {
      if (event.key === "?" && !event.repeat) setHelp(false);
      return;
    }
    const target = event.target;
    if (
      !(target instanceof HTMLElement) ||
      target.closest("input,select,textarea,[contenteditable=true],[role=menu],[role=listbox],[role=combobox],dialog")
    )
      return;
    const key = event.key.toLowerCase();
    if (event.repeat && !key.startsWith("arrow") && !["+", "=", "-", " "].includes(key)) return;
    if (key === "?") {
      setSpace(false);
      setHelp(true);
    } else if (key === "f") {
      onExpand();
    } else if (key === "escape" && expanded) {
      setExpanded(false);
    } else if (!viewer) {
      return;
    } else if (key === " ") {
      if (target.closest("button:focus-visible")) return;
      setSpace(true);
    } else {
      const { zoom, setZoom, step, stepFrame } = viewer;
      const actions: Record<string, (() => void) | undefined> = {
        ...viewer.extra,
        a: viewer.autoWindow,
        i: viewer.invert,
        s: viewer.smooth,
        m: viewer.magnitude,
        p: viewer.phase,
        r: viewer.reset,
        "0": () => setZoom(1),
        "+": () => setZoom(Math.min(16, zoom * 1.5)),
        "-": () => setZoom(Math.max(1, zoom / 1.5)),
        arrowup: step && (() => step(-1)),
        arrowdown: step && (() => step(1)),
        arrowleft: stepFrame && (() => stepFrame(-1)),
        arrowright: stepFrame && (() => stepFrame(1)),
      };
      const action = actions[key === "=" ? "+" : key];
      if (!action) return;
      action();
    }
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

  return { space, help, setHelp, expanded, onExpand };
}
