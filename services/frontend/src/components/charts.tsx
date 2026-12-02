import { useState } from "react";
import {
  Bar,
  BarChart,
  Cell,
  CartesianGrid,
  Line,
  LineChart,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { Activity, Position, SectorRow } from "../api";
import { fmtDate, fmtMonth, fmtPct, locale } from "../format";
import { sectorLabel } from "../i18n";
import { useSession } from "../session";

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
export function PortfolioPie({ positions }: { positions: Position[] }) {
  const { money, t } = useSession();
  const [hover, setHover] = useState<number | null>(null);
  const total = positions.reduce((s, p) => s + p.value_usd, 0);
  if (!total) return null;
  const sorted = [...positions].sort((a, b) => b.value_usd - a.value_usd);
  const top = sorted.slice(0, sorted.length > SLOTS ? SLOTS - 1 : SLOTS);
  const rest = sorted.slice(top.length);
  const slices: Slice[] = top.map((p, i) => ({
    key: String(p.security_id),
    label: p.ticker ?? p.name,
    sub: p.name,
    value: p.value_usd,
    weight: (p.value_usd / total) * 100,
    color: seriesColor(i),
  }));
  if (rest.length) {
    const v = rest.reduce((s, p) => s + p.value_usd, 0);
    slices.push({
      key: "rest",
      label: t("chart.others"),
      sub: t("chart.othersSub", { n: rest.length }),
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
