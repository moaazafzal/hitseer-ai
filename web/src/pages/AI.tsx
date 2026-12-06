import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { Badge, Button, Card, Empty, ErrorBox, Input, Markdown, Notice, Page, Select, Spinner, Tag, ago, fmtDateTime, useApi } from "../components/ui";
import { BRAND, STATIC } from "../brand";

function AiStatus() {
  const s = useApi<any>("/api/ai/status");
  if (!s.data) return null;
  return s.data.ready ? null : <Notice tone="warn">AI is off: {s.data.reason}. Install Claude Code and log in (<code>claude</code>), or set SCOUT_AI_PROVIDER=ollama.</Notice>;
}

// ------------------------------------------------------------------------ playground
const EXAMPLES = [
  "Which sorting / organize games launched in the last 14 days, and which of them are already charting?",
  "What did Voodoo and Homa studios launch this month? Group by mechanic.",
  "Compare the top 5 US grossing puzzle games: release date, rating count, IAP range, last update.",
  "Which Android games gained the most installs this week, and what tags do they share?",
  "List studios from Turkey that released a game in the last 30 days, with their best chart rank.",
];

export function Playground() {
  const [question, setQuestion] = useState("");
  const qc = useQueryClient();
  const ask = useMutation({ mutationFn: (q: string) => api<any>("/api/ai/ask", { body: { question: q } }), onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/ai/runs?kind=ask&limit=20"] }) });
  const runs = useApi<any[]>("/api/ai/runs?kind=ask&limit=20");
  const [openRun, setOpenRun] = useState<number | null>(null);
  const run = useApi<any>(openRun ? `/api/ai/runs/${openRun}` : null);
  return (
    <Page title="AI Playground" subtitle={`Ask questions in plain words. Claude (your local Claude Code login) answers by querying the ${BRAND} database through its read-only MCP tools.`}>
      <AiStatus />
      <Card>
        <form className="space-y-2 pt-3" onSubmit={(e) => { e.preventDefault(); if (question.trim()) ask.mutate(question.trim()); }}>
          <textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={3} placeholder="Ask about games, studios, publishers, charts, trends…" className="w-full bg-surface border border-line rounded-lg px-3 py-2 text-[14px] outline-none focus:border-accent" />
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" kind="primary" disabled={ask.isPending}>{ask.isPending ? "Thinking… (usually 20–90 s)" : "Ask"}</Button>
            {EXAMPLES.map((x) => <button type="button" key={x} onClick={() => setQuestion(x)} className="text-[12px] text-ink-2 hover:text-accent border border-line rounded-full px-2 py-0.5">{x.slice(0, 48)}…</button>)}
          </div>
        </form>
      </Card>
      {ask.error && <ErrorBox error={ask.error} />}
      {ask.data && (
        <Card title="Answer" actions={<span className="text-[12px] text-ink-2">{ask.data.model} · {ask.data.turns} steps</span>}>
          {ask.data.status === "done" ? <Markdown text={ask.data.text} /> : <ErrorBox error={ask.data.error || ask.data.status} />}
        </Card>
      )}
      <Card title="Earlier questions">
        {(runs.data || []).length === 0 ? <div className="text-ink-2 text-[13px]">None yet.</div> : (
          <div className="divide-y divide-line">
            {runs.data!.map((r) => (
              <div key={r.id} className="py-2">
                <button className="text-left w-full" onClick={() => setOpenRun(openRun === r.id ? null : r.id)}>
                  <div className="flex justify-between gap-2"><span className="font-medium">{r.input?.question}</span><span className="text-[12px] text-ink-2 whitespace-nowrap">{ago(r.created_at)} <Badge tone={r.status === "done" ? "good" : r.status === "failed" ? "bad" : "neutral"}>{r.status}</Badge></span></div>
                </button>
                {openRun === r.id && (run.isLoading ? <Spinner /> : run.data && <div className="mt-2 text-[13px]">{run.data.output ? <Markdown text={run.data.output} /> : <span className="text-bad">{run.data.error}</span>}</div>)}
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card title="Use it from Claude Code, Codex or any MCP client">
        <div className="text-[13px] space-y-2">
          <p>{BRAND} is also an MCP server with 29 read-only tools (the same 15 names as AppBird's MCP, plus publishers, transfers, opportunities, radar, install movers and read-only SQL). Add it to Claude Code:</p>
          <pre className="bg-surface-2 rounded-lg p-3 text-[12px] overflow-auto">claude mcp add hitseer -s user -- {"<repo>"}/.venv/bin/python -m scout mcp</pre>
          <p className="text-ink-2">See Settings & API for the exact path and REST examples.</p>
        </div>
      </Card>
    </Page>
  );
}

// ------------------------------------------------------------------------ idea lab
function IdeaCard({ i }: { i: any }) {
  const qc = useQueryClient();
  const upd = useMutation({ mutationFn: (body: any) => api(`/api/ai/ideas/${i.id}`, { method: "PATCH", body }), onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/ai/ideas"] }) });
  const b = i.body || {};
  return (
    <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <Link to={`/ideas/${i.id}`} className="font-semibold text-[15px] hover:text-accent">{i.title}</Link>
        <div className="flex gap-1">
          {STATIC ? (i.starred && <span title="Starred">★</span>) : <>
            <Button small kind="ghost" onClick={() => upd.mutate({ starred: !i.starred })} title="Star">{i.starred ? "★" : "☆"}</Button>
            <Button small kind="ghost" onClick={() => upd.mutate({ in_showcase: !i.in_showcase })} title="Pin to Showcase">{i.in_showcase ? "📌" : "Pin"}</Button>
          </>}
        </div>
      </div>
      <div className="text-[13px]">{i.pitch}</div>
      {b.core_loop && <div className="text-[12px] text-ink-2"><b className="text-ink">Loop:</b> {b.core_loop}</div>}
      {b.why_now && <div className="text-[12px] text-ink-2"><b className="text-ink">Why now:</b> {b.why_now}</div>}
      <div className="flex flex-wrap gap-1">{(i.tags || []).map((t: string) => <Tag key={t} t={t} to={false} />)}</div>
      <div className="flex items-center justify-between text-[12px] text-ink-2"><span>{(i.references_ || []).length} market references</span>{i.has_gdd ? <Badge tone="good">GDD written</Badge> : null}</div>
    </div>
  );
}

export function Ideas() {
  const qc = useQueryClient();
  const [form, setForm] = useState({ focus: "", platform: "", count: "5", constraints: "" });
  const [starred, setStarred] = useState(false);
  const ideas = useApi<any[]>(`/api/ai/ideas${starred ? "?starred=true" : ""}`);
  const gen = useMutation({
    mutationFn: () => api<any>("/api/ai/ideas", { body: { ...form, count: Number(form.count) } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: [`/api/ai/ideas${starred ? "?starred=true" : ""}`] }),
  });
  return (
    <Page title="Idea Lab" subtitle="Original game ideas generated from today's evidence: hot mechanic pairs, niche gaps, momentum, risers and publisher launches. Each idea cites the games behind it.">
      {!STATIC && <AiStatus />}
      {!STATIC && <Card title="Generate ideas">
        <form className="grid md:grid-cols-[1fr_150px_90px_1.4fr_auto] gap-2" onSubmit={(e) => { e.preventDefault(); gen.mutate(); }}>
          <Input placeholder="Focus (e.g. sorting puzzle, idle, cozy)" value={form.focus} onChange={(e) => setForm({ ...form, focus: e.target.value })} />
          <Select value={form.platform} onChange={(v) => setForm({ ...form, platform: v })} options={[["", "iOS + Android"], ["ios", "iOS"], ["android", "Android"]]} />
          <Select value={form.count} onChange={(v) => setForm({ ...form, count: v })} options={["3", "5", "8", "10"]} />
          <Input placeholder="Constraints (team, weeks, engine…)" value={form.constraints} onChange={(e) => setForm({ ...form, constraints: e.target.value })} />
          <Button type="submit" kind="primary" disabled={gen.isPending}>{gen.isPending ? "Generating… (≈30–90 s)" : "Generate"}</Button>
        </form>
        {gen.error && <div className="mt-2"><ErrorBox error={gen.error} /></div>}
        {gen.data && gen.data.status !== "done" && <div className="mt-2"><ErrorBox error={gen.data.error || gen.data.status} /></div>}
      </Card>}
      <div className="flex items-center gap-2"><label className="text-[13px] text-ink-2 flex items-center gap-1"><input type="checkbox" checked={starred} onChange={(e) => setStarred(e.target.checked)} /> starred only</label></div>
      {ideas.isLoading ? <Spinner /> : (ideas.data || []).length === 0 ? <Card><Empty title="No ideas yet" note="Generate a first batch above." /></Card> : (
        <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">{ideas.data!.map((i) => <IdeaCard key={i.id} i={i} />)}</div>
      )}
    </Page>
  );
}

export function IdeaDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const ideas = useApi<any[]>("/api/ai/ideas");
  const idea = (ideas.data || []).find((x) => String(x.id) === id);
  const gddRun = useApi<any>(idea?.gdd_run_id ? `/api/ai/runs/${idea.gdd_run_id}` : null);
  const gdd = useMutation({ mutationFn: () => api<any>(`/api/ai/ideas/${id}/gdd`, { method: "POST" }), onSuccess: () => qc.invalidateQueries() });
  if (ideas.isLoading) return <Spinner />;
  if (!idea) return <Page title="Idea"><Empty title="Idea not found" /></Page>;
  const b = idea.body || {};
  const text = gdd.data?.text || gddRun.data?.output;
  return (
    <Page title={idea.title} subtitle={idea.pitch} actions={!STATIC && <Button kind="primary" disabled={gdd.isPending} onClick={() => gdd.mutate()}>{gdd.isPending ? "Writing GDD… (2–6 min)" : text ? "Rewrite GDD" : "Write GDD"}</Button>}>
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Concept" className="lg:col-span-2">
          <div className="space-y-2 text-[13px]">
            {[["Core loop", b.core_loop], ["Twist", b.twist], ["Theme", b.theme], ["Why now", b.why_now], ["Monetisation", b.monetization], ["Scope", b.scope]].filter(([, v]) => v).map(([k, v]) => <div key={k as string}><b>{k}:</b> {v as string}</div>)}
            {b.mechanics?.length > 0 && <div><b>Mechanics:</b> {b.mechanics.join(", ")}</div>}
            {b.risks?.length > 0 && <div><b>Risks:</b><ul className="list-disc ml-5">{b.risks.map((r: string) => <li key={r}>{r}</li>)}</ul></div>}
          </div>
        </Card>
        <Card title="Market references">
          {(idea.references_ || []).length === 0 ? <div className="text-ink-2 text-[13px]">None.</div> : idea.references_.map((r: any, k: number) => (
            <div key={k} className="py-1 text-[13px] border-b border-line last:border-0">{r.app_id ? <Link className="link" to={`/apps/${r.app_id}`}>{r.title}</Link> : r.title}{r.why && <div className="text-[12px] text-ink-2">{r.why}</div>}</div>
          ))}
        </Card>
      </div>
      {gdd.error && <ErrorBox error={gdd.error} />}
      {gdd.data && gdd.data.status !== "done" && <ErrorBox error={gdd.data.error || gdd.data.status} />}
      <Card title="Game design document" actions={gddRun.data && <span className="text-[12px] text-ink-2">{fmtDateTime(gddRun.data.created_at)}</span>}>
        {text ? <Markdown text={text} /> : <Empty title="No GDD yet" note="Claude reads the referenced games in the database, then writes a full GDD with KPIs, monetisation and a 6-week plan." />}
      </Card>
    </Page>
  );
}
