"""Photos de profil.

Ordre de préférence :
  1. photo officielle fournie par la source (Parlement britannique, HATVP) — renseignée par les collecteurs ;
  2. portrait Wikidata (propriété P18, fichier Wikimedia Commons sous licence libre) : la personne est cherchée
     par son nom puis validée (être humain, pays de citoyenneté, description cohérente avec sa catégorie).
Les personnes morales (fonds, holdings) n'ont pas de photo : l'interface affiche leurs initiales.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
import time
from urllib.parse import quote

from sqlalchemy import text

from fortuna_common.db import fetch_all, transaction
from fortuna_common.http import RateLimitedClient
from fortuna_common.text import normalize_name

log = logging.getLogger("market.photos")
WD_API = "https://www.wikidata.org/w/api.php"
COUNTRY_QID = {"US": "Q30", "CA": "Q16", "FR": "Q142", "IT": "Q38", "GB": "Q145", "DE": "Q183", "ES": "Q29"}
LANG = {"FR": "fr", "IT": "it", "DE": "de", "ES": "es"}
KEYWORDS = {
    "politician": ("politic", "senator", "representative", "member of", "député", "deputy", "minister", "president",
                   "secretary", "mp ", "mep", "governor", "parliament", "sénat", "abgeordnet", "diputad", "politik"),
    "investor": ("investor", "businessman", "businesswoman", "business", "financier", "hedge fund", "fund manager",
                 "entrepreneur", "philanthrop", "economist", "executive"),
    "executive": ("businessman", "businesswoman", "business", "executive", "entrepreneur", "chief executive", "ceo",
                  "manager", "engineer", "investor", "unternehmer", "manager", "empresari", "dirigeant", "chairman"),
}
# identifiants connus pour lever toute ambiguïté sur les personnes les plus consultées
KNOWN = {"donald j. trump": "Q22686", "elon musk": "Q317521", "jeff bezos": "Q312556", "mark zuckerberg": "Q36215",
         "bill gates": "Q5284", "warren buffett": "Q47213"}


class WikimediaThrottled(Exception):
    pass


def commons_url(filename: str, width: int = 320) -> str:
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(filename.replace(' ', '_'))}?width={width}"


def _claim_ids(entity: dict, prop: str) -> list[str]:
    out = []
    for c in (entity.get("claims") or {}).get(prop, []):
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(v, dict) and v.get("id"):
            out.append(v["id"])
        elif isinstance(v, str):
            out.append(v)
    return out


def pick_entity(entities: list[dict], category: str, country: str) -> tuple[str, str] | None:
    """Choisit l'entité la plus plausible : humain (Q5) avec portrait (P18), puis pays et description."""
    best: tuple[int, str, str] | None = None
    for e in entities:
        if "Q5" not in _claim_ids(e, "P31"):
            continue
        images = _claim_ids(e, "P18")
        if not images:
            continue
        desc = " ".join(d.get("value", "") for d in (e.get("descriptions") or {}).values()).lower()
        if not any(k in desc for k in KEYWORDS.get(category, ())):
            continue  # la fonction décrite ne correspond pas : homonyme probable
        score = 2 + (2 if COUNTRY_QID.get(country) in _claim_ids(e, "P27") else 0)
        if best is None or score > best[0]:
            best = (score, e["id"], images[0])
    return (best[1], best[2]) if best else None


def _get(http: RateLimitedClient, params: dict) -> dict:
    r = http.get(WD_API, params={**params, "format": "json"}, retries=1)
    if r.status_code == 429:
        raise WikimediaThrottled()
    r.raise_for_status()
    return r.json()


def find_photo(http: RateLimitedClient, name: str, category: str, country: str,
               qid: str | None = None) -> tuple[str, str] | None:
    qid = qid or KNOWN.get(name.lower())
    if qid:
        ids = [qid]
    else:
        lang = LANG.get(country, "en")
        hits = _get(http, {"action": "wbsearchentities", "search": name, "language": lang, "uselang": lang,
                           "type": "item", "limit": 7}).get("search", [])
        ids = [h["id"] for h in hits]
    if not ids:
        return None
    ents = _get(http, {"action": "wbgetentities", "ids": "|".join(ids), "props": "claims|descriptions",
                       "languages": "en|fr|de|es|it"}).get("entities", {})
    entities = [ents[i] for i in ids if i in ents]
    if qid:  # identifiant imposé : seule la présence d'un portrait compte
        imgs = _claim_ids(entities[0], "P18") if entities else []
        return (qid, imgs[0]) if imgs else None
    return pick_entity(entities, category, country)


MAX_DOWNLOAD = 8_000_000
SIZE = 320


SMALL = 96


def small_variant(jpeg: bytes) -> bytes | None:
    """Vignette 96 px (listes, fil d'activité : affichée en 32-44 px), ~3 Ko au lieu de ~25 Ko."""
    import io

    from PIL import Image

    try:
        im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    im.thumbnail((SMALL, SMALL), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()


def fill_small_photos(limit: int = 5000) -> int:
    """Calcule les vignettes 96 px manquantes (portraits déjà en cache avant leur introduction)."""
    with transaction() as c:
        rows = fetch_all(c, "SELECT person_id, data FROM person_photos WHERE data_sm IS NULL LIMIT :l", l=limit)
    for r in rows:
        sm = small_variant(bytes(r["data"]))
        if sm:
            with transaction() as c:
                c.execute(text("UPDATE person_photos SET data_sm=:d WHERE person_id=:p"), {"d": sm, "p": r["person_id"]})
    if rows:
        log.info("Vignettes 96 px calculées : %d", len(rows))
    return len(rows)


def to_thumbnail(data: bytes) -> tuple[bytes, str] | None:
    """Recadre en carré (visage en haut) et réduit à 320 px, JPEG ~20 Ko."""
    import io

    from PIL import Image, ImageOps

    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    im = ImageOps.fit(im, (SIZE, SIZE), method=Image.LANCZOS, centering=(0.5, 0.3))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=84, optimize=True, progressive=True)
    return out.getvalue(), "image/jpeg"
HOUSE_XML = "https://clerk.house.gov/xml/lists/MemberData.xml"
SENATE_XML = "https://www.senate.gov/general/contact_information/senators_cfm.xml"
BIOGUIDE_PHOTO = "https://bioguide.congress.gov/photo/{id}.jpg"


def parse_congress(house_xml: bytes, senate_xml: bytes) -> list[dict]:
    """Membres en exercice du Congrès (listes officielles du Clerk et du Sénat) avec leur identifiant bioguide."""
    from lxml import etree

    out = []
    parser = etree.XMLParser(recover=True, resolve_entities=False, no_network=True)
    for m in etree.fromstring(house_xml, parser).iter("member"):
        bid = m.findtext("member-info/bioguideID")
        if bid:
            out.append({"bioguide": bid.strip(), "first": m.findtext("member-info/firstname") or "",
                        "last": m.findtext("member-info/lastname") or "", "state": (m.findtext("statedistrict") or "")[:2],
                        "chamber": "house"})
    for m in etree.fromstring(senate_xml, parser).iter("member"):
        bid = m.findtext("bioguide_id")
        if bid:
            out.append({"bioguide": bid.strip(), "first": (m.findtext("first_name") or "").strip(),
                        "last": (m.findtext("last_name") or "").strip(), "state": (m.findtext("state") or "").strip(),
                        "chamber": "senate"})
    return out


def match_member(full_name: str, state: str | None, chamber: str, members: list[dict]) -> str | None:
    """Rapproche « Nancy Pelosi » (+ État pour la Chambre) d'un membre : nom de famille exact, puis prénom."""
    words = normalize_name(full_name).split()
    if not words:
        return None
    cands = [m for m in members if m["chamber"] == chamber and normalize_name(m["last"]).split()[-1:] == words[-1:]]
    if state:
        cands = [m for m in cands if m["state"] == state] or cands
    if len(cands) > 1:
        first = words[0]
        cands = [m for m in cands if normalize_name(m["first"]).startswith(first[:3]) or first.startswith(normalize_name(m["first"])[:3])]
    return cands[0]["bioguide"] if len(cands) == 1 else None


def congress_photos(http: RateLimitedClient) -> int:
    """Photos officielles (bioguide.congress.gov) des membres du Congrès issus du STOCK Act."""
    with transaction() as c:
        rows = fetch_all(c, """SELECT p.id, p.full_name, pi.source, pi.external_id FROM persons p
                               JOIN person_identifiers pi ON pi.person_id = p.id
                               WHERE pi.source IN ('us_house', 'us_senate') AND p.photo_url IS NULL""")
    if not rows:
        return 0
    try:
        members = parse_congress(http.get(HOUSE_XML).content, http.get(SENATE_XML).content)
    except Exception:  # noqa: BLE001
        log.exception("Listes officielles du Congrès indisponibles")
        return 0
    n = 0
    for r in rows:
        state = r["external_id"].split("|")[1] if "|" in r["external_id"] else None
        bid = match_member(r["full_name"], state, "house" if r["source"] == "us_house" else "senate", members)
        if bid:
            n += 1
            with transaction() as c:
                c.execute(text("UPDATE persons SET photo_url=:u, photo_source='congress' WHERE id=:id"),
                          {"u": BIOGUIDE_PHOTO.format(id=bid), "id": r["id"]})
    log.info("Congrès : %d photos officielles sur %d élus", n, len(rows))
    return n


def cache_photos(http: RateLimitedClient, limit: int = 300) -> int:
    """Télécharge une fois chaque photo (Wikimedia, Parlement britannique, HATVP) et la stocke en base :
    l'API la sert ensuite elle-même (/api/persons/{slug}/photo), sans lien direct vers l'hôte d'origine."""
    with transaction() as c:
        rows = fetch_all(c, """SELECT p.id, p.photo_url, p.photo_source FROM persons p LEFT JOIN person_photos ph ON ph.person_id = p.id
                               WHERE p.photo_url IS NOT NULL AND (ph.person_id IS NULL OR ph.source_url <> p.photo_url)
                               LIMIT :l""", l=limit)
    done = 0
    for r in rows:
        try:
            resp = http.get(r["photo_url"], retries=1)
        except Exception:  # noqa: BLE001
            continue
        ctype = resp.headers.get("content-type", "").split(";")[0].strip()
        if resp.status_code == 429:
            log.warning("Hôte des photos en limitation (429) : reprise au prochain passage")
            break
        if resp.status_code in (404, 410) or (resp.status_code == 200 and not ctype.startswith("image/")):
            # lien mort : source officielle (ex. ancienne URL du Sénat fournie par la HATVP) -> la recherche Wikidata
            # prend le relais ; fichier Commons supprimé -> pas de nouvel essai avant 30 jours (sinon boucle sans fin)
            checked = "now()" if r["photo_source"] == "wikidata" else "NULL"
            with transaction() as c:
                c.execute(text(f"UPDATE persons SET photo_url=NULL, photo_source=NULL, photo_checked_at={checked} WHERE id=:id"),
                          {"id": r["id"]})
            continue
        if resp.status_code != 200 or len(resp.content) > MAX_DOWNLOAD:
            continue
        thumb = to_thumbnail(resp.content)
        if not thumb:
            continue
        with transaction() as c:
            c.execute(text("""INSERT INTO person_photos (person_id, content_type, data, data_sm, source_url)
                              VALUES (:p, :t, :d, :sm, :u) ON CONFLICT (person_id) DO UPDATE SET content_type=EXCLUDED.content_type,
                              data=EXCLUDED.data, data_sm=EXCLUDED.data_sm, source_url=EXCLUDED.source_url, fetched_at=now()"""),
                      {"p": r["id"], "t": thumb[1], "d": thumb[0], "sm": small_variant(thumb[0]), "u": r["photo_url"]})
        done += 1
    log.info("Photos mises en cache : %d/%d", done, len(rows))
    return done


def refresh_photos(http: RateLimitedClient, limit: int | None = None) -> int:
    limit = limit or int(os.environ.get("PHOTOS_MAX_PER_RUN", "300"))
    fill_small_photos()
    try:
        congress_photos(http)
    except Exception:  # noqa: BLE001
        log.exception("Photos du Congrès en erreur")
    cache_photos(http)  # photos officielles déjà connues (UK, HATVP, Congrès) avant la recherche Wikidata
    with transaction() as c:
        rows = fetch_all(c, """
            SELECT p.id, p.full_name, p.category, p.country, p.wikidata_id FROM persons p
            LEFT JOIN person_stats s ON s.person_id = p.id
            WHERE p.photo_url IS NULL AND NOT p.is_entity
              AND (p.photo_checked_at IS NULL OR p.photo_checked_at < now() - interval '30 days')
            ORDER BY (p.category = 'politician') DESC,
                     COALESCE(s.total_value_usd, 0) + COALESCE(s.buy_volume_usd, 0) + COALESCE(s.sell_volume_usd, 0) DESC
            LIMIT :l""", l=limit)
    found = throttled = 0
    pause = int(os.environ.get("PHOTOS_THROTTLE_PAUSE", "60"))
    for r in rows:
        try:
            res = find_photo(http, r["full_name"], r["category"], r["country"], r["wikidata_id"])
            throttled = 0
        except WikimediaThrottled:
            throttled += 1
            if throttled > 5:
                log.warning("Wikimedia limite nos requêtes (HTTP 429) : photos reportées au prochain passage")
                break
            log.info("Wikimedia : pause de %ds (429)", pause * throttled)
            time.sleep(pause * throttled)
            continue
        except Exception:  # noqa: BLE001
            log.exception("Photo de %s", r["full_name"])
            res = None
        with transaction() as c:
            if res:
                found += 1
                c.execute(text("""UPDATE persons SET wikidata_id=:q, photo_url=:u, photo_source='wikidata',
                                  photo_checked_at=now() WHERE id=:id"""),
                          {"q": res[0], "u": commons_url(res[1]), "id": r["id"]})
            else:
                c.execute(text("UPDATE persons SET photo_checked_at=now() WHERE id=:id"), {"id": r["id"]})
    log.info("Photos : %d trouvées sur %d personnes examinées", found, len(rows))
    cache_photos(http)
    return found


IMPORT_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def import_photos(folder: str | Path) -> int:
    """Importe des photos fournies à la main (droits détenus par l'utilisateur) : un fichier `<slug>.jpg|png|webp`
    par personne. Recadrées en vignette comme les autres, elles priment sur la recherche automatique."""
    done = 0
    for f in sorted(Path(folder).iterdir()):
        if f.suffix.lower() not in IMPORT_EXT:
            continue
        thumb = to_thumbnail(f.read_bytes())
        if not thumb:
            log.warning("Image illisible : %s", f.name)
            continue
        url = f"manual:{f.name}"
        with transaction() as c:
            pid = c.execute(text("SELECT id FROM persons WHERE slug=:s"), {"s": f.stem}).scalar()
            if pid is None:
                log.warning("Aucune personne pour %s (le nom du fichier doit être le slug du profil)", f.name)
                continue
            c.execute(text("""UPDATE persons SET photo_url=:u, photo_source='manual', photo_checked_at=now()
                              WHERE id=:id"""), {"u": url, "id": pid})
            c.execute(text("""INSERT INTO person_photos (person_id, content_type, data, data_sm, source_url)
                              VALUES (:p, :t, :d, :sm, :u) ON CONFLICT (person_id) DO UPDATE SET content_type=EXCLUDED.content_type,
                              data=EXCLUDED.data, data_sm=EXCLUDED.data_sm, source_url=EXCLUDED.source_url, fetched_at=now()"""),
                      {"p": pid, "t": thumb[1], "d": thumb[0], "sm": small_variant(thumb[0]), "u": url})
        done += 1
    log.info("Photos importées : %d", done)
    return done
