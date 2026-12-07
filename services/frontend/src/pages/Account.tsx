import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { api, ApiError, type AlertRow, type ApiKey, type ApiUsage, type BillingInfo, type Branding, type UserSettings } from "../api";
import { PlanToggle, ProBadge } from "../components/pro";
import { Avatar, Card, Empty, Tw } from "../components/ui";
import { COUNTRIES, countryLabel, fmtDate, fmtNumber } from "../format";
import { CURRENCIES, useSession } from "../session";
import { DigestSignup } from "./Recap";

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
  const [params] = useSearchParams();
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
      nav(params.get("next") === "pro" ? "/tarifs" : "/");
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
            {t("auth.identifier")}
            <input type="text" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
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
          <p className="demo-hint small">{t("auth.demo")}</p>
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
                    {countryLabel(lang, c)}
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
          <PlanCard />

          <AlertsCard />
          <Card title={t("digest.cardTitle")} subtitle={t("recap.homeText")}>
            <DigestSignup compact />
            <p className="small">
              <Link to="/recap">{t("recap.seeLast")}</Link>
            </p>
          </Card>
          <BrandingCard />
          <DevConsole />
          {user.is_admin && (
            <p className="small">
              <Link to="/boite-envoi">{t("outbox.link")}</Link>
            </p>
          )}

          <Card title={t("settings.profile")}>
            <div className="avatar-edit">
              <Avatar url={user.avatar_url} name={user.display_name} size="lg" />
              <div className="avatar-actions">
                <label className="btn btn-ghost file-btn">
                  📷 <Tw k={user.avatar_url ? "settings.avatarChange" : "settings.avatarAdd"} />
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp,image/gif"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = "";
                      if (!f) return;
                      if (f.size > 5 * 1024 * 1024) return run(async () => Promise.reject(new ApiError(413, t("settings.avatarTooBig"))), "");
                      run(async () => setUser(await api.uploadAvatar(f)), t("settings.avatarSaved"));
                    }}
                  />
                </label>
                {user.avatar_url && (
                  <button type="button" className="btn btn-ghost" onClick={() => run(async () => setUser(await api.deleteAvatar()), t("settings.avatarRemoved"))}>
                    <Tw k="settings.avatarRemove" />
                  </button>
                )}
                <p className="muted small">{t("settings.avatarHelp")}</p>
              </div>
            </div>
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

function AlertsCard() {
  const { isPro, t, lang } = useSession();
  const [rows, setRows] = useState<AlertRow[] | null>(null);
  useEffect(() => {
    if (isPro) api.alerts().then((r) => setRows(r.alerts)).catch(() => setRows([]));
  }, [isPro]);
  if (!isPro)
    return (
      <Card title={<>{t("alerts.list")} <ProBadge /></>}>
        <p className="muted">
          {t("alerts.teaser")} <Link to="/tarifs">{t("pro.cta")} →</Link>
        </p>
      </Card>
    );
  return (
    <Card title={<>{t("alerts.list")} <ProBadge /></>}>
      {!rows ? null : rows.length === 0 ? (
        <Empty>{t("alerts.none")}</Empty>
      ) : (
        <ul className="alert-list">
          {rows.map((a) => (
            <li key={a.slug}>
              <Avatar url={a.photo_url} name={a.full_name} size="sm" />
              <div className="grow">
                <Link to={`/personne/${a.slug}`} className="strong-link">
                  {a.full_name}
                </Link>
                <div className="muted small">
                  {[a.by_email && t("alerts.email"), a.discord_webhook && "Discord", a.sms_number && "SMS"].filter(Boolean).join(" · ")}
                  {a.only_buys && ` · ${t("alerts.onlyBuys")}`}
                </div>
                {a.deliveries && a.deliveries.length > 0 && (
                  <div className="muted small">
                    {t("alerts.lastSent")} :{" "}
                    {a.deliveries
                      .slice(0, 3)
                      .map((d) => `${d.channel} ${d.status === "sent" ? "✓" : d.status === "not_configured" ? "—" : "✗"} ${fmtDate(lang, d.created_at)}`)
                      .join(", ")}
                  </div>
                )}
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={async () => {
                  await api.deleteAlert(a.slug);
                  setRows(rows.filter((r) => r.slug !== a.slug));
                }}
              >
                {t("alerts.remove")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function PlanCard() {
  const { user, plan, t, lang } = useSession();
  const [info, setInfo] = useState<BillingInfo | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.billing().then(setInfo).catch(() => setInfo(null));
  }, [plan]);
  const name = plan === "business" ? "Business" : plan === "pro" ? "Pro" : t("plan.free");
  return (
    <Card title={t("settings.plan")} actions={<PlanToggle />}>
      <p className="muted">
        {t("settings.planHelp", { p: name })}
        {info?.billing_interval && plan !== "free" && <> {t(info.billing_interval === "year" ? "settings.billedYearly" : "settings.billedMonthly")}</>}
        {info?.plan_until && plan !== "free" && <> {t("settings.renews", { d: fmtDate(lang, info.plan_until) })}</>}{" "}
        <Link to="/tarifs">{t("nav.pricing")} →</Link>
      </p>
      {info?.stripe_ready && info.has_customer && user && (
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() =>
            api
              .billingPortal()
              .then((r) => window.location.assign(r.url))
              .catch((e) => setErr(e instanceof ApiError ? e.message : t("common.error")))
          }
        >
          <Tw k="settings.manageBilling" />
        </button>
      )}
      {err && <p className="form-error">{err}</p>}
    </Card>
  );
}

/** Marque blanche (Business) : nom affiché + bot Telegram de l'abonné (jeton jamais renvoyé, seulement son indice). */
function BrandingCard() {
  const { isBusiness, t } = useSession();
  const [b, setB] = useState<Branding | null>(null);
  const [name, setName] = useState("");
  const [token, setToken] = useState("");
  const [chat, setChat] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const load = (x: Branding) => {
    setB(x);
    setName(x.brand_name ?? "");
    setChat(x.telegram_chat_id ?? "");
    setToken("");
  };
  useEffect(() => {
    if (isBusiness) api.branding().then(load).catch(() => setB(null));
  }, [isBusiness]);
  const title = (
    <>
      {t("brand.title")} <ProBadge plan="business" />
    </>
  );
  if (!isBusiness)
    return (
      <Card title={title}>
        <p className="muted" id="marque-blanche">
          {t("brand.subtitle")} <Link to="/tarifs">{t("dev.cta")} →</Link>
        </p>
      </Card>
    );
  const act = async (fn: () => Promise<string>) => {
    setMsg(null);
    try {
      setMsg({ kind: "ok", text: await fn() });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof ApiError ? e.message : t("auth.network") });
    }
  };
  const save = (e: { preventDefault(): void }, tok?: string) => {
    e.preventDefault();
    return act(async () => {
      load(await api.saveBranding({ brand_name: name.trim() || null, telegram_bot_token: tok ?? token.trim(), telegram_chat_id: chat.trim() || null }));
      return t("brand.saved");
    });
  };
  return (
    <Card title={title} subtitle={t("brand.subtitle")}>
      <form className="form" id="marque-blanche" onSubmit={save}>
        <div className="form-grid">
        <label>
          <span>{t("brand.name")}</span>
          <input value={name} maxLength={40} placeholder={t("brand.namePh")} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          <span>{t("brand.chat")}</span>
          <input value={chat} placeholder="@mon_canal / -100…" onChange={(e) => setChat(e.target.value)} />
        </label>
        </div>
        <label>
          <span>{t("brand.token")}</span>
          <input
            type="password"
            autoComplete="off"
            value={token}
            placeholder={b?.telegram_token_hint ? t("brand.tokenKeep", { hint: b.telegram_token_hint }) : "123456:ABC…"}
            onChange={(e) => setToken(e.target.value)}
          />
          <small className="muted">{t("brand.tokenHelp")}</small>
        </label>
        <div className="btn-row">
          <button type="submit" className="btn btn-gold">
            <Tw k="brand.save" />
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={!b?.telegram_token_hint || !b?.telegram_chat_id}
            onClick={() =>
              act(async () => {
                const r = await api.testTelegram();
                return t("brand.testOk", { status: t(r.status === "sent" ? "outbox.sent" : "outbox.kept") });
              })
            }
          >
            <Tw k="brand.test" />
          </button>
          {b?.telegram_token_hint && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={(e) => save(e, "-")}>
              <Tw k="brand.tokenRemove" />
            </button>
          )}
        </div>
        {msg && (
          <p className={msg.kind === "ok" ? "form-ok small" : "form-error small"} role="status">
            {msg.text}
          </p>
        )}
      </form>
    </Card>
  );
}

function DevConsole() {
  const { isBusiness, t, lang } = useSession();
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [usage, setUsage] = useState<ApiUsage | null>(null);
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const reload = () => {
    api.apiKeys().then(setKeys).catch(() => setKeys([]));
    api.apiUsage().then(setUsage).catch(() => setUsage(null));
  };
  useEffect(() => {
    if (isBusiness) reload();
  }, [isBusiness]);
  if (!isBusiness)
    return (
      <Card title={<>{t("dev.title")} <ProBadge plan="business" /></>}>
        <p className="muted">
          {t("dev.subtitle")} <Link to="/tarifs">{t("dev.cta")} →</Link>
        </p>
      </Card>
    );
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const pct = usage ? Math.min(100, (usage.month_requests / usage.monthly_quota) * 100) : 0;
  return (
    <Card title={<>{t("dev.title")} <ProBadge plan="business" /></>} subtitle={t("dev.subtitle")}>
      {usage && (
        <div className="quota">
          <div className="quota-head small">
            <span>{t("dev.usage")}</span>
            <b>
              {fmtNumber(lang, usage.month_requests)} / {fmtNumber(lang, usage.monthly_quota)}
            </b>
          </div>
          <div className="quota-bar" role="progressbar" aria-valuemin={0} aria-valuemax={usage.monthly_quota} aria-valuenow={usage.month_requests}>
            <span style={{ width: `${pct}%` }} className={pct > 90 ? "hot" : ""} />
          </div>
          <p className="muted small">{t("dev.limits", { m: usage.per_minute })}</p>
        </div>
      )}
      <form
        className="input-row"
        onSubmit={async (e) => {
          e.preventDefault();
          setErr(null);
          try {
            const k = await api.createApiKey(name || "API");
            setFresh(k.key ?? null);
            setCopied(false);
            setName("");
            reload();
          } catch (e2) {
            setErr(e2 instanceof ApiError ? e2.message : t("auth.network"));
          }
        }}
      >
        <input placeholder={t("dev.name")} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} aria-label={t("dev.name")} />
        <button className="btn btn-primary">{t("dev.create")}</button>
      </form>
      {err && <p className="form-error">{err}</p>}
      {fresh && (
        <div className="key-reveal" role="status">
          <p className="small">{t("dev.copyOnce")}</p>
          <div className="input-row">
            <code className="key-code">{fresh}</code>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => navigator.clipboard?.writeText(fresh).then(() => setCopied(true)).catch(() => undefined)}
            >
              {copied ? t("dev.copied") : t("dev.copy")}
            </button>
          </div>
        </div>
      )}
      {keys.length === 0 ? (
        <p className="muted small">{t("dev.none")}</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <tbody>
              {keys.map((k) => (
                <tr key={k.id} className={k.revoked_at ? "revoked" : ""}>
                  <td>
                    <b>{k.name}</b>
                    <div className="muted small mono">{k.prefix}…</div>
                  </td>
                  <td className="num small">{t("dev.monthReq", { n: fmtNumber(lang, k.month_requests ?? 0) })}</td>
                  <td className="muted small hide-sm">
                    {t("dev.lastUsed")} : {k.last_used_at ? fmtDate(lang, k.last_used_at) : t("dev.never")}
                  </td>
                  <td className="num">
                    {k.revoked_at ? (
                      <span className="muted small">{t("dev.revoked")}</span>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={async () => {
                          await api.revokeApiKey(k.id);
                          setKeys(await api.apiKeys());
                        }}
                      >
                        {t("dev.revoke")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted small">{t("dev.example")} :</p>
      <pre className="code-block">{`curl -H "X-API-Key: sk_live_…" ${origin}/api/persons/nancy-pelosi/transactions?limit=200
curl -H "X-API-Key: sk_live_…" ${origin}/api/insiders?days=90
curl -H "X-API-Key: sk_live_…" -o trades.csv "${origin}/api/export/bulk.csv?kind=transactions&since=2026-01-01"`}</pre>
    </Card>
  );
}
