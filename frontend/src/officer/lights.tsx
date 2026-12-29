import { money } from "../shared/format";
import { Notice } from "../shared/ui";
import { useSystem } from "./data";

/** Is everything running? */
export function Lights({ money: showMoney }: { money?: boolean }) {
  const { data, error } = useSystem();
  if (error || !data) return <div className="lights"><span className="light"><i />{error ? "Status unknown" : "Checking the system…"}</span></div>;
  const { chain, model } = data;
  const both = model.infrared && model.colour;
  return (
    <div className="lights" aria-label="System status">
      <span className={`light ${chain.state === "ready" ? "ok" : chain.state === "starting" ? "wait" : "bad"}`}><i />Blockchain {chain.state === "ready" ? "running" : chain.state === "starting" ? "starting" : chain.state === "mismatch" ? "stopped: wrong data" : "not reachable"}</span>
      {chain.waiting > 0 && <span className="light wait"><i />{chain.waiting} waiting to be recorded</span>}
      <span className={`light ${model.state === "ready" ? (both ? "ok" : "wait") : "bad"}`}><i />Flood model {model.state !== "ready" ? "not reachable" : both ? "ready" : model.infrared || model.colour ? "partly installed" : "not installed"}</span>
      {showMoney && chain.problem && <Notice look="bad"><strong>Nothing is recorded or paid right now.</strong> {chain.problem}</Notice>}
      {showMoney && chain.insurer_balance != null && <span className="light ok"><i />Insurer's account: {money(chain.insurer_balance)} (test money)</span>}
    </div>
  );
}
