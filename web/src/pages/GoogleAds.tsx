// The Google side of the Ad Library: companies with ads about games, and one company with everything Google's files tell.
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Bars, LibraryTabs, countryName } from "../components/Ads";
import { Chart } from "../components/Chart";
import { FORMAT, GoogleAdRows, NewAds, PLACE, advertiserUrl, times, viewsUntil } from "../components/GoogleAds";
import { Button, Card, Delta, Empty, ErrorBox, Icon, Input, KV, Page, Pager, PlatformBadge, Select, Spinner, Stat, fmtCompact, fmtDate, fmtInt, useApi } from "../components/ui";
import { useFilters } from "./Search";

const SORTS: [string, string][] = [["running", "Most running ads"], ["new", "Most new ads"], ["growth", "Growing fastest"], ["play", "Most shown in Google Play"], ["started", "Newest advertisers"]];
const FIRST: [string, string][] = [["", "Any first ad"], ["30", "First ad in the last 30 days"], ["90", "First ad in the last 90 days"], ["180", "First ad in the last 180 days"]];
// The countries of Google's files: the European Economic Area and Turkey.
const COUNTRIES = "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK TR".split(" ")
  .map((c) => [c, countryName(c)] as [string, string]).sort((a, b) => a[1].localeCompare(b[1]));

const formats = (f: Record<string, number>) => Object.entries(f).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${fmtInt(n)} ${k}`).join(" · ");

export function GoogleCompanies() {
  const f = useFilters({});
  const limit = 50;
  const offset = Number(f.get("offset") || 0);
  const q = useApi<any>(`/api/google-ads?${new URLSearchParams({ ...f.all(), limit: String(limit), offset: String(offset) })}`);
  const [text, setText] = useState(f.get("q"));
  const about = q.data?.about;
  const pager = q.data && <Pager total={q.data.total} limit={limit} offset={offset} onChange={(o) => f.set({ offset: String(o) })} />;
  return (
    <Page title="Ad Library" subtitle="Who advertises games on Google: in Google Play, on YouTube, in Search and inside other apps. Read from Google's public files, which list every ad of the last 12 months in the EU and Turkey.">
      <LibraryTabs value="/ads/google" />
      <Card>
        <div className="flex flex-wrap items-center gap-2 pt-3">
          <form onSubmit={(e) => { e.preventDefault(); f.set({ q: text.trim() }); }} className="flex gap-1 max-w-full"><Input placeholder="Company, studio or game" value={text} onChange={(e) => setText(e.target.value)} className="w-60 min-w-0" /><Button type="submit">Search</Button></form>
          <Select title="Sort" value={f.get("sort") || "running"} onChange={(v) => f.set({ sort: v === "running" ? null : v })} options={SORTS} />
          <Select title="First ad of the company" value={f.get("days")} onChange={(v) => f.set({ days: v })} options={FIRST} />
          <Select title="Ads run in" value={f.get("country")} onChange={(v) => f.set({ country: v })} options={[["", "All countries"], ...COUNTRIES]} />
          <label className="flex items-center gap-1 text-[13px] text-ink-2"><input type="checkbox" checked={f.get("linked") === "true"} onChange={(e) => f.set({ linked: e.target.checked ? "true" : null })} /> only studios in HitSeer</label>
        </div>
      </Card>
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : !about ? (
        <Card><Empty title="Google's files have not been read yet" note="That happens once a week, by a workflow of the cloud version." /></Card>
      ) : (
        <>
          <div className="text-[12px] text-ink-2">Google's files of {fmtDate(about.day)}: {fmtCompact(about.ads)} ads, {fmtCompact(about.game_ads)} of them about games and hobbies. Read once a week. Google names the company behind an ad, not the game, and publishes how often an ad was shown 90 days later: these numbers run until {viewsUntil(about.day)}.</div>
          <Card>
            {q.data.items.length === 0 ? <Empty title="No companies match" note="A studio without ads here may advertise under another company name, or not on Google." /> : (
              <>
                {pager}
                <div className="overflow-x-auto scrollbar-thin"><table className="w-full text-[13px]">
                  <thead><tr className="text-left text-ink-2 border-b border-line">
                    {["Company", "Games", "Running ads", "New in 30 days", "Running formats", "Times shown", "In Google Play", "Countries", "First ad"].map((h) => <th key={h} className="py-2 pr-4 font-medium whitespace-nowrap">{h}</th>)}
                  </tr></thead>
                  <tbody>{q.data.items.map((c: any) => (
                    <tr key={c.id} className="border-b border-line last:border-0 hover:bg-surface-2/60">
                      <td className="py-2 pr-4 min-w-48 max-w-72"><Link to={`/ads/google/${c.id}`} className="font-medium hover:text-accent line-clamp-2 [overflow-wrap:anywhere]">{c.name}</Link><div className="text-[12px] text-ink-2">{c.country ? countryName(c.country) : "–"}</div></td>
                      <td className="pr-4">{c.games.length > 0
                        ? <div className="flex gap-1 w-max">{c.games.map((a: any) => <Link key={a.id} to={`/apps/${a.id}`} title={a.title} className="shrink-0"><Icon src={a.icon_url} size={28} /></Link>)}</div>
                        : <span className="text-ink-2" title="No studio of this name in HitSeer">–</span>}</td>
                      <td className="pr-4 tabular font-semibold">{fmtInt(c.running)}</td>
                      <td className="pr-4 tabular whitespace-nowrap"><NewAds c={c} /></td>
                      <td className="pr-4 text-ink-2 min-w-32">{c.running ? formats(c.formats) : "–"}</td>
                      <td className="pr-4 tabular whitespace-nowrap">{times(c.views_min, c.views_max)}</td>
                      <td className="pr-4 tabular whitespace-nowrap">{c.play_views ? times(c.play_views, null) : "–"}</td>
                      <td className="pr-4 tabular" title={c.countries.map(countryName).join(", ")}>{c.countries.length || "–"}</td>
                      <td className="tabular whitespace-nowrap">{fmtDate(c.first_day)}</td>
                    </tr>
                  ))}</tbody>
                </table></div>
                {pager}
              </>
            )}
          </Card>
        </>
      )}
    </Page>
  );
}

export function GoogleCompany() {
  const { id } = useParams();
  const q = useApi<any>(`/api/google-ads/${id}`);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="Company"><ErrorBox error={q.error} /></Page>;
  const c = q.data;
  const named = (values: Record<string, number>, names: Record<string, string>) => Object.fromEntries(Object.entries(values).map(([k, v]) => [names[k] || k, v]));
  const weeks = Object.entries<number>(c.history).sort();
  return (
    <Page title={c.name} subtitle={<>Ads about games on Google, shown in the EU and Turkey. Data of {fmtDate(c.day)}.</>}
      actions={<a href={advertiserUrl(c.id)} target="_blank" rel="noreferrer noopener" className="text-[13px] px-3 py-1.5 rounded-lg border border-line hover:bg-surface-2">All its ads at Google ↗</a>}>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Running ads" value={fmtInt(c.running)} sub="shown in the last 7 days" />
        <Stat label="New in 30 days" value={fmtInt(c.new)} sub={<>{c.new !== c.new_before && <><Delta v={c.new - c.new_before} />, </>}{fmtInt(c.new_before)} in the 30 days before</>} />
        <Stat label="Ads in 12 months" value={fmtInt(c.ads)} sub={`first one ${fmtDate(c.first_day)}`} />
        <Stat label="Times shown" value={times(c.views_min, c.views_max)} sub={c.views_max === 0 ? "Google publishes views 90 days later" : `until ${viewsUntil(c.day)}`} />
      </div>
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Ads by the month they started in" className="lg:col-span-2">
          {Object.keys(c.months).length > 0 ? <Chart kind="bar" x={Object.keys(c.months)} series={[{ name: "Ads started", data: Object.values<number>(c.months) }]} height={220} /> : <div className="text-[13px] text-ink-2">All its ads started more than 12 months ago.</div>}
        </Card>
        <Card title="Company">
          <KV rows={[
            ["Legal name", c.legal_name], ["Country", c.country && countryName(c.country)], ["Last ad shown", fmtDate(c.last_day)],
            ["Studios", c.studios.length > 0 ? c.studios.map((d: any) => <Link key={d.id} to={`/studios/${d.id}`} className="flex flex-wrap items-center gap-1.5 hover:text-accent"><span className="link">{d.name}</span><PlatformBadge p={d.platform} /></Link>) : "no studio of this name in HitSeer"],
            ["Accounts", c.accounts.length > 1 ? c.accounts.map((a: any) => <a key={a.id} className="link block" href={advertiserUrl(a.id)} target="_blank" rel="noreferrer noopener">{a.name || a.id}: {fmtInt(a.running)} running ↗</a>) : null],
          ]} />
          {c.games.length > 0 && (
            <div className="mt-3 space-y-1.5">
              <div className="text-[12px] text-ink-2">Its biggest games</div>
              {c.games.map((a: any) => <Link key={a.id} to={`/apps/${a.id}`} className="flex items-center gap-2 text-[13px] hover:text-accent min-w-0"><Icon src={a.icon_url} size={24} rounded="rounded-md" /><span className="truncate">{a.title}</span></Link>)}
            </div>
          )}
        </Card>
      </div>
      <div className="grid md:grid-cols-3 gap-4">
        <Card title="Running ads by country">{c.running > 0 ? <Bars values={c.countries} label={countryName} more="countries" /> : <div className="text-[13px] text-ink-2">No ad ran in the last 7 days.</div>}</Card>
        <Card title={c.running > 0 ? "Running ads by format" : "Ads by format"}><Bars values={named(c.formats, FORMAT)} /></Card>
        <Card title="Where they were shown">
          {Object.keys(c.shown_on).length > 0 && <Bars values={named(c.shown_on, PLACE)} />}
          <div className="text-[12px] text-ink-2 mt-2">At least so many times until {viewsUntil(c.day)}. Google gives no numbers for other places, such as ads inside other apps.</div>
        </Card>
      </div>
      {weeks.length > 2 && <Card title="Running ads at each weekly read"><Chart x={weeks.map(([d]) => d)} series={[{ name: "Running ads", data: weeks.map(([, n]) => n) }]} height={200} /></Card>}
      <Card title="Ads">
        <div className="text-[13px] text-ink-2 mb-2">Google's files have no pictures and do not name the advertised game. Each button opens the ad at Google.</div>
        <GoogleAdRows c={c} />
      </Card>
    </Page>
  );
}
