import { type ReactNode, useEffect, useRef, useState } from "react";
import { Plus, Sun, Moon, Monitor, Menu, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { JobList } from "@/components/jobs/JobList";

interface MainLayoutProps {
  children: ReactNode;
  selectedJobId: string | null;
  onSelectJob: (jobId: string | null) => void;
}

type Theme = "light" | "dark" | "system";

function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => {
    if (typeof window === "undefined") return "system";
    return (localStorage.getItem("theme") as Theme) || "system";
  });

  useEffect(() => {
    document.documentElement.style.colorScheme = theme === "system" ? "light dark" : theme;
    localStorage.setItem("theme", theme);
  }, [theme]);

  return { theme, setTheme };
}

function ThemeToggle({ theme, setTheme }: { theme: Theme; setTheme: (t: Theme) => void }) {
  const cycleTheme = () => {
    const next: Theme = theme === "system" ? "light" : theme === "light" ? "dark" : "system";
    setTheme(next);
  };

  const Icon = theme === "light" ? Sun : theme === "dark" ? Moon : Monitor;
  const label = theme === "light" ? "Light" : theme === "dark" ? "Dark" : "System";

  return (
    <button
      onClick={cycleTheme}
      className="theme-toggle"
      title={`Theme: ${label}`}
      aria-label={`Current theme: ${label}. Click to cycle.`}
    >
      <Icon />
    </button>
  );
}

const compact = window.matchMedia("(max-width: 900px)");

export function JobsButton() {
  return (
    <button type="button" popoverTarget="jobs" aria-label="Open jobs" className="jobs-toggle">
      <Menu size={19} />
    </button>
  );
}

export function MainLayout({ children, selectedJobId, onSelectJob }: MainLayoutProps) {
  const { theme, setTheme } = useTheme();
  const sidebar = useRef<HTMLElement>(null);
  const [drawer, setDrawer] = useState(compact.matches);

  useEffect(() => {
    const update = () => setDrawer(compact.matches);
    compact.addEventListener("change", update);
    return () => compact.removeEventListener("change", update);
  }, []);

  function selectJob(id: string | null) {
    if (drawer) sidebar.current?.hidePopover();
    onSelectJob(id);
  }

  return (
    <div className="flex h-dvh overflow-hidden bg-[var(--color-background)]">
      <aside
        ref={sidebar}
        id="jobs"
        popover={drawer ? "auto" : undefined}
        aria-label="Jobs"
        className="w-64 sidebar-responsive shrink-0 border-r bg-[var(--color-sidebar)] text-[var(--color-foreground)] flex-col"
      >
        <header className="flex h-11 shrink-0 items-center gap-1 px-2.5 border-b">
          <img src="/logo.svg" className="size-5" alt="" />
          <h1 className="text-sm font-semibold mr-auto">MRui</h1>
          <ThemeToggle theme={theme} setTheme={setTheme} />
          {selectedJobId && (
            <Button variant="ghost" size="sm" onClick={() => selectJob(null)} className="gap-1 px-2">
              <Plus />
              New job
            </Button>
          )}
          {drawer && (
            <button type="button" popoverTarget="jobs" popoverTargetAction="hide" aria-label="Close jobs" className="jobs-toggle">
              <X size={18} />
            </button>
          )}
        </header>
        <div className="flex-1 overflow-y-auto">
          <JobList selectedJobId={selectedJobId} onSelectJob={selectJob} />
        </div>
      </aside>
      <main className="flex-1 overflow-auto">{children}</main>
    </div>
  );
}
