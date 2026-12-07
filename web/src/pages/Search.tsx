import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api";
import { STATIC } from "../brand";
import { Chart } from "../components/Chart";
import { AppTable, Button, Card, Empty, ErrorBox, ExportLinks, Icon, Input, KV, Page, Pager, PlatformBadge, Select, Spinner, Tag, fmtDate, fmtInt, useApi } from "../components/ui";

export const SORTS: [string, string][] = [["", "Default"], ["released", "Newest release"], ["updated", "Recently updated"], ["first_seen", "First seen"], ["installs", "Installs"], ["ratings", "Ratings count"], ["rating", "Rating"], ["rank", "Best chart rank"], ["gain_7d", "Install gain 7d"], ["title", "Title"]];

/** Filter state lives in the URL so every view can be bookmarked, shared and saved as a search. */
export function useFilters(defaults: Record<string, string> = {}) {
  const [sp, setSp] = useSearchParams();
  const get = (k: string) => sp.get(k) ?? defaults[k] ?? "";
  const set = (patch: Record<string, string | null>) => {
    const n = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(patch)) { if (v === null || v === "") n.delete(k); else n.set(k, v); }
    if (!("offset" in patch)) n.delete("offset");
    setSp(n, { replace: true });
  };
  const all = () => { const o: Record<string, string> = { ...defaults }; sp.forEach((v, k) => { o[k] = v; }); return o; };
  return { get, set, all, sp };
}

export function FilterBar({ f, show = ["q", "platform", "type", "tags", "genre", "dev_country", "publisher", "released_within_days", "min_installs", "max_rank", "counterpart", "sort", "flags"] }: { f: ReturnType<typeof useFilters>; show?: string[] }) {
  const catalog = useApi<any>("/api/catalog");
  const pubs = useApi<any[]>("/api/publishers");
  const [q, setQ] = useState(f.get("q"));
  const has = (k: string) => show.includes(k);
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2 pt-3">
        {has("q") && (
          <form onSubmit={(e) => { e.preventDefault(); f.set({ q }); }} className="flex gap-1 max-w-full">
            <Input placeholder="Title, studio, bundle id…" value={q} onChange={(e) => setQ(e.target.value)} className="w-56 min-w-0" />
            <Button type="submit">Search</Button>
          </form>
        )}
        {has("platform") && <Select title="Store" value={f.get("platform")} onChange={(v) => f.set({ platform: v })} options={[["", "All stores"], ["ios", "App Store"], ["android", "Google Play"], ["steam", "Steam"]]} />}
        {has("type") && <Select title="Type" value={f.get("type")} onChange={(v) => f.set({ type: v })} options={[["games", "Games"], ["apps", "Non-game apps"], ["all", "Games + apps"]]} />}
        {has("tags") && (
          <>
            <Input list="scout-tags" placeholder="Tag (e.g. sorting)" defaultValue={f.get("tags")} onBlur={(e) => f.set({ tags: e.target.value.trim() })} onKeyDown={(e) => { if (e.key === "Enter") f.set({ tags: (e.target as HTMLInputElement).value.trim() }); }} className="w-40" />
            <datalist id="scout-tags">{(catalog.data?.tags || []).map((t: any) => <option key={t.slug} value={t.slug}>{t.name}</option>)}</datalist>
          </>
        )}
        {has("genre") && <Select title="Genre" value={f.get("genre")} onChange={(v) => f.set({ genre: v })} options={[["", "Any genre"], ...Array.from(new Set<string>((catalog.data?.categories || []).map((c: any) => c.genre))).slice(0, 80).map((g) => [g, g] as [string, string])]} />}
        {has("dev_country") && <Input placeholder="Studio country (US,TR…)" defaultValue={f.get("dev_country")} onBlur={(e) => f.set({ dev_country: e.target.value.trim().toUpperCase() })} className="w-44" />}
        {has("publisher") && <Select title="Publisher" value={f.get("publisher")} onChange={(v) => f.set({ publisher: v })} options={[["", "Any publisher"], ...(pubs.data || []).map((p: any) => [p.slug, p.name] as [string, string])]} />}
        {has("released_within_days") && <Select title="Released" value={f.get("released_within_days")} onChange={(v) => f.set({ released_within_days: v })} options={[["", "Any release date"], ["1", "Last 24 h"], ["3", "Last 3 days"], ["7", "Last 7 days"], ["14", "Last 14 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last year"]]} />}
        {has("min_installs") && <Select title="Min installs (Play)" value={f.get("min_installs")} onChange={(v) => f.set({ min_installs: v })} options={[["", "Any installs"], ["1000", "1K+"], ["10000", "10K+"], ["100000", "100K+"], ["1000000", "1M+"], ["10000000", "10M+"]]} />}
        {has("max_rank") && <Select title="Best chart rank" value={f.get("max_rank")} onChange={(v) => f.set({ max_rank: v })} options={[["", "Any rank"], ["10", "Top 10"], ["50", "Top 50"], ["100", "Top 100"]]} />}
        {has("counterpart") && <Select title="Stores" value={f.get("counterpart")} onChange={(v) => f.set({ counterpart: v })} options={[["", "One or both stores"], ["both", "On iOS and Android"], ["single", "One store only"]]} />}
        {has("sort") && <Select title="Sort" value={f.get("sort")} onChange={(v) => f.set({ sort: v })} options={SORTS} />}
        {has("flags") && (
          <div className="flex items-center gap-3 text-[13px] text-ink-2">
            <label className="flex items-center gap-1"><input type="checkbox" checked={f.get("charting") === "true"} onChange={(e) => f.set({ charting: e.target.checked ? "true" : null })} /> charting</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={f.get("linked_publisher") === "true"} onChange={(e) => f.set({ linked_publisher: e.target.checked ? "true" : null })} /> publisher studios</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={f.get("has_video") === "true"} onChange={(e) => f.set({ has_video: e.target.checked ? "true" : null })} /> has video</label>
          </div>
        )}
      </div>
    </Card>
  );
}

export function SaveSearch(props: { params: Record<string, string> }) {
  return STATIC ? null : <SaveSearchForm {...props} />;
}

function SaveSearchForm({ params }: { params: Record<string, string> }) {
  const [name, setName] = useState("");
  const [open, setOpen] = useState(false);
  const save = useMutation({ mutationFn: () => api("/api/saved-searches", { body: { name, params } }), onSuccess: () => { setOpen(false); setName(""); } });
  if (!open) return <Button onClick={() => setOpen(true)}>Save search</Button>;
  return (
    <form onSubmit={(e) => { e.preventDefault(); if (name) save.mutate(); }} className="flex gap-1">
      <Input autoFocus placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} className="w-40" />
      <Button type="submit" kind="primary">Save</Button>
      {save.isSuccess && <span className="text-good text-[12px]">saved</span>}
    </form>
  );
}

export function AppSearch() {
  const f = useFilters({ type: "games" });
  const limit = 50;
  const offset = Number(f.get("offset") || 0);
  const params = f.all();
  const query = new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) }).toString();
  const q = useApi<any>(`/api/apps?${query}`);
  const exportPath = `/api/apps?${new URLSearchParams(params).toString()}`;
  return (
    <Page title="App Search" subtitle="Every tracked app and game with stackable filters. Filters are in the URL: bookmark or save them." actions={<><SaveSearch params={params} /><ExportLinks path={exportPath} /></>}>
      <FilterBar f={f} />
      {!STATIC && <TrackBox />}
      <Card>
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
          <>
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
            <AppTable items={q.data.items} cols={["genre", "tags", "country", "released", "updated", "ratings", "installs", "best_rank"]} />
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          </>
        )}
      </Card>
    </Page>
  );
}

function TrackBox() {
  const [target, setTarget] = useState("");
  const [term, setTerm] = useState("");
  const track = useMutation({ mutationFn: (t: string) => api<any>("/api/track", { body: { target: t } }) });
  const search = useApi<any>(term ? `/api/store-search?q=${encodeURIComponent(term)}` : null);
  return (
    <details className="bg-surface border border-line rounded-xl px-4 py-2">
      <summary className="cursor-pointer text-[13px] text-ink-2">Not finding a game? Add it by store link or search the App Store live</summary>
      <div className="grid md:grid-cols-2 gap-4 py-3">
        <form onSubmit={(e) => { e.preventDefault(); if (target) track.mutate(target); }} className="space-y-2">
          <div className="text-[12px] text-ink-2">App Store / Google Play / Steam link, or ios:ID, android:package</div>
          <div className="flex gap-1"><Input value={target} onChange={(e) => setTarget(e.target.value)} placeholder="https://play.google.com/store/apps/details?id=…" className="flex-1" /><Button type="submit" kind="primary" disabled={track.isPending}>{track.isPending ? "Adding…" : "Track"}</Button></div>
          {track.error && <div className="text-bad text-[12px]">{String((track.error as any).message)}</div>}
          {track.data && <div className="text-[13px]">Tracked. <Link className="link" to={`/apps/${track.data.app_id}`}>Open the app →</Link></div>}
        </form>
        <form onSubmit={(e) => { e.preventDefault(); setTerm((e.currentTarget.elements.namedItem("t") as HTMLInputElement).value); }} className="space-y-2">
          <div className="text-[12px] text-ink-2">Live App Store search (Google Play search is not permitted by its robots.txt)</div>
          <div className="flex gap-1"><Input name="t" placeholder="Game name" className="flex-1" /><Button type="submit">Search</Button></div>
          {search.isLoading && <Spinner />}
          <div className="space-y-1 max-h-72 overflow-auto scrollbar-thin">
            {(search.data?.items || []).map((r: any) => (
              <div key={r.store_id} className="flex items-center gap-2">
                <Icon src={r.icon_url} size={24} /><span className="flex-1 truncate text-[13px]">{r.title} <span className="text-ink-2">· {r.developer}</span></span>
                {r.tracked_id ? <Link className="link text-[12px]" to={`/apps/${r.tracked_id}`}>open</Link> : <Button small onClick={() => track.mutate(`ios:${r.store_id}`)}>Track</Button>}
              </div>
            ))}
          </div>
        </form>
      </div>
    </details>
  );
}

// ------------------------------------------------------------------------ compare
export function Compare() {
  const [sp, setSp] = useSearchParams();
  const ids = (sp.get("ids") || "").split(",").filter(Boolean);
  const [add, setAdd] = useState("");
  const res = useApi<any>(add.length > 1 ? `/api/search?q=${encodeURIComponent(add)}` : null);
  const q = useApi<any[]>(ids.length ? `/api/compare?ids=${ids.join(",")}` : null);
  const setIds = (n: string[]) => setSp(n.length ? { ids: n.join(",") } : {}, { replace: true });
  const series = useMemo(() => {
    if (!q.data) return null;
    const days = Array.from(new Set(q.data.flatMap((a: any) => a.history.map((h: any) => h.day)))).sort() as string[];
    const mk = (field: string) => q.data!.map((a: any, i: number) => ({ name: a.title, slot: i, data: days.map((d) => { const h = a.history.find((x: any) => x.day === d); return h ? h[field] ?? null : null; }) }));
    return { days, installs: mk("installs_exact"), ratings: mk("rating_count") };
  }, [q.data]);
  return (
    <Page title="Compare" subtitle="Up to four apps side by side: store data, monetisation, tags and history.">
      <Card>
        <div className="flex flex-wrap items-center gap-2 pt-3">
          {ids.length < 4 && <div className="relative max-w-full"><Input placeholder="Add an app…" value={add} onChange={(e) => setAdd(e.target.value)} className="w-72 max-w-full" />
            {(res.data?.apps || []).length > 0 && (
              <div className="absolute z-20 mt-1 w-full bg-surface border border-line rounded-lg shadow p-1">
                {res.data.apps.map((a: any) => <button key={a.id} className="w-full text-left px-2 py-1 rounded hover:bg-surface-2 text-[13px] flex items-center gap-2" onClick={() => { setIds([...ids.filter((x) => x !== String(a.id)), String(a.id)]); setAdd(""); }}><Icon src={a.icon_url} size={20} />{a.title} <PlatformBadge p={a.platform} /></button>)}
              </div>
            )}</div>}
          {ids.length > 0 && <Button kind="ghost" onClick={() => setIds([])}>Clear</Button>}
        </div>
      </Card>
      {!ids.length ? <Empty title="Pick apps to compare" note="Search above, or use ＋ Compare on an app page." /> : q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
        <>
          <div className="grid gap-3 overflow-x-auto scrollbar-thin" style={{ gridTemplateColumns: `repeat(${q.data!.length}, minmax(14rem, 1fr))` }}>
            {q.data!.map((a: any) => (
              <Card key={a.id} title={<span className="flex items-center gap-2"><Icon src={a.icon_url} size={28} /><Link to={`/apps/${a.id}`} className="hover:text-accent line-clamp-1">{a.title}</Link></span>} actions={<Button small kind="ghost" onClick={() => setIds(ids.filter((x) => x !== String(a.id)))}>✕</Button>}>
                <KV rows={[
                  ["Store", <PlatformBadge p={a.platform} />], ["Studio", a.developer], ["Publisher", a.publisher || "–"], ["Genre", a.genre],
                  ["Released", fmtDate(a.released_at)], ["Updated", fmtDate(a.store_updated_at)], ["Version", a.version],
                  ["Rating", a.rating ? `${Number(a.rating).toFixed(2)} (${fmtInt(a.rating_count)})` : "–"],
                  ["Installs", a.installs_exact ? fmtInt(a.installs_exact) : a.installs_label || "not published"],
                  ["Price", a.is_free ? "Free" : `${a.price} ${a.currency || ""}`], ["IAP", a.has_iap ? a.iap_range || "yes" : a.has_iap === false ? "no" : "–"],
                  ["Ads", a.has_ads ? "yes" : a.has_ads === false ? "no" : "–"], ["Best rank", a.best_rank ? `#${a.best_rank}` : "–"],
                  ["Tags", <div className="flex flex-wrap gap-1">{(a.tags || []).map((t: string) => <Tag key={t} t={t} />)}</div>],
                  ["Engine", a.xray?.engine ? `${a.xray.engine} ${a.xray.engine_version || ""}${a.xray.from_counterpart ? " (Android build)" : ""}` : "no X-Ray"],
                ]} />
              </Card>
            ))}
          </div>
          {series && series.days.length > 1 && (
            <div className="grid lg:grid-cols-2 gap-4">
              <Card title="Installs (Google Play counter)"><Chart x={series.days} series={series.installs} /></Card>
              <Card title="Ratings count"><Chart x={series.days} series={series.ratings} /></Card>
            </div>
          )}
          {series && series.days.length <= 1 && <Card><Empty title="History charts appear after a second day of snapshots" /></Card>}
        </>
      )}
      <div className="text-[12px] text-ink-2">Install counts are exact Google Play counters. Apple publishes no download or revenue data, so iOS columns show ratings and chart ranks instead.</div>
    </Page>
  );
}
