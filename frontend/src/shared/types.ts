export type Product = { code: string; name: string; summary: string; causes: string[]; crops: string[]; cover_per_hectare: number; premium_per_hectare: number; trigger_percent: number; duration_days: number };
export type Options = {
  crops: Record<string, string>; causes: Record<string, string>; reasons: Record<string, string>; states: string[]; products: Product[];
  limits: { photo_mb: number; aerial_mb: number; photos: number; claim_window_days: number }; demo: boolean;
};
export type Plot = { id: string; code: string; name: string; survey_number: string; crop: string; area_hectares: number; village: string; latitude: number | null; longitude: number | null };
export type FarmerInfo = { id: string; code: string; name: string; phone: string; village: string; district: string; state: string; account_name: string; account_number: string; bank_code: string };
export type ChainNote = { state: "waiting" | "recorded" | "failed"; tx: string | null; at: string | null };
export type Policy = {
  id: string; code: string; product: Product; plot: Plot; sum_insured: number; premium: number; used: number; remaining: number; trigger_percent: number;
  start_date: string; end_date: string; status: "active" | "upcoming" | "ended"; chain: ChainNote;
};
export type Home = { farmer: FarmerInfo; plots: Plot[]; policies: Policy[]; claims: { pending: number; approved: number; rejected: number } };
export type ImageType = "infrared" | "colour";
export type Picture = { id: string; kind: "photo" | "aerial"; image_type: ImageType | null; width: number; height: number; size: number; taken_at: string | null; has_location: boolean; wrong_type: boolean; preview: string; thumb: string; original: string };
export type ScanNote = { code: string; severity: "review" | "info"; message: string };
export type Scan = {
  id: string; file_id: string; state: "queued" | "running" | "done" | "failed"; progress: number; message: string | null; outline: [number, number][] | null;
  created_at: string; finished_at: string | null; flood_percent?: number | null; range?: [number, number]; notes?: ScanNote[]; photo?: string; map?: string;
  width?: number; height?: number; test_model?: boolean; flood_area_hectares?: number; crop_area_hectares?: number; seconds?: number; model_version?: string;
};
export type Status = "pending" | "processing" | "approved" | "rejected";
export type ClaimRow = {
  code: string; status: Status; crop: string; crop_name: string; cause: string; cause_name: string; plot_name: string; plot_code: string; policy_code: string; product_name: string;
  damage_at: string; submitted_at: string; damage_percent: number | null; chain_state: ChainNote["state"]; amount: number | null; decided_at: string | null; checking: boolean; test_model: boolean;
};
export type Decision = {
  kind: "approve" | "reject"; at: string; tx: string; amount?: number; transaction_number?: string; to_name?: string; from?: string;
  reason_type?: string; reason?: string; reason_text?: string;
};
export type Claim = ClaimRow & {
  description: string; account: string; account_name: string; policy: Policy; plot: Plot; files: Picture[]; scans: Scan[]; previous_code: string | null; corrected_by: string | null;
  chain: ChainNote; deciding: boolean; decision?: Decision;
};
export type Check = { code: string; status: "ok" | "warning" | "info"; title: string; detail: string };
export type OfficerClaim = Claim & {
  farmer: FarmerInfo; checks: Check[]; evidence_version: string; account_number: string; bank_code: string; trigger: { percent: number; reached: boolean | null };
  cause_covered: boolean; remaining: number; decision_by?: string; waiting_decision?: { kind: "approve" | "reject"; amount: number | null; transaction_number: string | null; at: string };
  other_claims: ClaimRow[]; not_recorded: string | null;
};
export type OfficerRow = ClaimRow & { farmer_name: string; farmer_code: string; village: string; warnings: number; photos: number; trigger_percent: number };
export type Verify = { state: "matches" | "changed" | "waiting"; message: string; rows: { label: string; database: string; blockchain: string; same: boolean }[]; changed?: string[]; checked_at?: string };
export type Note = { id: string; kind: string; title: string; body: string; claim: string | null; at: string; read: boolean };
