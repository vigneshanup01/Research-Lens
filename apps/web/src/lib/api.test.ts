import { afterEach, describe, expect, it, vi } from "vitest";
import { mockFetch, tokens } from "../test/fetchMock";
import {
  ApiError,
  getAccessToken,
  listWorkspaces,
  setAccessToken,
  setSessionLostHandler,
} from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
  setSessionLostHandler(null);
});

describe("api client", () => {
  it("refreshes once on 401 and retries with the new token", async () => {
    setAccessToken("stale");
    const fetchMock = mockFetch({
      "POST /auth/refresh": () => ({ body: tokens("renewed") }),
      "GET /workspaces": (init) => {
        const auth = new Headers(init?.headers).get("Authorization");
        return auth === "Bearer renewed" ? { body: [] } : { status: 401, body: {} };
      },
    });

    await expect(listWorkspaces()).resolves.toEqual([]);
    expect(getAccessToken()).toBe("renewed");
    const refreshCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/auth/refresh"));
    expect(refreshCall?.[1]?.credentials).toBe("include");
  });

  it("shares one refresh between concurrent 401s", async () => {
    setAccessToken("stale");
    let refreshes = 0;
    mockFetch({
      "POST /auth/refresh": () => {
        refreshes++;
        return { body: tokens("renewed") };
      },
      "GET /workspaces": (init) =>
        new Headers(init?.headers).get("Authorization") === "Bearer renewed"
          ? { body: [] }
          : { status: 401, body: {} },
    });

    await Promise.all([listWorkspaces(), listWorkspaces(), listWorkspaces()]);
    expect(refreshes).toBe(1);
  });

  it("reports a lost session when refresh fails", async () => {
    setAccessToken("stale");
    const onLost = vi.fn();
    setSessionLostHandler(onLost);
    mockFetch({
      "POST /auth/refresh": () => ({ status: 401, body: {} }),
      "GET /workspaces": () => ({ status: 401, body: { detail: "Invalid or expired token." } }),
    });

    await expect(listWorkspaces()).rejects.toEqual(new ApiError(401, "Invalid or expired token."));
    expect(onLost).toHaveBeenCalledOnce();
    expect(getAccessToken()).toBeNull();
  });

  it("surfaces validation messages", async () => {
    mockFetch({
      "GET /workspaces": () => ({
        status: 422,
        body: { detail: [{ loc: ["body", "name"], msg: "String should have at least 1 character" }] },
      }),
    });
    await expect(listWorkspaces()).rejects.toThrow("String should have at least 1 character");
  });
});
