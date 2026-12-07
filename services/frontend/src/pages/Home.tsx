import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Country, type Favorite, type FeedItem, type Overview, type PersonSummary } from "../api";
import { Flag } from "../components/Flag";
import { SearchBox } from "../components/SearchBox";
import { Amount, Avatar, Both, Card, CategoryTag, CountryTag, Empty, Loading, Pager, PersonCell, Segmented, Tw, TxBadge, TxFlags } from "../components/ui";
import { COUNTRIES, countryLabel, fmtDate, fmtNumber, fmtPct, perfClass, SOURCE_LABEL } from "../format";
import { orgLabel, roleLabel } from "../i18n";
import { useSession } from "../session";
import { DigestSignup } from "./Recap";

type CountryF = "ALL" | Country;
type CategoryF = "ALL" | "politician" | "investor" | "executive";
type SortF = "value" | "perf" | "activity" | "volume";
type PeriodF = "total" | "1m" | "1y" | "3y" | "5y";

/** Performance affichée selon la période choisie (depuis l'achat, ou portefeuille actuel sur 1 mois / 1 an / 3 ans / 5 ans). */
export function periodPerf(p: PersonSummary, period: PeriodF): number | null {
  return period === "total" ? p.perf_pct : p[`perf_${period}`];
}

/** Valeur principale d'une ligne : valorisation si connue, sinon le flux déclaré (achats / ventes). */
export function PersonFigure({ p }: { p: PersonSummary }) {
  const { money, t } = useSession();
  if (p.total_value_usd > 0)
    return (
      <span>
        {p.has_floor_values && <span className="muted" title={t("kpi.floor")}>≥ </span>}
        {money(p.total_value_usd, true)}
      </span>
    );
  if (p.n_buys || p.n_sells)
    return (
      <span className="flow-mini" title={t("flow.summary", { b: p.n_buys, s: p.n_sells })}>
        <span className="pos">▲ {money(p.buy_volume_usd, true)}</span>
        <span className="neg">▼ {money(p.sell_volume_usd, true)}</span>
      </span>
    );
  return <span className="muted">—</span>;
}

export function Home() {
  const { settings, user, money, t, lang, plan } = useSession();
  const [country, setCountry] = useState<CountryF>(settings.default_country);
  const [category, setCategory] = useState<CategoryF>("ALL");
  const [sort, setSort] = useState<SortF>("value");
  const [period, setPeriod] = useState<PeriodF>("1y");
  const [persons, setPersons] = useState<{ total: number; items: PersonSummary[] } | null>(null);
  const [feed, setFeed] = useState<FeedItem[] | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [favorites, setFavorites] = useState<Favorite[]>([]);
  const [page, setPage] = useState(0);
  const PAGE = 20;

  useEffect(() => setCountry(settings.default_country), [settings.default_country]);
  useEffect(() => setPage(0), [country, category, sort, period]);

  useEffect(() => {
    setPersons(null);
    api
      .persons({
        country: country === "ALL" ? undefined : country,
        category: category === "ALL" ? undefined : category,
        sort: sort === "perf" && period !== "total" ? `perf_${period}` : sort,
        limit: PAGE,
        offset: page * PAGE,
      })
      .then(setPersons)
      .catch(() => setPersons({ total: 0, items: [] }));
  }, [country, category, sort, period, page, plan]); // gratuit : fiches hors Top 10 verrouillées

  useEffect(() => {
    api.recent({ country: country === "ALL" ? undefined : country, limit: 15 }).then(setFeed).catch(() => setFeed([]));
  }, [country, plan]);

  useEffect(() => {
    api.overview().then(setOverview).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (user) api.favorites().then(setFavorites).catch(() => setFavorites([]));
    else setFavorites([]);
  }, [user]);

  const byCountry = (c: Country) => overview?.counts.filter((x) => x.country === c).reduce((s, x) => s + x.n, 0) ?? 0;

  return (
    <div className="stack">
      <section className="hero">
        <div className="hero-inner">
          <p className="eyebrow">Fortuna · Insider & political disclosures</p>
          <h1>
            <Tw k="home.title" block />
          </h1>
          <p className="hero-sub">
            <Tw k="home.subtitle" block />
          </p>
          <SearchBox large autoFocus />
          {overview && (
            <dl className="hero-stats">
              <div>
                <dt>
                  <Tw k="home.people" block />
                </dt>
                <dd>{fmtNumber(lang, overview.totals.persons)}</dd>
              </div>
              <div>
                <dt>
                  <Tw k="kpi.declaredTx" block />
                </dt>
                <dd>{fmtNumber(lang, overview.totals.transactions)}</dd>
              </div>
              <div>
                <dt>
                  <Tw k="person.snapshots" block />
                </dt>
                <dd>{fmtNumber(lang, overview.totals.holdings)}</dd>
              </div>
              <div>
                <dt>
                  <Tw k="filter.country" block />
                </dt>
                <dd className="flags">
                  {COUNTRIES.map((c) => (
                    <Flag key={c} country={c} size={14} />
                  ))}
                </dd>
              </div>
            </dl>
          )}
        </div>
      </section>

      {user && favorites.length > 0 && (
        <Card title={t("home.following")}>
          <div className="fav-grid">
            {favorites.map((f) => (
              <Link key={f.slug} to={`/personne/${f.slug}`} className="fav">
                <Avatar url={f.photo_url} name={f.full_name} />
                <span className="fav-body">
                  <span className="fav-name">
                    <Flag country={f.country} title={false} /> {f.full_name}
                  </span>
                  <span className="muted small">{orgLabel(lang, f.organization) || roleLabel(lang, f.role)}</span>
                  <span className="fav-figs">
                    {f.total_value_usd ? <b>{money(f.total_value_usd, true)}</b> : null}
                    <span className={perfClass(f.perf_pct)}>{fmtPct(lang, f.perf_pct)}</span>
                  </span>
                </span>
              </Link>
            ))}
          </div>
        </Card>
      )}

      <div className="filters">
        <div className="chips" role="radiogroup" aria-label={t("filter.country")}>
          {(["ALL", ...COUNTRIES] as CountryF[]).map((c) => (
            <button
              key={c}
              type="button"
              role="radio"
              aria-checked={country === c}
              className={`chip ${country === c ? "on" : ""}`}
              onClick={() => setCountry(c)}
            >
              {c === "ALL" ? (
                <Tw k="filter.all" />
              ) : (
                <>
                  <Flag country={c} title={false} /> <Both render={(l) => countryLabel(l, c)} />
                </>
              )}
              {c !== "ALL" && overview && <span className="chip-count">{byCountry(c)}</span>}
            </button>
          ))}
        </div>
        <div className="filters-row">
          <Segmented<CategoryF>
            label={t("filter.category")}
            value={category}
            onChange={setCategory}
            options={[
              { value: "ALL", label: <Tw k="filter.all" /> },
              { value: "politician", label: <Tw k="filter.politicians" /> },
              { value: "investor", label: <Tw k="filter.investors" /> },
              { value: "executive", label: <Tw k="filter.executives" /> },
            ]}
          />
          <Segmented<SortF>
            label={t("filter.sort")}
            value={sort}
            onChange={setSort}
            options={[
              { value: "value", label: <Tw k="sort.value" /> },
              { value: "volume", label: <Tw k="sort.volume" /> },
              { value: "perf", label: <Tw k="sort.perf" /> },
              { value: "activity", label: <Tw k="sort.activity" /> },
            ]}
          />
          <Segmented<PeriodF>
            label={t("period.label")}
            value={period}
            onChange={setPeriod}
            options={(["1m", "1y", "3y", "5y", "total"] as const).map((v) => ({ value: v, label: <Tw k={`period.${v}`} /> }))}
          />
        </div>
      </div>

      <div className="grid-2-1">
        <Card
          title={t("home.people")}
          actions={persons && <span className="muted small">{t("home.results", { n: fmtNumber(lang, persons.total) })}</span>}
        >
          {!persons ? (
            <Loading />
          ) : persons.items.length === 0 ? (
            <Empty>{t("home.noData")}</Empty>
          ) : (
            <>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("col.name")}</th>
                      <th className="hide-sm">{t("col.category")}</th>
                      <th className="num">
                        <Tw k="col.value" /> / <Tw k="col.flow" />
                      </th>
                      <th className="num">
                        <Tw k="col.perf" />{" "}
                        <span className="muted small">
                          <Tw k={`period.${period}`} />
                        </span>
                      </th>
                      <th className="num hide-sm">{t("col.lastActivity")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {persons.items.map((p) => (
                      <tr key={p.slug}>
                        <td>
                          <PersonCell
                            slug={p.slug}
                            name={p.full_name}
                            photo={p.photo_url}
                            locked={p.locked}
                            sub={
                              <>
                                <CountryTag country={p.country} /> {orgLabel(lang, p.organization) || roleLabel(lang, p.role)}
                              </>
                            }
                          />
                        </td>
                        <td className="hide-sm">
                          <CategoryTag category={p.category} />
                        </td>
                        <td className="num">
                          <PersonFigure p={p} />
                          {p.total_value_usd === 0 && (p.n_buys > 0 || p.n_sells > 0) && (
                            <div className="muted small">{t("flow.summary", { b: p.n_buys, s: p.n_sells })}</div>
                          )}
                        </td>
                        <td className={`num ${perfClass(periodPerf(p, period))}`}>{fmtPct(lang, periodPerf(p, period))}</td>
                        <td className="num hide-sm muted">{fmtDate(lang, p.last_activity)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pager page={page} total={persons.total} size={PAGE} onPage={setPage} />
            </>
          )}
        </Card>

        <Card title={t("home.feed")}>
          {!feed ? (
            <Loading />
          ) : feed.length === 0 ? (
            <Empty>{t("home.noFeed")}</Empty>
          ) : (
            <ul className="feed">
              {feed.map((f, i) => (
                <li key={i}>
                  <Avatar url={f.photo_url} name={f.full_name} size="sm" />
                  <div className="feed-body">
                    <div className="feed-top">
                      <TxBadge type={f.tx_type} />
                      <TxFlags t={f} />
                      {f.market_symbol ? (
                        <Link to={`/action/${encodeURIComponent(f.market_symbol)}`} className="ticker">
                          {f.ticker}
                        </Link>
                      ) : (
                        <span className="muted small ellipsis">{f.asset_description}</span>
                      )}
                      <span className="feed-amount">
                        <Amount t={f} />
                      </span>
                    </div>
                    <div className="feed-bottom muted small">
                      <Flag country={f.country} size={12} /> <Link to={`/personne/${f.slug}`}>{f.full_name}</Link> · {fmtDate(lang, f.tx_date)} ·{" "}
                      {SOURCE_LABEL[f.source] ?? f.source}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <section className="card recap-promo">
        <div>
          <h2>
            <Tw k="recap.homeTitle" />
          </h2>
          <p className="muted">
            <Tw k="recap.homeText" block /> <Link to="/recap">{t("recap.seeLast")}</Link>
          </p>
        </div>
        <DigestSignup compact />
      </section>
    </div>
  );
}
