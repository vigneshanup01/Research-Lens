import { useEffect, useState } from "react";
import { getReadiness, type Readiness } from "../lib/api";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "loaded"; readiness: Readiness };

function Dot({ ok }: { ok: boolean }) {
  return (
    <span
      aria-hidden
      className={`inline-block size-2 rounded-full ${ok ? "bg-emerald-500" : "bg-rose-500"}`}
    />
  );
}

/**
 * Phase 0's visible proof: the browser reaching the API, and the API reporting
 * every dependency and which component implementations are wired in.
 */
export function SystemStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;
    getReadiness()
      .then((readiness) => {
        if (!cancelled) setState({ kind: "loaded", readiness });
      })
      .catch((error: unknown) => {
        if (!cancelled)
          setState({ kind: "error", message: error instanceof Error ? error.message : "unknown" });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (state.kind === "loading") {
    return <p className="text-sm text-slate-500">Checking services…</p>;
  }

  if (state.kind === "error") {
    return (
      <p role="alert" className="text-sm text-rose-600">
        API unreachable: {state.message}
      </p>
    );
  }

  const { readiness } = state;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Dot ok={readiness.status === "ready"} />
        <span className="font-medium text-slate-900">{readiness.status}</span>
        <span className="text-sm text-slate-500">
          v{readiness.version}
          {readiness.db_revision ? ` · migration ${readiness.db_revision}` : ""}
        </span>
      </div>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
          Services
        </h2>
        <ul className="grid gap-2 sm:grid-cols-3">
          {Object.entries(readiness.checks).map(([name, ok]) => (
            <li
              key={name}
              className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm"
            >
              <Dot ok={ok} />
              <span className="text-slate-700">{name}</span>
            </li>
          ))}
        </ul>
      </section>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
          Components
        </h2>
        <ul className="grid gap-2 sm:grid-cols-2">
          {Object.entries(readiness.components).map(([slot, impl]) => (
            <li
              key={slot}
              className="flex items-baseline justify-between rounded-lg border border-slate-200 px-3 py-2 text-sm"
            >
              <span className="text-slate-500">{slot}</span>
              <code className="text-slate-900">{impl}</code>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
