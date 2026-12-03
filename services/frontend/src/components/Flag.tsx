import { useId } from "react";
import type { Country } from "../api";
import { countryLabel } from "../format";
import { useSession } from "../session";

/*
 * Drapeaux en SVG : Windows n'affiche pas les emoji drapeaux (il montre « US », « FR »… à la place),
 * on dessine donc les 7 drapeaux nous-mêmes, sans dépendance ni requête réseau. Format 3:2 (sauf US/GB ramenés).
 */

function Tricolor({ a, b, c, vertical = true }: { a: string; b: string; c: string; vertical?: boolean }) {
  return vertical ? (
    <>
      <rect width="10" height="20" fill={a} />
      <rect x="10" width="10" height="20" fill={b} />
      <rect x="20" width="10" height="20" fill={c} />
    </>
  ) : (
    <>
      <rect width="30" height="6.67" fill={a} />
      <rect y="6.67" width="30" height="6.67" fill={b} />
      <rect y="13.33" width="30" height="6.67" fill={c} />
    </>
  );
}

function US() {
  const stripes = Array.from({ length: 13 }, (_, i) => i);
  return (
    <>
      {stripes.map((i) => (
        <rect key={i} y={(i * 20) / 13} width="30" height={20 / 13 + 0.02} fill={i % 2 ? "#fff" : "#B22234"} />
      ))}
      <rect width="12.5" height={(20 / 13) * 7} fill="#3C3B6E" />
      {Array.from({ length: 4 }, (_, r) =>
        Array.from({ length: 5 }, (_, c) => (
          <circle key={`${r}-${c}`} cx={1.4 + c * 2.42 + (r % 2) * 1.2} cy={1.6 + r * 2.5} r="0.55" fill="#fff" />
        )),
      )}
    </>
  );
}

function GB() {
  const id = useId().replace(/:/g, "");
  return (
    <>
      <defs>
        <clipPath id={`gb-${id}`}>
          <path d="M15,10 h15 v10 z v10 h-15 z h-15 v-10 z v-10 h15 z" />
        </clipPath>
      </defs>
      <rect width="30" height="20" fill="#012169" />
      <path d="M0,0 L30,20 M30,0 L0,20" stroke="#fff" strokeWidth="4" />
      <path d="M0,0 L30,20 M30,0 L0,20" stroke="#C8102E" strokeWidth="2.4" clipPath={`url(#gb-${id})`} />
      <path d="M15,0 v20 M0,10 h30" stroke="#fff" strokeWidth="6" />
      <path d="M15,0 v20 M0,10 h30" stroke="#C8102E" strokeWidth="3.6" />
    </>
  );
}

function CA() {
  return (
    <>
      <rect width="30" height="20" fill="#fff" />
      <rect width="7.5" height="20" fill="#D52B1E" />
      <rect x="22.5" width="7.5" height="20" fill="#D52B1E" />
      {/* feuille d'érable simplifiée */}
      <path
        fill="#D52B1E"
        d="M15 3.2l1.1 2.1 1.3-.7-.5 3 1.8-1.9.4 1 1.9-.4-.6 1.9.9.4-3 2.4.3 1.1-2.9-.5v2.8h-.6v-2.8l-2.9.5.3-1.1-3-2.4.9-.4-.6-1.9 1.9.4.4-1 1.8 1.9-.5-3 1.3.7z"
      />
    </>
  );
}

function ES() {
  return (
    <>
      <rect width="30" height="20" fill="#AA151B" />
      <rect y="5" width="30" height="10" fill="#F1BF00" />
    </>
  );
}

const FLAGS: Record<Country, () => JSX.Element> = {
  US,
  GB,
  CA,
  ES,
  FR: () => <Tricolor a="#002395" b="#fff" c="#ED2939" />,
  IT: () => <Tricolor a="#009246" b="#fff" c="#CE2B37" />,
  DE: () => <Tricolor a="#000" b="#DD0000" c="#FFCE00" vertical={false} />,
};

export function Flag({ country, size = 16, title = true }: { country: Country; size?: number; title?: boolean }) {
  const { lang } = useSession();
  const Draw = FLAGS[country];
  if (!Draw) return null;
  const label = countryLabel(lang, country);
  return (
    <svg
      className="flag"
      viewBox="0 0 30 20"
      width={size * 1.5}
      height={size}
      role={title ? "img" : undefined}
      aria-label={title ? label : undefined}
      aria-hidden={title ? undefined : true}
      preserveAspectRatio="none"
    >
      {title && <title>{label}</title>}
      <Draw />
    </svg>
  );
}
