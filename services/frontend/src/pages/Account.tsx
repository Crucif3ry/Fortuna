import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api, ApiError, type UserSettings } from "../api";
import { Card } from "../components/ui";
import { COUNTRIES, COUNTRY_FLAG, countryLabel, fmtDate } from "../format";
import { CURRENCIES, useSession } from "../session";

const CURRENCY_NAMES: Record<string, { fr: string; en: string }> = {
  USD: { fr: "Dollar US", en: "US dollar" },
  EUR: { fr: "Euro", en: "Euro" },
  GBP: { fr: "Livre sterling", en: "Pound sterling" },
  CAD: { fr: "Dollar canadien", en: "Canadian dollar" },
  CHF: { fr: "Franc suisse", en: "Swiss franc" },
};

export function Login() {
  const { login, user, t } = useSession();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      nav("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("auth.network"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <Card title={t("auth.login")}>
        <form className="form" onSubmit={submit}>
          <label>
            {t("auth.email")}
            <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label>
            {t("auth.password")}
            <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button className="btn btn-primary" disabled={busy}>
            {busy ? t("auth.signingIn") : t("auth.signIn")}
          </button>
          <p className="muted small">
            {t("auth.noAccount")} <Link to="/inscription">{t("auth.createAccount")}</Link>
          </p>
        </form>
      </Card>
    </div>
  );
}

export function Register() {
  const { register, user, t } = useSession();
  const nav = useNavigate();
  const [form, setForm] = useState({ display_name: "", email: "", password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (form.password !== form.confirm) return setError(t("auth.mismatch"));
    setBusy(true);
    setError(null);
    try {
      await register(form.email, form.password, form.display_name);
      nav("/reglages");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("auth.network"));
    } finally {
      setBusy(false);
    }
  };
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  return (
    <div className="auth-page">
      <Card title={t("auth.createAccount")}>
        <form className="form" onSubmit={submit}>
          <label>
            {t("auth.displayName")}
            <input required minLength={2} maxLength={60} autoComplete="nickname" value={form.display_name} onChange={set("display_name")} />
          </label>
          <label>
            {t("auth.email")}
            <input type="email" required autoComplete="email" value={form.email} onChange={set("email")} />
          </label>
          <label>
            {t("auth.password")} <span className="muted small">{t("auth.minChars")}</span>
            <input type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={set("password")} />
          </label>
          <label>
            {t("auth.confirm")}
            <input type="password" required minLength={8} autoComplete="new-password" value={form.confirm} onChange={set("confirm")} />
          </label>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button className="btn btn-primary" disabled={busy}>
            {busy ? t("auth.creating") : t("auth.create")}
          </button>
          <p className="muted small">
            {t("auth.already")} <Link to="/connexion">{t("auth.signIn")}</Link>
          </p>
        </form>
      </Card>
    </div>
  );
}

export function SettingsPage() {
  const { user, settings, saveSettings, setUser, logout, t, lang, fxDate, ready } = useSession();
  const nav = useNavigate();
  const [draft, setDraft] = useState<UserSettings>(settings);
  const [name, setName] = useState(user?.display_name ?? "");
  const [pwd, setPwd] = useState({ current: "", next: "" });
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => setDraft(settings), [settings]);
  useEffect(() => setName(user?.display_name ?? ""), [user]);
  if (!ready) return null;

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null);
    try {
      await fn();
      setMsg({ kind: "ok", text: ok });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof ApiError ? e.message : t("auth.network") });
    }
  };

  return (
    <div className="stack narrow">
      <h1>{t("settings.title")}</h1>
      {msg && (
        <p className={msg.kind === "ok" ? "form-ok" : "form-error"} role="status">
          {msg.text}
        </p>
      )}

      <Card title={t("settings.display")} subtitle={user ? undefined : t("settings.anonymous")}>
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            run(() => saveSettings(draft), t("settings.saved"));
          }}
        >
          <div className="form-grid">
            <label>
              {t("settings.currency")}
              <select value={draft.currency} onChange={(e) => setDraft({ ...draft, currency: e.target.value as UserSettings["currency"] })}>
                {CURRENCIES.map((c) => (
                  <option key={c} value={c}>
                    {c} — {CURRENCY_NAMES[c][lang]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("settings.language")}
              <select value={draft.language} onChange={(e) => setDraft({ ...draft, language: e.target.value as UserSettings["language"] })}>
                <option value="fr">Français</option>
                <option value="en">English</option>
              </select>
            </label>
            <label>
              {t("settings.theme")}
              <select value={draft.theme} onChange={(e) => setDraft({ ...draft, theme: e.target.value as UserSettings["theme"] })}>
                <option value="system">{t("settings.themeSystem")}</option>
                <option value="light">{t("settings.themeLight")}</option>
                <option value="dark">{t("settings.themeDark")}</option>
              </select>
            </label>
            <label>
              {t("settings.defaultCountry")}
              <select
                value={draft.default_country}
                onChange={(e) => setDraft({ ...draft, default_country: e.target.value as UserSettings["default_country"] })}
              >
                <option value="ALL">{lang === "fr" ? "Tous" : "All"}</option>
                {COUNTRIES.map((c) => (
                  <option key={c} value={c}>
                    {COUNTRY_FLAG[c]} {countryLabel(lang, c)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {fxDate && <p className="muted small">{t("settings.fxNote", { d: fmtDate(lang, fxDate) })}</p>}
          <label className="check">
            <input type="checkbox" checked={draft.hide_small_positions} onChange={(e) => setDraft({ ...draft, hide_small_positions: e.target.checked })} />
            {t("settings.hideSmall")}
          </label>
          {user && (
            <label className="check">
              <input type="checkbox" checked={draft.email_alerts} onChange={(e) => setDraft({ ...draft, email_alerts: e.target.checked })} />
              {t("settings.emailAlerts")} <span className="muted small">{t("settings.prefSaved")}</span>
            </label>
          )}
          <button className="btn btn-primary">{t("settings.save")}</button>
        </form>
      </Card>

      {!user ? (
        <p className="muted">
          <Link to="/connexion">{t("auth.signIn")}</Link> · <Link to="/inscription">{t("auth.createAccount")}</Link>
        </p>
      ) : (
        <>
          <Card title={t("settings.profile")}>
            <form
              className="form"
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => setUser(await api.updateProfile(name)), t("settings.profileSaved"));
              }}
            >
              <label>
                {t("auth.email")}
                <input value={user.email} disabled />
              </label>
              <label>
                {t("auth.displayName")}
                <input required minLength={2} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
              </label>
              <button className="btn btn-primary">{t("settings.update")}</button>
            </form>
          </Card>

          <Card title={t("settings.password")}>
            <form
              className="form"
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  await api.changePassword(pwd.current, pwd.next);
                  setPwd({ current: "", next: "" });
                }, t("settings.passwordChanged"));
              }}
            >
              <label>
                {t("settings.currentPassword")}
                <input type="password" required autoComplete="current-password" value={pwd.current} onChange={(e) => setPwd({ ...pwd, current: e.target.value })} />
              </label>
              <label>
                {t("settings.newPassword")}
                <input type="password" required minLength={8} autoComplete="new-password" value={pwd.next} onChange={(e) => setPwd({ ...pwd, next: e.target.value })} />
              </label>
              <button className="btn btn-primary">{t("settings.changePassword")}</button>
            </form>
          </Card>

          <Card title={t("settings.danger")}>
            <div className="row-between">
              <button
                className="btn btn-ghost"
                onClick={() => {
                  logout();
                  nav("/");
                }}
              >
                {t("settings.logout")}
              </button>
              <button
                className="btn btn-danger"
                onClick={() => {
                  if (window.confirm(t("settings.deleteConfirm")))
                    run(async () => {
                      await api.deleteAccount();
                      logout();
                      nav("/");
                    }, t("settings.deleted"));
                }}
              >
                {t("settings.delete")}
              </button>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
