import { useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { Badge, Button, Card, Empty, ErrorBox, Icon, Input, KV, Notice, Page, Pager, PlatformBadge, Select, Spinner, Tabs, ago, fmtDate, fmtDateTime, fmtInt, useApi } from "../components/ui";
import { useFilters } from "./Search";
import { IS_LOCAL, STATIC } from "../brand";

// ------------------------------------------------------------------------ Ad library
const LIBRARY: Record<string, string> = { meta: "Meta Ad Library", tiktok: "TikTok Ad Library", google: "Google Ads Transparency" };
const isVideoUrl = (u?: string) => !!u && /\.(mp4|webm|mov)(\?|$)/i.test(u);

function AdCard({ c, onOpen }: { c: any; onOpen: () => void }) {
  const [broken, setBroken] = useState(false);
  // media_expired comes from the signed CDN link itself; broken covers links without an expiry stamp
  const dead = c.media_expired || broken;
  return (
    <div className="bg-surface border border-line rounded-xl overflow-hidden flex flex-col">
      <button onClick={onOpen} className="bg-surface-2 aspect-[4/5] grid place-items-center overflow-hidden">
        {!dead && c.thumb_url ? <img src={c.thumb_url} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} className="w-full h-full object-cover" />
          : !dead && isVideoUrl(c.media_url) ? <video src={c.media_url} muted preload="metadata" onError={() => setBroken(true)} className="w-full h-full object-cover" />
          : (
            <span className="w-full h-full p-3 flex flex-col text-left">
              <span className="text-[12px] whitespace-pre-line line-clamp-[10]">{c.body || c.title || "No ad text"}</span>
              <span className="mt-auto pt-2 text-[11px] text-ink-2">{dead ? (c.media_expires_at ? `Media link expired ${fmtDate(c.media_expires_at)}` : "Media no longer available") : "No media"}</span>
            </span>
          )}
      </button>
      <div className="p-2.5 space-y-1 text-[12px]">
        <div className="flex items-center justify-between gap-1"><Badge tone="accent">{c.network || c.source}</Badge><span className="text-ink-2">{c.format}</span></div>
        {c.app_id ? <Link to={`/apps/${c.app_id}`} className="flex items-center gap-1.5 hover:text-accent"><Icon src={c.app_icon} size={18} rounded="rounded" /><span className="truncate">{c.app_title}</span></Link> : <div className="truncate">{c.advertiser || "Unknown advertiser"}</div>}
        <div className="text-ink-2">{fmtDate(c.first_seen)} → {fmtDate(c.last_seen)}</div>
        {c.view_url && <a className="link block truncate" href={c.view_url} target="_blank" rel="noreferrer noopener" title="The ad on its public ad-library page">View in {LIBRARY[c.network] || "the ad library"} ↗</a>}
      </div>
    </div>
  );
}

export function Ads() {
  const f = useFilters({});
  const limit = 48;
  const offset = Number(f.get("offset") || 0);
  const params = f.all();
  const q = useApi<any>(`/api/ads?${new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) })}`);
  const [open, setOpen] = useState<number | null>(f.get("ad") ? Number(f.get("ad")) : null);
  const one = useApi<any>(open ? `/api/ads/${open}` : null);
  const [text, setText] = useState(f.get("q"));
  const networks = Array.from(new Set<string>((q.data?.coverage || []).map((c: any) => c.network).filter(Boolean)));
  const adscopeNewest = (q.data?.coverage || []).filter((c: any) => c.source === "adscope").map((c: any) => String(c.newest || "")).sort().pop();
  const stale = adscopeNewest && Date.now() - new Date(adscopeNewest).getTime() > 14 * 86400_000 ? adscopeNewest : null;
  return (
    <Page title="Ad Library" subtitle="Ad creatives from the official Meta Ad Library API (with your free token) and your AdScope captures. Every ad links to its public ad-library page.">
      {stale && (
        <Notice tone="warn">
          AdScope captures end on {fmtDate(stale)}. Ad networks sign their media links for a few days only, so those previews no longer load: cards show the ad text and open the ad on its public ad-library page (Meta, TikTok, Google keep ads there for about a year). Fresh creatives: add the free Meta token in .env, or run AdScope again.
        </Notice>
      )}
      {q.data?.blocked && (
        <Notice tone="warn">
          {q.data.blocked.meta && <div>Meta: {q.data.blocked.meta}</div>}
          <div>TikTok: {q.data.blocked.tiktok}</div>
          <div>AppLovin, Mintegral, Unity, ironSource: {q.data.blocked.applovin_mintegral_unity_ironsource}</div>
        </Notice>
      )}
      <Card>
        <div className="flex flex-wrap items-center gap-2 pt-3">
          <form onSubmit={(e) => { e.preventDefault(); f.set({ q: text }); }} className="flex gap-1 max-w-full"><Input placeholder="Advertiser or ad text" value={text} onChange={(e) => setText(e.target.value)} className="w-60 min-w-0" /><Button type="submit">Search</Button></form>
          <Select value={f.get("network")} onChange={(v) => f.set({ network: v })} options={[["", "All networks"], ...networks.map((n) => [n, n] as [string, string])]} />
          <Select value={f.get("source")} onChange={(v) => f.set({ source: v })} options={[["", "All sources"], ["meta_api", "Meta Ad Library API"], ["adscope", "AdScope captures"]]} />
          <Input placeholder="Country (DE…)" defaultValue={f.get("country")} onBlur={(e) => f.set({ country: e.target.value.trim().toUpperCase() })} className="w-28" />
          <label className="flex items-center gap-1 text-[13px] text-ink-2"><input type="checkbox" checked={f.get("linked") === "true"} onChange={(e) => f.set({ linked: e.target.checked ? "true" : null })} /> linked to a tracked app</label>
        </div>
      </Card>
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
        <>
          <div className="text-[12px] text-ink-2">Coverage: {(q.data.coverage || []).map((c: any) => `${c.source}/${c.network || "?"} ${fmtInt(c.n)}`).join(" · ") || "none"}</div>
          <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          {q.data.items.length === 0 ? <Card><Empty title="No ads match" /></Card> : (
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3">{q.data.items.map((c: any) => <AdCard key={c.id} c={c} onOpen={() => setOpen(c.id)} />)}</div>
          )}
          <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
        </>
      )}
      {open && (
        <div className="fixed inset-0 z-50 bg-black/60 grid place-items-center p-4" onClick={() => setOpen(null)}>
          <div className="bg-surface border border-line rounded-xl max-w-3xl w-full max-h-[90vh] overflow-auto p-4 space-y-3" onClick={(e) => e.stopPropagation()}>
            {one.isLoading ? <Spinner /> : one.data && (
              <>
                <div className="flex justify-between"><b>{one.data.advertiser || one.data.app_title}</b><Button small kind="ghost" onClick={() => setOpen(null)}>✕</Button></div>
                {one.data.media_url && !one.data.media_expired && (isVideoUrl(one.data.media_url) ? <video src={one.data.media_url} controls muted className="max-h-[60vh] mx-auto rounded" /> : <img src={one.data.media_url} alt="" referrerPolicy="no-referrer" className="max-h-[60vh] mx-auto rounded" />)}
                {one.data.media_expired && <Notice>The media link expired at the source on {fmtDate(one.data.media_expires_at)}.{one.data.view_url ? " The ad itself is still on its public ad-library page:" : ""} {one.data.view_url && <a className="link" href={one.data.view_url} target="_blank" rel="noreferrer noopener">open in {LIBRARY[one.data.network] || "the ad library"} ↗</a>}</Notice>}
                {one.data.body && <div className="text-[13px] whitespace-pre-line">{one.data.body}</div>}
                <KV rows={[["Network", one.data.network], ["Source", one.data.source], ["Format", one.data.format], ["Countries", (one.data.countries || []).join(", ")], ["Platforms", (one.data.platforms || []).join(", ")], ["Running", `${fmtDate(one.data.first_seen)} → ${fmtDate(one.data.last_seen)}`], ["Ad library page", one.data.view_url && <a className="link break-all" href={one.data.view_url} target="_blank" rel="noreferrer noopener">{LIBRARY[one.data.network] || one.data.view_url} ↗</a>], ["Landing", one.data.landing_url && <a className="link break-all" href={one.data.landing_url} target="_blank" rel="noreferrer noopener">{one.data.landing_url}</a>], ["App", one.data.app_id && <Link className="link" to={`/apps/${one.data.app_id}`}>{one.data.app_title}</Link>]]} />
              </>
            )}
          </div>
        </div>
      )}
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
