import { Link, NavLink, Route, Routes } from "react-router-dom";
import { SearchBox } from "./components/SearchBox";
import { Avatar, Empty } from "./components/ui";
import { Login, Register, SettingsPage } from "./pages/Account";
import { Home } from "./pages/Home";
import { InsidersPage } from "./pages/Insiders";
import { PricingPage } from "./pages/Pricing";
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

export function App() {
  const { user, t } = useSession();
  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand" aria-label="Fortuna">
            <svg viewBox="0 0 32 32" width="28" height="28" aria-hidden="true">
              <defs>
                <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0" stopColor="var(--gold-1)" />
                  <stop offset="1" stopColor="var(--gold-2)" />
                </linearGradient>
              </defs>
              <rect x="1" y="1" width="30" height="30" rx="8" fill="url(#g)" />
              <path d="M9 22V10h13M9 16h9" stroke="var(--brand-ink)" strokeWidth="3" strokeLinecap="round" fill="none" />
            </svg>
            <span>Fortuna</span>
          </Link>
          <div className="topbar-search">
            <SearchBox />
          </div>
          <nav className="topnav">
            <NavLink to="/insiders" className="nav-link hide-sm">
              {t("nav.insiders")}
            </NavLink>
            <NavLink to="/tarifs" className="nav-link hide-sm">
              {t("nav.pricing")}
            </NavLink>
            <PlanToggle />
            <QuickPrefs />
            {user ? (
              <NavLink to="/reglages" className="user-pill" title={t("nav.settings")}>
                <Avatar name={user.display_name} size="sm" />
                <span className="hide-sm">{user.display_name}</span>
              </NavLink>
            ) : (
              <>
                <NavLink to="/reglages" className="btn btn-icon" title={t("nav.settings")} aria-label={t("nav.settings")}>
                  ⚙
                </NavLink>
                <NavLink to="/connexion" className="btn btn-ghost">
                  {t("nav.login")}
                </NavLink>
                <NavLink to="/inscription" className="btn btn-primary hide-sm">
                  {t("nav.register")}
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
          <Route path="*" element={<Empty>{t("common.notFound")}</Empty>} />
        </Routes>
      </main>
      <footer className="footer muted small">{t("footer")}</footer>
    </div>
  );
}
