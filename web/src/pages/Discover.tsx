import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Chart, pivot } from "../components/Chart";
import { STATIC } from "../brand";
import { AppTable, AppTitle, Badge, Card, Empty, ErrorBox, ExportLinks, Icon, Markdown, Notice, Page, Pager, Select, Spinner, Tabs, Tag, ago, fmtDate, fmtDateTime, fmtInt, useApi } from "../components/ui";
import { FilterBar, SaveSearch, useFilters } from "./Search";

// ------------------------------------------------------------------------ Daily Radar
// A day's AI digest is written by the 19:30 radar run of the NEXT day, once the day's releases are complete.
function NoDigest({ day, days, onPick }: { day: string; days: any[]; onPick: (day: string) => void }) {
  const newest = days.find((d) => d.has_digest)?.day;
  const newestDay = newest ? String(newest).slice(0, 10) : "";
  const later = newestDay && newestDay < day;
  return (
    <div className="text-ink-2 text-[13px] space-y-1">
      <div>{later || !newestDay
        ? "No AI digest yet: a day's digest is written once the day is over, by the 19:30 radar run of the next day."
        : "No AI digest for this day (the Claude CLI was not available when it was due)."}</div>
      {newestDay && newestDay !== day && <button type="button" className="link" onClick={() => onPick(newestDay)}>Read the latest digest · {fmtDate(newestDay)}</button>}
    </div>
  );
}

export function Radar() {
  const [sp, setSp] = useSearchParams();
  const day = sp.get("day") || "";
  const q = useApi<any>(`/api/radar${day ? `?day=${day}` : ""}`);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="Daily Radar"><ErrorBox error={q.error} /></Page>;
  const r = q.data.radar;
  const all = r?.stats?.all || [];
  return (
    <Page title="Daily Radar" subtitle="Every mobile game (App Store, Google Play) released that day, scored for 'worth a look': publisher studios, rare mechanic pairs, early traction, both stores. Steam launches are under New Releases and Steam."
      actions={<Select value={day || (r?.day ?? "")} onChange={(v) => setSp(v ? { day: v } : {})} options={(q.data.days || []).map((d: any) => [String(d.day).slice(0, 10), `${String(d.day).slice(0, 10)} · ${d.total ?? 0} games`] as [string, string])} />}>
      {!r ? <Card><Empty title="No radar yet" note="The radar is built at 07:30 and 19:30 from the day's releases." /></Card> : (
        <>
          <div className="grid lg:grid-cols-3 gap-4">
            <Card title="Digest" className="lg:col-span-1">
              {r.summary ? <div className="text-[13px]"><Markdown text={r.summary} /></div> : <NoDigest day={String(r.day).slice(0, 10)} days={q.data.days || []} onPick={(v) => setSp({ day: v })} />}
              <div className="grid grid-cols-3 gap-2 mt-3 text-center">
                <div><div className="text-[20px] font-semibold">{fmtInt(r.stats?.total)}</div><div className="text-[11px] text-ink-2">games</div></div>
                <div><div className="text-[20px] font-semibold">{fmtInt(r.stats?.ios)}</div><div className="text-[11px] text-ink-2">iOS</div></div>
                <div><div className="text-[20px] font-semibold">{fmtInt(r.stats?.android)}</div><div className="text-[11px] text-ink-2">Android</div></div>
              </div>
            </Card>
            <Card title="Worth a look" className="lg:col-span-2">
              <div className="grid md:grid-cols-3 gap-3">
                {(r.picks || []).map((p: any) => (
                  <div key={p.app_id} className="border border-line rounded-lg p-3 space-y-2">
                    <AppTitle r={{ ...p, id: p.app_id }} size={40} />
                    <div className="flex flex-wrap gap-1">{(p.tags || []).slice(0, 5).map((t: string) => <Tag key={t} t={t} />)}</div>
                    <ul className="text-[12px] text-ink-2 list-disc ml-4">{(p.reasons || []).map((x: string) => <li key={x}>{x}</li>)}</ul>
                  </div>
                ))}
              </div>
            </Card>
          </div>
          <Card title={`All new games · ${fmtDate(r.day)}`} actions={<span className="text-[12px] text-ink-2">generated {ago(r.generated_at)}</span>}>
            {all.length === 0 ? <Empty title="No games released this day yet" /> : (
              <div className="divide-y divide-line">
                {all.map((p: any) => (
                  <div key={p.app_id} className="py-2 flex flex-wrap items-center gap-3">
                    <div className="w-80 min-w-0"><AppTitle r={{ ...p, id: p.app_id }} /></div>
                    <div className="flex flex-wrap gap-1 flex-1">{(p.tags || []).slice(0, 5).map((t: string) => <Tag key={t} t={t} />)}</div>
                    <div className="text-[12px] text-ink-2 w-72">{(p.reasons || []).join(" · ")}</div>
                    <Badge tone={p.score >= 3 ? "accent" : "neutral"}>score {p.score}</Badge>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </>
      )}
    </Page>
  );
}

// ------------------------------------------------------------------------ New releases
export function NewReleases() {
  const f = useFilters({ days: "7" });
  const limit = 60;
  const offset = Number(f.get("offset") || 0);
  const params = f.all();
  const query = new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) }).toString();
  const q = useApi<any>(`/api/feeds/new?${query}`);
  const byDay = useMemo(() => (q.data ? pivot(q.data.by_day, "day", "platform", "n", ["ios", "android", "steam"]) : null), [q.data]);
  const upcoming = f.get("days") === "upcoming";
  const { days: _days, ...saved } = params;
  return (
    <Page title={upcoming ? "Upcoming games" : "New Releases"}
      subtitle={upcoming
        ? "Announced games with a future release date: App Store pre-orders and Steam 'coming soon' pages. Not counted as releases until the day comes."
        : "Games as they launch on the App Store (all storefronts), Google Play and Steam."}
      actions={<><Select value={f.get("days")} onChange={(v) => f.set({ days: v })} options={[["1", "24 hours"], ["3", "3 days"], ["7", "7 days"], ["14", "14 days"], ["30", "30 days"], ["90", "90 days"], ["upcoming", "Upcoming (pre-orders)"]]} /><SaveSearch params={upcoming ? { ...saved, upcoming: "true" } : { ...saved, released_within_days: f.get("days") }} /><ExportLinks path={`/api/feeds/new?${new URLSearchParams(params)}`} /></>}>
      <FilterBar f={f} show={["q", "platform", "tags", "genre", "dev_country", "publisher", "min_installs", "counterpart", "sort", "flags"]} />
      {!upcoming && q.data?.upcoming_total > 0 && (
        <div className="text-[12px] text-ink-2">
          {fmtInt(q.data.upcoming_total)} announced games with a future release date are left out here.{" "}
          <button type="button" className="link" onClick={() => f.set({ days: "upcoming" })}>Show upcoming games</button>
        </div>
      )}
      {byDay && byDay.x.length > 0 && <Card title={upcoming ? "Upcoming releases per day" : "Releases per day"}><Chart kind="bar" stack x={byDay.x} series={byDay.series} height={200} /></Card>}
      <Card>
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
          <>
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
            <AppTable items={q.data.items} cols={["genre", "tags", "country", "released", "ratings", "installs", "best_rank"]} />
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          </>
        )}
      </Card>
    </Page>
  );
}

// ------------------------------------------------------------------------ Updates + change feed
const EVENT_TABS: [string, string][] = [
  ["version_update", "Version updates"], ["title_change", "Renames"], ["icon_change", "Icon changes"], ["screenshots_change", "Screenshot changes"],
  ["price_change,monetization_change", "Price / monetisation"], ["installs_milestone", "Install milestones"], ["removed,relisted", "Removed / back"],
];

function EventDetail({ e }: { e: any }) {
  const o = e.old || {}, n = e.new || {};
  switch (e.kind) {
    case "version_update": return (
      <div>
        {o.version && <span className="text-ink-2">{o.version} → </span>}<b>{n.version}</b>
        {n.first_seen && <span className="ml-2 text-[11px] text-ink-2" title="Version and date as published by the store when we first saw this game; the earlier version is unknown">store-reported</span>}
        {n.notes && <div className="text-ink-2 text-[12px] line-clamp-2 max-w-2xl">{n.notes}</div>}
      </div>
    );
    case "title_change": return <div><span className="text-ink-2 line-through">{o.title}</span> → <b>{n.title}</b></div>;
    case "icon_change": return <div className="flex items-center gap-2"><Icon src={o.icon_url} size={28} /> → <Icon src={n.icon_url} size={28} /></div>;
    case "screenshots_change": return <div className="text-ink-2">{(o.count ?? "?")} → {(n.count ?? "?")} screenshots</div>;
    case "price_change": return <div>{o.price ?? "?"} → <b>{n.price}</b></div>;
    case "monetization_change": return <div className="text-[12px]">{Object.keys(n).map((k) => <span key={k} className="mr-2">{k}: {String(o[k])} → <b>{String(n[k])}</b></span>)}</div>;
    case "installs_milestone": return <div><b>{n.label}</b> <span className="text-ink-2">(was {fmtInt(o.installs)})</span></div>;
    default: return <div className="text-ink-2 text-[12px]">{JSON.stringify(n).slice(0, 160)}</div>;
  }
}

export function Updates() {
  const f = useFilters({ kinds: "version_update", type: "games" });
  const limit = 80;
  const offset = Number(f.get("offset") || 0);
  const params = f.all();
  const query = new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) }).toString();
  const q = useApi<any>(`/api/feeds/events?${query}`);
  return (
    <Page title="Updates" subtitle="Change log across tracked games: new versions with notes (store-reported for the last 30 days, then every change we detect), renames, icon and screenshot swaps, price and monetisation changes."
      actions={<ExportLinks path={`/api/feeds/events?${new URLSearchParams(params)}`} />}>
      <Tabs tabs={EVENT_TABS} value={f.get("kinds")} onChange={(v) => f.set({ kinds: v })} />
      <FilterBar f={f} show={["q", "platform", "tags", "publisher", "min_installs", "max_rank", "flags"]} />
      <Card>
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : q.data.items.length === 0 ? <Empty title="No changes match" note="Version updates include store-reported releases of the last 30 days; renames, icon, screenshot and price changes are detected when a refreshed store record differs from the stored one (every 30–60 min for charting games, daily for the rest)." /> : (
          <>
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
            <div className="divide-y divide-line">
              {q.data.items.map((e: any) => (
                <div key={e.event_id} className="py-2 grid md:grid-cols-[320px_1fr_140px] gap-3 items-center">
                  <AppTitle r={e} />
                  <EventDetail e={e} />
                  <div className="text-[12px] text-ink-2 text-right">{fmtDateTime(e.occurred_at)}</div>
                </div>
              ))}
            </div>
            <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          </>
        )}
      </Card>
    </Page>
  );
}

// ------------------------------------------------------------------------ Top charts
export function Charts() {
  const [sp, setSp] = useSearchParams();
  const platform = sp.get("platform") || "ios", country = sp.get("country") || "us";
  const chart = sp.get("chart") || (platform === "steam" ? "steam_top_sellers" : "top_free");
  const category = sp.get("category") || (platform === "steam" ? "games" : "6014");
  const at = sp.get("at") || "";
  const set = (patch: Record<string, string>) => { const n = new URLSearchParams(sp); Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); setSp(n, { replace: true }); };
  const opts = useApi<any>("/api/charts/options");
  const path = `/api/charts?platform=${platform}&country=${country}&chart=${chart}&category=${category}${at ? `&at=${encodeURIComponent(at)}` : ""}`;
  const q = useApi<any>(path);
  const runs = (opts.data?.runs || []).filter((r: any) => r.platform === platform);
  const countries = Array.from(new Set<string>(runs.map((r: any) => r.country))).sort();
  const charts = Array.from(new Set<string>(runs.filter((r: any) => r.country === country).map((r: any) => r.chart)));
  const cats = Array.from(new Set<string>(runs.filter((r: any) => r.country === country && r.chart === chart).map((r: any) => r.category)));
  const genres = opts.data?.apple_genres || {};
  const label = (c: string) => ({ top_free: "Top Free", top_paid: "Top Paid", top_grossing: "Top Grossing", new_free: "New Free", new_paid: "New Paid" } as any)[c] || c.replace(/^steam_/, "").replace(/_/g, " ");
  return (
    <Page title="Top Charts" subtitle="Store charts captured hourly (US) and daily (other markets), with rank change versus a day earlier."
      actions={<ExportLinks path={path} />}>
      <Card>
        <div className="flex flex-wrap items-center gap-2 pt-3">
          <Select value={platform} onChange={(v) => setSp({ platform: v })} options={[["ios", "App Store"], ["steam", "Steam"], ["android", "Google Play"]]} />
          {platform !== "android" && <>
            <Select value={country} onChange={(v) => set({ country: v })} options={(countries.length ? countries : [country]).map((c) => [c, c.toUpperCase()] as [string, string])} />
            <Select value={chart} onChange={(v) => set({ chart: v })} options={(charts.length ? charts : [chart]).map((c) => [c, label(c)] as [string, string])} />
            {platform === "ios" && <Select value={category} onChange={(v) => set({ category: v })} options={(cats.length ? cats : [category]).map((c) => [c, genres[c] || c] as [string, string])} />}
            {!STATIC && <input type="datetime-local" value={at} onChange={(e) => set({ at: e.target.value })} className="bg-surface border border-line rounded-lg px-2 py-1 text-[13px]" title="Show the chart as it was at this time" />}
          </>}
        </div>
      </Card>
      {platform === "android" ? (
        <Card><Empty title="Google Play top charts are not available" note="Google exposes Play charts only through an internal endpoint that its robots.txt disallows, so this app does not read them. Use Movers → Android install gains: exact daily install-counter growth for every tracked game.">
          <Link to="/movers?tab=installs" className="link">Open Android install gains →</Link></Empty></Card>
      ) : (
        <Card title={q.data?.run ? `${label(chart)} · ${country.toUpperCase()}${platform === "ios" ? ` · ${genres[category] || category}` : ""}` : undefined}
          actions={q.data?.run && <span className="text-[12px] text-ink-2">captured {fmtDateTime(q.data.run.captured_at)}{q.data.previous_at ? ` · compared with ${fmtDateTime(q.data.previous_at)}` : " · no earlier run to compare yet"}</span>}>
          {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : <AppTable items={q.data.items} lead={["rank", "delta"]} cols={["genre", "tags", "released", "updated", "ratings", "installs"]}
            empty={<Empty title="This chart has not been captured yet" note="Charts are collected by the apple_charts jobs; see Data Health." />} />}
        </Card>
      )}
    </Page>
  );
}

// ------------------------------------------------------------------------ Movers
function MoverList({ title, rows, kind }: { title: string; rows: any[]; kind: "up" | "down" | "new" | "out" }) {
  return (
    <Card title={title}>
      {rows.length === 0 ? <div className="text-ink-2 text-[13px] py-3">None.</div> : (
        <div className="space-y-2">
          {rows.map((r: any) => (
            <div key={r.id} className="flex items-center justify-between gap-2">
              <AppTitle r={r} size={28} />
              <div className="text-right text-[12px] whitespace-nowrap tabular">
                {kind === "up" && <span className="text-good">▲ {r.delta}</span>}
                {kind === "down" && <span className="text-bad">▼ {Math.abs(r.delta)}</span>}
                {kind === "new" && <Badge tone="accent">new</Badge>}
                {kind === "out" && <span className="text-ink-2">was #{r.prev_rank}</span>}
                {r.rank && <div className="text-ink-2">#{r.prev_rank ?? "–"} → #{r.rank}</div>}
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

export function Movers() {
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") || "charts";
  const country = sp.get("country") || "us", chart = sp.get("chart") || "top_free", category = sp.get("category") || "6014", days = sp.get("days") || "1";
  const set = (patch: Record<string, string>) => { const n = new URLSearchParams(sp); Object.entries(patch).forEach(([k, v]) => n.set(k, v)); setSp(n, { replace: true }); };
  // "6h" compares hourly captures (US game charts); plain numbers are days.
  const window = days.endsWith("h") ? `hours=${parseInt(days, 10)}` : `days=${days}`;
  const q = useApi<any>(tab === "charts" ? `/api/charts/movers?country=${country}&chart=${chart}&category=${category}&${window}` : null);
  const inst = useApi<any>(tab === "installs" ? `/api/charts/installs?days=${days === "1" ? 7 : days}` : null);
  const opts = useApi<any>("/api/charts/options");
  const genres = opts.data?.apple_genres || {};
  return (
    <Page title="Movers" subtitle="Who is climbing: App Store chart climbers and fallers, and Google Play games with the biggest exact install gains.">
      <Tabs tabs={[["charts", "App Store chart movers"], ["installs", "Android install gains"]]} value={tab} onChange={(v) => set({ tab: v })} />
      {tab === "charts" ? (
        <>
          <Card>
            <div className="flex flex-wrap gap-2 pt-3">
              <Select value={country} onChange={(v) => set({ country: v })} options={["us", "gb", "de", "fr", "jp", "kr", "cn", "br", "ca", "au"].map((c) => [c, c.toUpperCase()] as [string, string])} />
              <Select value={chart} onChange={(v) => set({ chart: v })} options={[["top_free", "Top Free"], ["top_grossing", "Top Grossing"], ["top_paid", "Top Paid"]]} />
              <Select value={category} onChange={(v) => set({ category: v })} options={Object.entries(genres).map(([k, v]) => [k, String(v)] as [string, string])} />
              <Select value={days} onChange={(v) => set({ days: v })} options={[["6h", "vs 6 hours ago"], ["1", "vs 1 day ago"], ["3", "vs 3 days ago"], ["7", "vs 7 days ago"]]} />
            </div>
          </Card>
          {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : q.data.note ? <Card><Empty title="Not enough history yet" note={q.data.note} /></Card> : (
            <>
            <div className="text-[12px] text-ink-2">Capture of {fmtDateTime(q.data.captured_at)} compared with {fmtDateTime(q.data.compared_to)}.</div>
            {q.data.partial && (
              <Notice tone="warn">
                Not {q.data.partial.window} of history yet, so this compares with the oldest capture ({ago(q.data.compared_to)}).
                The full {q.data.partial.window} comparison is available from {fmtDateTime(q.data.partial.full_from)}.
              </Notice>
            )}
            <div className="grid md:grid-cols-2 xl:grid-cols-4 gap-4">
              <MoverList title="Climbers" rows={q.data.climbers} kind="up" />
              <MoverList title="Fallers" rows={q.data.fallers} kind="down" />
              <MoverList title="New entries" rows={q.data.new} kind="new" />
              <MoverList title="Dropped out" rows={q.data.dropped} kind="out" />
            </div>
            </>
          )}
        </>
      ) : (
        <Card title="Biggest exact install gains (Google Play)" actions={<><Select value={days === "1" ? "7" : days} onChange={(v) => set({ days: v })} options={[["3", "3 days"], ["7", "7 days"], ["14", "14 days"], ["30", "30 days"]]} /><ExportLinks path={`/api/charts/installs?days=${days === "1" ? 7 : days}`} /></>}>
          {inst.isLoading ? <Spinner /> : inst.error ? <ErrorBox error={inst.error} /> : <AppTable items={inst.data.items} cols={["gain", "installs", "genre", "tags", "released"]}
            empty={<Empty title="Needs at least two days of install snapshots" note="Google Play shows an exact install counter on each store page. This app stores it daily; gains appear from the second day." />} />}
        </Card>
      )}
    </Page>
  );
}

// ------------------------------------------------------------------------ Showcase
export function Showcase() {
  const f = useFilters({ type: "games", charting: "true" });
  const limit = 36;
  const offset = Number(f.get("offset") || 0);
  const params = f.all();
  const q = useApi<any>(`/api/showcase?${new URLSearchParams({ ...params, limit: String(limit), offset: String(offset) })}`);
  const [zoom, setZoom] = useState<string | null>(null);
  return (
    <Page title="Showcase" subtitle="Visual browse: store screenshots of charting and new games, plus ideas you pinned from the Idea Lab.">
      <FilterBar f={f} show={["q", "platform", "tags", "genre", "publisher", "released_within_days", "sort", "flags"]} />
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
        <>
          {q.data.ideas?.length > 0 && (
            <Card title="Pinned ideas">
              <div className="grid md:grid-cols-3 gap-3">{q.data.ideas.map((i: any) => <Link key={i.id} to={`/ideas/${i.id}`} className="border border-line rounded-lg p-3 hover:border-accent/50"><div className="font-medium">{i.title}</div><div className="text-[12px] text-ink-2 line-clamp-3 mt-1">{i.pitch}</div></Link>)}</div>
            </Card>
          )}
          <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
          <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-4">
            {q.data.items.map((a: any) => (
              <div key={a.id} className="bg-surface border border-line rounded-xl p-3 space-y-2 min-w-0">
                <div className="flex items-center justify-between gap-2"><AppTitle r={a} />{a.best_rank && <Badge tone="accent">#{a.best_rank}</Badge>}</div>
                <div className="flex gap-1.5 overflow-x-auto scrollbar-thin pb-1">
                  {(a.screenshots || []).map((s: string) => <img key={s} src={s} alt="" loading="lazy" referrerPolicy="no-referrer" onClick={() => setZoom(s)} className="h-44 rounded-md border border-line cursor-zoom-in" />)}
                  {!(a.screenshots || []).length && <div className="text-ink-2 text-[12px] py-8">{STATIC ? "Screenshots are on the game's page." : "No screenshots stored."}</div>}
                </div>
                <div className="flex flex-wrap gap-1">{(a.tags || []).slice(0, 5).map((t: string) => <Tag key={t} t={t} />)}</div>
              </div>
            ))}
          </div>
          <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />
        </>
      )}
      {zoom && <div className="fixed inset-0 z-50 bg-black/70 grid place-items-center p-6" onClick={() => setZoom(null)}><img src={zoom} alt="" referrerPolicy="no-referrer" className="max-h-full max-w-full rounded-lg" /></div>}
      <Notice>Screenshots load straight from the stores' image servers (nothing is copied). They are for reference only.</Notice>
    </Page>
  );
}
