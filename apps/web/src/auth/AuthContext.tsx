import { createContext, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import * as api from "../lib/api";
import type { User } from "../lib/api";

type AuthState =
  | { status: "loading"; user: null }
  | { status: "anonymous"; user: null }
  | { status: "authenticated"; user: User };

export interface AuthContextValue {
  state: AuthState;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string, displayName?: string) => Promise<void>;
  logout: () => Promise<void>;
}

// eslint-disable-next-line react-refresh/only-export-components
export const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading", user: null });

  // Restore the session from the refresh cookie on load: the access token
  // lives in memory only, so a reload always starts here.
  useEffect(() => {
    let cancelled = false;
    api
      .refreshSession()
      .catch(() => null)
      .then((tokens) => {
        if (cancelled) return;
        setState(
          tokens
            ? { status: "authenticated", user: tokens.user }
            : { status: "anonymous", user: null },
        );
      });
    api.setSessionLostHandler(() => setState({ status: "anonymous", user: null }));
    return () => {
      cancelled = true;
      api.setSessionLostHandler(null);
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const tokens = await api.login(email, password);
    setState({ status: "authenticated", user: tokens.user });
  }, []);

  const signup = useCallback(async (email: string, password: string, displayName?: string) => {
    const tokens = await api.signup(email, password, displayName);
    setState({ status: "authenticated", user: tokens.user });
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setState({ status: "anonymous", user: null });
    }
  }, []);

  const value = useMemo(() => ({ state, login, signup, logout }), [state, login, signup, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
