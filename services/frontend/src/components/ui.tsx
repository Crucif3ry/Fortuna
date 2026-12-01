import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Category, Country, TxType } from "../api";
import { CATEGORY_LABEL, COUNTRY_FLAG, COUNTRY_LABEL, TX_LABEL } from "../format";

export function Kpi({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <div className="kpi">
      <div className="kpi-label">{label}</div>
      <div className={`kpi-value ${tone ?? ""}`}>{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  );
}

export function CountryTag({ country }: { country: Country }) {
  return (
    <span className="tag" title={COUNTRY_LABEL[country]}>
      {COUNTRY_FLAG[country]} {country}
    </span>
  );
}

export function CategoryTag({ category }: { category: Category }) {
  return <span className={`tag tag-${category}`}>{CATEGORY_LABEL[category]}</span>;
}

/** Type d'opération : couleur + icône + libellé (jamais la couleur seule). */
export function TxBadge({ type }: { type: TxType }) {
  const icon = type === "BUY" ? "▲" : type === "SELL" ? "▼" : "•";
  const cls = type === "BUY" ? "buy" : type === "SELL" ? "sell" : "other";
  return (
    <span className={`tx-badge ${cls}`}>
      <span aria-hidden="true">{icon}</span> {TX_LABEL[type]}
    </span>
  );
}

export function PersonLink({ slug, name }: { slug: string; name: string }) {
  return (
    <Link to={`/personne/${slug}`} className="strong-link">
      {name}
    </Link>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Loading() {
  return <div className="loading" aria-busy="true">Chargement…</div>;
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className ?? ""}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          className={value === o.value ? "on" : ""}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
