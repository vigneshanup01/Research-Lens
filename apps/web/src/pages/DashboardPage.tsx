import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError, createWorkspace, listWorkspaces, type Workspace } from "../lib/api";

export function DashboardPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    try {
      setWorkspaces(await listWorkspaces());
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load workspaces.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    try {
      const workspace = await createWorkspace(name.trim());
      setWorkspaces((current) => [workspace, ...(current ?? [])]);
      setName("");
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create the workspace.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Workspaces</h1>
          <p className="mt-1 text-sm text-slate-600">
            A workspace is a set of papers you read and question together.
          </p>
        </div>
        <form onSubmit={onCreate} className="flex gap-2">
          <input
            aria-label="New workspace name"
            placeholder="New workspace name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={200}
            className="w-64 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none focus:ring-1 focus:ring-sky-500"
          />
          <button
            type="submit"
            disabled={creating || !name.trim()}
            className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            Create
          </button>
        </form>
      </div>

      {error && (
        <p role="alert" className="mt-4 text-sm text-rose-600">
          {error}
        </p>
      )}

      {workspaces === null ? (
        <p className="mt-8 text-sm text-slate-500">Loading…</p>
      ) : workspaces.length === 0 ? (
        <p className="mt-8 rounded-xl border border-dashed border-slate-300 px-6 py-10 text-center text-sm text-slate-500">
          No workspaces yet. Create one to start uploading papers.
        </p>
      ) : (
        <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {workspaces.map((workspace) => (
            <li key={workspace.id}>
              <Link
                to={`/workspaces/${workspace.id}`}
                className="block rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-slate-300 hover:shadow"
              >
                <p className="truncate font-medium text-slate-900">{workspace.name}</p>
                <p className="mt-1 text-sm text-slate-500">
                  {workspace.document_count}{" "}
                  {workspace.document_count === 1 ? "document" : "documents"} · {workspace.role}
                </p>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
