// Ads on Google (queries.google_*): numbers of a company and its most shown ads. Google's public files have no pictures and
// do not name the advertised game, so every ad links to its page in Google's Ads Transparency Center.
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, Delta, Empty, ErrorBox, Select, Spinner, fmtCompact, fmtDate, fmtInt, useApi } from "./ui";

export const FORMAT: Record<string, string> = { video: "Video", image: "Image", text: "Text" };
export const PLACE: Record<string, string> = { play: "Google Play", youtube: "YouTube", search: "Google Search", shopping: "Google Shopping", maps: "Google Maps" };
const DAY = 86_400_000;
const CENTER = "https://adstransparency.google.com/advertiser";
export const advertiserUrl = (id: string) => `${CENTER}/${id}?region=anywhere`;
const adUrl = (company: any, ad: any) => `${CENTER}/${ad.by || company.id}/creative/${ad.id}?region=anywhere`;

const DELAY = 90; // days after which Google publishes how often an ad was shown
const plusDays = (day: string, n: number) => new Date(Date.parse(day) + n * DAY).toISOString().slice(0, 10);
/** The last day that the numbers of views count. */
export const viewsUntil = (day: string) => plusDays(day, -DELAY);

const short = (n: number) => fmtCompact(n).replace(/\.0(?=\D)/, "");
/** How often ads were shown. Google gives a range, with "or more" instead of an upper end from 10 million on; `brief`: as "+". */
export function times(low: number, high: number | null, brief = false): string {
  if (high === null) return `${short(low)}${brief ? "+" : " or more"}`;
  if (!high) return "–"; // not published yet
  return low ? `${short(low)}–${short(high)}` : `under ${short(high)}`;
}

const daysBetween = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / DAY);
const runs = (ad: any, day: string) => daysBetween(ad.last, day) < 7; // as RUNNING_DAYS in scout/sources/google_ads.py
const views = (ad: any): number => ad.views?.[0] ?? -1;

const AD_SORTS: Record<string, [string, (ad: any, day: string) => number]> = {
  shown: ["Most shown", (ad, day) => (runs(ad, day) ? 1e12 : 0) + views(ad)],
  newest: ["Newest", (ad) => Date.parse(ad.first)],
  longest: ["Running longest", (ad, day) => (runs(ad, day) ? 1e6 : 0) + daysBetween(ad.first, ad.last)],
};

/** The ads kept of a company: its most shown ones, those that run first, and its newest. */
export function GoogleAdRows({ c, first = 30 }: { c: any; first?: number }) {
  const [sort, setSort] = useState("shown");
  const [all, setAll] = useState(false);
  const order = AD_SORTS[sort][1];
  const rows = [...c.top].sort((a, b) => order(b, c.day) - order(a, c.day) || views(b) - views(a) || b.n - a.n);
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
        <span className="text-[12px] text-ink-2">{c.ads > c.top.length ? `${c.top.length} of ${fmtInt(c.ads)} ads: the most shown and the newest.` : `${fmtInt(c.ads)} ad${c.ads === 1 ? "" : "s"}.`} Google publishes how often an ad was shown {DELAY} days later.</span>
        {rows.length > 1 && <Select title="Sort the ads" value={sort} onChange={setSort} options={Object.entries(AD_SORTS).map(([k, [label]]) => [k, label] as [string, string])} />}
      </div>
      {(all ? rows : rows.slice(0, first)).map((ad) => {
        const days = daysBetween(ad.first, ad.last) + 1;
        // Without numbers of views no country comes before the others.
        const where = ad.n > ad.countries.length ? (ad.views ? `${ad.countries.join(", ")} and ${ad.n - ad.countries.length} more` : `${ad.n} countries`) : ad.countries.join(", ");
        const on = Object.entries<number>(ad.on || {}).sort((a, b) => b[1] - a[1]).map(([k]) => PLACE[k] || k);
        return (
          <div key={ad.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 py-2 border-t border-line">
            <div className="min-w-0 flex-1 basis-56">
              <div className="text-[13px] flex flex-wrap items-center gap-x-2 gap-y-1"><Badge tone="accent">{FORMAT[ad.format] || ad.format}</Badge>{ad.views ? <b className="font-medium">shown {times(ad.views[0], ad.views[1])} times</b> : <span className="text-ink-2">views from {plusDays(ad.first, DELAY)} on</span>}</div>
              <div className="text-[12px] text-ink-2 mt-0.5">
                {runs(ad, c.day) ? `runs since ${fmtDate(ad.first)} (${fmtInt(days)} day${days > 1 ? "s" : ""})` : `${fmtDate(ad.first)} to ${fmtDate(ad.last)}`}
                {" · "}{where}{on.length > 0 && ` · ${on.join(", ")}`}
              </div>
            </div>
            <a href={adUrl(c, ad)} target="_blank" rel="noreferrer noopener" className="text-[13px] px-3 py-1.5 rounded-lg border border-line hover:bg-surface-2 whitespace-nowrap">See the ad ↗</a>
          </div>
        );
      })}
      {!all && rows.length > first && <div className="pt-2 border-t border-line"><Button small onClick={() => setAll(true)}>Show {rows.length - first} more</Button></div>}
    </div>
  );
}

/** Ads that started in the last 30 days, and how many more or fewer than in the 30 days before. */
export function NewAds({ c }: { c: any }) {
  return <>{fmtInt(c.new)}{c.new !== c.new_before && <span className="ml-1.5 text-[12px] font-normal" title={`${fmtInt(c.new_before)} in the 30 days before`}><Delta v={c.new - c.new_before} /></span>}</>;
}

function Number_({ label, children }: { label: string; children: ReactNode }) {
  return <div className="min-w-0"><div className="text-[12px] text-ink-2">{label}</div><div className="text-[17px] font-semibold">{children}</div></div>;
}

/** The block on the pages of a game and of a studio. `companies`: google_ads of the API's answer, the studio's own company
    first, then those of its publisher (`via`). */
export function GoogleAds({ companies, day, studio }: { companies: any[]; day: string | null; studio: string }) {
  const [main, ...others] = companies;
  const q = useApi<any>(main ? `/api/google-ads/${main.id}` : null);
  if (!day) return null; // Google's files have not been read yet
  if (!main) {
    return (
      <Card title="Google">
        <Empty title="No ads on Google found" note={<>No company named like “{studio}” has ads about games in Google's public files: every ad shown in the EU and Turkey in the last 12 months, read {fmtDate(day)}. The studio may advertise under another company name.</>} />
      </Card>
    );
  }
  const c = q.data;
  return (
    <Card title="Google" actions={<Link className="link text-[13px]" to={`/ads/google/${main.id}`}>All about {main.name} →</Link>}>
      <div className="text-[13px] text-ink-2 mb-3">
        {main.via ? <>Ads of <b className="text-ink">{main.name}</b>, a company of its publisher {main.via}.</> : <>Ads of the company <b className="text-ink">{main.name}</b>.</>} Google does not say which of its games an ad is for: open the ad to see it.
      </div>
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
            <Number_ label="Running ads">{fmtInt(c.running)}</Number_>
            <Number_ label="New in 30 days"><NewAds c={c} /></Number_>
            <Number_ label={`Shown until ${viewsUntil(c.day)}`}>{times(c.views_min, c.views_max)}</Number_>
            <Number_ label="of these in Google Play">{c.play_views ? times(c.play_views, null) : "–"}</Number_>
          </div>
          <GoogleAdRows c={c} first={6} />
        </>
      )}
      {others.length > 0 && (
        <div className="mt-3 text-[13px] text-ink-2">Also: {others.map((o, i) => <span key={o.id}>{i > 0 && ", "}<Link className="link" to={`/ads/google/${o.id}`}>{o.name}</Link> ({o.via ? `${o.via}, ` : ""}{fmtInt(o.running)} running)</span>)}</div>
      )}
    </Card>
  );
}
