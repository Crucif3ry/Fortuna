import { useEffect, useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { api, type Radar, type RadarIndex } from "../api";
import { ProBadge, ProTeaser } from "../components/pro";
import { Card, Empty, Kpi, Loading, PersonCell, Segmented, Tw } from "../components/ui";
import { fmtDate, fmtNumber } from "../format";
import { roleLabel, sectorLabel } from "../i18n";
import { useSession } from "../session";

/** Onglets communs aux vues Insiders (monde) et Radar France. */
export function InsidersTabs() {
  return (
    <nav className="subnav" aria-label="Insiders">
      <NavLink to="/insiders" end>
        <Tw k="radar.tabWorld" />
      </NavLink>
      <NavLink to="/radar">
        <Tw k="radar.tabFrance" />
      </NavLink>
    </nav>
  );
}

type Days = "30" | "90" | "180" | "365";
const EMPTY = (index: RadarIndex, days: number, real: boolean): Radar => ({
  index,
  days,
  real,
  members: 0,
  kpi: { n_issuers: 0, n_buyers: 0, buy_usd: 0, sell_usd: 0, holding_buy_usd: 0, n_consensus: 0 },
  issuers: [],
  recent: [],
});

/** Radar des dirigeants du CAC 40 / SBF 120 (déclarations AMF), avec bascule € / $. */
export function RadarPage() {
  const { isPro, money, t, lang, plan, settings, saveSettings, currency } = useSession();
  const [index, setIndex] = useState<RadarIndex>("cac40");
  const [days, setDays] = useState<Days>("90");
  const [scope, setScope] = useState<"real" | "all">("real");
  const [data, setData] = useState<Radar | null>(null);

  useEffect(() => {
    if (!isPro) return;
    setData(null);
    const p = { index, days: Number(days), real: scope === "real" };
    api
      .radar(p)
      .then(setData)
      .catch(() => setData(EMPTY(p.index, p.days, p.real)));
  }, [index, days, scope, isPro, plan]);

  if (!isPro)
    return (
      <div className="stack">
        <InsidersTabs />
        <h1>{t("radar.title")}</h1>
        <ProTeaser title={t("radar.title")} text={t("radar.teaser")} />
      </div>
    );

  const cur = currency === "EUR" ? "EUR" : "USD";
  const net = data ? data.kpi.buy_usd - data.kpi.sell_usd : 0;
  return (
    <div className="stack">
      <InsidersTabs />
      <header>
        <div>
          <h1>
            {t("radar.title")} <ProBadge />
          </h1>
          <p className="muted">{t("radar.subtitle")}</p>
        </div>
      </header>
      <div className="filters radar-filters">
          <Segmented<RadarIndex>
            label={t("radar.index")}
            value={index}
            onChange={setIndex}
            options={[
              { value: "cac40", label: "CAC 40" },
              { value: "sbf120", label: "SBF 120" },
            ]}
          />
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
            options={(["30", "90", "180", "365"] as const).map((d) => ({ value: d, label: <Tw k="insiders.days" vars={{ n: d }} /> }))}
          />
          {/* sélecteur de devise global : même réglage que celui de l'en-tête */}
          <Segmented<"EUR" | "USD">
            label={t("radar.currency")}
            value={cur}
            onChange={(c) => saveSettings({ ...settings, currency: c })}
            options={[
              { value: "EUR", label: "€", title: "EUR" },
              { value: "USD", label: "$", title: "USD" },
            ]}
          />
      </div>

      {!data ? (
        <Loading />
      ) : (
        <>
          <div className="kpis">
            <Kpi
              label={t("radar.buys")}
              value={<span className="pos">▲ {money(data.kpi.buy_usd, true)}</span>}
              sub={data.kpi.holding_buy_usd ? `${t("radar.viaHolding")} ${money(data.kpi.holding_buy_usd, true)}` : undefined}
            />
            <Kpi label={t("radar.sells")} value={<span className="neg">▼ {money(data.kpi.sell_usd, true)}</span>} />
            <Kpi label={t("radar.net")} value={<span className={net >= 0 ? "pos" : "neg"}>{money(net, true)}</span>} />
            <Kpi
              label={t("radar.buyers")}
              value={fmtNumber(lang, data.kpi.n_buyers)}
              sub={data.kpi.n_consensus ? t("radar.consensusN", { n: data.kpi.n_consensus }) : undefined}
            />
          </div>

          <Card title={t("radar.issuers")} subtitle={t("radar.issuersHelp", { n: data.kpi.n_issuers })}>
            {data.issuers.length === 0 ? (
              <Empty>{t("radar.none")}</Empty>
            ) : (
              <div className="table-wrap">
                <table className="table radar-table">
                  <thead>
                    <tr>
                      <th>{t("radar.company")}</th>
                      <th className="hide-sm">{t("col.sector")}</th>
                      <th className="num">{t("insiders.buyers")}</th>
                      <th className="num hide-sm">{t("col.buys")}</th>
                      <th className="num hide-sm">{t("col.sells")}</th>
                      <th className="num">{t("radar.netCol")}</th>
                      <th className="num hide-sm">{t("col.last")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.issuers.map((g) => (
                      <tr key={g.company}>
                        <td>
                          <div className="cell-person">
                            <span className="cell-name">
                              {g.market_symbol ? <Link to={`/action/${encodeURIComponent(g.market_symbol)}`}>{g.company}</Link> : <b>{g.company}</b>}
                              {g.index === "cac40" && index === "sbf120" && <span className="index-tag">CAC 40</span>}
                            </span>
                            <span className="radar-who">
                              {g.consensus && (
                                <span className="consensus-pill" title={t("radar.consensusHelp")}>
                                  ▲ <Tw k="radar.consensus" />
                                </span>
                              )}
                              <span className="muted small ellipsis hide-sm" title={g.buyers.join(", ")}>
                                {g.buyers.slice(0, 2).join(", ")}
                              </span>
                            </span>
                          </div>
                        </td>
                        <td className="hide-sm muted">{sectorLabel(lang, g.sector)}</td>
                        <td className="num">
                          {g.n_buyers}
                          {g.n_sellers ? <span className="muted"> / {g.n_sellers}</span> : null}
                        </td>
                        <td className="num hide-sm pos">{g.buy_usd ? money(g.buy_usd, true) : "—"}</td>
                        <td className="num hide-sm neg">{g.sell_usd ? money(g.sell_usd, true) : "—"}</td>
                        <td className={`num ${g.net_usd >= 0 ? "pos" : "neg"}`}>
                          <b>{money(g.net_usd, true)}</b>
                        </td>
                        <td className="num hide-sm muted nowrap">{fmtDate(lang, g.last_buy)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title={t("radar.recent")}>
            {data.recent.length === 0 ? (
              <Empty>{t("radar.none")}</Empty>
            ) : (
              <ul className="feed">
                {data.recent.slice(0, 20).map((r, i) => (
                  <li key={i} className="feed-item">
                    <PersonCell
                      slug={r.slug}
                      name={r.full_name}
                      photo={r.photo_url}
                      sub={
                        <>
                          {roleLabel(lang, r.role)}
                          {r.linked && (
                            <>
                              {" · "}
                              <span className="via-holding">{t("radar.via", { h: r.linked })}</span>
                            </>
                          )}
                        </>
                      }
                    />
                    <div className="feed-right">
                      <span className="pos">
                        ▲ {r.market_symbol ? <Link to={`/action/${encodeURIComponent(r.market_symbol)}`}>{r.company}</Link> : r.company}
                      </span>
                      <span className="muted small">
                        {r.amount_usd !== null ? money(r.amount_usd, true) : "—"} · {fmtDate(lang, r.tx_date)}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <p className="muted small">{t("radar.note")}</p>
        </>
      )}
    </div>
  );
}
