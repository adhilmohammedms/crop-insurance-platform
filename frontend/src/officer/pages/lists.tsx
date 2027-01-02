import { useQueryClient } from "@tanstack/react-query";
import { Search, TriangleAlert } from "lucide-react";
import { useDeferredValue, useEffect, useState, type CSSProperties, type KeyboardEvent, type MouseEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api } from "../../shared/api";
import { ago, date, estimate, hectares, money, plural } from "../../shared/format";
import type { ClaimRow, OfficerRow, Policy } from "../../shared/types";
import { Button, Empty, Load, PageHead, Skeleton, StatusBadge } from "../../shared/ui";
import { Lights } from "../lights";
import { useClaims, useFarmer, useNotes, useOptions, useOverview, useProduct } from "../data";

/** A table row that opens a page when clicked anywhere, without breaking links, text selection or the keyboard. */
function useRow() {
  const navigate = useNavigate();
  return (to: string) => ({
    className: "go",
    onClick: (e: MouseEvent) => { if (!(e.target as Element).closest("a, button") && !getSelection()?.toString()) navigate(to); },
    onKeyDown: (e: KeyboardEvent) => { if (e.key === "Enter" && e.target === e.currentTarget) navigate(to); },
  });
}

/* ---------------------------------------------------------------- policies */

export function PoliciesPage() {
  const overview = useOverview();
  const options = useOptions().data;
  return (
    <>
      <PageHead title="Policies" sub="Open a policy to see the farmers who took it." />
      <Load query={overview} skeleton={<><Skeleton height={96} /><Skeleton height={260} /></>}>
        {(o) => (
          <div className="stack loose">
            <div className="kpis">
              <Link to="/claims" className={`card card-link kpi ${o.claims.pending ? "hot" : ""}`}><b>{o.claims.pending}</b><span>{o.claims.pending === 1 ? "claim waits" : "claims wait"} for you</span></Link>
              <Link to="/claims?status=approved" className="card card-link kpi"><b>{o.claims.approved}</b><span className="muted">approved</span></Link>
              <Link to="/claims?status=rejected" className="card card-link kpi"><b>{o.claims.rejected}</b><span className="muted">rejected</span></Link>
              <div className="card kpi"><b style={{ "--letters": money(o.paid).length } as CSSProperties}>{money(o.paid)}</b><span className="muted">paid (test money)</span></div>
            </div>
            <ul className="products">
              {o.products.map((p) => (
                <li key={p.code}>
                  <Link to={`/policies/${p.code}`} className="card card-link product">
                    <div className="row between"><h2>{p.name}</h2>{p.open_claims > 0 && <span className="badge wait">{plural(p.open_claims, "open claim")}</span>}</div>
                    <p className="muted">{p.summary}</p>
                    <span className="row" style={{ gap: 6 }}>{p.causes.map((c) => <span className="chip" key={c}>{options?.causes[c] ?? c}</span>)}</span>
                    <span className="small muted">{money(p.cover_per_hectare)} per hectare, damage from {p.trigger_percent}%, {p.duration_days} days</span>
                    <span className="fig"><span><b>{p.farmers}</b><span className="small muted">farmers</span></span><span><b>{p.policies}</b><span className="small muted">policies</span></span><span><b>{money(p.insured)}</b><span className="small muted">insured</span></span></span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Load>
    </>
  );
}

const PolicyState = ({ p }: { p: Policy }) => <span className={`badge ${p.status === "active" ? "ok" : p.status === "upcoming" ? "info" : ""}`}>{p.status === "active" ? "Active" : p.status === "upcoming" ? "Upcoming" : "Ended"}</span>;

export function ProductPage() {
  const { code = "" } = useParams();
  const page = useProduct(code);
  const options = useOptions().data;
  const row = useRow();
  return (
    <Load query={page}>
      {({ product, policies }) => (
        <>
          <PageHead title={product.name} back="/officer/" sub={`${plural(policies.length, "policy", "policies")} taken. ${product.summary}`} />
          {!policies.length ? <div className="card"><Empty title="No farmer has this policy yet" /></div> : (
            <div className="table-box"><div className="card table-card">
              <table className="table">
                <thead><tr><th>Farmer</th><th>Field</th><th>Crop</th><th className="end">Covered</th><th className="end">Still available</th><th>Valid until</th><th>Claims</th></tr></thead>
                <tbody>
                  {policies.map((p) => (
                    <tr key={p.id} {...row(`/farmers/${p.farmer.code}`)}>
                      <td className="lead" data-label="Farmer"><span><Link to={`/farmers/${p.farmer.code}`}><strong>{p.farmer.name}</strong></Link><br /><span className="small muted">{p.farmer.village}, {p.farmer.district}</span></span></td>
                      <td data-label="Field"><span>{p.plot.name}<br /><span className="small muted num">{p.code}</span></span></td>
                      <td data-label="Crop"><span>{options?.crops[p.plot.crop] ?? p.plot.crop}<br /><span className="small muted">{hectares(p.plot.area_hectares)}</span></span></td>
                      <td data-label="Covered" className="end num">{money(p.sum_insured)}</td>
                      <td data-label="Still available" className="end num">{money(p.remaining)}</td>
                      <td data-label="Valid until"><span>{date(p.end_date)}<br /><PolicyState p={p} /></span></td>
                      <td data-label="Claims">{p.open_claims ? <span className="badge wait">{p.open_claims} open</span> : p.claims || "None"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div></div>
          )}
        </>
      )}
    </Load>
  );
}

/* ---------------------------------------------------------------- one farmer */

export function FarmerPage() {
  const { code = "" } = useParams();
  const page = useFarmer(code);
  const options = useOptions().data;
  return (
    <Load query={page}>
      {({ farmer: f, plots, policies, claims }) => (
        <>
          <PageHead title={f.name} back="/officer/" sub={`${f.code}, ${f.village}, ${f.district}, ${f.state}`} />
          <div className="stack loose">
            <section className="card"><dl className="facts">
              <div><dt>Mobile</dt><dd className="num">{f.phone}</dd></div><div><dt>Name on the account</dt><dd>{f.account_name}</dd></div>
              <div><dt>Account number</dt><dd className="num">{f.account_number}</dd></div><div><dt>IFSC code</dt><dd>{f.bank_code}</dd></div>
            </dl></section>
            <section className="stack"><h2>Fields and policies</h2>
              <ul className="products">
                {plots.map((plot) => (
                  <li key={plot.id} className="card stack">
                    <div><h3>{plot.name}</h3><p className="muted">{options?.crops[plot.crop] ?? plot.crop}, {hectares(plot.area_hectares)}, survey no. {plot.survey_number}</p></div>
                    {policies.filter((p) => p.plot.id === plot.id).map((p) => (
                      <div key={p.id} className="stack tight" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
                        <div className="row between"><strong>{p.product.name}</strong><PolicyState p={p} /></div>
                        <p className="small muted">{p.code}, {date(p.start_date)} to {date(p.end_date)}</p>
                        <p>{money(p.remaining)} <span className="muted">of {money(p.sum_insured)} available</span></p>
                      </div>
                    ))}
                  </li>
                ))}
              </ul>
            </section>
            <section className="stack"><h2>Claims</h2>{claims.length ? <SmallClaims claims={claims} /> : <p className="muted">This farmer has not sent a claim.</p>}</section>
          </div>
        </>
      )}
    </Load>
  );
}

export function SmallClaims({ claims }: { claims: ClaimRow[] }) {
  return (
    <ul className="stack tight">
      {claims.map((c) => (
        <li key={c.code}><Link to={`/claims/${c.code}`} className="card card-link row between" style={{ padding: "0.8rem 1rem" }}>
          <span><strong className="num">{c.code}</strong><br /><span className="small muted">{c.cause_name}, {c.plot_name}, {date(c.damage_at)}</span></span>
          <span className="row">{c.amount != null && <strong>{money(c.amount)}</strong>}<StatusBadge status={c.status} /></span>
        </Link></li>
      ))}
    </ul>
  );
}

/* ---------------------------------------------------------------- claims */

const TABS = [["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"], ["all", "All"]] as const;

export function ClaimsPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "pending";
  const [text, setText] = useState(params.get("q") ?? "");
  const q = useDeferredValue(text.trim());
  const page = Math.max(1, Number(params.get("page")) || 1);
  const claims = useClaims(status, q, page);
  const go = (change: Record<string, string>) => setParams({ status, ...(q ? { q } : {}), ...change }, { replace: true });
  return (
    <>
      <PageHead title="Claims" sub={status === "pending" ? "The claim that waits longest is first." : undefined} />
      <div className="toolbar">
        <div className="filters" role="group" aria-label="Show claims">{TABS.map(([key, name]) => <button type="button" key={key} aria-pressed={status === key} onClick={() => go({ status: key })}>{name}</button>)}</div>
        <div className="search"><Search size={20} aria-hidden /><input className="input" type="search" placeholder="Claim ID, farmer or phone" aria-label="Search claims" value={text} maxLength={60} onChange={(e) => { setText(e.target.value); if (page > 1) go({ page: "1" }); }} /></div>
      </div>
      <Load query={claims}>
        {(c) => !c.claims.length
          ? <div className="card"><Empty title={q ? "Nothing found" : status === "pending" ? "All claims are decided" : "No claims here yet"}>{q ? "Check the spelling, or search in “All”." : status === "pending" ? "New claims appear here by themselves." : undefined}</Empty></div>
          : <>
              <ClaimTable claims={c.claims} />
              {c.pages > 1 && <nav className="pager" aria-label="Pages"><Button look="secondary" size="compact" disabled={page <= 1} onClick={() => go({ page: String(page - 1) })}>Back</Button><span>Page {c.page} of {c.pages}</span><Button look="secondary" size="compact" disabled={page >= c.pages} onClick={() => go({ page: String(page + 1) })}>Next</Button></nav>}
            </>}
      </Load>
    </>
  );
}

function ClaimTable({ claims }: { claims: OfficerRow[] }) {
  const row = useRow();
  return (
    <div className="table-box"><div className="card table-card">
      <table className="table">
        <thead><tr><th>Claim</th><th>Farmer</th><th>Damage</th><th>Flood check<br /><span className="small muted" style={{ fontWeight: 400 }}>experimental</span></th><th>Evidence</th><th>Sent</th><th>Status</th></tr></thead>
        <tbody>
          {claims.map((c) => (
            <tr key={c.code} {...row(`/claims/${c.code}`)}>
              <td className="lead" data-label="Claim"><span><Link to={`/claims/${c.code}`}><strong className="num code">{c.code}</strong></Link><br /><span className="small muted">{c.product_name}</span></span></td>
              <td data-label="Farmer"><span>{c.farmer_name}<br /><span className="small muted">{c.village}</span></span></td>
              <td data-label="Damage"><span>{c.cause_name}<br /><span className="small muted">{c.crop_name}, {date(c.damage_at)}</span></span></td>
              <td data-label="Flood check (experimental)">{c.damage_percent != null ? <span><strong>{estimate(c.damage_percent)}</strong><br /><span className="small muted">{c.damage_percent >= c.trigger_percent ? `${c.trigger_percent}% limit reached` : `below ${c.trigger_percent}% limit`}{c.test_model && <><br />test model</>}</span></span> : <span className="muted">{c.checking ? "Running" : "Manual"}</span>}</td>
              <td data-label="Evidence"><span>{plural(c.photos, "photo")}{c.warnings > 0 && <><br /><span className="small" style={{ color: "var(--wait)", fontWeight: 600 }}><TriangleAlert size={15} aria-hidden style={{ display: "inline", verticalAlign: "-2px" }} /> {plural(c.warnings, "warning")}</span></>}</span></td>
              <td data-label="Sent" className="keep">{ago(c.submitted_at)}</td>
              <td data-label="Status"><span><StatusBadge status={c.status} />{c.amount != null && <><br /><strong className="num">{money(c.amount)}</strong></>}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div></div>
  );
}

/* ---------------------------------------------------------------- messages */

export function NewsPage() {
  const notes = useNotes();
  const queries = useQueryClient();
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const items = notes.data?.items;
  useEffect(() => {
    const unread = items?.filter((n) => !n.read).map((n) => n.id) ?? [];
    if (!unread.length) return;
    setFresh((old) => new Set([...old, ...unread]));
    void api("/officer/notifications/read", { method: "POST" }).then(() => queries.invalidateQueries({ queryKey: ["notes"] }), () => undefined);
  }, [items, queries]);
  return (
    <>
      <PageHead title="Messages" />
      <section className="card stack" style={{ marginBottom: "var(--s4)" }}><h2 style={{ fontSize: "var(--t-lg)" }}>System</h2><Lights money /></section>
      <Load query={notes}>
        {({ items }) => !items.length ? <div className="card"><Empty title="No messages">You are told here if a decision could not be carried out.</Empty></div> : (
          <ul className="stack">{items.map((n) => (
            <li key={n.id} className="card stack tight">
              <div className="row between"><strong>{n.title}</strong><span className="row">{fresh.has(n.id) && <span className="badge info">New</span>}<span className="small muted">{ago(n.at)}</span></span></div>
              <p>{n.body}</p>{n.claim && <p><Link to={`/claims/${n.claim}`}>Open {n.claim}</Link></p>}
            </li>
          ))}</ul>
        )}
      </Load>
    </>
  );
}
