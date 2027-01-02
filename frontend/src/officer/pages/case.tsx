import { useQueryClient } from "@tanstack/react-query";
import { Check, CircleAlert, Info, Plane, Scale, ScanLine, SquareDashedMousePointer } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { api, ApiError, newKey, upload } from "../../shared/api";
import { date, dateTime, estimate, floodRange, groupRupees, hectares, money, parseRupees } from "../../shared/format";
import { LaterFailed, OutlineDialog, Photos, pickScan, ScanResult, WrongType } from "../../shared/pictures";
import { useSession } from "../../shared/session";
import type { ImageType, OfficerClaim } from "../../shared/types";
import { Button, ChainBadge, Dialog, Experimental, Load, message, Notice, PageHead, Select, StatusBadge, TextArea, TextInput, Tiles, useAction, useToast } from "../../shared/ui";
import { VerifyPanel } from "../../shared/verify";
import { active, useClaim, useOptions } from "../data";
import { SmallClaims } from "./lists";

export function CasePage() {
  const { code = "" } = useParams();
  const claim = useClaim(code);
  return <Load query={claim}>{(c) => <Case key={c.code} claim={c} />}</Load>;
}

function useFresh(code: string) {
  const queries = useQueryClient();
  return (claim?: OfficerClaim) => {
    if (claim) queries.setQueryData(["claim", code], claim); else void queries.invalidateQueries({ queryKey: ["claim", code] });
    for (const key of ["claims", "overview", "product", "farmer"]) void queries.invalidateQueries({ queryKey: [key] });
  };
}

function Case({ claim: c }: { claim: OfficerClaim }) {
  const warnings = c.checks.filter((x) => x.status === "warning");
  return (
    <>
      <PageHead title={c.code} back="/officer/claims" sub={<><Link to={`/farmers/${c.farmer.code}`}>{c.farmer.name}</Link>, sent {dateTime(c.submitted_at)}</>}>
        <span className="row"><ChainBadge state={c.chain_state} /><StatusBadge status={c.status} /></span>
      </PageHead>
      <div className="case">
        <div className="stack loose">
          {c.previous_code && <Notice look="calm">Corrected version of <Link className="code" to={`/claims/${c.previous_code}`}>{c.previous_code}</Link>, which was rejected.</Notice>}
          {c.not_recorded && <NotRecorded claim={c} />}
          {c.corrected_by && <Notice look="calm">The farmer corrected this claim and sent it again as <Link className="code" to={`/claims/${c.corrected_by}`}>{c.corrected_by}</Link>.</Notice>}
          <section className="card stack">
            <h2>Claim</h2>
            <dl className="facts">
              <div><dt>Cause</dt><dd>{c.cause_name}</dd></div><div><dt>Crop</dt><dd>{c.crop_name}</dd></div><div><dt>Damage date</dt><dd>{dateTime(c.damage_at)}</dd></div>
              <div><dt>Field</dt><dd>{c.plot.name}, {hectares(c.plot.area_hectares)}</dd></div><div><dt>Survey no.</dt><dd>{c.plot.survey_number}, {c.plot.village}</dd></div><div><dt>Farmer</dt><dd>{c.farmer.name}<br /><span className="num" style={{ fontWeight: 400 }}>{c.farmer.phone}</span></dd></div>
            </dl>
            <div><p className="small muted">What the farmer wrote</p><p style={{ whiteSpace: "pre-wrap" }}>{c.description}</p></div>
            <Photos files={c.files} />
          </section>
          <FloodPart claim={c} />
          <section className="card stack">
            <div className="row between"><h2>Evidence checks</h2>{warnings.length ? <span className="badge wait"><CircleAlert size={16} aria-hidden />{warnings.length} to look at</span> : <span className="badge ok"><Check size={16} aria-hidden />Nothing unusual</span>}</div>
            <ul className="checks">
              {[...c.checks].sort((a, b) => +(b.status === "warning") - +(a.status === "warning")).map((x, i) => (
                <li key={x.code + i} className={x.status}>
                  {x.status === "ok" ? <Check size={21} color="var(--ok)" aria-label="Fine" /> : x.status === "warning" ? <CircleAlert size={21} color="var(--wait)" aria-label="Warning" /> : <Info size={21} color="var(--ink-3)" aria-label="Note" />}
                  <div><strong>{x.title}</strong><p className="small muted">{x.detail}</p></div>
                </li>
              ))}
            </ul>
          </section>
          <section className="card stack">
            <h2>Policy</h2>
            <dl className="facts">
              <div><dt>Policy</dt><dd>{c.product_name}<br /><span className="num" style={{ fontWeight: 400 }}>{c.policy_code}</span></dd></div><div><dt>Valid</dt><dd>{date(c.policy.start_date)} to {date(c.policy.end_date)}</dd></div>
              <div><dt>Covered amount</dt><dd>{money(c.policy.sum_insured)}</dd></div><div><dt>Already paid</dt><dd>{money(c.policy.used)}</dd></div>
            </dl>
          </section>
          <VerifyPanel area="officer" code={c.code} />
          {!!c.other_claims.length && <section className="stack"><h2>Other claims of this farmer</h2><SmallClaims claims={c.other_claims} /></section>}
        </div>
        <Decide claim={c} />
      </div>
      {c.status === "pending" && <button type="button" className="btn accent jump" onClick={() => document.getElementById("decide")?.scrollIntoView({ behavior: "smooth", block: "start" })}><Scale size={20} aria-hidden />Decide</button>}
    </>
  );
}

const REFUSED: Record<string, string> = {
  DataChanged: "The stored data of this claim was changed after it was recorded. Press Verify below to see what. Nothing can be paid until it is repaired.",
  OtherRecord: "The blockchain already holds a different claim with this number.",
};
function NotRecorded({ claim: c }: { claim: OfficerClaim }) {
  const fresh = useFresh(c.code);
  const again = useAction(async () => fresh(await api<OfficerClaim>(`/officer/claims/${c.code}/record`, { method: "POST" })));
  return (
    <Notice look="bad">
      <strong>{c.chain_state === "failed" ? "This claim could not be recorded on the blockchain." : "The new evidence could not be recorded on the blockchain."}</strong>{" "}
      {REFUSED[c.not_recorded!] ?? `The blockchain refused it (${c.not_recorded}).`} The administrator should look at this. When the cause is repaired, record it again.
      {!!again.error && <p style={{ marginTop: 6 }}><strong>{message(again.error)}</strong></p>}
      <div style={{ marginTop: 8 }}><Button look="secondary" size="compact" busy={again.busy} onClick={() => again.start()}>Record again</Button></div>
    </Notice>
  );
}

/* ---------------------------------------------------------------- flood check */

/** null: nothing typed, undefined: not a usable number */
function centimetres(text: string): number | null | undefined {
  if (!text.trim()) return null;
  const value = Number(/^\s*(\d+(?:[.,]\d+)?)\s*(?:cm)?\s*$/i.exec(text)?.[1].replace(",", "."));
  return value >= 0.1 && value <= 1000 ? value : undefined;
}

function FloodPart({ claim: c }: { claim: OfficerClaim }) {
  const fresh = useFresh(c.code);
  const [adding, setAdding] = useState(false);
  const [marking, setMarking] = useState(false);
  const images = c.files.filter((f) => f.kind === "aerial");
  const [ground, setGround] = useState("");
  const [groundError, setGroundError] = useState<string>();
  const running = active(c);
  const { shown, failed } = pickScan(c.scans);
  const image = images.find((f) => f.id === shown?.file_id) ?? images.at(-1);
  const open = c.status === "pending";
  const flood = c.cause === "flood";
  const scan = useAction(async (outline: [number, number][] | null) => { setMarking(false); fresh(await api<OfficerClaim>(`/officer/claims/${c.code}/scan`, { body: { file_id: image!.id, outline, ground_cm: centimetres(ground) ?? null } })); });
  const stop = useAction(async () => fresh(await api<OfficerClaim>(`/officer/claims/${c.code}/scan/stop`, { method: "POST" })));
  if (!flood) return (
    <section className="card stack">
      <h2>Damage</h2>
      <Notice look="calm"><strong>Needs manual assessment.</strong> The flood model cannot measure {c.cause_name.toLowerCase()}. Please judge the damage from the photos.</Notice>
      {open && <div><Button look="secondary" icon={Plane} onClick={() => setAdding(true)}>Add an aerial image as evidence</Button></div>}
      <AddAerial claim={c} open={adding} onClose={() => setAdding(false)} />
    </section>
  );
  return (
    <section className="card stack">
      <h2>Flood check</h2>
      {!images.length && <Notice look="calm"><strong>Needs manual assessment.</strong> There is no aerial image. If you have one from a drone or an aircraft, add it and the model measures the flooded part.</Notice>}
      {image && <WrongType file={image} />}
      <LaterFailed scan={failed} />
      {shown ? <ScanResult scan={shown} notes={false} /> : !!images.length && <p className="muted">The aerial image was not checked yet.</p>}
      {!!(scan.error || stop.error) && <Notice look="bad" live>{message(scan.error || stop.error)}</Notice>}
      {open && (
        <div className="row">
          {running ? <Button look="secondary" busy={stop.busy} onClick={() => stop.start()}>Stop the check</Button> : (
            <>
              {image && !shown && <Button icon={ScanLine} busy={scan.busy} onClick={() => scan.start(null)}>Run the flood check</Button>}
              {image && shown?.state === "failed" && <Button look="secondary" icon={ScanLine} busy={scan.busy} onClick={() => scan.start(shown.outline)}>Try again</Button>}
              {image && shown?.state === "done" && <Button look="secondary" icon={SquareDashedMousePointer} busy={scan.busy} onClick={() => setMarking(true)}>Mark the field and check again</Button>}
              <Button look={images.length ? "quiet" : "primary"} icon={Plane} onClick={() => setAdding(true)}>{images.length ? "Add another aerial image" : "Add an aerial image"}</Button>
            </>
          )}
        </div>
      )}
      {image && <OutlineDialog picture={image} start={shown?.outline ?? null} open={marking} onClose={() => { setMarking(false); setGroundError(undefined); if (centimetres(ground) === undefined) setGround(""); }}
        onSave={(o) => (centimetres(ground) === undefined ? setGroundError("Please type a number between 0.1 and 1000, for example 10.") : scan.start(o))}>
        <TextInput label="Size of one pixel on the ground, in centimetres (not required)" hint="From the flight plan of the drone. With it, the flooded area is also shown in hectares." inputMode="decimal" error={groundError} value={ground} onChange={(e) => { setGround(e.target.value); setGroundError(undefined); }} />
      </OutlineDialog>}
      <AddAerial claim={c} open={adding} onClose={() => setAdding(false)} />
    </section>
  );
}

function AddAerial({ claim: c, open, onClose }: { claim: OfficerClaim; open: boolean; onClose: () => void }) {
  const limits = useOptions().data?.limits;
  const [type, setType] = useState<ImageType | "">("");
  const [file, setFile] = useState<File | null>(null);
  const [share, setShare] = useState(0);
  const key = useRef(newKey());                        // the same key when the same upload is tried again
  const fresh = useFresh(c.code);
  const toast = useToast();
  const send = useAction(async () => {
    const form = new FormData();
    form.append("image_type", type);
    form.append("client_key", key.current);
    form.append("file", file!);
    setShare(0);
    fresh(await upload<OfficerClaim>(`/officer/claims/${c.code}/aerial`, form, setShare));
    setFile(null); setType(""); key.current = newKey();
    toast(c.cause === "flood" ? "Image added. The flood check has started." : "Image added.");
    onClose();
  });
  const big = !!file && !!limits && file.size > limits.aerial_mb * 1024 * 1024;
  return (
    <Dialog open={open} onClose={() => !send.busy && onClose()} title="Add an aerial image">
      <Tiles legend="What kind of picture is it?" name="aerial_type" value={type} onChange={setType} width="10rem">
        {[{ value: "colour" as const, title: "Normal colours", body: <span className="small muted">Plants look green</span> }, { value: "infrared" as const, title: "Infrared", body: <span className="small muted">Plants look red or pink</span> }]}
      </Tiles>
      <TextInput label="Image file" type="file" accept="image/jpeg,image/png,image/webp,image/tiff,.tif,.tiff" hint={`Taken from a drone or aircraft. JPG, PNG or TIFF, up to ${limits?.aerial_mb ?? 100} MB.`}
        onChange={(e) => { setFile(e.target.files?.[0] ?? null); key.current = newKey(); send.setError(null); }} error={big ? `This image is larger than ${limits!.aerial_mb} MB.` : undefined} />
      {!!send.error && <Notice look="bad" live>{message(send.error)}</Notice>}
      {send.busy && <div className="bar"><i style={{ width: `${share * 100}%` }} /></div>}
      <div className="actions"><Button look="secondary" disabled={send.busy} onClick={onClose}>Cancel</Button><Button busy={send.busy} disabled={!type || !file || big} onClick={() => send.start()}>{send.busy ? `${Math.round(share * 100)}%` : "Add image"}</Button></div>
    </Dialog>
  );
}

/* ---------------------------------------------------------------- decision */

function Trigger({ claim: c }: { claim: OfficerClaim }) {
  const at = c.trigger.percent;
  if (c.damage_percent == null) return c.checking ? <Notice look="wait"><strong>The flood check is running.</strong> This policy usually pays from {at}% damage.</Notice> : <Notice look="calm"><strong>No measured percentage.</strong> This policy usually pays from {at}% damage. Please judge it yourself.</Notice>;
  const [from, to] = floodRange(c.damage_percent);
  const share = (percent: number) => money(Math.round((c.policy.sum_insured * percent) / 10000) * 100);
  return (
    <div className="stack tight">
      <div className="row between"><span className="row" style={{ gap: 8 }}><strong>Flood {estimate(c.damage_percent)}</strong><Experimental /></span><span className={`badge ${c.trigger.reached ? "ok" : "wait"}`}>{c.trigger.reached ? "Limit reached" : "Below the limit"}</span></div>
      <div className="trigger-bar" role="img" aria-label={`Estimated ${estimate(c.damage_percent)} flooded, the limit of this policy is ${at}%`}>
        <span className={`mark ${at > 60 ? "end" : ""}`} style={{ left: `${at}%` }}><span>{at}% limit</span></span>
        <div className="bar" style={{ "--fill": "var(--water)" } as React.CSSProperties}><i style={{ width: `${to}%`, "--sure": to ? from / to : 1 } as React.CSSProperties} /></div>
      </div>
      {c.test_model && <Notice look="warn"><strong>Test model.</strong> This number means nothing.</Notice>}
      <p className="small muted">Only for orientation, from an experimental model. {to ? <>This share of the covered amount would be {share(from)} to {share(to)}.</> : "It found no flood."}</p>
    </div>
  );
}

function Decide({ claim: c }: { claim: OfficerClaim }) {
  if (c.status === "processing" && c.waiting_decision) {
    const w = c.waiting_decision;
    return (
      <aside className="decide" aria-label="Decision"><div className="card stack">
        <h2>{w.kind === "approve" ? "Approval is being recorded" : "Rejection is being recorded"}</h2>
        {w.amount != null && <p className="big-number">{money(w.amount)}</p>}
        <Notice look="wait" live>{w.kind === "approve" ? "The payment is final once the blockchain confirms it, usually within a few seconds." : "It is final once the blockchain confirms it, usually within a few seconds."} If the blockchain is not reachable, this is tried again by itself. The farmer sees the result only then.</Notice>
        <p className="small muted">Decided by {c.decision_by}, {dateTime(w.at)}</p>
      </div></aside>
    );
  }
  if (c.decision) {
    const d = c.decision;
    return (
      <aside className={`decide ${c.status}`} aria-label="Decision"><div className="card stack">
        <h2>{d.kind === "approve" ? "Approved and paid" : "Rejected"}</h2>
        {d.kind === "approve" ? <p className="big-number" style={{ color: "var(--ok)" }}>{money(d.amount!)}</p> : <div><strong>{d.reason}</strong><p style={{ whiteSpace: "pre-wrap" }}>{d.reason_text}</p></div>}
        <dl className="lines">
          <div><dt>Date and time</dt><dd>{dateTime(d.at)}</dd></div>
          {d.kind === "approve" && <><div><dt>Transaction no.</dt><dd className="num">{d.transaction_number}</dd></div><div><dt>Paid to</dt><dd>{d.to_name}<br />{c.account}</dd></div></>}
          <div><dt>Decided by</dt><dd>{c.decision_by}</dd></div>
        </dl>
        <div><p className="small muted">Blockchain transaction</p><p className="mono">{d.tx}</p></div>
      </div></aside>
    );
  }
  return <OpenDecision claim={c} />;
}

type Typed = { mode: "approve" | "reject" | ""; amount: string; reason: string; text: string };
const NOTHING: Typed = { mode: "", amount: "", reason: "", text: "" };
/** What the officer typed survives a reload or a login that ran out, for this officer and in this window. */
function useKept(code: string): [Typed, (change: Partial<Typed>) => void, () => void] {
  const name = `decision:${useSession<{ id: string }>().user?.id}:${code}`;
  const [typed, setTyped] = useState<Typed>(() => { try { return { ...NOTHING, ...JSON.parse(sessionStorage.getItem(name) ?? "{}") }; } catch { return NOTHING; } });
  const set = (change: Partial<Typed>) => setTyped((old) => {
    const next = { ...old, ...change };
    try { sessionStorage.setItem(name, JSON.stringify(next)); } catch { /* only kept while the page is open */ }
    return next;
  });
  return [typed, set, () => { try { sessionStorage.removeItem(name); } catch { /* nothing was kept */ } }];
}

function OpenDecision({ claim: c }: { claim: OfficerClaim }) {
  const options = useOptions().data;
  const fresh = useFresh(c.code);
  const [{ mode, amount, reason, text }, set, forget] = useKept(c.code);
  const [sure, setSure] = useState(false);
  const [problem, setProblem] = useState<{ field?: string; message: string } | null>(null);
  // the officer decides on exactly what was on the screen when the confirmation opened
  const [seen, setSeen] = useState(c.evidence_version);
  const paise = parseRupees(amount);
  const running = active(c);
  const changed = sure && seen !== c.evidence_version;
  useEffect(() => { setProblem(null); }, [mode, amount, reason, text]);

  const ask = () => {
    if (mode === "approve") {
      if (!paise) return setProblem({ field: "amount", message: amount.trim() && paise === null ? "Please type only the number, for example 1,50,000." : "Please enter an amount above zero." });
      if (paise > c.remaining) return setProblem({ field: "amount", message: `The amount is above the remaining coverage of ${money(c.remaining)}.` });
    } else {
      if (!reason) return setProblem({ field: "reason_type", message: "Please choose a reason." });
      if (text.trim().length < 5) return setProblem({ field: "reason_text", message: "Please explain the reason so the farmer understands it." });
    }
    setSeen(c.evidence_version);
    setSure(true);
  };
  const send = useAction(async () => {
    try {
      const body = mode === "approve" ? { amount: paise, seen } : { reason_type: reason, reason_text: text.trim(), seen };
      fresh(await api<OfficerClaim>(`/officer/claims/${c.code}/${mode}`, { body }));
      setSure(false);
      forget();
    } catch (e) {
      if (e instanceof ApiError && !e.temporary) { setSure(false); setProblem({ field: e.field, message: e.message }); fresh(); } else throw e;
    }
  });
  const at = (f: string) => (problem?.field === f ? problem.message : undefined);

  return (
    <aside className="decide" id="decide" aria-label="Decision">
      <form className="card stack" noValidate onSubmit={(e) => { e.preventDefault(); ask(); }}>
        <div className="row between"><h2>Your decision</h2><Scale size={24} aria-hidden color="var(--ink-3)" /></div>
        {!c.cause_covered && <Notice look="warn"><strong>Not covered.</strong> {c.product_name} does not list {c.cause_name.toLowerCase()}.</Notice>}
        <Trigger claim={c} />
        <dl className="lines"><div><dt>Can still be paid</dt><dd>{money(c.remaining)}</dd></div></dl>
        {running ? <Notice look="wait">The flood check is still running. You can decide when it is finished.</Notice> : c.chain_state === "failed" ? <Notice look="bad">This claim could not be recorded on the blockchain, so it cannot be decided.</Notice> : (
          <>
            <Tiles legend="Decision" hideLegend name="decision" value={mode} onChange={(m) => set({ mode: m })} width="8rem">{[{ value: "approve" as const, title: "Approve" }, { value: "reject" as const, title: "Reject" }]}</Tiles>
            {problem && !problem.field && <Notice look="bad" live>{problem.message}</Notice>}
            {mode === "approve" && <TextInput label="Amount to pay" before="₹" inputMode="decimal" autoComplete="off" placeholder="50,000" value={amount} onChange={(e) => set({ amount: groupRupees(e.target.value) })} error={at("amount")} hint={`At most ${money(c.remaining)}`} />}
            {mode === "reject" && (
              <>
                <Select label="Reason" empty="Choose a reason" options={Object.entries(options?.reasons ?? {})} value={reason} onChange={(e) => set({ reason: e.target.value })} error={at("reason_type")} />
                <TextArea label="Explain it to the farmer" hint="The farmer reads this text and can correct the claim." maxLength={1000} value={text} onChange={(e) => set({ text: e.target.value })} error={at("reason_text")} />
              </>
            )}
            {mode && <Button type="submit" size="big" look={mode === "approve" ? "primary" : "danger"} block>{mode === "approve" ? "Check the payment" : "Reject this claim"}</Button>}
          </>
        )}
      </form>
      <Dialog open={sure} onClose={() => !send.busy && setSure(false)} title={mode === "approve" ? "Pay this amount?" : "Reject this claim?"}>
        {mode === "approve" ? (
          <>
            <div className="confirm-amount"><p className="big-number">{money(paise ?? 0)}</p><p>to {c.account_name}</p></div>
            <dl className="lines">
              <div><dt>Claim</dt><dd className="num">{c.code}</dd></div><div><dt>Farmer</dt><dd>{c.farmer.name}</dd></div><div><dt>Account</dt><dd className="num">{c.account_number}<br />{c.bank_code}</dd></div>
              <div><dt>Left after this</dt><dd>{money(c.remaining - (paise ?? 0))}</dd></div>
            </dl>
          </>
        ) : (
          <div className="stack tight"><strong>{options?.reasons[reason]}</strong><p style={{ whiteSpace: "pre-wrap" }}>{text.trim()}</p></div>
        )}
        <Notice look="warn">This is written on the blockchain and cannot be undone.</Notice>
        {changed && <Notice look="bad" live>New evidence arrived. Please go back and look at the claim again.</Notice>}
        {!!send.error && <Notice look="bad" live>{message(send.error)} Nothing was decided twice: you can safely try again.</Notice>}
        <div className="actions">
          <Button look="secondary" disabled={send.busy} onClick={() => setSure(false)}>Go back</Button>
          <Button look={mode === "approve" ? "primary" : "danger"} busy={send.busy} disabled={changed} onClick={() => send.start()}>{mode === "approve" ? `Pay ${money(paise ?? 0)}` : "Reject"}</Button>
        </div>
      </Dialog>
    </aside>
  );
}
