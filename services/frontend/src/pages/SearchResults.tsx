import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Holder, type PersonSummary, type SecurityHit } from "../api";
import { Card, CategoryTag, CountryTag, Empty, Loading, PersonLink, Segmented } from "../components/ui";
import { fmtDate, fmtNumber, fmtPct, perfClass } from "../format";
import { useSession } from "../session";

type Mode = "personne" | "action";

export function SearchResults() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const mode: Mode = params.get("mode") === "action" ? "action" : "personne";
  const { money } = useSession();
  const [persons, setPersons] = useState<PersonSummary[] | null>(null);
  const [holders, setHolders] = useState<{ securities: SecurityHit[]; holders: Holder[] } | null>(null);

  useEffect(() => {
    if (!q) return;
    if (mode === "personne") {
      setPersons(null);
      api.persons({ q, limit: 50 }).then((r) => setPersons(r.items)).catch(() => setPersons([]));
    } else {
      setHolders(null);
      api.holders(q).then(setHolders).catch(() => setHolders({ securities: [], holders: [] }));
    }
  }, [q, mode]);

  return (
    <div className="stack">
      <div className="filters">
        <h1 className="h-inline">Résultats pour « {q} »</h1>
        <Segmented<Mode>
          label="Type de recherche"
          value={mode}
          onChange={(m) => setParams({ q, mode: m })}
          options={[
            { value: "personne", label: "Par nom" },
            { value: "action", label: "Par action détenue" },
          ]}
        />
      </div>

      {mode === "personne" ? (
        <Card title="Personnes">
          {!persons ? (
            <Loading />
          ) : persons.length === 0 ? (
            <Empty>
              Personne ne correspond. <Link to={`/recherche?q=${encodeURIComponent(q)}&mode=action`}>Chercher « {q} » comme action →</Link>
            </Empty>
          ) : (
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
                  {persons.map((p) => (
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
                      <td className="num">{money(p.total_value_usd, true)}</td>
                      <td className={`num ${perfClass(p.perf_pct)}`}>{fmtPct(p.perf_pct)}</td>
                      <td className="num hide-sm muted">{fmtDate(p.last_activity)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      ) : (
        <Card
          title="Détenteurs"
          actions={
            holders &&
            holders.securities.length > 0 && (
              <span className="chips">
                {holders.securities.map((s) => (
                  <Link key={s.id} to={`/action/${encodeURIComponent(s.market_symbol)}`} className="chip" title={s.name}>
                    {s.ticker}
                  </Link>
                ))}
              </span>
            )
          }
        >
          {!holders ? (
            <Loading />
          ) : holders.securities.length === 0 ? (
            <Empty>Aucune action ne correspond à « {q} ».</Empty>
          ) : holders.holders.length === 0 ? (
            <Empty>Aucune personne suivie ne détient {holders.securities.map((s) => s.ticker).join(", ")} actuellement.</Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Personne</th>
                    <th>Titres</th>
                    <th className="num">Quantité</th>
                    <th className="num">Valeur</th>
                    <th className="num">Perf.</th>
                  </tr>
                </thead>
                <tbody>
                  {holders.holders.map((h) => (
                    <tr key={h.slug}>
                      <td>
                        <div className="cell-person">
                          <PersonLink slug={h.slug} name={h.full_name} />
                          <span className="muted small">
                            <CountryTag country={h.country} /> <CategoryTag category={h.category} />
                          </span>
                        </div>
                      </td>
                      <td>{(h.tickers ?? []).join(", ")}</td>
                      <td className="num">{fmtNumber(h.shares)}</td>
                      <td className="num">{money(h.value_usd, true)}</td>
                      <td className={`num ${perfClass(h.perf_pct)}`}>{fmtPct(h.perf_pct)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
