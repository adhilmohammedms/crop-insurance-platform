import { Check, ShieldCheck, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { api } from "./api";
import { time } from "./format";
import type { Verify } from "./types";
import { Button, message, Notice, useAction } from "./ui";

/** Compares what the database says with what was written on the blockchain. */
export function VerifyPanel({ area, code }: { area: "farmer" | "officer"; code: string }) {
  const [result, setResult] = useState<Verify | null>(null);
  const [all, setAll] = useState(false);
  const check = useAction(async () => setResult(await api<Verify>(`/${area}/claims/${code}/verify`)));
  const rows = result?.rows.filter((r) => all || !r.same) ?? [];
  return (
    <section className="card stack" aria-labelledby="verify-title">
      <h2 id="verify-title" style={{ fontSize: "var(--t-lg)" }}>Is this record still original?</h2>
      <p className="small muted">Compares this claim, its pictures, the policy, the decision and the payment with what was written on the blockchain. Names and phone numbers are private and never written there, so they are not part of this check.</p>
      <div><Button look="secondary" icon={ShieldCheck} busy={check.busy} onClick={() => check.start()}>{result ? "Verify again" : "Verify"}</Button></div>
      {!!check.error && <Notice look="bad" live>{message(check.error)}</Notice>}
      {result && (
        <>
          <Notice look={result.state === "matches" ? "ok" : result.state === "changed" ? "bad" : "wait"} live>
            <strong>{result.state === "matches" ? "Nothing was changed." : result.state === "changed" ? "This record was changed!" : "Not recorded yet."}</strong> {result.message}
            {result.checked_at && <> Checked at {time(result.checked_at)}.</>}
          </Notice>
          {!!rows.length && (
            <div>
              {rows.map((r) => (
                <div key={r.label} className={`verify-row ${r.same ? "" : "changed"}`}>
                  {r.same ? <Check size={20} color="var(--ok)" aria-label="Same" /> : <TriangleAlert size={20} color="var(--bad)" aria-label="Changed" />}
                  <strong>{r.label}</strong>
                  <span className="vals">
                    {r.same ? <span>{r.database}</span> : <><span>Database now: <b>{r.database}</b></span><span>Blockchain: <b>{r.blockchain}</b></span></>}
                  </span>
                </div>
              ))}
            </div>
          )}
          {!!result.rows.length && <div><Button look="quiet" size="compact" onClick={() => setAll(!all)}>{all ? "Hide the details" : `Show all ${result.rows.length} values`}</Button></div>}
        </>
      )}
    </section>
  );
}
