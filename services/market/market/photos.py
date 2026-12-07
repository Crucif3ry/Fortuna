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
    def __init__(self, retry_after: float | None = None):
        super().__init__(retry_after)
        self.retry_after = retry_after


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
        try:
            after = float(r.headers.get("Retry-After", ""))
        except ValueError:
            after = None
        raise WikimediaThrottled(after)
    r.raise_for_status()
    return r.json()


def _entities(http: RateLimitedClient, ids: list[str]) -> dict[str, dict]:
    """wbgetentities par lots de 50 identifiants (maximum de l'API) : une requête pour 50 candidats."""
    out: dict[str, dict] = {}
    uniq = list(dict.fromkeys(ids))
    for i in range(0, len(uniq), 50):
        out.update(_get(http, {"action": "wbgetentities", "ids": "|".join(uniq[i:i + 50]),
                               "props": "claims|descriptions", "languages": "en|fr|de|es|it"}).get("entities", {}))
    return out


def _search(http: RateLimitedClient, name: str, country: str) -> list[str]:
    lang = LANG.get(country, "en")
    hits = _get(http, {"action": "wbsearchentities", "search": name, "language": lang, "uselang": lang,
                       "type": "item", "limit": 7}).get("search", [])
    return [h["id"] for h in hits]


def resolve(person: dict, ids: list[str], ents: dict[str, dict]) -> tuple[str, str] | None:
    """Choisit le portrait d'une personne parmi ses candidats déjà chargés (identifiant imposé ou recherche)."""
    qid = person.get("wikidata_id") or KNOWN.get(person["full_name"].lower())
    if qid:  # identifiant imposé : seule la présence d'un portrait compte
        imgs = _claim_ids(ents[qid], "P18") if qid in ents else []
        return (qid, imgs[0]) if imgs else None
    return pick_entity([ents[i] for i in ids if i in ents], person["category"], person["country"])


def find_photo(http: RateLimitedClient, name: str, category: str, country: str,
               qid: str | None = None) -> tuple[str, str] | None:
    person = {"full_name": name, "category": category, "country": country, "wikidata_id": qid}
    qid = qid or KNOWN.get(name.lower())
    ids = [qid] if qid else _search(http, name, country)
    if not ids:
        return None
    return resolve(person, ids, _entities(http, ids))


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


def cache_photos(http: RateLimitedClient, limit: int = 300, person_ids: list[int] | None = None) -> int:
    """Télécharge une fois chaque photo (Wikimedia, Parlement britannique, HATVP) et la stocke en base :
    l'API la sert ensuite elle-même (/api/persons/{slug}/photo), sans lien direct vers l'hôte d'origine.
    Profils prioritaires d'abord (voir `PRIORITY`) ; `person_ids` restreint aux personnes données."""
    with transaction() as c:
        rows = fetch_all(c, f"""SELECT p.id, p.photo_url, p.photo_source FROM persons p
                               LEFT JOIN person_photos ph ON ph.person_id = p.id
                               LEFT JOIN person_stats s ON s.person_id = p.id
                               WHERE p.photo_url IS NOT NULL AND (ph.person_id IS NULL OR ph.source_url <> p.photo_url)
                                 AND (CAST(:ids AS bigint[]) IS NULL OR p.id = ANY(CAST(:ids AS bigint[])))
                               ORDER BY {PRIORITY} LIMIT :l""", l=limit, ids=person_ids)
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


# Ordre de traitement : profils suivis par les utilisateurs, puis élus, puis par poids (valeur + volume échangé).
PRIORITY = """(SELECT count(*) FROM user_favorites f WHERE f.person_id = p.id) DESC, (p.category = 'politician') DESC,
              COALESCE(s.total_value_usd, 0) + COALESCE(s.buy_volume_usd, 0) + COALESCE(s.sell_volume_usd, 0) DESC, p.id"""


class Backoff:
    """Pause croissante sur refus Wikimedia (HTTP 429) : Retry-After si fourni, sinon 30 s, 60 s, 120 s… (10 min max).
    Le passage s'arrête quand le total des pauses dépasse `budget` secondes (reprise au passage suivant)."""

    def __init__(self, base: float, budget: float, sleep=time.sleep):
        self.base, self.budget, self.spent, self.n, self.sleep = base, budget, 0.0, 0, sleep

    def wait(self, retry_after: float | None) -> bool:
        self.n += 1
        delay = min(retry_after if retry_after else self.base * 2 ** (self.n - 1), 600)
        if self.spent + delay > self.budget:
            return False
        log.info("Wikimedia : pause de %ds (429)", delay)
        self.sleep(delay)
        self.spent += delay
        return True

    def ok(self) -> None:
        self.n = 0


def _throttled_call(backoff: Backoff, fn, *args):
    """Appelle `fn` en réessayant après une pause sur 429 ; None si le budget de pauses est épuisé."""
    while True:
        try:
            res = fn(*args)
            backoff.ok()
            return res
        except WikimediaThrottled as e:
            if not backoff.wait(e.retry_after):
                return None


def search_photos(http: RateLimitedClient, people: list[dict], backoff: Backoff, on_found) -> tuple[int, int]:
    """Recherche groupée : une recherche par nom, puis les candidats de plusieurs personnes sont chargés en une seule
    requête wbgetentities (50 identifiants). ~2x moins de requêtes Wikidata qu'une recherche + chargement par
    personne. `on_found(person, (qid, file) | None)` est appelé dès qu'une personne est tranchée.
    Renvoie (personnes traitées, portraits trouvés)."""
    pending: list[tuple[dict, list[str]]] = []
    done = found = 0

    def flush() -> bool:
        nonlocal done, found
        if not pending:
            return True
        ids = [i for _, cand in pending for i in cand]
        ents = _throttled_call(backoff, _entities, http, ids)
        if ents is None:
            return False
        for person, cand in pending:
            res = resolve(person, cand, ents)
            found += bool(res)
            done += 1
            on_found(person, res)
        pending.clear()
        return True

    for person in people:
        qid = person.get("wikidata_id") or KNOWN.get(person["full_name"].lower())
        if qid:
            cand = [qid]
        else:
            cand = _throttled_call(backoff, _search, http, person["full_name"], person["country"])
            if cand is None:
                break
        if not cand:
            on_found(person, None)
            done += 1
            continue
        pending.append((person, cand))
        if sum(len(c) for _, c in pending) >= 43:  # lot suivant > 50 identifiants : on charge maintenant
            if not flush():
                break
    else:
        flush()
    return done, found


def refresh_photos(http: RateLimitedClient, limit: int | None = None) -> int:
    limit = limit or int(os.environ.get("PHOTOS_MAX_PER_RUN", "300"))
    fill_small_photos()
    try:
        congress_photos(http)
    except Exception:  # noqa: BLE001
        log.exception("Photos du Congrès en erreur")
    cache_photos(http)  # photos officielles déjà connues (UK, HATVP, Congrès) avant la recherche Wikidata
    with transaction() as c:
        rows = fetch_all(c, f"""
            SELECT p.id, p.full_name, p.category, p.country, p.wikidata_id FROM persons p
            LEFT JOIN person_stats s ON s.person_id = p.id
            WHERE p.photo_url IS NULL AND NOT p.is_entity
              AND (p.photo_checked_at IS NULL OR p.photo_checked_at < now() - interval '30 days')
            ORDER BY {PRIORITY}
            LIMIT :l""", l=limit)
    backoff = Backoff(float(os.environ.get("PHOTOS_THROTTLE_PAUSE", "30")),
                      float(os.environ.get("PHOTOS_MAX_PAUSE_SECONDS", "900")))
    batch: list[int] = []

    def on_found(person: dict, res: tuple[str, str] | None) -> None:
        with transaction() as c:
            if res:
                c.execute(text("""UPDATE persons SET wikidata_id=:q, photo_url=:u, photo_source='wikidata',
                                  photo_checked_at=now() WHERE id=:id"""),
                          {"q": res[0], "u": commons_url(res[1]), "id": person["id"]})
                batch.append(person["id"])
            else:
                c.execute(text("UPDATE persons SET photo_checked_at=now() WHERE id=:id"), {"id": person["id"]})
        if len(batch) >= 10:  # portraits visibles au fil de l'eau, sans attendre la fin du passage
            cache_photos(http, person_ids=list(batch))
            batch.clear()

    try:
        done, found = search_photos(http, rows, backoff, on_found)
    finally:
        if batch:
            cache_photos(http, person_ids=batch)
    if done < len(rows):
        log.warning("Wikimedia limite nos requêtes (HTTP 429) : %d personnes reportées au prochain passage",
                    len(rows) - done)
    log.info("Photos : %d trouvées sur %d personnes examinées", found, done)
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
