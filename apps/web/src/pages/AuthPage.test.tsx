import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import { getAccessToken, setAccessToken } from "../lib/api";
import { mockFetch, tokens } from "../test/fetchMock";

function renderAt(path: string) {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }} initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function fill(label: RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("auth flow", () => {
  it("sends anonymous visitors to sign-in", async () => {
    mockFetch({ "POST /auth/refresh": () => ({ status: 401, body: { detail: "expired" } }) });
    renderAt("/");
    expect(await screen.findByRole("heading", { name: "Sign in to ResearchLens" })).toBeVisible();
  });

  it("restores a session from the refresh cookie", async () => {
    mockFetch({
      "POST /auth/refresh": () => ({ body: tokens("restored") }),
      "GET /workspaces": () => ({ body: [] }),
    });
    renderAt("/");
    expect(await screen.findByRole("heading", { name: "Workspaces" })).toBeVisible();
    expect(getAccessToken()).toBe("restored");
  });

  it("signs in and lands on the dashboard", async () => {
    const fetchMock = mockFetch({
      "POST /auth/refresh": () => ({ status: 401, body: {} }),
      "POST /auth/login": () => ({ body: tokens("fresh") }),
      "GET /workspaces": () => ({ body: [] }),
    });
    renderAt("/login");
    await screen.findByRole("heading", { name: "Sign in to ResearchLens" });

    fill(/Email/, "ada@example.com");
    fill(/Password/, "correct horse");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("heading", { name: "Workspaces" })).toBeVisible();
    expect(getAccessToken()).toBe("fresh");
    const loginCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/auth/login"));
    expect(JSON.parse(String(loginCall?.[1]?.body))).toEqual({
      email: "ada@example.com",
      password: "correct horse",
    });
    // The workspace list went out with the new bearer token.
    const listCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/workspaces"));
    expect(new Headers(listCall?.[1]?.headers).get("Authorization")).toBe("Bearer fresh");
  });

  it("shows the server's message when sign-in fails", async () => {
    mockFetch({
      "POST /auth/refresh": () => ({ status: 401, body: {} }),
      "POST /auth/login": () => ({ status: 401, body: { detail: "Incorrect email or password." } }),
    });
    renderAt("/login");
    await screen.findByRole("heading", { name: "Sign in to ResearchLens" });
    fill(/Email/, "ada@example.com");
    fill(/Password/, "wrong");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
  });

  it("checks password length before signing up", async () => {
    const fetchMock = mockFetch({ "POST /auth/refresh": () => ({ status: 401, body: {} }) });
    renderAt("/signup");
    await screen.findByRole("heading", { name: "Create your account" });
    fill(/Email/, "ada@example.com");
    fill(/Password/, "short");
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("at least 8 characters");
    expect(fetchMock).toHaveBeenCalledTimes(1); // only the session check
  });
});
