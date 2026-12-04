import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Plan } from "../api";
import type { TKey } from "../i18n";
import { useSession } from "../session";
import { Tw } from "../components/ui";

const FEATURES: Record<Plan, { key: TKey; ok: boolean }[]> = {
  free: [
    { key: "pricing.f.profiles", ok: true },
    { key: "pricing.f.history30", ok: true },
    { key: "pricing.f.positions10", ok: true },
    { key: "pricing.f.lockedFeatures", ok: false },
  ],
  pro: [
    { key: "pricing.f.profiles", ok: true },
    { key: "pricing.f.historyFull", ok: true },
    { key: "pricing.f.positionsFull", ok: true },
    { key: "pricing.f.alerts", ok: true },
    { key: "pricing.f.export", ok: true },
    { key: "pricing.f.perf", ok: true },
    { key: "pricing.f.insiders", ok: true },
  ],
};

type Billing = "monthly" | "yearly";
// tarifs réels, facturés en euros : 5 € par mois sans engagement, ou 30 € par an (soit 2,50 € / mois)
export const PRO_PRICE_EUR: Record<Billing, number> = { monthly: 5, yearly: 30 };
const YEARLY_SAVING_PCT = Math.round((1 - PRO_PRICE_EUR.yearly / (PRO_PRICE_EUR.monthly * 12)) * 100);

export function PricingPage() {
  const { plan, setPlan, user, money, currency, lang, t } = useSession();
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const [billing, setBilling] = useState<Billing>("yearly");
  // prix contractuel en euros ; équivalent indicatif dans la devise de l'utilisateur
  const eur = (v: number) =>
    new Intl.NumberFormat(lang === "fr" ? "fr-FR" : "en-GB", { style: "currency", currency: "EUR", maximumFractionDigits: v % 1 ? 2 : 0 }).format(v);
  const approx = (v: number) => (currency !== "EUR" ? ` (≈ ${money(v, { from: "EUR" })})` : "");

  const choose = async (p: Plan) => {
    if (!user) return nav("/connexion?next=pro");
    setBusy(true);
    try {
      await setPlan(p);
      if (p === "pro") nav(-1);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      <header className="pricing-head">
        <h1>
          <Tw k="pricing.title" block />
        </h1>
        <p className="muted">
          <Tw k="pricing.subtitle" block />
        </p>
        <div className="billing-toggle" role="radiogroup" aria-label={t("pricing.billing")}>
          {(["monthly", "yearly"] as const).map((b) => (
            <button key={b} type="button" role="radio" aria-checked={billing === b} className={billing === b ? "on" : ""} onClick={() => setBilling(b)}>
              <Tw k={b === "monthly" ? "pricing.monthly" : "pricing.yearly"} />
              {b === "yearly" && <span className="save-pill">−{YEARLY_SAVING_PCT} %</span>}
            </button>
          ))}
        </div>
      </header>
      <div className="pricing-grid">
        {(["free", "pro"] as const).map((p) => (
          <section key={p} className={`card plan-card ${p === "pro" ? "plan-pro" : ""} ${plan === p ? "current" : ""}`}>
            <div className="plan-name">{p === "pro" ? "Pro" : t("plan.free")}</div>
            <div className="plan-price">
              {p === "free" ? eur(0) : eur(PRO_PRICE_EUR[billing])}
              <span className="muted small"> {billing === "yearly" && p === "pro" ? t("pricing.year") : t("pricing.month")}</span>
            </div>
            <p className="plan-note muted small">
              {p === "free"
                ? t("pricing.freeNote")
                : billing === "monthly"
                  ? t("pricing.noCommitment") + approx(PRO_PRICE_EUR.monthly)
                  : t("pricing.yearlyEq", { v: eur(PRO_PRICE_EUR.yearly / 12) }) + approx(PRO_PRICE_EUR.yearly)}
            </p>
            <ul className="plan-features">
              {FEATURES[p].map((f) => (
                <li key={f.key} className={f.ok ? "" : "off"}>
                  <span aria-hidden="true">{f.ok ? "✓" : "🔒"}</span> <Tw k={f.key} block />
                </li>
              ))}
            </ul>
            {plan === "pro" && p === "free" ? (
              <span className="btn btn-ghost current-badge" aria-disabled="true">
                <Tw k="pricing.includedInPro" />
              </span>
            ) : plan === p ? (
              <span className="btn btn-ghost current-badge" aria-current="true">
                {t("pricing.current")}
              </span>
            ) : (
              <button type="button" className={`btn ${p === "pro" ? "btn-gold" : "btn-ghost"}`} disabled={busy} onClick={() => choose(p)}>
                {t("pricing.choose")}
              </button>
            )}
          </section>
        ))}
      </div>
      <p className="muted small center">{user ? t("pricing.simNote") : t("plan.loginForPro")}</p>
    </div>
  );
}
