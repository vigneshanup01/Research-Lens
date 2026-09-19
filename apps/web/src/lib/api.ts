/** Thin client for the ResearchLens API. */

export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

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

async function request<T>(path: string): Promise<T> {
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

export const getHealth = () => request<Health>("/health");
export const getReadiness = () => request<Readiness>("/health/ready");
