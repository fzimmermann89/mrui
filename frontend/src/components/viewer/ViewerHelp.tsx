import { useEffect, useRef } from "react";
import { X } from "lucide-react";

const shortcuts = [
  ["Drag", "Width ↔ and level ↕"],
  ["Shift + drag", "Window a region"],
  ["Middle drag / Space + drag", "Pan"],
  ["Right drag / Ctrl + wheel", "Zoom around pointer"],
  ["Double-click", "Fit image"],
  ["Wheel / ↑ ↓", "Step through slices"],
  ["← →", "Step through contrasts or frames"],
  ["Click", "Link slices at this point"],
  ["A / I", "Auto window / invert"],
  ["L / C", "Linked planes / crosshair"],
  ["F / H", "Full view / hide overlays"],
  ["R", "Reset view"],
  ["? / Esc", "Shortcuts / close"],
];

export function ViewerHelp({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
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
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-xs">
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
