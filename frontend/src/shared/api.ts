/** All requests to the server. Errors always carry a message that can be shown as it is. */

export class ApiError extends Error {
  status: number;
  code: string;
  field?: string;
  extra: Record<string, unknown>;
  constructor(status: number, code: string, message: string, field?: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.field = field;
    this.extra = extra;
  }
  /** worth trying again without changing anything */
  get temporary() {
    if (this.code === "too_many_files") return false;            // the farmer has to remove some first
    return this.status === 0 || this.status === 429 || this.status >= 500;
  }
}

const NO_NETWORK = "No internet connection. Please check your network and try again.";
let onLoginNeeded: ((code: "login_needed" | "other_account") => void) | null = null;
export const setLoginHandler = (handler: typeof onLoginNeeded) => (onLoginNeeded = handler);

/** The farmer this window works for. The server refuses if somebody else logged in on this phone in the meantime. */
let account: string | null = null;
export const setAccount = (id: string | null) => (account = id);
const headers = (): Record<string, string> => ({ "x-crop-app": "1", ...(account ? { "x-crop-farmer": account } : {}) });

/**
 * What is on the screen from an earlier time, because the service worker answered instead of the server.
 * One fresh answer does not make the others fresh: then everything on the page is asked for once more.
 */
const old = new Map<string, number>();
let turn = 0;                                            // what came first; a clock can show the same time twice
const watchers = new Set<() => void>();
export const savedAnswers = { now: () => old.size > 0, watch: (f: () => void) => { watchers.add(f); return () => { watchers.delete(f); }; } };
let refresh: (() => Promise<unknown>) | null = null;
let refreshed = 0;
export const setRefresh = (action: typeof refresh) => (refresh = action);
const REFRESH_PAUSE = 15_000;
function noteSource(path: string, response: Response) {
  const before = old.size > 0;
  const tell = (was: boolean) => { if (was !== old.size > 0) watchers.forEach((f) => f()); };
  if (response.headers.get("x-crop-saved") === "1") old.set(path, ++turn);
  else old.delete(path);
  tell(before);
  if (!old.size || old.has(path) || !refresh || Date.now() - refreshed < REFRESH_PAUSE) return;
  refreshed = Date.now();
  const start = ++turn;
  void refresh().catch(() => undefined).then(() => {
    const was = old.size > 0;
    for (const [name, at] of old) if (at < start) old.delete(name);        // of a page that is no longer open
    tell(was);
  });
}

function toError(status: number, text: string): ApiError {
  try {
    const { code, message, field, ...extra } = JSON.parse(text).error;
    if (status === 401 && (code === "login_needed" || code === "other_account")) onLoginNeeded?.(code);
    return new ApiError(status, code, message, field, extra);
  } catch {
    const message = status === 413 ? "This file is too large." : "The server is starting or busy. Please try again in a moment.";
    return new ApiError(status, status === 413 ? "file_too_large" : "server_busy", message);
  }
}

export async function api<T = void>(path: string, options: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api" + path, {
      method: options.method ?? (options.body === undefined ? "GET" : "POST"),
      headers: { ...headers(), ...(options.body === undefined ? {} : { "content-type": "application/json" }) },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: "same-origin",
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError(0, "offline", NO_NETWORK);
  }
  if (response.ok && !options.method && options.body === undefined) noteSource(path, response);
  const text = await response.text();
  if (!response.ok) throw toError(response.status, text);
  return (text ? JSON.parse(text) : undefined) as T;
}

/** Upload with progress (fetch cannot report it). */
export function upload<T>(path: string, form: FormData, onProgress?: (share: number) => void, signal?: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", "/api" + path);
    for (const [name, value] of Object.entries(headers())) request.setRequestHeader(name, value);
    request.timeout = 10 * 60_000;
    request.upload.onprogress = (event) => event.lengthComputable && onProgress?.(event.loaded / event.total);
    request.onload = () => (request.status < 300 ? resolve(JSON.parse(request.responseText)) : reject(toError(request.status, request.responseText)));
    request.onerror = request.ontimeout = () => reject(new ApiError(0, "offline", NO_NETWORK));
    request.onabort = () => reject(new DOMException("stopped", "AbortError"));
    signal?.addEventListener("abort", () => request.abort());
    request.send(form);
  });
}

/** randomUUID needs HTTPS or localhost; this also works on a plain http address in the local network. */
export function newKey(): string {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 15) | 64;
  b[8] = (b[8] & 63) | 128;
  const hex = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
