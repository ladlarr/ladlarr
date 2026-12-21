import pytest

from ladlarr.extract.equipment import BY_ID, VOCABULARY, combine, detect, map_listed, missing


def ids(hits):
    return {h.equipment_id for h in hits}


def test_detects_common_equipment_with_evidence():
    hits = detect("", ["Preheat the air fryer to 400F. Beat the butter in a stand mixer until fluffy.",
                       "Transfer to a Dutch oven and simmer."])
    assert ids(hits) == {"air_fryer", "stand_mixer", "dutch_oven"}
    by = {h.equipment_id: h for h in hits}
    assert by["stand_mixer"].evidence == "Beat the butter in a stand mixer until fluffy."
    assert all(h.source == "detected" for h in hits)


def test_title_counts():
    hits = detect("Air Fryer Chicken Wings", ["Put the wings in the basket."])
    assert ids(hits) == {"air_fryer"}
    assert hits[0].evidence.startswith("Recipe title")


def test_longest_match_wins():
    assert ids(detect("", ["Blend with an immersion blender."])) == {"immersion_blender"}
    assert ids(detect("", ["Heat a cast-iron skillet."])) == {"cast_iron_skillet"}


def test_negation_is_skipped():
    hits = detect("", ["No stand mixer needed: stir by hand.", "Do this without a food processor."])
    assert hits == []


def test_alternatives_share_a_group_and_either_satisfies():
    hits = detect("", ["Pulse in a food processor or blender until smooth."])
    assert ids(hits) == {"food_processor", "blender"}
    assert len({h.alt_group for h in hits}) == 1 and hits[0].alt_group is not None
    assert missing(hits, owned={"blender"}) == []
    assert ids(missing(hits, owned=set())) == {"food_processor", "blender"}


@pytest.mark.parametrize("sentence", [
    "Finely grate remaining lemon zest into a large pot (like a Dutch oven).",   # Bon Appétit, verbatim
    "Heat oil in a large pot, such as a Dutch oven, over medium heat.",
    "Bring to a boil in a large pot, preferably a Dutch oven.",
])
def test_an_example_of_a_general_item_is_optional(sentence):
    hits = {h.equipment_id: h for h in detect("", [sentence])}
    assert set(hits) == {"stockpot", "dutch_oven"}
    assert hits["dutch_oven"].optional and not hits["stockpot"].optional
    assert ids(missing(list(hits.values()), owned=set())) == {"stockpot"}


def test_example_stays_optional_when_the_general_item_is_mentioned_again():
    # Bon Appétit's pasta al limone: the pot is named twice, the Dutch oven once.
    hits = detect("", ["Cook pasta in a large pot of boiling salted water.",
                       "Finely grate remaining lemon zest into a large pot (like a Dutch oven)."])
    assert missing(hits, owned={"stockpot"}) == []


def test_like_without_a_preceding_item_is_not_an_alternative():
    hits = detect("", ["Stir like you mean it, then transfer to a Dutch oven."])
    assert ids(hits) == {"dutch_oven"} and not hits[0].optional


def test_optional_mentions_never_count_as_missing():
    hits = detect("", ["Use a stand mixer (optional) to knead.", "If you have a kitchen scale, weigh the flour.",
                       "TIP: If using an air fryer, preheat to 400 degrees."])
    assert {h.equipment_id: h.optional for h in hits} == {"stand_mixer": True, "kitchen_scale": True, "air_fryer": True}
    assert missing(hits, owned=set()) == []


def test_firm_mention_overrides_optional():
    hits = detect("", ["Use a stand mixer (optional).", "Whip the cream in the stand mixer."])
    assert hits[0].optional is False


def test_map_listed_handles_sites_wording():
    assert map_listed("Large Pan") == "skillet"
    assert map_listed("Small pot") == "saucepan"
    assert map_listed("Zester") == "microplane"
    assert map_listed("The Best Rasp Graters") == "microplane"
    assert map_listed("Dutch Ovens") == "dutch_oven"
    assert map_listed("Baking sheet") == "sheet_pan"
    assert map_listed("Paper Towel") == "paper_towels"
    assert map_listed("Oven mitts") is None


def test_combine_prefers_listed_and_keeps_unmapped():
    hits = combine(["Dutch Ovens", "Spider strainer thing"], "Braise", ["Brown the meat in the Dutch oven."], "Site")
    assert [(h.name, h.source, h.equipment_id) for h in hits] == [
        ("Dutch Ovens", "listed", "dutch_oven"), ("Spider strainer thing", "listed", "colander")]


def test_unmapped_listed_is_not_judged():
    hits = combine(["Oven mitts"], "x", [], "Site")
    assert missing(hits, owned=set()) == []


def test_vocabulary_is_well_formed():
    assert len(BY_ID) == len(VOCABULARY)
    for item in VOCABULARY:
        assert item.kind in {"appliance", "cookware", "bakeware", "tool"}
        assert item.regex.search(item.name) or not item.detect or item.id in {"pressure_cooker", "sous_vide", "knife_board"}, item.id
