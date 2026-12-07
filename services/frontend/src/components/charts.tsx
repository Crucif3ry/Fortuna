import { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  Cell,
  CartesianGrid,
  Line,
  Legend,
  LineChart,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, type Activity, type Performance, type Position, type SectorRow } from "../api";
import { fmtDate, fmtMonth, fmtPct, locale, perfClass } from "../format";
import { sectorLabel } from "../i18n";
import { useSession } from "../session";
import { Both } from "./ui";

// Ordre catégoriel fixe (validé daltonisme), 8 couleurs max ; au-delà tout va dans « Autres » (gris).
const SLOTS = 8;
export const seriesColor = (i: number) => `var(--series-${i + 1})`;
const tooltipStyle = {
  background: "var(--surface-raised)",
  border: "1px solid var(--border)",
  borderRadius: 10,
  color: "var(--text-1)",
  boxShadow: "var(--shadow-lg)",
};

interface Slice {
  key: string;
  label: string;
  sub: string;
  value: number;
  weight: number;
  color: string;
}

/** Camembert du portefeuille : 8 premières lignes + « Autres ». La légende sert d'étiquetage direct. */
export function PortfolioPie({ positions, lockedValue = 0, lockedCount = 0 }: { positions: Position[]; lockedValue?: number; lockedCount?: number }) {
  const { money, t } = useSession();
  const [hover, setHover] = useState<number | null>(null);
  // plan gratuit : les lignes au-delà des 10 premières arrivent agrégées (montant seul) -> tranche « Autres »
  const total = positions.reduce((s, p) => s + p.value_usd, 0) + lockedValue;
  if (!total) return null;
  const sorted = [...positions].sort((a, b) => b.value_usd - a.value_usd);
  const top = sorted.slice(0, sorted.length > SLOTS ? SLOTS - 1 : SLOTS);
  const rest = sorted.slice(top.length);
  const restCount = rest.length + lockedCount;
  const slices: Slice[] = top.map((p, i) => ({
    key: String(p.security_id),
    label: p.ticker ?? p.name,
    sub: p.name,
    value: p.value_usd,
    weight: (p.value_usd / total) * 100,
    color: seriesColor(i),
  }));
  if (restCount) {
    const v = rest.reduce((s, p) => s + p.value_usd, 0) + lockedValue;
    slices.push({
      key: "rest",
      label: t("chart.others"),
      sub: t("chart.othersSub", { n: restCount }),
      value: v,
      weight: (v / total) * 100,
      color: "var(--series-other)",
    });
  }
  const h = hover !== null ? slices[hover] : null;

  return (
    <div className="pie-wrap">
      <div className="pie-chart">
        <ResponsiveContainer width="100%" height={260}>
          <PieChart>
            <Pie
              data={slices}
              dataKey="value"
              nameKey="label"
              innerRadius="62%"
              outerRadius="96%"
              startAngle={90}
              endAngle={-270}
              stroke="var(--surface)"
              strokeWidth={2}
              isAnimationActive={false}
              onMouseEnter={(_, i) => setHover(i)}
              onMouseLeave={() => setHover(null)}
            >
              {slices.map((s, i) => (
                <Cell key={s.key} fill={s.color} opacity={hover === null || hover === i ? 1 : 0.4} />
              ))}
            </Pie>
          </PieChart>
        </ResponsiveContainer>
        <div className="pie-center" aria-live="polite">
          <div className="pie-center-label">{h ? h.label : t("chart.valuation")}</div>
          <div className="pie-center-value">{money(h ? h.value : total, true)}</div>
          {h && <div className="pie-center-sub">{h.weight.toFixed(1)} %</div>}
        </div>
      </div>
      <ul className="legend">
        {slices.map((s, i) => (
          <li key={s.key} className={hover === i ? "on" : ""} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <span className="swatch" style={{ background: s.color }} />
            <span className="legend-label" title={s.sub}>
              {s.label}
            </span>
            <span className="legend-value">{s.weight.toFixed(1)} %</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Répartition sectorielle : barres horizontales, une seule teinte (magnitude). */
export function SectorBars({ sectors }: { sectors: SectorRow[] }) {
  const { money, lang } = useSession();
  const max = Math.max(...sectors.map((s) => s.weight_pct || 0), 1);
  return (
    <ul className="bars">
      {sectors.map((s) => (
        <li key={s.sector} title={`${sectorLabel(lang, s.sector)} : ${money(s.value_usd)}`}>
          <span className="bar-label">{sectorLabel(lang, s.sector)}</span>
          <span className="bar-track">
            <span className="bar-fill" style={{ width: `${((s.weight_pct || 0) / max) * 100}%` }} />
          </span>
          <span className="bar-value">{(s.weight_pct || 0).toFixed(1)} %</span>
        </li>
      ))}
    </ul>
  );
}

/** Achats (au-dessus de l'axe) et ventes (en dessous) par mois : un seul axe, polarité achat/vente. */
export function ActivityChart({ monthly }: { monthly: Activity["monthly"] }) {
  const { convert, money, t, lang } = useSession();
  const data = monthly.map((m) => ({
    month: m.month,
    buy: convert(m.buy_usd) ?? m.buy_usd,
    sell: -(convert(m.sell_usd) ?? m.sell_usd),
    n_buys: m.n_buys,
    n_sells: m.n_sells,
  }));
  const fmtAxis = (v: number) =>
    new Intl.NumberFormat(locale(lang), { notation: "compact", maximumFractionDigits: 1 }).format(Math.abs(v));
  return (
    <div>
      <div className="chart-legend" aria-hidden="true">
        <span>
          <i className="swatch" style={{ background: "var(--buy)" }} /> ▲ {t("chart.buy")}
        </span>
        <span>
          <i className="swatch" style={{ background: "var(--sell)" }} /> ▼ {t("chart.sell")}
        </span>
      </div>
      <ResponsiveContainer width="100%" height={260}>
        <BarChart data={data} stackOffset="sign" margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap="18%" maxBarSize={56}>
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey="month" tickFormatter={(m: string) => fmtMonth(lang, m)} stroke="var(--text-3)" fontSize={12}
            tickLine={false} axisLine={false} minTickGap={16} />
          <YAxis tickFormatter={fmtAxis} stroke="var(--text-3)" fontSize={12} tickLine={false} axisLine={false} width={52} />
          <ReferenceLine y={0} stroke="var(--border-strong)" />
          <Tooltip
            cursor={{ fill: "var(--hover)" }}
            contentStyle={tooltipStyle}
            labelFormatter={(m) => fmtMonth(lang, String(m))}
            formatter={(v, name, item) => {
              const n = Number(v);
              const isBuy = name === "buy";
              const count = isBuy ? item.payload.n_buys : item.payload.n_sells;
              return [`${money(Math.abs(n) / (convert(1) || 1), true)} · ${count}`, isBuy ? t("chart.buy") : t("chart.sell")];
            }}
          />
          <Bar dataKey="buy" stackId="flow" fill="var(--buy)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
          <Bar dataKey="sell" stackId="flow" fill="var(--sell)" radius={[0, 0, 4, 4]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Secteurs achetés / vendus : deux barres par secteur, même échelle. */
export function FlowBars({ rows }: { rows: { label: string; buy: number; sell: number }[] }) {
  const { money } = useSession();
  const max = Math.max(...rows.map((r) => Math.max(r.buy, r.sell)), 1);
  return (
    <ul className="flow-bars">
      {rows.map((r) => (
        <li key={r.label}>
          <span className="bar-label">{r.label}</span>
          <span className="flow-pair">
            <span className="bar-track">
              <span className="bar-fill buy" style={{ width: `${(r.buy / max) * 100}%` }} />
            </span>
            <span className="bar-track">
              <span className="bar-fill sell" style={{ width: `${(r.sell / max) * 100}%` }} />
            </span>
          </span>
          <span className="flow-values small">
            <span className="pos">▲ {money(r.buy, true)}</span>
            <span className="neg">▼ {money(r.sell, true)}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

export function PriceLine({ prices, currency }: { prices: { date: string; close: number }[]; currency: string }) {
  const { t, lang } = useSession();
  if (prices.length < 2) return null;
  const fmt = (v: number) => new Intl.NumberFormat(locale(lang), { style: "currency", currency, maximumFractionDigits: 2 }).format(v);
  const first = prices[0].close;
  const last = prices[prices.length - 1].close;
  return (
    <div>
      <div className="muted small">
        {t("chart.period", { p: "" })}
        <b className={last >= first ? "pos" : "neg"}>{fmtPct(lang, (last / first - 1) * 100)}</b>
      </div>
      <ResponsiveContainer width="100%" height={240}>
        <LineChart data={prices} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey="date" tickFormatter={(d: string) => d.slice(0, 7)} minTickGap={48} stroke="var(--text-3)" fontSize={12} tickLine={false} axisLine={false} />
          <YAxis domain={["auto", "auto"]} width={56} stroke="var(--text-3)" fontSize={12} tickLine={false} axisLine={false} tickFormatter={(v: number) => v.toFixed(0)} />
          <Tooltip formatter={(v) => [fmt(Number(v)), t("chart.close")]} labelFormatter={(d) => fmtDate(lang, String(d))} contentStyle={tooltipStyle} />
          <Line type="monotone" dataKey="close" stroke="var(--series-1)" strokeWidth={2} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

type Period = "1y" | "3y" | "5y";

/** Surperformance (Pro) : portefeuille actuel rétropolé contre un indice, base 100, sur 1 / 3 / 5 ans. */
export function PerformanceChart({ slug }: { slug: string }) {
  const { t, lang } = useSession();
  const [period, setPeriod] = useState<Period>("1y");
  const [bench, setBench] = useState<string | undefined>(undefined);
  const [data, setData] = useState<Performance | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
    api.performance(slug, period, bench).then(setData).catch(() => setFailed(true));
  }, [slug, period, bench]);

  const pts = data?.points.filter((p) => p.portfolio !== null || p.benchmark !== null) ?? [];
  const hasCurve = pts.some((p) => p.portfolio !== null);
  const pct = (v: number | null | undefined) => fmtPct(lang, v ?? null);
  return (
    <div>
      <div className="perf-head">
        <div className="segmented" role="radiogroup" aria-label={t("perf.title")}>
          {(["1y", "3y", "5y"] as const).map((p) => (
            <button key={p} type="button" role="radio" aria-checked={period === p} className={period === p ? "on" : ""} onClick={() => setPeriod(p)}>
              <Both render={(l) => (l === "fr" ? p.replace("y", " an") + (p === "1y" ? "" : "s") : p.replace("y", " yr"))} />
            </button>
          ))}
        </div>
        {data && (
          <label className="inline-select">
            <span className="muted small">{t("perf.benchmark")}</span>
            <select value={data.benchmark} onChange={(e) => setBench(e.target.value)}>
              {Object.entries(data.benchmarks).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {failed ? (
        <p className="muted">{t("common.error")}</p>
      ) : !data ? (
        <div className="chart-skeleton" />
      ) : !hasCurve ? (
        <p className="muted">{t("perf.noData")}</p>
      ) : (
        <>
          <div className="perf-kpis">
            <div>
              <span className="muted small">{t("perf.portfolio")}</span>
              <b className={perfClass(data.portfolio_return_pct)}>{pct(data.portfolio_return_pct)}</b>
            </div>
            <div>
              <span className="muted small">{data.benchmark_label}</span>
              <b className={perfClass(data.benchmark_return_pct)}>{pct(data.benchmark_return_pct)}</b>
            </div>
            <div>
              <span className="muted small">{t("perf.excess")}</span>
              <b className={perfClass(data.excess_pct)}>{data.excess_pct === null ? "—" : `${data.excess_pct >= 0 ? "+" : ""}${data.excess_pct.toFixed(1)} pts`}</b>
            </div>
          </div>
          <ResponsiveContainer width="100%" height={280}>
            <LineChart data={pts} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--grid)" />
              <XAxis dataKey="date" tickFormatter={(d: string) => fmtMonth(lang, d.slice(0, 7))} minTickGap={48} stroke="var(--text-3)" fontSize={12} tickLine={false} axisLine={false} />
              <YAxis domain={["auto", "auto"]} width={44} stroke="var(--text-3)" fontSize={12} tickLine={false} axisLine={false} tickFormatter={(v: number) => v.toFixed(0)} />
              <ReferenceLine y={100} stroke="var(--border-strong)" strokeDasharray="3 3" />
              <Tooltip
                contentStyle={tooltipStyle}
                labelFormatter={(d) => fmtDate(lang, String(d))}
                formatter={(v, name) => [Number(v).toFixed(1), name === "portfolio" ? t("perf.portfolio") : data.benchmark_label]}
              />
              <Legend formatter={(v) => (v === "portfolio" ? t("perf.portfolio") : data.benchmark_label)} iconType="plainline" />
              <Line type="monotone" dataKey="portfolio" stroke="var(--series-1)" strokeWidth={2.2} dot={false} isAnimationActive={false} connectNulls />
              <Line type="monotone" dataKey="benchmark" stroke="var(--series-2)" strokeWidth={2} strokeDasharray="6 3" dot={false} isAnimationActive={false} connectNulls />
            </LineChart>
          </ResponsiveContainer>
          {!data.benchmark_source && <p className="form-error small">{t("perf.noBenchmark", { b: data.benchmark_label })}</p>}
          {data.benchmark_source?.startsWith("etf:") && (
            <p className="muted small note">{t("perf.viaEtf", { b: data.benchmark_label, e: data.benchmark_source.slice(4) })}</p>
          )}
          <p className="muted small note">{t("perf.coverage", { p: Math.round(data.coverage_pct) })}</p>
        </>
      )}
    </div>
  );
}
