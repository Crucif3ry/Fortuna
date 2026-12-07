import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type BillingInfo, type Plan } from "../api";
import type { TKey } from "../i18n";
import { useSession } from "../session";
import { Tw } from "../components/ui";

const FEATURES: Record<Plan, { key: TKey; ok: boolean }[]> = {
  free: [
    { key: "pricing.f.top10", ok: true },
    { key: "pricing.f.history30", ok: true },
    { key: "pricing.f.perf1y", ok: true },
    { key: "pricing.f.digest", ok: true },
    { key: "pricing.f.lockedFeatures", ok: false },
  ],
  pro: [
    { key: "pricing.f.allProfiles", ok: true },
    { key: "pricing.f.perfDelay", ok: true },
    { key: "pricing.f.copyPea", ok: true },
    { key: "pricing.f.alerts", ok: true },
    { key: "pricing.f.export", ok: true },
    { key: "pricing.f.insiders", ok: true },
  ],
  business: [
    { key: "pricing.f.allPro", ok: true },
    { key: "pricing.f.whiteLabel", ok: true },
    { key: "pricing.f.webhooks", ok: true },
    { key: "pricing.f.bulk", ok: true },
    { key: "pricing.f.api", ok: true },
  ],
};

type Billing = "monthly" | "yearly";
const RANK: Record<Plan, number> = { free: 0, pro: 1, business: 2 };
// tarifs réels, facturés en euros : Pro 10 € par mois sans engagement ou 100 € par an ; Business 149 € par mois
export const PRO_PRICE_EUR: Record<Billing, number> = { monthly: 10, yearly: 100 };
export const BUSINESS_PRICE_EUR = 149;
const YEARLY_SAVING_PCT = Math.round((1 - PRO_PRICE_EUR.yearly / (PRO_PRICE_EUR.monthly * 12)) * 100);

export function PricingPage() {
  const { plan, setPlan, setUser, user, money, currency, lang, t } = useSession();
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [billing, setBilling] = useState<Billing>("yearly");
  const [info, setInfo] = useState<BillingInfo | null>(null);
  useEffect(() => {
    if (user) api.billing().then(setInfo).catch(() => setInfo(null));
  }, [user, plan]);
  // prix contractuel en euros ; équivalent indicatif dans la devise de l'utilisateur
  const eur = (v: number) =>
    new Intl.NumberFormat(lang === "fr" ? "fr-FR" : "en-GB", { style: "currency", currency: "EUR", maximumFractionDigits: v % 1 ? 2 : 0 }).format(v);
  const approx = (v: number) => (currency !== "EUR" ? ` (≈ ${money(v, { from: "EUR" })})` : "");
  const demo = !!user?.is_admin; // compte de démonstration : choisit librement son palier

  const choose = async (p: Plan) => {
    if (!user) return nav("/connexion?next=pro");
    setBusy(true);
    setError(null);
    try {
      if (p === "free" || (demo && RANK[p] < RANK[plan])) {
        await setPlan(p);
      } else {
        const res = await api.checkout(p, p === "pro" && billing === "yearly" ? "year" : "month");
        if (res.url) {
          window.location.assign(res.url); // paiement Stripe Checkout ; le palier arrive par le webhook
          return;
        }
        setUser({ ...user, plan: res.plan }); // simulation : palier appliqué tout de suite
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  };

  const price = (p: Plan) => (p === "free" ? 0 : p === "business" ? BUSINESS_PRICE_EUR : PRO_PRICE_EUR[billing]);
  const per = (p: Plan) => (p === "pro" && billing === "yearly" ? t("pricing.year") : t("pricing.month"));
  const note = (p: Plan) =>
    p === "free"
      ? t("pricing.freeNote")
      : p === "business"
        ? t("pricing.businessNote") + approx(BUSINESS_PRICE_EUR)
        : billing === "monthly"
          ? t("pricing.noCommitment") + approx(PRO_PRICE_EUR.monthly)
          : t("pricing.yearlyEq", { v: eur(PRO_PRICE_EUR.yearly / 12) }) + approx(PRO_PRICE_EUR.yearly);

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
        {(["free", "pro", "business"] as const).map((p) => (
          <section key={p} className={`card plan-card plan-${p} ${plan === p ? "current" : ""}`}>
            <div className="plan-name">{p === "free" ? t("plan.free") : p === "pro" ? "Pro" : "Business"}</div>
            <div className="plan-price">
              {eur(price(p))}
              <span className="muted small"> {per(p)}</span>
            </div>
            <p className="plan-note muted small">{note(p)}</p>
            <ul className="plan-features">
              {FEATURES[p].map((f) => (
                <li key={f.key} className={f.ok ? "" : "off"}>
                  <span aria-hidden="true">{f.ok ? "✓" : "🔒"}</span> <Tw k={f.key} block />
                </li>
              ))}
            </ul>
            {plan === p ? (
              <span className="btn btn-ghost current-badge" aria-current="true">
                {t("pricing.current")}
              </span>
            ) : RANK[p] < RANK[plan] && !demo ? (
              <span className="btn btn-ghost current-badge" aria-disabled="true">
                <Tw k="pricing.included" />
              </span>
            ) : (
              <button type="button" className={`btn ${p === "free" ? "btn-ghost" : "btn-gold"}`} disabled={busy} onClick={() => choose(p)}>
                <Tw k={p === "free" ? "pricing.choose" : "pricing.subscribe"} />
              </button>
            )}
          </section>
        ))}
      </div>
      {error && <p className="form-error center">{error}</p>}
      <p className="muted small center">
        {!user ? t("plan.loginForPro") : info?.mode === "stripe" ? t("pricing.stripeNote") : t("pricing.simNote")}
      </p>
    </div>
  );
}
