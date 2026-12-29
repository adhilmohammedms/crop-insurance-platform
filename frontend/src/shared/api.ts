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
    return this.status === 0 || this.status === 429 || this.status >= 500;
  }
}

const NO_NETWORK = "No internet connection. Please check your network and try again.";
let onLoginNeeded: (() => void) | null = null;
export const setLoginHandler = (handler: () => void) => (onLoginNeeded = handler);

function toError(status: number, text: string): ApiError {
  try {
    const { code, message, field, ...extra } = JSON.parse(text).error;
    if (status === 401 && code === "login_needed") onLoginNeeded?.();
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
      headers: { "x-crop-app": "1", ...(options.body === undefined ? {} : { "content-type": "application/json" }) },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: "same-origin",
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError(0, "offline", NO_NETWORK);
  }
  const text = await response.text();
  if (!response.ok) throw toError(response.status, text);
  return (text ? JSON.parse(text) : undefined) as T;
}

/** Upload with progress (fetch cannot report it). */
export function upload<T>(path: string, form: FormData, onProgress?: (share: number) => void, signal?: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", "/api" + path);
    request.setRequestHeader("x-crop-app", "1");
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
