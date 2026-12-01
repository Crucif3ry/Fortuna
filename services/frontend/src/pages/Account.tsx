import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api, ApiError, type UserSettings } from "../api";
import { Card } from "../components/ui";
import { useSession } from "../session";

function errMsg(e: unknown) {
  return e instanceof ApiError ? e.message : "Erreur réseau, réessayez.";
}

export function Login() {
  const { login, user } = useSession();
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
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <Card title="Connexion">
        <form className="form" onSubmit={submit}>
          <label>
            E-mail
            <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label>
            Mot de passe
            <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Connexion…" : "Se connecter"}
          </button>
          <p className="muted small">
            Pas encore de compte ? <Link to="/inscription">Créer un compte</Link>
          </p>
        </form>
      </Card>
    </div>
  );
}

export function Register() {
  const { register, user } = useSession();
  const nav = useNavigate();
  const [form, setForm] = useState({ display_name: "", email: "", password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (form.password !== form.confirm) return setError("Les mots de passe ne correspondent pas.");
    setBusy(true);
    setError(null);
    try {
      await register(form.email, form.password, form.display_name);
      nav("/reglages");
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  };
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  return (
    <div className="auth-page">
      <Card title="Créer un compte">
        <form className="form" onSubmit={submit}>
          <label>
            Nom affiché
            <input required minLength={2} maxLength={60} autoComplete="nickname" value={form.display_name} onChange={set("display_name")} />
          </label>
          <label>
            E-mail
            <input type="email" required autoComplete="email" value={form.email} onChange={set("email")} />
          </label>
          <label>
            Mot de passe <span className="muted small">(8 caractères minimum)</span>
            <input type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={set("password")} />
          </label>
          <label>
            Confirmation
            <input type="password" required minLength={8} autoComplete="new-password" value={form.confirm} onChange={set("confirm")} />
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Création…" : "Créer mon compte"}
          </button>
          <p className="muted small">
            Déjà inscrit ? <Link to="/connexion">Se connecter</Link>
          </p>
        </form>
      </Card>
    </div>
  );
}

export function SettingsPage() {
  const { user, settings, saveSettings, setUser, logout, ready } = useSession();
  const nav = useNavigate();
  const [draft, setDraft] = useState<UserSettings>(settings);
  const [name, setName] = useState(user?.display_name ?? "");
  const [pwd, setPwd] = useState({ current: "", next: "" });
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => setDraft(settings), [settings]);
  useEffect(() => setName(user?.display_name ?? ""), [user]);

  if (ready && !user) return <Navigate to="/connexion" replace />;
  if (!user) return null;

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null);
    try {
      await fn();
      setMsg({ kind: "ok", text: ok });
    } catch (e) {
      setMsg({ kind: "err", text: errMsg(e) });
    }
  };

  return (
    <div className="stack narrow">
      <h1>Réglages</h1>
      {msg && (
        <p className={msg.kind === "ok" ? "form-ok" : "form-error"} role="status">
          {msg.text}
        </p>
      )}

      <Card title="Affichage">
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            run(() => saveSettings(draft), "Réglages enregistrés.");
          }}
        >
          <label>
            Devise d'affichage
            <select value={draft.currency} onChange={(e) => setDraft({ ...draft, currency: e.target.value as UserSettings["currency"] })}>
              <option value="USD">Dollar US (USD)</option>
              <option value="EUR">Euro (EUR)</option>
              <option value="CAD">Dollar canadien (CAD)</option>
            </select>
          </label>
          <label>
            Thème
            <select value={draft.theme} onChange={(e) => setDraft({ ...draft, theme: e.target.value as UserSettings["theme"] })}>
              <option value="system">Système</option>
              <option value="light">Clair</option>
              <option value="dark">Sombre</option>
            </select>
          </label>
          <label>
            Pays par défaut sur l'accueil
            <select
              value={draft.default_country}
              onChange={(e) => setDraft({ ...draft, default_country: e.target.value as UserSettings["default_country"] })}
            >
              <option value="ALL">Tous</option>
              <option value="US">États-Unis</option>
              <option value="CA">Canada</option>
              <option value="FR">France</option>
              <option value="IT">Italie</option>
            </select>
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={draft.hide_small_positions}
              onChange={(e) => setDraft({ ...draft, hide_small_positions: e.target.checked })}
            />
            Masquer les positions de moins de 0,5 % du portefeuille
          </label>
          <label className="check">
            <input type="checkbox" checked={draft.email_alerts} onChange={(e) => setDraft({ ...draft, email_alerts: e.target.checked })} />
            Recevoir un e-mail quand une personne suivie déclare une transaction <span className="muted small">(préférence enregistrée)</span>
          </label>
          <button className="btn btn-primary">Enregistrer</button>
        </form>
      </Card>

      <Card title="Profil">
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => setUser(await api.updateProfile(name)), "Profil mis à jour.");
          }}
        >
          <label>
            E-mail
            <input value={user.email} disabled />
          </label>
          <label>
            Nom affiché
            <input required minLength={2} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <button className="btn btn-primary">Mettre à jour</button>
        </form>
      </Card>

      <Card title="Mot de passe">
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await api.changePassword(pwd.current, pwd.next);
              setPwd({ current: "", next: "" });
            }, "Mot de passe modifié.");
          }}
        >
          <label>
            Mot de passe actuel
            <input type="password" required autoComplete="current-password" value={pwd.current} onChange={(e) => setPwd({ ...pwd, current: e.target.value })} />
          </label>
          <label>
            Nouveau mot de passe
            <input type="password" required minLength={8} autoComplete="new-password" value={pwd.next} onChange={(e) => setPwd({ ...pwd, next: e.target.value })} />
          </label>
          <button className="btn btn-primary">Changer le mot de passe</button>
        </form>
      </Card>

      <Card title="Zone sensible">
        <div className="row-between">
          <button className="btn btn-ghost" onClick={() => { logout(); nav("/"); }}>
            Se déconnecter
          </button>
          <button
            className="btn btn-danger"
            onClick={() => {
              if (window.confirm("Supprimer définitivement votre compte et vos personnes suivies ?"))
                run(async () => {
                  await api.deleteAccount();
                  logout();
                  nav("/");
                }, "Compte supprimé.");
            }}
          >
            Supprimer mon compte
          </button>
        </div>
      </Card>
    </div>
  );
}
