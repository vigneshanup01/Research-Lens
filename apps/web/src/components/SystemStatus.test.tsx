import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SystemStatus } from "./SystemStatus";

const readiness = {
  status: "ready",
  version: "0.1.0",
  checks: { database: true, redis: true, storage: true },
  db_revision: "0002",
  components: { embedder: "hash", llm: "echo" },
  registered: { embedder: ["hash"] },
};

function mockFetch(body: unknown, status = 200) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: status < 400,
      status,
      statusText: "",
      json: async () => body,
    }),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SystemStatus", () => {
  it("renders each dependency and the wired components", async () => {
    mockFetch(readiness);
    render(<SystemStatus />);

    expect(await screen.findByText("ready")).toBeInTheDocument();
    expect(screen.getByText("database")).toBeInTheDocument();
    expect(screen.getByText("redis")).toBeInTheDocument();
    expect(screen.getByText("storage")).toBeInTheDocument();
    expect(screen.getByText("hash")).toBeInTheDocument();
    expect(screen.getByText(/migration 0002/)).toBeInTheDocument();
  });

  it("shows a degraded stack rather than an error", async () => {
    mockFetch({ ...readiness, status: "degraded", checks: { ...readiness.checks, redis: false } }, 503);
    render(<SystemStatus />);

    expect(await screen.findByText("degraded")).toBeInTheDocument();
  });

  it("reports an unreachable API", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("connection refused")));
    render(<SystemStatus />);

    expect(await screen.findByRole("alert")).toHaveTextContent("connection refused");
  });
});
