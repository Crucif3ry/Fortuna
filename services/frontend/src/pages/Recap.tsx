import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, type DigestIssue, type DigestStatus } from "../api";
import { Card, CountryTag, Empty, Kpi, Loading, Tw } from "../components/ui";
import { fmtDate, fmtNumber } from "../format";
import { orgLabel, roleLabel, sectorLabel } from "../i18n";
import { useSession } from "../session";

/** Inscription au « Récap des Insiders » (gratuit) : connecté = un clic ; sans compte = e-mail + confirmation. */
export function DigestSignup({ compact = false }: { compact?: boolean }) {
  const { user, lang, t } = useSession();
  const [status, setStatus] = useState<DigestStatus | null>(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (user) api.digestStatus().then(setStatus).catch(() => setStatus(null));
    else setStatus(null);
  }, [user]);

  const subscribe = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      setStatus(await api.digestSubscribe(lang, user ? undefined : email));
    } catch (e2) {
      setErr(e2 instanceof ApiError ? e2.message : t("auth.network"));
    } finally {
      setBusy(false);
    }
  };

  if (status?.subscribed)
    return (
      <div className={`digest-signup ${compact ? "compact" : ""}`}>
        <p className="digest-ok">
          ✓ <Tw k="recap.subscribed" />
        </p>
        {user && (
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => api.digestLeave().then(() => setStatus({ subscribed: false, pending: false }))}
          >
            <Tw k="recap.leave" />
          </button>
        )}
      </div>
    );
  if (status?.pending)
    return (
      <p className="digest-ok">
        ✉ <Tw k="recap.checkInbox" block />
      </p>
    );
  return (
    <form className={`digest-signup ${compact ? "compact" : ""}`} onSubmit={subscribe}>
      {user ? (
        <button type="submit" className="btn btn-gold" disabled={busy}>
          <Tw k="recap.subscribe" />
        </button>
      ) : (
        <div className="input-row">
          <input
            type="email"
            required
            placeholder={t("recap.emailPh")}
            aria-label={t("recap.emailPh")}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <button type="submit" className="btn btn-gold" disabled={busy}>
            <Tw k="recap.subscribe" />
          </button>
        </div>
      )}
      {err && <p className="form-error small">{err}</p>}
    </form>
  );
}

const BANNER = { confirme: "recap.confirmed", desinscrit: "recap.unsubscribed", invalide: "recap.invalid" } as const;

/** Page publique du récap : inscription + dernier numéro (mêmes données que l'e-mail, sans texte généré). */
export function RecapPage() {
  const { t, lang, money } = useSession();
  const [params] = useSearchParams();
  const [issue, setIssue] = useState<DigestIssue | null | undefined>(undefined);
  const banner = BANNER[(params.get("abonnement") ?? "") as keyof typeof BANNER];

  useEffect(() => {
    api.digestLatest().then(setIssue).catch(() => setIssue(null));
  }, []);

  return (
    <div className="stack recap">
      {banner && <div className={`banner ${params.get("abonnement") === "invalide" ? "warn" : "ok"}`}>{t(banner)}</div>}
      <header className="recap-head">
        <p className="kicker">
          <Tw k="recap.kicker" />
        </p>
        <h1>
          <Tw k="recap.title" block />
        </h1>
        <p className="muted">
          <Tw k="recap.subtitle" block />
        </p>
        <DigestSignup />
      </header>

      {issue === undefined ? (
        <Loading />
      ) : issue === null ? (
        <Empty>{t("recap.noIssue")}</Empty>
      ) : (
        <>
          <h2 className="recap-week">{t("recap.week", { a: fmtDate(lang, issue.week), b: fmtDate(lang, issue.end) })}</h2>
          <div className="kpis">
            <Kpi label={t("recap.filings")} value={fmtNumber(lang, issue.stats.n_filings)} />
            <Kpi label={t("recap.buyers")} value={fmtNumber(lang, issue.stats.n_buyers)} />
            <Kpi label={t("recap.bought")} value={<span className="pos">▲ {money(issue.stats.buy_usd, true)}</span>} />
            <Kpi label={t("recap.sold")} value={<span className="neg">▼ {money(issue.stats.sell_usd, true)}</span>} />
          </div>
          <Card title={t("recap.top5")}>
            {issue.top.length === 0 ? (
              <Empty>{t("recap.none")}</Empty>
            ) : (
              <ol className="recap-top">
                {issue.top.map((r, i) => (
                  <li key={`${r.slug}-${r.market_symbol}`}>
                    <span className="recap-rank">{i + 1}</span>
                    <div className="grow">
                      <div>
                        <span className="pos" aria-hidden="true">
                          ▲
                        </span>{" "}
                        {r.market_symbol ? (
                          <Link to={`/action/${encodeURIComponent(r.market_symbol)}`}>
                            <b>{r.ticker ?? r.market_symbol}</b>
                          </Link>
                        ) : (
                          <b>{r.ticker}</b>
                        )}{" "}
                        <span className="muted">{r.security_name}</span>{" "}
                        {r.convergence ? (
                          <span className={`conv-chip ${r.convergence >= 7 ? "high" : r.convergence >= 5 ? "medium" : "low"}`}>
                            <Tw k="conv.label" /> <b>{Math.round(r.convergence)}</b>
                          </span>
                        ) : null}
                      </div>
                      <div className="small">
                        <CountryTag country={r.country} /> <Link to={`/personne/${r.slug}`}>{r.full_name}</Link>{" "}
                        <span className="muted">{orgLabel(lang, r.organization) || roleLabel(lang, r.role)}</span>
                      </div>
                    </div>
                    <b className="num">{money(r.usd, true)}</b>
                  </li>
                ))}
              </ol>
            )}
            {(issue.top_sector || issue.convergence.length > 0) && (
              <p className="muted small note">
                {issue.top_sector && (
                  <>
                    {t("recap.sector")} : <b>{sectorLabel(lang, issue.top_sector.sector)}</b>.{" "}
                  </>
                )}
                {issue.convergence.length > 0 && (
                  <>
                    {t("recap.conv")} : <b>{issue.convergence.map((c) => `${c.ticker ?? c.name} (${c.score.toFixed(0)})`).join(", ")}</b>
                  </>
                )}
              </p>
            )}
          </Card>
          {issue.card_url && (
            <Card title={t("recap.card")} subtitle={t("recap.cardHelp")}>
              <img className="recap-card" src={issue.card_url} alt={t("recap.card")} width={1200} height={630} loading="lazy" />
            </Card>
          )}
          <p className="muted small">{t("recap.disclaimer")}</p>
        </>
      )}
    </div>
  );
}
