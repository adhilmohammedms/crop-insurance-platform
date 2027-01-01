import { ChevronRight, ClipboardCheck, Sprout } from "lucide-react";
import { Link } from "react-router";
import { Logo, ParcelArt } from "../../shared/parcels";
import { OfflineBar, usePageTitle } from "../../shared/ui";
import { useOptions } from "../data";

/** The first page of the website: one way in for farmers, one for officers. */
export function WelcomePage() {
  usePageTitle("");
  const options = useOptions();
  return (
    <>
      <OfflineBar>You are offline. Logging in needs the internet.</OfflineBar>
      <main className="gate">
        <div className="gate-art">
          <ParcelArt />
          <div className="words">
            <span className="brand"><Logo />CropShield</span>
            <h1>Crop insurance, from the field to the payment.</h1>
          </div>
        </div>
        <div className="gate-form">
          <h2>Who are you?</h2>
          <nav className="doors" aria-label="Choose your portal">
            <Link to="/login" className="door">
              <span className="art"><Sprout size={28} aria-hidden /></span>
              <span><strong>Farmer</strong><span className="muted">Report crop damage and follow your claim</span></span>
              <ChevronRight size={24} aria-hidden />
            </Link>
            <a href="/officer/" className="door">
              <span className="art"><ClipboardCheck size={28} aria-hidden /></span>
              <span><strong>Insurance officer</strong><span className="muted">Check the evidence and decide claims</span></span>
              <ChevronRight size={24} aria-hidden />
            </a>
          </nav>
          {options.data?.demo && <p className="small muted">This is a student demo with made-up people and test money.</p>}
        </div>
      </main>
    </>
  );
}
