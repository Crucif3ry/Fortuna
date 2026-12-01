import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setToken, type User, type UserSettings } from "./api";

const DEFAULT_SETTINGS: UserSettings = {
  currency: "USD",
  theme: "system",
  default_country: "ALL",
  hide_small_positions: false,
  email_alerts: false,
};
const TOKEN_KEY = "fortuna.token";
const LOCAL_SETTINGS_KEY = "fortuna.settings";

function readLocal<T>(key: string): T | null {
  try {
    const v = localStorage.getItem(key);
    return v ? (JSON.parse(v) as T) : null;
  } catch {
    return null;
  }
}
function writeLocal(key: string, v: unknown) {
  try {
    if (v === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(v));
  } catch {
    /* stockage indisponible : on continue sans */
  }
}

interface Session {
  user: User | null;
  settings: UserSettings;
  favorites: Set<string>;
  ready: boolean;
  fx: Record<string, number>;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName: string) => Promise<void>;
  logout: () => void;
  saveSettings: (s: UserSettings) => Promise<void>;
  setUser: (u: User) => void;
  toggleFavorite: (slug: string) => Promise<void>;
  /** Formate un montant exprimé en USD dans la devise choisie par l'utilisateur. */
  money: (usd: number | null | undefined, compact?: boolean) => string;
}

const Ctx = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [settings, setSettings] = useState<UserSettings>(readLocal<UserSettings>(LOCAL_SETTINGS_KEY) ?? DEFAULT_SETTINGS);
  const [favorites, setFavorites] = useState<Set<string>>(new Set());
  const [ready, setReady] = useState(false);
  const [fx, setFx] = useState<Record<string, number>>({ USD: 1 });

  const loadFavorites = useCallback(async () => {
    try {
      setFavorites(new Set((await api.favorites()).map((f) => f.slug)));
    } catch {
      setFavorites(new Set());
    }
  }, []);

  useEffect(() => {
    api.fx().then(setFx).catch(() => undefined);
    const token = readLocal<string>(TOKEN_KEY);
    if (!token) {
      setReady(true);
      return;
    }
    setToken(token);
    api
      .me()
      .then(async (r) => {
        setUser(r.user);
        setSettings(r.settings);
        await loadFavorites();
      })
      .catch(() => {
        setToken(null);
        writeLocal(TOKEN_KEY, null);
      })
      .finally(() => setReady(true));
  }, [loadFavorites]);

  // thème : appliqué sur <html data-theme>
  useEffect(() => {
    const root = document.documentElement;
    if (settings.theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", settings.theme);
    writeLocal(LOCAL_SETTINGS_KEY, settings);
  }, [settings]);

  const onAuth = useCallback(
    async (r: { token: string; user: User; settings: UserSettings }) => {
      setToken(r.token);
      writeLocal(TOKEN_KEY, r.token);
      setUser(r.user);
      setSettings(r.settings);
      await loadFavorites();
    },
    [loadFavorites],
  );

  const value = useMemo<Session>(() => {
    const rate = fx[settings.currency] ?? 1;
    const currency = fx[settings.currency] ? settings.currency : "USD";
    return {
      user,
      settings,
      favorites,
      ready,
      fx,
      login: async (email, password) => onAuth(await api.login({ email, password })),
      register: async (email, password, display_name) => onAuth(await api.register({ email, password, display_name })),
      logout: () => {
        setToken(null);
        writeLocal(TOKEN_KEY, null);
        setUser(null);
        setFavorites(new Set());
      },
      saveSettings: async (s) => {
        setSettings(user ? await api.saveSettings(s) : s);
      },
      setUser,
      toggleFavorite: async (slug) => {
        if (!user) return;
        if (favorites.has(slug)) await api.removeFavorite(slug);
        else await api.addFavorite(slug);
        await loadFavorites();
      },
      money: (usd, compact = false) => {
        if (usd === null || usd === undefined || Number.isNaN(usd)) return "—";
        return new Intl.NumberFormat("fr-FR", {
          style: "currency",
          currency,
          notation: compact ? "compact" : "standard",
          maximumFractionDigits: compact ? 1 : Math.abs(usd / rate) < 100 ? 2 : 0,
        }).format(usd / rate);
      },
    };
  }, [user, settings, favorites, ready, fx, onAuth, loadFavorites]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession() {
  const s = useContext(Ctx);
  if (!s) throw new Error("useSession hors SessionProvider");
  return s;
}
