import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, ApiError, type SecurityDetail } from "../api";
import { PriceLine } from "../components/charts";
import { Amount, Both, Card, CountryTag, Empty, Kpi, Loading, PeaBadge, PersonCell, TxBadge } from "../components/ui";
import { fmtDate, fmtNumber, fmtPct, perfClass, SOURCE_LABEL } from "../format";
import { roleLabel, sectorLabel } from "../i18n";
import { useSession } from "../session";
import { ConvergenceChip, LockedRows } from "../components/pro";

export function StockPage() {
  const { symbol = "" } = useParams();
  const { money, t, lang, plan } = useSession();
  const [s, setS] = useState<SecurityDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setS(null);
    setError(null);
    api
      .security(symbol)
      .then(setS)
      .catch((e) => setError(e instanceof ApiError && e.status === 404 ? "notFound" : "error"));
  }, [symbol, plan]);

  if (error) return <Empty>{t(error === "notFound" ? "stock.notFound" : "common.error")}</Empty>;
  if (!s) return <Loading />;
  const totalHeld = s.holders.reduce((a, h) => a + h.value_usd, 0);
  const buys = s.transactions.filter((x) => x.tx_type === "BUY").length;
  const sells = s.transactions.filter((x) => x.tx_type === "SELL").length;

  return (
    <div className="stack">
      <header className="profile-head">
        <span className="avatar avatar-lg ticker-avatar" aria-hidden="true">
          {(s.ticker ?? "?").slice(0, 4)}
        </span>
        <div className="profile-id">
          <h1>{s.name}</h1>
          <div className="profile-meta">
            <span className="ticker">{s.market_symbol}</span>
            {s.sector && (
              <span>
                <Both render={(l) => sectorLabel(l, s.sector)} />
              </span>
            )}
            {s.industry && <span className="muted">· {s.industry}</span>}
            {s.isin && <span className="muted">· ISIN {s.isin}</span>}
            {s.cusip && <span className="muted">· CUSIP {s.cusip}</span>}
            <PeaBadge ok={s.pea_eligible} />
            <ConvergenceChip c={s.convergence} />
          </div>
        </div>
      </header>

      <div className="kpis">
        <Kpi
          label={t("stock.lastPrice")}
          value={s.last_price ? money(s.last_price.close, { from: s.currency }) : "—"}
          sub={s.last_price ? fmtDate(lang, s.last_price.date) : t("stock.noPrice")}
        />
        <Kpi label={t("stock.holders")} value={fmtNumber(lang, s.holders.length)} sub={t("stock.total", { v: money(totalHeld, true) })} />
        <Kpi label={t("stock.buys")} value={<span className="pos">▲ {fmtNumber(lang, buys)}</span>} sub={t("stock.last100")} />
        <Kpi label={t("stock.sells")} value={<span className="neg">▼ {fmtNumber(lang, sells)}</span>} sub={t("stock.last100")} />
      </div>

      {s.prices.length > 1 && (
        <Card title={t("stock.prices2y")}>
          <PriceLine prices={s.prices} currency={s.currency} />
        </Card>
      )}

      <Card title={t("stock.whoHolds", { t: s.ticker ?? s.name })}>
        {s.holders.length === 0 ? (
          <Empty>{t("stock.noHolders")}</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("col.person")}</th>
                  <th className="num">{t("col.shares")}</th>
                  <th className="num">{t("col.valueShort")}</th>
                  <th className="num hide-sm">{t("col.portfolioWeight")}</th>
                  <th className="num">{t("col.perf")}</th>
                </tr>
              </thead>
              <tbody>
                {s.holders.map((h) => (
                  <tr key={h.slug}>
                    <td>
                      <PersonCell
                        slug={h.slug}
                        name={h.full_name}
                        photo={h.photo_url}
                        sub={
                          <>
                            <CountryTag country={h.country} /> {roleLabel(lang, h.role)}
                          </>
                        }
                      />
                    </td>
                    <td className="num">{fmtNumber(lang, h.shares)}</td>
                    <td className="num">{money(h.value_usd, true)}</td>
                    <td className="num hide-sm">{h.weight_pct !== null ? `${h.weight_pct.toFixed(1)} %` : "—"}</td>
                    <td className={`num ${perfClass(h.perf_pct)}`}>{fmtPct(lang, h.perf_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title={t("stock.txs")}>
        {s.transactions.length === 0 ? (
          s.locked > 0 ? null : <Empty>{t("stock.noTx")}</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("col.date")}</th>
                  <th>{t("col.person")}</th>
                  <th>{t("col.operation")}</th>
                  <th className="num">{t("col.amount")}</th>
                  <th className="hide-sm">{t("col.source")}</th>
                </tr>
              </thead>
              <tbody>
                {s.transactions.map((x, i) => (
                  <tr key={i}>
                    <td className="nowrap">{fmtDate(lang, x.tx_date)}</td>
                    <td>
                      <PersonCell slug={x.slug} name={x.full_name} photo={x.photo_url} />
                    </td>
                    <td>
                      <TxBadge type={x.tx_type} />
                    </td>
                    <td className="num nowrap">
                      <Amount t={x} />
                    </td>
                    <td className="hide-sm muted small">{SOURCE_LABEL[x.source] ?? x.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {s.locked > 0 && <LockedRows message={t("pro.lockedTx", { n: s.locked, d: 30 })} cols={5} rows={Math.min(3, s.locked)} />}
      </Card>
    </div>
  );
}
