import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bug, Camera, CircleHelp, CloudLightning, Droplets, Flame, Images, Plane, RefreshCw, SquareDashedMousePointer, Sun, Trash2, type LucideIcon } from "lucide-react";
import { useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../../shared/api";
import { date, dateTime, hectares, indianNow, money, toIndianInputs } from "../../shared/format";
import { OutlineDialog, ScanResult, WrongType } from "../../shared/pictures";
import { useSession } from "../../shared/session";
import type { Claim, FarmerInfo, Home, ImageType, Options, Policy, Scan } from "../../shared/types";
import { Button, Dialog, Empty, LinkButton, Load, Loading, message, Notice, PageHead, Select, TextArea, TextInput, Tiles, useAction, useOnline } from "../../shared/ui";
import { useClaim, useHome, useOptions } from "../data";
import { emptyDraft, forget, openDraft, started, type Draft, type DraftFile, type DraftKeeper } from "../drafts";
import * as store from "../store";
import type { Errors } from "./plot-fields";

const CAUSE_ICONS: Record<string, LucideIcon> = { flood: Droplets, drought: Sun, storm: CloudLightning, pest: Bug, fire: Flame, other: CircleHelp };
const STEPS = ["Which field?", "What happened?", "Show the damage", "Picture from above", "Check and send"];
const STEP_OF: Record<string, number> = { policy_id: 0, crop: 0, cause: 1, damage_at: 1, description: 2, files: 2 };
const PHOTO_TYPES = "image/jpeg,image/png,image/webp";
const AERIAL_TYPES = PHOTO_TYPES + ",image/tiff,.tif,.tiff";

export function ReportPage() {
  const { code } = useParams();
  const options = useOptions();
  const home = useHome();
  return (
    <Load query={options}>{(o) => <Load query={home}>{(h) => (code ? <Correct code={code} options={o} home={h} /> : <Open slot="new" options={o} home={h} fresh={() => emptyDraft("new")} />)}</Load>}</Load>
  );
}

/** A rejected claim: everything is filled in already, the farmer only changes what was wrong. */
function Correct({ code, options, home }: { code: string; options: Options; home: Home }) {
  const claim = useClaim(code);
  return (
    <Load query={claim}>
      {(c) => {
        if (c.corrected_by) return <Empty title="Already sent again" action={<LinkButton to={`/claims/${c.corrected_by}`}>Open {c.corrected_by}</LinkButton>}>You corrected this claim before.</Empty>;
        if (c.status !== "rejected") return <Empty title="This claim cannot be changed" action={<LinkButton to={`/claims/${code}`}>Open the claim</LinkButton>}>Only a rejected claim can be corrected.</Empty>;
        const fresh = () => emptyDraft(code, {
          previous_code: code, policy_id: c.policy.id, crop: c.crop, cause: c.cause, description: c.description, ...toIndianInputs(c.damage_at),
          // all photos and the newest aerial image, which may have been added by the officer
          files: [...c.files.filter((f) => f.kind === "photo"), ...c.files.filter((f) => f.kind === "aerial").slice(-1)].map((f): DraftFile => ({ key: f.id, kind: f.kind, image_type: f.image_type, name: f.kind === "photo" ? "Photo from the first claim" : "Aerial image from the first claim", size: f.size, server: f, reused: true })),
        });
        return <Open slot={code} options={options} home={home} fresh={fresh} old={c} />;
      }}
    </Load>
  );
}

function Open(props: { slot: string; options: Options; home: Home; fresh: () => Draft; old?: Claim }) {
  const { user } = useSession<FarmerInfo>();
  const [keeper, setKeeper] = useState<DraftKeeper | null>(null);
  useEffect(() => {
    let on = true;
    void openDraft(user!.id, props.slot, props.fresh).then((k) => on && setKeeper(k));
    return () => { on = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.slot, user]);
  return keeper ? <Form key={keeper.draft.key} {...props} keeper={keeper} again={() => { forget(keeper); setKeeper(null); void openDraft(user!.id, props.slot, props.fresh).then(setKeeper); }} /> : <Loading />;
}

const usable = (p: Policy, days: number) => p.status !== "upcoming" && new Date(p.end_date + "T23:59:59+05:30").getTime() + days * 86_400_000 > Date.now();

function check(step: number, d: Draft, policy: Policy | undefined): Errors {
  if (step === 0) return { policy_id: policy ? undefined : "Please choose the field.", crop: d.crop ? undefined : "Please choose the crop." };
  if (step === 1) {
    const now = indianNow();
    let when: string | undefined;
    if (!d.date || !d.time) when = "Please enter the day and the time.";
    else if (`${d.date}T${d.time}` > `${now.date}T${now.time}`) when = "This is in the future. Please check the day and the time.";
    else if (policy && d.date < policy.start_date) when = `This policy started on ${date(policy.start_date)}. Damage before that day is not covered.`;
    else if (policy && d.date > policy.end_date) when = `This policy ended on ${date(policy.end_date)}. Damage after that day is not covered.`;
    return { cause: d.cause ? undefined : "Please choose what damaged the crop.", damage_at: when };
  }
  if (step === 2) return {
    description: d.description.trim().length >= 10 ? undefined : "Please write a little more (at least 10 letters).",
    files: d.files.some((f) => f.kind === "photo" && !f.error) ? undefined : "Please add at least one photo of the damage.",
  };
  return {};
}

function Form({ options, home, old, keeper, again }: { options: Options; home: Home; old?: Claim; keeper: DraftKeeper; again: () => void }) {
  const { draft: d, live } = useSyncExternalStore(keeper.subscribe, keeper.state);
  const navigate = useNavigate();
  const queries = useQueryClient();
  const [errors, setErrors] = useState<Errors>({});
  const [asking, setAsking] = useState(false);
  const policy = home.policies.find((p) => p.id === d.policy_id);
  const step = d.step;

  useEffect(() => {
    keeper.onSent = (claim) => {
      forget(keeper);
      queries.setQueryData(["claim", claim.code], claim);
      void queries.invalidateQueries({ queryKey: ["home"] });
      void queries.invalidateQueries({ queryKey: ["claims"] });
      if (claim.previous_code) void queries.invalidateQueries({ queryKey: ["claim", claim.previous_code] });
      navigate(`/claims/${claim.code}`, { replace: true, state: { sent: true } });
    };
    return () => { keeper.onSent = null; };
  }, [keeper, navigate, queries]);

  // the server refused the claim: open the step where it can be corrected
  const field = d.problem?.field;
  useEffect(() => {
    if (field && field in STEP_OF && keeper.draft.step === 4) { keeper.update({ step: STEP_OF[field] }); window.scrollTo(0, 0); }
  }, [field, keeper]);

  const set = (change: Partial<Draft>) => { keeper.update({ ...change, problem: undefined }); setErrors({}); };
  const go = (to: number) => { keeper.update({ step: to }); setErrors({}); window.scrollTo(0, 0); };
  const next = () => {
    if (step === 4) {
      for (const s of [0, 1, 2]) if (Object.values(check(s, d, policy)).some(Boolean)) { go(s); setErrors(check(s, d, policy)); return; }
      return keeper.send();
    }
    const found = check(step, d, policy);
    setErrors(found);
    if (Object.values(found).some(Boolean)) return void requestAnimationFrame(() => {
      const first = document.querySelector<HTMLElement>("[aria-invalid=true], .form-page .error");
      first?.scrollIntoView({ block: "center" });
      first?.focus({ preventScroll: true });
    });
    go(step + 1);
  };
  const shown: Errors = { ...errors, ...(field && !errors[field] ? { [field]: d.problem!.message } : {}) };
  const props = { d, set, options, home, policy, errors: shown, keeper, live };
  const busy = d.send;
  if (live.elsewhere) return <Empty title="Open in another window" action={<Button onClick={again}>Continue here</Button>}>You opened this claim in a newer window. Nothing is lost.</Empty>;
  if (d.problem?.code === "already_sent") return (
    <Empty title={`This claim has arrived as ${d.problem.claim}`} action={<Button onClick={async () => { const code = d.problem!.claim!; await keeper.discard(); navigate(`/claims/${code}`, { replace: true }); }}>Open {d.problem.claim}</Button>}>
      It was sent before your last change, so that change is not part of it. If the claim is rejected because of that, you can correct it.
    </Empty>
  );
  const aerial = d.files.some((f) => f.kind === "aerial");

  return (
    <form className="form-page" noValidate onSubmit={(e) => { e.preventDefault(); next(); }}>
      <div className="stack tight">
        <ol className="steps" aria-hidden>{STEPS.map((s, i) => <li key={s} className={i < step ? "done" : i === step ? "now" : ""} />)}</ol>
        <div className="row between small muted">
          <span>{old ? `Correcting ${old.code}, step` : "Step"} {step + 1} of {STEPS.length}</span>
          {started(d) && <span className="saved" style={live.saved ? undefined : { color: "var(--bad)" }}>{live.saved ? "Saved on this device" : "Not saved"}</span>}
        </div>
        <PageHead title={STEPS[step]} />
      </div>
      {old?.decision && step < 4 && <Notice look="bad"><strong>Why it was rejected: {old.decision.reason}.</strong><br />{old.decision.reason_text}</Notice>}
      {d.problem && (!field || !(field in STEP_OF)) && (
        <Notice look="bad" live>{d.problem.message}{d.problem.claim && <> <Link to={`/claims/${d.problem.claim}`}>Open {d.problem.claim}</Link></>}</Notice>
      )}
      {field === "damage_at" && d.problem?.claim && step === 1 && <Notice><Link to={`/claims/${d.problem.claim}`}>Open {d.problem.claim}</Link> to see what you already sent.</Notice>}
      {!live.saved && <Notice look="warn" live><strong>The storage of this phone is full.</strong> Your claim is not saved. Please keep the app open until it is sent, or free some space.</Notice>}
      <fieldset disabled={busy} className="stack loose">
        {step === 0 && <WhichField {...props} />}
        {step === 1 && <WhatHappened {...props} />}
        {step === 2 && <ShowDamage {...props} />}
        {step === 3 && <FromAbove {...props} />}
        {step === 4 && <Summary {...props} go={go} />}
      </fieldset>
      {busy && (live.waiting
        ? <Notice look="wait" live><strong>{live.reason ? "Not sent yet." : "Waiting for the internet."}</strong> {live.reason ? `${live.reason} The app tries again by itself while it is open.` : "Your claim is saved on this phone. It is sent as soon as the app is open and online."} <button type="button" className="btn quiet compact" onClick={() => keeper.cancelSend()}>Change something</button></Notice>
        : <Notice live><strong>Sending…</strong> {d.files.some((f) => !f.server) ? "The photos are sent first. Please keep the app open." : "Please wait a moment."}</Notice>)}
      <div className="step-actions">
        {step > 0 && <Button look="secondary" size="big" disabled={busy} onClick={() => go(step - 1)}>Back</Button>}
        <Button type="submit" size="big" busy={busy} disabled={step === 0 && !home.policies.length}>{step === 4 ? "Send claim" : step === 3 && !aerial ? "Skip" : "Next"}</Button>
      </div>
      {started(d) && !busy && <div style={{ textAlign: "center" }}><Button look="quiet" size="compact" icon={Trash2} onClick={() => setAsking(true)}>Delete this draft</Button></div>}
      <Dialog open={asking} onClose={() => setAsking(false)} title="Delete this draft?">
        <p>Everything you filled in, and the photos in this form, will be removed. Claims you already sent stay.</p>
        <div className="actions">
          <Button look="secondary" onClick={() => setAsking(false)}>Keep it</Button>
          <Button look="danger" onClick={async () => { setAsking(false); await keeper.discard(); if (old) { forget(keeper); navigate(`/claims/${old.code}`, { replace: true }); } else again(); }}>Delete</Button>
        </div>
      </Dialog>
    </form>
  );
}

type StepProps = { d: Draft; set: (change: Partial<Draft>) => void; options: Options; home: Home; policy?: Policy; errors: Errors; keeper: DraftKeeper; live: { progress: Record<string, number>; waiting: boolean; reason?: string } };

/* ---------------------------------------------------------------- 1. field, policy, crop */

function WhichField({ d, set, options, home, errors }: StepProps) {
  const policies = home.policies.filter((p) => usable(p, options.limits.claim_window_days) || p.id === d.policy_id);
  if (!policies.length)
    return <Empty title="No policy to claim on" action={home.plots.length ? <LinkButton to="/policies/new">Choose a policy</LinkButton> : <LinkButton to="/fields/new">Add a field</LinkButton>}>You can report damage once a field is covered by a policy.</Empty>;
  return (
    <>
      <Tiles legend="Field and policy" name="policy" width="17rem" value={d.policy_id} error={errors.policy_id}
        onChange={(id) => { const p = policies.find((x) => x.id === id)!; set({ policy_id: id, crop: p.plot.crop }); }}>
        {policies.map((p) => ({
          value: p.id, title: p.plot.name,
          body: <span className="stack tight"><span>{options.crops[p.plot.crop]}, {hectares(p.plot.area_hectares)}</span><span className="small muted">{p.product.name}{p.status === "ended" ? `, ended ${date(p.end_date)}` : ""}. Up to {money(p.remaining)}</span></span>,
        }))}
      </Tiles>
      {d.policy_id && <Select label="Damaged crop" options={Object.entries(options.crops)} value={d.crop} onChange={(e) => set({ crop: e.target.value })} error={errors.crop} />}
    </>
  );
}

/* ---------------------------------------------------------------- 2. cause and time */

function WhatHappened({ d, set, options, policy, errors }: StepProps) {
  const now = indianNow();
  const covered = !policy || !d.cause || policy.product.causes.includes(d.cause);
  return (
    <>
      <Tiles legend="What damaged the crop?" name="cause" value={d.cause} onChange={(cause) => set({ cause })} error={errors.cause}>
        {Object.entries(options.causes).map(([key, title]) => { const Icon = CAUSE_ICONS[key] ?? CircleHelp; return { value: key, title, icon: <Icon size={26} aria-hidden color="var(--field-600)" /> }; })}
      </Tiles>
      {!covered && <Notice look="warn" live><strong>{policy!.product.name} does not list this cause.</strong> You can still send the claim, but it will probably be rejected.</Notice>}
      <div className="stack tight">
        <span className="legend">When did it happen?</span>
        <div className="row">
          <Button look="secondary" size="compact" onClick={() => set({ date: now.date, time: d.time || now.time })}>Today</Button>
          <Button look="secondary" size="compact" onClick={() => set({ date: indianNow(-1).date, time: d.time || "12:00" })}>Yesterday</Button>
        </div>
        <div className="grid-2" style={{ gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 12 }}>
          <TextInput label="Day" type="date" min={policy?.start_date} max={now.date} value={d.date} onChange={(e) => set({ date: e.target.value })} aria-invalid={errors.damage_at ? true : undefined} />
          <TextInput label="Time (about)" type="time" value={d.time} onChange={(e) => set({ time: e.target.value })} />
        </div>
        {errors.damage_at && <Notice look="bad" live><span className="error" tabIndex={-1}>{errors.damage_at}</span></Notice>}
      </div>
    </>
  );
}

/* ---------------------------------------------------------------- 3. description and photos */

function ShowDamage({ d, set, options, errors, keeper, live }: StepProps) {
  const photos = d.files.filter((f) => f.kind === "photo");
  const left = options.limits.photos - photos.length;
  const [tooBig, setTooBig] = useState("");
  const add = async (files: FileList | null) => {
    setTooBig("");
    set({});                                   // an old "please add a photo" goes away
    const chosen = [...(files ?? [])];
    if (chosen.length > left) setTooBig(`Only ${options.limits.photos} photos are possible, so the last ${chosen.length - left} ${chosen.length - left === 1 ? "was" : "were"} not added.`);
    for (const f of chosen.slice(0, left)) {
      if (f.size > options.limits.photo_mb * 1024 * 1024) setTooBig(`${f.name} is larger than ${options.limits.photo_mb} MB. Please choose a smaller photo.`);
      else await keeper.add(f, "photo");
    }
  };
  return (
    <>
      <TextArea label="Tell us what happened" hint="For example: how much of the field is damaged, and for how long." maxLength={2000} value={d.description} onChange={(e) => set({ description: e.target.value })} error={errors.description} />
      <div className="stack">
        <div><span className="legend">Photos of the damage</span><p className="small muted">Stand in the field. One photo of the whole field, then some close ones. At most {options.limits.photos}.</p></div>
        {left > 0 && (
          <div className="pick">
            <Drop icon={Camera} text="Take a photo" accept={PHOTO_TYPES} camera onPick={add} />
            <Drop icon={Images} text="Choose photos" accept={PHOTO_TYPES} many onPick={add} />
          </div>
        )}
        {(tooBig || errors.files) && <Notice look="bad" live><span className="error" tabIndex={-1}>{tooBig || errors.files}</span></Notice>}
        <Uploads files={photos} keeper={keeper} live={live} />
      </div>
    </>
  );
}

function Drop({ icon: Icon, text, accept, camera, many, onPick }: { icon: LucideIcon; text: string; accept: string; camera?: boolean; many?: boolean; onPick: (files: FileList | null) => void }) {
  return (
    <label className="drop">
      <Icon size={30} aria-hidden />{text}
      <input type="file" accept={accept} capture={camera ? "environment" : undefined} multiple={many} onChange={(e) => { onPick(e.target.files); e.target.value = ""; }} />
    </label>
  );
}

function Uploads({ files, keeper, live }: { files: DraftFile[]; keeper: DraftKeeper; live: StepProps["live"] }) {
  if (!files.length) return null;
  return <ul className="uploads">{files.map((f, i) => <Upload key={f.key} file={f} name={f.reused ? f.name : f.kind === "aerial" ? "Aerial image" : `Photo ${i + 1}`} keeper={keeper} live={live} />)}</ul>;
}

function useLocalPicture(file: DraftFile): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let made = "";
    let on = true;
    void store.get<Blob>("blob:" + file.key).then((b) => { if (on && b && !/tiff?$/i.test(b.type || file.name)) setUrl((made = URL.createObjectURL(b))); });
    return () => { on = false; if (made) URL.revokeObjectURL(made); };
  }, [file.key, file.name]);
  return url ?? file.server?.thumb ?? null;            // the copy on the phone also works without internet
}

function Upload({ file: f, name, keeper, live }: { file: DraftFile; name: string; keeper: DraftKeeper; live: StepProps["live"] }) {
  const picture = useLocalPicture(f);
  const [unreadable, setUnreadable] = useState(false);
  const share = live.progress[f.key] ?? 0;
  return (
    <li className={`upload ${f.error ? "failed" : ""}`}>
      {picture && !unreadable ? <img src={picture} alt="" onError={() => setUnreadable(true)} /> : <span className="blank"><Images size={22} aria-hidden /></span>}
      <div style={{ minWidth: 0 }}>
        <p className="name">{name}</p>
        {f.error ? <p className="small" style={{ color: "var(--bad)" }} role="alert">{f.error}</p>
          : f.server ? <p className="small" style={{ color: "var(--ok)" }}>{f.reused ? "Already uploaded" : "Uploaded"}</p>
          : live.waiting ? <p className="small muted">On this phone. {live.reason ?? "Waiting for the internet"}</p>
          : <><p className="small muted">Uploading {Math.round(share * 100)}%</p><div className="bar"><i style={{ width: `${share * 100}%` }} /></div></>}
      </div>
      <div className="row nowrap" style={{ gap: 0 }}>
        {f.error && <button type="button" className="icon-btn" aria-label={`Try ${name} again`} onClick={() => keeper.retry(f.key)}><RefreshCw size={20} /></button>}
        <button type="button" className="icon-btn" aria-label={`Remove ${name}`} onClick={() => keeper.drop(f.key)}><Trash2 size={20} /></button>
      </div>
    </li>
  );
}

/* ---------------------------------------------------------------- 4. aerial image and flood check */

function FromAbove({ d, options, keeper, live }: StepProps) {
  const [type, setType] = useState<ImageType | "">("");
  const [tooBig, setTooBig] = useState("");
  const file = d.files.find((f) => f.kind === "aerial");
  const flood = d.cause === "flood";
  const add = async (files: FileList | null) => {
    setTooBig("");
    const f = files?.[0];
    if (!f || !type) return;
    if (f.size > options.limits.aerial_mb * 1024 * 1024) return setTooBig(`This image is larger than ${options.limits.aerial_mb} MB.`);
    await keeper.add(f, "aerial", type);
  };
  const retype = useAction(async (f: DraftFile) => keeper.retype(f.key, f.image_type === "colour" ? "infrared" : "colour"));
  if (file) return (
    <>
      <Uploads files={[file]} keeper={keeper} live={live} />
      {file.server && <WrongType file={file.server} busy={retype.busy} onChange={file.reused ? undefined : () => retype.start(file)} />}
      {flood ? file.server && <FloodCheck file={file} keeper={keeper} /> : <ManualOnly cause={options.causes[d.cause]} />}
    </>
  );
  return (
    <>
      <p>Do you have a picture of the field from a drone or an aircraft? If not, just skip this step. The insurance officer can add one later.</p>
      {flood ? <Notice>We check the image for flood water and show you how much of the crop is flooded.</Notice> : <ManualOnly cause={options.causes[d.cause]} />}
      <Tiles legend="What kind of picture is it?" name="image_type" value={type} onChange={setType} width="13rem">
        {[
          { value: "colour" as const, title: "Normal colours", icon: <Swatch colours={["#4c7a3a", "#86a55b", "#6d8f86", "#8c7a55"]} />, body: <span className="small muted">Plants look green</span> },
          { value: "infrared" as const, title: "Infrared", icon: <Swatch colours={["#c8463f", "#e0887a", "#4f7f8f", "#9aa7a5"]} />, body: <span className="small muted">Plants look red or pink</span> },
        ]}
      </Tiles>
      {type && <div className="pick"><Drop icon={Plane} text="Choose the image" accept={AERIAL_TYPES} onPick={add} /></div>}
      {tooBig && <Notice look="bad" live>{tooBig}</Notice>}
      <p className="small muted">A photo taken with your phone while standing in the field belongs to the step before. It cannot be used here.</p>
    </>
  );
}

const Swatch = ({ colours }: { colours: string[] }) => <span className="swatch" aria-hidden style={{ background: `linear-gradient(105deg, ${colours.map((c, i) => `${c} ${i * 25}% ${(i + 1) * 25 - 1}%`).join(", ")})` }} />;
export const ManualOnly = ({ cause }: { cause?: string }) => (
  <Notice look="calm"><strong>Needs manual assessment.</strong> The automatic check works for flood only. For {cause?.toLowerCase() ?? "this cause"}, an insurance officer looks at your photos.</Notice>
);

export const useScan = (id?: string) => useQuery({
  queryKey: ["scan", id], enabled: !!id, queryFn: () => api<Scan>(`/farmer/scans/${id}`),
  refetchInterval: (q) => (!q.state.data || ["queued", "running"].includes(q.state.data.state) ? 1200 : false),
});

function FloodCheck({ file, keeper }: { file: DraftFile; keeper: DraftKeeper }) {
  const scan = useScan(file.scan);
  const online = useOnline();
  const [marking, setMarking] = useState(false);
  const begin = useAction(async (outline: [number, number][] | null) => { setMarking(false); await keeper.scan(file.key, outline); });
  const missing = !file.scan && !file.reused;
  const { start } = begin;
  useEffect(() => { if (missing && online) void start(null); }, [missing, online, start]);
  if (file.reused) return <Notice>This image was already sent with your first claim. Its flood check is used again.</Notice>;
  const running = scan.data && ["queued", "running"].includes(scan.data.state);
  return (
    <section className="card stack" aria-label="Flood check">
      {begin.error ? <Notice look="warn" live>{message(begin.error)} <button type="button" className="btn quiet compact" onClick={() => start(file.outline ?? null)}>Try again</button></Notice>
        : scan.data ? <ScanResult scan={scan.data} /> : <Loading><p className="muted">Starting the flood check…</p></Loading>}
      {running && <p className="small">You do not have to wait. Tap Next, the result is added to your claim.</p>}
      {scan.data && !running && file.server && (
        <>
          <Button look="secondary" icon={SquareDashedMousePointer} onClick={() => setMarking(true)}>{file.outline ? "Change the marked field" : "Mark only my field"}</Button>
          <OutlineDialog picture={file.server} start={file.outline ?? null} open={marking} onClose={() => setMarking(false)} onSave={(o) => start(o)} />
        </>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- 5. summary */

function Summary({ d, options, policy, keeper, live, go }: StepProps & { go: (step: number) => void }) {
  const aerial = d.files.find((f) => f.kind === "aerial");
  const photos = d.files.filter((f) => f.kind === "photo");
  const scan = useScan(d.cause === "flood" ? aerial?.scan : undefined).data;
  const pending = d.files.filter((f) => !f.server);
  const online = useOnline();
  const when = useMemo(() => (d.date && d.time ? dateTime(`${d.date}T${d.time}:00+05:30`) : "–"), [d.date, d.time]);
  return (
    <>
      <Part title="Field" onEdit={() => go(0)}>
        <dl className="lines">
          <div><dt>Field</dt><dd>{policy?.plot.name}</dd></div>
          <div><dt>Policy</dt><dd>{policy?.product.name}, {policy?.code}</dd></div>
          <div><dt>Crop</dt><dd>{options.crops[d.crop]}</dd></div>
        </dl>
      </Part>
      <Part title="What happened" onEdit={() => go(1)}>
        <dl className="lines">
          <div><dt>Cause</dt><dd>{options.causes[d.cause]}</dd></div>
          <div><dt>When</dt><dd>{when}</dd></div>
        </dl>
        {policy && d.cause && !policy.product.causes.includes(d.cause) && <Notice look="warn">Your policy does not list this cause.</Notice>}
      </Part>
      <Part title={`Description and photos (${photos.length})`} onEdit={() => go(2)}>
        <p style={{ whiteSpace: "pre-wrap" }}>{d.description}</p>
        <ul className="shots">{photos.map((f, i) => <li key={f.key} className="shot"><Thumb file={f} name={`Photo ${i + 1}`} /></li>)}</ul>
      </Part>
      <Part title="Picture from above" onEdit={() => go(3)}>
        {!aerial ? <p className="muted">None. An officer can add one later.</p>
          : aerial.server?.wrong_type ? <WrongType file={aerial.server} />
          : d.cause !== "flood" ? <ManualOnly cause={options.causes[d.cause]} />
          : aerial.reused ? <p className="muted">From your first claim</p>
          : scan ? <ScanResult scan={scan} notes={false} /> : <p className="muted">The flood check is running. The result is added to your claim.</p>}
      </Part>
      {!!pending.length && <Uploads files={pending} keeper={keeper} live={live} />}
      {!online && <Notice look="wait">You are offline. Tap “Send claim” anyway: it is saved, and sent when you are online again.</Notice>}
      <Notice look="calm">After sending, your claim is written on the blockchain. It cannot be changed any more, so please check it once.</Notice>
    </>
  );
}

function Thumb({ file, name }: { file: DraftFile; name: string }) {
  const picture = useLocalPicture(file);
  return picture ? <img src={picture} alt={name} /> : <span className="sr">{name}</span>;
}

function Part({ title, onEdit, children }: { title: string; onEdit: () => void; children: ReactNode }) {
  return (
    <section className="card stack">
      <div className="row between nowrap"><h2 style={{ fontSize: "var(--t-lg)" }}>{title}</h2><Button look="quiet" size="compact" onClick={onEdit} aria-label={`Change: ${title}`}>Change</Button></div>
      {children}
    </section>
  );
}
