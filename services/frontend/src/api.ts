// Client HTTP des microservices (via la passerelle nginx : /api -> api, /auth -> auth)

export type Country = "US" | "CA" | "FR" | "IT" | "GB" | "DE" | "ES";
export type Category = "politician" | "investor" | "executive";
export type TxType = "BUY" | "SELL" | "EXCHANGE" | "GRANT" | "EXERCISE" | "GIFT" | "OTHER";

export interface PersonSummary {
  id: number;
  slug: string;
  /** plan gratuit : fiche hors Top 10 (listée, données détaillées réservées au plan Pro) */
  locked?: boolean;
  full_name: string;
  category: Category;
  country: Country;
  role: string | null;
  organization: string | null;
  party: string | null;
  photo_url: string | null;
  total_value_usd: number;
  total_cost_usd: number;
  unrealized_usd: number;
  realized_usd: number;
  perf_pct: number | null;
  n_positions: number;
  n_transactions: number;
  last_activity: string | null;
  top_sector: string | null;
  unlisted_value_usd: number;
  is_entity: boolean;
  photo_source: string | null;
  n_buys: number;
  n_sells: number;
  buy_volume_usd: number;
  sell_volume_usd: number;
  first_activity: string | null;
  n_declared_holdings: number;
  profile_kind: "portfolio" | "activity" | "empty";
  has_floor_values: boolean;
  perf_1m: number | null;
  perf_1y: number | null;
  perf_3y: number | null;
  perf_5y: number | null;
  perf_coverage_pct: number | null;
}

export interface SourceInfo {
  source: string;
  label: string;
  url: string | null;
  n: number;
  last: string | null;
}

export interface Committee {
  id: string;
  chamber: string;
  name: string;
  label_fr: string;
  label_en: string;
  /** secteurs (libellés français de sectors.py) sous la juridiction de la commission */
  sectors: string[];
  role: string | null;
}

export interface PersonDetail extends PersonSummary {
  sources: SourceInfo[];
  committees: Committee[];
}

export interface Position {
  security_id: number;
  /** éligibilité indicative au PEA (Pro ; null en gratuit) */
  pea_eligible?: boolean | null;
  ticker: string | null;
  market_symbol: string | null;
  name: string;
  sector: string;
  country: string | null;
  currency: string;
  shares: number | null;
  avg_cost_usd: number | null;
  cost_usd: number | null;
  price_usd: number | null;
  value_usd: number;
  unrealized_usd: number | null;
  realized_usd: number | null;
  perf_pct: number | null;
  weight_pct: number | null;
  basis: "holdings" | "transactions" | "declared";
  as_of: string | null;
  first_date: string | null;
  is_floor: boolean;
}

export interface Activity {
  monthly: { month: string; buy_usd: number; sell_usd: number; n_buys: number; n_sells: number }[];
  top: {
    ticker: string;
    market_symbol: string | null;
    name: string;
    sector: string | null;
    n_buys: number;
    n_sells: number;
    buy_usd: number;
    sell_usd: number;
    last_date: string;
  }[];
  sectors: { sector: string; buy_usd: number; sell_usd: number; n: number }[];
  n_traded: number;
}

export interface SectorRow {
  sector: string;
  value_usd: number;
  n_positions: number;
  weight_pct: number;
  n_buys: number;
}

export interface Transaction {
  /** commission de l'élu qui régule le secteur du titre (badge « Commission »), sinon null */
  committee_fr?: string | null;
  committee_en?: string | null;
  id: number;
  tx_date: string;
  filed_date: string | null;
  tx_type: TxType;
  source: string;
  source_url: string | null;
  shares: number | null;
  price: number | null;
  amount_min: number | null;
  amount_max: number | null;
  amount: number | null;
  amount_est?: number | null;
  est_currency?: string | null;
  currency: string;
  ownership: string | null;
  asset_description: string;
  ticker: string | null;
  market_symbol: string | null;
  security_name: string | null;
  sector: string | null;
  /** achat ou vente au marché libre (hors rémunération et plans programmés) */
  open_market?: boolean;
  /** plan de cession programmé (règle 10b5-1) */
  is_planned?: boolean;
  pea_eligible?: boolean | null;
}

export interface Snapshot {
  source: string;
  source_ref: string;
  as_of_date: string;
  filed_date: string | null;
  source_url: string | null;
  lines: number;
  value: number | null;
  currency: string;
}

export interface UnlistedHolding {
  asset_description: string;
  shares: number | null;
  value: number | null;
  currency: string;
  as_of_date: string;
  source: string;
  source_url: string | null;
}

export interface SecurityHit {
  id: number;
  ticker: string | null;
  market_symbol: string;
  name: string;
  sector: string | null;
  holders?: number;
}

export interface PersonHit {
  slug: string;
  full_name: string;
  photo_url?: string | null;
  country: Country;
  category: Category;
  organization: string | null;
  total_value_usd: number;
}

export interface Holder {
  slug: string;
  full_name: string;
  photo_url?: string | null;
  country: Country;
  category: Category;
  role: string | null;
  organization?: string | null;
  value_usd: number;
  shares: number | null;
  perf_pct: number | null;
  weight_pct: number | null;
  as_of: string | null;
  tickers?: string[];
  basis?: string;
}

export interface FeedItem {
  committee_fr?: string | null;
  committee_en?: string | null;
  tx_date: string;
  tx_type: TxType;
  amount: number | null;
  amount_min: number | null;
  amount_max: number | null;
  amount_est?: number | null;
  est_currency?: string | null;
  currency: string;
  source: string;
  asset_description: string;
  ticker: string | null;
  market_symbol: string | null;
  security_name: string | null;
  slug: string;
  full_name: string;
  photo_url?: string | null;
  country: Country;
  category: Category;
}

export interface Convergence {
  score: number;
  n_politicians: number;
  n_insiders: number;
  n_other_insiders: number;
  n_funds: number;
  buy_usd: number;
  first_buy: string | null;
  last_buy: string | null;
  buyers: string[];
  window_start: string;
  window_end: string;
  level: "high" | "medium" | "low" | null;
}

export interface ConvergenceRow extends Convergence {
  ticker: string | null;
  market_symbol: string | null;
  name: string;
  sector: string;
  country: string | null;
}

export interface SecurityDetail {
  id: number;
  /** score de convergence ; plan gratuit : { locked: true } (score non envoyé) */
  convergence: Convergence | { locked: true } | null;
  pea_eligible: boolean | null;
  ticker: string | null;
  market_symbol: string;
  name: string;
  cusip: string | null;
  isin: string | null;
  sector: string | null;
  industry: string | null;
  country: string | null;
  currency: string;
  last_price: { date: string; close: number } | null;
  holders: (Holder & { shares: number | null })[];
  transactions: {
    tx_date: string;
    tx_type: TxType;
    amount: number | null;
    amount_min: number | null;
    amount_max: number | null;
    amount_est?: number | null;
    est_currency?: string | null;
    shares: number | null;
    currency: string;
    source: string;
    source_url: string | null;
    slug: string;
    full_name: string;
    photo_url?: string | null;
    country: Country;
  }[];
  prices: { date: string; close: number }[];
  locked: number;
}

export interface Overview {
  totals: { persons: number; transactions: number; holdings: number; securities: number };
  counts: { country: Country; category: Category; n: number }[];
  sources: { source: string; label: string; status: string; finished_at: string | null; inserted: number; message: string | null }[];
}

export interface UserSettings {
  currency: "USD" | "EUR" | "CAD" | "GBP" | "CHF";
  theme: "system" | "light" | "dark";
  default_country: "ALL" | Country;
  hide_small_positions: boolean;
  email_alerts: boolean;
  language: "fr" | "en";
}

export type Plan = "free" | "pro" | "business";
export type BillingInterval = "month" | "year";

export interface BillingInfo {
  plan: Plan;
  plan_since: string | null;
  billing_interval: BillingInterval | null;
  plan_until: string | null;
  has_customer: boolean;
  mode: string;
  stripe_ready: boolean;
  prices_eur: { pro_month: number; pro_year: number; business_month: number };
}

export interface ApiUsage {
  month_requests: number;
  monthly_quota: number;
  per_minute: number;
  plan: Plan;
}

export interface User {
  id: number;
  email: string;
  display_name: string;
  plan: Plan;
  username?: string | null;
  is_admin?: boolean;
  avatar_url?: string | null;
}

export interface Paged<T> {
  items: T[];
  locked: number;
}

export interface PositionsResult extends Paged<Position> {
  locked_value_usd: number;
}

export interface TxResult extends Paged<Transaction> {
  total: number;
  snapshots: Snapshot[];
  locked_snapshots: number;
  history_days: number | null;
}

/** Déclarations rejouées : `portfolio` = sans délai (jour de l'opération), `delayed` = jour de la publication.
 *  Gratuit (`locked`) : 1 an brut, ni indice ni courbe ajustée au délai. */
export interface Performance {
  period: "1y" | "3y" | "5y";
  points: { date: string; portfolio: number | null; delayed: number | null; benchmark: number | null }[];
  started: string | null;
  portfolio_return_pct: number | null;
  coverage_pct: number;
  method: "replay";
  locked: boolean;
  benchmark?: string;
  benchmark_label?: string;
  benchmarks?: Record<string, string>;
  benchmark_return_pct?: number | null;
  excess_pct?: number | null;
  benchmark_source?: string | null;
  delayed_return_pct?: number | null;
  delay_gap_pts?: number | null;
  delayed_excess_pct?: number | null;
  median_delay_days?: number | null;
}

export interface Insiders {
  days: number;
  min_insiders: number;
  real?: boolean;
  sectors: { sector: string; n_buys: number; n_sells: number; n_buyers: number; buy_usd: number; sell_usd: number }[];
  consensus: {
    ticker: string | null;
    market_symbol: string | null;
    name: string;
    sector: string;
    country: string | null;
    n_buyers: number;
    n_sellers: number;
    buy_usd: number;
    sell_usd: number;
    last_buy: string;
    buyers: string[];
  }[];
  recent: {
    tx_date: string;
    tx_type: TxType;
    amount_usd: number | null;
    ticker: string | null;
    market_symbol: string | null;
    name: string;
    sector: string;
    slug: string;
    full_name: string;
    photo_url: string | null;
    country: Country;
    role: string | null;
    organization: string | null;
  }[];
}

export interface AlertConfig {
  by_email: boolean;
  discord_webhook: string | null;
  sms_number: string | null;
  only_buys: boolean;
  only_open_market: boolean;
  min_convergence: number;
  only_committee: boolean;
  /** Business : bot Telegram de marque blanche */
  by_telegram: boolean;
}

export interface AlertChannels {
  email: boolean;
  sms: boolean;
  discord: boolean;
  telegram: boolean;
  /** sans fournisseur, les messages sont gardés dans la boîte d'envoi de démonstration */
  demo_outbox: boolean;
}

export interface DigestStatus {
  subscribed: boolean;
  pending: boolean;
  lang?: "fr" | "en";
}

export interface DigestTop {
  full_name: string;
  slug: string;
  organization: string | null;
  role: string | null;
  country: Country;
  ticker: string | null;
  market_symbol: string | null;
  security_name: string | null;
  usd: number;
  convergence: number | null;
}

export interface DigestIssue {
  week: string;
  end: string;
  top: DigestTop[];
  stats: { n_filings: number; n_buyers: number; buy_usd: number; sell_usd: number };
  top_sector: { sector: string; usd: number } | null;
  convergence: { ticker: string | null; name: string; score: number }[];
  card_url: string | null;
}

export interface Branding {
  brand_name: string | null;
  telegram_chat_id: string | null;
  telegram_token_hint: string | null;
  plan: Plan;
}

export type RadarIndex = "cac40" | "sbf120";

export interface RadarIssuer {
  company: string;
  index: RadarIndex;
  ticker: string | null;
  market_symbol: string | null;
  sector: string;
  buyers: string[];
  n_buyers: number;
  n_sellers: number;
  n_buys: number;
  n_sells: number;
  buy_usd: number;
  sell_usd: number;
  net_usd: number;
  holding_buy_usd: number;
  last_buy: string | null;
  consensus: boolean;
}

export interface RadarTrade {
  tx_date: string;
  filed_date: string | null;
  tx_type: "BUY" | "SELL";
  amount_usd: number | null;
  shares: number | null;
  price: number | null;
  currency: string;
  company: string;
  index: RadarIndex;
  linked: string | null;
  venue: string | null;
  ticker: string | null;
  market_symbol: string | null;
  slug: string;
  full_name: string;
  role: string | null;
  is_entity: boolean;
  photo_url: string | null;
}

export interface Radar {
  index: RadarIndex;
  days: number;
  real: boolean;
  members: number;
  kpi: { n_issuers: number; n_buyers: number; buy_usd: number; sell_usd: number; holding_buy_usd: number; n_consensus: number };
  issuers: RadarIssuer[];
  recent: RadarTrade[];
}

export interface OutboxItem {
  id: number;
  channel: "email" | "sms" | "discord" | "telegram";
  kind: "alert" | "digest" | "confirm" | "test";
  recipient: string;
  subject: string | null;
  body: string;
  has_html: boolean;
  has_image: boolean;
  status: "sent" | "outbox" | "failed";
  detail: string | null;
  created_at: string;
}

export interface AlertRow extends AlertConfig {
  slug: string;
  full_name: string;
  country: Country;
  category: Category;
  photo_url: string | null;
  created_at: string;
  last_checked_at: string;
  deliveries: { channel: string; status: string; detail: string | null; n_transactions: number; created_at: string }[] | null;
}

export interface ApiKey {
  id: number;
  name: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  month_requests?: number;
  key?: string;
}

export interface Favorite {
  slug: string;
  full_name: string;
  photo_url?: string | null;
  country: Country;
  category: Category;
  role: string | null;
  organization: string | null;
  total_value_usd: number;
  perf_pct: number | null;
  last_activity: string | null;
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) {
    super(message);
  }
  /** Fonction réservée au plan Pro (HTTP 402) */
  get proRequired() {
    return this.status === 402;
  }
}

let authToken: string | null = null;
export function setToken(t: string | null) {
  authToken = t;
}

export type BasketId = "us-senate" | "us-house" | "us-insiders" | "eu-insiders" | "fr-cac40" | "convergence";

export interface CopyBasket {
  id: BasketId;
  n_lines: number;
  days: number;
  persons: { slug: string; name: string }[];
}

export interface CopyLine {
  symbol: string;
  ticker: string | null;
  name: string;
  price: number;
  price_date: string | null;
  target_weight: number;
  weight: number;
  shares: number;
  value: number;
  held: number;
  order: "BUY" | "SELL" | null;
  order_shares: number;
  order_amount: number;
  pea_eligible: boolean | null;
}

/** Simulateur Copy-Portfolio (Pro) : montants dans `currency` (devise choisie), actions entières. */
export interface CopyResult {
  currency: string;
  source: { person?: string; name?: string; basket?: BasketId };
  persons: { slug: string; name: string }[];
  lines: CopyLine[];
  total: number;
  invested: number;
  cash_left: number;
  buy_amount: number;
  sell_amount: number;
  n_lines: number;
  too_expensive: string[];
  unpriced: string[];
  unknown_holdings: string[];
  orders_text: string;
}

export interface CopyRequest {
  person?: string;
  basket?: BasketId;
  capital: number;
  currency: string;
  holdings?: { symbol: string; shares: number }[];
  max_lines?: number;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.body) headers["Content-Type"] = "application/json";
  // le jeton accompagne aussi /api : l'API y lit le plan (Free / Pro) du visiteur
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  const res = await fetch(path, { ...init, headers: { ...headers, ...(init.headers as Record<string, string>) } });
  if (!res.ok) {
    let msg = res.statusText;
    let code: string | undefined;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail)) msg = body.detail.map((d: { msg: string }) => d.msg).join(", ");
      else if (body.detail && typeof body.detail === "object") {
        msg = body.detail.message ?? msg;
        code = body.detail.code;
      }
    } catch {
      /* corps non JSON */
    }
    throw new ApiError(res.status, msg, code);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Téléchargement authentifié (export CSV) : le navigateur enregistre le fichier renvoyé. */
async function download(path: string, fallbackName: string) {
  const res = await fetch(path, { headers: authToken ? { Authorization: `Bearer ${authToken}` } : {} });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Contenu protégé (image, HTML) récupéré avec le jeton puis servi par une URL blob (à révoquer après usage). */
async function blob(path: string): Promise<string> {
  const res = await fetch(path, { headers: authToken ? { Authorization: `Bearer ${authToken}` } : {} });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return URL.createObjectURL(await res.blob());
}

function qs(params: Record<string, string | number | boolean | undefined | null>) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const api = {
  overview: () => request<Overview>("/api/overview"),
  persons: (p: { q?: string; country?: string; category?: string; sort?: string; limit?: number; offset?: number }) =>
    request<{ total: number; items: PersonSummary[] }>(`/api/persons${qs(p)}`),
  person: (slug: string) => request<PersonDetail>(`/api/persons/${encodeURIComponent(slug)}`),
  positions: (slug: string) => request<PositionsResult>(`/api/persons/${encodeURIComponent(slug)}/positions`),
  sectors: (slug: string) => request<SectorRow[]>(`/api/persons/${encodeURIComponent(slug)}/sectors`),
  transactions: (slug: string, p: { type?: string; real?: boolean; limit?: number; offset?: number }) =>
    request<TxResult>(`/api/persons/${encodeURIComponent(slug)}/transactions${qs(p)}`),
  activity: (slug: string) => request<Activity>(`/api/persons/${encodeURIComponent(slug)}/activity`),
  unlisted: (slug: string) => request<UnlistedHolding[]>(`/api/persons/${encodeURIComponent(slug)}/unlisted`),
  search: (q: string) => request<{ persons: PersonHit[]; securities: SecurityHit[] }>(`/api/search${qs({ q })}`),
  holders: (q: string, country?: string) =>
    request<{ securities: SecurityHit[]; holders: Holder[] }>(`/api/holders${qs({ q, country })}`),
  security: (symbol: string) => request<SecurityDetail>(`/api/securities/${encodeURIComponent(symbol)}`),
  recent: (p: { country?: string; type?: string; real?: boolean; limit?: number }) => request<FeedItem[]>(`/api/transactions/recent${qs(p)}`),
  fx: () => request<Record<string, number | string | null>>("/api/fx"),
  performance: (slug: string, period: string, benchmark?: string) =>
    request<Performance>(`/api/persons/${encodeURIComponent(slug)}/performance${qs({ period, benchmark })}`),
  copyBaskets: () => request<CopyBasket[]>("/api/copy/baskets"),
  copySimulate: (b: CopyRequest) => request<CopyResult>("/api/copy/simulate", { method: "POST", body: JSON.stringify(b) }),
  radar: (p: { index: RadarIndex; days: number; real: boolean }) =>
    request<Radar>(`/api/insiders/radar${qs({ index: p.index, days: p.days, real: String(p.real) })}`),
  insiders: (p: { days?: number; country?: string; real?: boolean }) =>
    request<Insiders>(`/api/insiders${qs({ ...p, real: p.real === undefined ? undefined : String(p.real) })}`),
  convergence: (p: { min_score?: number; country?: string; limit?: number }) =>
    request<{ items: ConvergenceRow[]; min_score: number }>(`/api/convergence${qs(p)}`),
  exportCsv: (slug: string, kind: "positions" | "transactions") =>
    download(`/api/persons/${encodeURIComponent(slug)}/export.csv${qs({ kind })}`, `fortuna-${slug}-${kind}.csv`),

  register: (b: { email: string; password: string; display_name: string }) =>
    request<{ token: string; user: User; settings: UserSettings }>("/auth/register", { method: "POST", body: JSON.stringify(b) }),
  login: (b: { email: string; password: string }) =>
    request<{ token: string; user: User; settings: UserSettings }>("/auth/login", { method: "POST", body: JSON.stringify(b) }),
  me: () => request<{ user: User; settings: UserSettings }>("/auth/me"),
  /** Photo de profil : le fichier est envoyé tel quel, le serveur le recadre et le ré-encode (256 px). */
  uploadAvatar: (file: File) => request<User>("/auth/me/avatar", { method: "PUT", body: file, headers: { "Content-Type": file.type } }),
  deleteAvatar: () => request<User>("/auth/me/avatar", { method: "DELETE" }),
  updateProfile: (display_name: string) =>
    request<User>("/auth/me", { method: "PATCH", body: JSON.stringify({ display_name }) }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("/auth/password", { method: "PUT", body: JSON.stringify({ current_password, new_password }) }),
  deleteAccount: () => request<void>("/auth/me", { method: "DELETE" }),
  saveSettings: (s: UserSettings) => request<UserSettings>("/auth/settings", { method: "PUT", body: JSON.stringify(s) }),
  favorites: () => request<Favorite[]>("/auth/favorites"),
  addFavorite: (slug: string) => request<void>(`/auth/favorites/${encodeURIComponent(slug)}`, { method: "PUT" }),
  removeFavorite: (slug: string) => request<void>(`/auth/favorites/${encodeURIComponent(slug)}`, { method: "DELETE" }),
  setPlan: (plan: Plan) => request<User>("/auth/plan", { method: "PUT", body: JSON.stringify({ plan }) }),
  alerts: () => request<{ alerts: AlertRow[]; channels: AlertChannels }>("/auth/alerts"),
  saveAlert: (slug: string, a: AlertConfig) =>
    request<AlertConfig>(`/auth/alerts/${encodeURIComponent(slug)}`, { method: "PUT", body: JSON.stringify(a) }),
  deleteAlert: (slug: string) => request<void>(`/auth/alerts/${encodeURIComponent(slug)}`, { method: "DELETE" }),
  testDiscord: (webhook: string) =>
    request<{ ok: boolean }>("/auth/alerts/test-discord", { method: "POST", body: JSON.stringify({ webhook }) }),
  apiKeys: () => request<ApiKey[]>("/auth/api-keys"),
  createApiKey: (name: string) => request<ApiKey>("/auth/api-keys", { method: "POST", body: JSON.stringify({ name }) }),
  revokeApiKey: (id: number) => request<void>(`/auth/api-keys/${id}`, { method: "DELETE" }),
  apiUsage: () => request<ApiUsage>("/auth/api-usage"),
  digestStatus: () => request<DigestStatus>("/auth/digest"),
  digestSubscribe: (lang: "fr" | "en", email?: string) =>
    request<DigestStatus>("/auth/digest/subscribe", { method: "POST", body: JSON.stringify({ lang, email: email || null }) }),
  digestLeave: () => request<void>("/auth/digest", { method: "DELETE" }),
  digestLatest: () => request<DigestIssue>("/api/digest/latest"),
  branding: () => request<Branding>("/auth/branding"),
  saveBranding: (b: { brand_name: string | null; telegram_bot_token?: string; telegram_chat_id: string | null }) =>
    request<Branding>("/auth/branding", { method: "PUT", body: JSON.stringify(b) }),
  testTelegram: () => request<{ ok: boolean; status: "sent" | "outbox" }>("/auth/branding/test-telegram", { method: "POST" }),
  outbox: (channel?: string) => request<OutboxItem[]>(`/auth/admin/outbox${qs({ channel, limit: 100 })}`),
  /** contenu protégé (jeton requis) : récupéré puis affiché via une URL blob */
  outboxBlob: (id: number, part: "html" | "image.png") => blob(`/auth/admin/outbox/${id}/${part}`),
  billing: () => request<BillingInfo>("/auth/billing"),
  /** Abonnement : URL Stripe Checkout, ou palier appliqué tout de suite en simulation (`url` nul) */
  checkout: (plan: "pro" | "business", interval: BillingInterval) =>
    request<{ mode: string; plan: Plan; url: string | null }>("/auth/billing/checkout", {
      method: "POST",
      body: JSON.stringify({ plan, interval }),
    }),
  billingPortal: () => request<{ url: string }>("/auth/billing/portal", { method: "POST" }),
};
