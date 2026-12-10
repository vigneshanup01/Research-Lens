import { Link, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/useAuth";

export function Layout() {
  const { state, logout } = useAuth();
  const navigate = useNavigate();
  const user = state.status === "authenticated" ? state.user : null;

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-3">
          <Link to="/" className="font-semibold tracking-tight text-slate-900">
            ResearchLens
          </Link>
          {user && (
            <div className="flex items-center gap-4 text-sm">
              <Link to="/status" className="text-slate-500 hover:text-slate-900">
                System
              </Link>
              <span className="text-slate-600">{user.display_name || user.email}</span>
              <button
                type="button"
                onClick={async () => {
                  await logout();
                  navigate("/login");
                }}
                className="rounded-md px-2 py-1 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              >
                Sign out
              </button>
            </div>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-6 py-10">
        <Outlet />
      </main>
    </div>
  );
}
