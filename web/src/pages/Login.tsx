import { useState } from "react";
import { api } from "../api";
import { Button, Input } from "../components/ui";
import { BRAND, IS_LOCAL } from "../brand";

export function Login({ onLogin }: { onLogin: (u: any) => void }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try { onLogin(await api("/api/auth/login", { body: { username, password } })); }
    catch (err: any) { setError(err.message); }
    finally { setBusy(false); }
  };
  return (
    <div className="min-h-full grid place-items-center p-6">
      <form onSubmit={submit} className="w-full max-w-sm bg-surface border border-line rounded-2xl p-6 space-y-4">
        <div className="flex items-center gap-2 font-semibold text-[18px]">
          <span className="h-7 w-7 rounded-full bg-accent grid place-items-center"><span className="h-3 w-3 rounded-full bg-white" /></span>
          {BRAND}
        </div>
        <p className="text-ink-2 text-[13px]">Private game-market intelligence.{IS_LOCAL && <> The first admin password is in <code>data/admin-password.txt</code>.</>}</p>
        <label className="block space-y-1"><span className="text-[12px] text-ink-2">Username</span><Input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} className="w-full" /></label>
        <label className="block space-y-1"><span className="text-[12px] text-ink-2">Password</span><Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full" autoFocus /></label>
        {error && <div className="text-bad text-[13px]">{error}</div>}
        <Button type="submit" kind="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
      </form>
    </div>
  );
}
