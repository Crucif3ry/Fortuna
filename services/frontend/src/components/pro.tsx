import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError, type AlertChannels, type AlertConfig, type Convergence, type Plan } from "../api";
import { useSession } from "../session";
import { Tw } from "./ui";

export function ProBadge({ plan = "pro" }: { plan?: "pro" | "business" }) {
  return <span className={`pro-badge ${plan}`}>{plan === "business" ? "BUSINESS" : "PRO"}</span>;
}

const PLANS: Plan[] = ["free", "pro", "business"];

/** Sélecteur de palier (abonnement simulé côté serveur) : Gratuit / Pro / Business. Un abonné ne redescend pas lui-même
 *  (refusé aussi par le serveur) : badge à la place ; seul le compte de démonstration (admin) choisit librement. */
export function PlanToggle() {
  const { plan, setPlan, user, t } = useSession();
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  if (plan !== "free" && !user?.is_admin)
    return (
      <Link to="/reglages" className={`plan-badge-pro ${plan}`} title={t(plan === "business" ? "plan.businessActive" : "plan.proActive")}>
        ★ {plan === "business" ? "Business" : "Pro"}
      </Link>
    );
  const choose = async (p: Plan) => {
    if (p === plan) return;
    if (!user) {
      nav("/connexion?next=pro");
      return;
    }
    setBusy(true);
    try {
      await setPlan(p);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="plan-toggle" role="radiogroup" aria-label={t("plan.toggle")} title={user ? t("plan.toggleHelp") : t("plan.loginForPro")}>
      {PLANS.map((p) => (
        <button
          key={p}
          type="button"
          role="radio"
          aria-checked={plan === p}
          className={`${plan === p ? "on" : ""} ${p}`}
          disabled={busy}
          onClick={() => choose(p)}
        >
          {p === "free" ? <Tw k="plan.free" /> : p === "pro" ? "Pro" : <span title="Business">Biz</span>}
        </button>
      ))}
    </div>
  );
}

/** Lignes floutées (contenu factice, aucune donnée réelle n'est envoyée en gratuit) + appel à passer en Pro. */
export function LockedRows({ message, cols = 5, rows = 3 }: { message: string; cols?: number; rows?: number }) {
  const { t } = useSession();
  return (
    <div className="locked-rows">
      <table className="table" aria-hidden="true">
        <tbody>
          {Array.from({ length: rows }, (_, r) => (
            <tr key={r}>
              {Array.from({ length: cols }, (_, c) => (
                <td key={c}>
                  <span className="blur-text">{["12 mars 2024", "▲ Achat", "NVDA · Nvidia", "15 k$ – 50 k$", "1 200", "SEC"][c % 6]}</span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="locked-cta">
        <span className="lock" aria-hidden="true">
          🔒
        </span>
        <span>{message}</span>
        <Link to="/tarifs" className="btn btn-primary btn-sm">
          {t("pro.ctaShort")}
        </Link>
      </div>
    </div>
  );
}

/** Bloc réservé Pro : aperçu flouté et explication. */
export function ProTeaser({ title, text, children }: { title: ReactNode; text: string; children?: ReactNode }) {
  const { t } = useSession();
  return (
    <section className="card pro-teaser">
      <header className="card-head">
        <h2>
          {title} <ProBadge />
        </h2>
      </header>
      <div className="teaser-body">
        <div className="teaser-preview" aria-hidden="true">
          {children ?? (
            <svg viewBox="0 0 400 120" preserveAspectRatio="none">
              <polyline points="0,90 40,80 80,85 120,60 160,65 200,40 240,50 280,30 320,35 360,15 400,20" className="tp-a" />
              <polyline points="0,95 40,92 80,88 120,84 160,80 200,76 240,74 280,66 320,64 360,58 400,55" className="tp-b" />
            </svg>
          )}
        </div>
        <div className="teaser-text">
          <p>{text}</p>
          <Link to="/tarifs" className="btn btn-primary">
            {t("pro.cta")}
          </Link>
        </div>
      </div>
    </section>
  );
}

/** Export CSV (Pro) ; en gratuit, renvoie vers les tarifs. */
export function ExportMenu({ slug }: { slug: string }) {
  const { isPro, t } = useSession();
  const [open, setOpen] = useState(false);
  if (!isPro)
    return (
      <Link to="/tarifs" className="btn btn-ghost" title={t("pro.feature")}>
        🔒 <Tw k="export.csv" />
      </Link>
    );
  return (
    <div className="menu">
      <button type="button" className="btn btn-ghost" aria-expanded={open} onClick={() => setOpen(!open)}>
        ⬇ <Tw k="export.csv" />
      </button>
      {open && (
        <div className="menu-pop" role="menu">
          {(["positions", "transactions"] as const).map((k) => (
            <button
              key={k}
              role="menuitem"
              type="button"
              onClick={() => {
                setOpen(false);
                api.exportCsv(slug, k).catch(() => undefined);
              }}
            >
              {t(k === "positions" ? "export.positions" : "export.transactions")}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const EMPTY_ALERT: AlertConfig = { by_email: true, discord_webhook: "", sms_number: "", only_buys: false, only_open_market: false, min_convergence: 0, only_committee: false, by_telegram: false };

/** Alerte temps réel par personnalité (Pro) : e-mail, webhook Discord (avec test), SMS. */
export function AlertButton({ slug, name }: { slug: string; name: string }) {
  const { isPro, isBusiness, user, t } = useSession();
  const [open, setOpen] = useState(false);
  const [cfg, setCfg] = useState<AlertConfig>(EMPTY_ALERT);
  const [exists, setExists] = useState(false);
  const [channels, setChannels] = useState<AlertChannels>({ email: false, sms: false, discord: true, telegram: false, demo_outbox: true });
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    if (!user || !isPro) return;
    api
      .alerts()
      .then((r) => {
        setChannels(r.channels);
        const a = r.alerts.find((x) => x.slug === slug);
        setExists(!!a);
        if (a)
          setCfg({
            by_email: a.by_email,
            discord_webhook: a.discord_webhook ?? "",
            sms_number: a.sms_number ?? "",
            only_buys: a.only_buys,
            only_open_market: a.only_open_market,
            min_convergence: a.min_convergence,
            only_committee: a.only_committee,
            by_telegram: a.by_telegram,
          });
      })
      .catch(() => undefined);
  }, [slug, user, isPro]);

  if (!isPro)
    return (
      <Link to="/tarifs" className="btn btn-ghost" title={t("alerts.teaser")}>
        🔒 🔔 <Tw k="alerts.button" />
      </Link>
    );

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null);
    try {
      await fn();
      setMsg({ kind: "ok", text: ok });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof ApiError ? e.message : t("auth.network") });
    }
  };

  return (
    <>
      <button type="button" className={`btn ${exists ? "btn-gold" : "btn-ghost"}`} onClick={() => setOpen(true)}>
        🔔 <Tw k={exists ? "alerts.active" : "alerts.button"} />
      </button>
      {open && (
        <div className="modal-backdrop" onClick={() => setOpen(false)}>
          <div className="modal card" role="dialog" aria-modal="true" aria-label={t("alerts.title", { name })} onClick={(e) => e.stopPropagation()}>
            <header className="card-head">
              <h2>{t("alerts.title", { name })}</h2>
              <button type="button" className="btn btn-icon" aria-label="×" onClick={() => setOpen(false)}>
                ×
              </button>
            </header>
            <form
              className="form"
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  await api.saveAlert(slug, cfg);
                  setExists(true);
                }, t("alerts.saved"));
              }}
            >
              <label className="check">
                <input type="checkbox" checked={cfg.by_email} onChange={(e) => setCfg({ ...cfg, by_email: e.target.checked })} />
                {t("alerts.email")} {!channels.email && <span className="muted small">({t(channels.demo_outbox ? "alerts.demoOutbox" : "alerts.notConfigured")})</span>}
              </label>
              <label>
                {t("alerts.discord")}
                <div className="input-row">
                  <input
                    type="url"
                    placeholder="https://discord.com/api/webhooks/…"
                    value={cfg.discord_webhook ?? ""}
                    onChange={(e) => setCfg({ ...cfg, discord_webhook: e.target.value })}
                  />
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={!cfg.discord_webhook}
                    onClick={() => run(() => api.testDiscord(cfg.discord_webhook ?? ""), t("alerts.testOk"))}
                  >
                    {t("alerts.test")}
                  </button>
                </div>
              </label>
              <label>
                {t("alerts.sms")} {!channels.sms && <span className="muted small">({t(channels.demo_outbox ? "alerts.demoOutbox" : "alerts.notConfigured")})</span>}
                <input type="tel" placeholder="+33612345678" value={cfg.sms_number ?? ""} onChange={(e) => setCfg({ ...cfg, sms_number: e.target.value })} />
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={cfg.by_telegram}
                  disabled={!isBusiness || !channels.telegram}
                  onChange={(e) => setCfg({ ...cfg, by_telegram: e.target.checked })}
                />
                {t("alerts.telegram")} <ProBadge plan="business" />{" "}
                {isBusiness && !channels.telegram && (
                  <Link to="/reglages#marque-blanche" className="small">
                    {t("alerts.telegramSetup")}
                  </Link>
                )}
              </label>
              <label className="check">
                <input type="checkbox" checked={cfg.only_buys} onChange={(e) => setCfg({ ...cfg, only_buys: e.target.checked })} />
                {t("alerts.onlyBuys")}
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={cfg.only_open_market}
                  onChange={(e) => setCfg({ ...cfg, only_open_market: e.target.checked })}
                />
                {t("alerts.onlyOpenMarket")}
              </label>
              <label className="check">
                <input type="checkbox" checked={cfg.only_committee} onChange={(e) => setCfg({ ...cfg, only_committee: e.target.checked })} />
                {t("alerts.onlyCommittee")}
              </label>
              <label>
                {t("alerts.minConvergence")}
                <select
                  value={cfg.min_convergence}
                  onChange={(e) => setCfg({ ...cfg, min_convergence: Number(e.target.value) })}
                >
                  <option value={0}>{t("alerts.convAny")}</option>
                  <option value={3}>{t("conv.atLeast", { n: 3 })}</option>
                  <option value={5}>{t("conv.atLeast", { n: 5 })}</option>
                  <option value={7}>{t("conv.atLeast", { n: 7 })}</option>
                </select>
              </label>
              {msg && (
                <p className={msg.kind === "ok" ? "form-ok" : "form-error"} role="status">
                  {msg.text}
                </p>
              )}
              <div className="row-between">
                {exists ? (
                  <button
                    type="button"
                    className="btn btn-danger"
                    onClick={() =>
                      run(async () => {
                        await api.deleteAlert(slug);
                        setExists(false);
                        setCfg(EMPTY_ALERT);
                      }, t("alerts.removed"))
                    }
                  >
                    {t("alerts.remove")}
                  </button>
                ) : (
                  <span />
                )}
                <button className="btn btn-primary">{t("alerts.save")}</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
}

/** Pastille du score de convergence ; plan gratuit : score flouté, lien vers les tarifs. */
export function ConvergenceChip({ c, compact = false }: { c: Convergence | { locked: true } | null | undefined; compact?: boolean }) {
  const { t } = useSession();
  if (!c) return null;
  if ("locked" in c)
    return (
      <Link to="/tarifs" className="conv-chip locked" title={t("conv.lockedHelp")}>
        🔒 <Tw k="conv.label" /> <span className="blur-text">9</span>
      </Link>
    );
  const parts = [
    c.n_politicians ? t("conv.politicians", { n: c.n_politicians }) : null,
    c.n_insiders ? t("conv.insiders", { n: c.n_insiders }) : null,
    c.n_other_insiders ? t("conv.otherInsiders", { n: c.n_other_insiders }) : null,
    c.n_funds ? t("conv.funds", { n: c.n_funds }) : null,
  ].filter(Boolean);
  return (
    <span className={`conv-chip ${c.level ?? "none"}`} title={`${parts.join(" · ")} — ${t("conv.help")}`}>
      {!compact && <Tw k="conv.label" />} <b>{Math.round(c.score)}</b>
      {c.level && (
        <span className="conv-level">
          · <Tw k={`conv.level.${c.level}`} />
        </span>
      )}
    </span>
  );
}
