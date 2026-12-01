import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, ApiError, type PersonDetail, type Position, type SectorRow, type Snapshot, type Transaction, type UnlistedHolding } from "../api";
import { PortfolioPie, SectorBars } from "../components/charts";
import { Card, CategoryTag, CountryTag, Empty, Kpi, Loading, Segmented, TxBadge } from "../components/ui";
import { SOURCE_LABEL, fmtDate, fmtNative, fmtNumber, fmtPct, perfClass } from "../format";
import { useSession } from "../session";
import { amountLabel, Pager } from "./Home";

type SortKey = "value_usd" | "perf_pct" | "weight_pct" | "name";
type TxFilter = "ALL" | "BUY" | "SELL";

export function PersonPage() {
  const { slug = "" } = useParams();
  const { money, user, favorites, toggleFavorite, settings } = useSession();
  const [person, setPerson] = useState<PersonDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [positions, setPositions] = useState<Position[] | null>(null);
  const [sectors, setSectors] = useState<SectorRow[]>([]);
  const [unlisted, setUnlisted] = useState<UnlistedHolding[]>([]);
  const [txs, setTxs] = useState<{ total: number; items: Transaction[]; snapshots: Snapshot[] } | null>(null);
  const [txFilter, setTxFilter] = useState<TxFilter>("ALL");
  const [txPage, setTxPage] = useState(0);
  const [sortKey, setSortKey] = useState<SortKey>("value_usd");
  const TX_PAGE = 25;

  useEffect(() => {
    setPerson(null);
    setError(null);
    setPositions(null);
    api.person(slug).then(setPerson).catch((e) => setError(e instanceof ApiError && e.status === 404 ? "Personne introuvable." : "Erreur de chargement."));
    api.positions(slug).then(setPositions).catch(() => setPositions([]));
    api.sectors(slug).then(setSectors).catch(() => setSectors([]));
    api.unlisted(slug).then(setUnlisted).catch(() => setUnlisted([]));
  }, [slug]);

  useEffect(() => setTxPage(0), [txFilter, slug]);
  useEffect(() => {
    setTxs(null);
    api
      .transactions(slug, { type: txFilter === "ALL" ? undefined : txFilter, limit: TX_PAGE, offset: txPage * TX_PAGE })
      .then(setTxs)
      .catch(() => setTxs({ total: 0, items: [], snapshots: [] }));
  }, [slug, txFilter, txPage]);

  const shown = useMemo(() => {
    if (!positions) return [];
    let list = positions;
    if (settings.hide_small_positions) list = list.filter((p) => (p.weight_pct ?? 0) >= 0.5);
    const dir = sortKey === "name" ? 1 : -1;
    return [...list].sort((a, b) => {
      if (sortKey === "name") return (a.ticker ?? a.name).localeCompare(b.ticker ?? b.name);
      return dir * (((a[sortKey] as number | null) ?? -Infinity) - ((b[sortKey] as number | null) ?? -Infinity));
    });
  }, [positions, sortKey, settings.hide_small_positions]);

  if (error) return <Empty>{error}</Empty>;
  if (!person) return <Loading />;

  const isFav = favorites.has(person.slug);
  const best = positions?.filter((p) => p.perf_pct !== null).sort((a, b) => (b.perf_pct ?? 0) - (a.perf_pct ?? 0))[0];

  return (
    <div className="stack">
      <header className="profile-head">
        <Avatar url={person.photo_url} name={person.full_name} />
        <div className="profile-id">
          <h1>{person.full_name}</h1>
          <div className="profile-meta">
            <CountryTag country={person.country} />
            <CategoryTag category={person.category} />
            {person.role && <span>{person.role}</span>}
            {person.organization && <span className="muted">· {person.organization}</span>}
            {person.party && <span className="muted">· {person.party}</span>}
          </div>
        </div>
        <div className="profile-actions">
          {user ? (
            <button className={`btn ${isFav ? "btn-ghost" : "btn-primary"}`} onClick={() => toggleFavorite(person.slug)}>
              {isFav ? "★ Suivi" : "☆ Suivre"}
            </button>
          ) : (
            <Link to="/connexion" className="btn btn-ghost">
              Se connecter pour suivre
            </Link>
          )}
        </div>
      </header>

      <div className="kpis">
        <Kpi label="Valorisation totale" value={money(person.total_value_usd, true)} sub={`${person.n_positions} ligne(s) cotée(s)`} />
        <Kpi
          label="Performance totale"
          value={fmtPct(person.perf_pct)}
          tone={perfClass(person.perf_pct)}
          sub={person.total_cost_usd ? `Coût estimé ${money(person.total_cost_usd, true)}` : "Coût inconnu"}
        />
        <Kpi
          label="Plus-value latente"
          value={money(person.unrealized_usd, true)}
          tone={perfClass(person.unrealized_usd)}
          sub={`Réalisée : ${money(person.realized_usd, true)}`}
        />
        <Kpi
          label="Meilleure ligne"
          value={best ? best.ticker ?? best.name : "—"}
          sub={best ? <span className={perfClass(best.perf_pct)}>{fmtPct(best.perf_pct)}</span> : "—"}
        />
        <Kpi label="Transactions déclarées" value={fmtNumber(person.n_transactions)} sub={`Dernière activité ${fmtDate(person.last_activity)}`} />
      </div>

      <div className="grid-2">
        <Card title="Portefeuille">
          {!positions ? <Loading /> : positions.length === 0 ? <Empty>Aucune position cotée valorisable.</Empty> : <PortfolioPie positions={positions} />}
        </Card>
        <Card title="Secteurs">
          {sectors.length === 0 ? <Empty>Pas de répartition sectorielle disponible.</Empty> : <SectorBars sectors={sectors} />}
          {person.top_sector && (
            <p className="muted small">
              Secteur dominant : <b>{person.top_sector}</b>
            </p>
          )}
        </Card>
      </div>

      <Card
        title="Positions et performance par action"
        actions={
          <Segmented<SortKey>
            label="Trier les positions"
            value={sortKey}
            onChange={setSortKey}
            options={[
              { value: "value_usd", label: "Valeur" },
              { value: "perf_pct", label: "Perf." },
              { value: "name", label: "A→Z" },
            ]}
          />
        }
      >
        {!positions ? (
          <Loading />
        ) : shown.length === 0 ? (
          <Empty>Aucune position.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Action</th>
                  <th className="hide-sm">Secteur</th>
                  <th className="num">Quantité</th>
                  <th className="num hide-sm">PRU estimé</th>
                  <th className="num hide-sm">Cours</th>
                  <th className="num">Valeur</th>
                  <th className="num">Poids</th>
                  <th className="num">Perf.</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((p) => (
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
                        <span className="muted small ellipsis">{p.name}</span>
                      </div>
                    </td>
                    <td className="hide-sm muted">{p.sector}</td>
                    <td className="num">{fmtNumber(p.shares)}</td>
                    <td className="num hide-sm">{money(p.avg_cost_usd)}</td>
                    <td className="num hide-sm">{money(p.price_usd)}</td>
                    <td className="num">{money(p.value_usd, true)}</td>
                    <td className="num">{p.weight_pct !== null ? `${p.weight_pct.toFixed(1)} %` : "—"}</td>
                    <td className={`num ${perfClass(p.perf_pct)}`}>{fmtPct(p.perf_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="muted small note">
          PRU et performance sont des estimations : pour le STOCK Act seule une fourchette de montant est déclarée (quantité =
          milieu de fourchette ÷ cours du jour) ; pour le 13F le coût est reconstitué trimestre par trimestre ; pour la HATVP la
          performance court depuis la date de déclaration.
        </p>
      </Card>

      <Card
        title="Historique des achats et ventes"
        actions={
          <Segmented<TxFilter>
            label="Filtrer les transactions"
            value={txFilter}
            onChange={setTxFilter}
            options={[
              { value: "ALL", label: "Toutes" },
              { value: "BUY", label: "Achats" },
              { value: "SELL", label: "Ventes" },
            ]}
          />
        }
      >
        {!txs ? (
          <Loading />
        ) : txs.items.length === 0 ? (
          <Empty>{txFilter === "ALL" ? "Aucune transaction déclarée." : "Aucune transaction déclarée de ce type."}</Empty>
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Opération</th>
                    <th>Actif</th>
                    <th className="num">Montant</th>
                    <th className="num hide-sm">Quantité</th>
                    <th className="hide-sm">Source</th>
                  </tr>
                </thead>
                <tbody>
                  {txs.items.map((t) => (
                    <tr key={t.id}>
                      <td className="nowrap">{fmtDate(t.tx_date)}</td>
                      <td>
                        <TxBadge type={t.tx_type} />
                      </td>
                      <td>
                        <div className="cell-person">
                          {t.market_symbol ? (
                            <Link to={`/action/${encodeURIComponent(t.market_symbol)}`} className="ticker">
                              {t.ticker}
                            </Link>
                          ) : null}
                          <span className="muted small ellipsis" title={t.asset_description}>
                            {t.security_name ?? t.asset_description}
                          </span>
                        </div>
                      </td>
                      <td className="num nowrap">{amountLabel(t, money)}</td>
                      <td className="num hide-sm">
                        {t.shares ? fmtNumber(t.shares) : "—"}
                        {t.price ? <span className="muted small"> @ {fmtNative(t.price, t.currency)}</span> : null}
                      </td>
                      <td className="hide-sm">
                        {t.source_url ? (
                          <a href={t.source_url} target="_blank" rel="noreferrer noopener" className="muted small">
                            {SOURCE_LABEL[t.source] ?? t.source} ↗
                          </a>
                        ) : (
                          <span className="muted small">{SOURCE_LABEL[t.source] ?? t.source}</span>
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
        {txs && txs.snapshots.length > 0 && (
          <>
            <h3 className="subhead">Déclarations de portefeuille (photos)</h3>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Date de la photo</th>
                    <th>Source</th>
                    <th className="num">Lignes</th>
                    <th className="num">Valeur déclarée</th>
                    <th className="hide-sm">Déposée le</th>
                  </tr>
                </thead>
                <tbody>
                  {txs.snapshots.map((s) => (
                    <tr key={`${s.source}-${s.source_ref}`}>
                      <td>{fmtDate(s.as_of_date)}</td>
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
                      <td className="num">{fmtNative(s.value, s.currency, true)}</td>
                      <td className="hide-sm muted">{fmtDate(s.filed_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>

      {unlisted.length > 0 && (
        <Card title="Participations non cotées ou non identifiées">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Société</th>
                  <th className="num">Parts</th>
                  <th className="num">Valeur déclarée</th>
                  <th className="hide-sm">Date</th>
                </tr>
              </thead>
              <tbody>
                {unlisted.map((u, i) => (
                  <tr key={i}>
                    <td>{u.asset_description}</td>
                    <td className="num">{fmtNumber(u.shares)}</td>
                    <td className="num">{fmtNative(u.value, u.currency)}</td>
                    <td className="hide-sm muted">{fmtDate(u.as_of_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Card title="Sources officielles">
        <ul className="sources">
          {person.sources.map((s) => (
            <li key={s.source}>
              <b>{s.label}</b> — {s.n} ligne(s), dernière le {fmtDate(s.last)}{" "}
              {s.url && (
                <a href={s.url} target="_blank" rel="noreferrer noopener">
                  site officiel ↗
                </a>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

function Avatar({ url, name }: { url: string | null; name: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <div className="avatar" aria-hidden="true">
      {url && !failed ? <img src={url} alt="" referrerPolicy="no-referrer" onError={() => setFailed(true)} /> : initials(name)}
    </div>
  );
}

function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
}
