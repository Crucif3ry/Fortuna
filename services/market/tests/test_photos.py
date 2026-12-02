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
