import { Bell, ClipboardList, LogOut, ScrollText } from "lucide-react";
import { useLayoutEffect, useState } from "react";
import { Link, NavLink, Outlet, Route, Routes, useLocation } from "react-router";
import { api } from "../shared/api";
import { Logo, ParcelArt } from "../shared/parcels";
import { GuestOnly, LoginNeeded, useSession } from "../shared/session";
import { Button, Empty, fieldError, LinkButton, message, Notice, OfflineBar, PasswordInput, TextInput, useAction, usePageTitle, useToast } from "../shared/ui";
import { useNotes, useOverview } from "./data";
import { Lights } from "./lights";
import { CasePage } from "./pages/case";
import { ClaimsPage, FarmerPage, NewsPage, PoliciesPage, ProductPage } from "./pages/lists";

export type Officer = { id: string; name: string };

export function App() {
  const { pathname } = useLocation();
  useLayoutEffect(() => { window.scrollTo(0, 0); }, [pathname]);   // braces: new browsers return a promise here, which React must not get
  return (
    <Routes>
      <Route element={<GuestOnly />}><Route path="login" element={<LoginPage />} /></Route>
      <Route element={<LoginNeeded />}>
        <Route element={<Frame />}>
          <Route index element={<PoliciesPage />} />
          <Route path="policies/:code" element={<ProductPage />} />
          <Route path="farmers/:code" element={<FarmerPage />} />
          <Route path="claims" element={<ClaimsPage />} />
          <Route path="claims/:code" element={<CasePage />} />
          <Route path="news" element={<NewsPage />} />
          <Route path="*" element={<Empty title="This page does not exist" action={<LinkButton to="/">Go to policies</LinkButton>} />} />
        </Route>
      </Route>
    </Routes>
  );
}

function LoginPage() {
  usePageTitle("Log in");
  const { signIn, expired } = useSession<Officer>();
  const [id, setId] = useState("");
  const [password, setPassword] = useState("");
  const login = useAction(async () => signIn((await api<{ officer: Officer }>("/officer/login", { body: { officer_id: id, password } })).officer));
  return (
    <>
      <OfflineBar>You are offline. Logging in needs the internet.</OfflineBar>
      <main className="gate">
        <div className="gate-art"><ParcelArt /><div className="words"><span className="brand"><Logo />CropShield <small>for officers</small></span><h1>Every claim, with its evidence.</h1></div></div>
        <div className="gate-form">
          <form className="stack" onSubmit={(e) => { e.preventDefault(); void login.start(); }}>
            <h2>Officer login</h2>
            {expired && <Notice look="wait">Please log in again.</Notice>}
            {!!login.error && !fieldError(login.error, "officer_id") && <Notice look="bad" live>{message(login.error)}</Notice>}
            <TextInput label="Officer ID" autoComplete="username" autoCapitalize="characters" required value={id} onChange={(e) => setId(e.target.value)} />
            <PasswordInput label="Password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            <Button type="submit" size="big" busy={login.busy} disabled={!id || !password}>Log in</Button>
          </form>
          <p className="small muted">Officer accounts are created by the administrator. <a href="/login">Farmer login</a></p>
        </div>
      </main>
    </>
  );
}

function Frame() {
  const { user, signOut } = useSession<Officer>();
  const pending = useOverview().data?.claims.pending ?? 0;
  const unread = useNotes().data?.unread ?? 0;
  const { pathname } = useLocation();
  const toast = useToast();
  const leave = useAction(async () => { try { await signOut(); } catch (e) { toast(message(e)); } });
  const policies = pathname === "/" || pathname.startsWith("/policies") || pathname.startsWith("/farmers");
  const news = unread ? `Messages, ${unread} new` : "Messages";
  return (
    <div className="office">
      <a className="skip" href="#main">Go to the content</a>
      <header className="side">
        <Link to="/" className="brand"><Logo />CropShield</Link>
        <nav aria-label="Main">
          <Link to="/" className={policies ? "on" : ""} aria-current={pathname === "/" ? "page" : undefined}><ScrollText size={21} aria-hidden />Policies</Link>
          <NavLink to="/claims"><ClipboardList size={21} aria-hidden />Claims{pending > 0 && <span className="count" aria-label={`${pending} pending`}>{pending}</span>}</NavLink>
          <NavLink to="/news" aria-label={news}><Bell size={21} aria-hidden />Messages{unread > 0 && <span className="count" aria-hidden>{unread}</span>}</NavLink>
        </nav>
        <div className="foot">
          <Lights />
          <button type="button" className="icon-btn" aria-label="Log out" onClick={() => leave.start()}><LogOut size={22} /></button>
          <div className="who"><span style={{ minWidth: 0 }}><strong>{user!.name}</strong><br /><span className="small">{user!.id}</span></span><button type="button" className="icon-btn" aria-label="Log out" onClick={() => leave.start()}><LogOut size={20} /></button></div>
        </div>
      </header>
      <div style={{ minWidth: 0 }}>
        <OfflineBar />
        <main id="main" tabIndex={-1} className="office-main"><Outlet /></main>
      </div>
      <nav className="tabs-bottom" aria-label="Main">
        <Link to="/" aria-current={policies ? "page" : undefined}><ScrollText size={23} aria-hidden />Policies</Link>
        <NavLink to="/claims"><ClipboardList size={23} aria-hidden />Claims{pending > 0 && <span className="dot-count" aria-hidden>{pending}</span>}</NavLink>
        <NavLink to="/news" aria-label={news}><Bell size={23} aria-hidden />Messages{unread > 0 && <span className="dot-count" aria-hidden>{unread}</span>}</NavLink>
      </nav>
    </div>
  );
}
