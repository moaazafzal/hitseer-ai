import { useMemo } from "react";
import { Link } from "react-router-dom";
import { Chart, pivot } from "../components/Chart";
import { AppTable, AppTitle, Card, Empty, ErrorBox, Markdown, Notice, Page, Spinner, Stat, Tag, ago, fmtCompact, fmtDate, fmtInt, useApi } from "../components/ui";

export function Overview() {
  const q = useApi<any>("/api/overview", { refetch: 120000 });
  const d = q.data;
  const rel = useMemo(() => (d ? pivot(d.pulse, "day", "platform", "n", ["ios", "android", "steam"]) : null), [d]);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Page title="Overview"><ErrorBox error={q.error} /></Page>;
  const c = d.counts;
  const picks = d.radar?.picks || [];
  return (
    <Page title="Overview" subtitle="Live view of what the collectors found. Every number links to its source rows.">
      {c.snapshot_days < 7 && (
        <Notice>Collection started recently ({c.snapshot_days} day{c.snapshot_days === 1 ? "" : "s"} of history). Movers, install gains and momentum scores fill in over the first 1–2 weeks.</Notice>
      )}
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
        <Stat label="Games tracked" value={fmtCompact(c.games)} sub={`${fmtInt(c.ios)} iOS · ${fmtInt(c.android)} Android · ${fmtInt(c.steam)} Steam`} to="/search" />
        <Stat label="New today" value={fmtInt(c.new_today)} sub={`${fmtInt(c.new_yesterday)} yesterday`} to="/new?days=1" />
        <Stat label="New (7 days)" value={fmtInt(c.new_7d)} sub={c.upcoming ? `${fmtInt(c.upcoming)} upcoming pre-orders` : undefined} to="/new?days=7" />
        <Stat label="Updates today" value={fmtInt(c.updates_today)} to="/updates" />
        <Stat label="Transfers (7 days)" value={fmtInt(c.transfers_7d)} to="/transfers" />
        <Stat label="Studios" value={fmtCompact(c.developers)} sub={`${fmtInt(c.linked_studios)} linked to publishers`} to="/studios" />
        <Stat label="Ad creatives" value={fmtCompact(c.ads)} to="/ads" />
        <Stat label="Chart runs (24 h)" value={fmtInt(c.chart_runs_24h)} sub={`${fmtInt(c.queue_pending)} apps queued`} to="/health" />
      </div>
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title={<Link to="/radar" className="hover:text-accent">Daily Radar · {fmtDate(d.radar?.day)}</Link>} className="lg:col-span-1">
          {d.radar?.summary ? <div className="text-[13px]"><Markdown text={d.radar.summary} /></div> : (
            <div className="text-[13px] mb-2">
              <div className="text-ink-2">{fmtInt(d.radar?.stats?.total)} new mobile games so far. This day's AI digest is written once it is over (19:30 radar the next day).</div>
              {d.digest?.summary && (
                <details className="mt-2">
                  <summary className="cursor-pointer link">Latest digest · {fmtDate(d.digest.day)}</summary>
                  <div className="mt-1"><Markdown text={d.digest.summary} /></div>
                </details>
              )}
            </div>
          )}
          <div className="space-y-2 mt-3">
            {picks.length === 0 && <Empty title="No picks yet" />}
            {picks.map((p: any) => (
              <div key={p.app_id} className="border border-line rounded-lg p-2">
                <AppTitle r={{ ...p, id: p.app_id }} />
                <div className="text-[12px] text-ink-2 mt-1">{(p.reasons || []).join(" · ") || "New release"}</div>
              </div>
            ))}
          </div>
        </Card>
        <Card title="Game releases per day (14 days)" className="lg:col-span-2" actions={<span className="text-[12px] text-ink-2">days before collection started are undercounted</span>}>
          {rel && rel.x.length ? <Chart kind="bar" stack x={rel.x} series={rel.series} height={280} /> : <Empty title="No releases recorded yet" />}
        </Card>
      </div>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title={<Link to="/charts?chart=top_free" className="hover:text-accent">US Top Free Games</Link>} actions={<span className="text-ink-2 text-[12px]">{ago(d.chart?.run?.captured_at)}</span>}>
          <AppTable items={d.chart?.items || []} lead={["rank", "delta"]} cols={["ratings"]} actions={false} />
        </Card>
        <Card title={<Link to="/charts?chart=top_grossing" className="hover:text-accent">US Top Grossing Games</Link>} actions={<span className="text-ink-2 text-[12px]">{ago(d.grossing?.run?.captured_at)}</span>}>
          <AppTable items={d.grossing?.items || []} lead={["rank", "delta"]} cols={["ratings"]} actions={false} />
        </Card>
      </div>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title={<Link to="/movers?tab=installs" className="hover:text-accent">Android install gains (7 days)</Link>}>
          <AppTable items={d.installs || []} cols={["gain", "installs"]} actions={false}
            empty={<Empty title="Needs a few days of history" note="Google Play publishes exact install counters; gains appear once two daily snapshots exist." />} />
        </Card>
        <Card title={<Link to="/transfers" className="hover:text-accent">Recent ownership transfers</Link>}>
          {(d.transfers || []).length === 0 ? <Empty title="No transfers detected yet" note="A transfer shows up when an app we track changes developer account." /> : (
            <div className="space-y-2">
              {d.transfers.map((t: any) => (
                <div key={t.event_id} className="flex items-center justify-between gap-3">
                  <AppTitle r={t} />
                  <div className="text-[12px] text-ink-2 text-right">{t.old?.name} → <span className="text-ink">{t.new?.name}</span><div>{fmtDate(t.occurred_at)}</div></div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
      {d.radar?.stats?.tags?.length > 0 && (
        <Card title="Mechanics in today's launches">
          <div className="flex flex-wrap gap-2">{d.radar.stats.tags.map(([t, n]: [string, number]) => <span key={t} className="inline-flex items-center gap-1"><Tag t={t} /><span className="text-ink-2 text-[12px]">{n}</span></span>)}</div>
        </Card>
      )}
    </Page>
  );
}
