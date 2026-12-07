import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { SearchBox } from "./components/SearchBox";
import { Avatar, Empty, Tw } from "./components/ui";
import { Login, Register, SettingsPage } from "./pages/Account";
import { Home } from "./pages/Home";
import { CopyPage } from "./pages/Copy";
import { InsidersPage } from "./pages/Insiders";
import { PricingPage } from "./pages/Pricing";
import { OutboxPage } from "./pages/Outbox";
import { RecapPage } from "./pages/Recap";
import { RadarPage } from "./pages/Radar";
import { PlanToggle } from "./components/pro";
import { PersonPage } from "./pages/Person";
import { SearchResults } from "./pages/SearchResults";
import { StockPage } from "./pages/Stock";
import { CURRENCIES, useSession } from "./session";
import type { UserSettings } from "./api";

function QuickPrefs() {
  const { settings, saveSettings, lang } = useSession();
  return (
    <div className="quick-prefs">
      <label className="visually-hidden" htmlFor="qp-cur">
        Currency
      </label>
      <select
        id="qp-cur"
        className="pill-select"
        value={settings.currency}
        title={lang === "fr" ? "Devise d'affichage" : "Display currency"}
        onChange={(e) => saveSettings({ ...settings, currency: e.target.value as UserSettings["currency"] })}
      >
        {CURRENCIES.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="pill-btn"
        title={lang === "fr" ? "Switch to English" : "Passer en français"}
        onClick={() => saveSettings({ ...settings, language: lang === "fr" ? "en" : "fr" })}
      >
        {lang === "fr" ? "EN" : "FR"}
      </button>
    </div>
  );
}

/** Logo : mot-symbole « fortuna. » en minuscules, point doré. */
export function Wordmark() {
  return (
    <span className="wordmark" aria-hidden="true">
      fortuna<span className="wordmark-dot">.</span>
    </span>
  );
}

export function App() {
  const { user, t } = useSession();
  const loc = useLocation();
  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand" aria-label="fortuna.">
            <Wordmark />
          </Link>
          <div className="topbar-search">
            <SearchBox />
          </div>
          <nav className="topnav">
            <NavLink to="/insiders" className={({ isActive }) => `nav-link hide-sm${isActive || loc.pathname === "/radar" ? " active" : ""}`}>
              <Tw k="nav.insiders" />
            </NavLink>
            <NavLink to="/copier" className="nav-link hide-sm">
              <Tw k="nav.copy" />
            </NavLink>
            <NavLink to="/tarifs" className="nav-link hide-sm">
              <Tw k="nav.pricing" />
            </NavLink>
            <PlanToggle />
            <QuickPrefs />
            {user ? (
              <NavLink to="/reglages" className="user-pill" title={t("nav.settings")}>
                <Avatar url={user.avatar_url} name={user.display_name} size="sm" />
                <span className="hide-sm">{user.display_name}</span>
              </NavLink>
            ) : (
              <>
                <NavLink to="/reglages" className="btn btn-icon hide-sm" title={t("nav.settings")} aria-label={t("nav.settings")}>
                  ⚙
                </NavLink>
                <NavLink to="/connexion" className="btn btn-ghost">
                  <Tw k="nav.login" />
                </NavLink>
                <NavLink to="/inscription" className="btn btn-primary hide-sm">
                  <Tw k="nav.register" />
                </NavLink>
              </>
            )}
          </nav>
        </div>
      </header>
      <main className="container">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/personne/:slug" element={<PersonPage />} />
          <Route path="/action/:symbol" element={<StockPage />} />
          <Route path="/recherche" element={<SearchResults />} />
          <Route path="/connexion" element={<Login />} />
          <Route path="/inscription" element={<Register />} />
          <Route path="/reglages" element={<SettingsPage />} />
          <Route path="/tarifs" element={<PricingPage />} />
          <Route path="/insiders" element={<InsidersPage />} />
          <Route path="/radar" element={<RadarPage />} />
          <Route path="/copier" element={<CopyPage />} />
          <Route path="/recap" element={<RecapPage />} />
          <Route path="/boite-envoi" element={<OutboxPage />} />
          <Route path="*" element={<Empty>{t("common.notFound")}</Empty>} />
        </Routes>
      </main>
      <footer className="footer muted small">
        {t("footer")} · <Link to="/recap">{t("recap.footer")}</Link>
      </footer>
    </div>
  );
}
