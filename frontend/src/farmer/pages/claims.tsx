import { Check, Clock, FilePenLine, Lock, Send, X } from "lucide-react";
import { useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { ago, date, dateTime, estimate, money } from "../../shared/format";
import { LaterFailed, Photos, pickScan, ScanResult } from "../../shared/pictures";
import type { Claim, ClaimRow, Status } from "../../shared/types";
import { ChainBadge, Empty, Experimental, LinkButton, Load, Notice, PageHead, StatusBadge } from "../../shared/ui";
import { VerifyPanel } from "../../shared/verify";
import { useClaim, useClaims } from "../data";
import { ManualOnly } from "./report";

const FILTERS: [Status | "all", string][] = [["all", "All"], ["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"]];

export function ClaimsPage() {
  const claims = useClaims();
  const [params, setParams] = useSearchParams();
  const show = (params.get("show") ?? "all") as Status | "all";
  return (
    <>
      <PageHead title="My claims"><Link to="/claims/new" className="btn primary only-wide">Report damage</Link></PageHead>
      <Load query={claims}>
        {({ claims: all }) => {
          if (!all.length) return <div className="card"><Empty title="No claims yet" action={<LinkButton to="/claims/new">Report damage</LinkButton>}>When your crop is damaged, report it here and follow it until the money arrives.</Empty></div>;
          const rows = all.filter((c) => show === "all" || c.status === show);
          return (
            <>
              <div className="filters" role="group" aria-label="Show claims" style={{ marginBottom: "var(--s4)" }}>
                {FILTERS.map(([key, name]) => <button type="button" key={key} aria-pressed={show === key} onClick={() => setParams(key === "all" ? {} : { show: key }, { replace: true })}>{name}<br className="only-phone" /> <span className="num">({all.filter((c) => key === "all" || c.status === key).length})</span></button>)}
              </div>
              {rows.length ? <ul className="claim-list">{rows.map((c) => <li key={c.code}><ClaimCard claim={c} /></li>)}</ul> : <div className="card"><Empty title={`No ${show} claims`} /></div>}
            </>
          );
        }}
      </Load>
    </>
  );
}

function ClaimCard({ claim: c }: { claim: ClaimRow }) {
  return (
    <Link to={`/claims/${c.code}`} className={`card card-link claim-card ${c.status}`}>
      <div className="row between nowrap"><strong className="num code" style={{ fontSize: "1.125rem" }}>{c.code}</strong><StatusBadge status={c.status} /></div>
      <p>{c.cause_name}, {c.plot_name}</p>
      {c.status === "approved" && c.amount != null && <p className="cover-money" style={{ color: "var(--ok)" }}>{money(c.amount)}</p>}
      <p className="small muted">{c.status === "pending" ? `Sent ${ago(c.submitted_at)}` : `Decided ${date(c.decided_at!)}`}{c.chain_state === "waiting" && ". Waiting for the blockchain"}</p>
    </Link>
  );
}

export function ClaimPage() {
  const { code = "" } = useParams();
  const claim = useClaim(code);
  const sent = (useLocation().state as { sent?: boolean } | null)?.sent;
  return <Load query={claim}>{(c) => <Detail claim={c} sent={!!sent} />}</Load>;
}

function Detail({ claim: c, sent }: { claim: Claim; sent: boolean }) {
  const { shown: scan, failed } = c.cause === "flood" ? pickScan(c.scans) : {};
  return (
    <>
      <PageHead title={c.code} back="/claims" sub={`${c.cause_name}, ${c.plot_name}`}><StatusBadge status={c.status} /></PageHead>
      <div className="stack loose">
        {sent && c.status === "pending" && <Notice look="ok" live><strong>Your claim was sent.</strong> We will tell you here when it is decided. You can switch on phone notifications in <Link to="/account">Account</Link>.</Notice>}
        {c.decision?.kind === "approve" && <Paid claim={c} />}
        {c.decision?.kind === "reject" && <Rejected claim={c} />}
        {c.previous_code && <Notice look="calm">This is the corrected version of <Link className="code" to={`/claims/${c.previous_code}`}>{c.previous_code}</Link>.</Notice>}
        <div className="two-col">
          <div className="stack">
            <section className="card stack">
              <h2>What you sent</h2>
              <dl className="lines">
                <div><dt>Field</dt><dd>{c.plot_name}</dd></div>
                <div><dt>Crop</dt><dd>{c.crop_name}</dd></div>
                <div><dt>Cause</dt><dd>{c.cause_name}</dd></div>
                <div><dt>When</dt><dd>{dateTime(c.damage_at)}</dd></div>
                <div><dt>Policy</dt><dd><Link to={`/policies/${c.policy.id}`}>{c.product_name}</Link></dd></div>
                <div><dt>Damage</dt><dd>{c.damage_percent != null ? <span className="row" style={{ gap: 8, justifyContent: "flex-end" }}>{estimate(c.damage_percent)} flooded{c.test_model ? " (test model)" : ""} <Experimental /></span> : c.checking ? "The flood check is running" : "Manual assessment"}</dd></div>
              </dl>
              <p style={{ whiteSpace: "pre-wrap" }}>{c.description}</p>
              <Photos files={c.files} />
            </section>
            {scan ? <section className="card stack"><h2>Flood check</h2><LaterFailed scan={failed} /><ScanResult scan={scan} /></section>
              : c.status === "pending" && (c.cause === "flood"
                ? <Notice look="calm"><strong>Needs manual assessment.</strong> There is no picture from above yet. The officer can add one, and you will see the result here.</Notice>
                : <ManualOnly cause={c.cause_name} />)}
          </div>
          <div className="stack">
            <Progress claim={c} />
            <VerifyPanel area="farmer" code={c.code} />
          </div>
        </div>
      </div>
    </>
  );
}

function Paid({ claim: c }: { claim: Claim }) {
  const d = c.decision!;
  return (
    <section className="receipt" aria-labelledby="paid-title">
      <h2 id="paid-title">You received</h2>
      <p className="big-number" style={{ color: "var(--ok)" }}>{money(d.amount!)}</p>
      <dl className="lines">
        <div><dt>Date and time</dt><dd>{dateTime(d.at)}</dd></div>
        <div><dt>Transaction no.</dt><dd className="num code">{d.transaction_number}</dd></div>
        <div><dt>To account</dt><dd>{d.to_name}, {c.account}</dd></div>
      </dl>
      <p className="small muted">Test money. In this demo no real bank is used.</p>
      <Hash tx={d.tx} />
    </section>
  );
}

function Rejected({ claim: c }: { claim: Claim }) {
  const d = c.decision!;
  return (
    <section className="receipt no" aria-labelledby="reason-title">
      <h2 id="reason-title">Why it was rejected</h2>
      <div className="stack tight"><strong>{d.reason}</strong><p style={{ whiteSpace: "pre-wrap" }}>{d.reason_text}</p><p className="small muted">{dateTime(d.at)}</p></div>
      {c.corrected_by
        ? <p>You corrected it and sent it again as <Link className="code" to={`/claims/${c.corrected_by}`}>{c.corrected_by}</Link>.</p>
        : <div><LinkButton to={`/claims/${c.code}/correct`} icon={FilePenLine} size="big">Correct and send again</LinkButton></div>}
    </section>
  );
}

function Hash({ tx }: { tx: string }) {
  const [open, setOpen] = useState(false);
  return (
    <p className="small">
      <button type="button" className="btn quiet compact" style={{ paddingInline: 0 }} aria-expanded={open} onClick={() => setOpen(!open)}><Lock size={16} aria-hidden />Blockchain record</button>
      {open && <span className="mono" style={{ display: "block" }}>{tx}</span>}
    </p>
  );
}

function Progress({ claim: c }: { claim: Claim }) {
  const decided = c.decision;
  return (
    <section className="card stack">
      <h2>Progress</h2>
      <ol className="timeline">
        <li className="ok"><span className="dot"><Send size={15} aria-hidden /></span><div><strong>Sent</strong><p className="small muted">{dateTime(c.submitted_at)}</p></div></li>
        <li className={c.chain_state === "recorded" ? "ok" : c.chain_state === "failed" ? "bad" : "wait"}>
          <span className="dot">{c.chain_state === "recorded" ? <Lock size={15} aria-hidden /> : <Clock size={15} aria-hidden />}</span>
          <div>
            <strong>{c.chain_state === "recorded" ? "Recorded on the blockchain" : c.chain_state === "failed" ? "Could not be recorded" : "Waiting to be recorded"}</strong>
            <p className="small muted">{c.chain.at ? dateTime(c.chain.at) : c.chain_state === "failed" ? "Please ask your insurance office." : Date.now() - new Date(c.submitted_at).getTime() < 60_000 ? "This usually takes a few seconds." : "The blockchain is not reachable right now. We try again by ourselves. Your claim is safe."}</p>
            {c.chain.tx && c.chain_state === "recorded" && <Hash tx={c.chain.tx} />}
          </div>
        </li>
        <li className={decided ? (decided.kind === "approve" ? "ok" : "bad") : ""}>
          <span className="dot">{decided ? decided.kind === "approve" ? <Check size={16} aria-hidden /> : <X size={16} aria-hidden /> : <Clock size={15} aria-hidden />}</span>
          <div>
            <strong>{decided ? (decided.kind === "approve" ? "Approved and paid" : "Rejected") : "An officer checks your claim"}</strong>
            <p className="small muted">{decided ? dateTime(decided.at) : "You get a message when it is decided."}</p>
          </div>
        </li>
      </ol>
      {c.chain_state !== "recorded" && <div><ChainBadge state={c.chain_state} /></div>}
    </section>
  );
}
