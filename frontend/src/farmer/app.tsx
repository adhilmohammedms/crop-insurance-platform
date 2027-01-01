import { Bell, ClipboardList, Home, Megaphone, UserRound, X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect } from "react";
import { Link, NavLink, Outlet, Route, Routes, useLocation } from "react-router";
import { Logo } from "../shared/parcels";
import { GuestOnly, LoginNeeded, useSession } from "../shared/session";
import type { FarmerInfo } from "../shared/types";
import { Empty, LinkButton, OfflineBar, useToast } from "../shared/ui";
import { useNotes } from "./data";
import { inBackground, sendWaiting } from "./drafts";
import { refreshPush } from "./push";
import { AccountPage, AlertsPage } from "./pages/account";
import { ClaimPage, ClaimsPage } from "./pages/claims";
import { AddFieldPage, AddPolicyPage, HomePage, PolicyPage } from "./pages/home";
import { LoginPage } from "./pages/login";
import { RegisterPage } from "./pages/register";
import { ReportPage } from "./pages/report";
import { WelcomePage } from "./pages/welcome";

export function App() {
  const { pathname } = useLocation();
  useLayoutEffect(() => { window.scrollTo(0, 0); }, [pathname]);   // braces: new browsers return a promise here, which React must not get
  return (
    <Routes>
      <Route path="welcome" element={<WelcomePage />} />
      <Route element={<GuestOnly />}>
        <Route path="login" element={<LoginPage />} />
        <Route path="register" element={<RegisterPage />} />
      </Route>
      <Route element={<LoginNeeded first="/welcome" />}>
        <Route element={<Frame />}>
          <Route index element={<HomePage />} />
          <Route path="claims" element={<ClaimsPage />} />
          <Route path="claims/:code" element={<ClaimPage />} />
          <Route path="alerts" element={<AlertsPage />} />
          <Route path="account" element={<AccountPage />} />
          <Route path="policies/:id" element={<PolicyPage />} />
          <Route path="*" element={<Empty title="This page does not exist" action={<LinkButton to="/">Go to home</LinkButton>} />} />
        </Route>
        <Route element={<Frame form />}>
          <Route path="claims/new" element={<ReportPage key="new" />} />
          <Route path="claims/:code/correct" element={<ReportPage key="correct" />} />
          <Route path="fields/new" element={<AddFieldPage />} />
          <Route path="policies/new" element={<AddPolicyPage />} />
        </Route>
      </Route>
    </Routes>
  );
}

const Count = ({ n }: { n: number }) => (n ? <span className="dot-count" aria-hidden>{n > 9 ? "9+" : n}</span> : null);

function Frame({ form }: { form?: boolean }) {
  const unread = useNotes().data?.unread ?? 0;
  useBackground();
  const alerts = unread ? `Alerts, ${unread} new` : "Alerts";
  return (
    <div className={form ? "no-tabs" : ""} style={{ display: "contents" }}>
      <a className="skip" href="#main">Go to the content</a>
      <header className="app-top">
        <div className="inner">
          <Link to="/" className="brand"><Logo />CropShield</Link>
          <nav aria-label="Main">
            <NavLink to="/" end>Home</NavLink>
            <NavLink to="/claims" end>My claims</NavLink>
            <NavLink to="/claims/new">Report damage</NavLink>
          </nav>
          <div className="row nowrap" style={{ gap: 0 }}>
            <Link to="/alerts" className="icon-btn only-wide" aria-label={alerts}><Bell size={23} aria-hidden /><Count n={unread} /></Link>
            <Link to="/account" className="icon-btn only-wide" aria-label="My account"><UserRound size={23} aria-hidden /></Link>
            {form && <Link to="/" className="icon-btn only-phone" aria-label="Close. What you filled in stays saved"><X size={25} aria-hidden /></Link>}
          </div>
        </div>
      </header>
      <OfflineBar>You are offline. You can still fill in a claim, it stays on this phone.</OfflineBar>
      <main id="main" tabIndex={-1} className={`app-main ${form ? "narrow" : ""}`}><Outlet /></main>
      {!form && (
        <nav className="tabs-bottom" aria-label="Main">
          <NavLink to="/" end><Home size={23} aria-hidden />Home</NavLink>
          <NavLink to="/claims" end><ClipboardList size={23} aria-hidden />Claims</NavLink>
          <NavLink to="/claims/new" className="report"><span><Megaphone size={26} aria-hidden /></span>Report</NavLink>
          <NavLink to="/alerts" aria-label={alerts}><Bell size={23} aria-hidden />Alerts<Count n={unread} /></NavLink>
          <NavLink to="/account"><UserRound size={23} aria-hidden />Account</NavLink>
        </nav>
      )}
    </div>
  );
}

/** Goes on with claims that were waiting for the internet, and says what became of them. */
function useBackground() {
  const { user } = useSession<FarmerInfo>();
  const toast = useToast();
  const queries = useQueryClient();
  useEffect(() => {
    if (!user) return;
    inBackground({
      sent: (claim) => {
        toast(`Your claim ${claim.code} was sent.`);
        for (const key of ["home", "claims", "claim"]) void queries.invalidateQueries({ queryKey: [key] });
      },
      refused: () => toast("Your claim was not sent. Please open it on the home page.", "bad"),
    });
    void refreshPush();
    void sendWaiting(user.id);
    return () => inBackground(null);
  }, [user, toast, queries]);
}
