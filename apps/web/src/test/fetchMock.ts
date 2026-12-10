import { vi } from "vitest";
import type { DocumentSummary, Stage } from "../lib/api";

type Handler = (init: RequestInit | undefined, url: string) => { status?: number; body?: unknown };

/**
 * Route fetch calls by "METHOD /path" (query strings ignored). Unmatched calls
 * fail the test loudly instead of hanging.
 */
export function mockFetch(routes: Record<string, Handler>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const key = `${(init?.method ?? "GET").toUpperCase()} ${url.pathname}`;
    const handler = routes[key];
    if (!handler) throw new Error(`Unmocked fetch: ${key}`);
    const { status = 200, body } = handler(init, url.pathname);
    return {
      ok: status >= 200 && status < 300,
      status,
      statusText: "",
      json: async () => body,
    } as Response;
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export const user = {
  id: "u1",
  email: "ada@example.com",
  display_name: "Ada",
  created_at: "2026-12-01T00:00:00Z",
};

export const tokens = (accessToken = "access-1") => ({
  access_token: accessToken,
  token_type: "bearer",
  expires_in: 900,
  user,
});

const STAGE_NAMES = ["parse", "classify", "extract", "embed"] as const;

export function makeDocument(overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  const status = overrides.status ?? "indexed";
  const done = status === "indexed";
  const stages: Stage[] = STAGE_NAMES.map((stage) => ({
    stage,
    status: done ? "succeeded" : "pending",
    attempts: done ? 1 : 0,
    error: null,
    started_at: null,
    finished_at: null,
  }));
  return {
    id: "d1",
    workspace_id: "w1",
    filename: "paper.pdf",
    title: "A Paper",
    mime_type: "application/pdf",
    size_bytes: 2048,
    num_pages: 12,
    content_hash: "f".repeat(64),
    status,
    error: null,
    stages,
    progress: done ? 1 : 0,
    duplicate: false,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    ...overrides,
  };
}
