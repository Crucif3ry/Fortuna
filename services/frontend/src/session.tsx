import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setToken, type Plan, type User, type UserSettings } from "./api";
import { locale } from "./format";
import { translate, type Lang, type TKey } from "./i18n";

export const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "CHF"] as const;

function browserLang(): Lang {
  try {
    return navigator.language?.toLowerCase().startsWith("fr") ? "fr" : "en";
  } catch {
    return "fr";
  }
}

const DEFAULT_SETTINGS: UserSettings = {
  currency: "USD",
  theme: "system",
  default_country: "ALL",
  hide_small_positions: false,
  email_alerts: false,
  language: browserLang(),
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

export interface MoneyOpts {
  compact?: boolean;
  /** devise d'origine du montant (USD par défaut) */
  from?: string;
}

interface Session {
  user: User | null;
  settings: UserSettings;
  lang: Lang;
  favorites: Set<string>;
  ready: boolean;
  fx: Record<string, number>;
  fxDate: string | null;
  t: (key: TKey, vars?: Record<string, string | number>) => string;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName: string) => Promise<void>;
  logout: () => void;
  saveSettings: (s: UserSettings) => Promise<void>;
  setUser: (u: User) => void;
  toggleFavorite: (slug: string) => Promise<void>;
  /** Plan effectif : anonyme = gratuit. Change -> les pages rechargent leurs données (limites appliquées par l'API). */
  plan: Plan;
  /** Pro ou Business (Business = tout Pro + API, marque blanche, exports massifs) */
  isPro: boolean;
  isBusiness: boolean;
  setPlan: (p: Plan) => Promise<void>;
  /** Montant converti dans la devise d'affichage (depuis USD, ou depuis opts.from). */
  money: (value: number | null | undefined, opts?: MoneyOpts | boolean) => string;
  /** Convertit un montant vers la devise d'affichage (nombre brut, pour les graphiques). */
  convert: (value: number, from?: string) => number | null;
  currency: string;
}

const Ctx = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [settings, setSettings] = useState<UserSettings>({
    ...DEFAULT_SETTINGS,
    ...(readLocal<Partial<UserSettings>>(LOCAL_SETTINGS_KEY) ?? {}),
  });
  const [favorites, setFavorites] = useState<Set<string>>(new Set());
  const [ready, setReady] = useState(false);
  const [fxRaw, setFxRaw] = useState<Record<string, number | string | null>>({ USD: 1 });

  const loadFavorites = useCallback(async () => {
    try {
      setFavorites(new Set((await api.favorites()).map((f) => f.slug)));
    } catch {
      setFavorites(new Set());
    }
  }, []);

  useEffect(() => {
    api.fx().then(setFxRaw).catch(() => undefined);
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
        setSettings({ ...DEFAULT_SETTINGS, ...r.settings });
        await loadFavorites();
      })
      .catch(() => {
        setToken(null);
        writeLocal(TOKEN_KEY, null);
      })
      .finally(() => setReady(true));
  }, [loadFavorites]);

  useEffect(() => {
    const root = document.documentElement;
    if (settings.theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", settings.theme);
    root.setAttribute("lang", settings.language);
    writeLocal(LOCAL_SETTINGS_KEY, settings);
  }, [settings]);

  const onAuth = useCallback(
    async (r: { token: string; user: User; settings: UserSettings }) => {
      setToken(r.token);
      writeLocal(TOKEN_KEY, r.token);
      setUser(r.user);
      setSettings({ ...DEFAULT_SETTINGS, ...r.settings });
      await loadFavorites();
    },
    [loadFavorites],
  );

  const value = useMemo<Session>(() => {
    const fx: Record<string, number> = {};
    for (const [k, v] of Object.entries(fxRaw)) if (typeof v === "number") fx[k] = v;
    const lang = settings.language;
    // devise demandée sans taux disponible : on reste en USD plutôt que d'afficher un montant faux
    const currency = fx[settings.currency] ? settings.currency : "USD";
    const convert = (value: number, from = "USD") => {
      const inUsd = from === "USD" ? value : fx[from] ? value * fx[from] : null;
      return inUsd === null ? null : inUsd / (fx[currency] ?? 1);
    };
    return {
      user,
      settings,
      lang,
      favorites,
      ready,
      fx,
      fxDate: typeof fxRaw._date === "string" ? fxRaw._date : null,
      currency,
      t: (key, vars) => translate(lang, key, vars),
      convert,
      login: async (email, password) => onAuth(await api.login({ email, password })),
      register: async (email, password, display_name) => onAuth(await api.register({ email, password, display_name })),
      logout: () => {
        setToken(null);
        writeLocal(TOKEN_KEY, null);
        setUser(null);
        setFavorites(new Set());
      },
      saveSettings: async (s) => {
        setSettings(s); // effet immédiat, même hors ligne
        if (user) setSettings({ ...DEFAULT_SETTINGS, ...(await api.saveSettings(s)) });
      },
      setUser,
      plan: user?.plan ?? "free",
      isPro: user?.plan === "pro" || user?.plan === "business",
      isBusiness: user?.plan === "business",
      setPlan: async (p) => {
        if (!user) return;
        const u = await api.setPlan(p);
        setUser({ ...user, ...u, plan: p });
      },
      toggleFavorite: async (slug) => {
        if (!user) return;
        if (favorites.has(slug)) await api.removeFavorite(slug);
        else await api.addFavorite(slug);
        await loadFavorites();
      },
      money: (v, opts) => {
        const o: MoneyOpts = typeof opts === "boolean" ? { compact: opts } : opts ?? {};
        if (v === null || v === undefined || Number.isNaN(v)) return "—";
        const from = o.from ?? "USD";
        let amount = convert(v, from);
        let cur: string = currency;
        if (amount === null) {
          amount = v; // taux inconnu : montant d'origine
          cur = from;
        }
        return new Intl.NumberFormat(locale(lang), {
          style: "currency",
          currency: cur,
          notation: o.compact ? "compact" : "standard",
          maximumFractionDigits: o.compact ? 1 : Math.abs(amount) < 100 ? 2 : 0,
        }).format(amount);
      },
    };
  }, [user, settings, favorites, ready, fxRaw, onAuth, loadFavorites]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession() {
  const s = useContext(Ctx);
  if (!s) throw new Error("useSession hors SessionProvider");
  return s;
}
