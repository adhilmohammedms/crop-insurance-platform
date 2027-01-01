/**
 * The claim a farmer is filling in.
 *
 * Every change is saved on the phone at once, photos included. Photos are uploaded in the background and
 * tried again when the network comes back. "Send" also works without internet: the claim is then sent as
 * soon as the app is open and online. Fixed keys make sure that nothing arrives twice.
 *
 * The phone keeps its copy of every picture until the claim has arrived, because the server deletes
 * pictures that nobody used for a month. A draft is open in one window at a time (the newest one).
 */
import { api, ApiError, newKey, upload } from "../shared/api";
import type { Claim, ImageType, Picture, Scan } from "../shared/types";
import * as store from "./store";

export type Outline = [number, number][] | null;
export type DraftFile = {
  key: string; kind: "photo" | "aerial"; image_type: ImageType | null; name: string; size: number;
  server?: Picture; error?: string; retry?: boolean; reused?: boolean; again?: boolean; scan?: string; outline?: Outline;
};
export type Draft = {
  slot: string; key: string; step: number; policy_id: string; crop: string; cause: string; date: string; time: string; description: string;
  previous_code: string | null; files: DraftFile[]; send: boolean; problem?: { message: string; field?: string; code: string; claim?: string }; updated: number;
};
/** reason: what the server said, if it is not the internet that is missing */
export type Live = { progress: Record<string, number>; waiting: boolean; reason?: string; sending: boolean; saved: boolean; elsewhere: boolean };

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const temporary = (error: unknown) => !(error instanceof ApiError) || error.temporary || error.status === 401;
const loggedOut = (error: unknown) => error instanceof ApiError && error.status === 401;
const GONE = "This picture is no longer on the phone. Please add it again.";

/** What happens to a claim that was sent while no form was open. Set by the frame of the app. */
export type Background = { sent: (claim: Claim) => void; refused: (draft: Draft) => void };
let background: Background | null = null;
export const inBackground = (handler: Background | null) => { background = handler; };
const watchers = new Set<() => void>();
/** Calls the listener when a draft was sent, refused or deleted. */
export const watchDrafts = (listener: () => void) => { watchers.add(listener); return () => { watchers.delete(listener); }; };
const changed = () => watchers.forEach((w) => w());

export function emptyDraft(slot: string, start: Partial<Draft> = {}): Draft {
  return { slot, key: newKey(), step: 0, policy_id: "", crop: "", cause: "", date: "", time: "", description: "", previous_code: null, files: [], send: false, updated: Date.now(), ...start };
}
/** true once there is something worth keeping */
export const started = (d: Draft) => !!(d.policy_id || d.cause || d.description || d.files.length);

export class DraftKeeper {
  draft: Draft;
  live: Live = { progress: {}, waiting: false, sending: false, saved: true, elsewhere: false };
  /** set by an open form: called once when the claim has arrived at the server */
  onSent: ((claim: Claim) => void) | null = null;
  private farmer: string;
  private listeners = new Set<() => void>();
  private running = false;
  private closed = false;
  private wake: (() => void) | null = null;
  private stops = new Map<string, AbortController>();
  private unsaved = new Set<string>();             // pictures for which the phone had no room
  private release: () => void;

  constructor(farmer: string, draft: Draft, release: () => void = () => undefined) {
    this.farmer = farmer;
    this.draft = draft;
    this.release = release;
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
    void store.put(name, this.draft).then((stored) => {
      const saved = stored && !this.draft.files.some((f) => !f.server && this.unsaved.has(f.key));
      if (saved !== this.live.saved) { this.live = { ...this.live, saved }; this.tell(); }
    });
  }
  private file(key: string, change: Partial<DraftFile>) {
    if (this.draft.files.some((f) => f.key === key)) this.update({ files: this.draft.files.map((f) => (f.key === key ? { ...f, ...change } : f)) });
  }

  async add(blob: File, kind: "photo" | "aerial", image_type: ImageType | null = null) {
    const file: DraftFile = { key: newKey(), kind, image_type, name: blob.name, size: blob.size };
    void navigator.storage?.persist?.().catch(() => undefined);      // asks the browser not to clean up our pictures
    if (!(await store.put("blob:" + file.key, blob))) this.unsaved.add(file.key);
    this.update({ files: [...this.draft.files, file], problem: undefined });
    void this.work();
  }

  /** The other kind of aerial image was chosen by mistake. */
  async retype(key: string, image_type: ImageType) {
    const file = this.draft.files.find((f) => f.key === key);
    const blob = await store.get<Blob>("blob:" + key);
    if (!file) return;
    if (!blob) return this.file(key, { error: GONE });
    await this.drop(key);
    await this.add(new File([blob], file.name, { type: blob.type }), "aerial", image_type);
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
          else if (this.draft.files.some((f) => f.error)) { this.update({ send: false, problem: { code: "file", field: "files", message: "One picture could not be sent. Please remove it or try again." } }); this.refused(); break; }
          else if (await this.submit()) break;
          pause = 2000;
          this.waiting(false);
        } catch (error) {
          if ((error as Error).name === "AbortError") continue;
          if (!temporary(error)) throw error;
          if (loggedOut(error)) break;               // goes on after logging in again
          this.waiting(true, error instanceof ApiError && error.status ? error.message : undefined);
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
  private waiting(value: boolean, reason?: string) {
    if (this.live.waiting !== value || this.live.reason !== reason) { this.live = { ...this.live, waiting: value, reason }; this.tell(); }
  }

  private async uploadOne(file: DraftFile) {
    const blob = await store.get<Blob>("blob:" + file.key);
    if (!blob) return this.file(file.key, { error: GONE });
    const form = new FormData();
    form.append("kind", file.kind);
    if (file.image_type) form.append("image_type", file.image_type);
    form.append("client_key", file.key);
    form.append("file", blob, file.name || "photo.jpg");
    const stop = new AbortController();
    this.stops.set(file.key, stop);
    try {
      const server = await upload<Picture>("/farmer/files", form, (share) => {
        this.live = { ...this.live, waiting: false, reason: undefined, progress: { ...this.live.progress, [file.key]: share } };
        this.tell();
      }, stop.signal);
      if (!this.draft.files.some((f) => f.key === file.key)) return void api(`/farmer/files/${server.id}`, { method: "DELETE" }).catch(() => undefined);
      this.file(file.key, { server });
      if (file.kind === "aerial" && this.draft.cause === "flood") await this.scan(file.key, file.outline ?? null).catch(() => undefined);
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
      (this.onSent ?? background?.sent)?.(claim);
      return true;
    } catch (error) {
      if (temporary(error)) throw error;
      const known = error as ApiError;
      if (known.code === "file_missing" && (await this.sendAgain(known.extra.missing as string[] | undefined))) return false;
      this.update({ send: false, problem: { message: known.message, field: known.field, code: known.code, claim: known.extra.claim as string | undefined } });
      this.refused();
      return true;
    } finally {
      this.live = { ...this.live, sending: false };
      this.tell();
    }
  }

  private refused() {
    if (!this.onSent) background?.refused(this.draft);
    changed();
  }

  /** The server no longer has some pictures: upload them once more from the phone. */
  private async sendAgain(missing: string[] = []): Promise<boolean> {
    const files = this.draft.files.filter((f) => f.server && missing.includes(f.server.id));
    for (const f of files) {
      const blob = f.again ? undefined : await store.get<Blob>("blob:" + f.key);
      if (!blob) { this.file(f.key, { server: undefined, scan: undefined, reused: undefined, error: GONE }); continue; }
      const key = newKey();                          // a new picture for the server
      if (!(await store.put("blob:" + key, blob))) this.unsaved.add(key);
      this.file(f.key, { key, server: undefined, scan: undefined, again: true });
      await store.remove("blob:" + f.key);
    }
    return files.length > 0;
  }

  stop() {
    this.closed = true;
    this.stops.forEach((s) => s.abort());
    this.wake?.();
    forget(this);
    this.release();
  }
  /** The same draft was opened in a newer window, which goes on with it. */
  takenOver() {
    if (this.closed) return;
    this.stop();
    this.live = { ...this.live, elsewhere: true };
    this.tell();
  }

  /** Forget this draft. Pictures that already arrived are deleted on the server too, unless they are part of a claim. */
  async discard(deleteUploads = true) {
    this.stop();
    await store.remove(DraftKeeper.name(this.farmer, this.draft.slot));
    for (const f of this.draft.files) {
      await store.remove("blob:" + f.key);
      if (deleteUploads && f.server && !f.reused) await api(`/farmer/files/${f.server.id}`, { method: "DELETE" }).catch(() => undefined);
    }
    changed();
  }
}

/** One window at a time works on a draft. `steal`: the newest window takes it, the older one is told. null: another window has it. */
function hold(name: string, steal: boolean, lost: () => void): Promise<(() => void) | null> {
  const locks = navigator.locks as LockManager | undefined;        // missing on a plain http address
  if (!locks) return Promise.resolve(() => undefined);
  return new Promise((resolve) => {
    locks.request(name, steal ? { steal: true } : { ifAvailable: true }, (lock) => {
      if (!lock) return resolve(null);
      return new Promise<void>((release) => resolve(release));
    }).catch(() => { lost(); resolve(() => undefined); });
  });
}

/** One keeper per draft for as long as the app is open, so that uploads go on when the farmer looks at another page. */
const keepers = new Map<string, DraftKeeper>();
export async function openDraft(farmer: string, slot: string, fresh: () => Draft): Promise<DraftKeeper> {
  return (await start(farmer, slot, fresh, true))!;
}
/** Goes on with drafts that were waiting to be sent, unless another window does that already. */
export async function sendWaiting(farmer: string) {
  for (const d of await DraftKeeper.all(farmer)) if (d.send) await start(farmer, d.slot, () => d, false);
}

async function start(farmer: string, slot: string, fresh: () => Draft, steal: boolean): Promise<DraftKeeper | null> {
  const name = DraftKeeper.name(farmer, slot);
  const known = keepers.get(name);
  if (known) { void known.work(); return known; }
  let keeper: DraftKeeper | undefined, lost = false;
  const release = await hold(name, steal, () => { lost = true; keeper?.takenOver(); });
  if (!release) return null;
  keeper = new DraftKeeper(farmer, (await DraftKeeper.load(farmer, slot)) ?? fresh(), release);
  const other = keepers.get(name);                  // opened twice at the same moment in this window
  if (other) { release(); void other.work(); return other; }
  keepers.set(name, keeper);
  if (lost) keeper.takenOver(); else void keeper.work();
  return keeper;
}
export function forget(keeper: DraftKeeper) {
  for (const [name, k] of keepers) if (k === keeper) keepers.delete(name);
}
/** After logging out: nothing is sent any more, but the drafts stay saved for the next login. */
export function closeAll() {
  [...keepers.values()].forEach((k) => k.stop());
}
if (typeof window !== "undefined") window.addEventListener("online", () => keepers.forEach((k) => void k.work()));
