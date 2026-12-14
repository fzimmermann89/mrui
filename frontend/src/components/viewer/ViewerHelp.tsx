import { useEffect, useRef } from "react";
import { X } from "lucide-react";

interface Props {
  mode: "image" | "volume" | "kspace" | "trajectory";
  isMap?: boolean;
  hasSlices: boolean;
  hasFrames: boolean;
  onClose: () => void;
}

export function ViewerHelp({ mode, isMap, hasSlices, hasFrames, onClose }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);

  const shortcuts =
    mode === "trajectory"
      ? [["Hover or scroll", "Highlight a readout"]]
      : [
          ["Drag", "Adjust width ↔ and level ↕"],
          ["Pinch / two-finger drag", "Zoom / pan"],
          ["Shift + drag", "Window a region"],
          ["Space + drag / middle drag", "Pan"],
          ["Right drag / Ctrl + wheel", "Zoom around the pointer"],
          ["+ / − / 0", "Zoom in / out / fit"],
          ...(isMap ? [] : [["M / P", "Magnitude / phase"]]),
          ["A / I / S", "Auto window / invert / smooth"],
          ["R", "Reset view"],
        ];
  if (mode === "kspace") {
    if (hasSlices) shortcuts.push(["Wheel / ↑ ↓", "Step along the selected axis"]);
    if (hasFrames) shortcuts.push(["← →", "Step along a second axis"]);
  } else if (mode !== "trajectory") {
    if (hasSlices) shortcuts.push(["Wheel / ↑ ↓", "Step through slices"]);
    if (hasFrames) shortcuts.push(["← →", "Step through frames"]);
    shortcuts.push(["H", "Toggle overlays"]);
    if (mode === "volume") {
      shortcuts.push(
        ["1 / 2 / 3", "YX / ZX / ZY plane"],
        ["L / C", "Linked planes / crosshair"],
        ["Click", "Locate a voxel in linked planes"],
      );
    }
  }
  shortcuts.push(["F / Esc", "Full view / exit"], ["? / Esc", "Show / close help"]);

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-label="Viewer controls"
      className="m-auto rounded-lg bg-[var(--color-background)] text-[var(--color-foreground)] p-5 backdrop:bg-black/60 shadow-lg max-h-[90dvh]"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-semibold">Viewer controls</h2>
        <button aria-label="Close" onClick={() => ref.current?.close()}>
          <X size={15} />
        </button>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-2 text-xs">
        {shortcuts.map(([key, label]) => (
          <div key={key} className="contents">
            <dt className="font-medium">{key}</dt>
            <dd className="text-[var(--color-muted-foreground)]">{label}</dd>
          </div>
        ))}
      </dl>
    </dialog>
  );
}
