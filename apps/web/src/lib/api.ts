/**
 * Client for the ResearchLens API.
 *
 * Auth model: the access token lives only in memory (this module). The
 * refresh token is an httpOnly cookie the browser sends to /auth/* — script
 * can never read it. A request that gets 401 triggers one refresh (shared by
 * every request that failed at the same time) and is retried once.
 */

export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

/** Mirrors the server default (RL_UPLOAD_MAX_BYTES); the server enforces it. */
export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

// --- types -------------------------------------------------------------------

export interface Health {
  status: "ok";
  service: string;
  version: string;
  env: string;
}

export interface Readiness {
  status: "ready" | "degraded";
  version: string;
  checks: Record<string, boolean>;
  db_revision: string | null;
  components: Record<string, string>;
  registered: Record<string, string[]>;
}

export interface User {
  id: string;
  email: string;
  display_name: string | null;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export type Role = "owner" | "editor" | "viewer";

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  role: Role;
  document_count: number;
  created_at: string;
  updated_at: string;
}

export type DocumentStatus =
  | "uploaded"
  | "parsing"
  | "classifying"
  | "extracting"
  | "embedding"
  | "indexed"
  | "failed";

export type StageName = "parse" | "classify" | "extract" | "embed";
export type JobStatus = "pending" | "running" | "succeeded" | "failed" | "cancelled";

export interface Stage {
  stage: StageName;
  status: JobStatus;
  attempts: number;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface DocumentSummary {
  id: string;
  workspace_id: string;
  filename: string;
  title: string | null;
  mime_type: string;
  size_bytes: number | null;
  num_pages: number | null;
  content_hash: string;
  status: DocumentStatus;
  error: string | null;
  stages: Stage[];
  progress: number;
  duplicate: boolean;
  created_at: string;
  updated_at: string;
}

export const TERMINAL_STATUSES: ReadonlySet<DocumentStatus> = new Set(["indexed", "failed"]);

export const isProcessing = (doc: Pick<DocumentSummary, "status">) =>
  !TERMINAL_STATUSES.has(doc.status);

// --- errors ------------------------------------------------------------------

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  let message = `${response.status} ${response.statusText}`.trim();
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") message = body.detail;
    // FastAPI validation errors: [{loc, msg, ...}]
    else if (Array.isArray(body.detail) && body.detail[0]?.msg) message = body.detail[0].msg;
  } catch {
    // Not JSON; keep the status line.
  }
  return new ApiError(response.status, message);
}

// --- session -----------------------------------------------------------------

let accessToken: string | null = null;
let refreshInFlight: Promise<TokenResponse | null> | null = null;
let onSessionLost: (() => void) | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function getAccessToken() {
  return accessToken;
}

/** Called when a refresh fails mid-session (the app returns to sign-in). */
export function setSessionLostHandler(handler: (() => void) | null) {
  onSessionLost = handler;
}

/** Exchange the refresh cookie for an access token; null if there is no session. */
export function refreshSession(): Promise<TokenResponse | null> {
  refreshInFlight ??= (async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        setAccessToken(null);
        return null;
      }
      const tokens = (await response.json()) as TokenResponse;
      setAccessToken(tokens.access_token);
      return tokens;
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

async function send(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: path.startsWith("/auth/") ? "include" : "same-origin",
  });

  if (response.status === 401 && retry && !path.startsWith("/auth/")) {
    const refreshed = await refreshSession();
    if (refreshed) return send(path, init, false);
    onSessionLost?.();
  }
  return response;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await send(path, init);
  if (!response.ok) throw await errorFrom(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

// --- health ------------------------------------------------------------------

async function unauthenticated<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: { Accept: "application/json" },
  });
  // Readiness answers 503 with a full body when a dependency is down; that is
  // information, not a failure, so only non-JSON errors throw.
  if (!response.ok && response.status !== 503) {
    throw new Error(`${path} failed: ${response.status} ${response.statusText}`);
  }
  return (await response.json()) as T;
}

export const getHealth = () => unauthenticated<Health>("/health");
export const getReadiness = () => unauthenticated<Readiness>("/health/ready");

// --- auth --------------------------------------------------------------------

async function startSession(path: string, body: unknown): Promise<TokenResponse> {
  const tokens = await request<TokenResponse>(path, json("POST", body));
  setAccessToken(tokens.access_token);
  return tokens;
}

export const signup = (email: string, password: string, displayName?: string) =>
  startSession("/auth/signup", {
    email,
    password,
    display_name: displayName?.trim() || null,
  });

export const login = (email: string, password: string) =>
  startSession("/auth/login", { email, password });

export async function logout(): Promise<void> {
  try {
    await request<void>("/auth/logout", { method: "POST" });
  } finally {
    setAccessToken(null);
  }
}

// --- workspaces --------------------------------------------------------------

export const listWorkspaces = () => request<Workspace[]>("/workspaces");
export const getWorkspace = (id: string) => request<Workspace>(`/workspaces/${id}`);
export const createWorkspace = (name: string, description?: string) =>
  request<Workspace>("/workspaces", json("POST", { name, description: description || null }));

// --- documents ---------------------------------------------------------------

const documentsPath = (workspaceId: string) => `/workspaces/${workspaceId}/documents`;

export const listDocuments = (workspaceId: string) =>
  request<DocumentSummary[]>(documentsPath(workspaceId));

export const retryDocument = (workspaceId: string, documentId: string) =>
  request<DocumentSummary>(`${documentsPath(workspaceId)}/${documentId}/retry`, {
    method: "POST",
  });

export const deleteDocument = (workspaceId: string, documentId: string) =>
  request<void>(`${documentsPath(workspaceId)}/${documentId}`, { method: "DELETE" });

/**
 * Upload with byte-level progress. fetch() cannot report upload progress, so
 * this uses XMLHttpRequest; a 401 refreshes the session and retries once.
 */
export function uploadDocument(
  workspaceId: string,
  file: File,
  onProgress?: (fraction: number) => void,
): Promise<DocumentSummary> {
  const attempt = (retry: boolean): Promise<DocumentSummary> =>
    new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API_BASE_URL}${documentsPath(workspaceId)}`);
      xhr.setRequestHeader("Accept", "application/json");
      if (accessToken) xhr.setRequestHeader("Authorization", `Bearer ${accessToken}`);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) onProgress?.(event.loaded / event.total);
      };
      xhr.onerror = () => reject(new ApiError(0, "Network error during upload."));
      xhr.onload = async () => {
        if (xhr.status === 401 && retry) {
          const refreshed = await refreshSession();
          if (refreshed) return attempt(false).then(resolve, reject);
          onSessionLost?.();
        }
        let body: unknown = null;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          // Leave body null.
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(body as DocumentSummary);
          return;
        }
        const detail = (body as { detail?: unknown } | null)?.detail;
        reject(
          new ApiError(
            xhr.status,
            typeof detail === "string" ? detail : `Upload failed (${xhr.status}).`,
          ),
        );
      };
      const form = new FormData();
      form.append("file", file, file.name);
      xhr.send(form);
    });
  return attempt(true);
}
