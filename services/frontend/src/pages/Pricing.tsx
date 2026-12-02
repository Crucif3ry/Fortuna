import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Plan } from "../api";
import type { TKey } from "../i18n";
import { useSession } from "../session";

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

// prix de référence en euros, affichés dans la devise de l'utilisateur
const PRICE_EUR: Record<Plan, number> = { free: 0, pro: 19 };

export function PricingPage() {
  const { plan, setPlan, user, money, t } = useSession();
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);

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
        <h1>{t("pricing.title")}</h1>
        <p className="muted">{t("pricing.subtitle")}</p>
      </header>
      <div className="pricing-grid">
        {(["free", "pro"] as const).map((p) => (
          <section key={p} className={`card plan-card ${p === "pro" ? "plan-pro" : ""} ${plan === p ? "current" : ""}`}>
            <div className="plan-name">{p === "pro" ? "Pro" : t("plan.free")}</div>
            <div className="plan-price">
              {money(PRICE_EUR[p], { from: "EUR" })}
              <span className="muted small"> {t("pricing.month")}</span>
            </div>
            <ul className="plan-features">
              {FEATURES[p].map((f) => (
                <li key={f.key} className={f.ok ? "" : "off"}>
                  <span aria-hidden="true">{f.ok ? "✓" : "🔒"}</span> {t(f.key)}
                </li>
              ))}
            </ul>
            {plan === p ? (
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
