import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { api, ApiError, setLoginHandler } from "./api";
import { Logo } from "./parcels";
import { LoaderCircle } from "lucide-react";
import { Problem } from "./ui";

type Session<U> = { user: U | null; expired: boolean; signIn: (user: U) => Promise<void>; signOut: () => Promise<void> };
const SessionContext = createContext<Session<never> | null>(null);
export function useSession<U>(): Session<U> {
  return useContext(SessionContext) as unknown as Session<U>;
}

type Props<U> = { area: "farmer" | "officer"; onUser?: (user: U) => Promise<void>; onSignOut?: () => Promise<void>; children: ReactNode };

/** `onUser` runs before the first page of a person is shown, `onSignOut` when they leave. */
export function SessionProvider<U extends { id: string }>({ area, onUser, onSignOut, children }: Props<U>) {
  const [state, setState] = useState<{ user: U | null; expired: boolean; loading: boolean; error: unknown }>({ user: null, expired: false, loading: true, error: null });
  const queries = useQueryClient();
  const load = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: null }));
    api<Record<string, U>>(`/${area}/me`).then(async (r) => { await onUser?.(r[area]); return r[area]; }).then(
      (user) => setState({ user, expired: false, loading: false, error: null }),
      (error) => setState((s) => ({ user: null, expired: s.expired, loading: false, error: error instanceof ApiError && error.status === 401 ? null : error })),
    );
  }, [area, onUser]);
  useEffect(load, [load]);
  // a login that ran out sends the person to the login page; what they typed stays
  useEffect(() => {
    setLoginHandler((code) => {
      if (code === "other_account") void startAgain(onSignOut);
      else setState((s) => (s.user ? { ...s, user: null, expired: true } : s));
    });
  }, [onSignOut]);
  // one browser has one login. If it changes in another window, this one must not go on showing the first person.
  const mine = useRef<string | null>(null);
  mine.current = state.user?.id ?? null;
  const others = useMemo(() => ("BroadcastChannel" in window ? new BroadcastChannel(`cropshield-${area}`) : null), [area]);
  useEffect(() => {
    if (others) others.onmessage = (e) => { if (mine.current && e.data !== mine.current) void startAgain(e.data ? onSignOut : undefined); };
  }, [others, onSignOut]);
  const signOut = useCallback(async () => {
    await api(`/${area}/logout`, { method: "POST" });
    await onSignOut?.();
    others?.postMessage(null);
    queries.clear();
    setState({ user: null, expired: false, loading: false, error: null });
  }, [area, onSignOut, others, queries]);
  const signIn = useCallback(async (user: U) => {
    await onUser?.(user);
    others?.postMessage(user.id);
    queries.clear();
    setState({ user, expired: false, loading: false, error: null });
  }, [onUser, others, queries]);
  const value = useMemo(() => ({ user: state.user, expired: state.expired, signIn, signOut }), [state.user, state.expired, signIn, signOut]);
  if (state.loading) return <Splash />;
  if (state.error) return <main style={{ margin: "auto" }}><Problem error={state.error} retry={load} /></main>;
  return <SessionContext value={value as unknown as Session<never>}>{children}</SessionContext>;
}

async function startAgain(forget?: () => Promise<void>) {
  await forget?.();
  location.reload();
}

export const Splash = () => (
  <div role="status" style={{ margin: "auto", display: "grid", justifyItems: "center", gap: 16, color: "var(--field-700)" }}>
    <span style={{ width: 64 }}><Logo /></span>
    <LoaderCircle className="spin" aria-hidden />
    <span className="sr">Loading…</span>
  </div>
);

/** Pages behind a login. After logging in, the person comes back to the page they wanted. `first` is shown to visitors who only opened the website. */
export function LoginNeeded({ first }: { first?: string }) {
  const { user, expired } = useSession();
  const { pathname, search } = useLocation();
  if (!user && first && pathname === "/" && !expired) return <Navigate to={first} replace />;
  return user ? <Outlet /> : <Navigate to="/login" replace state={{ next: pathname + search }} />;
}
export function GuestOnly() {
  const { user } = useSession();
  const next = (useLocation().state as { next?: string } | null)?.next ?? "/";
  return user ? <Navigate to={next} replace /> : <Outlet />;
}
