import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { DocumentLibrary, type PendingUpload } from "../components/DocumentLibrary";
import { UploadDropzone } from "../components/UploadDropzone";
import {
  ApiError,
  deleteDocument,
  getWorkspace,
  isProcessing,
  listDocuments,
  retryDocument,
  uploadDocument,
  type DocumentSummary,
  type Workspace,
} from "../lib/api";

/** How often the library refreshes while anything is still processing. */
export const POLL_INTERVAL_MS = 2000;

export function WorkspacePage() {
  const { workspaceId = "" } = useParams();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [uploads, setUploads] = useState<PendingUpload[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const uploadCounter = useRef(0);

  const refresh = useCallback(async () => {
    try {
      setDocuments(await listDocuments(workspaceId));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setNotFound(true);
      else setError(err instanceof ApiError ? err.message : "Could not load documents.");
    }
  }, [workspaceId]);

  useEffect(() => {
    getWorkspace(workspaceId)
      .then(setWorkspace)
      .catch((err: unknown) => {
        if (err instanceof ApiError && err.status === 404) setNotFound(true);
      });
    void refresh();
  }, [workspaceId, refresh]);

  // Poll while any document is mid-pipeline; stop once everything settles.
  const processing = documents.some(isProcessing);
  useEffect(() => {
    if (!processing) return;
    const timer = window.setInterval(() => void refresh(), POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [processing, refresh]);

  function patchUpload(key: string, patch: Partial<PendingUpload>) {
    setUploads((current) => current.map((u) => (u.key === key ? { ...u, ...patch } : u)));
  }

  function onFiles(files: File[]) {
    setNotice(null);
    for (const file of files) {
      const key = `upload-${uploadCounter.current++}`;
      setUploads((current) => [...current, { key, name: file.name, progress: 0 }]);
      uploadDocument(workspaceId, file, (fraction) =>
        patchUpload(key, { progress: fraction >= 1 ? null : fraction }),
      )
        .then((doc) => {
          setUploads((current) => current.filter((u) => u.key !== key));
          if (doc.duplicate) setNotice(`${file.name} is already in this workspace.`);
          setDocuments((current) => [doc, ...current.filter((d) => d.id !== doc.id)]);
        })
        .catch((err: unknown) => {
          patchUpload(key, {
            error: err instanceof ApiError ? err.message : "Upload failed.",
          });
        });
    }
  }

  async function onRetry(doc: DocumentSummary) {
    try {
      const updated = await retryDocument(workspaceId, doc.id);
      setDocuments((current) => current.map((d) => (d.id === updated.id ? updated : d)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Retry failed.");
    }
  }

  async function onDelete(doc: DocumentSummary) {
    if (!window.confirm(`Delete ${doc.filename}? This cannot be undone.`)) return;
    try {
      await deleteDocument(workspaceId, doc.id);
      setDocuments((current) => current.filter((d) => d.id !== doc.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed.");
    }
  }

  if (notFound) {
    return (
      <div>
        <p className="text-slate-700">This workspace does not exist, or you do not have access.</p>
        <Link to="/" className="mt-4 inline-block text-sm font-medium text-sky-700">
          ← Back to workspaces
        </Link>
      </div>
    );
  }

  const canEdit = workspace ? workspace.role !== "viewer" : false;

  return (
    <div className="space-y-6">
      <div>
        <Link to="/" className="text-sm text-slate-500 hover:text-slate-800">
          ← Workspaces
        </Link>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-900">
          {workspace?.name ?? "…"}
        </h1>
        {workspace?.description && (
          <p className="mt-1 text-sm text-slate-600">{workspace.description}</p>
        )}
      </div>

      <UploadDropzone onFiles={onFiles} disabled={workspace !== null && !canEdit} />

      {notice && <p className="text-sm text-slate-600">{notice}</p>}
      {error && (
        <p role="alert" className="text-sm text-rose-600">
          {error}
        </p>
      )}

      <section>
        <h2 className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
          Library {processing && <span className="normal-case">· processing…</span>}
        </h2>
        <DocumentLibrary
          documents={documents}
          uploads={uploads}
          canEdit={canEdit}
          onRetry={onRetry}
          onDelete={onDelete}
          onDismissUpload={(key) => setUploads((c) => c.filter((u) => u.key !== key))}
        />
      </section>
    </div>
  );
}
