import { useQuery } from "@tanstack/react-query";
import { api } from "../shared/api";
import type { Claim, ClaimRow, Home, Note, Options } from "../shared/types";

const get = <T,>(path: string) => ({ signal }: { signal: AbortSignal }) => api<T>(path, { signal });

export const useOptions = () => useQuery({ queryKey: ["options"], queryFn: get<Options>("/public/options"), staleTime: 60 * 60_000 });
export const useHome = () => useQuery({ queryKey: ["home"], queryFn: get<Home>("/farmer/home") });
export const useClaims = () => useQuery({
  queryKey: ["claims"], queryFn: get<{ claims: ClaimRow[] }>("/farmer/claims"),
  refetchInterval: (q) => (q.state.data?.claims.some((c) => c.chain_state === "waiting") ? 4000 : 30_000),
});
export const useClaim = (code: string) => useQuery({
  queryKey: ["claim", code], queryFn: get<Claim>(`/farmer/claims/${encodeURIComponent(code)}`),
  refetchInterval: (q) => {
    const c = q.state.data;
    return c && (c.chain_state === "waiting" || c.deciding || c.scans.some((s) => s.state === "queued" || s.state === "running")) ? 2500 : 15_000;
  },
});
export const useNotes = () => useQuery({ queryKey: ["notes"], queryFn: get<{ unread: number; items: Note[] }>("/farmer/notifications"), refetchInterval: 20_000 });
