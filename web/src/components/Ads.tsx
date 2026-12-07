// Ad creatives: cards, the detail window and the search links to the public ad libraries. Used by the Ad Library and by
// the Ads tab of a game. Media stays on the ad networks' servers; videos load when their card comes into view and
// start muted.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Badge, Button, Icon, KV, Notice, Spinner, Tabs, fmtCompact, fmtDate, fmtInt, useApi } from "./ui";

export const NETWORK: Record<string, string> = { snapchat: "Snapchat", meta: "Meta", tiktok: "TikTok", google: "Google" };
const LIBRARY: Record<string, string> = { snapchat: "Snapchat's Ads Gallery", meta: "Meta Ad Library", tiktok: "TikTok Ad Library", google: "Google Ads Transparency" };
const OS: Record<string, string> = { ios: "iPhone", android: "Android" };
const https = (u: any): string | null => (typeof u === "string" && u.startsWith("https://") ? u : null);
const isVideo = (c: any) => c.format === "video" || c.format === "lens" || /\.(mp4|webm|mov)(\?|$)/i.test(c.media_url || "");

const regions = new Intl.DisplayNames(["en"], { type: "region" });
export function countryName(code: string): string {
  try { return regions.of(code) || code; } catch { return code; }
}

/** The two sides of the Ad Library. */
export function LibraryTabs({ value }: { value: "/ads" | "/ads/google" }) {
  const nav = useNavigate();
  return <Tabs tabs={[["/ads", "Snapchat: videos"], ["/ads/google", "Google: companies"]]} value={value} onChange={(v) => nav(v)} />;
}

/** "+1.2M in 3 days": views added between two checks, the only sign that an ad is still being shown. */
function Growth({ c }: { c: any }) {
  if (c.impressions_gain === null || c.impressions_gain === undefined || !c.gain_since) return null;
  const checked = new Date(c.fetched_at).toISOString().slice(0, 10);
  const days = Math.max(1, Math.round((Date.parse(checked) - Date.parse(c.gain_since)) / 86400_000));
  const span = `${days} day${days > 1 ? "s" : ""}`;
  return c.impressions_gain > 0
    ? <span className="block text-good" title={`Views added from ${c.gain_since} to ${checked}: the ad is still being shown`}>+{fmtCompact(c.impressions_gain)} in {span}</span>
    : <span className="block text-ink-2" title={`Same number of views on ${c.gain_since} and ${checked}`}>no new views in {span}</span>;
}

function LazyVideo({ src, onError }: { src: string; onError: () => void }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const seen = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) { setNear(true); seen.disconnect(); } }, { rootMargin: "200px" });
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  // #t=1: the first frames are often black, and Safari on iPhone shows no picture at all without a start time
  return (
    <video ref={ref} src={near ? `${src}#t=1` : undefined} muted playsInline loop preload="metadata" onError={onError}
      onMouseEnter={(e) => { e.currentTarget.play().catch(() => undefined); }} onMouseLeave={(e) => e.currentTarget.pause()}
      className="w-full h-full object-cover" />
  );
}

export function AdCard({ c, onOpen, showGame = true }: { c: any; onOpen: () => void; showGame?: boolean }) {
  const [broken, setBroken] = useState(false);
  // media_expired comes from the signed CDN link itself; broken covers links without an expiry stamp
  const dead = c.media_expired || broken;
  const media = https(c.media_url), thumb = https(c.thumb_url);
  const text = c.title || c.body;
  const hasViews = c.impressions !== null && c.impressions !== undefined;
  return (
    <div className="bg-surface border border-line rounded-xl overflow-hidden flex flex-col min-w-0">
      <button onClick={onOpen} title="Open the ad" className="relative bg-surface-2 aspect-[9/14] grid place-items-center overflow-hidden">
        {!dead && isVideo(c) && media ? <LazyVideo src={media} onError={() => setBroken(true)} />
          : !dead && thumb ? <img src={thumb} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} className="w-full h-full object-cover" />
          : (
            <span className={`w-full h-full p-3 flex flex-col text-left ${c.playable_url ? "pt-10" : ""} ${hasViews ? "pb-10" : ""}`}>
              <span className="text-[12px] whitespace-pre-line line-clamp-[10] [overflow-wrap:anywhere]">{c.body || c.title || "No ad text"}</span>
              <span className="mt-auto pt-2 text-[11px] text-ink-2">{dead ? (c.media_expires_at ? `Media link expired ${fmtDate(c.media_expires_at)}` : "Media no longer available") : "The library has no picture of this ad"}</span>
            </span>
          )}
        {c.playable_url && <span className="absolute top-2 left-2 rounded-md bg-black/70 text-white text-[11px] px-1.5 py-0.5">Playable</span>}
        {hasViews && (
          <span className="absolute bottom-2 left-2 rounded-md bg-black/70 text-white text-[12px] font-semibold px-1.5 py-0.5">{fmtCompact(c.impressions)} views</span>
        )}
      </button>
      <div className="p-2.5 space-y-1 text-[12px] min-w-0">
        {showGame && (c.app_id
          ? <Link to={`/apps/${c.app_id}`} className="flex items-center gap-1.5 font-medium hover:text-accent min-w-0"><Icon src={c.app_icon} size={18} rounded="rounded" /><span className="truncate">{c.app_title}</span></Link>
          : <div className="truncate font-medium">{c.advertiser || "Unknown advertiser"}</div>)}
        {!dead && text && <div className="truncate" title={text}>{text}</div>}
        <div className="text-ink-2">{!hasViews || (c.status === "stopped" && c.last_seen) ? `${fmtDate(c.first_seen)} → ${fmtDate(c.last_seen)}` : `since ${fmtDate(c.first_seen)}`}</div>
        <div className="text-ink-2">{[NETWORK[c.network] || c.network || c.source, c.ads > 1 && `${fmtInt(c.ads)} ads`, c.status === "stopped" && "stopped"].filter(Boolean).join(" · ")}</div>
        {c.status !== "stopped" && <Growth c={c} />}
      </div>
    </div>
  );
}

export function AdGrid({ items, showGame = true }: { items: any[]; showGame?: boolean }) {
  const [open, setOpen] = useState<any>(null);
  return (
    <>
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3">
        {items.map((c) => <AdCard key={c.id} c={c} showGame={showGame} onOpen={() => setOpen(c)} />)}
      </div>
      {open && <AdWindow id={open.id} known={open} onClose={() => setOpen(null)} />}
    </>
  );
}

/** Named amounts as bars, the largest `max` of them. */
export function Bars({ values, label = (k) => k, max = 8, more = "more" }: { values: Record<string, number>; label?: (key: string) => string; max?: number; more?: string }) {
  const all = Object.entries(values).sort((a, b) => b[1] - a[1]);
  const top = all.slice(0, max);
  return (
    <div className="space-y-1">
      {top.map(([key, n]) => (
        <div key={key} className="grid grid-cols-[7rem_1fr_3.5rem] items-center gap-2 text-[12px]">
          <span className="truncate">{label(key)}</span>
          <span className="h-2 rounded-r bg-accent" style={{ width: `${Math.max(1, (n / top[0][1]) * 100)}%` }} />
          <span className="text-right tabular text-ink-2">{fmtCompact(n)}</span>
        </div>
      ))}
      {all.length > top.length && <div className="text-[12px] text-ink-2">and {all.length - top.length} more {more}</div>}
    </div>
  );
}

/** One ad. `known`: the row the card already has, shown while the details load. The online version's game pages have the
    details in it already. */
export function AdWindow({ id, known, onClose }: { id: number; known?: any; onClose: () => void }) {
  const q = useApi<any>(known?.raw ? null : `/api/ads/${id}`);
  const [part, setPart] = useState(0);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  const c = { ...known, ...q.data };
  const d = c.raw || {};
  const parts: string[] = (d.story || []).filter(https); // a story ad shows several videos one after the other
  const media = https(parts[part] || c.media_url);
  const library = LIBRARY[c.network] || "its ad library";
  return (
    <div className="fixed inset-0 z-50 bg-black/60 grid place-items-center p-3" onClick={onClose} role="dialog" aria-modal="true" aria-label="Ad">
      <div className="bg-surface border border-line rounded-xl max-w-4xl w-full max-h-[94vh] overflow-auto p-4 space-y-3" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <b className="text-[15px] break-words">{c.title || c.app_title || c.advertiser || (q.isLoading ? "Loading…" : "Ad")}</b>
            {c.app_id && <Link to={`/apps/${c.app_id}`} className="flex items-center gap-1.5 text-[13px] text-ink-2 hover:text-accent mt-0.5"><Icon src={c.app_icon} size={18} rounded="rounded" /><span className="truncate">{c.app_title}</span></Link>}
          </div>
          <Button small kind="ghost" title="Close" onClick={onClose}>✕</Button>
        </div>
        {q.error ? <Notice tone="warn">The details of this ad could not be loaded.</Notice> : null}
        <div className="grid md:grid-cols-[minmax(0,20rem)_1fr] gap-4">
          <div className="space-y-2">
            {media && !c.media_expired && (isVideo({ ...c, media_url: media })
              ? <video key={media} src={media} controls autoPlay muted loop playsInline className="w-full max-h-[60vh] md:max-h-[70vh] rounded-lg bg-black" />
              : <img src={media} alt="" referrerPolicy="no-referrer" className="w-full max-h-[70vh] object-contain rounded-lg" />)}
            {c.media_expired && <Notice>The media link expired at the source on {fmtDate(c.media_expires_at)}.{c.view_url ? " The ad itself may still be on its public page." : ""}</Notice>}
            {parts.length > 1 && (
              <div className="flex flex-wrap items-center gap-1 text-[12px] text-ink-2">Story ad, part
                {parts.map((_, i) => <button key={i} onClick={() => setPart(i)} className={`rounded-md border px-2 py-0.5 ${i === part ? "border-accent text-ink" : "border-line hover:bg-surface-2"}`}>{i + 1}</button>)}
              </div>
            )}
            <div className="flex flex-wrap gap-2 text-[13px]">
              {https(c.playable_url) && <a href={c.playable_url} target="_blank" rel="noreferrer noopener" className="px-3 py-1.5 rounded-lg bg-accent text-white">Play the playable ↗</a>}
              {https(c.view_url) && <a href={c.view_url} target="_blank" rel="noreferrer noopener" className="px-3 py-1.5 rounded-lg border border-line hover:bg-surface-2">Open in {library} ↗</a>}
            </div>
          </div>
          <div className="space-y-4 min-w-0">
            {c.impressions !== null && c.impressions !== undefined && (
              <div>
                <div className="text-[24px] font-semibold leading-tight">{fmtInt(c.impressions)}</div>
                <div className="text-[12px] text-ink-2">views in the EU and Turkey{c.ads > 1 ? `, in ${fmtInt(c.ads)} ads with this ${isVideo(c) ? "video" : "picture"}` : ""}</div>
                <div className="text-[12px] mt-0.5"><Growth c={c} /></div>
              </div>
            )}
            {c.body && <div className="text-[13px] whitespace-pre-line [overflow-wrap:anywhere]">{c.body}</div>}
            <KV rows={[
              ["Paid by", c.advertiser], ["Network", NETWORK[c.network] || c.network], ["First shown", c.first_seen && fmtDate(c.first_seen)],
              ["Last seen running", c.last_seen && fmtDate(c.last_seen)],
              ["State", c.status && (c.status === "active" ? "active (not paused by the advertiser)" : "stopped")],
              ["Shown on", (c.platforms || []).map((p: string) => OS[p] || p).join(", ")], ["Ad language", (d.languages || []).join(", ")], ["Button", d.cta],
              ["Other headlines", (d.headlines || []).filter((h: string) => h !== c.title).join(" · ")],
              ["Countries", d.views ? null : (c.countries || []).join(", ")],
              ["Landing page", https(c.landing_url) && <a className="link break-all" href={c.landing_url} target="_blank" rel="noreferrer noopener">{c.landing_url}</a>],
            ]} />
            {q.isLoading && <Spinner />}
            {d.views && Object.keys(d.views).length > 0 && <div><div className="text-[12px] text-ink-2 mb-1.5">Views by country</div><Bars values={d.views} label={countryName} more="countries" /></div>}
            {d.names?.length > 0 && (
              <div>
                <div className="text-[12px] text-ink-2 mb-1">The advertiser's own name for the ad (often tells concept, length, target)</div>
                {d.names.map((n: string) => <code key={n} className="block text-[11px] [overflow-wrap:anywhere] mb-1">{n}</code>)}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------ the other public ad libraries
/** "Brain Test: Tricky Puzzles" -> "Brain Test": the part of a store title that ads and pages use. */
export function shortTitle(title: string): string {
  const head = title.split(/\s[-–—|]\s|[:™®!]/)[0].trim();
  return head.length >= 4 ? head : title;
}

function LibraryRow({ name, where, note, href, copy, action }: { name: string; where: string; note: ReactNode; href: string; copy?: string; action: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-2.5 border-b border-line last:border-0">
      <div className="min-w-0 flex-1 basis-56">
        <div className="text-[13px]"><b className="font-medium">{name}</b> <span className="text-ink-2">{where}</span></div>
        <div className="text-[12px] text-ink-2">{copied ? `“${copy}” is copied: paste it into the search there.` : note}</div>
      </div>
      <a href={href} target="_blank" rel="noreferrer noopener" className="text-[13px] px-3 py-1.5 rounded-lg border border-line hover:bg-surface-2"
        onClick={() => { if (copy) navigator.clipboard?.writeText(copy).then(() => setCopied(true)).catch(() => undefined); }}>{action} ↗</a>
    </div>
  );
}

/** One-click searches in the libraries that HitSeer may not read by program, and in Google's (`google`) for a company that
    HitSeer did not find there under the studio's name. */
export function OtherLibraries({ title, studio, google = true }: { title: string; studio?: string | null; google?: boolean }) {
  const game = shortTitle(title);
  const q = encodeURIComponent;
  return (
    <div>
      <LibraryRow name="Meta" where="Facebook, Instagram" note={<>Finds running ads with the words “{game}”. Programs need a token here, people do not.</>}
        href={`https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&media_type=all&search_type=keyword_exact_phrase&q=${q(`"${game}"`)}`} action="Search Meta" />
      <LibraryRow name="TikTok" where="ads shown in Europe" note={<>Searches the advertiser “{studio || game}”. TikTok may ask a small puzzle first.</>}
        href={`https://library.tiktok.com/ads?region=all&adv_name=${q(studio || game)}&sort_type=last_shown_date,desc`} action="Search TikTok" />
      {google && <LibraryRow name="Google" where="YouTube, Play, Search, AdMob" note="Copies the studio's name; paste it into the search there." copy={studio || game}
        href="https://adstransparency.google.com/?region=anywhere" action="Copy name, open Google" />}
      <LibraryRow name="Apple" where="App Store search ads in the EU" note="Copies the game's name; paste it into the search there." copy={title}
        href="https://adrepository.apple.com/" action="Copy name, open Apple" />
      <div className="pt-2.5 text-[12px] text-ink-2"><Badge>No library</Badge> AppLovin, Unity, Mintegral, ironSource and Moloco publish none, so ads inside other games cannot be looked up anywhere for free.</div>
    </div>
  );
}
