import type { JobStatus, Stage } from "../lib/api";

const COLOR: Record<JobStatus, string> = {
  pending: "bg-slate-200",
  running: "bg-sky-400 animate-pulse",
  succeeded: "bg-emerald-500",
  failed: "bg-rose-500",
  cancelled: "bg-slate-300",
};

const LABEL: Record<string, string> = {
  parse: "Parse",
  classify: "Classify",
  extract: "Extract",
  embed: "Embed",
};

/** One segment per pipeline stage, colored by that stage's job status. */
export function StageProgress({ stages }: { stages: Stage[] }) {
  return (
    <ol className="flex gap-1" aria-label="Pipeline stages">
      {stages.map((stage) => {
        const retries = stage.attempts > 1 ? `, ${stage.attempts} attempts` : "";
        const title = `${LABEL[stage.stage] ?? stage.stage}: ${stage.status}${retries}`;
        return (
          <li key={stage.stage} title={stage.error ? `${title} — ${stage.error}` : title}>
            <span className="sr-only">{title}</span>
            <span aria-hidden className={`block h-1.5 w-8 rounded-full ${COLOR[stage.status]}`} />
          </li>
        );
      })}
    </ol>
  );
}
