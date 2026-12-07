import type { Category, Country, TxType } from "./api";
import type { Lang } from "./i18n";

export const COUNTRIES: Country[] = ["US", "CA", "GB", "FR", "DE", "ES", "IT"];

const COUNTRY: Record<Lang, Record<Country, string>> = {
  fr: { US: "États-Unis", CA: "Canada", FR: "France", IT: "Italie", GB: "Royaume-Uni", DE: "Allemagne", ES: "Espagne" },
  en: { US: "United States", CA: "Canada", FR: "France", IT: "Italy", GB: "United Kingdom", DE: "Germany", ES: "Spain" },
};
export const countryLabel = (lang: Lang, c: Country) => COUNTRY[lang][c] ?? c;

const CATEGORY: Record<Lang, Record<Category, string>> = {
  fr: { politician: "Élu·e", investor: "Investisseur", executive: "Dirigeant·e" },
  en: { politician: "Politician", investor: "Investor", executive: "Executive" },
};
export const categoryLabel = (lang: Lang, c: Category) => CATEGORY[lang][c];

const TX: Record<Lang, Record<TxType, string>> = {
  fr: { BUY: "Achat", SELL: "Vente", EXCHANGE: "Échange", GRANT: "Attribution", EXERCISE: "Exercice", GIFT: "Don", OTHER: "Autre" },
  en: { BUY: "Buy", SELL: "Sell", EXCHANGE: "Exchange", GRANT: "Grant", EXERCISE: "Exercise", GIFT: "Gift", OTHER: "Other" },
};
export const txLabel = (lang: Lang, t: TxType) => TX[lang][t];

export const SOURCE_LABEL: Record<string, string> = {
  us_house: "STOCK Act · House",
  us_senate: "STOCK Act · Senate",
  us_oge: "OGE 278-T",
  sec_13f: "SEC 13F",
  sec_form4: "SEC Form 4",
  fr_hatvp: "HATVP",
  fr_amf: "AMF",
  uk_parliament: "UK Parliament",
  de_bafin: "BaFin",
  es_cnmv: "CNMV",
};

const LOCALE: Record<Lang, string> = { fr: "fr-FR", en: "en-GB" };
export const locale = (lang: Lang) => LOCALE[lang];

export function fmtDate(lang: Lang, d: string | null | undefined) {
  if (!d) return "—";
  const dt = new Date(d.length === 10 ? `${d}T00:00:00` : d);
  if (Number.isNaN(dt.getTime())) return d;
  return new Intl.DateTimeFormat(LOCALE[lang], { day: "2-digit", month: "short", year: "numeric" }).format(dt);
}

export function fmtMonth(lang: Lang, ym: string) {
  const dt = new Date(`${ym}-01T00:00:00`);
  return new Intl.DateTimeFormat(LOCALE[lang], { month: "short", year: "2-digit" }).format(dt);
}

export function fmtPct(lang: Lang, v: number | null | undefined, digits = 1) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const s = v.toLocaleString(LOCALE[lang], { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return `${v > 0 ? "+" : ""}${s}${lang === "fr" ? " %" : "%"}`;
}

/** Écart en points de pourcentage : « +4,2 pts » / « +4.2 pts ». */
export function fmtPts(lang: Lang, v: number | null | undefined) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const s = v.toLocaleString(LOCALE[lang], { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return `${v > 0 ? "+" : ""}${s}\u00a0pts`;
}

export function fmtNumber(lang: Lang, v: number | null | undefined, digits = 0) {
  if (v === null || v === undefined) return "—";
  return v.toLocaleString(LOCALE[lang], { maximumFractionDigits: digits });
}

export function perfClass(v: number | null | undefined) {
  if (v === null || v === undefined) return "";
  return v > 0 ? "pos" : v < 0 ? "neg" : "";
}
