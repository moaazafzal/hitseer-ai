import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { api } from "../api";
import { BRAND, STATIC } from "../brand";

// ------------------------------------------------------------------ formatting
export const fmtInt = (n: any) => (n === null || n === undefined || n === "" ? "–" : Number(n).toLocaleString("en-US"));
export const fmtCompact = (n: any) => {
  if (n === null || n === undefined || n === "") return "–";
  const v = Number(n);
  if (Math.abs(v) >= 1e9) return (v / 1e9).toFixed(v >= 1e10 ? 0 : 1) + "B";
  if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(v >= 1e7 ? 0 : 1) + "M";
  if (Math.abs(v) >= 1e3) return (v / 1e3).toFixed(v >= 1e4 ? 0 : 1) + "K";
  return String(v);
};
export const fmtDate = (s: any) => (s ? String(s).slice(0, 10) : "–");
export const fmtDateTime = (s: any) => (s ? new Date(s).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : "–");
export const ago = (s: any) => {
  if (!s) return "–";
  const d = (Date.now() - new Date(s).getTime()) / 1000;
  if (d < 90) return "just now";
  if (d < 3600) return `${Math.round(d / 60)} min ago`;
  if (d < 86400 * 2) return `${Math.round(d / 3600)} h ago`;
  return `${Math.round(d / 86400)} days ago`;
};
export const tagLabel = (t: string) => t.replace(/^theme_/, "").replace(/_/g, " ");

// ------------------------------------------------------------------ primitives
export function Card({ title, actions, children, className = "", pad = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={`bg-surface border border-line rounded-xl min-w-0 ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-4 pt-3 pb-2">
          <h2 className="font-semibold text-[15px]">{title}</h2>
          <div className="flex flex-wrap items-center gap-2">{actions}</div>
        </header>
      )}
      <div className={pad ? "px-4 pb-4" : ""}>{children}</div>
    </section>
  );
}

export function Page({ title, subtitle, actions, children }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  useEffect(() => { if (typeof title === "string") document.title = `${title} · ${BRAND}`; }, [title]);
  return (
    <div className="p-5 max-w-[1500px] mx-auto space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[22px] font-semibold leading-tight">{title}</h1>
          {subtitle && <p className="text-ink-2 mt-1 max-w-3xl">{subtitle}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

export function Button({ children, onClick, kind = "default", type = "button", disabled, title, small }: { children: ReactNode; onClick?: () => void; kind?: "default" | "primary" | "ghost" | "danger"; type?: "button" | "submit"; disabled?: boolean; title?: string; small?: boolean }) {
  const base = `inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border font-medium transition disabled:opacity-50 disabled:cursor-not-allowed ${small ? "px-2 py-1 text-[12px]" : "px-3 py-1.5 text-[13px]"}`;
  const k = {
    default: "bg-surface border-line hover:bg-surface-2",
    primary: "bg-accent border-transparent text-white hover:opacity-90",
    ghost: "border-transparent hover:bg-surface-2",
    danger: "bg-surface border-line text-bad hover:bg-surface-2",
  }[kind];
  return <button type={type} className={`${base} ${k}`} onClick={onClick} disabled={disabled} title={title}>{children}</button>;
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={`bg-surface border border-line rounded-lg px-2.5 py-1.5 text-[13px] outline-none focus:border-accent ${props.className || ""}`} />;
}

export function Select({ value, onChange, options, className = "", title }: { value: any; onChange: (v: string) => void; options: (string | [string, string])[]; className?: string; title?: string }) {
  return (
    <select title={title} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={`bg-surface border border-line rounded-lg px-2 py-1.5 text-[13px] outline-none focus:border-accent ${className}`}>
      {options.map((o) => (Array.isArray(o) ? <option key={o[0]} value={o[0]}>{o[1]}</option> : <option key={o} value={o}>{o}</option>))}
    </select>
  );
}

export function Badge({ children, tone = "neutral", title, wrap = false }: { children: ReactNode; tone?: "neutral" | "accent" | "good" | "bad" | "warn"; title?: string; wrap?: boolean }) {
  const t = {
    neutral: "bg-surface-2 text-ink-2",
    accent: "bg-[color-mix(in_srgb,var(--accent)_15%,transparent)] text-accent",
    good: "bg-[color-mix(in_srgb,var(--good)_15%,transparent)] text-good",
    bad: "bg-[color-mix(in_srgb,var(--bad)_15%,transparent)] text-bad",
    warn: "bg-[color-mix(in_srgb,#f2a600_18%,transparent)] text-[#a86f00] dark:text-[#f2b84a]",
  }[tone];
  // wrap: long unbroken values (Android permission names) break inside the badge instead of running off a phone screen
  return <span title={title} className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[11px] font-medium ${wrap ? "max-w-full [overflow-wrap:anywhere]" : "whitespace-nowrap"} ${t}`}>{children}</span>;
}

export function PlatformBadge({ p }: { p: string }) {
  const label = { ios: "iOS", android: "Android", steam: "Steam" }[p] || p;
  return <Badge tone="neutral">{label}</Badge>;
}

export function Tag({ t, to = true }: { t: string; to?: boolean }) {
  const el = <span className="inline-flex rounded-md bg-surface-2 px-1.5 py-0.5 text-[11px] text-ink-2 hover:text-ink whitespace-nowrap">{tagLabel(t)}</span>;
  return to ? <Link to={`/search?tags=${encodeURIComponent(t)}`}>{el}</Link> : el;
}

export function Icon({ src, size = 36, rounded = "rounded-lg" }: { src?: string; size?: number; rounded?: string }) {
  if (!src) return <div className={`bg-surface-2 ${rounded} shrink-0`} style={{ width: size, height: size }} />;
  return <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" className={`${rounded} shrink-0 object-cover border border-line`} style={{ width: size, height: size }} />;
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return <div className="flex items-center gap-2 text-ink-2 py-6 justify-center"><span className="h-4 w-4 rounded-full border-2 border-line border-t-accent animate-spin" />{label}…</div>;
}

export function Empty({ title, note, children }: { title: string; note?: ReactNode; children?: ReactNode }) {
  return (
    <div className="text-center py-10 px-4">
      <div className="font-medium">{title}</div>
      {note && <div className="text-ink-2 mt-1 max-w-xl mx-auto">{note}</div>}
      {children && <div className="mt-3">{children}</div>}
    </div>
  );
}

export function ErrorBox({ error }: { error: any }) {
  if (!error) return null;
  return <div className="rounded-lg border border-line bg-surface p-3 text-bad">{String(error.message || error)}</div>;
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "warn" }) {
  return <div className={`rounded-lg border px-3 py-2 text-[13px] ${tone === "warn" ? "border-[#f2a60066] bg-[color-mix(in_srgb,#f2a600_8%,transparent)]" : "border-line bg-surface-2"}`}>{children}</div>;
}

export function Stat({ label, value, sub, to }: { label: string; value: ReactNode; sub?: ReactNode; to?: string }) {
  const inner = (
    <div className="bg-surface border border-line rounded-xl px-4 py-3 h-full hover:border-accent/40 transition">
      <div className="text-ink-2 text-[12px]">{label}</div>
      <div className="text-[24px] font-semibold mt-0.5">{value}</div>
      {sub && <div className="text-ink-2 text-[12px] mt-0.5">{sub}</div>}
    </div>
  );
  return to ? <Link to={to}>{inner}</Link> : inner;
}

export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="flex flex-wrap gap-1 border-b border-line">
      {tabs.map(([k, label]) => (
        <button key={k} onClick={() => onChange(k)} className={`px-3 py-2 text-[13px] -mb-px border-b-2 ${value === k ? "border-accent text-ink font-medium" : "border-transparent text-ink-2 hover:text-ink"}`}>{label}</button>
      ))}
    </div>
  );
}

export function Pager({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange: (o: number) => void }) {
  if (!total || total <= limit) return total ? <div className="text-ink-2 text-[12px] py-2">{fmtInt(total)} results</div> : null;
  return (
    <div className="flex items-center justify-between py-2 text-[12px] text-ink-2">
      <span>{fmtInt(offset + 1)}–{fmtInt(Math.min(offset + limit, total))} of {fmtInt(total)}</span>
      <div className="flex gap-2">
        <Button small disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>Previous</Button>
        <Button small disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>Next</Button>
      </div>
    </div>
  );
}

export function Delta({ v, invert = false }: { v: number | null | undefined; invert?: boolean }) {
  if (v === null || v === undefined) return <span className="text-ink-2">–</span>;
  if (v === 0) return <span className="text-ink-2">0</span>;
  const up = invert ? v < 0 : v > 0;
  return <span className={up ? "text-good" : "text-bad"}>{v > 0 ? "▲" : "▼"} {fmtInt(Math.abs(v))}</span>;
}

export function Markdown({ text }: { text: string }) {
  const html = DOMPurify.sanitize(marked.parse(text || "", { async: false }) as string);
  return <div className="prose-scout" dangerouslySetInnerHTML={{ __html: html }} />;
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {rows.filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => (
        <div key={k} className="contents"><dt className="text-ink-2">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>
      ))}
    </dl>
  );
}

export function ExportLinks({ path }: { path: string }) {
  if (STATIC) return null; // CSV and Excel files are built by the server
  const sep = path.includes("?") ? "&" : "?";
  return (
    <div className="flex gap-1">
      <a className="text-[12px] px-2 py-1 rounded-md border border-line hover:bg-surface-2" href={`${path}${sep}format=csv`}>CSV</a>
      <a className="text-[12px] px-2 py-1 rounded-md border border-line hover:bg-surface-2" href={`${path}${sep}format=xlsx`}>Excel</a>
    </div>
  );
}

// ------------------------------------------------------------------ add to list
type ListTarget = { appId?: number; developerId?: number; publisherId?: number };

// Watchlists live in the full app's database; the online version has none.
export function AddToList(props: ListTarget) {
  return STATIC ? null : <AddToListMenu {...props} />;
}

function AddToListMenu({ appId, developerId, publisherId }: ListTarget) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  const qc = useQueryClient();
  const lists = useQuery({ queryKey: ["/api/lists"], queryFn: () => api<any[]>("/api/lists"), enabled: open });
  const add = useMutation({
    mutationFn: async (listId: number) => api(`/api/lists/${listId}/items`, { body: { app_id: appId, developer_id: developerId, publisher_id: publisherId } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["/api/lists"] }); setOpen(false); },
  });
  const create = useMutation({
    mutationFn: async () => {
      const r = await api<{ id: number }>("/api/lists", { body: { name: name || "Watchlist", kind: "watchlist" } });
      return api(`/api/lists/${r.id}/items`, { body: { app_id: appId, developer_id: developerId, publisher_id: publisherId } });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["/api/lists"] }); setOpen(false); setName(""); },
  });
  useEffect(() => {
    const h = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);
  return (
    <div className="relative inline-block" ref={ref}>
      <Button small onClick={() => setOpen(!open)} title="Add to a watchlist">＋ List</Button>
      {open && (
        <div className="absolute right-0 z-30 mt-1 w-60 rounded-lg border border-line bg-surface shadow-lg p-2 space-y-1">
          {lists.isLoading && <div className="text-ink-2 text-[12px] p-1">Loading…</div>}
          {(lists.data || []).map((l) => (
            <button key={l.id} onClick={() => add.mutate(l.id)} className="w-full text-left px-2 py-1 rounded-md hover:bg-surface-2 text-[13px]">
              {l.name} <span className="text-ink-2 text-[11px]">({l.items})</span>
            </button>
          ))}
          <div className="flex gap-1 pt-1 border-t border-line">
            <Input placeholder="New list name" value={name} onChange={(e) => setName(e.target.value)} className="flex-1 min-w-0" />
            <Button small kind="primary" onClick={() => create.mutate()}>Add</Button>
          </div>
          {(add.error || create.error) && <div className="text-bad text-[12px]">{String((add.error || create.error as any)?.message)}</div>}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ app table
export type Col = { key: string; label: string; render?: (r: any) => ReactNode; className?: string };

export function AppTitle({ r, size = 32 }: { r: any; size?: number }) {
  return (
    <div className="flex items-center gap-2.5 min-w-0">
      <Icon src={r.icon_url || r.app_icon} size={size} />
      <div className="min-w-0">
        <Link to={`/apps/${r.id ?? r.app_id}`} className="font-medium hover:text-accent line-clamp-1">{r.title || r.app_title}</Link>
        <div className="text-[12px] text-ink-2 flex items-center gap-1.5 min-w-0">
          <PlatformBadge p={r.platform || r.app_platform} />
          {r.developer_id ? <Link to={`/studios/${r.developer_id}`} className="truncate hover:text-ink">{r.developer}</Link> : <span className="truncate">{r.developer}</span>}
          {r.publisher && <Badge tone="accent">{r.publisher}</Badge>}
        </div>
      </div>
    </div>
  );
}

export const COLS: Record<string, Col> = {
  rank: { key: "rank", label: "#", className: "w-10 tabular", render: (r) => <span className="font-semibold">{r.rank}</span> },
  delta: { key: "delta", label: "Δ", className: "w-14 tabular", render: (r) => (r.is_new ? <Badge tone="accent">new</Badge> : <Delta v={r.delta} />) },
  genre: { key: "genre", label: "Genre", render: (r) => <span className="text-ink-2">{r.genre}</span> },
  tags: { key: "tags", label: "Tags", render: (r) => <div className="flex flex-wrap gap-1 max-w-[260px]">{(r.tags || []).filter((t: string) => t !== "puzzle").slice(0, 4).map((t: string) => <Tag key={t} t={t} />)}</div> },
  released: {
    key: "released_at", label: "Released", className: "tabular whitespace-nowrap",
    // Pre-orders carry their announced release date: mark it instead of passing it off as a release.
    render: (r) => (r.released_at && String(r.released_at).slice(0, 10) > new Date().toISOString().slice(0, 10)
      ? <span title="Announced release date (pre-order / coming soon)">{fmtDate(r.released_at)} <span className="text-[11px] text-ink-2">upcoming</span></span>
      : fmtDate(r.released_at)),
  },
  updated: { key: "store_updated_at", label: "Updated", className: "tabular whitespace-nowrap", render: (r) => fmtDate(r.store_updated_at) },
  rating: { key: "rating", label: "Rating", className: "tabular", render: (r) => (r.rating ? `${Number(r.rating).toFixed(1)} ★` : "–") },
  ratings: { key: "rating_count", label: "Ratings", className: "tabular", render: (r) => fmtCompact(r.rating_count) },
  installs: { key: "installs_exact", label: "Installs", className: "tabular", render: (r) => (r.installs_exact ? <span title="exact Google Play counter">{fmtCompact(r.installs_exact)}</span> : r.installs_label ? <span className="text-ink-2">{r.installs_label}</span> : "–") },
  best_rank: { key: "best_rank", label: "Best rank", className: "tabular", render: (r) => (r.best_rank ? `#${r.best_rank}` : "–") },
  country: { key: "developer_country", label: "Studio", render: (r) => <span className="text-ink-2">{r.developer_country || "–"}</span> },
  gain: { key: "gain", label: "Install gain", className: "tabular", render: (r) => <span className="text-good">+{fmtCompact(r.gain)}{r.gain_pct ? ` (${Number(r.gain_pct).toFixed(1)}%)` : ""}</span> },
};

export function AppTable({ items, cols = ["genre", "tags", "released", "ratings", "installs", "best_rank"], lead = [], actions = true, empty }: { items: any[]; cols?: string[]; lead?: string[]; actions?: boolean; empty?: ReactNode }) {
  if (!items?.length) return <>{empty ?? <Empty title="Nothing here yet" note="The collectors add data every hour; check Data health for progress." />}</>;
  const columns = [...lead, "title", ...cols].map((k) => (k === "title" ? { key: "title", label: "App" } : COLS[k])).filter(Boolean) as Col[];
  return (
    <div className="overflow-x-auto scrollbar-thin">
      <table className="w-full text-[13px]">
        <thead>
          <tr className="text-left text-ink-2 border-b border-line">
            {columns.map((c) => <th key={c.key} className={`py-2 pr-3 font-medium ${c.className || ""}`}>{c.label}</th>)}
            {actions && <th className="w-20" />}
          </tr>
        </thead>
        <tbody>
          {items.map((r, i) => (
            <tr key={`${r.id}-${i}`} className="border-b border-line last:border-0 hover:bg-surface-2/60">
              {columns.map((c) => (
                <td key={c.key} className={`py-2 pr-3 align-middle ${c.className || ""}`}>{c.key === "title" ? <AppTitle r={r} /> : c.render ? c.render(r) : r[c.key]}</td>
              ))}
              {actions && <td className="py-2 text-right"><AddToList appId={r.id} /></td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function useApi<T = any>(path: string | null, opts: { refetch?: number } = {}) {
  return useQuery({ queryKey: [path], queryFn: () => api<T>(path as string), enabled: !!path, refetchInterval: opts.refetch });
}
