import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { api, ApiError, setLoginHandler } from "./api";
import { Logo } from "./parcels";
import { LoaderCircle } from "lucide-react";
import { Problem } from "./ui";

type Session<U> = { user: U | null; expired: boolean; signIn: (user: U) => void; signOut: () => Promise<void> };
const SessionContext = createContext<Session<never> | null>(null);
export function useSession<U>(): Session<U> {
  return useContext(SessionContext) as unknown as Session<U>;
}

export function SessionProvider<U>({ area, onSignOut, children }: { area: "farmer" | "officer"; onSignOut?: () => Promise<void> | void; children: ReactNode }) {
  const [state, setState] = useState<{ user: U | null; expired: boolean; loading: boolean; error: unknown }>({ user: null, expired: false, loading: true, error: null });
  const queries = useQueryClient();
  const load = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: null }));
    api<Record<string, U>>(`/${area}/me`).then(
      (r) => setState({ user: r[area], expired: false, loading: false, error: null }),
      (error) => setState((s) => ({ user: null, expired: s.expired, loading: false, error: error instanceof ApiError && error.status === 401 ? null : error })),
    );
  }, [area]);
  useEffect(load, [load]);
  // a login that ran out sends the person to the login page; what they typed stays
  useEffect(() => { setLoginHandler(() => setState((s) => (s.user ? { ...s, user: null, expired: true } : s))); }, []);
  const signOut = useCallback(async () => {
    await api(`/${area}/logout`, { method: "POST" });
    await onSignOut?.();
    queries.clear();
    setState({ user: null, expired: false, loading: false, error: null });
  }, [area, onSignOut, queries]);
  const signIn = useCallback((user: U) => {
    queries.clear();
    setState({ user, expired: false, loading: false, error: null });
  }, [queries]);
  const value = useMemo(() => ({ user: state.user, expired: state.expired, signIn, signOut }), [state.user, state.expired, signIn, signOut]);
  if (state.loading) return <Splash />;
  if (state.error) return <main style={{ margin: "auto" }}><Problem error={state.error} retry={load} /></main>;
  return <SessionContext value={value as unknown as Session<never>}>{children}</SessionContext>;
}

export const Splash = () => (
  <div role="status" style={{ margin: "auto", display: "grid", justifyItems: "center", gap: 16, color: "var(--field-700)" }}>
    <span style={{ width: 64 }}><Logo /></span>
    <LoaderCircle className="spin" aria-hidden />
    <span className="sr">Loading…</span>
  </div>
);

/** Pages behind a login. After logging in, the person comes back to the page they wanted. */
export function LoginNeeded() {
  const { user } = useSession();
  const { pathname, search } = useLocation();
  return user ? <Outlet /> : <Navigate to="/login" replace state={{ next: pathname + search }} />;
}
export function GuestOnly() {
  const { user } = useSession();
  const next = (useLocation().state as { next?: string } | null)?.next ?? "/";
  return user ? <Navigate to={next} replace /> : <Outlet />;
}
