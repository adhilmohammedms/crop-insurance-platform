import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CircleAlert, FilePenLine, MapPin, Megaphone, Plus, Sprout } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api, ApiError } from "../../shared/api";
import { acres, ago, date, hectares, money } from "../../shared/format";
import { ParcelArt, ParcelMeter } from "../../shared/parcels";
import { useSession } from "../../shared/session";
import type { FarmerInfo, Home, Options, Plot, Policy } from "../../shared/types";
import { Button, ChainBadge, Empty, LinkButton, Load, message, Notice, PageHead, Select, Skeleton, StatusBadge, useAction, usePageTitle, useToast } from "../../shared/ui";
import { useClaims, useHome, useOptions } from "../data";
import { DraftKeeper, watchDrafts, type Draft } from "../drafts";
import { CauseChips, checkPlot, emptyPlot, PlotFields, plotBody, ProductTiles, type Errors } from "./plot-fields";

export function HomePage() {
  const { user } = useSession<FarmerInfo>();
  const home = useHome();
  usePageTitle("Home");
  return (
    <div className="stack loose">
      <div>
        <h1 tabIndex={-1}>Hello, {user!.name.split(" ")[0]}</h1>
        <p className="muted row" style={{ gap: 4 }}><MapPin size={17} aria-hidden />{user!.village}, {user!.district}</p>
      </div>
      <Unfinished />
      <section className="report-card" aria-labelledby="report-title">
        <ParcelArt />
        <div className="words">
          <h2 id="report-title">Is your crop damaged?</h2>
          <p>Take photos and send your claim. It takes about 5 minutes.</p>
          <LinkButton to="/claims/new" look="accent" size="big" icon={Megaphone}>Report damage</LinkButton>
        </div>
      </section>
      <Load query={home} skeleton={<><Skeleton height={86} /><Skeleton height={230} /></>}>{(h) => <Body home={h} />}</Load>
    </div>
  );
}

function Unfinished() {
  const { user } = useSession<FarmerInfo>();
  const [drafts, setDrafts] = useState<Draft[]>([]);
  useEffect(() => {
    const load = () => void DraftKeeper.all(user!.id).then(setDrafts);
    load();
    return watchDrafts(load);
  }, [user]);
  return drafts.map((d) => {
    const refused = !d.send && d.problem;
    return (
      <Link key={d.slot} to={d.previous_code ? `/claims/${d.previous_code}/correct` : "/claims/new"} className={`card card-link row nowrap unfinished ${refused ? "refused" : ""}`}>
        {refused ? <CircleAlert size={26} aria-hidden color="var(--bad)" /> : <FilePenLine size={26} aria-hidden />}
        <span className="grow">
          <strong>{refused ? "Your claim was not sent" : d.send ? "A claim is waiting to be sent" : d.previous_code ? `Finish correcting ${d.previous_code}` : "Finish your claim"}</strong><br />
          <span className="small">{refused ? refused.message : `Saved on this phone ${ago(new Date(d.updated).toISOString())}`}</span>
        </span>
        <ArrowRight aria-hidden />
      </Link>
    );
  });
}

function Body({ home }: { home: Home }) {
  const claims = useClaims();
  const options = useOptions();
  const recent = claims.data?.claims.slice(0, 2) ?? [];
  const active = home.policies.filter((p) => p.status !== "ended");
  const ended = home.policies.filter((p) => p.status === "ended");
  return (
    <>
      <nav className="counts" aria-label="My claims">
        <Link to="/claims?show=pending"><b>{home.claims.pending}</b><span>Pending</span></Link>
        <Link to="/claims?show=approved"><b>{home.claims.approved}</b><span>Approved</span></Link>
        <Link to="/claims?show=rejected"><b>{home.claims.rejected}</b><span>Rejected</span></Link>
      </nav>
      <div className="home-grid">
        <section className="stack" aria-labelledby="cover-title">
          <h2 id="cover-title">Your cover</h2>
          {active.map((p) => <PolicyCard key={p.id} policy={p} options={options.data} />)}
          {!active.length && <div className="card"><Empty title="No active policy" action={home.plots.length ? <LinkButton to="/policies/new">Choose a policy</LinkButton> : <LinkButton to="/fields/new">Add a field</LinkButton>}>Choose a policy for one of your fields to be covered.</Empty></div>}
          {!!ended.length && <details className="card"><summary>Policies that ended ({ended.length})</summary><div className="stack" style={{ marginTop: 12 }}>{ended.map((p) => <PolicyCard key={p.id} policy={p} options={options.data} />)}</div></details>}
        </section>
        <div className="stack loose">
          {!!recent.length && (
            <section className="stack" aria-labelledby="recent-title">
              <div className="section-head"><h2 id="recent-title">Latest claims</h2><Link to="/claims">See all</Link></div>
              {recent.map((c) => (
                <Link key={c.code} to={`/claims/${c.code}`} className={`card card-link claim-card ${c.status}`}>
                  <div className="row between"><strong className="num">{c.code}</strong><StatusBadge status={c.status} /></div>
                  <span className="small muted">{c.cause_name}, {c.plot_name}</span>
                  {c.amount != null && <strong>{money(c.amount)}</strong>}
                </Link>
              ))}
            </section>
          )}
          <section className="stack" aria-labelledby="fields-title">
            <h2 id="fields-title">Your fields</h2>
            <div className="card">
              {home.plots.map((p) => <PlotLine key={p.id} plot={p} crops={options.data?.crops} policies={home.policies} />)}
              {!home.plots.length && <p className="muted">You have not added a field yet.</p>}
              <div style={{ marginTop: "var(--s4)" }}><LinkButton to="/fields/new" look="secondary" icon={Plus} block>Add a field</LinkButton></div>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}

function PlotLine({ plot, crops, policies }: { plot: Plot; crops?: Record<string, string>; policies: Policy[] }) {
  const covered = policies.some((p) => p.plot.id === plot.id && p.status !== "ended");
  return (
    <div className="plot-line">
      <span className="art"><Sprout size={22} aria-hidden /></span>
      <div>
        <strong>{plot.name}</strong>
        <p className="small muted">{crops?.[plot.crop] ?? plot.crop}, {hectares(plot.area_hectares)} ({acres(plot.area_hectares)})</p>
        <p className="small muted">Survey no. {plot.survey_number}, {plot.code}</p>
        {!covered && <Link className="small" to={`/policies/new?plot=${plot.id}`}>Not covered. Choose a policy</Link>}
      </div>
    </div>
  );
}

function PolicyCard({ policy: p, options }: { policy: Policy; options?: Options }) {
  return (
    <Link to={`/policies/${p.id}`} className="card card-link stack">
      <div className="row between"><h3>{p.product.name}</h3><PolicyState policy={p} /></div>
      <p className="muted">{p.plot.name}, {options?.crops[p.plot.crop] ?? p.plot.crop}</p>
      <div>
        <p className="cover-money">{money(p.remaining)}</p>
        <p className="small muted">{p.used ? `left of ${money(p.sum_insured)}` : "is the most you can get"}</p>
      </div>
      <ParcelMeter share={p.remaining / p.sum_insured} label={`${money(p.remaining)} of ${money(p.sum_insured)} still available`} />
      {options && <CauseChips product={p.product} options={options} />}
      <p className="small muted">Until {date(p.end_date)}</p>
    </Link>
  );
}

export const PolicyState = ({ policy: p }: { policy: Policy }) =>
  p.status === "active" ? <span className="badge ok">Active</span> : p.status === "upcoming" ? <span className="badge info">Starts {date(p.start_date)}</span> : <span className="badge">Ended</span>;

export function PolicyPage() {
  const { id } = useParams();
  const home = useHome();
  const options = useOptions();
  return (
    <Load query={home}>
      {(h) => {
        const p = h.policies.find((x) => x.id === id);
        if (!p) return <Empty title="Policy not found" action={<LinkButton to="/">Go to home</LinkButton>} />;
        return <Load query={options}>{(o) => (
          <>
            <PageHead title={p.product.name} back="/" sub={`${p.plot.name}, ${p.code}`}><PolicyState policy={p} /></PageHead>
            <div className="two-col">
              <div className="stack">
                <section className="card stack">
                  <h2>What you can get</h2>
                  <div><p className="cover-money">{money(p.remaining)}</p><p className="muted">of {money(p.sum_insured)} is still available{p.used ? `, ${money(p.used)} was already paid` : ""}.</p></div>
                  <ParcelMeter share={p.remaining / p.sum_insured} label={`${money(p.remaining)} of ${money(p.sum_insured)} still available`} />
                  <p className="small muted">The insurance officer decides the amount for each claim. A payment is usually considered when at least {p.trigger_percent}% of the field is damaged.</p>
                </section>
                <section className="card stack"><h2>What is covered</h2><CauseChips product={p.product} options={o} /><p className="muted">{p.product.summary}</p></section>
              </div>
              <section className="card">
                <dl className="lines">
                  <div><dt>Policy ID</dt><dd className="num">{p.code}</dd></div>
                  <div><dt>Field</dt><dd>{p.plot.name}</dd></div>
                  <div><dt>Crop</dt><dd>{o.crops[p.plot.crop]}</dd></div>
                  <div><dt>Size</dt><dd>{hectares(p.plot.area_hectares)}</dd></div>
                  <div><dt>First day</dt><dd>{date(p.start_date)}</dd></div>
                  <div><dt>Last day</dt><dd>{date(p.end_date)}</dd></div>
                  <div><dt>Price</dt><dd>{money(p.premium)}</dd></div>
                </dl>
                <div style={{ marginTop: 12 }}><ChainBadge state={p.chain.state} /></div>
              </section>
            </div>
          </>
        )}</Load>;
      }}
    </Load>
  );
}

export function AddFieldPage() {
  const options = useOptions();
  return <><PageHead title="Add a field" back="/" /><Load query={options}>{(o) => <FieldForm options={o} />}</Load></>;
}

function FieldForm({ options }: { options: Options }) {
  const [plot, setPlot] = useState(emptyPlot);
  const [errors, setErrors] = useState<Errors>({});
  const navigate = useNavigate();
  const queries = useQueryClient();
  const toast = useToast();
  const save = useAction(async () => {
    const found = checkPlot(plot);
    setErrors(found);
    if (Object.values(found).some(Boolean)) return void requestAnimationFrame(() => document.querySelector<HTMLElement>("[aria-invalid=true]")?.focus());
    try {
      const added = await api<Plot>("/farmer/plots", { body: plotBody(plot) });
      await queries.invalidateQueries({ queryKey: ["home"] });
      toast("The field was added.");
      navigate(`/policies/new?plot=${added.id}`, { replace: true });
    } catch (e) {
      if (e instanceof ApiError && e.field) setErrors({ [e.field]: e.message }); else throw e;
    }
  });
  return (
    <form className="form-page" noValidate onSubmit={(e) => { e.preventDefault(); void save.start(); }}>
      {!!save.error && <Notice look="bad" live>{message(save.error)}</Notice>}
      <div className="stack"><PlotFields options={options} errors={errors} value={plot} onChange={setPlot} /></div>
      <div className="step-actions"><Button type="submit" size="big" busy={save.busy}>Save the field</Button></div>
    </form>
  );
}

export function AddPolicyPage() {
  const options = useOptions();
  const home = useHome();
  return <><PageHead title="Choose a policy" back="/" /><Load query={options}>{(o) => <Load query={home}>{(h) => <PolicyForm options={o} home={h} />}</Load>}</Load></>;
}

function PolicyForm({ options, home }: { options: Options; home: Home }) {
  const [params] = useSearchParams();
  const [plotId, setPlotId] = useState(params.get("plot") ?? (home.plots.length === 1 ? home.plots[0].id : ""));
  const [product, setProduct] = useState("");
  const navigate = useNavigate();
  const queries = useQueryClient();
  const toast = useToast();
  const plot = home.plots.find((p) => p.id === plotId);
  const save = useAction(async () => {
    await api("/farmer/policies", { body: { plot_id: plotId, product_code: product } });
    await queries.invalidateQueries({ queryKey: ["home"] });
    toast("Your field is covered from today.");
    navigate("/", { replace: true });
  });
  if (!home.plots.length) return <Empty title="Add a field first" action={<LinkButton to="/fields/new">Add a field</LinkButton>} />;
  return (
    <form className="form-page" onSubmit={(e) => { e.preventDefault(); void save.start(); }}>
      {!!save.error && <Notice look="bad" live>{message(save.error)}</Notice>}
      <Select label="Field" empty="Choose the field" value={plot ? plotId : ""} onChange={(e) => { setPlotId(e.target.value); setProduct(""); }} options={home.plots.map((p) => [p.id, `${p.name}, ${options.crops[p.crop]}, ${hectares(p.area_hectares)}`])} />
      {plot && <ProductTiles options={options} crop={plot.crop} area={plot.area_hectares} value={product} onChange={setProduct} />}
      <Notice>The cover starts today. Damage from before today is not covered. In this demo you pay with test money.</Notice>
      <div className="step-actions"><Button type="submit" size="big" busy={save.busy} disabled={!plot || !product}>Take this policy</Button></div>
    </form>
  );
}
