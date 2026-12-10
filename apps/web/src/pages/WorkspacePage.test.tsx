import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeDocument, mockFetch } from "../test/fetchMock";
import { POLL_INTERVAL_MS, WorkspacePage } from "./WorkspacePage";

const workspace = {
  id: "w1",
  name: "Vision",
  slug: "vision",
  description: null,
  role: "owner",
  document_count: 1,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
};

function renderPage() {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }} initialEntries={["/workspaces/w1"]}>
      <Routes>
        <Route path="/workspaces/:workspaceId" element={<WorkspacePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("WorkspacePage", () => {
  it("polls while a document is processing and stops once it settles", async () => {
    const responses = [
      makeDocument({ status: "parsing", progress: 0 }),
      makeDocument({ status: "embedding", progress: 0.75 }),
      makeDocument({ status: "indexed" }),
    ];
    let listCalls = 0;
    mockFetch({
      "GET /workspaces/w1": () => ({ body: workspace }),
      "GET /workspaces/w1/documents": () => ({
        body: [responses[Math.min(listCalls++, responses.length - 1)]],
      }),
    });

    renderPage();
    expect(await screen.findByText("Parsing")).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
    expect(await screen.findByText("Embedding")).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
    expect(await screen.findByText("Indexed")).toBeInTheDocument();

    // Settled: no more polling.
    const settledAt = listCalls;
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3));
    expect(listCalls).toBe(settledAt);
  });

  it("does not poll when nothing is processing", async () => {
    let listCalls = 0;
    mockFetch({
      "GET /workspaces/w1": () => ({ body: workspace }),
      "GET /workspaces/w1/documents": () => {
        listCalls++;
        return { body: [makeDocument({ status: "indexed" })] };
      },
    });
    renderPage();
    expect(await screen.findByText("Indexed")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3));
    expect(listCalls).toBe(1);
  });

  it("explains a workspace the user cannot see", async () => {
    mockFetch({
      "GET /workspaces/w1": () => ({ status: 404, body: { detail: "Workspace not found." } }),
      "GET /workspaces/w1/documents": () => ({ status: 404, body: { detail: "Workspace not found." } }),
    });
    renderPage();
    expect(await screen.findByText(/does not exist, or you do not have access/)).toBeVisible();
  });

  it("hides upload for viewers", async () => {
    mockFetch({
      "GET /workspaces/w1": () => ({ body: { ...workspace, role: "viewer" } }),
      "GET /workspaces/w1/documents": () => ({ body: [] }),
    });
    renderPage();
    expect(await screen.findByText(/not allowed for viewers/)).toBeInTheDocument();
  });
});
