import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { Icon, PlatformBadge, ago, useApi } from "./ui";
import { BRAND, STATIC } from "../brand";

const NAV: [string, [string, string][]][] = [
  ["Discover", [["/", "Overview"], ["/radar", "Daily Radar"], ["/new", "New Releases"], ["/updates", "Updates"], ["/charts", "Top Charts"], ["/movers", "Movers"], ["/showcase", "Showcase"], ["/search", "App Search"]]],
  ["Studios", [["/studios", "Studios"], ["/publishers", "Publishers"], ["/transfers", "Transfers"]]],
  ["Market", [["/pulse", "Market Pulse"], ["/opportunities", "Opportunities"], ["/tags", "Tags & Genres"], ["/steam", "Steam"]]],
  ["Ads & Tech", [["/ads", "Ad Library"], ["/xray", "X-Ray"]]],
  ["AI", [["/ai", "Playground"], ["/ideas", "Idea Lab"]]],
  ["Workspace", [["/lists", "Watchlists"], ["/saved", "Saved Searches"], ["/alerts", "Alerts"], ["/compare", "Compare"]]],
  ["System", [["/health", "Data Health"], ["/settings", "Settings & API"]]],
];
// The online version is read-only: pages that write or need the full app stay out of its menu.
const ONLINE_HIDDEN = new Set(["/ai", "/lists", "/saved", "/alerts", "/settings"]);
const MENU = STATIC
  ? NAV.map(([group, items]) => [group, items.filter(([to]) => !ONLINE_HIDDEN.has(to))] as [string, [string, string][]]).filter(([, items]) => items.length > 0)
  : NAV;

function GlobalSearch() {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  const box = useRef<HTMLDivElement>(null);
  // The placeholder must fit the box: shorter on phones (the box is ~150-220 px wide there).
  const hint = () => innerWidth < 360 ? "Search games…" : innerWidth < 640 ? "Search games, studios…" : "Search games, studios, publishers…  (⌘K)";
  const [placeholder, setPlaceholder] = useState(hint);
  useEffect(() => { const f = () => setPlaceholder(hint()); addEventListener("resize", f); return () => removeEventListener("resize", f); }, []);
  useEffect(() => { const t = setTimeout(() => setDebounced(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const res = useApi(debounced.length >= 2 ? `/api/search?q=${encodeURIComponent(debounced)}` : null);
  useEffect(() => {
    const h = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const k = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key === "k") { e.preventDefault(); box.current?.querySelector("input")?.focus(); } };
    document.addEventListener("mousedown", h); document.addEventListener("keydown", k);
    return () => { document.removeEventListener("mousedown", h); document.removeEventListener("keydown", k); };
  }, []);
  const d = res.data;
  const go = (to: string) => { setOpen(false); setQ(""); nav(to); };
  return (
    <div className="relative w-full max-w-xl" ref={box}>
      <input
        value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
        onKeyDown={(e) => { if (e.key === "Enter" && q.trim()) go(`/search?q=${encodeURIComponent(q.trim())}`); }}
        placeholder={placeholder}
        className="w-full bg-surface-2 border border-line rounded-lg px-3 py-1.5 text-[13px] outline-none focus:border-accent"
      />
      {open && d && (d.apps.length > 0 || d.developers.length > 0 || d.publishers.length > 0) && (
        <div className="absolute z-40 mt-1 w-full rounded-lg border border-line bg-surface shadow-xl p-1 max-h-[70vh] overflow-auto">
          {d.apps.map((a: any) => (
            <button key={`a${a.id}`} onClick={() => go(`/apps/${a.id}`)} className="w-full flex items-center gap-2 px-2 py-1.5 rounded-md hover:bg-surface-2 text-left">
              <Icon src={a.icon_url} size={24} rounded="rounded-md" /><span className="flex-1 truncate">{a.title}</span><span className="text-ink-2 text-[12px] truncate max-w-[30%]">{a.developer}</span><PlatformBadge p={a.platform} />
            </button>
          ))}
          {d.developers.map((x: any) => (
            <button key={`d${x.id}`} onClick={() => go(`/studios/${x.id}`)} className="w-full flex items-center gap-2 px-2 py-1.5 rounded-md hover:bg-surface-2 text-left">
              <span className="text-ink-2 text-[11px] w-12">Studio</span><span className="flex-1 truncate">{x.name}</span><span className="text-ink-2 text-[12px]">{x.game_count} games</span>
            </button>
          ))}
          {d.publishers.map((x: any) => (
            <button key={`p${x.slug}`} onClick={() => go(`/publishers/${x.slug}`)} className="w-full flex items-center gap-2 px-2 py-1.5 rounded-md hover:bg-surface-2 text-left">
              <span className="text-ink-2 text-[11px] w-12">Publisher</span><span className="flex-1 truncate">{x.name}</span>
            </button>
          ))}
          <button onClick={() => go(`/search?q=${encodeURIComponent(q.trim())}`)} className="w-full px-2 py-1.5 rounded-md hover:bg-surface-2 text-left text-accent text-[12px]">All results for “{q.trim()}” →</button>
        </div>
      )}
    </div>
  );
}

export function Shell({ user, children }: { user: any; children: ReactNode }) {
  const [theme, setTheme] = useState(localStorage.getItem("scout-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const [menu, setMenu] = useState(false);
  const loc = useLocation();
  const qc = useQueryClient();
  const unread = useApi<any>(STATIC ? null : "/api/alerts/events?unread=true&limit=1", { refetch: 60000 });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("scout-theme", theme);
    // Phones colour their own bar with this; it follows the page background.
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", getComputedStyle(document.body).backgroundColor);
  }, [theme]);
  useEffect(() => { setMenu(false); window.scrollTo(0, 0); }, [loc.pathname]);
  const logout = async () => { await api("/api/auth/logout", { method: "POST" }); qc.clear(); window.dispatchEvent(new Event("scout:logout")); };
  return (
    <div className="min-h-full flex">
      <aside className={`${menu ? "fixed inset-0 z-50 block" : "hidden"} lg:block lg:static w-56 shrink-0 bg-surface border-r border-line`}>
        <div className="sticky top-0 h-screen overflow-y-auto scrollbar-thin py-3">
          <Link to="/" className="flex items-center gap-2 px-4 pb-3 font-semibold text-[15px]">
            <img src="/favicon.svg" alt="" className="h-6 w-6" />
            {BRAND}
          </Link>
          {MENU.map(([group, items]) => (
            <div key={group} className="mb-2">
              <div className="px-4 py-1 text-[11px] uppercase tracking-wide text-ink-2">{group}</div>
              {items.map(([to, label]) => (
                <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => `block mx-2 px-2.5 py-1.5 rounded-md text-[13px] ${isActive ? "bg-surface-2 text-ink font-medium" : "text-ink-2 hover:text-ink hover:bg-surface-2/60"}`}>
                  {label}
                  {to === "/alerts" && unread.data?.unread > 0 && <span className="ml-2 rounded-full bg-accent text-white text-[10px] px-1.5">{unread.data.unread}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </div>
      </aside>
      <div className="flex-1 min-w-0">
        <header className="sticky top-0 z-30 bg-page/90 backdrop-blur border-b border-line">
          <div className="flex items-center gap-3 px-5 py-2.5">
            <button className="lg:hidden px-2 py-1 rounded-md border border-line" onClick={() => setMenu(!menu)} aria-label="Menu">☰</button>
            <Link to="/" className="lg:hidden shrink-0" aria-label={`${BRAND} overview`}><img src="/favicon.svg" alt="" className="h-7 w-7" /></Link>
            <GlobalSearch />
            <div className="ml-auto flex items-center gap-2 text-[13px]">
              {!STATIC && <Link to="/alerts" className="px-2 py-1 rounded-md hover:bg-surface-2 whitespace-nowrap" title="Alerts">🔔{unread.data?.unread ? <span className="ml-1 text-accent font-semibold">{unread.data.unread}</span> : null}</Link>}
              <button className="px-2 py-1 rounded-md hover:bg-surface-2" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} title="Toggle dark mode">{theme === "dark" ? "☀︎" : "☾"}</button>
              {STATIC
                ? <span className="text-ink-2 hidden sm:inline whitespace-nowrap" title="Read-only online version: new data about every hour">read-only · updated {ago(user.collected_at)}</span>
                : <span className="text-ink-2 hidden sm:inline" title={user.open ? "Open access: no sign-in (SCOUT_OPEN_ACCESS)" : undefined}>{user.open ? "open access" : user.username} · {user.role}</span>}
              {!user.open && <button className="px-2 py-1 rounded-md hover:bg-surface-2 text-ink-2" onClick={logout}>Log out</button>}
            </div>
          </div>
        </header>
        <main>{children}</main>
      </div>
    </div>
  );
}
