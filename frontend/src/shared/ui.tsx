import {
  AlertTriangle, Check, CheckCircle2, ChevronLeft, CircleAlert, Clock, Eye, EyeOff, Info, LoaderCircle, Lock, RefreshCw, WifiOff, X, XCircle, type LucideIcon,
} from "lucide-react";
import {
  Component, createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, useSyncExternalStore, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode,
  type SelectHTMLAttributes, type TextareaHTMLAttributes,
} from "react";
import { Link, useNavigate } from "react-router";
import { ApiError, savedAnswers } from "./api";
import { SmallField } from "./parcels";
import type { ChainNote, Status } from "./types";

/* ---------------------------------------------------------------- buttons */

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { look?: "primary" | "accent" | "secondary" | "quiet" | "danger"; busy?: boolean; icon?: LucideIcon; size?: "big" | "compact"; block?: boolean };

export function Button({ look = "primary", busy, icon: Icon, size, block, children, disabled, className = "", ...rest }: ButtonProps) {
  return (
    <button type="button" {...rest} disabled={disabled || busy} aria-busy={busy || undefined} className={`btn ${look} ${size ?? ""} ${block ? "block" : ""} ${className}`}>
      {busy ? <LoaderCircle className="spin" size={20} aria-hidden /> : Icon && <Icon size={20} aria-hidden />}
      {children}
    </button>
  );
}

export function LinkButton({ to, look = "primary", icon: Icon, size, block, children }: { to: string; look?: ButtonProps["look"]; icon?: LucideIcon; size?: "big" | "compact"; block?: boolean; children: ReactNode }) {
  return <Link to={to} className={`btn ${look} ${size ?? ""} ${block ? "block" : ""}`}>{Icon && <Icon size={20} aria-hidden />}{children}</Link>;
}

/* ---------------------------------------------------------------- form fields */

type FieldProps = { label: string; hint?: ReactNode; error?: string; children: (ids: { id: string; "aria-describedby"?: string; "aria-invalid"?: true }) => ReactNode };

export function Field({ label, hint, error, children }: FieldProps) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {hint && <span className="hint" id={`${id}-hint`}>{hint}</span>}
      {children({ id, "aria-describedby": described, "aria-invalid": error ? true : undefined })}
      {error && <span className="error" id={`${id}-error`} role="alert"><CircleAlert size={16} aria-hidden />{error}</span>}
    </div>
  );
}

type Common = { label: string; hint?: ReactNode; error?: string };

export function TextInput({ label, hint, error, before, ...rest }: Common & { before?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(ids) => <div className="input-wrap">{before && <span className="before" aria-hidden>{before}</span>}<input className="input" {...rest} {...ids} /></div>}
    </Field>
  );
}

export function PasswordInput({ label, hint, error, ...rest }: Common & InputHTMLAttributes<HTMLInputElement>) {
  const [shown, setShown] = useState(false);
  return (
    <Field label={label} hint={hint} error={error}>
      {(ids) => (
        <div className="input-wrap">
          <input className="input" {...rest} {...ids} type={shown ? "text" : "password"} style={{ paddingRight: "3.4rem" }} />
          <button type="button" className="icon-btn" onClick={() => setShown(!shown)} aria-label={shown ? "Hide password" : "Show password"}>{shown ? <EyeOff size={20} /> : <Eye size={20} />}</button>
        </div>
      )}
    </Field>
  );
}

export function TextArea({ label, hint, error, ...rest }: Common & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <Field label={label} hint={hint} error={error}>{(ids) => <textarea className="input" {...rest} {...ids} />}</Field>;
}

export function Select({ label, hint, error, options, empty, ...rest }: Common & { options: [string, string][]; empty?: string } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(ids) => (
        <select className="input" {...rest} {...ids}>
          {empty !== undefined && <option value="" disabled>{empty}</option>}
          {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
      )}
    </Field>
  );
}

export function Tiles<T extends string>({ legend, name, value, onChange, children, error, width, hideLegend }: {
  legend: string; name: string; value: T | ""; onChange: (value: T) => void; error?: string; width?: string; hideLegend?: boolean;
  children: { value: T; title: string; body?: ReactNode; icon?: ReactNode; disabled?: boolean }[];
}) {
  const id = useId();
  return (
    <fieldset className="field" aria-describedby={error ? id : undefined}>
      <legend className={hideLegend ? "sr" : "legend"} style={{ marginBottom: hideLegend ? 0 : "0.5rem" }}>{legend}</legend>
      <div className="tiles" style={width ? ({ "--tile": width } as React.CSSProperties) : undefined}>
        {children.map((c) => (
          <label className="tile" key={c.value}>
            <input type="radio" name={name} value={c.value} checked={value === c.value} disabled={c.disabled} onChange={() => onChange(c.value)} />
            {c.icon}
            <strong>{c.title}</strong>
            {c.body}
            <Check className="tick" size={20} aria-hidden />
          </label>
        ))}
      </div>
      {error && <span className="error" id={id} role="alert"><CircleAlert size={16} aria-hidden />{error}</span>}
    </fieldset>
  );
}

/* ---------------------------------------------------------------- status */

const STATUS: Record<Status, [string, string, LucideIcon]> = {
  pending: ["Pending", "wait", Clock], processing: ["Being recorded", "info", LoaderCircle], approved: ["Approved", "ok", CheckCircle2], rejected: ["Rejected", "bad", XCircle],
};
export function StatusBadge({ status }: { status: Status }) {
  const [text, look, Icon] = STATUS[status];
  return <span className={`badge ${look}`}><Icon size={16} aria-hidden />{text}</span>;
}

export function ChainBadge({ state }: { state: ChainNote["state"] }) {
  if (state === "recorded") return <span className="badge ok outline"><Lock size={15} aria-hidden />On the blockchain</span>;
  if (state === "failed") return <span className="badge bad"><AlertTriangle size={15} aria-hidden />Not recorded</span>;
  return <span className="badge wait outline"><Clock size={15} aria-hidden />Waiting for the blockchain</span>;
}

export const Experimental = () => <span className="badge info outline">Experimental</span>;

/* ---------------------------------------------------------------- messages */

const NOTE_ICONS = { warn: AlertTriangle, info: Info, ok: CheckCircle2, wait: Clock, bad: AlertTriangle, calm: Info };
export function Notice({ look = "info", children, live }: { look?: keyof typeof NOTE_ICONS; children: ReactNode; live?: boolean }) {
  const Icon = NOTE_ICONS[look];
  return <div className={`note ${look}`} role={live ? (look === "bad" ? "alert" : "status") : undefined}><Icon size={20} aria-hidden /><div>{children}</div></div>;
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <div className="empty"><SmallField /><h3>{title}</h3>{children && <p>{children}</p>}{action}</div>;
}

export function Problem({ error, retry }: { error: unknown; retry?: () => void }) {
  const known = error instanceof ApiError ? error : null;
  const offline = known?.status === 0;
  return (
    <div className="empty" role="alert">
      {offline ? <WifiOff size={40} aria-hidden /> : <SmallField />}
      <h3>{offline ? "You are offline" : known?.status === 404 ? "Not found" : "This did not load"}</h3>
      <p>{known?.message ?? "Something went wrong. Please try again."}</p>
      {retry && known?.status !== 404 && <Button look="secondary" icon={RefreshCw} onClick={retry}>Try again</Button>}
    </div>
  );
}

/** If a page breaks in a way nobody expected, the person sees this and never an empty screen. Drafts are already saved. */
export class SafetyNet extends Component<{ children: ReactNode }, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError() { return { broken: true }; }
  render() {
    if (!this.state.broken) return this.props.children;
    return (
      <main className="empty" role="alert" style={{ margin: "auto" }}>
        <SmallField />
        <h1>Something went wrong</h1>
        <p>This page stopped working. What you filled in is saved.</p>
        <Button icon={RefreshCw} onClick={() => window.location.reload()}>Load the page again</Button>
      </main>
    );
  }
}

export function Skeleton({ height = 96, count = 1 }: { height?: number; count?: number }) {
  return <>{Array.from({ length: count }, (_, i) => <div key={i} className="skeleton" style={{ height }} aria-hidden />)}</>;
}

export function Loading({ children }: { children?: ReactNode }) {
  return <div className="stack" role="status"><span className="sr">Loading…</span>{children ?? <Skeleton count={3} />}</div>;
}

/** Shows the right state of a query: loading, error, or the page. Keeps old data on screen while refreshing. */
export function Load<T>({ query, children, skeleton }: { query: { data: T | undefined; error: unknown; refetch: () => unknown }; children: (data: T) => ReactNode; skeleton?: ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.error) return <Problem error={query.error} retry={() => query.refetch()} />;
  return <Loading>{skeleton}</Loading>;
}

/* ---------------------------------------------------------------- online state */

const listen = (change: () => void) => {
  window.addEventListener("online", change);
  window.addEventListener("offline", change);
  return () => { window.removeEventListener("online", change); window.removeEventListener("offline", change); };
};
export const useOnline = () => useSyncExternalStore(listen, () => navigator.onLine);

export function OfflineBar({ children }: { children?: ReactNode }) {
  const online = useOnline();
  const saved = useSyncExternalStore(savedAnswers.watch, savedAnswers.now);
  if (online && !saved) return null;
  return <div className="offline-bar" role="status"><WifiOff size={18} aria-hidden />{online ? "The server does not answer right now. You see what was saved last." : children ?? "You are offline. Some information may be old."}</div>;
}

/* ---------------------------------------------------------------- toasts */

type Toast = (text: string, look?: "ok" | "bad") => void;
const ToastContext = createContext<Toast>(() => {});
export const useToast = () => useContext(ToastContext);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; text: string; look: "ok" | "bad" }[]>([]);
  const add = useCallback<Toast>((text, look = "ok") => {
    const id = Date.now() + Math.random();
    setItems((old) => [...old.slice(-2), { id, text, look }]);
    setTimeout(() => setItems((old) => old.filter((t) => t.id !== id)), look === "bad" ? 9000 : 4500);
  }, []);
  return (
    <ToastContext value={add}>
      {children}
      <div className="toasts" role="status">{items.map((t) => <div className="toast" key={t.id}>{t.look === "bad" ? <CircleAlert size={20} aria-hidden /> : <CheckCircle2 size={20} aria-hidden />}{t.text}</div>)}</div>
    </ToastContext>
  );
}

/* ---------------------------------------------------------------- dialog */

export function Dialog({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const d = ref.current!;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} className={`dialog ${wide ? "wide" : ""}`} aria-labelledby={id} onClose={onClose} onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => e.target === ref.current && onClose()}>
      {open && (
        <div>
          <div className="row between nowrap">
            <h2 id={id}>{title}</h2>
            <button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><X size={22} /></button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}

/* ---------------------------------------------------------------- pages */

export function usePageTitle(title: string) {
  const base = useMemo(() => (location.pathname.startsWith("/officer") ? "CropShield Officer" : "CropShield"), []);
  useEffect(() => { document.title = title ? `${title} · ${base}` : base; }, [title, base]);
}

/** Page heading. It takes the focus when the page opens, so screen readers and keyboards start at the right place. */
export function PageHead({ title, back, children, sub }: { title: string; back?: string; children?: ReactNode; sub?: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  const navigate = useNavigate();
  usePageTitle(title);
  useEffect(() => { ref.current?.focus({ preventScroll: true }); }, [title]);
  return (
    <header className="page-head">
      {back && (
        <a className="back" href={back} onClick={(e) => { e.preventDefault(); if (window.history.state?.idx > 0) navigate(-1); else navigate(back.replace(/^\/officer/, "") || "/"); }}>
          <ChevronLeft size={20} aria-hidden />Back
        </a>
      )}
      <div className="row between">
        <div className="grow"><h1 tabIndex={-1} ref={ref} className={/^CLM-/.test(title) ? "code" : undefined}>{title}</h1>{sub && <p className="muted">{sub}</p>}</div>
        {children}
      </div>
    </header>
  );
}

export const message = (error: unknown) => (error instanceof ApiError ? error.message : "Something went wrong. Please try again.");
export const fieldError = (error: unknown, field: string) => (error instanceof ApiError && error.field === field ? error.message : undefined);

/** Runs an action once at a time. A second tap while the first is running does nothing. */
export function useAction<A extends unknown[]>(run: (...args: A) => Promise<void>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const running = useRef(false);
  const latest = useRef(run);
  latest.current = run;
  const start = useCallback(async (...args: A) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try { await latest.current(...args); } catch (e) { setError(e); } finally { running.current = false; setBusy(false); }
  }, []);
  return { start, busy, error, setError };
}
