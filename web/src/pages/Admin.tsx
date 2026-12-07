import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { STATIC } from "../brand";
import { Badge, Button, Card, ErrorBox, Input, KV, Notice, Page, Select, Spinner, Tabs, ago, fmtDate, fmtDateTime, fmtInt, useApi } from "../components/ui";

// ------------------------------------------------------------------------ data health
function schedule(s: any): string {
  if (!s || typeof s !== "object") return String(s ?? "");
  if (s.trigger === "interval") return `every ${s.minutes ? `${s.minutes} min` : s.hours ? `${s.hours} h` : `${s.seconds} s`}`;
  if (s.trigger === "cron") {
    const at = s.hour !== undefined ? `${String(s.hour).split(",").map((h) => `${h.padStart(2, "0")}:${String(s.minute ?? 0).padStart(2, "0")}`).join(", ")}` : `minute ${s.minute}`;
    return `${s.day_of_week ? `${s.day_of_week} ` : "daily "}${at}`;
  }
  return JSON.stringify(s);
}

export function Health({ user }: { user: any }) {
  const qc = useQueryClient();
  const q = useApi<any>("/api/admin/health", { refetch: 15000 });
  const run = useMutation({ mutationFn: (name: string) => api(`/api/admin/jobs/${name}/run`, { method: "POST" }), onSuccess: () => setTimeout(() => qc.invalidateQueries({ queryKey: ["/api/admin/health"] }), 1500) });
  const [open, setOpen] = useState<string | null>(null);
  const runs = useApi<any[]>(open ? `/api/admin/jobs/${open}/runs` : null);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="Data Health"><ErrorBox error={q.error} /></Page>;
  const h = q.data;
  const groups = Array.from(new Set<string>(h.jobs.map((j: any) => j.group)));
  return (
    <Page title="Data Health" subtitle="Every collector and analysis job, when it last ran, what it did, and the health of each data source.">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <Card><div className="pt-3 text-[12px] text-ink-2">Database</div><div className="text-[20px] font-semibold">{fmtInt(h.db_size_mb)} MB</div></Card>
        {STATIC ? <>
          {/* The online copy has no disk or backups of its own: show how fresh it is instead. */}
          <Card><div className="pt-3 text-[12px] text-ink-2">Online data</div><div className="text-[15px] font-semibold mt-1">{ago(user.data_at)}</div><div className="text-[12px] text-ink-2">published about every hour</div></Card>
          <Card><div className="pt-3 text-[12px] text-ink-2">Last collection</div><div className="text-[15px] font-semibold mt-1">{ago(user.collected_at)}</div><div className="text-[12px] text-ink-2">newest finished job</div></Card>
        </> : <>
          <Card><div className="pt-3 text-[12px] text-ink-2">Disk free</div><div className={`text-[20px] font-semibold ${h.disk_free_gb < h.disk_guard_gb + 3 ? "text-bad" : ""}`}>{h.disk_free_gb} GB</div><div className="text-[12px] text-ink-2">guard at {h.disk_guard_gb} GB</div></Card>
          <Card><div className="pt-3 text-[12px] text-ink-2">Last backup</div><div className="text-[15px] font-semibold mt-1">{h.backups[0] ? ago(h.backups[0].at) : "none"}</div><div className="text-[12px] text-ink-2">{h.backups.length} kept</div></Card>
        </>}
        <Card><div className="pt-3 text-[12px] text-ink-2">AI</div><div className="text-[15px] font-semibold mt-1">{h.ai.ready ? `${h.ai.provider} ready` : "off"}</div><div className="text-[12px] text-ink-2">{h.ai.reason || ""}</div></Card>
        <Card><div className="pt-3 text-[12px] text-ink-2">Discovery queue</div><div className="text-[20px] font-semibold">{fmtInt(h.queue.filter((x: any) => x.outcome === "pending").reduce((s: number, x: any) => s + Number(x.n), 0))}</div><div className="text-[12px] text-ink-2">apps waiting for a first fetch</div></Card>
      </div>
      {STATIC && <p className="text-[13px] text-ink-2">Online, due jobs run in the hourly cloud runs, each within a time budget; a daily or weekly job runs in the run nearest its period. The schedule column shows how often the full app runs them.</p>}
      {groups.map((g) => (
        <Card key={g} title={`Jobs · ${g}`}>
          <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead><tr className="text-left text-ink-2 border-b border-line"><th className="py-2 pr-2 font-medium">Job</th><th className="hidden md:table-cell pr-2 font-medium">Schedule</th><th className="pr-2 font-medium">Last run</th><th className="pr-2 font-medium">Result</th><th className="hidden md:table-cell font-medium">Last success</th><th /></tr></thead>
            <tbody>{h.jobs.filter((j: any) => j.group === g).map((j: any) => (
              <tr key={j.name} className="border-b border-line last:border-0 align-top">
                <td className="py-2 pr-2">{STATIC
                  ? <span className="font-medium break-all">{j.name}</span>
                  : <button className="font-medium hover:text-accent break-all text-left" onClick={() => setOpen(open === j.name ? null : j.name)}>{j.name}</button>}
                  <div className="text-[12px] text-ink-2 max-w-sm">{j.desc}</div></td>
                <td className="hidden md:table-cell text-[12px] text-ink-2 pr-2">{schedule(j.schedule)}</td>
                <td className="pr-2">{j.last ? <><Badge tone={j.last.status === "ok" ? "good" : j.last.status === "failed" ? "bad" : j.last.status === "running" ? "accent" : "warn"}>{j.last.status}</Badge><div className="text-[12px] text-ink-2">{ago(j.last.started_at)}</div></> : <span className="text-ink-2">never</span>}</td>
                <td className="text-[12px] text-ink-2 max-w-md pr-2 break-words [overflow-wrap:anywhere]">{j.last?.error ? <span className="text-bad line-clamp-2">{j.last.error}</span> : Object.entries(j.last?.stats || {}).filter(([k]) => k !== "errors").slice(0, 6).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v).slice(0, 40) : v}`).join(" · ")}</td>
                <td className="hidden md:table-cell text-[12px] text-ink-2">{ago(j.last_ok_at)}</td>
                <td className="text-right">{user.role === "admin" && <Button small onClick={() => run.mutate(j.name)} disabled={j.last?.status === "running"}>Run now</Button>}</td>
              </tr>
            ))}</tbody>
          </table>
          </div>
          {open && h.jobs.some((j: any) => j.name === open && j.group === g) && (
            <div className="mt-3 border-t border-line pt-2">
              <div className="text-[12px] text-ink-2 mb-1">Recent runs of {open}</div>
              {(runs.data || []).map((r) => <div key={r.id} className="text-[12px] py-0.5"><Badge tone={r.status === "ok" ? "good" : r.status === "failed" ? "bad" : "neutral"}>{r.status}</Badge> {fmtDateTime(r.started_at)} · {r.trigger} · <span className="text-ink-2">{r.error ? r.error.slice(0, 200) : JSON.stringify(r.stats).slice(0, 220)}</span></div>)}
            </div>
          )}
        </Card>
      ))}
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="Sources">
          <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead><tr className="text-left text-ink-2 border-b border-line"><th className="py-2 font-medium">Source</th><th className="font-medium">Requests today</th><th className="font-medium">Last OK</th><th className="font-medium">Last error</th></tr></thead>
            <tbody>{h.sources.map((s: any) => (
              <tr key={s.source} className="border-b border-line last:border-0 align-top"><td className="py-1.5">{s.source}{s.consecutive_failures > 2 && <Badge tone="bad">failing</Badge>}</td><td className="tabular">{fmtInt(s.requests_today)}</td><td className="text-ink-2">{ago(s.last_ok_at)}</td><td className="text-[12px] text-ink-2 max-w-xs truncate" title={s.last_error}>{s.last_error_at ? `${ago(s.last_error_at)}: ${s.last_error}` : "–"}</td></tr>
            ))}</tbody>
          </table>
          </div>
        </Card>
        <Card title="Tables">
          <div className="overflow-x-auto"><table className="w-full text-[13px]"><tbody>{h.tables.map((t: any) => <tr key={t.table} className="border-b border-line last:border-0"><td className="py-1">{t.table}</td><td className="text-right tabular">{fmtInt(t.rows)} rows</td><td className="text-right tabular text-ink-2">{fmtInt(t.mb)} MB</td></tr>)}</tbody></table></div>
        </Card>
      </div>
      <Card title="Integrations">
        <KV rows={[["Snapchat Ads Gallery", "on, needs no key"], ["Google's ad files", h.integrations.google_ads ? `on, data of ${fmtDate(h.integrations.google_ads)}, read once a week` : "not read yet (the cloud version reads them once a week)"], ["Meta Ad Library token", h.integrations.meta_ad_library ? "set" : "not set (Meta ads off)"], ["Exodus token", h.integrations.exodus ? "set" : "not set (optional)"], ["Steam Web API key", h.integrations.steam_catalog_key ? "set" : "not set (weekly full Steam catalogue off)"], ["AI provider", h.integrations.ai_provider], ["Aqua extractor (X-Ray)", h.integrations.extractor ? "installed" : "missing"]]} />
      </Card>
    </Page>
  );
}

// ------------------------------------------------------------------------ settings, account, API
export function Settings({ user }: { user: any }) {
  const qc = useQueryClient();
  const [tab, setTab] = useState("account");
  const settings = useApi<any>("/api/admin/settings");
  const keys = useApi<any[]>("/api/keys");
  const users = useApi<any[]>(user.role === "admin" ? "/api/admin/users" : null);
  const [pw, setPw] = useState({ current: "", new: "" });
  const [keyName, setKeyName] = useState("");
  const [newKey, setNewKey] = useState("");
  const [nu, setNu] = useState({ username: "", password: "", role: "member" });
  const chpw = useMutation({ mutationFn: () => api("/api/auth/password", { body: pw }), onSuccess: () => setPw({ current: "", new: "" }) });
  const mk = useMutation({ mutationFn: () => api<any>("/api/keys", { body: { name: keyName || "script" } }), onSuccess: (d) => { setNewKey(d.key); qc.invalidateQueries({ queryKey: ["/api/keys"] }); } });
  const rk = useMutation({ mutationFn: (id: number) => api(`/api/keys/${id}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/keys"] }) });
  const mu = useMutation({ mutationFn: () => api("/api/admin/users", { body: nu }), onSuccess: () => { setNu({ username: "", password: "", role: "member" }); qc.invalidateQueries({ queryKey: ["/api/admin/users"] }); } });
  const du = useMutation({ mutationFn: (id: number) => api(`/api/admin/users/${id}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/admin/users"] }) });
  const s = settings.data;
  const repo = s?.data_dir ? s.data_dir.replace(/\/data$/, "") : "<repo>";
  return (
    <Page title="Settings & API" subtitle="Your account, API keys, team members, the MCP server and the current configuration.">
      <Tabs tabs={[["account", "Account"], ["api", "API & MCP"], ...(user.role === "admin" ? [["users", "Team"] as [string, string]] : []), ["config", "Configuration"]]} value={tab} onChange={setTab} />
      {tab === "account" && (
        <Card title="Change password">
          <form className="flex flex-wrap gap-2 pt-1" onSubmit={(e) => { e.preventDefault(); chpw.mutate(); }}>
            <Input type="password" placeholder="Current password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} autoComplete="current-password" />
            <Input type="password" placeholder="New password (8+ characters)" value={pw.new} onChange={(e) => setPw({ ...pw, new: e.target.value })} autoComplete="new-password" />
            <Button type="submit" kind="primary">Change</Button>
            {chpw.isSuccess && <span className="text-good text-[13px]">Changed.</span>}
            {chpw.error && <span className="text-bad text-[13px]">{String((chpw.error as any).message)}</span>}
          </form>
        </Card>
      )}
      {tab === "api" && (
        <>
          <Card title="API keys">
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); mk.mutate(); }}><Input placeholder="Key name" value={keyName} onChange={(e) => setKeyName(e.target.value)} /><Button type="submit" kind="primary">Create key</Button></form>
            {newKey && <Notice tone="warn"><div>Copy it now, it is shown once:</div><code className="break-all">{newKey}</code></Notice>}
            <div className="overflow-x-auto"><table className="w-full text-[13px] mt-2"><tbody>{(keys.data || []).map((k) => <tr key={k.id} className="border-b border-line last:border-0"><td className="py-1.5">{k.name}</td><td><code>{k.prefix}…</code></td><td className="text-ink-2">used {ago(k.last_used_at)}</td><td className="text-right">{k.revoked_at ? <Badge tone="bad">revoked</Badge> : <Button small kind="danger" onClick={() => rk.mutate(k.id)}>Revoke</Button>}</td></tr>)}</tbody></table></div>
          </Card>
          <Card title="REST API">
            <div className="text-[13px] space-y-2">
              <p>Every screen uses the same JSON API. Send your key in the <code>X-API-Key</code> header. Interactive docs: <a className="link" href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a>.</p>
              <pre className="bg-surface-2 rounded-lg p-3 text-[12px] overflow-auto">{`curl -H "X-API-Key: sk_scout_…" "http://127.0.0.1:8710/api/apps?tags=sorting&released_within_days=14&sort=released"
curl -H "X-API-Key: sk_scout_…" "http://127.0.0.1:8710/api/charts?country=us&chart=top_grossing&category=6014"
curl -H "X-API-Key: sk_scout_…" "http://127.0.0.1:8710/api/apps?tags=sorting&format=csv" -o sorting.csv`}</pre>
            </div>
          </Card>
          <Card title="MCP server (Claude Code, Codex, Claude Desktop)">
            <div className="text-[13px] space-y-2">
              <p>29 read-only tools over stdio: search_apps, get_app, app_metrics_history, get_developer, top_charts, top_movers, app_timeline, new_releases, list_tags, list_categories, search_ads, get_ad, list_xray_integrations, search_reports, get_report, plus search_developers, list_publishers, get_publisher, transfers, app_reviews, similar_apps, compare_apps, install_movers, opportunities, market_pulse, daily_radar, steam_charts, data_coverage and run_sql (read-only role).</p>
              <pre className="bg-surface-2 rounded-lg p-3 text-[12px] overflow-auto">{`# Claude Code
claude mcp add hitseer -s user -- ${repo}/.venv/bin/python -m scout mcp

# Any MCP client (JSON config)
{"mcpServers": {"scout": {"command": "${repo}/.venv/bin/python", "args": ["-m", "scout", "mcp"], "cwd": "${repo}"}}}`}</pre>
            </div>
          </Card>
        </>
      )}
      {tab === "users" && user.role === "admin" && (
        <Card title="Team">
          <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); mu.mutate(); }}>
            <Input placeholder="Username" value={nu.username} onChange={(e) => setNu({ ...nu, username: e.target.value })} />
            <Input type="password" placeholder="Password (8+)" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} autoComplete="new-password" />
            <Select value={nu.role} onChange={(v) => setNu({ ...nu, role: v })} options={[["viewer", "Viewer (read only)"], ["member", "Member"], ["admin", "Admin"]]} />
            <Button type="submit" kind="primary">Add user</Button>
            {mu.error && <span className="text-bad text-[13px]">{String((mu.error as any).message)}</span>}
          </form>
          <div className="overflow-x-auto"><table className="w-full text-[13px] mt-3"><tbody>{(users.data || []).map((u) => <tr key={u.id} className="border-b border-line last:border-0"><td className="py-1.5 font-medium">{u.username}</td><td><Badge>{u.role}</Badge></td><td className="text-ink-2">last login {ago(u.last_login_at)}</td><td className="text-right">{u.id !== user.id && <Button small kind="danger" onClick={() => { if (confirm(`Delete ${u.username}?`)) du.mutate(u.id); }}>Delete</Button>}</td></tr>)}</tbody></table></div>
        </Card>
      )}
      {tab === "config" && s && (
        <Card title="Configuration (read only)">
          <Notice>{s.edit_hint}</Notice>
          <pre className="bg-surface-2 rounded-lg p-3 text-[12px] overflow-auto mt-3">{JSON.stringify(s, null, 2)}</pre>
        </Card>
      )}
    </Page>
  );
}
