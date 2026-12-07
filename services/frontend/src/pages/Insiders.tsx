import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type ConvergenceRow, type Insiders } from "../api";
import { FlowBars } from "../components/charts";
import { ConvergenceChip, ProBadge, ProTeaser } from "../components/pro";
import { Card, Empty, Loading, PersonCell, Segmented, Tw } from "../components/ui";
import { COUNTRIES, countryLabel, fmtDate } from "../format";
import { orgLabel, sectorLabel } from "../i18n";
import { useSession } from "../session";
import { InsidersTabs } from "./Radar";

type Days = "30" | "90" | "180";

export function InsidersPage() {
  const { isPro, money, t, lang, plan } = useSession();
  const [days, setDays] = useState<Days>("90");
  const [country, setCountry] = useState<string>("ALL");
  const [scope, setScope] = useState<"real" | "all">("real");
  const [data, setData] = useState<Insiders | null>(null);
  const [conv, setConv] = useState<ConvergenceRow[] | null>(null);

  useEffect(() => {
    if (!isPro) return;
    setData(null);
    api
      .insiders({ days: Number(days), country: country === "ALL" ? undefined : country, real: scope === "real" })
      .then(setData)
      .catch(() => setData({ days: Number(days), min_insiders: 2, sectors: [], consensus: [], recent: [] }));
  }, [days, country, scope, isPro, plan]);

  useEffect(() => {
    if (!isPro) return;
    setConv(null);
    api
      .convergence({ country: country === "ALL" ? undefined : country, limit: 15 })
      .then((r) => setConv(r.items))
      .catch(() => setConv([]));
  }, [country, isPro, plan]);

  if (!isPro)
    return (
      <div className="stack">
        <InsidersTabs />
        <h1>{t("insiders.title")}</h1>
        <ProTeaser title={t("insiders.consensus")} text={t("insiders.teaser")} />
      </div>
    );

  return (
    <div className="stack">
      <InsidersTabs />
      <header className="row-between wrap">
        <div>
          <h1>
            {t("insiders.title")} <ProBadge />
          </h1>
          <p className="muted">{t("insiders.subtitle")}</p>
        </div>
        <div className="filters">
          <Segmented<"real" | "all">
            label={t("insiders.realHelp")}
            value={scope}
            onChange={setScope}
            options={[
              { value: "real", label: <Tw k="insiders.realOnly" />, title: t("insiders.realHelp") },
              { value: "all", label: <Tw k="insiders.allOps" /> },
            ]}
          />
          <Segmented<Days>
            label={t("insiders.title")}
            value={days}
            onChange={setDays}
            options={(["30", "90", "180"] as const).map((d) => ({ value: d, label: <Tw k="insiders.days" vars={{ n: d }} /> }))}
          />
          <select className="pill-select fixed-select" value={country} onChange={(e) => setCountry(e.target.value)} aria-label={t("filter.country")}>
            <option value="ALL">{t("filter.all")}</option>
            {COUNTRIES.filter((c) => ["US", "DE", "ES", "FR"].includes(c)).map((c) => (
              <option key={c} value={c}>
                {countryLabel(lang, c)}
              </option>
            ))}
          </select>
        </div>
      </header>

      <Card title={t("conv.title")} subtitle={t("conv.subtitle")}>
        {!conv ? (
          <Loading />
        ) : conv.length === 0 ? (
          <Empty>{t("conv.none")}</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("col.stock")}</th>
                  <th>{t("conv.label")}</th>
                  <th className="hide-sm">{t("conv.signals")}</th>
                  <th className="hide-sm">{t("insiders.buyers")}</th>
                  <th className="num">{t("col.last")}</th>
                </tr>
              </thead>
              <tbody>
                {conv.map((c) => (
                  <tr key={c.market_symbol ?? c.name}>
                    <td>
                      <div className="cell-person">
                        {c.market_symbol ? (
                          <Link to={`/action/${encodeURIComponent(c.market_symbol)}`} className="ticker">
                            {c.ticker}
                          </Link>
                        ) : null}
                        <span className="muted small ellipsis">{c.name}</span>
                      </div>
                    </td>
                    <td>
                      <ConvergenceChip c={c} compact />
                    </td>
                    <td className="hide-sm small">
                      {[
                        c.n_politicians ? t("conv.politicians", { n: c.n_politicians }) : null,
                        c.n_insiders ? t("conv.insiders", { n: c.n_insiders }) : null,
                        c.n_other_insiders ? t("conv.otherInsiders", { n: c.n_other_insiders }) : null,
                        c.n_funds ? t("conv.funds", { n: c.n_funds }) : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </td>
                    <td className="hide-sm muted small" title={c.buyers.join(", ")}>
                      {c.buyers.slice(0, 3).join(", ")}
                      {c.buyers.length > 3 ? "…" : ""}
                    </td>
                    <td className="num nowrap">{fmtDate(lang, c.last_buy)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {!data ? (
        <Loading />
      ) : (
        <>
          <Card title={t("insiders.consensus")} subtitle={t("insiders.consensusHelp", { k: data.min_insiders })}>
            {data.consensus.length === 0 ? (
              <Empty>{t("insiders.noConsensus")}</Empty>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("col.stock")}</th>
                      <th className="hide-sm">{t("col.sector")}</th>
                      <th className="num">{t("insiders.buyers")}</th>
                      <th className="num">{t("col.buys")}</th>
                      <th className="num hide-sm">{t("col.sells")}</th>
                      <th className="num hide-sm">{t("col.last")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.consensus.map((c, i) => (
                      <tr key={i}>
                        <td>
                          <div className="cell-person">
                            {c.market_symbol ? (
                              <Link to={`/action/${encodeURIComponent(c.market_symbol)}`} className="ticker">
                                {c.ticker ?? c.market_symbol}
                              </Link>
                            ) : (
                              <span className="ticker">{c.ticker ?? "—"}</span>
                            )}
                            <span className="muted small ellipsis" title={c.buyers.join(", ")}>
                              {c.name}
                            </span>
                          </div>
                        </td>
                        <td className="hide-sm muted">{sectorLabel(lang, c.sector)}</td>
                        <td className="num">
                          <span className="consensus-pill" title={c.buyers.join(", ")}>
                            ▲ {t("insiders.nBuyers", { n: c.n_buyers })}
                          </span>
                        </td>
                        <td className="num pos">{money(c.buy_usd, true)}</td>
                        <td className="num hide-sm neg">{c.sell_usd ? money(c.sell_usd, true) : "—"}</td>
                        <td className="num hide-sm muted">{fmtDate(lang, c.last_buy)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <div className="grid-2">
            <Card title={t("insiders.sectors")}>
              {data.sectors.length === 0 ? (
                <Empty>{t("person.noSectors")}</Empty>
              ) : (
                <FlowBars rows={data.sectors.slice(0, 12).map((s) => ({ label: sectorLabel(lang, s.sector), buy: s.buy_usd, sell: s.sell_usd }))} />
              )}
            </Card>
            <Card title={t("insiders.recent")}>
              {data.recent.length === 0 ? (
                <Empty>{t("home.noFeed")}</Empty>
              ) : (
                <ul className="feed">
                  {data.recent.slice(0, 15).map((r, i) => (
                    <li key={i} className="feed-item">
                      <PersonCell
                        slug={r.slug}
                        name={r.full_name}
                        photo={r.photo_url}
                        sub={r.organization ? orgLabel(lang, r.organization) : undefined}
                      />
                      <div className="feed-right">
                        <span className="pos">
                          ▲ {r.market_symbol ? <Link to={`/action/${encodeURIComponent(r.market_symbol)}`}>{r.ticker ?? r.name}</Link> : r.name}
                        </span>
                        <span className="muted small">
                          {money(r.amount_usd, true)} · {fmtDate(lang, r.tx_date)}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
