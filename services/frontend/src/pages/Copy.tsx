import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, type BasketId, type CopyBasket, type CopyResult } from "../api";
import { ProBadge, ProTeaser } from "../components/pro";
import { Card, Empty, Kpi, Loading, PeaBadge, TxBadge, Tw } from "../components/ui";
import { fmtDate, fmtNumber } from "../format";
import type { TKey } from "../i18n";
import { useSession } from "../session";

const BASKETS: BasketId[] = ["us-senate", "us-house", "us-insiders", "eu-insiders", "fr-cac40", "convergence"];
const CAPITALS = [1000, 5000, 10000, 50000];
const BASKET_KEY = {
  "us-senate": "copy.basket.usSenate",
  "us-house": "copy.basket.usHouse",
  "us-insiders": "copy.basket.usInsiders",
  "eu-insiders": "copy.basket.euInsiders",
  "fr-cac40": "copy.basket.frCac40",
  convergence: "copy.basket.convergence",
} as const satisfies Record<BasketId, TKey>;
const BASKET_HELP = {
  "us-senate": "copy.basketHelp.usSenate",
  "us-house": "copy.basketHelp.usHouse",
  "us-insiders": "copy.basketHelp.usInsiders",
  "eu-insiders": "copy.basketHelp.euInsiders",
  "fr-cac40": "copy.basketHelp.frCac40",
  convergence: "copy.basketHelp.convergence",
} as const satisfies Record<BasketId, TKey>;

/** « AAPL 10 », « MC.PA;3 », « 10 NVDA » : une ligne par titre détenu. */
export function parseHoldings(text: string): { symbol: string; shares: number }[] {
  const out: { symbol: string; shares: number }[] = [];
  for (const raw of text.split(/\n/)) {
    const parts = raw.trim().split(/[\s;,\t]+/).filter(Boolean);
    if (parts.length < 2) continue;
    const num = parts.find((p) => /^\d+([.,]\d+)?$/.test(p));
    const sym = parts.find((p) => p !== num);
    if (num && sym) out.push({ symbol: sym.toUpperCase(), shares: Number(num.replace(",", ".")) });
  }
  return out;
}

/** Simulateur Copy-Portfolio (Pro) : capital virtuel → actions entières à acheter, rééquilibrage, reliquat. */
export function CopyPage() {
  const { isPro, plan, t, lang, money, currency } = useSession();
  const [params, setParams] = useSearchParams();
  const person = params.get("personne");
  const basket = (params.get("panier") as BasketId | null) ?? (person ? null : "us-senate");
  const [capital, setCapital] = useState(10000);
  const [maxLines, setMaxLines] = useState(20);
  const [heldText, setHeldText] = useState("");
  const [showHeld, setShowHeld] = useState(false);
  const [baskets, setBaskets] = useState<CopyBasket[] | null>(null);
  const [res, setRes] = useState<CopyResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const holdings = useMemo(() => (showHeld ? parseHoldings(heldText) : []), [heldText, showHeld]);

  useEffect(() => {
    if (isPro) api.copyBaskets().then(setBaskets).catch(() => setBaskets([]));
  }, [isPro, plan]);

  useEffect(() => {
    if (!isPro) return;
    const id = setTimeout(() => {
      setError(null);
      api
        .copySimulate({ person: person ?? undefined, basket: basket ?? undefined, capital, currency, holdings, max_lines: maxLines })
        .then(setRes)
        .catch((e) => {
          setRes(null);
          setError(e instanceof ApiError && e.status === 404 ? t("common.notFound") : t("common.error"));
        });
    }, 250); // saisie du capital : un seul appel quand la frappe s'arrête
    return () => clearTimeout(id);
  }, [isPro, plan, person, basket, capital, currency, holdings, maxLines, t]);

  if (!isPro)
    return (
      <div className="stack">
        <h1>{t("copy.title")}</h1>
        <ProTeaser title={t("copy.title")} text={t("copy.teaser")} />
      </div>
    );

  const m = (v: number) => money(v, { from: res?.currency ?? currency });
  const ordersText = (res?.lines ?? [])
    .filter((l) => l.order)
    .sort((a, b) => (a.order === b.order ? b.order_amount - a.order_amount : a.order === "SELL" ? -1 : 1))
    .map((l) => `${t(l.order === "BUY" ? "copy.buyVerb" : "copy.sellVerb")} ${fmtNumber(lang, l.order_shares, 4)} ${l.symbol}`)
    .join("\n");
  const priceDate = (res?.lines.map((l) => l.price_date).filter(Boolean).sort().reverse()[0] as string | undefined) ?? null;
  const pick = (next: { personne?: string; panier?: BasketId }) =>
    setParams(Object.fromEntries(Object.entries(next).filter(([, v]) => v)) as Record<string, string>);

  return (
    <div className="stack">
      <header>
        <h1>
          {t("copy.title")} <ProBadge />
        </h1>
        <p className="muted">{t("copy.subtitle")}</p>
      </header>

      <Card title={t("copy.source")}>
        <div className="basket-grid" role="radiogroup" aria-label={t("copy.source")}>
          {person && (
            <button type="button" role="radio" aria-checked className="basket on">
              <b>{res?.source.name ?? person}</b>
              <span className="muted small">
                <Tw k="copy.personSource" block />
              </span>
            </button>
          )}
          {BASKETS.map((b) => {
            const info = baskets?.find((x) => x.id === b);
            return (
              <button key={b} type="button" role="radio" aria-checked={!person && basket === b} className={`basket ${!person && basket === b ? "on" : ""}`} onClick={() => pick({ panier: b })}>
                <b>
                  <Tw k={BASKET_KEY[b]} block />
                </b>
                <span className="muted small">
                  <Tw k={BASKET_HELP[b]} vars={{ n: info?.n_lines ?? "…", d: info?.days ?? 90 }} block />
                </span>
              </button>
            );
          })}
        </div>
        <div className="copy-form">
          <label className="field">
            <span className="muted small">
              <Tw k="copy.capital" vars={{ c: currency }} />
            </span>
            <input type="number" min={0} step={100} inputMode="decimal" value={capital} onChange={(e) => setCapital(Math.max(0, Number(e.target.value) || 0))} />
          </label>
          <div className="chips" aria-label={t("copy.capital", { c: currency })}>
            {CAPITALS.map((c) => (
              <button key={c} type="button" className={`chip ${capital === c ? "on" : ""}`} onClick={() => setCapital(c)}>
                {money(c, { from: currency })}
              </button>
            ))}
          </div>
          <label className="field">
            <span className="muted small">
              <Tw k="copy.maxLines" />
            </span>
            <select className="fixed-select" value={maxLines} onChange={(e) => setMaxLines(Number(e.target.value))}>
              {[5, 10, 20, 30, 50].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
          <label className="check">
            <input type="checkbox" checked={showHeld} onChange={(e) => setShowHeld(e.target.checked)} /> <Tw k="copy.rebalance" />
          </label>
        </div>
        {showHeld && (
          <label className="field">
            <span className="muted small">
              <Tw k="copy.heldHelp" block />
            </span>
            <textarea rows={4} value={heldText} onChange={(e) => setHeldText(e.target.value)} placeholder={"AAPL 10\nMC.PA 2"} spellCheck={false} />
          </label>
        )}
      </Card>

      {error ? (
        <Empty>{error}</Empty>
      ) : !res ? (
        <Loading />
      ) : (
        <>
          <div className="kpis">
            <Kpi label={t(showHeld ? "copy.total" : "copy.capitalKpi")} value={m(res.total)} />
            <Kpi label={t("copy.invested")} value={m(res.invested)} sub={t("copy.nLines", { n: res.n_lines })} />
            <Kpi label={t("copy.cashLeft")} value={m(res.cash_left)} sub={res.total ? `${fmtNumber(lang, (res.cash_left / res.total) * 100, 1)} %` : undefined} />
            {showHeld && <Kpi label={t("copy.toSell")} value={m(res.sell_amount)} sub={`${t("copy.toBuy")} ${m(res.buy_amount)}`} />}
          </div>

          {res.persons.length > 0 && (
            <p className="muted small">
              {t("copy.persons")}{" "}
              {res.persons.map((p, i) => (
                <span key={p.slug}>
                  {i > 0 && ", "}
                  <Link to={`/personne/${p.slug}`}>{p.name}</Link>
                </span>
              ))}
            </p>
          )}

          <Card
            title={t("copy.orders")}
            actions={
              ordersText && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => navigator.clipboard?.writeText(ordersText).then(() => {
                    setCopied(true);
                    setTimeout(() => setCopied(false), 1500);
                  })}
                >
                  <Tw k={copied ? "copy.copied" : "copy.copyOrders"} />
                </button>
              )
            }
          >
            {res.lines.length === 0 ? (
              <Empty>{t("copy.empty")}</Empty>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("col.stock")}</th>
                      <th className="num hide-sm">{t("copy.target")}</th>
                      <th className="num hide-sm">{t("col.price")}</th>
                      {showHeld && <th className="num hide-sm">{t("copy.held")}</th>}
                      <th>{t("copy.order")}</th>
                      <th className="num">{t("copy.amount")}</th>
                      <th className="num hide-sm">{t("copy.actual")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {res.lines.map((l) => (
                      <tr key={l.symbol}>
                        <td>
                          <Link to={`/action/${encodeURIComponent(l.symbol)}`}>
                            <b>{l.ticker ?? l.symbol}</b>
                          </Link>{" "}
                          <PeaBadge ok={l.pea_eligible} />
                          <div className="muted small ellipsis hide-sm">{l.name}</div>
                        </td>
                        <td className="num hide-sm">{fmtNumber(lang, l.target_weight, 1)} %</td>
                        <td className="num hide-sm">{m(l.price)}</td>
                        {showHeld && <td className="num hide-sm">{fmtNumber(lang, l.held, 4)}</td>}
                        <td>
                          {l.order ? (
                            <span className="order-cell">
                              <TxBadge type={l.order} /> <b>{fmtNumber(lang, l.order_shares, 4)}</b>
                            </span>
                          ) : l.target_weight > 0 && l.shares === 0 ? (
                            <span className="muted small">{t("copy.tooExpensive")}</span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                        <td className="num">{l.order ? m(l.order_amount) : "—"}</td>
                        <td className="num hide-sm">{fmtNumber(lang, l.weight, 1)} %</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {res.unpriced.length > 0 && <p className="muted small note">{t("copy.unpriced", { n: res.unpriced.length })}</p>}
            {res.unknown_holdings.length > 0 && <p className="form-error small">{t("copy.unknownHeld", { s: res.unknown_holdings.join(", ") })}</p>}
            <p className="muted small note">
              {t("copy.disclaimer")}
              {priceDate && <> {t("copy.priceDate", { d: fmtDate(lang, priceDate) })}</>}
            </p>
          </Card>
        </>
      )}
    </div>
  );
}
