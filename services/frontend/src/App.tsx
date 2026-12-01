import { Link, NavLink, Route, Routes } from "react-router-dom";
import { SearchBox } from "./components/SearchBox";
import { Empty } from "./components/ui";
import { Login, Register, SettingsPage } from "./pages/Account";
import { Home } from "./pages/Home";
import { PersonPage } from "./pages/Person";
import { SearchResults } from "./pages/SearchResults";
import { StockPage } from "./pages/Stock";
import { useSession } from "./session";

export function App() {
  const { user } = useSession();
  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand" aria-label="Fortuna, accueil">
            <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true">
              <circle cx="16" cy="16" r="14" fill="var(--series-1)" />
              <path d="M16 2a14 14 0 0 1 14 14H16z" fill="var(--series-4)" />
            </svg>
            <span>Fortuna</span>
          </Link>
          <div className="topbar-search">
            <SearchBox />
          </div>
          <nav className="topnav">
            {user ? (
              <NavLink to="/reglages" className="btn btn-ghost">
                {user.display_name}
              </NavLink>
            ) : (
              <>
                <NavLink to="/connexion" className="btn btn-ghost">
                  Connexion
                </NavLink>
                <NavLink to="/inscription" className="btn btn-primary hide-sm">
                  Créer un compte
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
          <Route path="*" element={<Empty>Page introuvable.</Empty>} />
        </Routes>
      </main>
      <footer className="footer muted small">
        Données issues de sources officielles publiques : House Clerk & Senate eFD (STOCK Act), SEC EDGAR (13F, Form 4), HATVP.
        Les montants STOCK Act sont déclarés par fourchette : valorisations et performances sont des estimations. Ceci n'est pas un
        conseil en investissement.
      </footer>
    </div>
  );
}
