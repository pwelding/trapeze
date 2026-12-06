import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { fetchHealth, type HealthReport } from "./api";
import { ConvertWorkspace } from "./convert/ConvertWorkspace";
import { CreateWorkspace } from "./create/CreateWorkspace";
import { EditWorkspace } from "./edit/EditWorkspace";
import { ToastProvider } from "./Toasts";
import { WORKSPACES, type WorkspaceId } from "./workspaces";

type Health = { state: "loading" } | { state: "ok"; report: HealthReport } | { state: "down" };

/** Each workspace has its own path (/create, /convert, /edit) so links can open one directly. */
function fromPath(path: string): WorkspaceId {
  const id = path.replace(/^\/+|\/+$/g, "");
  return WORKSPACES.some((w) => w.id === id) ? (id as WorkspaceId) : "create";
}

export function App() {
  const [active, setActiveState] = useState<WorkspaceId>(() => fromPath(window.location.pathname));
  const setActive = (id: WorkspaceId) => {
    setActiveState(id);
    if (fromPath(window.location.pathname) !== id) window.history.pushState(null, "", `/${id}`);
  };

  useEffect(() => {
    const onPop = () => setActiveState(fromPath(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const [health, setHealth] = useState<Health>({ state: "loading" });
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    let cancelled = false;
    fetchHealth()
      .then((report) => !cancelled && setHealth({ state: "ok", report }))
      .catch(() => !cancelled && setHealth({ state: "down" }));
    return () => {
      cancelled = true;
    };
  }, []);

  // Arrow-key navigation between tabs, per the WAI-ARIA tabs pattern.
  const onTabKey = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const delta = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    e.preventDefault();
    const next = WORKSPACES[(index + delta + WORKSPACES.length) % WORKSPACES.length];
    setActive(next.id);
    tabRefs.current[next.id]?.focus();
  };

  const current = WORKSPACES.find((w) => w.id === active) ?? WORKSPACES[0];

  return (
    <ToastProvider>
    <div className="shell">
      <header className="topbar">
        <span className="brand">PDF Studio</span>
        <div role="tablist" aria-label="Workspaces" className="tabs">
          {WORKSPACES.map((w, i) => (
            <button
              key={w.id}
              ref={(el) => {
                tabRefs.current[w.id] = el;
              }}
              role="tab"
              id={`tab-${w.id}`}
              aria-selected={w.id === active}
              aria-controls={`panel-${w.id}`}
              tabIndex={w.id === active ? 0 : -1}
              onClick={() => setActive(w.id)}
              onKeyDown={(e) => onTabKey(e, i)}
            >
              {w.label}
            </button>
          ))}
        </div>
        <output className={`status status-${health.state}`} aria-live="polite">
          {health.state === "loading" && "Checking service..."}
          {health.state === "ok" && `Service online (v${health.report.version})`}
          {health.state === "down" && "Service unavailable"}
        </output>
      </header>
      <main
        role="tabpanel"
        id={`panel-${current.id}`}
        aria-labelledby={`tab-${current.id}`}
        className={`panel ${current.id === "edit" ? "panel-wide" : ""}`}
      >
        <h1>{current.label}</h1>
        <p>{current.blurb}</p>
        {current.id === "create" ? (
          <CreateWorkspace />
        ) : current.id === "convert" ? (
          <ConvertWorkspace />
        ) : (
          <EditWorkspace />
        )}
      </main>
    </div>
    </ToastProvider>
  );
}
