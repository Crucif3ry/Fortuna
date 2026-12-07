from market.photos import commons_url, match_member, parse_congress, pick_entity, to_thumbnail


def ent(qid, p31="Q5", p27=None, p18=None, desc=""):
    claims = {"P31": [{"mainsnak": {"datavalue": {"value": {"id": p31}}}}]}
    if p27:
        claims["P27"] = [{"mainsnak": {"datavalue": {"value": {"id": p27}}}}]
    if p18:
        claims["P18"] = [{"mainsnak": {"datavalue": {"value": p18}}}]
    return {"id": qid, "claims": claims, "descriptions": {"en": {"value": desc}}}


def test_pick_entity_prefers_matching_country_and_role():
    ents = [
        ent("Q1", p27="Q30", p18="Footballer.jpg", desc="American football player"),
        ent("Q2", p27="Q30", p18="Senator.jpg", desc="United States senator from Ohio"),
        ent("Q3", p31="Q4167410", p18="Disamb.jpg", desc="Wikimedia disambiguation page"),
    ]
    assert pick_entity(ents, "politician", "US") == ("Q2", "Senator.jpg")


def test_pick_entity_rejects_namesakes_and_missing_photos():
    assert pick_entity([ent("Q1", p27="Q183", p18="x.jpg", desc="German footballer")], "politician", "US") is None
    assert pick_entity([ent("Q1", p27="Q30", desc="American politician")], "politician", "US") is None
    assert pick_entity([ent("Q1", p27="Q30", p18="f.jpg", desc="American football player")], "politician", "US") is None


def test_commons_url():
    assert commons_url("Donald Trump official portrait.jpg") == \
        "https://commons.wikimedia.org/wiki/Special:FilePath/Donald_Trump_official_portrait.jpg?width=320"


HOUSE = b"""<MemberData><members><member><statedistrict>CA11</statedistrict><member-info>
<bioguideID>P000197</bioguideID><lastname>Pelosi</lastname><firstname>Nancy</firstname></member-info></member>
<member><statedistrict>TX02</statedistrict><member-info><bioguideID>X000001</bioguideID><lastname>Smith</lastname>
<firstname>Adam</firstname></member-info></member><member><statedistrict>WA09</statedistrict><member-info>
<bioguideID>S000510</bioguideID><lastname>Smith</lastname><firstname>Adam</firstname></member-info></member>
</members></MemberData>"""
SENATE = b"""<contact_information><member><last_name>Paul</last_name><first_name>Rand</first_name><state>KY</state>
<bioguide_id>P000603</bioguide_id></member></contact_information>"""


def test_congress_matching():
    members = parse_congress(HOUSE, SENATE)
    assert len(members) == 4
    assert match_member("Nancy Pelosi", "CA", "house", members) == "P000197"
    assert match_member("Adam Smith", "WA", "house", members) == "S000510"  # homonymes départagés par l'État
    assert match_member("Rand Paul", None, "senate", members) == "P000603"
    assert match_member("John Doe", "NY", "house", members) is None


def test_thumbnail_is_square_jpeg():
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (900, 1200), (200, 120, 40)).save(buf, "PNG")
    data, ctype = to_thumbnail(buf.getvalue())
    assert ctype == "image/jpeg" and Image.open(io.BytesIO(data)).size == (320, 320)
    assert to_thumbnail(b"not an image") is None


class FakeWikidata:
    """Réponses Wikidata simulées ; `throttle` = nombre de 429 à renvoyer avant de répondre."""

    def __init__(self, throttle=0):
        self.calls, self.throttle = [], throttle

    def get(self, url, params=None, **kw):
        import httpx

        self.calls.append(params["action"])
        if self.throttle:
            self.throttle -= 1
            return httpx.Response(429, headers={"Retry-After": "7"}, request=httpx.Request("GET", url))
        if params["action"] == "wbsearchentities":
            n = params["search"].split()[-1]
            body = {"search": [{"id": f"Q{n}1"}, {"id": f"Q{n}2"}]}
        else:
            body = {"entities": {q: ent(q, p27="Q30", p18=f"{q}.jpg", desc="American politician")
                                 for q in params["ids"].split("|") if q.endswith("1")}}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))


def test_search_photos_batches_entity_lookups():
    from market.photos import Backoff, search_photos

    people = [{"id": i, "full_name": f"Élu {i}", "category": "politician", "country": "US", "wikidata_id": None}
              for i in range(1, 31)]
    http, got = FakeWikidata(), {}
    done, found = search_photos(http, people, Backoff(1, 10, sleep=lambda s: None),
                                lambda p, r: got.__setitem__(p["id"], r))
    assert (done, found) == (30, 30) and got[3] == ("Q31", "Q31.jpg")
    # 30 recherches + 2 chargements groupés (au lieu de 30 + 30)
    assert http.calls.count("wbsearchentities") == 30 and http.calls.count("wbgetentities") == 2


def test_search_photos_retries_after_throttle_then_gives_up():
    from market.photos import Backoff, search_photos

    people = [{"id": 1, "full_name": "Élu 1", "category": "politician", "country": "US", "wikidata_id": None}]
    pauses = []
    done, _ = search_photos(FakeWikidata(throttle=1), people, Backoff(30, 100, sleep=pauses.append), lambda p, r: None)
    assert done == 1 and pauses == [7]  # Retry-After respecté, même personne réessayée
    pauses.clear()
    done, _ = search_photos(FakeWikidata(throttle=99), people, Backoff(30, 100, sleep=pauses.append), lambda p, r: None)
    assert done == 0 and sum(pauses) <= 100  # budget de pauses épuisé : reporté au passage suivant


def test_backoff_doubles_and_caps():
    from market.photos import Backoff

    pauses = []
    b = Backoff(30, 10_000, sleep=pauses.append)
    for _ in range(6):
        b.wait(None)
    assert pauses == [30, 60, 120, 240, 480, 600]
    b.ok()
    b.wait(None)
    assert pauses[-1] == 30


def test_committees_parsing_and_matching():
    """Commissions du Congrès : élus en exercice, commissions plénières seulement, secteurs du mapping."""
    import yaml

    from market.committees import parse_committees, parse_legislators, parse_membership, sector_map
    from market.photos import match_member

    legislators = yaml.safe_load("""
- id: {bioguide: P000197}
  name: {first: Nancy, last: Pelosi}
  terms: [{type: rep, state: CA, district: 11}]
- id: {bioguide: T000001}
  name: {first: Tommy, last: Tuberville}
  terms: [{type: rep, state: AL}, {type: sen, state: AL}]
""")
    committees = yaml.safe_load("""
- {type: senate, name: Senate Committee on Armed Services, thomas_id: SSAS}
- {type: house, name: House Committee on Financial Services, thomas_id: HSBA}
""")
    membership = yaml.safe_load("""
SSAS: [{name: Tommy Tuberville, bioguide: T000001, rank: 4}]
SSAS13: [{name: Tommy Tuberville, bioguide: T000001, rank: 1, title: Chair}]
HSBA: [{name: Nancy Pelosi, bioguide: P000197, rank: 9, title: Ranking Member}]
""")
    members = parse_legislators(legislators)
    assert {m["chamber"] for m in members} == {"house", "senate"}
    assert match_member("Tommy Tuberville", None, "senate", members) == "T000001"
    assert match_member("Nancy Pelosi", "CA", "house", members) == "P000197"
    cs = {c["id"]: c for c in parse_committees(committees)}
    assert cs["SSAS"]["sectors"] == ["Industrie"] and cs["SSAS"]["label_fr"] == "Défense"
    ms = parse_membership(membership)
    assert [m["committee"] for m in ms["T000001"]] == ["SSAS"]  # sous-commission SSAS13 ignorée
    assert ms["P000197"][0]["role"] == "Ranking Member"
    # tous les secteurs du mapping existent dans fortuna_common/sectors.py
    from fortuna_common import sectors

    known = set(open(sectors.__file__, encoding="utf-8").read().split('"'))
    assert all(s in known for c in sector_map().values() for s in c["sectors"])
    # libellés à virgule quotés : chaque entrée a exactement fr / en / sectors
    assert all(set(c) == {"fr", "en", "sectors"} for c in sector_map().values())
