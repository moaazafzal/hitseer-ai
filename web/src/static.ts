// The online version (Docs/CLOUD.md) has no server: GitHub Actions collects data a few times a day and
// `python -m scout export-static` writes JSON files under /data. This module answers the web app's GET calls from those
// files, filtering, sorting and paging in the browser the way scout/queries.py does on the server. Writes, AI runs
// and X-Ray scans need the full app and are refused with a plain message.
import { ApiError } from "./api";

type Row = Record<string, any>;
type Params = Record<string, string>;
type Columnar = { fields: string[]; rows: any[][] };

export const READ_ONLY = "This is the read-only online version: changes, AI runs and X-Ray scans need the full app.";
const ONE_CAPTURE = "Only one capture of this chart so far: movers need two. US game charts are captured hourly, the other markets and genres once a day.";
const DAY = 86_400_000;

// ------------------------------------------------------------------------------------------------ files
const files = new Map<string, Promise<any>>();

function load<T = any>(file: string): Promise<T> {
  let p = files.get(file);
  if (!p) {
    p = fetch(`/data/${file}`, { cache: "no-cache" }).then((r) => {
      // A missing file comes back as the app's own index.html (single-page rewrite), not as JSON.
      if (!r.ok || !(r.headers.get("content-type") || "").includes("json")) throw new ApiError(404, "Not in the online data.");
      return r.json();
    });
    p.catch(() => files.delete(file));
    files.set(file, p);
  }
  return p;
}

const rowsOf = (d: Columnar): Row[] => d.rows.map((r) => {
  const o: Row = {};
  d.fields.forEach((f, i) => { o[f] = r[i]; });
  return o;
});

function once<T>(make: () => Promise<T>): () => Promise<T> {
  let p: Promise<T> | undefined;
  return () => (p ??= make().catch((e) => { p = undefined; throw e; }));
}

const meta = () => load("meta.json");
const apps = once(async () => {
  const list = rowsOf(await load<Columnar>("apps.json"));
  return { list, byId: new Map<number, Row>(list.map((a) => [a.id, a])) };
});
const devs = once(async () => rowsOf(await load<Columnar>("devs.json")));
const events = once(async () => rowsOf(await load<Columnar>("events.json")));

// Rows that carry an app id get the app's columns from apps.json (the server joins them in SQL). Unknown ids are
// skipped, as the server's joins skip them.
async function fill(rows: Row[] | undefined): Promise<Row[]> {
  const { byId } = await apps();
  return (rows || []).flatMap((r) => {
    const a = byId.get(r.id);
    return a ? [{ ...a, ...r }] : [];
  });
}

async function appBundle(id: number): Promise<Row> {
  const m = await meta();
  const b = (await load(`app/${Math.floor(id / m.app_shard)}.json`).catch(() => ({})))[String(id)];
  if (!b) throw new ApiError(404, "app not found");
  return b;
}

// ------------------------------------------------------------------------------------------------ helpers
const pad = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const daysAgo = (n: number) => ymd(new Date(Date.now() - n * DAY));
const day = (v: any) => (v ? String(v).slice(0, 10) : null);
const time = (v: any) => (v ? Date.parse(v) : null);
const yes = (v: any) => v === true || v === "true" || v === "1";
const nul = (v: any) => v === null || v === undefined;
const lower = (v: any) => String(v ?? "").toLowerCase();

function list(v: any): string[] | null {
  if (nul(v) || v === "") return null;
  const a = String(v).split(",").map((x) => x.trim()).filter(Boolean);
  return a.length ? a : null;
}

function int(v: any, fallback: number): number {
  const n = parseInt(String(v ?? ""), 10);
  return Number.isFinite(n) ? n : fallback;
}

function page<T>(rows: T[], p: Params, limit: number, max: number) {
  const lim = Math.max(1, Math.min(int(p.limit, limit), max));
  const off = Math.max(0, int(p.offset, 0));
  return { total: rows.length, items: rows.slice(off, off + lim), limit: lim, offset: off };
}

type Key = [(r: Row) => any, "asc" | "desc", ("first" | "last")?, "text"?];

// ORDER BY with SQL's rules: ascending puts nulls last and descending first unless a key says otherwise.
function by(...keys: Key[]) {
  return (x: Row, y: Row) => {
    for (const [get, dir, nulls, text] of keys) {
      const a = get(x), b = get(y);
      if (nul(a) || nul(b)) {
        if (nul(a) && nul(b)) continue;
        const last = (nulls ?? (dir === "asc" ? "last" : "first")) === "last";
        return (nul(a) ? 1 : -1) * (last ? 1 : -1);
      }
      const c = text ? String(a).localeCompare(String(b)) : a < b ? -1 : a > b ? 1 : 0;
      if (c) return dir === "asc" ? c : -c;
    }
    return 0;
  };
}

// ------------------------------------------------------------------------------------------------ app filters
// scout/queries.py _where. Full-text search on the server also reads store descriptions; here it reads titles, studio,
// publisher, genre, tags and ids (descriptions are not in apps.json).
const hay = new WeakMap<Row, string>();
const haystack = (a: Row) => {
  let h = hay.get(a);
  if (h === undefined) {
    h = [a.title, a.developer, a.publisher, a.genre, a.bundle_id, a.store_id, ...(a.tags || []), ...(a.store_tags || [])]
      .filter(Boolean).join(" ").toLowerCase().replace(/_/g, " ");
    hay.set(a, h);
  }
  return h;
};

function matcher(p: Params): (a: Row) => boolean {
  const t: ((a: Row) => boolean)[] = [];
  const today = ymd(new Date());
  const q = (p.q || "").trim();
  if (q) {
    const ql = q.toLowerCase();
    const terms = ql.replace(/["()]/g, " ").split(/\s+/).filter((w) => w && w !== "or");
    const want = terms.filter((w) => !w.startsWith("-")).map((w) => w.replace(/_/g, " "));
    const not = terms.filter((w) => w.startsWith("-") && w.length > 1).map((w) => w.slice(1));
    t.push((a) => {
      const h = haystack(a);
      return (want.length > 0 && want.every((w) => h.includes(w)) && !not.some((w) => h.includes(w)))
        || lower(a.title).includes(ql) || a.store_id === q || a.bundle_id === q || lower(a.developer).includes(ql);
    });
  }
  const has = (v: any[] | null | undefined, x: string) => (v || []).includes(x);
  const plats = list(p.platform);
  if (plats) t.push((a) => plats.includes(a.platform));
  const type = p.type || "games";
  if (type === "games") t.push((a) => !!a.is_game);
  else if (type === "apps") t.push((a) => a.is_game === false);
  const genres = list(p.genre);
  if (genres) t.push((a) => genres.includes(String(a.genre)) || genres.includes(String(a.genre_id)));
  const tags = list(p.tags);
  if (tags) t.push((a) => tags.every((x) => has(a.tags, x)));
  const any = list(p.any_tags);
  if (any) t.push((a) => any.some((x) => has(a.tags, x)));
  const none = list(p.not_tags);
  if (none) t.push((a) => !none.some((x) => has(a.tags, x)));
  const offers = list(p.offer_tags);
  if (offers) t.push((a) => offers.every((x) => has(a.offer_tags, x)));
  const storeTags = list(p.store_tags);
  if (storeTags) t.push((a) => storeTags.some((x) => has(a.store_tags, x)));
  const cc = list(p.dev_country)?.map((c) => c.toUpperCase());
  if (cc) t.push((a) => cc.includes(a.developer_country));
  if (p.developer_id) t.push((a) => a.developer_id === int(p.developer_id, -1));
  if (p.publisher_id) t.push((a) => a.publisher_id === int(p.publisher_id, -1));
  if (p.publisher) t.push((a) => a.publisher_slug === p.publisher);
  if (yes(p.linked_publisher)) t.push((a) => !nul(a.publisher_id));
  if (yes(p.starred_studios)) t.push((a) => !!a.developer_starred || !nul(a.publisher_id));
  if (p.released_from) t.push((a) => !nul(a.released_at) && day(a.released_at)! >= p.released_from);
  if (p.released_to) t.push((a) => !nul(a.released_at) && day(a.released_at)! <= p.released_to);
  if (p.released_within_days) {
    const from = daysAgo(int(p.released_within_days, 0));
    t.push((a) => !nul(a.released_at) && day(a.released_at)! >= from && day(a.released_at)! <= today);
  }
  if (yes(p.upcoming)) t.push((a) => !nul(a.released_at) && day(a.released_at)! > today);
  if (p.updated_within_days) {
    const from = Date.now() - int(p.updated_within_days, 0) * DAY;
    t.push((a) => (time(a.store_updated_at) ?? -Infinity) >= from);
  }
  if (p.inactive_days) {
    const before = Date.now() - int(p.inactive_days, 0) * DAY;
    t.push((a) => (time(a.store_updated_at) ?? Infinity) < before);
  }
  const installs = (a: Row) => a.installs_exact ?? a.installs_min;
  const ranges: [string, (a: Row) => any, boolean][] = [
    ["min_installs", installs, true], ["max_installs", installs, false], ["min_ratings", (a) => a.rating_count, true],
    ["max_ratings", (a) => a.rating_count, false], ["min_rating", (a) => a.rating, true], ["max_rating", (a) => a.rating, false],
    ["min_price", (a) => a.price, true], ["max_price", (a) => a.price, false], ["max_rank", (a) => a.best_rank, false],
  ];
  for (const [key, get, min] of ranges) {
    if (nul(p[key]) || p[key] === "") continue;
    const limit = Number(p[key]);
    t.push((a) => { const v = get(a); return !nul(v) && (min ? Number(v) >= limit : Number(v) <= limit); });
  }
  if (yes(p.has_video)) t.push((a) => !nul(a.video_url));
  if (p.status) t.push((a) => a.status === p.status);
  const sdks = list(p.sdk);
  if (sdks) t.push((a) => sdks.some((s) => has(a.sdks, s)));
  if (p.engine) t.push((a) => lower(a.engine).includes(p.engine.toLowerCase()));
  if (p.counterpart === "both") t.push((a) => !nul(a.counterpart_id));
  else if (p.counterpart === "single") t.push((a) => nul(a.counterpart_id));
  if (yes(p.charting)) {
    const from = Date.now() - 3 * DAY;
    t.push((a) => (time(a.last_chart_at) ?? -Infinity) > from);
  }
  const ids = list(p.app_ids)?.map((x) => int(x, -1));
  if (ids) t.push((a) => ids.includes(a.id));
  if (p.list_id) t.push(() => false); // watchlists are not in the online version
  return (a) => t.every((f) => f(a));
}

function sorter(sort: string, q: string) {
  const today = ymd(new Date());
  if (sort === "relevance" && q) {
    const ql = q.toLowerCase();
    const score = (a: Row) => { const t = lower(a.title); return t === ql ? 4 : t.startsWith(ql) ? 3 : t.includes(ql) ? 2 : 1; };
    return by([score, "desc"], [(a) => a.rating_count, "desc", "last"]);
  }
  const sorts: Record<string, (x: Row, y: Row) => number> = {
    released: by([(a) => (nul(a.released_at) ? null : day(a.released_at)! > today), "asc", "last"],
      [(a) => day(a.released_at), "desc", "last"], [(a) => a.id, "desc"]),
    release_soon: by([(a) => day(a.released_at), "asc", "last"], [(a) => a.id, "asc"]),
    updated: by([(a) => time(a.store_updated_at), "desc", "last"]),
    first_seen: by([(a) => time(a.first_seen_at), "desc"]),
    installs: by([(a) => a.installs_exact, "desc", "last"], [(a) => a.installs_min, "desc", "last"]),
    ratings: by([(a) => a.rating_count, "desc", "last"]),
    rating: by([(a) => a.rating, "desc", "last"]),
    rank: by([(a) => a.best_rank, "asc", "last"]),
    title: by([(a) => a.title, "asc", "last", "text"]),
    gain_7d: by([(a) => a.gain_7d, "desc", "last"]),
  };
  return sorts[sort] || sorts.released;
}

async function searchApps(p: Params, limit = 50, max = 500) {
  const { list: all } = await apps();
  const rows = all.filter(matcher(p)).sort(sorter(p.sort || (p.q ? "relevance" : "released"), (p.q || "").trim()));
  return page(rows, p, limit, max);
}

async function dayCounts(p: Params, dir: "asc" | "desc", limit?: number) {
  const { list: all } = await apps();
  const keep = matcher(p);
  const m = new Map<string, Row>();
  for (const a of all) {
    if (!keep(a)) continue;
    const k = `${day(a.released_at)}|${a.platform}`;
    const r = m.get(k);
    if (r) r.n += 1;
    else m.set(k, { day: day(a.released_at), platform: a.platform, n: 1 });
  }
  const rows = [...m.values()].sort(by([(r) => r.day, dir]));
  return limit ? rows.slice(0, limit) : rows;
}

// ------------------------------------------------------------------------------------------------ pages
async function feedNew(p: Params) {
  const upcoming = p.days === "upcoming";
  const n = upcoming ? 0 : Math.max(1, /^\d+$/.test(p.days || "") ? Number(p.days) : 7);
  const q: Params = { ...p, sort: p.sort || (upcoming ? "release_soon" : "released") };
  if (upcoming) q.upcoming = "true";
  else q.released_within_days = String(n);
  delete q.days;
  const res = await searchApps(q, 60);
  const byDay = upcoming ? await dayCounts(q, "asc", 300) : await dayCounts(q, "desc");
  const { list: all } = await apps();
  const today = ymd(new Date());
  return { ...res, by_day: byDay, upcoming_total: all.filter((a) => a.is_game && !nul(a.released_at) && day(a.released_at)! > today).length };
}

async function eventsFeed(kinds: string[], p: Params, limit: number) {
  const keep = matcher(p);
  const { byId } = await apps();
  const since = p.since_days ? Date.now() - int(p.since_days, 0) * DAY : null;
  const rows: Row[] = [];
  for (const e of await events()) {
    if (!kinds.includes(e.kind) || (since !== null && !((time(e.occurred_at) ?? 0) > since))) continue;
    const a = byId.get(e.id);
    if (a && keep(a)) rows.push({ ...a, ...e });
  }
  const { total, items } = page(rows, p, limit, 500);
  return { total, items };
}

async function chartFile(platform: string, country: string, chart: string, category: string) {
  return load(`charts/${platform}.${country}.${chart}.${category}.json`).catch(() => null);
}

async function topChart(p: Params) {
  const platform = p.platform || "ios";
  const f = await chartFile(platform, p.country || "us", p.chart || "top_free", p.category || "6014");
  if (!f) return { run: null, items: [] };
  const ids: number[] = f.runs[String(f.run.id)] || [];
  const prev: number[] | null = f.previous ? f.runs[String(f.previous)] || [] : null;
  const prevRank = new Map<number, number>((prev || []).map((id, i) => [id, i + 1]));
  const rows = ids.slice(0, int(p.limit, 200)).map((id, i) => {
    const pr = prevRank.get(id) ?? null;
    return { id, rank: i + 1, prev_rank: pr, delta: pr ? pr - (i + 1) : null, is_new: !!prev && pr === null };
  });
  return { run: f.run, previous_at: f.previous_at, items: await fill(rows) };
}

async function movers(p: Params) {
  const f = await chartFile(p.platform || "ios", p.country || "us", p.chart || "top_free", p.category || "6014");
  const empty = { climbers: [], fallers: [], new: [], dropped: [] };
  if (!f) return { ...empty, note: "no chart data yet" };
  const w = f.movers?.[p.hours ? `${int(p.hours, 6)}h` : String(int(p.days, 1))];
  if (!w) return { ...empty, captured_at: f.run.captured_at, note: ONE_CAPTURE };
  const now: number[] = f.runs[String(f.run.id)] || [], then: number[] = f.runs[String(w.run)] || [];
  const rNow = new Map<number, number>(now.map((id, i) => [id, i + 1]));
  const rThen = new Map<number, number>(then.map((id, i) => [id, i + 1]));
  const { byId } = await apps();
  const moves = [...rNow].filter(([id]) => rThen.has(id) && byId.has(id))
    .map(([id, rank]) => ({ ...byId.get(id), rank, prev_rank: rThen.get(id)!, delta: rThen.get(id)! - rank }));
  return {
    captured_at: f.run.captured_at, compared_to: w.compared_to, partial: w.partial,
    climbers: moves.filter((m) => m.delta > 0).sort((a, b) => b.delta - a.delta).slice(0, 40),
    fallers: moves.filter((m) => m.delta < 0).sort((a, b) => a.delta - b.delta).slice(0, 40),
    new: now.filter((id) => !rThen.has(id) && byId.has(id)).map((id) => ({ ...byId.get(id), rank: rNow.get(id) })).slice(0, 40),
    dropped: then.filter((id) => !rNow.has(id) && byId.has(id)).map((id) => ({ ...byId.get(id), prev_rank: rThen.get(id) })).slice(0, 40),
  };
}

async function searchDevs(p: Params, limit = 50) {
  const q = (p.q || "").trim(), ql = q.toLowerCase();
  const plats = list(p.platform), cc = list(p.country)?.map((c) => c.toUpperCase());
  const rows = (await devs()).filter((d) =>
    (!q || lower(d.name).includes(ql) || d.store_dev_id === q || lower(d.website).includes(ql))
    && (!plats || plats.includes(d.platform)) && (!cc || cc.includes(d.country))
    && (!yes(p.starred) || d.starred) && (!yes(p.watched) || d.watched)
    && (!p.publisher_id || d.publisher_id === int(p.publisher_id, -1)) && (!yes(p.linked) || !nul(d.publisher_id))
    && (["false", "0"].includes(p.games_only) || d.is_game_dev));
  const order = { name: by([(d) => d.name, "asc", "last", "text"]), recent: by([(d) => day(d.last_release), "desc", "last"]) }[p.sort]
    || by([(d) => d.game_count, "desc"]);
  const { total, items } = page(rows.sort(order), p, limit, 500);
  return { total, items };
}

async function app(id: number) {
  const b = await appBundle(id);
  return { ...b.detail, google_day: (await meta()).google_ads?.day ?? null };
}

async function developer(id: number) {
  const m = await meta();
  const d = (await load(`dev/${Math.floor(id / m.dev_shard)}.json`).catch(() => ({})))[String(id)];
  if (!d) throw new ApiError(404, "developer not found");
  const { list: all } = await apps();
  return { ...d, google_day: m.google_ads?.day ?? null, apps: all.filter((a) => a.developer_id === id).sort(by([(a) => day(a.released_at), "desc", "last"])) };
}

const NOT_MECHANICS = new Set(["puzzle", "hybrid_casual", "hyper_casual", "midcore"]);

async function similar(id: number) {
  const b = await appBundle(id);
  const { list: all } = await apps();
  const store = new Set<string>((b.detail.extra?.similar || []).map((x: Row) => x.store_id).filter(Boolean));
  const mech = new Set<string>((b.detail.tags || []).filter((t: string) => !t.startsWith("theme_") && !NOT_MECHANICS.has(t)));
  const rows: Row[] = [];
  for (const a of all) {
    if (a.id === id || !a.is_game) continue;
    const overlap = new Set((a.tags || []).filter((t: string) => mech.has(t))).size;
    const says = store.has(a.store_id);
    if (overlap > 0 || says) rows.push({ ...a, overlap, store_says_similar: says });
  }
  return rows.sort(by([(r) => r.store_says_similar, "desc"], [(r) => r.overlap, "desc"], [(r) => r.rating_count, "desc", "last"])).slice(0, 24);
}

async function compare(p: Params) {
  const ids = (p.ids || "").split(",").map((x) => x.trim()).filter((x) => /^\d+$/.test(x)).slice(0, 4).map(Number);
  const since = daysAgo(180);
  const out: Row[] = [];
  for (const id of ids) {
    const b = await appBundle(id).catch(() => null);
    if (b) out.push({ ...b.detail, history: b.history.filter((h: Row) => day(h.day)! >= since), ranks: b.ranks.filter((r: Row) => r.country === "us") });
  }
  return out;
}

async function byKey(platform: string, storeId: string) {
  const { list: all } = await apps();
  const hits = all.filter((a) => a.platform === platform && (a.store_id === storeId || a.bundle_id === storeId))
    .sort((x, y) => Number(y.store_id === storeId) - Number(x.store_id === storeId));
  if (!hits.length) throw new ApiError(404, "not tracked");
  return { id: hits[0].id };
}

async function globalSearch(p: Params) {
  const q = (p.q || "").trim(), ql = q.toLowerCase();
  if (q.length < 2) return { apps: [], developers: [], publishers: [] };
  const pubs: Row[] = await load("publishers.json");
  return {
    apps: (await searchApps({ q, type: "all" }, 8)).items,
    developers: (await searchDevs({ q, games_only: "false" }, 6)).items,
    publishers: pubs.filter((x) => lower(x.name).includes(ql) || lower(x.slug).includes(ql)).slice(0, 5).map((x) => ({ slug: x.slug, name: x.name })),
  };
}

async function overview() {
  const o = await load("overview.json");
  return {
    ...o, chart: { ...o.chart, items: await fill(o.chart?.items) }, grossing: { ...o.grossing, items: await fill(o.grossing?.items) },
    installs: await fill(o.installs), transfers: await fill(o.transfers),
  };
}

async function steam() {
  const s = await load("steam.json");
  const out: Row = {};
  for (const [k, v] of Object.entries<any>(s)) {
    out[k] = Array.isArray(v) ? await fill(v) : v && Array.isArray(v.items) ? { ...v, items: await fill(v.items) } : v;
  }
  return out;
}

// Creatives get their game's columns from apps.json, as the server's join does.
async function withGame(rows: Row[]): Promise<Row[]> {
  const { byId } = await apps();
  return rows.map((c) => {
    const a = byId.get(c.app_id);
    return { ...c, app_title: a?.title ?? null, app_platform: a?.platform ?? null, app_store_id: a?.store_id ?? null, app_icon: a?.icon_url ?? null };
  });
}

const adLibrary = once(async () => {
  const d = await load("ads.json");
  return { rows: await withGame(rowsOf(d)), about: { coverage: d.coverage, per_game: d.per_game, new_days: d.new_days } };
});

// A game's page also shows the ads of its version on the other store (queries.ads).
async function gameAds(id: number): Promise<Row[]> {
  const own = await appBundle(id);
  const other = own.detail.counterpart ? await appBundle(own.detail.counterpart.id).catch(() => null) : null;
  return withGame([...(own.ads || []), ...(other?.ads || [])]);
}

const perDay = (c: Row) => (nul(c.impressions_gain) || !c.gain_since ? null
  : c.impressions_gain / Math.max(1, Math.round((Date.parse(day(c.fetched_at)!) - Date.parse(c.gain_since)) / DAY)));
const AD_SORTS: Record<string, Key[]> = {
  views: [[(c) => c.impressions, "desc", "last"], [(c) => day(c.last_seen), "desc", "last"], [(c) => c.id, "desc"]],
  growth: [[perDay, "desc", "last"], [(c) => c.impressions, "desc", "last"], [(c) => c.id, "desc"]],
  newest: [[(c) => day(c.first_seen), "desc", "last"], [(c) => c.impressions, "desc", "last"], [(c) => c.id, "desc"]],
};

async function ads(p: Params) {
  const library = await adLibrary();
  const ql = (p.q || "").trim().toLowerCase();
  const since = p.days ? daysAgo(int(p.days, 30)) : null;
  const rows = (p.app_id ? await gameAds(int(p.app_id, -1)) : library.rows).filter((c) =>
    (!p.network || c.network === p.network) && (!p.format || c.format === p.format) && (!p.source || c.source === p.source)
    && (!p.status || c.status === p.status) && (!p.country || (c.countries || []).includes(p.country))
    && (!since || (c.first_seen && day(c.first_seen)! >= since)) && (!yes(p.playable) || !!c.playable_url) && (!yes(p.linked) || !nul(c.app_id))
    && (!ql || [c.advertiser, c.title, c.body, c.app_title].some((v) => lower(v).includes(ql))));
  const { total, items } = page(rows.sort(by(...(AD_SORTS[p.sort] || AD_SORTS.views))), p, 60, 200);
  return { total, items, ...library.about };
}

// The list has no details; they are in the bundle of the ad's game.
async function oneAd(id: number) {
  const row = (await adLibrary()).rows.find((c) => c.id === id);
  if (!row) throw new ApiError(404, "ad not found");
  const full = row.app_id ? (await gameAds(row.app_id).catch(() => [])).find((c) => c.id === id) : null;
  return full || row;
}

// ------------------------------------------------------------------------------------------------ ads on Google
// queries.google_companies and google_company. The files name a company's games by app id.
const googleList = once(async () => rowsOf(await load<Columnar>("google-ads.json")));
const GOOGLE_SORTS: Record<string, Key[]> = {
  running: [[(c) => c.running, "desc"], [(c) => c.views_min, "desc"], [(c) => c.id, "asc"]],
  new: [[(c) => c.new, "desc"], [(c) => c.running, "desc"], [(c) => c.id, "asc"]],
  growth: [[(c) => c.new - c.new_before, "desc"], [(c) => c.new, "desc"], [(c) => c.id, "asc"]],
  play: [[(c) => c.play_views, "desc"], [(c) => c.running, "desc"], [(c) => c.id, "asc"]],
  started: [[(c) => c.first_day, "desc"], [(c) => c.running, "desc"], [(c) => c.id, "asc"]],
};

async function withGames(rows: Row[]): Promise<Row[]> {
  const { byId } = await apps();
  return rows.map((c) => ({ ...c, games: (c.games || []).map((id: number) => byId.get(id)).filter(Boolean) }));
}

async function googleCompanies(p: Params) {
  const about = (await meta()).google_ads;
  const ql = (p.q || "").trim().toLowerCase();
  const { list: all } = await apps();
  const named = new Set(ql ? all.filter((a) => a.is_game && lower(a.title).includes(ql)).map((a) => a.developer_id) : []);
  const since = p.days && about ? new Date(Date.parse(about.day) - int(p.days, 30) * DAY).toISOString().slice(0, 10) : null;
  const rows = (await googleList()).filter((c) =>
    (!ql || [c.name, c.legal_name, ...c.studios.map((d: Row) => d.name)].some((v) => lower(v).includes(ql)) || c.studios.some((d: Row) => named.has(d.id)))
    && (!p.country || c.countries.includes(p.country.toUpperCase())) && (!since || c.first_day > since) && (!yes(p.linked) || c.studios.length > 0));
  const { total, items } = page(rows.sort(by(...(GOOGLE_SORTS[p.sort] || GOOGLE_SORTS.running))), p, 50, 200);
  return { total, items: await withGames(items), about };
}

async function googleCompany(id: string) {
  const c = (await load(`google/${id.slice(4, 6)}.json`).catch(() => ({})))[id];
  if (!c) throw new ApiError(404, "company not found");
  return (await withGames([c]))[0];
}

async function xrayList(p: Params) {
  const d = await load("xray.json");
  const sdks = list(p.sdk), ql = (p.q || "").trim().toLowerCase();
  const rows = (d.items as Row[]).filter((r) =>
    (!sdks || (r.sdks || []).some((s: string) => sdks.includes(s))) && (!p.engine || lower(r.engine).includes(p.engine.toLowerCase()))
    && (!p.app_id || r.app_id === int(p.app_id, -1)) && (!p.status || r.status === p.status)
    && (!ql || [r.package, r.title].some((v) => lower(v).includes(ql))));
  const { total, items } = page(rows, p, 50, 200);
  return { total, items, integrations: d.integrations, extractor_ready: false, queued: 0 };
}

async function me() {
  const m = await meta().catch(() => ({} as Row));
  return { id: 0, username: "online", role: "viewer", open: true, static: true, csrf: "", data_at: m.generated_at, collected_at: m.last_collection };
}

// ------------------------------------------------------------------------------------------------ routes
type Handler = (m: RegExpMatchArray, p: Params) => any;

const ROUTES: [RegExp, Handler][] = [
  [/^\/api\/auth\/me$/, () => me()],
  [/^\/api\/overview$/, () => overview()],
  [/^\/api\/search$/, (_, p) => globalSearch(p)],
  [/^\/api\/apps$/, (_, p) => searchApps(p, 50)],
  [/^\/api\/apps\/by-key\/([^/]+)\/(.+)$/, (m) => byKey(m[1], decodeURIComponent(m[2]))],
  [/^\/api\/apps\/(\d+)$/, (m) => app(+m[1])],
  [/^\/api\/apps\/(\d+)\/history$/, async (m, p) => {
    const b = await appBundle(+m[1]);
    const since = daysAgo(int(p.days, 365));
    return { daily: b.history.filter((h: Row) => day(h.day)! >= since), ranks: b.ranks, more_ranks: b.more_ranks || 0 };
  }],
  [/^\/api\/apps\/(\d+)\/timeline$/, (m) => appBundle(+m[1]).then((b) => b.timeline)],
  [/^\/api\/apps\/(\d+)\/reviews$/, async (m, p) => {
    const b = await appBundle(+m[1]);
    const r = p.rating ? int(p.rating, 0) : null;
    return { items: b.reviews.items.filter((x: Row) => r === null || x.rating === r).slice(0, int(p.limit, 100)), distribution: b.reviews.distribution };
  }],
  [/^\/api\/apps\/(\d+)\/similar$/, (m) => similar(+m[1])],
  [/^\/api\/compare$/, (_, p) => compare(p)],
  [/^\/api\/developers$/, (_, p) => searchDevs(p)],
  [/^\/api\/developers\/(\d+)$/, (m) => developer(+m[1])],
  [/^\/api\/publishers$/, () => load("publishers.json")],
  [/^\/api\/publishers\/([^/]+)$/, async (m) => {
    const d = await load(`publisher/${m[1]}.json`).catch(() => { throw new ApiError(404, "publisher not found"); });
    return { ...d, recent_launches: await fill(d.recent_launches) };
  }],
  [/^\/api\/transfers$/, (_, p) => eventsFeed(["developer_change"], { ...p, type: p.type || "all" }, 100)],
  [/^\/api\/charts\/options$/, () => load("charts/options.json")],
  [/^\/api\/charts$/, (_, p) => topChart(p)],
  [/^\/api\/charts\/movers$/, (_, p) => movers(p)],
  [/^\/api\/charts\/installs$/, async (_, p) => {
    const days = [3, 7, 14, 30].includes(int(p.days, 7)) ? int(p.days, 7) : 7;
    const f = await load(`installs/${days}.json`);
    return { items: (await fill(f.items)).slice(0, int(p.limit, 100)), days };
  }],
  [/^\/api\/feeds\/new$/, (_, p) => feedNew(p)],
  [/^\/api\/feeds\/events$/, (_, p) => eventsFeed((p.kinds ?? "version_update").split(",").filter(Boolean), { ...p, type: p.type || "games" }, 100)],
  [/^\/api\/radar$/, (_, p) => load(p.day ? `radar/${p.day.slice(0, 10)}.json` : "radar/latest.json")],
  [/^\/api\/pulse$/, (_, p) => load(`pulse/${[14, 30, 90].includes(int(p.days, 30)) ? int(p.days, 30) : 30}.json`)],
  [/^\/api\/opportunities$/, (_, p) => load(`opportunities/${p.kind || "tag_combo"}.json`)],
  [/^\/api\/catalog$/, () => load("catalog.json")],
  [/^\/api\/steam$/, () => steam()],
  [/^\/api\/showcase$/, async (_, p) => {
    const res = await searchApps({ ...p, sort: p.sort || "rank" }, 48);
    const s = await load("showcase.json");
    const items = res.items.map((a) => ({ ...a, screenshots: s.items[a.id]?.screenshots || [], header_url: s.items[a.id]?.header_url ?? null }));
    return { ...res, items, ideas: s.ideas };
  }],
  [/^\/api\/ads$/, (_, p) => ads(p)],
  [/^\/api\/ads\/(\d+)$/, (m) => oneAd(+m[1])],
  [/^\/api\/google-ads$/, (_, p) => googleCompanies(p)],
  [/^\/api\/google-ads\/(\w+)$/, (m) => googleCompany(m[1])],
  [/^\/api\/xray$/, (_, p) => xrayList(p)],
  [/^\/api\/xray\/(\d+)$/, (m) => load(`xray/${m[1]}.json`)],
  [/^\/api\/ai\/status$/, () => ({ provider: "none", ready: false, reason: READ_ONLY })],
  [/^\/api\/ai\/ideas$/, async (_, p) => ((await load("ideas.json")) as Row[]).filter((i) => !yes(p.starred) || i.starred)],
  [/^\/api\/ai\/runs$/, () => []],
  [/^\/api\/admin\/health$/, () => load("health.json")],
  [/^\/api\/(lists|saved-searches|keys)$/, () => []],
  [/^\/api\/alerts\/rules$/, () => ({ rules: [], kinds: {} })],
  [/^\/api\/alerts\/events$/, () => ({ items: [], unread: 0 })],
];

export async function staticApi(path: string, method: string): Promise<any> {
  if (method !== "GET") throw new ApiError(403, READ_ONLY);
  const url = new URL(path, window.location.origin);
  const p: Params = {};
  for (const k of new Set(url.searchParams.keys())) p[k] = url.searchParams.getAll(k).join(",");
  for (const [re, handler] of ROUTES) {
    const m = url.pathname.match(re);
    if (m) return handler(m, p);
  }
  throw new ApiError(404, READ_ONLY);
}
