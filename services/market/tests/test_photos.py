from market.photos import commons_url, pick_entity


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
