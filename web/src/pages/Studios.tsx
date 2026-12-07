import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { STATIC } from "../brand";
import { GoogleAds } from "../components/GoogleAds";
import { AddToList, AppTable, AppTitle, Badge, Button, Card, Empty, ErrorBox, ExportLinks, Input, KV, Notice, Page, Pager, PlatformBadge, Select, Spinner, Tag, fmtDate, fmtInt, useApi } from "../components/ui";
import { FilterBar, useFilters } from "./Search";

const EVIDENCE_LABEL: Record<string, string> = {
  account_name: "Store account name", sdk: "Publisher SDK in the build", app_ads_manager: "app-ads.txt names the publisher as manager/owner",
  privacy_domain: "Privacy policy on publisher domain", email_domain: "Support email on publisher domain", website_domain: "Website on publisher domain",
  transfer: "App transferred from/to the publisher", app_ads_overlap: "Shares rare app-ads.txt lines with the publisher", ad_account: "Same ad account (AdMob / AppLovin key)",
  manual: "Linked by hand",
};

export function Evidence({ rows }: { rows: any[] }) {
  if (!rows?.length) return <span className="text-ink-2">–</span>;
  return (
    <ul className="space-y-0.5">
      {rows.map((e, i) => (
        <li key={i} className="text-[12px]"><Badge tone="neutral">{Number(e.weight).toFixed(2)}</Badge> {EVIDENCE_LABEL[e.kind] || e.kind}
          <span className="text-ink-2"> {Object.entries(e.detail || {}).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ").slice(0, 140)}</span></li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------------ studios
export function Studios() {
  const f = useFilters({ sort: "games" });
  const limit = 50;
  const offset = Number(f.get("offset") || 0);
  const params = f.all();
  const q = useApi<any>(`/api/developers?${new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) })}`);
  const [name, setName] = useState(f.get("q"));
  return (
    <Page title="Studios" subtitle="Every developer account behind a tracked game, with country, contacts, portfolio and publisher links." actions={<ExportLinks path={`/api/developers?${new URLSearchParams(params)}`} />}>
      <Card>
        <div className="flex flex-wrap items-center gap-2 pt-3">
          <form onSubmit={(e) => { e.preventDefault(); f.set({ q: name }); }} className="flex gap-1 max-w-full"><Input placeholder="Studio name or website" value={name} onChange={(e) => setName(e.target.value)} className="w-60 min-w-0" /><Button type="submit">Search</Button></form>
          <Select value={f.get("platform")} onChange={(v) => f.set({ platform: v })} options={[["", "All stores"], ["ios", "App Store"], ["android", "Google Play"], ["steam", "Steam"]]} />
          <Input placeholder="Country (US, TR…)" defaultValue={f.get("country")} onBlur={(e) => f.set({ country: e.target.value.trim().toUpperCase() })} className="w-36" />
          <Select value={f.get("sort")} onChange={(v) => f.set({ sort: v })} options={[["games", "Most games"], ["recent", "Latest release"], ["name", "Name"]]} />
          <label className="flex items-center gap-1 text-[13px] text-ink-2"><input type="checkbox" checked={f.get("starred") === "true"} onChange={(e) => f.set({ starred: e.target.checked ? "true" : null })} /> starred</label>
          <label className="flex items-center gap-1 text-[13px] text-ink-2"><input type="checkbox" checked={f.get("watched") === "true"} onChange={(e) => f.set({ watched: e.target.checked ? "true" : null })} /> watched</label>
          <label className="flex items-center gap-1 text-[13px] text-ink-2"><input type="checkbox" checked={f.get("linked") === "true"} onChange={(e) => f.set({ linked: e.target.checked ? "true" : null })} /> linked to a publisher</label>
        </div>
      </Card>
      <Card>
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
          <>
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
            <div className="overflow-x-auto"><table className="w-full text-[13px]">
              <thead><tr className="text-left text-ink-2 border-b border-line"><th className="py-2 font-medium">Studio</th><th className="font-medium">Store</th><th className="font-medium">Country</th><th className="font-medium">Games</th><th className="font-medium">Publisher</th><th className="font-medium">Latest release</th><th className="font-medium">Latest update</th><th /></tr></thead>
              <tbody>{q.data.items.map((d: any) => (
                <tr key={d.id} className="border-b border-line last:border-0 hover:bg-surface-2/60">
                  <td className="py-2"><Link to={`/studios/${d.id}`} className="font-medium hover:text-accent">{d.name}</Link>{d.starred && <span className="ml-1 text-accent">★</span>}<div className="text-[12px] text-ink-2 truncate max-w-xs">{d.website}</div></td>
                  <td><PlatformBadge p={d.platform} /></td><td>{d.country || "–"}</td><td className="tabular">{d.game_count}</td>
                  <td>{d.publisher ? <Link to={`/publishers/${d.publisher_slug}`}><Badge tone="accent">{d.publisher}</Badge></Link> : "–"}</td>
                  <td className="tabular">{fmtDate(d.last_release)}</td><td className="tabular">{fmtDate(d.last_update)}</td>
                  <td className="text-right"><AddToList developerId={d.id} /></td>
                </tr>
              ))}</tbody>
            </table></div>
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          </>
        )}
      </Card>
    </Page>
  );
}

export function StudioDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useApi<any>(`/api/developers/${id}`);
  const pubs = useApi<any[]>("/api/publishers");
  const [pub, setPub] = useState("");
  const upd = useMutation({ mutationFn: (body: any) => api(`/api/developers/${id}`, { method: "PATCH", body }), onSuccess: () => qc.invalidateQueries({ queryKey: [`/api/developers/${id}`] }) });
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="Studio"><ErrorBox error={q.error} /></Page>;
  const d = q.data;
  return (
    <Page title={d.name} subtitle={<span className="flex items-center gap-2"><PlatformBadge p={d.platform} />{d.country && <span>{d.country}</span>}{d.publisher && <Link to={`/publishers/${d.publisher_slug}`}><Badge tone="accent">{d.publisher}</Badge></Link>}</span>}
      actions={<>
        {!STATIC && <>
          <Button onClick={() => upd.mutate({ starred: !d.starred })}>{d.starred ? "★ Starred" : "☆ Star"}</Button>
          <Button onClick={() => upd.mutate({ watched: !d.watched })}>{d.watched ? "Watching" : "Watch new games"}</Button>
        </>}
        <AddToList developerId={d.id} />
      </>}>
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Studio info">
          <KV rows={[
            ["Store id", <code className="text-[12px]">{d.store_dev_id}</code>], ["Website", d.website && <a className="link break-all" href={d.website} target="_blank" rel="noreferrer noopener">{d.website}</a>],
            ["Email", d.email], ["Address", d.address], ["Country", d.country ? `${d.country} (${d.country_source || "store"})` : null], ["Privacy policy", d.privacy_url && <a className="link break-all" href={d.privacy_url} target="_blank" rel="noreferrer noopener">{d.privacy_url}</a>],
            ["Games / apps", `${d.game_count} / ${d.app_count}`], ["Portfolio checked", fmtDate(d.portfolio_checked_at)],
            ["app-ads.txt", d.app_ads_txt ? (d.app_ads_txt.error ? `error: ${d.app_ads_txt.error}` : `${d.app_ads_txt.domain}: ${fmtInt(d.app_ads_txt.line_count)} lines`) : "not fetched"],
          ]} />
        </Card>
        <Card title="Publisher link">
          {d.publisher ? <div className="mb-2">Linked to <Link className="link" to={`/publishers/${d.publisher_slug}`}>{d.publisher}</Link>, score {Number(d.publisher_score || 0).toFixed(2)}{d.extra?.publisher_manual && " (set by hand)"}</div> : <div className="mb-2 text-ink-2">No publisher link (score below 0.7 or no evidence).</div>}
          <Evidence rows={d.evidence} />
          {!STATIC && <div className="flex gap-1 mt-3">
            <Select value={pub} onChange={setPub} options={[["", "Set publisher by hand…"], ...(pubs.data || []).map((p: any) => [String(p.id), p.name] as [string, string])]} />
            <Button small disabled={!pub} onClick={() => upd.mutate({ publisher_id: Number(pub) })}>Link</Button>
            {d.publisher && <Button small kind="danger" onClick={() => upd.mutate({ clear_publisher: true })}>Unlink</Button>}
          </div>}
        </Card>
        <Card title="Transfers">
          {d.transfers.length === 0 ? <div className="text-ink-2 text-[13px]">No transfers in or out.</div> : d.transfers.map((t: any, i: number) => (
            <div key={i} className="text-[13px] py-1 border-b border-line last:border-0"><b>{t.title}</b> <PlatformBadge p={t.platform} /><div className="text-ink-2 text-[12px]">{t.old?.name} → {t.new?.name} · {fmtDate(t.occurred_at)}</div></div>
          ))}
        </Card>
      </div>
      {d.platform !== "steam" && <GoogleAds key={d.id} companies={d.google_ads || []} day={d.google_day} studio={d.name} />}
      <Card title={`Apps (${d.apps.length})`}><AppTable items={d.apps} cols={["genre", "tags", "released", "updated", "ratings", "installs", "best_rank"]} /></Card>
    </Page>
  );
}

// ------------------------------------------------------------------------ publishers
export function Publishers() {
  const q = useApi<any[]>("/api/publishers");
  const qc = useQueryClient();
  const [form, setForm] = useState({ name: "", domains: "", sdk: "", accounts: "" });
  const add = useMutation({
    mutationFn: () => api("/api/publishers", { body: { name: form.name, domains: form.domains.split(",").map((s) => s.trim()).filter(Boolean), sdk_markers: form.sdk.split(",").map((s) => s.trim()).filter(Boolean), account_names: form.accounts.split(",").map((s) => s.trim()).filter(Boolean) } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["/api/publishers"] }); setForm({ name: "", domains: "", sdk: "", accounts: "" }); },
  });
  return (
    <Page title="Publishers" subtitle="Publishers and the partner studios they ship through, found from store accounts, publisher SDKs, app-ads.txt, shared domains, ad accounts and transfers.">
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
          {q.data!.map((p) => (
            <Link key={p.slug} to={`/publishers/${p.slug}`} className="bg-surface border border-line rounded-xl p-4 hover:border-accent/50">
              <div className="flex items-center justify-between"><span className="font-semibold">{p.name}</span>{p.kind === "custom" && <Badge>custom</Badge>}</div>
              <div className="text-[12px] text-ink-2 mt-1 truncate">{(p.domains || []).join(", ")}</div>
              <div className="grid grid-cols-3 gap-2 mt-3 text-center">
                <div><div className="font-semibold tabular">{p.studios}</div><div className="text-[11px] text-ink-2">studios</div></div>
                <div><div className="font-semibold tabular">{p.games}</div><div className="text-[11px] text-ink-2">games</div></div>
                <div><div className="font-semibold tabular">{p.launches_30d}</div><div className="text-[11px] text-ink-2">launches 30d</div></div>
              </div>
            </Link>
          ))}
        </div>
      )}
      {!STATIC && <Card title="Add a publisher">
        <form className="grid md:grid-cols-5 gap-2" onSubmit={(e) => { e.preventDefault(); if (form.name) add.mutate(); }}>
          <Input placeholder="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <Input placeholder="Domains (comma separated)" value={form.domains} onChange={(e) => setForm({ ...form, domains: e.target.value })} />
          <Input placeholder="SDK names (X-Ray)" value={form.sdk} onChange={(e) => setForm({ ...form, sdk: e.target.value })} />
          <Input placeholder="Store account names" value={form.accounts} onChange={(e) => setForm({ ...form, accounts: e.target.value })} />
          <Button type="submit" kind="primary" disabled={add.isPending}>Add + rescan</Button>
        </form>
        {add.error && <div className="text-bad text-[12px] mt-1">{String((add.error as any).message)}</div>}
      </Card>}
    </Page>
  );
}

export function PublisherDetail() {
  const { slug } = useParams();
  const q = useApi<any>(`/api/publishers/${slug}`);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="Publisher"><ErrorBox error={q.error} /></Page>;
  const p = q.data;
  return (
    <Page title={p.name} subtitle={`${(p.domains || []).join(", ")}${p.sdk_markers?.length ? ` · SDK: ${p.sdk_markers.join(", ")}` : ""}`} actions={<AddToList publisherId={p.id} />}>
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title={`Linked studios (${p.studios.length})`} className="lg:col-span-2">
          {p.studios.length === 0 ? <Empty title="No studios linked yet" note="Links need evidence scoring 0.7 or more. Candidates below sit under the threshold." /> : (
            <div className="overflow-x-auto"><table className="w-full text-[13px]"><tbody>{p.studios.map((s: any) => (
              <tr key={s.id} className="border-b border-line last:border-0 align-top">
                <td className="py-2 pr-3 w-56"><Link to={`/studios/${s.id}`} className="font-medium hover:text-accent">{s.name}</Link><div className="text-[12px] text-ink-2"><PlatformBadge p={s.platform} /> {s.country} · {s.game_count} games · last {fmtDate(s.last_release)}</div></td>
                <td className="py-2"><Evidence rows={s.evidence || []} /></td>
              </tr>
            ))}</tbody></table></div>
          )}
        </Card>
        <div className="space-y-4">
          <Card title="Tag mix">{p.tag_mix.length === 0 ? <div className="text-ink-2 text-[13px]">–</div> : <div className="flex flex-wrap gap-1.5">{p.tag_mix.map((t: any) => <span key={t.tag} className="inline-flex items-center gap-1"><Tag t={t.tag} /><span className="text-[11px] text-ink-2">{t.n}</span></span>)}</div>}</Card>
          <Card title="Candidates (below threshold)">
            {p.candidates.length === 0 ? <div className="text-ink-2 text-[13px]">None.</div> : p.candidates.map((c: any) => (
              <div key={c.id} className="py-1 border-b border-line last:border-0"><Link className="link text-[13px]" to={`/studios/${c.id}`}>{c.name}</Link><Evidence rows={c.evidence} /></div>
            ))}
          </Card>
        </div>
      </div>
      <Card title="Recent launches"><AppTable items={p.recent_launches} cols={["genre", "tags", "released", "ratings", "installs", "best_rank"]} /></Card>
      <Card title="Recent updates">
        {p.recent_updates.length === 0 ? <div className="text-ink-2 text-[13px]">No updates recorded yet.</div> : (
          <div className="divide-y divide-line">{p.recent_updates.map((u: any, i: number) => <div key={i} className="py-1.5 flex justify-between gap-2"><AppTitle r={{ ...u, id: u.app_id }} size={24} /><span className="text-[12px] text-ink-2">{u.new?.version} · {fmtDate(u.occurred_at)}</span></div>)}</div>
        )}
      </Card>
    </Page>
  );
}

// ------------------------------------------------------------------------ transfers
export function Transfers() {
  const f = useFilters({ since_days: "90" });
  const limit = 60;
  const offset = Number(f.get("offset") || 0);
  const params = f.all();
  const q = useApi<any>(`/api/transfers?${new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) })}`);
  return (
    <Page title="Transfers" subtitle="Apps that moved to another developer account: acquisitions, publishing deals and portfolio moves." actions={<><Select value={f.get("since_days")} onChange={(v) => f.set({ since_days: v })} options={[["7", "7 days"], ["30", "30 days"], ["90", "90 days"], ["365", "1 year"]]} /><ExportLinks path={`/api/transfers?${new URLSearchParams(params)}`} /></>}>
      <Notice>A transfer is recorded when a refreshed store record names a different developer account than the stored one. History starts on the day collection began.</Notice>
      <FilterBar f={f} show={["q", "platform", "tags", "min_installs"]} />
      <Card>
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : q.data.items.length === 0 ? <Empty title="No transfers detected in this window" /> : (
          <>
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
            <div className="divide-y divide-line">{q.data.items.map((t: any) => (
              <div key={t.event_id} className="py-2 grid md:grid-cols-[320px_1fr_120px] gap-3 items-center">
                <AppTitle r={t} />
                <div className="text-[13px]">{t.old?.id ? <Link className="link" to={`/studios/${t.old.id}`}>{t.old?.name}</Link> : t.old?.name} → {t.new?.id ? <Link className="link" to={`/studios/${t.new.id}`}>{t.new?.name}</Link> : t.new?.name}</div>
                <div className="text-[12px] text-ink-2 text-right">{fmtDate(t.occurred_at)}</div>
              </div>
            ))}</div>
          </>
        )}
      </Card>
    </Page>
  );
}
