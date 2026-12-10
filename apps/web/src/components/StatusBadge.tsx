import type { DocumentStatus } from "../lib/api";

const STYLES: Record<DocumentStatus, { label: string; className: string }> = {
  uploaded: { label: "Queued", className: "bg-slate-100 text-slate-700 ring-slate-200" },
  parsing: { label: "Parsing", className: "bg-sky-50 text-sky-700 ring-sky-200" },
  classifying: { label: "Classifying", className: "bg-sky-50 text-sky-700 ring-sky-200" },
  extracting: { label: "Extracting", className: "bg-sky-50 text-sky-700 ring-sky-200" },
  embedding: { label: "Embedding", className: "bg-sky-50 text-sky-700 ring-sky-200" },
  indexed: { label: "Indexed", className: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  failed: { label: "Failed", className: "bg-rose-50 text-rose-700 ring-rose-200" },
};

const ACTIVE = new Set<DocumentStatus>(["parsing", "classifying", "extracting", "embedding"]);

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const { label, className } = STYLES[status];
  return (
    <span
      data-status={status}
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${className}`}
    >
      {ACTIVE.has(status) && (
        <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-current" />
      )}
      {label}
    </span>
  );
}
