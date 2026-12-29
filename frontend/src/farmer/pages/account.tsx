import { useQueryClient } from "@tanstack/react-query";
import { BellRing, CheckCircle2, Download, Info, LogOut, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../../shared/api";
import { ago } from "../../shared/format";
import { useSession } from "../../shared/session";
import type { FarmerInfo, Note } from "../../shared/types";
import { Button, Dialog, Empty, Load, message, Notice, PageHead, useAction } from "../../shared/ui";
import { useNotes } from "../data";
import { DraftKeeper } from "../drafts";
import { installed, removePush, usePush } from "../push";

export function AlertsPage() {
  const notes = useNotes();
  const queries = useQueryClient();
  // what was new when the page opened stays highlighted while it is open
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const items = notes.data?.items;
  useEffect(() => {
    const unread = items?.filter((n) => !n.read).map((n) => n.id) ?? [];
    if (!unread.length) return;
    setFresh((old) => new Set([...old, ...unread]));
    void api("/farmer/notifications/read", { method: "POST" }).then(() => queries.invalidateQueries({ queryKey: ["notes"] }), () => undefined);
  }, [items, queries]);
  return (
    <>
      <PageHead title="Alerts" />
      <div className="stack">
        <PushCard short />
        <Load query={notes}>
          {({ items }) => items.length
            ? <ul className="stack">{items.map((n) => <li key={n.id}><Item note={n} fresh={fresh.has(n.id)} /></li>)}</ul>
            : <div className="card"><Empty title="Nothing new">You get a message here when a claim is approved or rejected.</Empty></div>}
        </Load>
      </div>
    </>
  );
}

function Item({ note: n, fresh }: { note: Note; fresh: boolean }) {
  const [look, Icon] = /approved|paid/.test(n.kind) ? ["ok", CheckCircle2] as const : /reject/.test(n.kind) ? ["bad", XCircle] as const : ["", Info] as const;
  const inside = (
    <>
      <span className={`dot ${look}`}><Icon size={22} aria-hidden /></span>
      <span><strong>{n.title}</strong>{fresh && <span className="badge info" style={{ marginLeft: 8, padding: "0 0.5rem" }}>New</span>}<br />{n.body}<br /><span className="small muted">{ago(n.at)}</span></span>
    </>
  );
  return n.claim ? <Link to={`/claims/${n.claim}`} className={`card card-link note-item ${fresh ? "new" : ""}`}>{inside}</Link> : <div className={`card note-item ${fresh ? "new" : ""}`}>{inside}</div>;
}

function PushCard({ short }: { short?: boolean }) {
  const { state, turnOn, turnOff } = usePush();
  const change = useAction(async () => (state === "on" ? turnOff() : turnOn()));
  if (state === "loading" || (short && (state === "on" || state === "unsupported"))) return null;
  return (
    <section className="card stack">
      <div className="row nowrap" style={{ alignItems: "flex-start" }}>
        <BellRing size={26} aria-hidden color="var(--field-600)" />
        <div className="grow">
          <h2 style={{ fontSize: "var(--t-lg)" }}>Messages on your phone</h2>
          <p className="muted">
            {state === "on" ? "Switched on. You are told at once when a claim is approved or rejected."
              : state === "blocked" ? "Your phone blocks messages from this app. Allow notifications for this site in your browser settings."
              : state === "install" ? "On iPhone: tap Share, then “Add to Home Screen”. Open CropShield from there and switch the messages on."
              : state === "unsupported" ? "This browser cannot show messages. You will find all news under Alerts."
              : "Get a message when a claim is approved or rejected, even when the app is closed."}
          </p>
        </div>
      </div>
      {!!change.error && <Notice look="bad" live>{change.error instanceof Error && change.error.name === "AbortError" ? "Your browser could not switch the messages on. Please try again later." : message(change.error)}</Notice>}
      {(state === "on" || state === "off") && <Button look={state === "on" ? "secondary" : "primary"} busy={change.busy} onClick={() => change.start()}>{state === "on" ? "Switch off" : "Switch on messages"}</Button>}
    </section>
  );
}

type InstallEvent = Event & { prompt: () => Promise<void> };
let installEvent: InstallEvent | null = null;
const installListeners = new Set<() => void>();
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e as InstallEvent; installListeners.forEach((l) => l()); });

function InstallCard() {
  const [ready, setReady] = useState(!!installEvent);
  useEffect(() => {
    const listener = () => setReady(!!installEvent);
    installListeners.add(listener);
    return () => { installListeners.delete(listener); };
  }, []);
  if (!ready || installed()) return null;
  return (
    <section className="card stack">
      <h2 style={{ fontSize: "var(--t-lg)" }}>Put CropShield on your home screen</h2>
      <p className="muted">It then opens like any other app, also without internet.</p>
      <Button look="secondary" icon={Download} onClick={async () => { await installEvent?.prompt(); installEvent = null; setReady(false); }}>Install the app</Button>
    </section>
  );
}

export function AccountPage() {
  const { user, signOut } = useSession<FarmerInfo>();
  const [asking, setAsking] = useState(false);
  const [drafts, setDrafts] = useState(0);
  useEffect(() => { void DraftKeeper.all(user!.id).then((d) => setDrafts(d.length)); }, [user]);
  const leave = useAction(async () => { await removePush().catch(() => undefined); await signOut(); });
  const f = user!;
  return (
    <>
      <PageHead title="My account" sub={f.code} />
      <div className="two-col">
        <section className="card">
          <dl className="lines">
            <div><dt>Name</dt><dd>{f.name}</dd></div>
            <div><dt>Mobile</dt><dd className="num">{f.phone}</dd></div>
            <div><dt>Home</dt><dd>{f.village}, {f.district}, {f.state}</dd></div>
            <div><dt>Bank account</dt><dd>{f.account_name}<br />{f.account_number}, {f.bank_code}</dd></div>
          </dl>
          <p className="small muted" style={{ marginTop: 12 }}>Something wrong? Please tell your insurance office.</p>
        </section>
        <div className="stack">
          <PushCard />
          <InstallCard />
          <Button look="secondary" icon={LogOut} onClick={() => setAsking(true)}>Log out</Button>
        </div>
      </div>
      <Dialog open={asking} onClose={() => setAsking(false)} title="Log out?">
        <p>{drafts ? "You have a claim that is not sent yet. It stays on this phone, and you can finish it after logging in again." : "You need your mobile number and password to log in again."}</p>
        {!!leave.error && <Notice look="bad" live>{message(leave.error)}</Notice>}
        <div className="actions"><Button look="secondary" onClick={() => setAsking(false)}>Stay</Button><Button busy={leave.busy} onClick={() => leave.start()}>Log out</Button></div>
      </Dialog>
    </>
  );
}
