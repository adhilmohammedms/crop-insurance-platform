/**
 * The claim a farmer is filling in.
 *
 * Every change is saved on the phone at once, photos included. Photos are uploaded in the background and
 * tried again when the network comes back. "Send" also works without internet: the claim is then sent as
 * soon as the app is open and online. Fixed keys make sure that nothing arrives twice.
 */
import { api, ApiError, newKey, upload } from "../shared/api";
import type { Claim, ImageType, Picture, Scan } from "../shared/types";
import * as store from "./store";

export type Outline = [number, number][] | null;
export type DraftFile = {
  key: string; kind: "photo" | "aerial"; image_type: ImageType | null; name: string; size: number;
  server?: Picture; error?: string; retry?: boolean; reused?: boolean; scan?: string; outline?: Outline;
};
export type Draft = {
  slot: string; key: string; step: number; policy_id: string; crop: string; cause: string; date: string; time: string; description: string;
  previous_code: string | null; files: DraftFile[]; send: boolean; problem?: { message: string; field?: string; code: string; claim?: string }; updated: number;
};
export type Live = { progress: Record<string, number>; waiting: boolean; sending: boolean; saved: boolean };

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const temporary = (error: unknown) => !(error instanceof ApiError) || error.temporary || error.status === 401;

export function emptyDraft(slot: string, start: Partial<Draft> = {}): Draft {
  return { slot, key: newKey(), step: 0, policy_id: "", crop: "", cause: "", date: "", time: "", description: "", previous_code: null, files: [], send: false, updated: Date.now(), ...start };
}
/** true once there is something worth keeping */
export const started = (d: Draft) => !!(d.policy_id || d.cause || d.description || d.files.length);

export class DraftKeeper {
  draft: Draft;
  live: Live = { progress: {}, waiting: false, sending: false, saved: true };
  /** called once when the claim has arrived at the server */
  onSent: ((claim: Claim) => void) | null = null;
  private farmer: string;
  private listeners = new Set<() => void>();
  private running = false;
  private closed = false;
  private wake: (() => void) | null = null;
  private stops = new Map<string, AbortController>();

  constructor(farmer: string, draft: Draft) {
    this.farmer = farmer;
    this.draft = draft;
  }

  static name = (farmer: string, slot: string) => `draft:${farmer}:${slot}`;
  static async load(farmer: string, slot: string): Promise<Draft | undefined> {
    return store.get<Draft>(DraftKeeper.name(farmer, slot));
  }
  static async all(farmer: string): Promise<Draft[]> {
    const names = await store.keys(`draft:${farmer}:`);
    return (await Promise.all(names.map((n) => store.get<Draft>(n)))).filter((d): d is Draft => !!d && started(d)).sort((a, b) => b.updated - a.updated);
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  private snapshot: { draft: Draft; live: Live } | null = null;
  state = () => (this.snapshot ??= { draft: this.draft, live: this.live });
  private tell() {
    this.snapshot = null;
    this.listeners.forEach((l) => l());
  }

  update(change: Partial<Draft>) {
    this.draft = { ...this.draft, ...change, updated: Date.now() };
    this.save();
    this.tell();
  }
  private save() {
    if (this.closed) return;
    const name = DraftKeeper.name(this.farmer, this.draft.slot);
    void store.put(name, this.draft).then((saved) => {
      if (saved !== this.live.saved) { this.live = { ...this.live, saved }; this.tell(); }
    });
  }
  private file(key: string, change: Partial<DraftFile>) {
    if (this.draft.files.some((f) => f.key === key)) this.update({ files: this.draft.files.map((f) => (f.key === key ? { ...f, ...change } : f)) });
  }

  async add(blob: File, kind: "photo" | "aerial", image_type: ImageType | null = null) {
    const file: DraftFile = { key: newKey(), kind, image_type, name: blob.name, size: blob.size };
    await store.put("blob:" + file.key, blob);
    this.update({ files: [...this.draft.files, file], problem: undefined });
    void this.work();
  }

  async drop(key: string) {
    const file = this.draft.files.find((f) => f.key === key);
    this.stops.get(key)?.abort();
    this.update({ files: this.draft.files.filter((f) => f.key !== key), problem: undefined });
    await store.remove("blob:" + key);
    if (file?.server && !file.reused) await api(`/farmer/files/${file.server.id}`, { method: "DELETE" }).catch(() => undefined);
  }

  retry(key?: string) {
    for (const f of this.draft.files) if (f.error && (!key || f.key === key)) this.file(f.key, { error: undefined, retry: false });
    void this.work();
  }

  send() {
    this.update({ send: true, problem: undefined });
    void this.work();
  }
  cancelSend() {
    if (!this.live.sending) this.update({ send: false });
  }

  /** Starts the flood check for an uploaded aerial image. */
  async scan(key: string, outline: Outline) {
    const file = this.draft.files.find((f) => f.key === key);
    if (!file?.server) return;
    const scan = await api<Scan>(`/farmer/files/${file.server.id}/scan`, { body: { outline } });
    this.file(key, { scan: scan.id, outline });
  }

  /** Uploads what is missing, then sends the claim if the farmer pressed "Send". Only one runs at a time. */
  async work() {
    if (this.running || this.closed) return this.wake?.();
    this.running = true;
    let pause = 2000;
    try {
      while (!this.closed) {
        const next = this.draft.files.find((f) => !f.server && !f.error);
        if (!next && !this.draft.send) break;
        try {
          if (next) await this.uploadOne(next);
          else if (this.draft.files.some((f) => f.error)) { this.update({ send: false, problem: { code: "file", field: "files", message: "One picture could not be sent. Please remove it or try again." } }); break; }
          else if (await this.submit()) break;
          pause = 2000;
          this.waiting(false);
        } catch (error) {
          if ((error as Error).name === "AbortError") continue;
          if (!temporary(error)) throw error;
          this.waiting(true);
          await Promise.race([wait(pause), new Promise<void>((r) => (this.wake = r))]);
          this.wake = null;
          pause = Math.min(pause * 1.7, 30_000);
        }
      }
    } finally {
      this.running = false;
      this.waiting(false);
    }
  }
  private waiting(value: boolean) {
    if (this.live.waiting !== value) { this.live = { ...this.live, waiting: value }; this.tell(); }
  }

  private async uploadOne(file: DraftFile) {
    const blob = await store.get<Blob>("blob:" + file.key);
    if (!blob) return this.file(file.key, { error: "This picture is no longer on the phone. Please add it again." });
    const form = new FormData();
    form.append("kind", file.kind);
    if (file.image_type) form.append("image_type", file.image_type);
    form.append("client_key", file.key);
    form.append("file", blob, file.name || "photo.jpg");
    const stop = new AbortController();
    this.stops.set(file.key, stop);
    try {
      const server = await upload<Picture>("/farmer/files", form, (share) => {
        this.live = { ...this.live, waiting: false, progress: { ...this.live.progress, [file.key]: share } };
        this.tell();
      }, stop.signal);
      if (!this.draft.files.some((f) => f.key === file.key)) return void api(`/farmer/files/${server.id}`, { method: "DELETE" }).catch(() => undefined);
      this.file(file.key, { server });
      void store.remove("blob:" + file.key);
      if (file.kind === "aerial" && this.draft.cause === "flood") await this.scan(file.key, null).catch(() => undefined);
    } catch (error) {
      if ((error as Error).name === "AbortError" || temporary(error)) throw error;
      this.file(file.key, { error: (error as Error).message });
    } finally {
      this.stops.delete(file.key);
    }
  }

  private async submit(): Promise<boolean> {
    const d = this.draft;
    this.live = { ...this.live, sending: true };
    this.tell();
    try {
      const claim = await api<Claim>("/farmer/claims", {
        body: {
          key: d.key, policy_id: d.policy_id, crop: d.crop, cause: d.cause, damage_at: `${d.date}T${d.time}:00+05:30`, description: d.description,
          files: d.files.map((f) => f.server!.id), previous_code: d.previous_code,
        },
      });
      await this.discard(false);
      this.onSent?.(claim);
      return true;
    } catch (error) {
      if (temporary(error)) throw error;
      const known = error as ApiError;
      this.update({ send: false, problem: { message: known.message, field: known.field, code: known.code, claim: known.extra.claim as string | undefined } });
      return true;
    } finally {
      this.live = { ...this.live, sending: false };
      this.tell();
    }
  }

  stop() {
    this.closed = true;
    this.stops.forEach((s) => s.abort());
    this.wake?.();
  }

  /** Forget this draft. Pictures that already arrived are deleted on the server too, unless they are part of a claim. */
  async discard(deleteUploads = true) {
    this.stop();
    await store.remove(DraftKeeper.name(this.farmer, this.draft.slot));
    for (const f of this.draft.files) {
      await store.remove("blob:" + f.key);
      if (deleteUploads && f.server && !f.reused) await api(`/farmer/files/${f.server.id}`, { method: "DELETE" }).catch(() => undefined);
    }
  }
}

/** One keeper per draft for as long as the app is open, so that uploads go on when the farmer looks at another page. */
const keepers = new Map<string, DraftKeeper>();
export async function openDraft(farmer: string, slot: string, fresh: () => Draft): Promise<DraftKeeper> {
  const name = DraftKeeper.name(farmer, slot);
  const known = keepers.get(name);
  if (known) return known;
  const draft = (await DraftKeeper.load(farmer, slot)) ?? fresh();
  const again = keepers.get(name);                  // opened twice at the same moment
  if (again) return again;
  const keeper = new DraftKeeper(farmer, draft);
  keepers.set(name, keeper);
  void keeper.work();
  return keeper;
}
export function forget(keeper: DraftKeeper) {
  for (const [name, k] of keepers) if (k === keeper) keepers.delete(name);
}
/** After logging out: nothing is sent any more, but the drafts stay saved for the next login. */
export function closeAll() {
  keepers.forEach((k) => k.stop());
  keepers.clear();
}
if (typeof window !== "undefined") window.addEventListener("online", () => keepers.forEach((k) => void k.work()));
