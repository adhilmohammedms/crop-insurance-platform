import { Download, MoveHorizontal, RotateCcw, X } from "lucide-react";
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { estimate, floodRange } from "./format";
import type { Picture, Scan } from "./types";
import { Button, Dialog, Experimental, Notice } from "./ui";

/* ---------------------------------------------------------------- photo grid with a full-screen view */

export function Photos({ files }: { files: Picture[] }) {
  const [open, setOpen] = useState<Picture | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open && !dialog.current!.open) dialog.current!.showModal(); }, [open]);
  const name = (f: Picture, i: number) => (f.kind === "aerial" ? `Aerial image, ${f.image_type}` : `Photo ${i + 1}`);
  return (
    <>
      <ul className="shots">
        {files.map((f, i) => (
          <li key={f.id}>
            <button type="button" className="shot" onClick={() => setOpen(f)} aria-label={`Open ${name(f, i)}`}>
              <img src={f.thumb} alt="" loading="lazy" />
              {f.kind === "aerial" && <span className="shot-tag">From above</span>}
            </button>
          </li>
        ))}
      </ul>
      <dialog ref={dialog} className="lightbox" aria-label="Picture" onClose={() => setOpen(null)}>
        {open && (
          <>
            <div className="bar">
              <span>{name(open, files.indexOf(open))}</span>
              <button type="button" className="icon-btn" aria-label="Close picture" onClick={() => dialog.current!.close()}><X size={24} /></button>
            </div>
            <img src={open.preview} alt={open.kind === "aerial" ? "Field seen from above" : "Photo of the damage"} />
            <div className="bar">
              <span className="small">{open.width} × {open.height} px</span>
              <a className="btn secondary compact" href={open.original} download><Download size={18} aria-hidden />Original file</a>
            </div>
          </>
        )}
      </dialog>
    </>
  );
}

/* ---------------------------------------------------------------- before / after */

export function Compare({ before, after, width, height }: { before: string; after: string; width: number; height: number }) {
  const [at, setAt] = useState(50);
  return (
    <div className="compare" style={{ aspectRatio: `${width} / ${height}`, maxWidth: `calc(72vh * ${width / height})`, "--at": `${at}%` } as React.CSSProperties}>
      <img src={before} alt="The field from above" />
      <img src={after} alt="The same field with the flooded part marked in blue" className="after" />
      <span className="tag l" style={{ opacity: at > 22 ? 1 : 0 }}>Photo</span>
      <span className="tag r" style={{ opacity: at < 78 ? 1 : 0 }}>Flood map</span>
      <div className="handle"><span><MoveHorizontal size={22} aria-hidden /></span></div>
      <input type="range" min={0} max={100} value={at} onChange={(e) => setAt(+e.target.value)} aria-label="Slide between the photo and the flood map" aria-valuetext={`${at}% photo`} />
    </div>
  );
}

/* ---------------------------------------------------------------- flood result */

const TYPE = { infrared: "an infrared image", colour: "an image with normal colours" };
export const WrongType = ({ file, onChange, busy }: { file: Picture; onChange?: () => void; busy?: boolean }) => file.wrong_type && file.image_type ? (
  <Notice look="warn" live>
    <strong>Please check the kind of picture.</strong> You chose {TYPE[file.image_type]}, but this looks like {TYPE[file.image_type === "colour" ? "infrared" : "colour"]}. With the wrong kind the flood result is not usable.
    {onChange && <> <button type="button" className="btn quiet compact flush" disabled={busy} onClick={onChange}>Change to {file.image_type === "colour" ? "infrared" : "normal colours"}</button></>}
  </Notice>
) : null;

/** The check to show (one that is running, else the newest result) and a later one that did not work. */
export function pickScan(scans: Scan[]): { shown?: Scan; failed?: Scan } {
  const shown = scans.find((s) => s.state === "queued" || s.state === "running") ?? scans.find((s) => s.state === "done") ?? scans[0];
  return { shown, failed: shown?.state === "done" && scans[0].state === "failed" ? scans[0] : undefined };
}
export const LaterFailed = ({ scan }: { scan?: Scan }) => scan ? <Notice look="warn"><strong>The last check did not work.</strong> {scan.message} You see the result of the check before it.</Notice> : null;

export const Helper = () => <p className="small muted">This is an estimate, the real share can be lower or higher. It only helps the insurance officer and does not decide the claim. The model learned from fields in the USA, so it can be wrong on Indian crops.</p>;

export function ScanProgress({ scan }: { scan: Scan }) {
  const share = scan.state === "running" ? Math.max(0.03, scan.progress) : 0.02;
  return (
    <div className="stack tight" role="status">
      <div className="row between"><strong>{scan.state === "running" ? "Checking the image for flood…" : "Waiting for the flood check to start…"}</strong><span className="num">{Math.round(share * 100)}%</span></div>
      <div className="bar" style={{ "--fill": "var(--water)" } as React.CSSProperties}><i style={{ width: `${share * 100}%` }} /></div>
      <p className="small muted">{scan.message ?? "This takes about 10 seconds to 5 minutes, depending on the size."}</p>
    </div>
  );
}

function area(flood: number, crop: number): string {
  const [from, to] = floodRange(flood).map((share) => +((crop * share) / 100).toFixed(crop < 1 ? 3 : 2));
  return to === 0 ? "0 ha" : `${from}–${to} ha`;
}

export function ScanResult({ scan, notes = true }: { scan: Scan; notes?: boolean }) {
  if (scan.state === "queued" || scan.state === "running") return <ScanProgress scan={scan} />;
  if (scan.state === "failed")
    return <Notice look="calm"><strong>Needs manual assessment.</strong> {scan.message ?? "The flood check did not work for this image."}</Notice>;
  const flood = scan.flood_percent;
  return (
    <div className="stack">
      <div className="row between">
        <div>
          <p className="small muted">Estimated flooded part</p>
          <p className="big-number" style={{ color: "var(--water)" }}>{flood == null ? "–" : estimate(flood)}</p>
        </div>
        <Experimental />
      </div>
      {scan.test_model && <Notice look="warn"><strong>Test model.</strong> This server uses a stand-in, so the number means nothing.</Notice>}
      {flood == null && <Notice look="warn"><strong>Needs manual assessment.</strong> No crop was found in this image.</Notice>}
      <Compare before={scan.photo!} after={scan.map!} width={scan.width!} height={scan.height!} />
      <div className="row">
        <span className="key"><i style={{ "--c": "#1268c4" } as React.CSSProperties} />Flooded</span>
        <span className="key"><i style={{ "--c": "linear-gradient(135deg, #5c9a4a 50%, #d9655f 50%)" } as React.CSSProperties} />Crop, not flooded</span>
        <span className="key"><i style={{ "--c": "#8b918c" } as React.CSSProperties} />Not part of the field</span>
        {scan.outline && <span className="key"><i style={{ "--c": "#ffcd28" } as React.CSSProperties} />Marked field</span>}
      </div>
      {flood != null && scan.crop_area_hectares != null && <p className="small">Flooded area, estimated: <strong>{area(flood, scan.crop_area_hectares)}</strong> of {scan.crop_area_hectares} ha crop in the image.</p>}
      {notes && !!scan.notes?.length && (
        <ul className="stack tight">{scan.notes.map((n) => <li key={n.code}><Notice look={n.severity === "review" ? "warn" : "calm"}>{n.message}</Notice></li>)}</ul>
      )}
      <div><a className="btn quiet compact flush" href={scan.map} download="flood-map.jpg"><Download size={18} aria-hidden />Save the flood map</a></div>
      <Helper />
    </div>
  );
}

/* ---------------------------------------------------------------- mark the field on the image */

type Point = [number, number];

export function OutlineDialog({ picture, start, open, onClose, onSave, children }: { picture: Picture; start: Point[] | null; open: boolean; onClose: () => void; onSave: (points: Point[] | null) => void; children?: ReactNode }) {
  const [points, setPoints] = useState<Point[]>(start ?? []);
  const box = useRef<HTMLDivElement>(null);
  const moving = useRef<number | null>(null);
  useEffect(() => { if (open) setPoints(start ?? []); }, [open, start]);
  const place = (e: PointerEvent): Point => {
    const r = box.current!.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const move = (index: number, dx: number, dy: number) => setPoints((p) => p.map((q, i) => (i === index ? [Math.min(1, Math.max(0, q[0] + dx)), Math.min(1, Math.max(0, q[1] + dy))] : q)));
  const shape = points.map(([x, y]) => `${x * 100},${y * 100}`).join(" ");
  return (
    <Dialog open={open} onClose={onClose} title="Mark the field" wide>
      <p>Tap the corners of the insured field, one after the other. Only the inside is counted then.</p>
      <div className="marker" ref={box} style={{ aspectRatio: `${picture.width} / ${picture.height}`, maxWidth: `calc(${children ? 38 : 52}vh * ${picture.width / picture.height})` }}
        onPointerDown={(e) => { if (e.target === e.currentTarget || (e.target as Element).tagName === "polygon" || (e.target as Element).tagName === "svg") setPoints((p) => (p.length < 60 ? [...p, place(e)] : p)); }}
        onPointerMove={(e) => { if (moving.current !== null) { const p = place(e); setPoints((old) => old.map((q, i) => (i === moving.current ? p : q))); } }}
        onPointerUp={() => (moving.current = null)}>
        <img src={picture.preview} alt="Field from above" draggable={false} />
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
          {points.length > 1 && <polygon points={shape} fill="rgb(244 178 35 / .22)" stroke="#f4b223" strokeWidth="3" vectorEffect="non-scaling-stroke" />}
        </svg>
        {points.map(([x, y], i) => (
          <button type="button" key={i} className="dot" style={{ left: `${x * 100}%`, top: `${y * 100}%` }} aria-label={`Corner ${i + 1}. Move with the arrow keys, remove with Delete.`}
            onPointerDown={(e) => { e.stopPropagation(); moving.current = i; box.current!.setPointerCapture(e.pointerId); }}
            onKeyDown={(e) => {
              const step = e.shiftKey ? 0.05 : 0.01;
              const by: Record<string, Point> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
              if (by[e.key]) { e.preventDefault(); move(i, ...by[e.key]); }
              if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); setPoints((p) => p.filter((_, j) => j !== i)); }
            }} />
        ))}
      </div>
      <div className="row">
        <Button look="quiet" icon={RotateCcw} disabled={!points.length} onClick={() => setPoints((p) => p.slice(0, -1))}>Undo last corner</Button>
        {points.length === 0 && <Button look="quiet" onClick={() => setPoints([[0.12, 0.12], [0.88, 0.12], [0.88, 0.88], [0.12, 0.88]])}>Start with a square</Button>}
      </div>
      {children}
      <div className="actions">
        <Button look="secondary" onClick={() => onSave(null)}>Use the whole image</Button>
        <Button disabled={points.length < 3} onClick={() => onSave(points)}>Check this area</Button>
      </div>
    </Dialog>
  );
}
