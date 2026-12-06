import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Chart, pivot } from "../components/Chart";
import { AppTable, Badge, Card, Empty, ErrorBox, Icon, Input, Notice, Page, Select, Spinner, Tabs, Tag, fmtDateTime, fmtInt, tagLabel, useApi } from "../components/ui";
import { BRAND } from "../brand";

// ------------------------------------------------------------------------ Market pulse
function Bars({ rows, label, value, to }: { rows: any[]; label: string; value: string; to?: (r: any) => string }) {
  const max = Math.max(1, ...rows.map((r) => Number(r[value])));
  return (
    <div className="space-y-1.5">
      {rows.map((r) => (
        <div key={r[label]} className="grid grid-cols-[140px_1fr_48px] items-center gap-2 text-[13px]">
          <span className="truncate">{to ? <Link to={to(r)} className="hover:text-accent">{r[label] ?? "?"}</Link> : r[label] ?? "?"}</span>
          <div className="h-2.5 rounded-r-[4px] bg-[var(--s1)]" style={{ width: `${(Number(r[value]) / max) * 100}%` }} title={`${r[label]}: ${r[value]}`} />
          <span className="tabular text-right text-ink-2">{fmtInt(r[value])}</span>
        </div>
      ))}
    </div>
  );
}

export function Pulse() {
  const [days, setDays] = useState("30");
  const q = useApi<any>(`/api/pulse?days=${days}`);
  const d = q.data;
  const charts = useMemo(() => {
    if (!d) return null;
    const rel = pivot(d.releases, "day", "platform", "n", ["ios", "android", "steam"]);
    const upd = pivot(d.updates, "day", "platform", "n", ["ios", "android", "steam"]);
    const totals = new Map<string, number>();
    d.tag_trend.forEach((r: any) => totals.set(r.tag, (totals.get(r.tag) || 0) + Number(r.n)));
    const top = Array.from(totals.entries()).sort((a, b) => b[1] - a[1]).slice(0, 6).map(([t]) => t);
    const trend = pivot(d.tag_trend.filter((r: any) => top.includes(r.tag)), "week", "tag", "n", top);
    trend.series = trend.series.map((s) => ({ ...s, name: tagLabel(s.name) }));
    const thisWeek = d.current_week ? String(d.current_week).slice(0, 10) : "";
    trend.x = trend.x.map((w) => (w === thisWeek ? `${w} (so far)` : w));
    const churn = { x: d.chart_churn.map((r: any) => String(r.day).slice(0, 10)), series: [{ name: "New entries in US Top Free", data: d.chart_churn.map((r: any) => Number(r.new_entries)) }] };
    return { rel, upd, trend, churn };
  }, [d]);
  return (
    <Page title="Market Pulse" subtitle="How busy the market is: launches and updates per day, which mechanics are trending, who is launching, and how fast the charts turn over."
      actions={<Select value={days} onChange={setDays} options={[["14", "14 days"], ["30", "30 days"], ["90", "90 days"]]} />}>
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : charts && (
        <>
          {d.collection_started && <Notice>Collection started on {String(d.collection_started).slice(0, 10)}. Launches before that date only include games found later (through charts, similar-app links and studio pages), so earlier days and weeks are undercounted. Read trends from that date on.</Notice>}
          <div className="grid lg:grid-cols-2 gap-4">
            <Card title="Game launches per day">{charts.rel.x.length ? <Chart kind="bar" stack x={charts.rel.x} series={charts.rel.series} /> : <Empty title="No data yet" />}</Card>
            <Card title="Game updates per day">{charts.upd.x.length ? <Chart kind="bar" stack x={charts.upd.x} series={charts.upd.series} /> : <Empty title="No updates recorded yet" note="Update detection starts once games have been refreshed twice." />}</Card>
          </div>
          <Card title="Weekly launches by mechanic (top 6)">
            {charts.trend.x.length ? <Chart x={charts.trend.x} series={charts.trend.series} height={300} /> : <Empty title="No tagged launches yet" />}
            <div className="text-[12px] text-ink-2 mt-1">Weeks start on Monday and are labelled by that day; the current week is still filling up, so its point is low until Sunday.</div>
          </Card>
          <div className="grid lg:grid-cols-3 gap-4">
            <Card title="Top mechanics, last 14 days"><Bars rows={d.top_tags_recent.map((r: any) => ({ ...r, name: tagLabel(r.tag) }))} label="name" value="n" to={(r) => `/search?tags=${r.tag}&released_within_days=14`} /></Card>
            <Card title="Publisher launches">{d.publisher_launches.length ? <Bars rows={d.publisher_launches} label="name" value="n" to={(r) => `/publishers/${r.slug}`} /> : <Empty title="No publisher launches in this window" />}</Card>
            <Card title="Studio countries of new games"><Bars rows={d.dev_countries} label="country" value="n" to={(r) => `/new?dev_country=${r.country}&days=${days}`} /></Card>
          </div>
          <Card title="US Top Free chart churn (new entries per day)">{charts.churn.x.length ? <Chart kind="bar" x={charts.churn.x} series={charts.churn.series} height={200} /> : <Empty title="Needs two days of chart history" />}</Card>
        </>
      )}
    </Page>
  );
}

// ------------------------------------------------------------------------ Opportunity engine
const KINDS: [string, string, string][] = [
  ["tag_combo", "Hot combos", "Mechanic pairs that show up more often among risers and top-50 games than in the whole catalogue (lift)."],
  ["niche_gap", "Niche gaps", "Mechanics with high median Google Play installs but few recent launches."],
  ["tag_momentum", "Momentum", "Mechanics launching faster in the last 14 days than their 8-week baseline."],
  ["rising_app", "Rising games", "Games climbing the US charts or gaining installs fastest."],
  ["publisher_focus", "Publisher focus", "What each publisher launched in the last 30 days."],
];

export function Opportunities() {
  const [sp, setSp] = useSearchParams();
  const kind = sp.get("kind") || "tag_combo";
  const q = useApi<any>(`/api/opportunities?kind=${kind}`);
  const info = KINDS.find((k) => k[0] === kind);
  return (
    <Page title="Opportunity Engine" subtitle="Scored market signals to decide what to build next. Every score shows the numbers it comes from."
      actions={<Link to="/ideas" className="text-[13px] px-3 py-1.5 rounded-lg bg-accent text-white">Turn signals into ideas →</Link>}>
      <Tabs tabs={KINDS.map(([k, l]) => [k, l])} value={kind} onChange={(v) => setSp({ kind: v })} />
      <div className="text-ink-2 text-[13px]">{info?.[2]}</div>
      {q.data?.note && <Notice>{q.data.note}</Notice>}
      <Card>
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : q.data.items.length === 0 ? <Empty title="No rows yet" note="The engine runs daily at 08:00 (or run it from Data Health)." /> : (
          <div className="overflow-x-auto"><table className="w-full text-[13px]">
            <thead><tr className="text-left text-ink-2 border-b border-line"><th className="py-2 font-medium w-16">Score</th><th className="font-medium">Signal</th><th className="font-medium">Evidence</th></tr></thead>
            <tbody>{q.data.items.map((o: any) => (
              <tr key={o.id} className="border-b border-line last:border-0 align-top">
                <td className="py-2 tabular font-semibold">{Number(o.score).toFixed(2)}</td>
                <td className="py-2 pr-3">
                  {kind === "rising_app" ? <Link to={`/apps/${o.key}`} className="flex items-center gap-2 hover:text-accent"><Icon src={o.evidence?.icon_url} size={28} />{o.title}</Link>
                    : kind === "tag_combo" ? <span className="flex flex-wrap items-center gap-1">{o.key.split("+").map((t: string) => <Tag key={t} t={t} />)}<Link className="link text-[12px] ml-1" to={`/search?tags=${encodeURIComponent(o.key.replace("+", ","))}&sort=rank`}>games →</Link></span>
                    : kind === "publisher_focus" ? <b>{o.title}</b>
                    : <span className="flex items-center gap-2"><Tag t={o.key} /><span className="text-ink-2">{o.title}</span></span>}
                </td>
                <td className="py-2 text-[12px] text-ink-2">
                  {Object.entries(o.evidence || {}).filter(([k]) => !["icon_url", "tags"].includes(k)).map(([k, v]) => <span key={k} className="mr-3 whitespace-nowrap">{k.replace(/_/g, " ")}: <span className="text-ink">{Array.isArray(v) ? (v as any[]).map((x) => (Array.isArray(x) ? `${tagLabel(String(x[0]))} ${x[1]}` : String(x))).join(", ") : typeof v === "number" ? fmtInt(v) : String(v)}</span></span>)}
                </td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>
      {q.data?.computed_at && <div className="text-[12px] text-ink-2">Computed {fmtDateTime(q.data.computed_at)}.</div>}
    </Page>
  );
}

// ------------------------------------------------------------------------ Tags & genres
export function Tags() {
  const q = useApi<any>("/api/catalog");
  const [filter, setFilter] = useState("");
  const [tab, setTab] = useState("mechanic");
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="Tags & Genres"><ErrorBox error={q.error} /></Page>;
  const tags = (q.data.tags as any[]).filter((t) => (tab === "all" || t.kind === tab) && (!filter || t.name.toLowerCase().includes(filter.toLowerCase()) || t.slug.includes(filter.toLowerCase())));
  return (
    <Page title="Tags & Genres" subtitle={`${BRAND}'s gameplay tags (rules + AI + your edits), store genres and Google Play store tags, with game counts.`}>
      <Tabs tabs={[["mechanic", "Mechanics"], ["theme", "Themes"], ["business", "Business"], ["genres", "Store genres"], ["store", "Play store tags"]]} value={tab} onChange={setTab} />
      {["mechanic", "theme", "business"].includes(tab) && (
        <Card actions={<Input placeholder="Filter tags" value={filter} onChange={(e) => setFilter(e.target.value)} />}>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-2 pt-3">
            {tags.map((t) => (
              <Link key={t.slug} to={`/search?tags=${t.slug}`} className="border border-line rounded-lg px-3 py-2 hover:border-accent/50 flex items-center justify-between">
                <span>{t.name}</span><span className="text-[12px] text-ink-2 tabular">{fmtInt(t.games)} · <span className={t.launches_30d ? "text-ink" : ""}>{t.launches_30d} new</span></span>
              </Link>
            ))}
          </div>
        </Card>
      )}
      {tab === "genres" && (
        <Card><div className="overflow-x-auto"><table className="w-full text-[13px]"><tbody>{(q.data.categories as any[]).map((c) => (
          <tr key={`${c.platform}${c.genre}`} className="border-b border-line last:border-0"><td className="py-1.5"><Badge>{c.platform}</Badge></td><td><Link className="hover:text-accent" to={`/search?platform=${c.platform}&genre=${encodeURIComponent(c.genre)}`}>{c.genre}</Link></td><td className="text-right tabular">{fmtInt(c.n)}</td></tr>
        ))}</tbody></table></div></Card>
      )}
      {tab === "store" && (
        <Card><div className="flex flex-wrap gap-2 pt-3">{(q.data.store_tags as any[]).map((t) => <Link key={t.tag} to={`/search?store_tags=${encodeURIComponent(t.tag)}`} className="rounded-md bg-surface-2 px-2 py-1 text-[12px] hover:text-accent">{t.tag} <span className="text-ink-2">{t.n}</span></Link>)}</div></Card>
      )}
    </Page>
  );
}

// ------------------------------------------------------------------------ Steam
const STEAM_TABS: [string, string][] = [["steam_weekly_top_sellers", "Top sellers (week)"], ["steam_top_sellers", "Top sellers (now)"], ["steam_new_releases", "New releases"], ["steam_most_played", "Most played"], ["steam_top_2weeks_players", "Top players (2 weeks)"], ["steam_coming_soon", "Coming soon"], ["steam_specials", "Specials"], ["by_owners", "Biggest by players"]];

const STEAM_NOTES: Record<string, string> = {
  steam_weekly_top_sellers: "Steam's weekly top sellers by revenue (its Charts page), games only: hardware such as the Steam Deck and DLC are left out, so ranks count games.",
  steam_top_sellers: "The ten current top sellers on the Steam front page, games only.",
};

export function Steam() {
  const [tab, setTab] = useState("steam_weekly_top_sellers");
  const q = useApi<any>("/api/steam");
  const list = q.data?.[tab];
  return (
    <Page title="Steam" subtitle="Steam store lists and player counts (SteamSpy owner ranges are estimates, labelled as such).">
      <Tabs tabs={STEAM_TABS} value={tab} onChange={setTab} />
      {STEAM_NOTES[tab] && <div className="text-[12px] text-ink-2">{STEAM_NOTES[tab]}</div>}
      <Card>
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : tab === "by_owners" ? (
          <div className="overflow-x-auto"><table className="w-full text-[13px]">
            <thead><tr className="text-left text-ink-2 border-b border-line"><th className="py-2 font-medium">Game</th><th className="font-medium">Current players</th><th className="font-medium">Owners (SteamSpy est.)</th></tr></thead>
            <tbody>{(list || []).map((r: any) => <tr key={r.id} className="border-b border-line last:border-0"><td className="py-2"><Link to={`/apps/${r.id}`} className="flex items-center gap-2 hover:text-accent"><Icon src={r.icon_url} size={28} />{r.title}</Link></td><td className="tabular">{fmtInt(r.ccu)}</td><td className="tabular">{r.installs_label || (r.owners_high ? `≤ ${fmtInt(r.owners_high)}` : "–")}</td></tr>)}</tbody>
          </table></div>
        ) : <AppTable items={list?.items || []} lead={["rank", "delta"]} cols={["genre", "released", "installs"]} empty={<Empty title="Not captured yet" note="steam_daily runs at 09:00." />} />}
      </Card>
    </Page>
  );
}
