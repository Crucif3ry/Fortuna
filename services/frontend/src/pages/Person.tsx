import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  api,
  ApiError,
  type Activity,
  type PersonDetail,
  type PositionsResult,
  type SectorRow,
  type TxResult,
  type UnlistedHolding,
} from "../api";
import { ActivityChart, FlowBars, PerformanceChart, PortfolioPie, SectorBars } from "../components/charts";
import { AlertButton, ExportMenu, LockedRows, ProBadge, ProTeaser } from "../components/pro";
import { Amount, Both, Avatar, Card, CategoryTag, CountryTag, Empty, Kpi, Loading, Pager, Segmented, PeaBadge, TxBadge, TxFlags, Tw } from "../components/ui";
import { fmtDate, fmtNumber, fmtPct, perfClass, SOURCE_LABEL } from "../format";
import { orgLabel, roleLabel, sectorLabel } from "../i18n";
import { useSession } from "../session";

type SortKey = "value_usd" | "perf_pct" | "weight_pct" | "name";
type TxFilter = "ALL" | "BUY" | "SELL" | "REAL";

export function PersonPage() {
  const { slug = "" } = useParams();
  const { money, user, favorites, toggleFavorite, settings, t, lang, plan, isPro } = useSession();
  const [person, setPerson] = useState<PersonDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [posRes, setPosRes] = useState<PositionsResult | null>(null);
  const [sectors, setSectors] = useState<SectorRow[]>([]);
  const [activity, setActivity] = useState<Activity | null>(null);
  const [unlisted, setUnlisted] = useState<UnlistedHolding[]>([]);
  const [txs, setTxs] = useState<TxResult | null>(null);
  const [txFilter, setTxFilter] = useState<TxFilter>("ALL");
  const [txPage, setTxPage] = useState(0);
  const [sortKey, setSortKey] = useState<SortKey>("value_usd");
  const [showAll, setShowAll] = useState(false);
  const POS_LIMIT = 25;
  const TX_PAGE = 25;

  useEffect(() => {
    setPerson(null);
    setError(null);
    setPosRes(null);
    setActivity(null);
    api
      .person(slug)
      .then(setPerson)
      .catch((e) => setError(e instanceof ApiError && e.status === 404 ? "notFound" : "error"));
  }, [slug, plan]);

  // gratuit : détail chargé seulement pour une fiche du Top 10 (sinon l'API répond 402) ; Pro : en parallèle
  const canLoad = isPro || (person?.slug === slug && !person.locked);
  useEffect(() => {
    if (!canLoad) return;
    api.positions(slug).then(setPosRes).catch(() => setPosRes({ items: [], locked: 0, locked_value_usd: 0 }));
    api.sectors(slug).then(setSectors).catch(() => setSectors([]));
    api.activity(slug).then(setActivity).catch(() => setActivity({ monthly: [], top: [], sectors: [], n_traded: 0 }));
    api.unlisted(slug).then(setUnlisted).catch(() => setUnlisted([]));
  }, [slug, plan, canLoad]); // le plan change ce que l'API renvoie (limites du gratuit)

  useEffect(() => setTxPage(0), [txFilter, slug, plan]);
  useEffect(() => {
    setTxs(null);
    if (!canLoad) return;
    api
      .transactions(slug, {
        type: txFilter === "ALL" || txFilter === "REAL" ? undefined : txFilter,
        real: txFilter === "REAL" || undefined,
        limit: TX_PAGE,
        offset: txPage * TX_PAGE,
      })
      .then(setTxs)
      .catch(() => setTxs({ total: 0, items: [], snapshots: [], locked: 0, locked_snapshots: 0, history_days: null }));
  }, [slug, txFilter, txPage, plan, canLoad]);

  const positions = posRes?.items ?? null;

  const shown = useMemo(() => {
    if (!positions) return [];
    let list = positions;
    if (settings.hide_small_positions) list = list.filter((p) => (p.weight_pct ?? 0) >= 0.5);
    return [...list].sort((a, b) => {
      if (sortKey === "name") return (a.ticker ?? a.name).localeCompare(b.ticker ?? b.name);
      return ((b[sortKey] as number | null) ?? -Infinity) - ((a[sortKey] as number | null) ?? -Infinity);
    });
  }, [positions, sortKey, settings.hide_small_positions]);

  if (error) return <Empty>{t(error === "notFound" ? "person.notFound" : "common.error")}</Empty>;
  if (!person) return <Loading />;

  const isFav = favorites.has(person.slug);
  const isActivity = person.profile_kind === "activity";
  // profil « opérations seulement » mais portefeuille reconstitué valorisé (Trump, Pelosi…) : on affiche aussi
  // la valorisation et la performance, avec les flux dans la carte d'activité
  const valuedActivity = isActivity && person.total_value_usd > 0;
  const hasFlows = person.n_buys + person.n_sells > 0;
  const best = positions?.filter((p) => p.perf_pct !== null).sort((a, b) => (b.perf_pct ?? 0) - (a.perf_pct ?? 0))[0];
  const traded = activity?.n_traded;

  const periodKpi = (
    <Kpi
      label={`${t("kpi.periodPerf")} · ${t("period.1y")}`}
      value={<span title={t("kpi.periodHelp", { c: Math.round(person.perf_coverage_pct ?? 0) })}>{fmtPct(lang, person.perf_1y)}</span>}
      tone={perfClass(person.perf_1y)}
      sub={
        <>
          {t("period.short3y")}{" "}
          <span className={perfClass(person.perf_3y)}>{fmtPct(lang, person.perf_3y)}</span> · {t("period.short5y")}{" "}
          <span className={perfClass(person.perf_5y)}>{fmtPct(lang, person.perf_5y)}</span>
        </>
      }
    />
  );
  const hasPeriodPerf = person.perf_1m !== null || person.perf_1y !== null || person.perf_3y !== null || person.perf_5y !== null;

  const flowKpis = (
    <>
      <Kpi
        label={t("kpi.buys")}
        value={<span className="pos">▲ {fmtNumber(lang, person.n_buys)}</span>}
        sub={t("kpi.volume", { v: money(person.buy_volume_usd, true) })}
      />
      <Kpi
        label={t("kpi.sells")}
        value={<span className="neg">▼ {fmtNumber(lang, person.n_sells)}</span>}
        sub={t("kpi.volume", { v: money(person.sell_volume_usd, true) })}
      />
      <Kpi
        label={t("kpi.netFlow")}
        value={money(person.buy_volume_usd - person.sell_volume_usd, true)}
        tone={perfClass(person.buy_volume_usd - person.sell_volume_usd)}
        sub={t("kpi.netFlowSub")}
      />
    </>
  );

  const head = (
    <>
      <header className="profile-head">
        <Avatar url={person.photo_url} name={person.full_name} size="lg" />
        <div className="profile-id">
          <h1>{person.full_name}</h1>
          <div className="profile-meta">
            <CountryTag country={person.country} />
            <CategoryTag category={person.category} />
            {person.is_entity && <span className="tag">{t("person.entity")}</span>}
            {person.role && <span>{roleLabel(lang, person.role)}</span>}
            {person.organization && <span className="muted">· {orgLabel(lang, person.organization)}</span>}
            {person.party && <span className="muted">· {person.party}</span>}
          </div>
          {person.committees?.length > 0 && (
            <div className="profile-committees">
              <span className="muted small">
                <Tw k="committee.title" />
              </span>
              {person.committees.map((c) => (
                <span
                  key={c.id}
                  className={`tag ${c.sectors.length ? "tag-committee" : ""}`}
                  title={[c.name, c.role, c.sectors.length ? t("committee.sectors", { s: c.sectors.map((x) => sectorLabel(lang, x)).join(", ") }) : null].filter(Boolean).join(" · ")}
                >
                  {c.sectors.length > 0 && <span aria-hidden="true">⚖ </span>}
                  <Both render={(l) => (l === "fr" ? c.label_fr : c.label_en)} />
                </span>
              ))}
            </div>
          )}
        </div>
        <div className="profile-actions">
          <AlertButton slug={person.slug} name={person.full_name} />
          <ExportMenu slug={person.slug} />
          {positions && positions.length > 0 && (
            <Link to={isPro ? `/copier?personne=${encodeURIComponent(person.slug)}` : "/tarifs"} className="btn btn-ghost" title={t("copy.title")}>
              {isPro ? "⧉" : "🔒"} <Tw k="person.copy" />
            </Link>
          )}
          {user ? (
            <button className={`btn ${isFav ? "btn-ghost" : "btn-primary"}`} onClick={() => toggleFavorite(person.slug)}>
              <Tw k={isFav ? "person.following" : "person.follow"} />
            </button>
          ) : (
            <Link to="/connexion" className="btn btn-ghost">
              <Tw k="person.loginToFollow" />
            </Link>
          )}
        </div>
      </header>
    </>
  );

  if (person.locked)
    // plan gratuit, fiche hors Top 10 : identité seulement (l'API ne renvoie ni valorisation ni opérations)
    return (
      <div className="stack">
        {head}
        <div className="kpis">
          <Kpi label={t("kpi.declaredTx")} value={fmtNumber(lang, person.n_transactions)} sub={t("kpi.lastActivity", { d: fmtDate(lang, person.last_activity) })} />
          <Kpi label={t("kpi.totalValue")} value="🔒" sub={t("plan.lockedProfile")} />
        </div>
        <ProTeaser title={t("plan.lockedTitle")} text={t("plan.lockedText", { name: person.full_name })} />
      </div>
    );

  return (
    <div className="stack">
      {head}

      {isActivity && !valuedActivity ? (
        <div className="kpis">
          {flowKpis}
          {hasPeriodPerf && periodKpi}
          <Kpi label={t("kpi.tradedStocks")} value={traded === undefined ? "…" : fmtNumber(lang, traded)} sub={t("kpi.since", { d: fmtDate(lang, person.first_activity) })} />
          <Kpi label={t("kpi.declaredTx")} value={fmtNumber(lang, person.n_transactions)} sub={t("kpi.lastActivity", { d: fmtDate(lang, person.last_activity) })} />
        </div>
      ) : (
        <div className="kpis">
          <Kpi
            label={valuedActivity ? t("kpi.estValue") : t("kpi.totalValue")}
            value={
              <>
                {person.has_floor_values && <span className="muted">≥ </span>}
                {money(person.total_value_usd, true)}
              </>
            }
            sub={
              person.has_floor_values
                ? t("kpi.floor")
                : valuedActivity
                  ? t("kpi.rebuiltLines", { n: person.n_positions })
                  : t("kpi.listedLines", { n: person.n_positions })
            }
          />
          <Kpi
            label={t("kpi.totalPerf")}
            value={fmtPct(lang, person.perf_pct)}
            tone={perfClass(person.perf_pct)}
            sub={person.total_cost_usd ? t("kpi.estCost", { v: money(person.total_cost_usd, true) }) : t("kpi.unknownCost")}
          />
          {periodKpi}
          <Kpi
            label={t("kpi.unrealized")}
            value={money(person.unrealized_usd, true)}
            tone={perfClass(person.unrealized_usd)}
            sub={t("kpi.realized", { v: money(person.realized_usd, true) })}
          />
          <Kpi
            label={t("kpi.bestLine")}
            value={best ? best.ticker ?? best.name : "—"}
            sub={best ? <span className={perfClass(best.perf_pct)}>{fmtPct(lang, best.perf_pct)}</span> : "—"}
          />
          <Kpi label={t("kpi.declaredTx")} value={fmtNumber(lang, person.n_transactions)} sub={t("kpi.lastActivity", { d: fmtDate(lang, person.last_activity) })} />
        </div>
      )}

      {hasFlows && activity && (activity.monthly.length > 0 || activity.top.length > 0) && (
        <>
          <Card title={t("person.activity")} subtitle={isActivity ? t("person.activityHelp") : undefined}>
            {(!isActivity || valuedActivity) && <div className="kpis kpis-inline">{flowKpis}</div>}
            <h3 className="subhead">{t("person.monthly")}</h3>
            <ActivityChart monthly={activity.monthly} />
          </Card>
          <div className="grid-2-1">
            <Card title={t("person.topTraded")}>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("col.stock")}</th>
                      <th className="num">{t("col.buys")}</th>
                      <th className="num">{t("col.sells")}</th>
                      <th className="num hide-sm">{t("col.net")}</th>
                      <th className="num hide-sm">{t("col.last")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activity.top.map((r, i) => (
                      <tr key={i}>
                        <td>
                          <div className="cell-person">
                            {r.market_symbol ? (
                              <Link to={`/action/${encodeURIComponent(r.market_symbol)}`} className="ticker">
                                {r.ticker}
                              </Link>
                            ) : null}
                            <span className="muted small ellipsis" title={r.name}>
                              {r.name}
                            </span>
                          </div>
                        </td>
                        <td className="num">
                          <span className="pos">▲ {r.n_buys}</span>
                          <div className="muted small">{money(r.buy_usd, true)}</div>
                        </td>
                        <td className="num">
                          <span className="neg">▼ {r.n_sells}</span>
                          <div className="muted small">{money(r.sell_usd, true)}</div>
                        </td>
                        <td className={`num hide-sm ${perfClass(r.buy_usd - r.sell_usd)}`}>{money(r.buy_usd - r.sell_usd, true)}</td>
                        <td className="num hide-sm muted">{fmtDate(lang, r.last_date)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            <Card title={t("person.sectorFlows")}>
              {activity.sectors.length === 0 ? (
                <Empty>{t("person.noSectors")}</Empty>
              ) : (
                <FlowBars
                  rows={activity.sectors.slice(0, 10).map((s) => ({ label: sectorLabel(lang, s.sector), buy: s.buy_usd, sell: s.sell_usd }))}
                />
              )}
            </Card>
          </div>
        </>
      )}

      {(!isActivity || (positions && positions.length > 0)) && (
        <div className="grid-2">
          <Card title={isActivity ? t("person.portfolioRebuilt") : t("person.portfolio")}>
            {!positions ? (
              <Loading />
            ) : positions.length === 0 ? (
              <Empty>{t("person.noPositions")}</Empty>
            ) : (
              <PortfolioPie positions={positions} lockedValue={posRes?.locked_value_usd} lockedCount={posRes?.locked} />
            )}
          </Card>
          <Card title={t("person.sectors")}>
            {sectors.length === 0 ? <Empty>{t("person.noSectors")}</Empty> : <SectorBars sectors={sectors} />}
            {person.top_sector && <p className="muted small">{t("person.topSector", { s: sectorLabel(lang, person.top_sector) })}</p>}
          </Card>
        </div>
      )}

      {positions && positions.length > 0 &&
        (isPro ? (
          <Card title={<>{t("perf.title")} <ProBadge /></>} subtitle={t("perf.subtitle", { b: "S&P 500 / CAC 40 / DAX…" })}>
            <PerformanceChart slug={person.slug} />
          </Card>
        ) : (
          <Card title={t("perf.titleFree")} subtitle={t("perf.subtitleFree")}>
            <PerformanceChart slug={person.slug} />
          </Card>
        ))}

      {positions && positions.length > 0 && (
        <Card
          title={t("person.positions")}
          actions={
            <Segmented<SortKey>
              label={t("person.positions")}
              value={sortKey}
              onChange={setSortKey}
              options={[
                { value: "value_usd", label: <Tw k="pos.byValue" /> },
                { value: "perf_pct", label: <Tw k="pos.byPerf" /> },
                { value: "name", label: <Tw k="pos.az" /> },
              ]}
            />
          }
        >
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("col.stock")}</th>
                  <th className="hide-sm">{t("col.sector")}</th>
                  <th className="num">{t("col.shares")}</th>
                  <th className="num hide-sm">{t("col.avgCost")}</th>
                  <th className="num hide-sm">{t("col.price")}</th>
                  <th className="num">{t("col.valueShort")}</th>
                  <th className="num">{t("col.weight")}</th>
                  <th className="num">{t("col.perf")}</th>
                </tr>
              </thead>
              <tbody>
                {(showAll ? shown : shown.slice(0, POS_LIMIT)).map((p) => (
                  <tr key={p.security_id}>
                    <td>
                      <div className="cell-person">
                        {p.market_symbol ? (
                          <Link to={`/action/${encodeURIComponent(p.market_symbol)}`} className="ticker">
                            {p.ticker ?? p.market_symbol}
                          </Link>
                        ) : (
                          <span className="ticker">{p.ticker ?? "—"}</span>
                        )}
                        <PeaBadge ok={p.pea_eligible} />
                        <span className="muted small ellipsis">{p.name}</span>
                      </div>
                    </td>
                    <td className="hide-sm muted">{sectorLabel(lang, p.sector)}</td>
                    <td className="num">{fmtNumber(lang, p.shares)}</td>
                    <td className="num hide-sm">{money(p.avg_cost_usd)}</td>
                    <td className="num hide-sm">{money(p.price_usd)}</td>
                    <td className="num">
                      {p.is_floor && <span className="muted">≥ </span>}
                      {money(p.value_usd, true)}
                    </td>
                    <td className="num">{p.weight_pct !== null ? `${p.weight_pct.toFixed(1)} %` : "—"}</td>
                    <td className={`num ${perfClass(p.perf_pct)}`}>{fmtPct(lang, p.perf_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {posRes && posRes.locked > 0 && (
            <LockedRows message={t("pro.lockedPositions", { n: posRes.locked, v: money(posRes.locked_value_usd, true) })} cols={6} rows={2} />
          )}
          {shown.length > POS_LIMIT && (
            <button type="button" className="btn btn-ghost show-all" onClick={() => setShowAll(!showAll)}>
              {showAll ? t("person.showLess") : t("person.showAll", { n: shown.length })}
            </button>
          )}
          <p className="muted small note"><Tw k="person.estimates" block /></p>
          {positions?.some((p) => p.pea_eligible) && <p className="muted small note"><Tw k="pea.note" block /></p>}
          {person.has_floor_values && <p className="muted small note">{t("person.floorNote")}</p>}
        </Card>
      )}

      <Card
        title={t("person.history")}
        subtitle={txs?.history_days ? t("pro.freeHistory") : undefined}
        actions={
          <Segmented<TxFilter>
            label={t("person.history")}
            value={txFilter}
            onChange={setTxFilter}
            options={[
              { value: "ALL", label: <Tw k="tx.all" /> },
              { value: "BUY", label: <Tw k="tx.buys" /> },
              { value: "SELL", label: <Tw k="tx.sells" /> },
              { value: "REAL", label: <Tw k="tx.real" />, title: t("tx.realHelp") },
            ]}
          />
        }
      >
        {!txs ? (
          <Loading />
        ) : txs.items.length === 0 ? (
          txs.locked > 0 ? null : <Empty>{txFilter === "ALL" ? t("person.noTx") : t("person.noTxType")}</Empty>
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("col.date")}</th>
                    <th>{t("col.operation")}</th>
                    <th>{t("col.asset")}</th>
                    <th className="num">{t("col.amount")}</th>
                    <th className="num hide-sm">{t("col.shares")}</th>
                    <th className="hide-sm">{t("col.source")}</th>
                  </tr>
                </thead>
                <tbody>
                  {txs.items.map((x) => (
                    <tr key={x.id}>
                      <td className="nowrap">{fmtDate(lang, x.tx_date)}</td>
                      <td>
                        <TxBadge type={x.tx_type} />
                        <TxFlags t={x} />
                      </td>
                      <td>
                        <div className="cell-person">
                          {x.market_symbol ? (
                            <Link to={`/action/${encodeURIComponent(x.market_symbol)}`} className="ticker">
                              {x.ticker}
                            </Link>
                          ) : null}
                          <PeaBadge ok={x.pea_eligible} />
                          <span className="muted small ellipsis" title={x.asset_description}>
                            {x.security_name ?? x.asset_description}
                          </span>
                        </div>
                      </td>
                      <td className="num nowrap">
                        <Amount t={x} />
                      </td>
                      <td className="num hide-sm">
                        {x.shares ? fmtNumber(lang, x.shares) : "—"}
                        {x.price ? <span className="muted small"> @ {money(x.price, { from: x.currency })}</span> : null}
                      </td>
                      <td className="hide-sm">
                        {x.source_url ? (
                          <a href={x.source_url} target="_blank" rel="noreferrer noopener" className="muted small">
                            {SOURCE_LABEL[x.source] ?? x.source} ↗
                          </a>
                        ) : (
                          <span className="muted small">{SOURCE_LABEL[x.source] ?? x.source}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={txPage} total={txs.total} size={TX_PAGE} onPage={setTxPage} />
          </>
        )}
        {txs && txs.locked > 0 && (txPage + 1) * TX_PAGE >= txs.total && (
          <LockedRows message={t("pro.lockedTx", { n: txs.locked, d: txs.history_days ?? 30 })} cols={6} rows={Math.min(4, txs.locked)} />
        )}
        {txs && txs.snapshots.length > 0 && (
          <>
            <h3 className="subhead">{t("person.snapshots")}</h3>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("col.snapshotDate")}</th>
                    <th>{t("col.source")}</th>
                    <th className="num">{t("col.lines")}</th>
                    <th className="num">{t("col.declaredValue")}</th>
                    <th className="hide-sm">{t("col.filedOn")}</th>
                  </tr>
                </thead>
                <tbody>
                  {txs.snapshots.map((s) => (
                    <tr key={`${s.source}-${s.source_ref}`}>
                      <td>{fmtDate(lang, s.as_of_date)}</td>
                      <td>
                        {s.source_url ? (
                          <a href={s.source_url} target="_blank" rel="noreferrer noopener">
                            {SOURCE_LABEL[s.source] ?? s.source} ↗
                          </a>
                        ) : (
                          SOURCE_LABEL[s.source] ?? s.source
                        )}
                      </td>
                      <td className="num">{s.lines}</td>
                      <td className="num">{s.value !== null ? money(s.value, { compact: true, from: s.currency }) : "—"}</td>
                      <td className="hide-sm muted">{fmtDate(lang, s.filed_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {txs.locked_snapshots > 0 && <LockedRows message={t("pro.lockedSnapshots", { n: txs.locked_snapshots })} cols={5} rows={2} />}
          </>
        )}
      </Card>

      {unlisted.length > 0 && (
        <Card title={t("person.unlisted")}>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("col.company")}</th>
                  <th className="num">{t("col.parts")}</th>
                  <th className="num">{t("col.declaredValue")}</th>
                  <th className="hide-sm">{t("col.date")}</th>
                </tr>
              </thead>
              <tbody>
                {unlisted.map((u, i) => (
                  <tr key={i}>
                    <td>{u.asset_description}</td>
                    <td className="num">{fmtNumber(lang, u.shares)}</td>
                    <td className="num">
                      {u.value !== null ? (
                        <>
                          {u.source === "uk_parliament" && <span className="muted">≥ </span>}
                          {money(u.value, { from: u.currency })}
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="hide-sm muted">{fmtDate(lang, u.as_of_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Card title={t("person.sources")}>
        <ul className="sources">
          {person.sources.map((s) => (
            <li key={s.source}>
              <b>{s.label}</b> — {t("person.sourceLine", { n: s.n, d: fmtDate(lang, s.last) })}{" "}
              {s.url && (
                <a href={s.url} target="_blank" rel="noreferrer noopener">
                  {t("person.officialSite")}
                </a>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
