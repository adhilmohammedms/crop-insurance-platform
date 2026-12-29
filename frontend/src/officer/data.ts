import { useQuery } from "@tanstack/react-query";
import { api } from "../shared/api";
import type { ClaimRow, FarmerInfo, Note, OfficerClaim, OfficerRow, Options, Plot, Policy, Product } from "../shared/types";

const get = <T,>(path: string) => ({ signal }: { signal: AbortSignal }) => api<T>(path, { signal });

export type Overview = { products: (Product & { policies: number; farmers: number; insured: number; open_claims: number })[]; claims: { pending: number; approved: number; rejected: number }; paid: number };
export type SystemState = { chain: { state: "ready" | "starting" | "down" | "mismatch"; waiting: number; insurer_balance: number | null; problem: string | null }; model: { state: "ready" | "down"; infrared: boolean; colour: boolean } };
export type ProductPage = { product: Product; policies: (Policy & { farmer: FarmerInfo; claims: number; open_claims: number })[] };
export type FarmerPage = { farmer: FarmerInfo; plots: Plot[]; policies: Policy[]; claims: ClaimRow[] };

export const useOptions = () => useQuery({ queryKey: ["options"], queryFn: get<Options>("/public/options"), staleTime: 60 * 60_000 });
export const useOverview = () => useQuery({ queryKey: ["overview"], queryFn: get<Overview>("/officer/overview"), refetchInterval: 15_000 });
export const useSystem = () => useQuery({ queryKey: ["system"], queryFn: get<SystemState>("/officer/system"), refetchInterval: 15_000 });
export const useProduct = (code: string) => useQuery({ queryKey: ["product", code], queryFn: get<ProductPage>(`/officer/products/${encodeURIComponent(code)}`) });
export const useFarmer = (code: string) => useQuery({ queryKey: ["farmer", code], queryFn: get<FarmerPage>(`/officer/farmers/${encodeURIComponent(code)}`) });
export const useClaims = (status: string, q: string, page: number) => useQuery({
  queryKey: ["claims", status, q, page], queryFn: get<{ total: number; page: number; pages: number; claims: OfficerRow[] }>(`/officer/claims?${new URLSearchParams({ status, q, page: String(page) })}`),
  refetchInterval: 10_000, placeholderData: (old) => old,
});
export const active = (c: OfficerClaim) => c.scans.find((s) => s.state === "queued" || s.state === "running");
export const useClaim = (code: string) => useQuery({
  queryKey: ["claim", code], queryFn: get<OfficerClaim>(`/officer/claims/${encodeURIComponent(code)}`),
  refetchInterval: (q) => { const c = q.state.data; return c && (c.status === "processing" || c.chain_state === "waiting" || active(c)) ? 1500 : 15_000; },
});
export const useNotes = () => useQuery({ queryKey: ["notes"], queryFn: get<{ unread: number; items: Note[] }>("/officer/notifications"), refetchInterval: 15_000 });
