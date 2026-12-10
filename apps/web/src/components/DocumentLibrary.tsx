import type { DocumentSummary } from "../lib/api";
import { formatBytes, formatRelativeTime } from "../lib/format";
import { StageProgress } from "./StageProgress";
import { StatusBadge } from "./StatusBadge";

export interface PendingUpload {
  key: string;
  name: string;
  /** 0..1 while sending; null once the server is validating/storing. */
  progress: number | null;
  error?: string;
}

interface Props {
  documents: DocumentSummary[];
  uploads: PendingUpload[];
  canEdit: boolean;
  onRetry: (doc: DocumentSummary) => void;
  onDelete: (doc: DocumentSummary) => void;
  onDismissUpload: (key: string) => void;
}

export function DocumentLibrary({
  documents,
  uploads,
  canEdit,
  onRetry,
  onDelete,
  onDismissUpload,
}: Props) {
  if (documents.length === 0 && uploads.length === 0) {
    return (
      <p className="rounded-xl border border-slate-200 bg-white px-6 py-10 text-center text-sm text-slate-500">
        No documents yet. Upload a PDF to get started.
      </p>
    );
  }

  return (
    <ul className="divide-y divide-slate-200 overflow-hidden rounded-xl border border-slate-200 bg-white">
      {uploads.map((upload) => (
        <li key={upload.key} className="flex items-center gap-4 px-4 py-3" data-testid="upload-row">
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-slate-900">{upload.name}</p>
            {upload.error ? (
              <p role="alert" className="text-xs text-rose-600">
                {upload.error}
              </p>
            ) : (
              <div className="mt-1 h-1.5 w-full max-w-xs overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full bg-sky-500 transition-[width]"
                  style={{ width: `${Math.round((upload.progress ?? 1) * 100)}%` }}
                />
              </div>
            )}
          </div>
          {upload.error ? (
            <button
              type="button"
              onClick={() => onDismissUpload(upload.key)}
              className="text-xs text-slate-500 hover:text-slate-800"
            >
              Dismiss
            </button>
          ) : (
            <span className="text-xs text-slate-500">
              {upload.progress === null ? "Checking…" : "Uploading…"}
            </span>
          )}
        </li>
      ))}

      {documents.map((doc) => (
        <li key={doc.id} className="flex items-center gap-4 px-4 py-3" data-testid="document-row">
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-slate-900" title={doc.filename}>
              {doc.title || doc.filename}
            </p>
            <p className="mt-0.5 truncate text-xs text-slate-500">
              {doc.title ? `${doc.filename} · ` : ""}
              {doc.num_pages != null && `${doc.num_pages} pages · `}
              {doc.size_bytes != null && `${formatBytes(doc.size_bytes)} · `}
              {formatRelativeTime(doc.created_at)}
            </p>
            {doc.status === "failed" && doc.error && (
              <p className="mt-1 text-xs text-rose-600">{doc.error}</p>
            )}
          </div>
          <StageProgress stages={doc.stages} />
          <StatusBadge status={doc.status} />
          {canEdit && (
            <div className="flex gap-2">
              {doc.status === "failed" && (
                <button
                  type="button"
                  onClick={() => onRetry(doc)}
                  className="text-xs font-medium text-sky-700 hover:text-sky-900"
                >
                  Retry
                </button>
              )}
              <button
                type="button"
                onClick={() => onDelete(doc)}
                className="text-xs text-slate-500 hover:text-rose-700"
                aria-label={`Delete ${doc.filename}`}
              >
                Delete
              </button>
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}
