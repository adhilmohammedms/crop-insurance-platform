import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api, ApiError } from "../../shared/api";
import { hectares, money } from "../../shared/format";
import { Logo } from "../../shared/parcels";
import { useSession } from "../../shared/session";
import type { FarmerInfo, Options } from "../../shared/types";
import { Button, Load, message, Notice, OfflineBar, PageHead, PasswordInput, Select, TextInput, useAction } from "../../shared/ui";
import { useOptions } from "../data";
import { areaHectares, checkPlot, emptyPlot, PlotFields, plotBody, ProductTiles, type Errors } from "./plot-fields";

const EMPTY = { name: "", phone: "", village: "", district: "", state: "", account_name: "", bank_code: "", product_code: "", plot: emptyPlot };
const STEPS = ["About you", "Your field", "Your policy", "Bank account", "Check"];
const KEY = "register";
const STEP_OF: Record<string, number> = { name: 0, phone: 0, password: 0, village: 0, district: 0, state: 0, survey_number: 1, crop: 1, area_hectares: 1, product_code: 2, account_name: 3, account_number: 3, bank_code: 3 };

/** What was typed survives closing the page. The password and the account number are never stored. */
const restore = (): typeof EMPTY => { try { return { ...EMPTY, ...JSON.parse(sessionStorage.getItem(KEY) ?? "{}") }; } catch { return EMPTY; } };

export function RegisterPage() {
  const options = useOptions();
  return (
    <>
      <header className="app-top"><div className="inner"><Link to="/login" className="brand"><Logo />CropShield</Link></div></header>
      <OfflineBar>You are offline. Creating an account needs the internet.</OfflineBar>
      <div className="no-tabs" style={{ display: "contents" }}><main className="app-main narrow"><Load query={options}>{(o) => <Form options={o} />}</Load></main></div>
    </>
  );
}

function Form({ options }: { options: Options }) {
  const { signIn } = useSession<FarmerInfo>();
  const [step, setStep] = useState(0);
  const [data, setData] = useState(restore);
  const [password, setPassword] = useState("");
  const [account, setAccount] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  useEffect(() => { try { sessionStorage.setItem(KEY, JSON.stringify(data)); } catch { /* storage is off */ } }, [data]);
  const set = (change: Partial<typeof EMPTY>) => setData((d) => ({ ...d, ...change }));
  const text = (field: keyof typeof EMPTY) => ({ value: data[field] as string, onChange: (e: { target: { value: string } }) => set({ [field]: e.target.value }), error: errors[field] });

  const check = (at: number): Errors => {
    const need = (value: string, what: string) => (value.trim().length >= 2 ? undefined : `Please enter ${what}.`);
    if (at === 0) return {
      name: need(data.name, "your name"), phone: /^(\+?91|0)?([6-9]\d{9}|555\d{7})$/.test(data.phone.replace(/[\s\-()]/g, "")) ? undefined : "Please enter a 10-digit mobile number.",
      password: password.length >= 8 ? undefined : "The password needs at least 8 characters.", village: need(data.village, "your village"), district: need(data.district, "your district"),
      state: data.state ? undefined : "Please choose your state.",
    };
    if (at === 1) return checkPlot(data.plot);
    if (at === 2) return { product_code: options.products.find((p) => p.code === data.product_code)?.crops.includes(data.plot.crop) ? undefined : "Please choose a policy." };
    if (at === 3) return {
      account_name: need(data.account_name, "the name on the account"), account_number: /^\d{9,18}$/.test(account.replace(/[\s-]/g, "")) ? undefined : "The account number should have 9 to 18 digits.",
      bank_code: /^[A-Z]{4}0[A-Z0-9]{6}$/i.test(data.bank_code.trim()) ? undefined : "The IFSC code has 11 characters, for example DEMO0123456.",
    };
    return {};
  };
  const show = (found: Errors) => {
    setErrors(found);
    requestAnimationFrame(() => document.querySelector<HTMLElement>("[aria-invalid=true], fieldset .error")?.scrollIntoView({ block: "center" }));
    requestAnimationFrame(() => document.querySelector<HTMLElement>("[aria-invalid=true]")?.focus({ preventScroll: true }));
  };
  const go = (to: number) => { setErrors({}); setStep(to); window.scrollTo(0, 0); };

  const send = useAction(async () => {
    try {
      const { plot, ...person } = data;
      const answer = await api<{ farmer: FarmerInfo }>("/farmer/register", { body: { ...person, password, account_number: account, plot: plotBody(plot) } });
      sessionStorage.removeItem(KEY);
      await signIn(answer.farmer);
    } catch (error) {
      const field = error instanceof ApiError ? error.field : undefined;
      if (!field || !(field in STEP_OF)) throw error;
      setStep(STEP_OF[field]);
      show({ [field]: message(error) });
    }
  });
  const next = () => {
    if (step === 4) return void send.start();
    const found = check(step);
    if (Object.values(found).some(Boolean)) return show(found);
    if (step === 0 && !data.account_name) set({ account_name: data.name });
    go(step + 1);
  };

  const area = areaHectares(data.plot);
  const product = options.products.find((p) => p.code === data.product_code);
  return (
    <form className="form-page" noValidate onSubmit={(e) => { e.preventDefault(); next(); }}>
      <div className="stack tight">
        <ol className="steps" aria-hidden>{STEPS.map((s, i) => <li key={s} className={i < step ? "done" : i === step ? "now" : ""} />)}</ol>
        <p className="small muted">Step {step + 1} of {STEPS.length}</p>
        <PageHead title={STEPS[step]} />
      </div>
      <div className="stack">
        {step === 0 && (
          <>
            {options.demo && <Notice look="warn">This is a demo. Please use made-up details, not your real ones.</Notice>}
            <TextInput label="Your name" autoComplete="name" maxLength={80} {...text("name")} />
            <TextInput label="Mobile number" type="tel" inputMode="tel" autoComplete="username" hint="You log in with this number. For the demo, use one that starts with 555." {...text("phone")} />
            <PasswordInput label="Password" hint="At least 8 characters" autoComplete="new-password" maxLength={128} value={password} onChange={(e) => setPassword(e.target.value)} error={errors.password} />
            <TextInput label="Village" maxLength={80} {...text("village")} />
            <TextInput label="District" maxLength={80} {...text("district")} />
            <Select label="State" empty="Choose your state" options={options.states.map((s) => [s, s])} {...text("state")} />
          </>
        )}
        {step === 1 && <PlotFields options={options} errors={errors} value={data.plot} onChange={(plot) => set({ plot })} />}
        {step === 2 && <ProductTiles options={options} crop={data.plot.crop} area={area} value={data.product_code} onChange={(product_code) => { set({ product_code }); setErrors({}); }} error={errors.product_code} />}
        {step === 3 && (
          <>
            <p>If a claim is approved, the money goes to this account. In this demo no real bank is used.</p>
            <TextInput label="Name on the account" maxLength={80} {...text("account_name")} />
            <TextInput label="Account number" inputMode="numeric" autoComplete="off" maxLength={24} value={account} onChange={(e) => setAccount(e.target.value)} error={errors.account_number} />
            <TextInput label="IFSC code" hint={options.demo ? "For the demo: DEMO0123456" : "11 characters, printed on your cheque book"} autoCapitalize="characters" autoComplete="off" maxLength={11} {...text("bank_code")} />
          </>
        )}
        {step === 4 && product && (
          <>
            {!!send.error && <Notice look="bad" live>{message(send.error)}</Notice>}
            <div className="card">
              <dl className="lines">
                <div><dt>Name</dt><dd>{data.name}</dd></div>
                <div><dt>Mobile</dt><dd>{data.phone}</dd></div>
                <div><dt>Home</dt><dd>{data.village}, {data.district}, {data.state}</dd></div>
                <div><dt>Field</dt><dd>{data.plot.name} (survey no. {data.plot.survey_number})</dd></div>
                <div><dt>Crop and size</dt><dd>{options.crops[data.plot.crop]}, {hectares(area)}</dd></div>
                <div><dt>Policy</dt><dd>{product.name}</dd></div>
                <div><dt>Covered amount</dt><dd>{money(Math.round(product.cover_per_hectare * area))}</dd></div>
                <div><dt>Price</dt><dd>{money(Math.round(product.premium_per_hectare * area))} (test money)</dd></div>
                <div><dt>Bank account</dt><dd>{data.account_name}, ••{account.slice(-4)}</dd></div>
              </dl>
            </div>
            <Notice>The cover starts today and lasts {product.duration_days} days. Damage from before today is not covered.</Notice>
          </>
        )}
      </div>
      <div className="step-actions">
        {step > 0 ? <Button look="secondary" size="big" onClick={() => go(step - 1)}>Back</Button> : <Link to="/login" className="btn secondary big">Cancel</Link>}
        <Button type="submit" size="big" busy={send.busy}>{step === 4 ? "Create account" : "Next"}</Button>
      </div>
    </form>
  );
}
