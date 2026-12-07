import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Category, Country, TxType } from "../api";
import { categoryLabel, countryLabel, txLabel } from "../format";
import { translate, type Lang, type TKey } from "../i18n";
import { Flag } from "./Flag";
import { useSession } from "../session";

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
  const { lang } = useSession();
  return (
    <span className="tag" title={countryLabel(lang, country)}>
      <Flag country={country} title={false} /> {country}
    </span>
  );
}

/**
 * Libellé à largeur stable : les versions FR et EN sont superposées (une seule visible), l'élément prend la largeur
 * de la plus longue. Changer de langue ne fait donc plus bouger la mise en page.
 */
export function Both({ render, block = false }: { render: (lang: Lang) => ReactNode; block?: boolean }) {
  const { lang } = useSession();
  const other: Lang = lang === "fr" ? "en" : "fr";
  return (
    <span className={block ? "tw tw-block" : "tw"}>
      <span>{render(lang)}</span>
      <span className="tw-alt" aria-hidden="true">
        {render(other)}
      </span>
    </span>
  );
}

/** Texte traduit à largeur stable (voir `Both`). */
export function Tw({ k, vars, block }: { k: TKey; vars?: Record<string, string | number>; block?: boolean }) {
  return <Both block={block} render={(l) => translate(l, k, vars)} />;
}

export function CategoryTag({ category }: { category: Category }) {
  return (
    <span className={`tag tag-${category}`}>
      <Both render={(l) => categoryLabel(l, category)} />
    </span>
  );
}

/** Type d'opération : couleur + icône + libellé (jamais la couleur seule). */
export function TxBadge({ type }: { type: TxType }) {
  const icon = type === "BUY" ? "▲" : type === "SELL" ? "▼" : "•";
  const cls = type === "BUY" ? "buy" : type === "SELL" ? "sell" : "other";
  return (
    <span className={`tx-badge ${cls}`}>
      <span aria-hidden="true">{icon}</span> <Both render={(l) => txLabel(l, type)} />
    </span>
  );
}

/** Mentions sous le type d'opération : plan de cession programmé (10b5-1), rémunération (attribution, exercice). */
export function TxFlags({ t }: { t: { tx_type: TxType; is_planned?: boolean; committee_fr?: string | null; committee_en?: string | null } }) {
  const { t: tr, lang } = useSession();
  const committee = lang === "fr" ? t.committee_fr : t.committee_en;
  return (
    <>
      {t.is_planned ? (
        <span className="tx-flag" title={tr("tx.plannedHelp")}>
          <Tw k="tx.planned" />
        </span>
      ) : t.tx_type === "GRANT" || t.tx_type === "EXERCISE" ? (
        <span className="tx-flag" title={tr("tx.compensationHelp")}>
          <Tw k="tx.compensation" />
        </span>
      ) : null}
      {committee && (
        <span className="tx-flag committee-flag" title={tr("committee.help", { c: committee })}>
          <span aria-hidden="true">⚖</span> <Tw k="committee.flag" />
        </span>
      )}
    </>
  );
}

/** « PEA* » : action européenne a priori éligible au PEA (indicatif, à vérifier auprès du courtier). */
export function PeaBadge({ ok }: { ok?: boolean | null }) {
  const { t } = useSession();
  if (!ok) return null;
  return (
    <span className="pea-badge" title={t("pea.help")}>
      PEA*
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

function initials(name: string) {
  return name
    .replace(/[^\p{L}\s-]/gu, " ")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
}

// teinte stable par nom, pour des avatars à initiales variés mais sobres
function hue(name: string) {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
  return h;
}

/** Photo de profil, avec repli sur les initiales (personne morale, photo absente ou inaccessible). */
/** Portraits des personnalités : vignette 96 px pour les petits avatars (listes), 320 px pour le profil. */
function smallPhoto(url: string): string {
  return url.startsWith("/api/persons/") ? `${url}${url.includes("?") ? "&" : "?"}s=sm` : url;
}

export function Avatar({ url, name, size = "md" }: { url?: string | null; name: string; size?: "sm" | "md" | "lg" }) {
  // l'échec est mémorisé par URL : une nouvelle photo (URL différente) est retentée
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const failed = !!url && failedUrl === url;
  return (
    <span className={`avatar avatar-${size}`} aria-hidden="true" style={{ ["--h" as string]: hue(name) }}>
      {url && !failed ? (
        <img
          src={size === "lg" ? url : smallPhoto(url)}
          alt=""
          loading={size === "lg" ? "eager" : "lazy"}
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailedUrl(url ?? null)}
        />
      ) : (
        initials(name)
      )}
    </span>
  );
}

export function PersonCell({
  slug,
  name,
  photo,
  sub,
  locked,
}: {
  slug: string;
  name: string;
  photo?: string | null;
  sub?: ReactNode;
  /** plan gratuit : fiche hors Top 10 */
  locked?: boolean;
}) {
  const { t } = useSession();
  return (
    <div className="cell-identity">
      <Avatar url={photo} name={name} size="sm" />
      <div className="cell-person">
        <span className="cell-name">
          <PersonLink slug={slug} name={name} />
          {locked && (
            <span className="lock-mini" title={t("plan.lockedProfile")} aria-label={t("plan.lockedProfile")}>
              🔒
            </span>
          )}
        </span>
        {sub && <span className="muted small">{sub}</span>}
      </div>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Loading() {
  const { t } = useSession();
  return (
    <div className="loading" aria-busy="true">
      <span className="spinner" aria-hidden="true" /> {t("common.loading")}
    </div>
  );
}

export function Card({
  title,
  actions,
  children,
  className,
  subtitle,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card ${className ?? ""}`}>
      {(title || actions) && (
        <header className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {subtitle && <p className="card-sub">{subtitle}</p>}
          </div>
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
  options: { value: T; label: ReactNode; title?: string }[];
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
          title={o.title}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Pager({ page, total, size, onPage }: { page: number; total: number; size: number; onPage: (p: number) => void }) {
  const { t } = useSession();
  const pages = Math.ceil(total / size);
  if (pages <= 1) return null;
  return (
    <div className="pager">
      <button className="btn btn-ghost" disabled={page === 0} onClick={() => onPage(page - 1)}>
        {t("common.prev")}
      </button>
      <span className="muted small">{t("common.page", { p: page + 1, n: pages })}</span>
      <button className="btn btn-ghost" disabled={page + 1 >= pages} onClick={() => onPage(page + 1)}>
        {t("common.next")}
      </button>
    </div>
  );
}

/** Montant d'une opération : fourchette déclarée ou montant, converti dans la devise de l'utilisateur. */
export function Amount({
  t,
}: {
  t: {
    amount: number | null;
    amount_min: number | null;
    amount_max: number | null;
    currency: string;
    amount_est?: number | null;
    est_currency?: string | null;
  };
}) {
  const { money, t: tr } = useSession();
  if (t.amount_min !== null && t.amount_max !== null && t.amount_min !== t.amount_max)
    return (
      <span title={`${t.amount_min} – ${t.amount_max} ${t.currency}`}>
        {money(t.amount_min, { compact: true, from: t.currency })} – {money(t.amount_max, { compact: true, from: t.currency })}
      </span>
    );
  if (t.amount_min !== null && t.amount_max === null && t.amount === t.amount_min)
    return <span>≥ {money(t.amount_min, { compact: true, from: t.currency })}</span>;
  if (t.amount !== null) return <span>{money(t.amount, { compact: true, from: t.currency })}</span>;
  // ni montant ni prix déclarés (exercice, don, attribution…) : quantité x cours de clôture du jour
  if (t.amount_est != null)
    return (
      <span className="est" title={tr("amount.estHelp")}>
        ≈ {money(t.amount_est, { compact: true, from: t.est_currency ?? "USD" })}
      </span>
    );
  return <span className="muted">—</span>;
}
