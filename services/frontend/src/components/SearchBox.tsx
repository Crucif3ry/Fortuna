import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type PersonHit, type SecurityHit } from "../api";
import { categoryLabel } from "../format";
import { Flag } from "./Flag";
import { useSession } from "../session";
import { Avatar } from "./ui";

type Item = { kind: "person"; p: PersonHit } | { kind: "security"; s: SecurityHit } | { kind: "holders"; q: string };

/** Recherche unifiée : une personne (nom, organisation) ou une action (ticker, nom de société). */
export function SearchBox({ large = false, autoFocus = false }: { large?: boolean; autoFocus?: boolean }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Item[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const nav = useNavigate();
  const { money, t, lang } = useSession();
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) {
      setItems([]);
      return;
    }
    const ctrl = { cancelled: false };
    const t = setTimeout(() => {
      api
        .search(term)
        .then((r) => {
          if (ctrl.cancelled) return;
          const list: Item[] = [
            ...r.persons.map((p) => ({ kind: "person" as const, p })),
            ...r.securities.map((s) => ({ kind: "security" as const, s })),
          ];
          if (r.securities.length) list.push({ kind: "holders", q: term });
          setItems(list);
          setActive(0);
          setOpen(true);
        })
        .catch(() => setItems([]));
    }, 180);
    return () => {
      ctrl.cancelled = true;
      clearTimeout(t);
    };
  }, [q]);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const go = (it: Item | undefined) => {
    setOpen(false);
    if (!it) {
      if (q.trim()) nav(`/recherche?q=${encodeURIComponent(q.trim())}`);
      return;
    }
    if (it.kind === "person") nav(`/personne/${it.p.slug}`);
    else if (it.kind === "security") nav(`/action/${encodeURIComponent(it.s.market_symbol)}`);
    else nav(`/recherche?q=${encodeURIComponent(it.q)}&mode=action`);
    setQ("");
  };

  return (
    <div className={`search ${large ? "search-large" : ""}`} ref={boxRef}>
      <svg className="search-icon" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="11" cy="11" r="7" fill="none" stroke="currentColor" strokeWidth="2" />
        <path d="M20 20l-3.5-3.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      </svg>
      <input
        type="search"
        value={q}
        autoFocus={autoFocus}
        placeholder={t("search.placeholder")}
        aria-label={t("search.aria")}
        onChange={(e) => setQ(e.target.value)}
        onFocus={() => items.length && setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((a) => Math.min(a + 1, items.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter") {
            e.preventDefault();
            go(open ? items[active] : undefined);
          } else if (e.key === "Escape") setOpen(false);
        }}
      />
      {open && items.length > 0 && (
        <ul className="search-menu" role="listbox">
          {items.map((it, i) => (
            <li
              key={i}
              role="option"
              aria-selected={i === active}
              className={i === active ? "active" : ""}
              onMouseEnter={() => setActive(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                go(it);
              }}
            >
              {it.kind === "person" && (
                <>
                  <span className="hit-kind">
                    <Avatar url={it.p.photo_url} name={it.p.full_name} size="sm" />
                  </span>
                  <span className="hit-main">
                    <Flag country={it.p.country} title={false} /> {it.p.full_name}
                  </span>
                  <span className="hit-sub">
                    {it.p.organization ?? categoryLabel(lang, it.p.category)}
                    {it.p.total_value_usd ? ` · ${money(it.p.total_value_usd, true)}` : ""}
                  </span>
                </>
              )}
              {it.kind === "security" && (
                <>
                  <span className="hit-kind"><span className="ticker-chip">{t("search.stock")}</span></span>
                  <span className="hit-main">
                    <b>{it.s.ticker}</b> {it.s.name}
                  </span>
                  <span className="hit-sub">{it.s.holders ?? 0} {t("search.holders")}</span>
                </>
              )}
              {it.kind === "holders" && (
                <span className="hit-main hit-all">{t("search.allHolders", { q: it.q })}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
