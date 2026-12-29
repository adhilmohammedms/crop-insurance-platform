import { Check, LocateFixed, Sprout } from "lucide-react";
import { useState } from "react";
import { acres, hectares, money } from "../../shared/format";
import type { Options, Product } from "../../shared/types";
import { Button, Notice, Select, TextInput, Tiles } from "../../shared/ui";

export type PlotDraft = { name: string; survey_number: string; crop: string; area: string; unit: "acre" | "hectare"; latitude: number | null; longitude: number | null };
export const emptyPlot: PlotDraft = { name: "", survey_number: "", crop: "", area: "", unit: "acre", latitude: null, longitude: null };
export const areaHectares = (p: PlotDraft) => {
  const text = p.area.trim();
  const n = Number(/^\d{1,3}(,\d{2,3})*,\d{3}(\.\d+)?$/.test(text) ? text.replaceAll(",", "") : text.replace(",", "."));     // "1,200" or "1,5"
  return Number.isFinite(n) ? Math.round((p.unit === "acre" ? n / 2.47105 : n) * 100) / 100 : 0;
};
export const plotBody = (p: PlotDraft) => ({ name: p.name, survey_number: p.survey_number, crop: p.crop, area_hectares: areaHectares(p), latitude: p.latitude, longitude: p.longitude });

export type Errors = Record<string, string | undefined>;
export function checkPlot(p: PlotDraft): Errors {
  const area = areaHectares(p);
  return {
    name: p.name.trim() ? undefined : "Please give the field a name, for example “River field”.",
    survey_number: p.survey_number.trim() ? undefined : "Please enter the survey number from your land papers.",
    crop: p.crop ? undefined : "Please choose the crop.",
    area_hectares: area > 100 ? "A field can have at most 100 hectares (247 acres)." : area >= 0.01 ? undefined : "Please enter the size of the field, for example 2.5.",
  };
}

export function PlotFields({ value, onChange, options, errors }: { value: PlotDraft; onChange: (v: PlotDraft) => void; options: Options; errors: Errors }) {
  const [place, setPlace] = useState<"" | "busy" | "failed">("");
  const set = (change: Partial<PlotDraft>) => onChange({ ...value, ...change });
  const area = areaHectares(value);
  const locate = () => {
    setPlace("busy");
    navigator.geolocation.getCurrentPosition(
      (p) => { set({ latitude: +p.coords.latitude.toFixed(5), longitude: +p.coords.longitude.toFixed(5) }); setPlace(""); },
      () => setPlace("failed"), { enableHighAccuracy: true, timeout: 15_000 });
  };
  return (
    <>
      <TextInput label="Name of the field" hint="Any name you will recognise, for example “River field”" maxLength={60} value={value.name} onChange={(e) => set({ name: e.target.value })} error={errors.name} />
      <TextInput label="Survey number" hint="From your land papers" maxLength={30} value={value.survey_number} onChange={(e) => set({ survey_number: e.target.value })} error={errors.survey_number} />
      <Select label="Crop" empty="Choose the crop" options={Object.entries(options.crops)} value={value.crop} onChange={(e) => set({ crop: e.target.value })} error={errors.crop} />
      <div className="grid-2" style={{ gridTemplateColumns: "minmax(0,1.3fr) minmax(0,1fr)" }}>
        <TextInput label="Size" inputMode="decimal" value={value.area} onChange={(e) => set({ area: e.target.value.replace(/[^\d.,]/g, "") })} error={errors.area_hectares}
          hint={area > 0 ? (value.unit === "acre" ? `= ${hectares(area)}` : `= ${acres(area)}`) : " "} />
        <Select label="Unit" hint=" " options={[["acre", "Acres"], ["hectare", "Hectares"]]} value={value.unit} onChange={(e) => set({ unit: e.target.value as PlotDraft["unit"] })} />
      </div>
      <div className="stack tight">
        <span className="legend">Place of the field <span className="muted" style={{ fontWeight: 400 }}>(not required)</span></span>
        {value.latitude != null
          ? <Notice look="ok">Place saved. <button type="button" className="btn quiet compact" onClick={() => set({ latitude: null, longitude: null })}>Remove</button></Notice>
          : <>
              <p className="small muted">Stand in the field and tap the button. Photos taken there are easier to check later.</p>
              <div><Button look="secondary" icon={LocateFixed} busy={place === "busy"} onClick={locate} disabled={!("geolocation" in navigator) || !window.isSecureContext}>I am in the field now</Button></div>
              {place === "failed" && <Notice look="warn" live>Your phone did not share the place. You can go on without it.</Notice>}
            </>}
      </div>
    </>
  );
}

export function CauseChips({ product, options }: { product: Product; options: Options }) {
  return (
    <span className="row" style={{ gap: 6 }}>
      {Object.entries(options.causes).filter(([k]) => k !== "other").map(([key, name]) => {
        const covered = product.causes.includes(key);
        return <span key={key} className={`chip ${covered ? "" : "off"}`}>{covered ? <Check size={14} aria-hidden style={{ display: "inline", verticalAlign: "-2px" }} /> : null} {covered ? name : <><span className="sr">Not covered: </span><s>{name}</s></>}</span>;
      })}
    </span>
  );
}

export function ProductTiles({ options, crop, area, value, onChange, error }: { options: Options; crop: string; area: number; value: string; onChange: (code: string) => void; error?: string }) {
  return (
    <Tiles legend="Choose a policy" name="product" width="17rem" value={value} onChange={onChange} error={error}>
      {options.products.map((p) => {
        const possible = p.crops.includes(crop);
        return {
          value: p.code, title: p.name, disabled: !possible,
          body: (
            <span className="stack tight">
              <span className="small">{p.summary}</span>
              {possible
                ? <><span className="cover-money">{money(Math.round(p.cover_per_hectare * area))}</span><span className="small muted">covered for {hectares(area)}, {p.duration_days} days. Price {money(Math.round(p.premium_per_hectare * area))} (test money)</span></>
                : <span className="small"><Sprout size={16} aria-hidden style={{ display: "inline", verticalAlign: "-3px" }} /> Not for {options.crops[crop] ?? "this crop"}</span>}
              <CauseChips product={p} options={options} />
            </span>
          ),
        };
      })}
    </Tiles>
  );
}
