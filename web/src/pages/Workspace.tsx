import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { AppTable, Badge, Button, Card, Empty, ErrorBox, Input, Page, Select, Spinner, ago, fmtDateTime, useApi } from "../components/ui";

// ------------------------------------------------------------------------ lists
export function Lists() {
  const qc = useQueryClient();
  const q = useApi<any[]>("/api/lists");
  const [name, setName] = useState("");
  const [kind, setKind] = useState("watchlist");
  const add = useMutation({ mutationFn: () => api("/api/lists", { body: { name, kind } }), onSuccess: () => { qc.invalidateQueries({ queryKey: ["/api/lists"] }); setName(""); } });
  return (
    <Page title="Watchlists" subtitle="Watchlists, bookmarks and collections of games, studios and publishers. Watched games are refreshed first and can drive alerts.">
      <Card title="New list">
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (name) add.mutate(); }}>
          <Input placeholder="List name" value={name} onChange={(e) => setName(e.target.value)} className="w-64" />
          <Select value={kind} onChange={setKind} options={[["watchlist", "Watchlist"], ["bookmarks", "Bookmarks"], ["collection", "Collection"]]} />
          <Button type="submit" kind="primary">Create</Button>
        </form>
      </Card>
      {q.isLoading ? <Spinner /> : (q.data || []).length === 0 ? <Card><Empty title="No lists yet" note="Use ＋ List on any game or studio, or create one above." /></Card> : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {q.data!.map((l) => (
            <Link key={l.id} to={`/lists/${l.id}`} className="bg-surface border border-line rounded-xl p-4 hover:border-accent/50">
              <div className="font-semibold">{l.name}</div>
              <div className="text-[12px] text-ink-2 mt-1">{l.kind} · {l.items} items</div>
            </Link>
          ))}
        </div>
      )}
    </Page>
  );
}

export function ListDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const q = useApi<any>(`/api/lists/${id}`);
  const del = useMutation({ mutationFn: () => api(`/api/lists/${id}`, { method: "DELETE" }), onSuccess: () => { qc.invalidateQueries({ queryKey: ["/api/lists"] }); nav("/lists"); } });
  const rm = useMutation({ mutationFn: (itemId: number) => api(`/api/lists/${id}/items/${itemId}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: [`/api/lists/${id}`] }) });
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="List"><ErrorBox error={q.error} /></Page>;
  const l = q.data;
  const itemFor = (appId: number) => l.items.find((i: any) => i.app_id === appId)?.id;
  return (
    <Page title={l.name} subtitle={`${l.kind} · ${l.items.length} items`} actions={<>
      <Link to={`/alerts?list_id=${l.id}`} className="text-[13px] px-3 py-1.5 rounded-lg border border-line">Alert me on changes</Link>
      <Link to={`/compare?ids=${l.apps.slice(0, 4).map((a: any) => a.id).join(",")}`} className="text-[13px] px-3 py-1.5 rounded-lg border border-line">Compare first 4</Link>
      <Button kind="danger" onClick={() => { if (confirm("Delete this list?")) del.mutate(); }}>Delete list</Button>
    </>}>
      <Card title={`Games (${l.apps.length})`}>
        {l.apps.length === 0 ? <Empty title="No games in this list" /> : (
          <div>
            <AppTable items={l.apps} cols={["genre", "updated", "ratings", "installs", "best_rank"]} actions={false} />
            <div className="flex flex-wrap gap-1 mt-2">{l.apps.map((a: any) => <Button key={a.id} small kind="ghost" onClick={() => rm.mutate(itemFor(a.id))}>remove {a.title.slice(0, 18)}</Button>)}</div>
          </div>
        )}
      </Card>
      {l.developers.length > 0 && <Card title="Studios">{l.developers.map((d: any) => <div key={d.item_id} className="flex justify-between py-1 text-[13px]"><Link className="link" to={`/studios/${d.id}`}>{d.name}</Link><Button small kind="ghost" onClick={() => rm.mutate(d.item_id)}>remove</Button></div>)}</Card>}
      {l.publishers.length > 0 && <Card title="Publishers">{l.publishers.map((p: any) => <div key={p.item_id} className="flex justify-between py-1 text-[13px]"><Link className="link" to={`/publishers/${p.slug}`}>{p.name}</Link><Button small kind="ghost" onClick={() => rm.mutate(p.item_id)}>remove</Button></div>)}</Card>}
    </Page>
  );
}

// ------------------------------------------------------------------------ saved searches
export function Saved() {
  const qc = useQueryClient();
  const q = useApi<any[]>("/api/saved-searches");
  const del = useMutation({ mutationFn: (sid: number) => api(`/api/saved-searches/${sid}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/saved-searches"] }) });
  return (
    <Page title="Saved Searches" subtitle="Re-run a filter set in one click, or get an alert when a new game matches it.">
      <Card>
        {q.isLoading ? <Spinner /> : (q.data || []).length === 0 ? <Empty title="No saved searches" note="Use “Save search” on App Search or New Releases." /> : (
          <div className="divide-y divide-line">
            {q.data!.map((s) => (
              <div key={s.id} className="py-2 flex flex-wrap items-center gap-3">
                <Link className="font-medium hover:text-accent" to={`/search?${new URLSearchParams(s.params)}`}>{s.name}</Link>
                <span className="text-[12px] text-ink-2 flex-1">{Object.entries(s.params).map(([k, v]) => `${k}=${v}`).join(" · ")}</span>
                <Link className="text-[12px] link" to={`/alerts?saved_search_id=${s.id}`}>alert on new matches</Link>
                <Button small kind="ghost" onClick={() => del.mutate(s.id)}>Delete</Button>
              </div>
            ))}
          </div>
        )}
      </Card>
    </Page>
  );
}

// ------------------------------------------------------------------------ alerts
const KIND_HELP: Record<string, string> = {
  watchlist_any: "Any change to games in a list (update, rename, price, transfer, removal, milestone, icon, screenshots).",
  app_update: "New versions of games in a list.",
  transfer: "Ownership transfers (all games, or only a list).",
  developer_new_app: "New games from watched / starred studios (or a list of studios).",
  saved_search: "New games that match a saved search.",
  installs_milestone: "Google Play install bucket crossed (all games, or a list).",
  rank_move: "A game from a list enters the top N of any tracked chart.",
  new_ad: "New ad creatives for games in a list.",
};

export function Alerts() {
  const qc = useQueryClient();
  const sp = new URLSearchParams(location.search);
  const rules = useApi<any>("/api/alerts/rules");
  const events = useApi<any>("/api/alerts/events?limit=100");
  const lists = useApi<any[]>("/api/lists");
  const saved = useApi<any[]>("/api/saved-searches");
  const [form, setForm] = useState<any>({
    name: "", kind: sp.get("saved_search_id") ? "saved_search" : "watchlist_any", list_id: sp.get("list_id") || "", saved_search_id: sp.get("saved_search_id") || "",
    top_n: "10", inapp: true, macos: true, webhook: false, webhook_url: "",
  });
  const save = useMutation({
    mutationFn: () => api("/api/alerts/rules", { body: {
      name: form.name || KIND_HELP[form.kind].split(".")[0], kind: form.kind,
      params: { ...(form.list_id ? { list_id: Number(form.list_id) } : {}), ...(form.saved_search_id ? { saved_search_id: Number(form.saved_search_id) } : {}), ...(form.kind === "rank_move" ? { top_n: Number(form.top_n) } : {}) },
      channels: [form.inapp && "inapp", form.macos && "macos", form.webhook && "webhook"].filter(Boolean), webhook_url: form.webhook ? form.webhook_url : null,
    } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/alerts/rules"] }),
  });
  const del = useMutation({ mutationFn: (rid: number) => api(`/api/alerts/rules/${rid}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/alerts/rules"] }) });
  const read = useMutation({ mutationFn: () => api("/api/alerts/events/read", { method: "POST" }), onSuccess: () => qc.invalidateQueries() });
  const needsList = ["watchlist_any", "app_update", "rank_move", "new_ad"].includes(form.kind);
  const optList = ["transfer", "installs_milestone", "developer_new_app"].includes(form.kind);
  return (
    <Page title="Alerts" subtitle="Rules are checked every 10 minutes. Delivery: in the app, as a macOS notification, or to a webhook (Slack, Discord, your own).">
      <div className="grid lg:grid-cols-[420px_1fr] gap-4">
        <div className="space-y-4">
          <Card title="New rule">
            <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
              <Select value={form.kind} onChange={(v) => setForm({ ...form, kind: v })} className="w-full" options={Object.keys(KIND_HELP).map((k) => [k, k.replace(/_/g, " ")] as [string, string])} />
              <div className="text-[12px] text-ink-2">{KIND_HELP[form.kind]}</div>
              <Input placeholder="Rule name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="w-full" />
              {(needsList || optList) && <Select value={form.list_id} onChange={(v) => setForm({ ...form, list_id: v })} className="w-full" options={[["", needsList ? "Pick a list…" : "All games"], ...(lists.data || []).map((l: any) => [String(l.id), l.name] as [string, string])]} />}
              {form.kind === "saved_search" && <Select value={form.saved_search_id} onChange={(v) => setForm({ ...form, saved_search_id: v })} className="w-full" options={[["", "Pick a saved search…"], ...(saved.data || []).map((s: any) => [String(s.id), s.name] as [string, string])]} />}
              {form.kind === "rank_move" && <Select value={form.top_n} onChange={(v) => setForm({ ...form, top_n: v })} options={[["3", "Top 3"], ["10", "Top 10"], ["25", "Top 25"], ["50", "Top 50"], ["100", "Top 100"]]} />}
              <div className="flex flex-wrap gap-3 text-[13px]">
                <label className="flex items-center gap-1"><input type="checkbox" checked={form.inapp} onChange={(e) => setForm({ ...form, inapp: e.target.checked })} /> in app</label>
                <label className="flex items-center gap-1"><input type="checkbox" checked={form.macos} onChange={(e) => setForm({ ...form, macos: e.target.checked })} /> macOS notification</label>
                <label className="flex items-center gap-1"><input type="checkbox" checked={form.webhook} onChange={(e) => setForm({ ...form, webhook: e.target.checked })} /> webhook</label>
              </div>
              {form.webhook && <Input placeholder="https://hooks.slack.com/…" value={form.webhook_url} onChange={(e) => setForm({ ...form, webhook_url: e.target.value })} className="w-full" />}
              <Button type="submit" kind="primary" disabled={save.isPending || (needsList && !form.list_id) || (form.kind === "saved_search" && !form.saved_search_id)}>Create rule</Button>
              {save.error && <div className="text-bad text-[12px]">{String((save.error as any).message)}</div>}
            </form>
          </Card>
          <Card title="Rules">
            {(rules.data?.rules || []).length === 0 ? <div className="text-ink-2 text-[13px]">No rules yet.</div> : rules.data.rules.map((r: any) => (
              <div key={r.id} className="py-2 border-b border-line last:border-0 flex justify-between gap-2">
                <div><div className="font-medium text-[13px]">{r.name}</div><div className="text-[12px] text-ink-2">{r.kind.replace(/_/g, " ")} · {(r.channels || []).join(", ")} · checked {ago(r.last_checked_at)}</div></div>
                <Button small kind="ghost" onClick={() => del.mutate(r.id)}>Delete</Button>
              </div>
            ))}
          </Card>
        </div>
        <Card title="Inbox" actions={<Button small onClick={() => read.mutate()}>Mark all read</Button>}>
          {events.isLoading ? <Spinner /> : (events.data?.items || []).length === 0 ? <Empty title="No alerts yet" /> : (
            <div className="divide-y divide-line">
              {events.data.items.map((e: any) => (
                <div key={e.id} className="py-2 flex justify-between gap-3">
                  <div>
                    <div className="text-[13px]">{!e.read_at && <Badge tone="accent">new</Badge>} {e.link ? <Link className="hover:text-accent" to={e.link.startsWith("/apps/") && e.payload?.app_id ? `/apps/${e.payload.app_id}` : e.link}>{e.body}</Link> : e.body}</div>
                    <div className="text-[12px] text-ink-2">{e.title}{e.delivery?.webhook ? ` · webhook ${e.delivery.webhook}` : ""}</div>
                  </div>
                  <div className="text-[12px] text-ink-2 whitespace-nowrap">{fmtDateTime(e.created_at)}</div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </Page>
  );
}
