import { useState } from "react";
import { Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Position, SectorRow } from "../api";
import { fmtDate, fmtPct } from "../format";
import { useSession } from "../session";

// Ordre catégoriel fixe (validé daltonisme), 8 couleurs max ; au-delà tout va dans « Autres » (gris).
const SLOTS = 8;
export const seriesColor = (i: number) => `var(--series-${i + 1})`;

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
  const { money } = useSession();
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
    slices.push({ key: "rest", label: "Autres", sub: `${rest.length} lignes`, value: v, weight: (v / total) * 100, color: "var(--series-other)" });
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
              innerRadius="58%"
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
                <Cell key={s.key} fill={s.color} opacity={hover === null || hover === i ? 1 : 0.45} />
              ))}
            </Pie>
          </PieChart>
        </ResponsiveContainer>
        <div className="pie-center" aria-live="polite">
          <div className="pie-center-label">{h ? h.label : "Valorisation"}</div>
          <div className="pie-center-value">{money(h ? h.value : total, true)}</div>
          {h && <div className="pie-center-sub">{h.weight.toFixed(1)} %</div>}
        </div>
      </div>
      <ul className="legend">
        {slices.map((s, i) => (
          <li
            key={s.key}
            className={hover === i ? "on" : ""}
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
          >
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
  const { money } = useSession();
  const max = Math.max(...sectors.map((s) => s.weight_pct || 0), 1);
  return (
    <ul className="bars">
      {sectors.map((s) => (
        <li key={s.sector} title={`${s.sector} : ${money(s.value_usd)} · ${s.n_positions} ligne(s) · ${s.n_buys} achat(s) déclaré(s)`}>
          <span className="bar-label">{s.sector}</span>
          <span className="bar-track">
            <span className="bar-fill" style={{ width: `${((s.weight_pct || 0) / max) * 100}%` }} />
          </span>
          <span className="bar-value">{(s.weight_pct || 0).toFixed(1)} %</span>
        </li>
      ))}
    </ul>
  );
}

export function PriceLine({ prices, currency }: { prices: { date: string; close: number }[]; currency: string }) {
  if (prices.length < 2) return null;
  const fmt = (v: number) => new Intl.NumberFormat("fr-FR", { style: "currency", currency, maximumFractionDigits: 2 }).format(v);
  const first = prices[0].close;
  const last = prices[prices.length - 1].close;
  return (
    <div>
      <div className="muted small">
        Sur la période : <b className={last >= first ? "pos" : "neg"}>{fmtPct((last / first - 1) * 100)}</b>
      </div>
      <ResponsiveContainer width="100%" height={220}>
        <LineChart data={prices} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <XAxis dataKey="date" tickFormatter={(d: string) => d.slice(0, 7)} minTickGap={48} stroke="var(--text-3)" fontSize={12} tickLine={false} axisLine={false} />
          <YAxis domain={["auto", "auto"]} width={56} stroke="var(--text-3)" fontSize={12} tickLine={false} axisLine={false} tickFormatter={(v: number) => v.toFixed(0)} />
          <Tooltip
            formatter={(v: number) => [fmt(v), "Clôture"]}
            labelFormatter={(d: string) => fmtDate(d)}
            contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 8, color: "var(--text-1)" }}
          />
          <Line type="monotone" dataKey="close" stroke="var(--series-1)" strokeWidth={2} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
