import type { Category, Country, TxType } from "./api";

export const COUNTRY_LABEL: Record<Country, string> = { US: "États-Unis", CA: "Canada", FR: "France", IT: "Italie" };
export const COUNTRY_FLAG: Record<Country, string> = { US: "🇺🇸", CA: "🇨🇦", FR: "🇫🇷", IT: "🇮🇹" };
export const CATEGORY_LABEL: Record<Category, string> = {
  politician: "Élu·e",
  investor: "Investisseur",
  executive: "Dirigeant·e",
};
export const TX_LABEL: Record<TxType, string> = {
  BUY: "Achat",
  SELL: "Vente",
  EXCHANGE: "Échange",
  GRANT: "Attribution",
  EXERCISE: "Exercice",
  GIFT: "Don",
  OTHER: "Autre",
};
export const SOURCE_LABEL: Record<string, string> = {
  us_house: "STOCK Act · Chambre",
  us_senate: "STOCK Act · Sénat",
  sec_13f: "SEC 13F",
  sec_form4: "SEC Form 4",
  fr_hatvp: "HATVP",
  fr_amf: "AMF",
};

const dateFmt = new Intl.DateTimeFormat("fr-FR", { day: "2-digit", month: "short", year: "numeric" });
export function fmtDate(d: string | null | undefined) {
  if (!d) return "—";
  const dt = new Date(d.length === 10 ? `${d}T00:00:00` : d);
  return Number.isNaN(dt.getTime()) ? d : dateFmt.format(dt);
}

export function fmtPct(v: number | null | undefined, digits = 1) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const s = v.toLocaleString("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return `${v > 0 ? "+" : ""}${s} %`;
}

export function fmtNumber(v: number | null | undefined, digits = 0) {
  if (v === null || v === undefined) return "—";
  return v.toLocaleString("fr-FR", { maximumFractionDigits: digits });
}

/** Montant dans une devise d'origine (sans conversion). */
export function fmtNative(v: number | null | undefined, currency: string, compact = false) {
  if (v === null || v === undefined) return "—";
  return new Intl.NumberFormat("fr-FR", {
    style: "currency",
    currency,
    notation: compact ? "compact" : "standard",
    maximumFractionDigits: compact ? 1 : 0,
  }).format(v);
}

export function perfClass(v: number | null | undefined) {
  if (v === null || v === undefined) return "";
  return v > 0 ? "pos" : v < 0 ? "neg" : "";
}
