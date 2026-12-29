import { useState } from "react";
import { Link } from "react-router";
import { api } from "../../shared/api";
import { Logo, ParcelArt } from "../../shared/parcels";
import { useSession } from "../../shared/session";
import type { FarmerInfo } from "../../shared/types";
import { Button, fieldError, message, Notice, OfflineBar, PasswordInput, TextInput, useAction, usePageTitle } from "../../shared/ui";
import { useOptions } from "../data";

export function LoginPage() {
  usePageTitle("Log in");
  const { signIn, expired } = useSession<FarmerInfo>();
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const options = useOptions();
  const login = useAction(async () => signIn((await api<{ farmer: FarmerInfo }>("/farmer/login", { body: { phone, password } })).farmer));
  return (
    <>
      <OfflineBar>You are offline. Logging in needs the internet.</OfflineBar>
      <main className="gate">
        <div className="gate-art">
          <ParcelArt />
          <div className="words">
            <span className="brand"><Logo />CropShield</span>
            <h1>Crop damaged? Report it from your field.</h1>
          </div>
        </div>
        <div className="gate-form">
          <form className="stack" onSubmit={(e) => { e.preventDefault(); void login.start(); }}>
            <h2>Farmer login</h2>
            {expired && <Notice look="wait">Please log in again. Your unsent claim is still on this phone.</Notice>}
            {!!login.error && !fieldError(login.error, "phone") && <Notice look="bad" live>{message(login.error)}</Notice>}
            <TextInput label="Mobile number" type="tel" inputMode="tel" autoComplete="username" required value={phone} onChange={(e) => setPhone(e.target.value)} error={fieldError(login.error, "phone")} />
            <PasswordInput label="Password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            <Button type="submit" size="big" busy={login.busy} disabled={!phone || !password}>Log in</Button>
          </form>
          <div className="stack tight">
            <p className="muted">No account yet?</p>
            <Link to="/register" className="btn secondary big">Create an account</Link>
          </div>
          <p className="small muted">
            Forgot your password? Please ask your insurance office.{options.data?.demo && " This is a student demo with made-up people and test money."}{" "}
            <a href="/officer/">Officer login</a>
          </p>
        </div>
      </main>
    </>
  );
}
