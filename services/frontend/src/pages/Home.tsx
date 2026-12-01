import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Favorite, type FeedItem, type Overview, type PersonSummary } from "../api";
import { SearchBox } from "../components/SearchBox";
import { Card, CategoryTag, CountryTag, Empty, Loading, PersonLink, Segmented, TxBadge } from "../components/ui";
import { COUNTRY_FLAG, SOURCE_LABEL, fmtDate, fmtNative, fmtPct, perfClass } from "../format";
import { useSession } from "../session";

type CountryF = "ALL" | "US" | "CA" | "FR" | "IT";
type CategoryF = "ALL" | "politician" | "investor" | "executive";

export function Home() {
  const { settings, user, money } = useSession();
  const [country, setCountry] = useState<CountryF>(settings.default_country);
  const [category, setCategory] = useState<CategoryF>("ALL");
  const [sort, setSort] = useState<"value" | "perf" | "activity">("value");
  const [persons, setPersons] = useState<{ total: number; items: PersonSummary[] } | null>(null);
  const [feed, setFeed] = useState<FeedItem[] | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [favorites, setFavorites] = useState<Favorite[]>([]);
  const [page, setPage] = useState(0);
  const PAGE = 20;

  useEffect(() => setCountry(settings.default_country), [settings.default_country]);
  useEffect(() => setPage(0), [country, category, sort]);

  useEffect(() => {
    setPersons(null);
    api
      .persons({
        country: country === "ALL" ? undefined : country,
        category: category === "ALL" ? undefined : category,
        sort,
        limit: PAGE,
        offset: page * PAGE,
      })
      .then(setPersons)
      .catch(() => setPersons({ total: 0, items: [] }));
  }, [country, category, sort, page]);

  useEffect(() => {
    api.recent({ country: country === "ALL" ? undefined : country, limit: 15 }).then(setFeed).catch(() => setFeed([]));
  }, [country]);

  useEffect(() => {
    api.overview().then(setOverview).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (user) api.favorites().then(setFavorites).catch(() => setFavorites([]));
    else setFavorites([]);
  }, [user]);

  return (
    <div className="stack">
      <section className="hero">
        <h1>Qui achète quoi ?</h1>
        <p className="muted">
          Portefeuilles et transactions boursières déclarés par les élus, investisseurs et dirigeants des États-Unis, du
          Canada, de France et d'Italie, d'après les sources officielles (STOCK Act, SEC 13F et Form 4, HATVP).
        </p>
        <SearchBox large autoFocus />
        {overview && (
          <p className="hero-stats muted small">
            {overview.totals.persons.toLocaleString("fr-FR")} personnes · {overview.totals.transactions.toLocaleString("fr-FR")}{" "}
            transactions · {overview.totals.holdings.toLocaleString("fr-FR")} lignes de portefeuille déclarées
          </p>
        )}
      </section>

      {user && favorites.length > 0 && (
        <Card title="Mes personnes suivies">
          <div className="fav-grid">
            {favorites.map((f) => (
              <Link key={f.slug} to={`/personne/${f.slug}`} className="fav">
                <span className="fav-name">
                  {COUNTRY_FLAG[f.country]} {f.full_name}
                </span>
                <span className="muted small">{f.organization ?? f.role}</span>
                <span className="fav-figs">
                  <b>{money(f.total_value_usd, true)}</b> <span className={perfClass(f.perf_pct)}>{fmtPct(f.perf_pct)}</span>
                </span>
              </Link>
            ))}
          </div>
        </Card>
      )}

      <div className="filters">
        <Segmented<CountryF>
          label="Pays"
          value={country}
          onChange={setCountry}
          options={[
            { value: "ALL", label: "Tous" },
            { value: "US", label: "🇺🇸 US" },
            { value: "CA", label: "🇨🇦 Canada" },
            { value: "FR", label: "🇫🇷 France" },
            { value: "IT", label: "🇮🇹 Italie" },
          ]}
        />
        <Segmented<CategoryF>
          label="Catégorie"
          value={category}
          onChange={setCategory}
          options={[
            { value: "ALL", label: "Tous" },
            { value: "politician", label: "Élus" },
            { value: "investor", label: "Investisseurs" },
            { value: "executive", label: "Dirigeants" },
          ]}
        />
        <Segmented
          label="Tri"
          value={sort}
          onChange={setSort}
          options={[
            { value: "value", label: "Valorisation" },
            { value: "perf", label: "Performance" },
            { value: "activity", label: "Activité récente" },
          ]}
        />
      </div>

      <div className="grid-2-1">
        <Card title="Personnes" actions={persons && <span className="muted small">{persons.total.toLocaleString("fr-FR")} résultats</span>}>
          {!persons ? (
            <Loading />
          ) : persons.items.length === 0 ? (
            <Empty>Aucune donnée pour ces filtres. Les collecteurs alimentent la base au fil des dépôts officiels.</Empty>
          ) : (
            <>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Nom</th>
                      <th className="hide-sm">Catégorie</th>
                      <th className="num">Valorisation</th>
                      <th className="num">Perf.</th>
                      <th className="num hide-sm">Dernière activité</th>
                    </tr>
                  </thead>
                  <tbody>
                    {persons.items.map((p) => (
                      <tr key={p.slug}>
                        <td>
                          <div className="cell-person">
                            <PersonLink slug={p.slug} name={p.full_name} />
                            <span className="muted small">
                              <CountryTag country={p.country} /> {p.organization ?? p.role}
                            </span>
                          </div>
                        </td>
                        <td className="hide-sm">
                          <CategoryTag category={p.category} />
                        </td>
                        <td className="num">{p.total_value_usd ? money(p.total_value_usd, true) : "—"}</td>
                        <td className={`num ${perfClass(p.perf_pct)}`}>{fmtPct(p.perf_pct)}</td>
                        <td className="num hide-sm muted">{fmtDate(p.last_activity)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pager page={page} total={persons.total} size={PAGE} onPage={setPage} />
            </>
          )}
        </Card>

        <Card title="Dernières transactions déclarées">
          {!feed ? (
            <Loading />
          ) : feed.length === 0 ? (
            <Empty>Aucune transaction pour l'instant.</Empty>
          ) : (
            <ul className="feed">
              {feed.map((t, i) => (
                <li key={i}>
                  <div className="feed-top">
                    <TxBadge type={t.tx_type} />
                    {t.market_symbol ? (
                      <Link to={`/action/${encodeURIComponent(t.market_symbol)}`} className="ticker">
                        {t.ticker}
                      </Link>
                    ) : (
                      <span className="muted small ellipsis">{t.asset_description}</span>
                    )}
                    <span className="feed-amount">{amountLabel(t, money)}</span>
                  </div>
                  <div className="feed-bottom muted small">
                    {COUNTRY_FLAG[t.country]} <PersonLink slug={t.slug} name={t.full_name} /> · {fmtDate(t.tx_date)} ·{" "}
                    {SOURCE_LABEL[t.source] ?? t.source}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

export function amountLabel(
  t: { amount: number | null; amount_min: number | null; amount_max: number | null; currency: string },
  money: (v: number | null | undefined, compact?: boolean) => string,
) {
  if (t.amount_min !== null && t.amount_max !== null && t.amount_min !== t.amount_max)
    return `${fmtNative(t.amount_min, t.currency, true)} – ${fmtNative(t.amount_max, t.currency, true)}`;
  if (t.amount !== null) return t.currency === "USD" ? money(t.amount, true) : fmtNative(t.amount, t.currency, true);
  return "—";
}

export function Pager({ page, total, size, onPage }: { page: number; total: number; size: number; onPage: (p: number) => void }) {
  const pages = Math.ceil(total / size);
  if (pages <= 1) return null;
  return (
    <div className="pager">
      <button className="btn btn-ghost" disabled={page === 0} onClick={() => onPage(page - 1)}>
        ← Précédent
      </button>
      <span className="muted small">
        Page {page + 1} / {pages}
      </span>
      <button className="btn btn-ghost" disabled={page + 1 >= pages} onClick={() => onPage(page + 1)}>
        Suivant →
      </button>
    </div>
  );
}
