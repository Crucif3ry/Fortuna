import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Holder, type PersonSummary, type SecurityHit } from "../api";
import { Card, CategoryTag, CountryTag, Empty, Loading, PersonCell, Segmented, Tw } from "../components/ui";
import { fmtDate, fmtNumber, fmtPct, perfClass } from "../format";
import { orgLabel, roleLabel } from "../i18n";
import { useSession } from "../session";
import { PersonFigure } from "./Home";

type Mode = "personne" | "action";

export function SearchResults() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const mode: Mode = params.get("mode") === "action" ? "action" : "personne";
  const { money, t, lang, plan } = useSession();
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
  }, [q, mode, plan]);

  return (
    <div className="stack">
      <div className="filters-row">
        <h1 className="h-inline">{t("results.title", { q })}</h1>
        <Segmented<Mode>
          label={t("results.mode")}
          value={mode}
          onChange={(m) => setParams({ q, mode: m })}
          options={[
            { value: "personne", label: <Tw k="results.byName" /> },
            { value: "action", label: <Tw k="results.byStock" /> },
          ]}
        />
      </div>

      {mode === "personne" ? (
        <Card title={t("home.people")}>
          {!persons ? (
            <Loading />
          ) : persons.length === 0 ? (
            <Empty>
              {t("results.noPerson")} <Link to={`/recherche?q=${encodeURIComponent(q)}&mode=action`}>{t("results.tryStock", { q })}</Link>
            </Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("col.name")}</th>
                    <th className="hide-sm">{t("col.category")}</th>
                    <th className="num">
                      {t("col.value")} / {t("col.flow")}
                    </th>
                    <th className="num">{t("col.perf")}</th>
                    <th className="num hide-sm">{t("col.lastActivity")}</th>
                  </tr>
                </thead>
                <tbody>
                  {persons.map((p) => (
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
                      </td>
                      <td className={`num ${perfClass(p.perf_pct)}`}>{fmtPct(lang, p.perf_pct)}</td>
                      <td className="num hide-sm muted">{fmtDate(lang, p.last_activity)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      ) : (
        <Card
          title={t("results.holders")}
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
            <Empty>{t("results.noStock", { q })}</Empty>
          ) : holders.holders.length === 0 ? (
            <Empty>{t("results.noHolder", { t: holders.securities.map((s) => s.ticker).join(", ") })}</Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("col.person")}</th>
                    <th>{t("col.tickers")}</th>
                    <th className="num">{t("col.shares")}</th>
                    <th className="num">{t("col.valueShort")}</th>
                    <th className="num">{t("col.perf")}</th>
                  </tr>
                </thead>
                <tbody>
                  {holders.holders.map((h) => (
                    <tr key={h.slug}>
                      <td>
                        <PersonCell
                          slug={h.slug}
                          name={h.full_name}
                          photo={h.photo_url}
                          sub={
                            <>
                              <CountryTag country={h.country} /> <CategoryTag category={h.category} />
                            </>
                          }
                        />
                      </td>
                      <td>{(h.tickers ?? []).join(", ")}</td>
                      <td className="num">{fmtNumber(lang, h.shares)}</td>
                      <td className="num">{money(h.value_usd, true)}</td>
                      <td className={`num ${perfClass(h.perf_pct)}`}>{fmtPct(lang, h.perf_pct)}</td>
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
