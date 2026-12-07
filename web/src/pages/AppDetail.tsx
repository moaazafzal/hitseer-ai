import { useMemo, useState } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { STATIC } from "../brand";
import { AdGrid, OtherLibraries } from "../components/Ads";
import { Chart } from "../components/Chart";
import { GoogleAds } from "../components/GoogleAds";
import { PreviewVideo } from "../components/Video";
import { AddToList, AppTable, Badge, Button, Card, Empty, ErrorBox, Icon, Input, KV, Markdown, Notice, Page, Pager, PlatformBadge, Select, Spinner, Tabs, ago, fmtCompact, fmtDate, fmtDateTime, fmtInt, tagLabel, useApi } from "../components/ui";

const EVENT_LABEL: Record<string, string> = {
  first_seen: "First seen", new_release: "New release", version_update: "Update", title_change: "Renamed", developer_change: "Transferred",
  price_change: "Price change", monetization_change: "Monetisation change", icon_change: "New icon", screenshots_change: "New screenshots",
  installs_milestone: "Install milestone", removed: "Removed from store", relisted: "Back in store",
};

function History({ id, platform }: { id: number; platform: string }) {
  const q = useApi<any>(`/api/apps/${id}/history?days=365`);
  const data = useMemo(() => {
    if (!q.data) return null;
    const d = q.data.daily as any[];
    const x = d.map((r) => String(r.day).slice(0, 10));
    const ranks = q.data.ranks as any[];
    const keys = Array.from(new Set(ranks.map((r) => `${r.country.toUpperCase()} ${r.chart.replace("top_", "Top ")}${r.category !== "6014" ? ` (${r.category})` : ""}`)));
    const top = keys.slice(0, 3); // three series max: the validated all-pairs cap for overlapping lines
    const rx = Array.from(new Set(ranks.map((r) => String(r.t).slice(0, 13)))).sort();
    const rankSeries = top.map((k, i) => ({
      name: k, slot: i,
      data: rx.map((t) => {
        const hit = ranks.find((r) => String(r.t).slice(0, 13) === t && `${r.country.toUpperCase()} ${r.chart.replace("top_", "Top ")}${r.category !== "6014" ? ` (${r.category})` : ""}` === k);
        return hit ? hit.rank : null;
      }),
    }));
    return {
      x, rx: rx.map((t) => (t.includes("T") ? t.replace("T", " ") + "h" : t)), rankSeries, moreRanks: keys.length - top.length + (q.data.more_ranks || 0),
      installs: d.some((r) => r.installs_exact) ? [{ name: "Installs", data: d.map((r) => r.installs_exact ?? null) }] : null,
      ratings: [{ name: "Ratings", data: d.map((r) => r.rating_count ?? null) }],
      rating: [{ name: "Average rating", data: d.map((r) => (r.rating ? Number(Number(r.rating).toFixed(3)) : null)) }],
    };
  }, [q.data]);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorBox error={q.error} />;
  if (!data) return null;
  const few = data.x.length < 2;
  return (
    <div className="grid lg:grid-cols-2 gap-4">
      {few && <div className="lg:col-span-2"><Notice>Only {data.x.length} daily snapshot so far. Lines appear from the second day; points are stored every day from now on.</Notice></div>}
      {platform === "android" && <Card title="Installs (exact Google Play counter)">{data.installs ? <Chart x={data.x} series={data.installs} area /> : <Empty title="No install counter yet" />}</Card>}
      <Card title="Chart rank" actions={data.moreRanks > 0 ? <span className="text-[12px] text-ink-2">+{data.moreRanks} more charts in the table</span> : null}>
        {data.rankSeries.length ? <Chart x={data.rx} series={data.rankSeries} invertY /> : <Empty title={STATIC ? "Not seen in a tracked top chart in the last 30 days" : "Not seen in a tracked chart in the last year"} />}
      </Card>
      <Card title="Ratings count"><Chart x={data.x} series={data.ratings} /></Card>
      <Card title="Average rating"><Chart x={data.x} series={data.rating} integer={false} /></Card>
    </div>
  );
}

function Timeline({ id }: { id: number }) {
  const q = useApi<any>(`/api/apps/${id}/timeline`);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorBox error={q.error} />;
  const ev = q.data.events as any[];
  return (
    <div className="grid lg:grid-cols-2 gap-4">
      <Card title="Change log">
        {ev.length === 0 ? <Empty title="No changes recorded yet" /> : (
          <ol className="relative border-l border-line ml-2 space-y-3">
            {ev.map((e) => (
              <li key={e.id} className="ml-4">
                <span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full bg-accent" />
                <div className="text-[12px] text-ink-2">{fmtDateTime(e.occurred_at)}</div>
                <div className="font-medium">{EVENT_LABEL[e.kind] || e.kind}</div>
                <div className="text-[13px] text-ink-2">
                  {e.kind === "version_update" && <>{e.old?.version ? `${e.old.version} → ` : ""}{e.new?.version}{e.new?.first_seen ? " (store-reported)" : ""}</>}
                  {e.kind === "title_change" && <>{e.old?.title} → {e.new?.title}</>}
                  {e.kind === "developer_change" && <>{e.old?.name} → {e.new?.name}</>}
                  {e.kind === "price_change" && <>{e.old?.price} → {e.new?.price}</>}
                  {e.kind === "installs_milestone" && <>{e.new?.label}</>}
                  {e.kind === "icon_change" && <span className="inline-flex gap-2 items-center"><Icon src={e.old?.icon_url} size={24} />→<Icon src={e.new?.icon_url} size={24} /></span>}
                </div>
                {e.new?.notes && <div className="text-[12px] text-ink-2 whitespace-pre-line line-clamp-4 mt-1">{e.new.notes}</div>}
              </li>
            ))}
          </ol>
        )}
      </Card>
      <Card title="Versions">
        {q.data.versions.length === 0 ? <Empty title="No versions stored yet" /> : (
          <div className="space-y-3">
            {q.data.versions.map((v: any) => (
              <div key={v.version} className="border-b border-line pb-2 last:border-0">
                <div className="flex justify-between"><b>{v.version}</b><span className="text-[12px] text-ink-2">{fmtDate(v.released_at)}</span></div>
                {v.notes && <div className="text-[12px] text-ink-2 whitespace-pre-line line-clamp-6">{v.notes}</div>}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

function Reviews({ id }: { id: number }) {
  const [rating, setRating] = useState<number | null>(null);
  const q = useApi<any>(`/api/apps/${id}/reviews${rating ? `?rating=${rating}` : ""}`);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorBox error={q.error} />;
  const dist = q.data.distribution as any[];
  return (
    <Card title="Recent reviews" actions={<div className="flex gap-1">{[null, 1, 2, 3, 4, 5].map((r) => <Button key={String(r)} small kind={rating === r ? "primary" : "default"} onClick={() => setRating(r)}>{r ? `${r}★` : "All"}</Button>)}</div>}>
      <div className="text-[12px] text-ink-2 mb-2">Stored: {dist.map((d) => `${d.rating}★ ${d.n}`).join(" · ") || "none yet"}. Reviews are third-party text.</div>
      {q.data.items.length === 0 ? <Empty title="No reviews stored" note="iOS reviews are collected daily for charting games (US + GB); Google Play reviews come with each page refresh." /> : (
        <div className="divide-y divide-line">
          {q.data.items.map((r: any, i: number) => (
            <div key={i} className="py-2">
              <div className="flex justify-between text-[12px] text-ink-2"><span>{"★".repeat(r.rating || 0)} {r.author} {r.country ? `· ${r.country.toUpperCase()}` : ""} {r.version ? `· v${r.version}` : ""}</span><span>{fmtDate(r.created_at)}</span></div>
              {r.title && <div className="font-medium">{r.title}</div>}
              <div className="text-[13px] whitespace-pre-line">{r.body}</div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function ArtStyle({ id }: { id: number }) {
  const run = useMutation({ mutationFn: () => api<any>("/api/ai/art-style", { body: { app_id: id } }) });
  return (
    <Card title="AI art-style brief" actions={<Button kind="primary" disabled={run.isPending} onClick={() => run.mutate()}>{run.isPending ? "Looking at screenshots… (1–3 min)" : "Analyse screenshots"}</Button>}>
      <div className="text-[13px] text-ink-2 mb-2">Claude reads the store screenshots and icon, describes the art style, palette, camera and UI, then writes a brief for an original game aimed at the same audience. Images are downloaded to a temporary folder and deleted afterwards.</div>
      {run.error && <ErrorBox error={run.error} />}
      {run.data && (run.data.status === "done" ? <Markdown text={run.data.text} /> : <ErrorBox error={run.data.error || run.data.status} />)}
    </Card>
  );
}

function TagEditor({ app }: { app: any }) {
  const qc = useQueryClient();
  const [add, setAdd] = useState("");
  const catalog = useApi<any>("/api/catalog");
  const m = useMutation({
    mutationFn: (body: any) => api(`/api/apps/${app.id}/tags`, { body }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [`/api/apps/${app.id}`] }); setAdd(""); },
  });
  const src = (t: string) => (app.tag_sources || []).filter((s: any) => s.tag === t).map((s: any) => s.source).join(", ");
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1.5">
        {(app.tags || []).map((t: string) => (
          <span key={t} className="inline-flex items-center gap-1 rounded-md bg-surface-2 px-1.5 py-0.5 text-[12px]" title={`source: ${src(t)}`}>
            <Link to={`/search?tags=${t}`}>{tagLabel(t)}</Link>
            {!STATIC && <button className="text-ink-2 hover:text-bad" onClick={() => m.mutate({ remove: [t] })} title="Remove tag">×</button>}
          </span>
        ))}
      </div>
      {!STATIC && <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); if (add) m.mutate({ add: [add] }); }}>
        <Input list="tag-list" placeholder="Add tag" value={add} onChange={(e) => setAdd(e.target.value)} className="w-40" />
        <datalist id="tag-list">{(catalog.data?.tags || []).map((t: any) => <option key={t.slug} value={t.slug}>{t.name}</option>)}</datalist>
        <Button small type="submit">Add</Button>
      </form>}
      {m.error && <div className="text-bad text-[12px]">{String((m.error as any).message)}</div>}
    </div>
  );
}

// What the search of Snapchat's Ads Gallery says about a game without ads there (queries.ad_checks).
function NoSnapchatAds({ check }: { check: any }) {
  const names = (check?.names || []).map((n: string) => `“${n}”`).join(" or ");
  if (!names) return <Empty title="Not searched on Snapchat" note="The studio's name is too short or too general to search Snapchat's Ads Gallery for it." />;
  if (!check.checked_at) return <Empty title="Not searched on Snapchat yet" note={`HitSeer works through the studios hour by hour, those with a new game high in the charts first. It will look for ads paid by ${names}.`} />;
  const ads = `${fmtInt(check.found)} ad${check.found === 1 ? "" : "s"} by advertisers named ${names}`;
  return (
    <Empty title="No Snapchat ads found" note={<>
      {!check.found ? `Snapchat's Ads Gallery has no ad paid by ${names} in the EU or Turkey in the last 12 months.`
        : check.complete ? `Snapchat's Ads Gallery has ${ads}, but none for this game.`
        : `HitSeer read ${ads} in Snapchat's Ads Gallery and found none for this game. The gallery has more of them.`} Checked {fmtDate(check.checked_at)}.
    </>} />
  );
}

function GameAds({ a }: { a: any }) {
  const [sort, setSort] = useState("views");
  const [offset, setOffset] = useState(0);
  const limit = 24;
  const q = useApi<any>(a.ads_count ? `/api/ads?app_id=${a.id}&sort=${sort}&limit=${limit}&offset=${offset}` : null);
  const mobile = a.platform !== "steam";
  const dev = a.developer_info;
  const noSnapchat = mobile && !a.ads_views && <Card title="Snapchat"><NoSnapchatAds check={a.ad_check} /></Card>;
  const onGoogle = a.google_ads?.length > 0; // what was found comes first
  return (
    <div className="space-y-4">
      {a.ads_count > 0 && (
        <Card title={`${fmtInt(a.ads_count)} ad${a.ads_count > 1 ? "s" : ""}`}
          actions={a.ads_count > 1 && <Select title="Sort" value={sort} onChange={(v) => { setSort(v); setOffset(0); }} options={[["views", "Most views"], ["growth", "Growing fastest"], ["newest", "Newest"]]} />}>
          <div className="text-[13px] text-ink-2 mb-3">
            {a.ads_views
              ? <><b className="text-ink">{fmtCompact(a.ads_views)} views</b> on Snapchat in the EU and Turkey. One card is one video or picture, which often runs in several ads.{a.ad_check?.checked_at ? ` Checked ${fmtDate(a.ad_check.checked_at)}.` : ""}</>
              : "Earlier captures. Their pictures expired at the source, but each card opens the ad on its public page."}
          </div>
          {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
            <>
              <AdGrid items={q.data.items} showGame={false} />
              <Pager total={q.data.total} limit={limit} offset={offset} onChange={setOffset} />
              {q.data.total < a.ads_count && <div className="text-[12px] text-ink-2">The online version keeps {a.ads_views ? `the ${fmtInt(q.data.total)} most seen ones` : `${fmtInt(q.data.total)} of them`}.</div>}
            </>
          )}
        </Card>
      )}
      {!onGoogle && noSnapchat}
      {mobile && dev && <GoogleAds companies={a.google_ads || []} day={a.google_day} studio={dev.name} />}
      {onGoogle && noSnapchat}
      <Card title="Look on the other networks">
        <div className="text-[13px] text-ink-2 mb-1">Each button opens an ad library in a new tab, with the search filled in where the library allows it.</div>
        <OtherLibraries title={a.title} studio={a.ad_check?.names?.[0] || dev?.name} google={!a.google_ads?.length} />
      </Card>
    </div>
  );
}

export function AppDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") || "overview"; // in the address, so that a tab can be linked
  const setTab = (t: string) => setSp(t === "overview" ? {} : { tab: t }, { replace: true });
  const q = useApi<any>(`/api/apps/${id}`);
  const similar = useApi<any[]>(tab === "similar" ? `/api/apps/${id}/similar` : null);
  const refresh = useMutation({ mutationFn: () => api(`/api/apps/${id}/refresh`, { method: "POST" }), onSuccess: () => qc.invalidateQueries() });
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="App"><ErrorBox error={q.error} /></Page>;
  const a = q.data;
  const dev = a.developer_info;
  const shots: string[] = a.screenshots || [];
  // App Store preview videos (from the product page); store data, so only https URLs are used
  const previews: { url: string; poster?: string | null }[] = (a.extra?.videos || []).filter((v: any) => typeof v?.url === "string" && v.url.startsWith("https://"));
  return (
    <Page
      title={<span className="flex items-center gap-3"><Icon src={a.icon_url} size={56} rounded="rounded-2xl" /><span>{a.title}<span className="block text-[13px] font-normal text-ink-2 mt-1 flex items-center gap-2"><PlatformBadge p={a.platform} />{dev && <Link to={`/studios/${dev.id}`} className="hover:text-ink">{dev.name}</Link>}{a.publisher && <Link to={`/publishers/${a.publisher_slug}`}><Badge tone="accent">{a.publisher}</Badge></Link>}{a.status !== "active" && <Badge tone="bad">{a.status}</Badge>}</span></span></span>}
      actions={<>
        {a.store_url && <a href={a.store_url} target="_blank" rel="noreferrer noopener" className="text-[13px] px-3 py-1.5 rounded-lg border border-line hover:bg-surface-2">Store page ↗</a>}
        {a.counterpart && <Link to={`/apps/${a.counterpart.id}`} className="text-[13px] px-3 py-1.5 rounded-lg border border-line hover:bg-surface-2">{a.counterpart.platform === "ios" ? "iOS" : "Android"} version →</Link>}
        <Button onClick={() => nav(`/compare?ids=${a.id}`)}>＋ Compare</Button>
        <AddToList appId={a.id} />
        {!STATIC && <Button onClick={() => refresh.mutate()} disabled={refresh.isPending}>{refresh.isPending ? "Refreshing…" : "Refresh now"}</Button>}
      </>}>
      <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3">
        <Card><div className="pt-3 text-[12px] text-ink-2">Rating</div><div className="text-[20px] font-semibold">{a.rating ? `${Number(a.rating).toFixed(2)} ★` : "–"}</div><div className="text-[12px] text-ink-2">{fmtInt(a.rating_count)} ratings</div></Card>
        <Card><div className="pt-3 text-[12px] text-ink-2">Installs</div><div className={`font-semibold ${a.installs_exact >= 1e9 ? "text-[14px] min-[360px]:text-[17px]" : a.installs_exact >= 1e8 ? "text-[17px] sm:text-[20px]" : "text-[20px]"}`}>{a.installs_exact ? fmtInt(a.installs_exact) : a.installs_label || "–"}</div><div className="text-[12px] text-ink-2">{a.platform === "ios" ? "Apple publishes none" : a.platform === "steam" ? "SteamSpy range" : "exact store counter"}</div></Card>
        <Card><div className="pt-3 text-[12px] text-ink-2">Best chart rank</div><div className="text-[20px] font-semibold">{a.best_rank ? `#${a.best_rank}` : "–"}</div><div className="text-[12px] text-ink-2">{a.last_chart_at ? `seen ${ago(a.last_chart_at)}` : "not charting"}</div></Card>
        <Card><div className="pt-3 text-[12px] text-ink-2">Released</div><div className="text-[17px] sm:text-[20px] font-semibold whitespace-nowrap">{fmtDate(a.released_at)}</div><div className="text-[12px] text-ink-2">first seen {fmtDate(a.first_seen_at)}</div></Card>
        <Card><div className="pt-3 text-[12px] text-ink-2">Last update</div><div className="text-[17px] sm:text-[20px] font-semibold whitespace-nowrap">{fmtDate(a.store_updated_at)}</div><div className="text-[12px] text-ink-2">v{a.version || "?"}</div></Card>
        <Card><div className="pt-3 text-[12px] text-ink-2">Monetisation</div><div className="text-[15px] font-semibold mt-1">{a.is_free === false ? `${a.price} ${a.currency}` : "Free"}{a.has_iap ? " · IAP" : ""}{a.has_ads ? " · Ads" : ""}</div><div className="text-[12px] text-ink-2">{a.iap_range || (a.has_iap === null ? "IAP unknown yet" : "")}</div></Card>
      </div>
      <Tabs tabs={[["overview", "Overview"], ["history", "History"], ["timeline", "Timeline"], ["reviews", "Reviews"], ["similar", "Similar"], ["ads", a.ads_count ? `Ads (${a.ads_count})` : a.google_ads?.some((c: any) => c.running) ? "Ads (Google)" : "Ads"], ["xray", "X-Ray"], ...(STATIC ? [] : [["art", "AI art brief"] as [string, string]])]} value={tab} onChange={setTab} />
      {tab === "overview" && (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 space-y-4">
            {(shots.length > 0 || previews.length > 0 || a.video_url) && (
              <Card title={previews.length ? "Screenshots and preview videos" : "Screenshots"}
                actions={!previews.length && a.video_url ? <a className="link text-[13px] whitespace-nowrap" href={a.video_url.replace(/^https?:\/\/(?:www\.)?youtube\.com\/embed\/([\w-]+).*$/, "https://www.youtube.com/watch?v=$1")} target="_blank" rel="noreferrer noopener">Promo video ↗</a> : undefined}>
                <div className="flex gap-2 overflow-x-auto scrollbar-thin pb-1">
                  {previews.map((v) => <PreviewVideo key={v.url} src={v.url} poster={v.poster} />)}
                  {shots.map((s: string) => <img key={s} src={s} alt="" loading="lazy" referrerPolicy="no-referrer" className="h-64 rounded-lg border border-line" />)}
                </div>
                {previews.length > 0 && <div className="text-[12px] text-ink-2 mt-1">App Store preview videos start muted; use the player controls for sound.</div>}
              </Card>
            )}
            <Card title="Description"><div className="text-[13px] whitespace-pre-line line-clamp-[18]">{a.description || "–"}</div></Card>
            {a.release_notes && <Card title="Latest release notes"><div className="text-[13px] whitespace-pre-line">{a.release_notes}</div></Card>}
            {a.iap_items?.length > 0 && (
              <Card title="In-app purchases (App Store list)">
                <div className="overflow-x-auto"><table className="w-full text-[13px]"><tbody>{a.iap_items.map((i: any, k: number) => <tr key={k} className="border-b border-line last:border-0"><td className="py-1">{i.name}</td><td className="py-1 text-right tabular">{i.price}</td></tr>)}</tbody></table></div>
              </Card>
            )}
          </div>
          <div className="space-y-4">
            <Card title="Tags"><TagEditor app={a} /></Card>
            <Card title="Store data">
              <KV rows={[
                ["Store id", <code className="text-[12px]">{a.store_id}</code>], ["Bundle", a.bundle_id && <code className="text-[12px]">{a.bundle_id}</code>],
                ["Genre", (a.genres || []).join(", ") || a.genre], ["Store tags", (a.store_tags || []).join(", ")], ["Content rating", a.content_rating],
                ["Size", a.size_bytes ? `${(a.size_bytes / 1e6).toFixed(0)} MB` : null], ["Min OS", a.min_os], ["Languages", (a.languages || []).length ? `${a.languages.length}` : null],
                ["Offer tags", (a.offer_tags || []).join(", ")], ["Has video", a.video_url ? "yes" : "no"], ["Tracked because", (a.tracked_reasons || []).join(", ")],
              ]} />
            </Card>
            {dev && (
              <Card title="Studio">
                <KV rows={[["Name", <Link className="link" to={`/studios/${dev.id}`}>{dev.name}</Link>], ["Country", dev.country], ["Website", dev.website && <a className="link break-all" href={dev.website} target="_blank" rel="noreferrer noopener">{dev.website}</a>], ["Email", dev.email], ["Games", dev.game_count], ["Publisher link", a.publisher ? `${a.publisher} (score ${Number(dev.publisher_score || 0).toFixed(2)})` : "none found"]]} />
              </Card>
            )}
            <Card title="Current ranks">
              {(a.latest_ranks || []).length === 0 ? <div className="text-ink-2 text-[13px]">Not in a tracked chart in the last 3 days.</div> : (
                <div className="space-y-1 text-[13px] max-h-64 overflow-auto scrollbar-thin">{a.latest_ranks.sort((x: any, y: any) => x.rank - y.rank).map((r: any) => <div key={`${r.country}${r.chart}${r.category}`} className="flex justify-between"><span>{r.country.toUpperCase()} · {r.chart.replace(/_/g, " ")} · {r.category}</span><b className="tabular">#{r.rank}</b></div>)}</div>
              )}
            </Card>
            <Card title="Where the numbers come from">
              <KV rows={[["Store record", fmtDateTime(a.provenance?.detail_fetched_at)], ["Store page extras", fmtDateTime(a.provenance?.page_fetched_at)], ["Installs", a.provenance?.installs], ["Revenue", a.provenance?.revenue]]} />
            </Card>
          </div>
        </div>
      )}
      {tab === "history" && <History id={a.id} platform={a.platform} />}
      {tab === "timeline" && <Timeline id={a.id} />}
      {tab === "reviews" && <Reviews id={a.id} />}
      {tab === "similar" && <Card title="Similar games">{similar.isLoading ? <Spinner /> : <AppTable items={similar.data || []} cols={["genre", "tags", "released", "ratings", "installs", "best_rank"]} />}</Card>}
      {tab === "ads" && <GameAds key={a.id} a={a} />}
      {tab === "xray" && (
        <Card title="X-Ray">
          {a.xray ? (
            <div className="space-y-2 text-[13px]"><div>{a.xray.from_counterpart ? "Latest report of the Android build of this game" : "Latest report"}: <Link className="link" to={`/xray/${a.xray.id}`}>#{a.xray.id}</Link> · {a.xray.engine} {a.xray.engine_version} · {a.xray.sdk_count} SDKs · v{a.xray.version_name} · {fmtDate(a.xray.created_at)}</div></div>
          ) : a.platform === "android" ? (
            STATIC ? <Empty title="No X-Ray yet" note="X-Ray scans run in the full app, not in the online version." />
              : <Empty title="No X-Ray yet" note="Upload the APK/XAPK or pull it from your phone on the X-Ray page."><Link className="link" to={`/xray?package=${encodeURIComponent(a.store_id)}`}>Start an X-Ray →</Link></Empty>
          ) : <Empty title="X-Ray works on Android builds" note="App Store builds are FairPlay-encrypted. X-Ray the Android version instead, if there is one." />}
        </Card>
      )}
      {tab === "art" && <ArtStyle id={a.id} />}
    </Page>
  );
}

/** /apps/:platform/:storeId (links in alerts and webhooks) -> /apps/:id */
export function AppByKey() {
  const { platform, storeId } = useParams();
  const q = useApi<any>(`/api/apps/by-key/${platform}/${encodeURIComponent(storeId || "")}`);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="App not tracked"><ErrorBox error={q.error} /></Page>;
  return <Navigate to={`/apps/${q.data.id}${window.location.search}`} replace />;
}
