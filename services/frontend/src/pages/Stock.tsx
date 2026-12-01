import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, ApiError, type SecurityDetail } from "../api";
import { PriceLine } from "../components/charts";
import { Card, CountryTag, Empty, Kpi, Loading, PersonLink, TxBadge } from "../components/ui";
import { SOURCE_LABEL, fmtDate, fmtNative, fmtNumber, fmtPct, perfClass } from "../format";
import { useSession } from "../session";
import { amountLabel } from "./Home";

export function StockPage() {
  const { symbol = "" } = useParams();
  const { money } = useSession();
  const [s, setS] = useState<SecurityDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setS(null);
    setError(null);
    api.security(symbol).then(setS).catch((e) => setError(e instanceof ApiError && e.status === 404 ? "Action introuvable." : "Erreur de chargement."));
  }, [symbol]);

  if (error) return <Empty>{error}</Empty>;
  if (!s) return <Loading />;
  const totalHeld = s.holders.reduce((a, h) => a + h.value_usd, 0);
  const buys = s.transactions.filter((t) => t.tx_type === "BUY").length;
  const sells = s.transactions.filter((t) => t.tx_type === "SELL").length;

  return (
    <div className="stack">
      <header className="profile-head">
        <div className="avatar ticker-avatar" aria-hidden="true">
          {(s.ticker ?? "?").slice(0, 4)}
        </div>
        <div className="profile-id">
          <h1>{s.name}</h1>
          <div className="profile-meta">
            <span className="ticker">{s.market_symbol}</span>
            {s.sector && <span>{s.sector}</span>}
            {s.industry && <span className="muted">· {s.industry}</span>}
            {s.isin && <span className="muted">· ISIN {s.isin}</span>}
            {s.cusip && <span className="muted">· CUSIP {s.cusip}</span>}
          </div>
        </div>
      </header>

      <div className="kpis">
        <Kpi label="Dernier cours" value={s.last_price ? fmtNative(s.last_price.close, s.currency) : "—"} sub={s.last_price ? fmtDate(s.last_price.date) : "Cours indisponible"} />
        <Kpi label="Détenteurs suivis" value={fmtNumber(s.holders.length)} sub={`${money(totalHeld, true)} au total`} />
        <Kpi label="Achats déclarés" value={fmtNumber(buys)} sub="100 dernières opérations" />
        <Kpi label="Ventes déclarées" value={fmtNumber(sells)} sub="100 dernières opérations" />
      </div>

      {s.prices.length > 1 && (
        <Card title="Cours sur 2 ans">
          <PriceLine prices={s.prices} currency={s.currency} />
        </Card>
      )}

      <Card title={`Qui détient ${s.ticker ?? s.name} ?`}>
        {s.holders.length === 0 ? (
          <Empty>Aucune personne suivie ne détient ce titre actuellement.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Personne</th>
                  <th className="num">Quantité</th>
                  <th className="num">Valeur</th>
                  <th className="num hide-sm">Poids dans son portefeuille</th>
                  <th className="num">Perf.</th>
                </tr>
              </thead>
              <tbody>
                {s.holders.map((h) => (
                  <tr key={h.slug}>
                    <td>
                      <div className="cell-person">
                        <PersonLink slug={h.slug} name={h.full_name} />
                        <span className="muted small">
                          <CountryTag country={h.country} /> {h.role}
                        </span>
                      </div>
                    </td>
                    <td className="num">{fmtNumber(h.shares)}</td>
                    <td className="num">{money(h.value_usd, true)}</td>
                    <td className="num hide-sm">{h.weight_pct !== null ? `${h.weight_pct.toFixed(1)} %` : "—"}</td>
                    <td className={`num ${perfClass(h.perf_pct)}`}>{fmtPct(h.perf_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Transactions déclarées sur ce titre">
        {s.transactions.length === 0 ? (
          <Empty>Aucune transaction.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Personne</th>
                  <th>Opération</th>
                  <th className="num">Montant</th>
                  <th className="hide-sm">Source</th>
                </tr>
              </thead>
              <tbody>
                {s.transactions.map((t, i) => (
                  <tr key={i}>
                    <td className="nowrap">{fmtDate(t.tx_date)}</td>
                    <td>
                      <PersonLink slug={t.slug} name={t.full_name} />
                    </td>
                    <td>
                      <TxBadge type={t.tx_type} />
                    </td>
                    <td className="num nowrap">{amountLabel(t, money)}</td>
                    <td className="hide-sm muted small">{SOURCE_LABEL[t.source] ?? t.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
