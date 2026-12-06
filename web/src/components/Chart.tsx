import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts/core";
import { BarChart, LineChart } from "echarts/charts";
import { GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { fmtCompact } from "./ui";

echarts.use([LineChart, BarChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

export type Series = { name: string; data: (number | null)[]; slot?: number };

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function useTheme() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || "light");
  useEffect(() => {
    const obs = new MutationObserver(() => setTheme(document.documentElement.dataset.theme || "light"));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);
  return theme;
}

/**
 * Line or bar chart with the validated palette. Colour follows the series' fixed slot (never its rank),
 * one y-axis only, hairline grid, crosshair tooltip, legend only for 2+ series, and a table view.
 */
export function Chart({ kind = "line", x, series, height = 260, stack = false, invertY = false, yLabel, area = false, integer = true }: {
  kind?: "line" | "bar"; x: (string | number)[]; series: Series[]; height?: number; stack?: boolean; invertY?: boolean; yLabel?: string; area?: boolean; integer?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const theme = useTheme();
  const [table, setTable] = useState(false);
  const dataKey = JSON.stringify([kind, x, series, stack, invertY, yLabel, area, integer]);

  useEffect(() => {
    if (!ref.current || table) return;
    chart.current?.dispose();
    const c = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chart.current = c;
    const ink2 = css("--ink-2"), grid = css("--grid"), axis = css("--axis"), surface = css("--surface"), ink = css("--ink");
    const color = (s: Series, i: number) => css(`--s${(s.slot ?? i) % 8 + 1}`);
    c.setOption({
      animation: false,
      textStyle: { fontFamily: "system-ui, -apple-system, Segoe UI, sans-serif" },
      grid: { left: 8, right: 16, top: series.length > 1 ? 36 : 14, bottom: 8, containLabel: true },
      legend: series.length > 1 ? { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 4, textStyle: { color: ink2, fontSize: 12 } } : undefined,
      tooltip: {
        trigger: "axis", backgroundColor: surface, borderColor: grid, textStyle: { color: ink, fontSize: 12 },
        axisPointer: { type: kind === "bar" ? "shadow" : "line", lineStyle: { color: axis, width: 1 }, shadowStyle: { color: "rgba(127,127,127,0.08)" } },
        valueFormatter: (v: any) => (v === null || v === undefined ? "–" : Number(v).toLocaleString("en-US")),
      },
      xAxis: { type: "category", data: x, boundaryGap: kind === "bar", axisLine: { lineStyle: { color: axis } }, axisTick: { show: false }, axisLabel: { color: ink2, fontSize: 11, hideOverlap: true } },
      yAxis: {
        type: "value", inverse: invertY, name: yLabel, nameTextStyle: { color: ink2, fontSize: 11, align: "left" }, minInterval: integer ? 1 : undefined,
        min: invertY ? 1 : undefined, scale: !stack && kind === "line" && !invertY,
        splitLine: { lineStyle: { color: grid, width: 1 } }, axisLabel: { color: ink2, fontSize: 11, formatter: (v: number) => (invertY ? `#${v}` : fmtCompact(v)) },
      },
      series: series.map((s, i) => ({
        name: s.name, type: kind, data: s.data, stack: stack ? "total" : undefined, connectNulls: true,
        itemStyle: { color: color(s, i), borderRadius: kind === "bar" ? (stack && i < series.length - 1 ? 0 : [4, 4, 0, 0]) : undefined, borderColor: kind === "bar" && stack ? surface : undefined, borderWidth: kind === "bar" && stack ? 1 : 0 },
        lineStyle: { width: 2 }, showSymbol: x.length <= 2, symbolSize: 8, symbol: "circle",
        areaStyle: area ? { opacity: 0.12 } : undefined, barMaxWidth: 28, emphasis: { focus: "series" },
      })),
    });
    const ro = new ResizeObserver(() => c.resize());
    ro.observe(ref.current);
    return () => { ro.disconnect(); c.dispose(); chart.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataKey, theme, table]);

  return (
    <div>
      <div className="flex justify-end -mt-1 mb-1">
        <button className="text-[11px] text-ink-2 hover:text-ink" onClick={() => setTable(!table)}>{table ? "Chart" : "Table"}</button>
      </div>
      {table ? (
        <div className="overflow-auto scrollbar-thin" style={{ maxHeight: height + 40 }}>
          <div className="overflow-x-auto"><table className="w-full text-[12px] tabular">
            <thead><tr className="text-ink-2 text-left border-b border-line"><th className="py-1 pr-3 font-medium">{" "}</th>{series.map((s) => <th key={s.name} className="py-1 pr-3 font-medium">{s.name}</th>)}</tr></thead>
            <tbody>{x.map((xv, i) => <tr key={String(xv)} className="border-b border-line last:border-0"><td className="py-1 pr-3 text-ink-2">{xv}</td>{series.map((s) => <td key={s.name} className="py-1 pr-3">{s.data[i] === null || s.data[i] === undefined ? "–" : Number(s.data[i]).toLocaleString("en-US")}</td>)}</tr>)}</tbody>
          </table></div>
        </div>
      ) : (
        <div ref={ref} style={{ height }} role="img" aria-label={series.map((s) => s.name).join(", ")} />
      )}
    </div>
  );
}

const LABELS: Record<string, string> = { ios: "iOS", android: "Android", steam: "Steam" };

/** Pivot rows [{day, key, n}] into an x axis + one series per key (keys in a fixed order, so colours follow the entity). */
export function pivot(rows: any[], xKey: string, sKey: string, vKey: string, keys?: string[]) {
  const xs = Array.from(new Set(rows.map((r) => String(r[xKey]).slice(0, 10)))).sort();
  const ks = keys || Array.from(new Set(rows.map((r) => String(r[sKey]))));
  const map = new Map(rows.map((r) => [`${String(r[xKey]).slice(0, 10)}|${r[sKey]}`, Number(r[vKey])]));
  return { x: xs, series: ks.map((k, i) => ({ name: LABELS[k] || k, slot: i, data: xs.map((xv) => map.get(`${xv}|${k}`) ?? 0) })) };
}
