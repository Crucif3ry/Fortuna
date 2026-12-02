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
from urllib.parse import quote

from sqlalchemy import text

from fortuna_common.db import fetch_all, transaction
from fortuna_common.http import RateLimitedClient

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


MAX_BYTES = 400_000


def cache_photos(http: RateLimitedClient, limit: int = 300) -> int:
    """Télécharge une fois chaque photo (Wikimedia, Parlement britannique, HATVP) et la stocke en base :
    l'API la sert ensuite elle-même (/api/persons/{slug}/photo), sans lien direct vers l'hôte d'origine."""
    with transaction() as c:
        rows = fetch_all(c, """SELECT p.id, p.photo_url FROM persons p LEFT JOIN person_photos ph ON ph.person_id = p.id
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
        if resp.status_code != 200 or not ctype.startswith("image/") or len(resp.content) > MAX_BYTES:
            continue
        with transaction() as c:
            c.execute(text("""INSERT INTO person_photos (person_id, content_type, data, source_url)
                              VALUES (:p, :t, :d, :u) ON CONFLICT (person_id) DO UPDATE SET content_type=EXCLUDED.content_type,
                              data=EXCLUDED.data, source_url=EXCLUDED.source_url, fetched_at=now()"""),
                      {"p": r["id"], "t": ctype, "d": resp.content, "u": r["photo_url"]})
        done += 1
    log.info("Photos mises en cache : %d/%d", done, len(rows))
    return done


def refresh_photos(http: RateLimitedClient, limit: int | None = None) -> int:
    limit = limit or int(os.environ.get("PHOTOS_MAX_PER_RUN", "300"))
    with transaction() as c:
        rows = fetch_all(c, """
            SELECT p.id, p.full_name, p.category, p.country, p.wikidata_id FROM persons p
            LEFT JOIN person_stats s ON s.person_id = p.id
            WHERE p.photo_url IS NULL AND NOT p.is_entity
              AND (p.photo_checked_at IS NULL OR p.photo_checked_at < now() - interval '30 days')
            ORDER BY COALESCE(s.total_value_usd, 0) + COALESCE(s.buy_volume_usd, 0) + COALESCE(s.sell_volume_usd, 0) DESC
            LIMIT :l""", l=limit)
    found = 0
    for r in rows:
        try:
            res = find_photo(http, r["full_name"], r["category"], r["country"], r["wikidata_id"])
        except WikimediaThrottled:
            log.warning("Wikimedia limite nos requêtes (HTTP 429) : photos reportées au prochain passage")
            break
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
