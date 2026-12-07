import { useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { Badge, Button, Card, Empty, ErrorBox, Icon, Input, KV, Notice, Page, Pager, PlatformBadge, Select, Spinner, Tabs, ago, fmtDate, fmtDateTime, fmtInt, useApi } from "../components/ui";
import { AdGrid, AdWindow, LibraryTabs, NETWORK, OtherLibraries, countryName } from "../components/Ads";
import { useFilters } from "./Search";
import { IS_LOCAL, STATIC } from "../brand";

// ------------------------------------------------------------------------ Ad library
const SORTS: [string, string][] = [["views", "Most views"], ["growth", "Growing fastest"], ["newest", "Newest"]];
const STARTED: [string, string][] = [["", "Any start date"], ["7", "Started in the last 7 days"], ["30", "Started in the last 30 days"], ["90", "Started in the last 90 days"]];
// The countries of Snapchat's Ads Gallery: the EU and Turkey.
const COUNTRIES = "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK TR".split(" ")
  .map((c) => [c, countryName(c)] as [string, string]).sort((a, b) => a[1].localeCompare(b[1]));

function Coverage({ rows }: { rows: any[] }) {
  const count = (r: any) => fmtInt(STATIC ? r.linked : r.n); // the online version lists ads of tracked games only
  const live = rows.filter((r) => r.source !== "adscope");
  const old = rows.filter((r) => r.source === "adscope" && (r.linked || !STATIC));
  const until = old.map((r) => String(r.newest || "")).sort().pop();
  return (
    <div className="text-[12px] text-ink-2">
      {live.map((r) => `${NETWORK[r.network] || r.network}: ${count(r)} videos and pictures of ${fmtInt(r.games)} games, last checked ${fmtDateTime(r.checked_at)}`).join(" · ") || "No live source has been read yet"}
      {old.length > 0 && <> · Earlier captures{until ? ` until ${fmtDate(until)}` : ""}: {old.map((r) => `${NETWORK[r.network] || r.network || "other"} ${count(r)}`).join(", ")}</>}
    </div>
  );
}

export function Ads() {
  const f = useFilters({});
  const limit = 48;
  const offset = Number(f.get("offset") || 0);
  const { ad, ...params } = f.all();
  const q = useApi<any>(`/api/ads?${new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) })}`);
  const game = useApi<any>(f.get("app_id") ? `/api/apps/${f.get("app_id")}` : null);
  const nothing = q.data && q.data.total === 0 && f.get("q");
  const named = useApi<any>(nothing ? `/api/apps?${new URLSearchParams({ q: f.get("q"), limit: "5" })}` : null); // games of that name: their Ads tab says what was checked
  const [text, setText] = useState(f.get("q"));
  const networks = Array.from(new Set<string>((q.data?.coverage || []).map((c: any) => c.network).filter(Boolean)));
  const country = f.get("country");
  const check = (key: string, label: string) => (
    <label className="flex items-center gap-1 text-[13px] text-ink-2"><input type="checkbox" checked={f.get(key) === "true"} onChange={(e) => f.set({ [key]: e.target.checked ? "true" : null })} /> {label}</label>
  );
  return (
    <Page title="Ad Library" subtitle="The videos games advertise with, and how often each one was shown. Read from Snapchat's public Ads Gallery, which lists every ad of the last 12 months in the EU and Turkey with its views.">
      <LibraryTabs value="/ads" />
      <Card>
        <div className="flex flex-wrap items-center gap-2 pt-3">
          <form onSubmit={(e) => { e.preventDefault(); f.set({ q: text.trim() }); }} className="flex gap-1 max-w-full"><Input placeholder="Game, studio or ad text" value={text} onChange={(e) => setText(e.target.value)} className="w-60 min-w-0" /><Button type="submit">Search</Button></form>
          <Select title="Sort" value={f.get("sort") || "views"} onChange={(v) => f.set({ sort: v === "views" ? null : v })} options={SORTS} />
          <Select title="Network" value={f.get("network")} onChange={(v) => f.set({ network: v })} options={[["", "All networks"], ...networks.map((n) => [n, NETWORK[n] || n] as [string, string])]} />
          <Select title="First day of the ad" value={f.get("days")} onChange={(v) => f.set({ days: v })} options={STARTED} />
          <Select title="Shown in" value={country} onChange={(v) => f.set({ country: v })} options={[["", "All countries"], ...(country && !COUNTRIES.some(([c]) => c === country) ? [[country, countryName(country)] as [string, string]] : []), ...COUNTRIES]} />
          {check("playable", "with a playable")}
          <label className="flex items-center gap-1 text-[13px] text-ink-2"><input type="checkbox" checked={f.get("status") === "active"} onChange={(e) => f.set({ status: e.target.checked ? "active" : null })} /> not stopped</label>
          {!STATIC && check("linked", "linked to a tracked game")}
        </div>
        {f.get("app_id") && (
          <div className="mt-2 flex items-center gap-2 text-[13px]">Only ads of {game.data ? <Link className="link" to={`/apps/${game.data.id}?tab=ads`}>{game.data.title}</Link> : "one game"}<Button small onClick={() => f.set({ app_id: null })}>Show all games</Button></div>
        )}
      </Card>
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
        <>
          <Coverage rows={q.data.coverage || []} />
          {q.data.items.some((c: any) => c.media_expired) && (
            <Notice>Cards without a picture are earlier captures: Meta, TikTok and Google sign their media links for a few days only. Open the card to see the ad on its public page.</Notice>
          )}
          <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          {q.data.items.length > 0 ? <AdGrid items={q.data.items} /> : (
            <Card>
              <Empty title="No ads match" note="A game without ads here may still advertise on other networks.">
                {named.data?.items?.length > 0 && (
                  <div className="text-[13px] space-y-1.5">
                    <div className="text-ink-2">What was checked for each game:</div>
                    {named.data.items.map((a: any) => <Link key={a.id} to={`/apps/${a.id}?tab=ads`} className="flex items-center justify-center gap-2 hover:text-accent min-w-0"><Icon src={a.icon_url} size={22} rounded="rounded" /><span className="truncate">{a.title}</span><PlatformBadge p={a.platform} /></Link>)}
                  </div>
                )}
              </Empty>
            </Card>
          )}
          <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          {STATIC && q.data.per_game && !f.get("app_id") && <div className="text-[12px] text-ink-2">The online version lists the {q.data.per_game} most seen and the {q.data.per_game} fastest growing ads of each game, and every one of the last {q.data.new_days} days. A game's Ads tab has more.</div>}
        </>
      )}
      <Card title={f.get("q") ? `Search “${f.get("q")}” in the other ad libraries` : "Other ad libraries"}>
        {f.get("q") ? <OtherLibraries title={f.get("q")} studio={f.get("q")} />
          : <div className="text-[13px] text-ink-2">Meta, TikTok and Apple have public ad libraries too, but HitSeer may not read them by program. Search for a game above, or open its Ads tab, and you get buttons that run the same search there.</div>}
      </Card>
      {ad && <AdWindow id={Number(ad)} onClose={() => f.set({ ad: null, offset: f.get("offset") })} />}
    </Page>
  );
}

// ------------------------------------------------------------------------ X-Ray
const CAT_ORDER = ["publisher", "mediation", "ads", "attribution", "analytics", "consent", "payments", "crash", "backend", "social", "protection", "engine_lib", "other"];

function NewXray() {
  const [sp] = useSearchParams();
  const qc = useQueryClient();
  const [source, setSource] = useState(sp.get("package") ? (IS_LOCAL ? "adb" : "apkpure") : "upload");
  const [target, setTarget] = useState(sp.get("package") || "");
  const [dna, setDna] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const go = useMutation({
    mutationFn: () => {
      const fd = new FormData();
      fd.set("dna", String(dna));
      if (source === "upload") { if (file.current?.files?.[0]) fd.set("file", file.current.files[0]); fd.set("source", "path"); }
      else { fd.set("target", target); fd.set("source", source); }
      return api("/api/xray", { form: fd });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/xray"] }),
  });
  return (
    <Card title="New X-Ray">
      <div className="space-y-3">
        {/* Files on the Mac and the phone over adb only exist on the Mac itself; through the tunnel the server refuses them. */}
        <Tabs tabs={IS_LOCAL ? [["upload", "Upload APK / XAPK"], ["path", "File on this Mac"], ["adb", "Pull from my phone (adb)"], ["apkpure", "Download (APKPure)"]]
          : [["upload", "Upload APK / XAPK"], ["apkpure", "Download (APKPure)"]]} value={source} onChange={setSource} />
        {source === "upload" ? <input ref={file} type="file" accept=".apk,.xapk,.apks,.apkm" className="text-[13px]" />
          : <Input value={target} onChange={(e) => setTarget(e.target.value)} placeholder={source === "path" ? "/Users/…/game.xapk or a folder of split APKs" : "com.studio.game"} className="w-full max-w-xl" />}
        <div className="text-[12px] text-ink-2">
          {source === "adb" && "The game must be installed on the connected Android phone (USB debugging on)."}
          {source === "apkpure" && "Downloads the public build from the APKPure mirror with apkeep. Use builds you are allowed to analyse."}
          {source === "upload" && "The file is analysed locally and deleted afterwards."}
        </div>
        <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={dna} onChange={(e) => setDna(e.target.checked)} /> Game DNA too: code layout, configs and asset inventory (slow, several GB of temp space)</label>
        <div className="flex items-center gap-2">
          <Button kind="primary" disabled={go.isPending} onClick={() => go.mutate()}>{go.isPending ? "Queuing…" : "Start X-Ray"}</Button>
          {go.data && <span className="text-good text-[13px]">Queued as <Link className="link" to={`/xray/${(go.data as any).id}`}>#{(go.data as any).id}</Link></span>}
          {go.error && <span className="text-bad text-[13px]">{String((go.error as any).message)}</span>}
        </div>
        <div className="text-[12px] text-ink-2">Extracted material is for internal analysis only: never ship, publish or redistribute it.</div>
      </div>
    </Card>
  );
}

export function XRay() {
  const [tab, setTab] = useState("reports");
  const [sdk, setSdk] = useState("");
  const q = useApi<any>(`/api/xray${sdk ? `?sdk=${encodeURIComponent(sdk)}` : ""}`, { refetch: 10000 });
  return (
    <Page title="X-Ray" subtitle="What a game is built with: engine and version, scripting backend, every SDK (ads, mediation, attribution, publisher SDKs), public ad-account keys and permissions.">
      {!STATIC && q.data && !q.data.extractor_ready && <Notice tone="warn">The Aqua extractor is not set up. Run <code>~/Desktop/Aqua/extractor/setup.sh</code> once.</Notice>}
      {!STATIC && <NewXray />}
      <Tabs tabs={[["reports", `Reports${q.data?.queued ? ` (${q.data.queued} running)` : ""}`], ["sdks", "SDK integrations"]]} value={tab} onChange={setTab} />
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : tab === "reports" ? (
        <Card actions={sdk && <Button small onClick={() => setSdk("")}>Clear filter: {sdk}</Button>}>
          {q.data.items.length === 0 ? <Empty title="No X-Ray reports yet" /> : (
            <div className="overflow-x-auto"><table className="w-full text-[13px]">
              <thead><tr className="text-left text-ink-2 border-b border-line"><th className="py-2 font-medium">App</th><th className="font-medium">Version</th><th className="font-medium">Engine</th><th className="font-medium">SDKs</th><th className="font-medium">Status</th><th className="font-medium">When</th></tr></thead>
              <tbody>{q.data.items.map((r: any) => (
                <tr key={r.id} className="border-b border-line last:border-0">
                  <td className="py-2"><Link to={`/xray/${r.id}`} className="flex items-center gap-2 hover:text-accent"><Icon src={r.icon_url} size={28} /><span>{r.title || r.package || `report #${r.id}`}</span></Link></td>
                  <td>{r.version_name || "–"}</td><td>{r.engine ? `${r.engine} ${r.engine_version || ""} ${r.scripting_backend || ""}` : "–"}</td><td className="tabular">{r.sdk_count ?? "–"}</td>
                  <td><Badge tone={r.status === "done" ? "good" : r.status === "failed" ? "bad" : "accent"}>{r.status}{r.mode === "dna" ? " · DNA" : r.mode === "exodus" ? " · εxodus" : ""}</Badge></td><td className="text-ink-2">{ago(r.created_at)}</td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
        </Card>
      ) : (
        <Card>
          {q.data.integrations.length === 0 ? <Empty title="No SDKs yet" note="Run an X-Ray first." /> : (
            <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-x-6">
              {CAT_ORDER.map((cat) => {
                const rows = q.data.integrations.filter((s: any) => s.category === cat);
                if (!rows.length) return null;
                return (
                  <div key={cat} className="py-2">
                    <div className="text-[12px] uppercase tracking-wide text-ink-2 mb-1">{cat.replace("_", " ")}</div>
                    {rows.map((s: any) => <button key={s.sdk} onClick={() => { setSdk(s.sdk); setTab("reports"); }} className="w-full flex justify-between text-[13px] py-0.5 hover:text-accent"><span>{s.sdk}</span><span className="tabular text-ink-2">{s.apps} apps</span></button>)}
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      )}
    </Page>
  );
}

export function XRayDetail() {
  const { id } = useParams();
  const q = useApi<any>(`/api/xray/${id}`, { refetch: 8000 });
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="X-Ray"><ErrorBox error={q.error} /></Page>;
  const r = q.data;
  const byCat: Record<string, any[]> = {};
  (r.sdks || []).forEach((s: any) => { (byCat[s.category] ||= []).push(s); });
  return (
    <Page title={r.title || r.package || `X-Ray #${r.id}`} subtitle={<span className="flex items-center gap-2">{r.platform && <PlatformBadge p={r.platform} />}<code className="text-[12px]">{r.package}</code> v{r.version_name} ({r.version_code})</span>}
      actions={r.app_id && <Link to={`/apps/${r.app_id}`} className="text-[13px] px-3 py-1.5 rounded-lg border border-line">Open app →</Link>}>
      {r.status !== "done" && <Notice tone={r.status === "failed" ? "warn" : "info"}>Status: <b>{r.status}</b>{r.error && <div className="text-bad whitespace-pre-wrap text-[12px] mt-1">{r.error}</div>}</Notice>}
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Build">
          <KV rows={[["Engine", r.engine], ["Engine version", r.engine_version], ["Scripting", r.scripting_backend], ["ABIs", (r.abis || []).join(", ")],
            ["Min / target SDK", r.summary?.min_sdk && `${r.summary.min_sdk} / ${r.summary.target_sdk}`], ["Size unpacked", r.summary?.raw_size && `${(r.summary.raw_size / 1e6).toFixed(0)} MB`],
            ["Billing library", r.summary?.billing_library], ["Addressables", r.summary?.addressables === undefined ? null : String(r.summary.addressables)],
            ["Input", `${r.input_source}`], ["Finished", fmtDateTime(r.finished_at)]]} />
        </Card>
        <Card title="Public keys in the manifest">
          {Object.keys(r.keys || {}).length === 0 ? <div className="text-ink-2 text-[13px]">None found.</div> : <KV rows={Object.entries(r.keys).map(([k, v]) => [k.replace(/_/g, " "), <code className="text-[12px] break-all">{String(v)}</code>] as [string, any])} />}
          <div className="text-[12px] text-ink-2 mt-2">The same AdMob publisher id or AppLovin key across studios is evidence they share an ad account (publisher detection).</div>
        </Card>
        <Card title="Since the previous version">
          {!r.diff?.previous ? <div className="text-ink-2 text-[13px]">First X-Ray of this app.</div> : (
            <div className="text-[13px] space-y-1"><div>Compared with <Link className="link" to={`/xray/${r.diff.previous}`}>#{r.diff.previous}</Link></div>
              <div className="text-good">Added: {r.diff.added.join(", ") || "none"}</div><div className="text-bad">Removed: {r.diff.removed.join(", ") || "none"}</div></div>
          )}
        </Card>
      </div>
      <Card title={`SDKs (${(r.sdks || []).length})`}>
        <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-x-6">
          {CAT_ORDER.filter((c) => byCat[c]).map((cat) => (
            <div key={cat} className="py-2">
              <div className="text-[12px] uppercase tracking-wide text-ink-2 mb-1">{cat.replace("_", " ")}</div>
              {byCat[cat].map((s) => <div key={s.sdk} className="text-[13px] py-0.5" title={(s.evidence || []).join("\n")}>{s.sdk} <span className="text-[11px] text-ink-2">{(s.evidence || []).length} hits</span></div>)}
            </div>
          ))}
        </div>
      </Card>
      {(r.permissions || []).length > 0 && <Card title={`Permissions (${r.permissions.length})`}><div className="flex flex-wrap gap-1">{r.permissions.map((p: string) => <Badge key={p} wrap>{p.replace("android.permission.", "")}</Badge>)}</div></Card>}
      {r.dna && <Card title="Game DNA"><div className="text-[13px] whitespace-pre-wrap max-h-[480px] overflow-auto scrollbar-thin">{r.dna.summary_md || JSON.stringify(r.dna.state, null, 2)}</div>{r.out_dir && <div className="text-[12px] text-ink-2 mt-2">Full output: <code>{r.out_dir}</code></div>}</Card>}
    </Page>
  );
}
