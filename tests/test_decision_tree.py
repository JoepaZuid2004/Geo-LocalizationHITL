"""Tests for sdss/decision_tree.py, on synthetic countries and claims.

Every rule and every outcome has a test, because the tree produces the thesis results.
Distances are set with destination() so they are exact in km, not in degrees.
"""

import pytest
from shapely.geometry import Point, box

from sdss import parameters as p
from sdss.claim import Claim
from sdss.confirmed import Restriction, confirmed_area
from sdss.countries import CountryShapes
from sdss.decision_tree import (CONFLICTING, CONSISTENT, CONTRADICTED, IMPRECISE,
                                INCONCLUSIVE, INSUFFICIENT, LOCATED, OPEN, POSSIBLY,
                                SUPPORTED, claim_relation, evaluate, meets_precision,
                                recompare_located)
from sdss.shapes import circle, destination

COUNTRIES = CountryShapes([("GR", box(20, 35, 26, 41)), ("BG", box(26, 41, 29, 44)),
                           ("TR", box(26, 36, 44, 41))])
ATHENS = (37.98, 23.73)
ANKARA = (39.93, 32.86)


def north_of(lat_lon, km):
    """The point km north of (lat, lon), as (lat, lon)."""
    lon, lat = destination(*lat_lon, 0, km)
    return lat, lon


def place_claim(lat_lon=ATHENS, radius_km=20.0):
    return Claim("place", "Athens, GR", "GR", circle(*lat_lon, radius_km), {}, radius_km)


GREECE_CLAIM = Claim("country", "GR", "GR", COUNTRIES.geometry_of("GR"), {})


def match(lat_lon, radius_km, name="evidence:1"):
    return Restriction(name, "inside", circle(*lat_lon, radius_km))


def clue(*isos, name="clue:1"):
    from shapely.ops import unary_union
    return Restriction(name, "inside", unary_union([COUNTRIES.geometry_of(i) for i in isos]))


def run(restrictions, claim=None, target="city", stopped=False):
    return evaluate(confirmed_area(restrictions), restrictions, claim, target, COUNTRIES,
                    stopped)


# --- C1: conflicts ------------------------------------------------------------------

def test_conflict_goes_back_to_the_loop_with_the_clashing_pair():
    result = run([clue("TR"), match(ATHENS, 1)], place_claim())
    assert (result.location, result.location_rule, result.reason) == (OPEN, "C1", CONFLICTING)
    assert result.conflicts == (("clue:1", "evidence:1"),)
    assert result.claim_verdict is None  # no area left to compare with the claim
    assert not result.finished


def test_conflict_after_stop_is_inconclusive_conflicting():
    result = run([clue("TR"), match(ATHENS, 1)], stopped=True)
    assert (result.location, result.reason, result.finished) == (INCONCLUSIVE, CONFLICTING, True)


def test_conflict_is_checked_before_the_claim():
    # Both matches lie in the claim, but cannot both be true: C1 wins over C2.
    result = run([match(ATHENS, 1), match(north_of(ATHENS, 10), 1, "evidence:2")],
                 place_claim())
    assert result.location_rule == "C1" and result.claim_verdict is None


# --- nothing confirmed --------------------------------------------------------------

def test_nothing_confirmed_is_open_and_insufficient():
    result = run([], place_claim())
    assert (result.location, result.location_rule, result.reason) == (OPEN, "C4", INSUFFICIENT)
    assert result.claim_verdict is None and not result.finished


def test_nothing_confirmed_after_stop_is_inconclusive_insufficient():
    result = run([], place_claim(), stopped=True)
    assert (result.location, result.reason, result.finished) == (INCONCLUSIVE, INSUFFICIENT, True)


# --- C2: the claim ------------------------------------------------------------------

def test_within_the_claim_is_supported():
    result = run([match(north_of(ATHENS, 5), 1)], place_claim())
    assert (result.claim_verdict, result.claim_rule) == (SUPPORTED, "C2")


def test_far_outside_the_claim_is_contradicted():
    result = run([match(ANKARA, 1)], place_claim())
    assert (result.claim_verdict, result.claim_rule) == (CONTRADICTED, "C2")


def test_one_country_clue_contradicts_a_claim_in_another_country():
    # Disproving is easier than proving: one hard fact is enough.
    result = run([clue("TR")], place_claim())
    assert result.claim_verdict == CONTRADICTED and result.finished
    assert result.location == OPEN  # not located at city level: the loop may go on


def test_a_country_clue_only_supports_a_country_claim():
    assert run([clue("GR")], GREECE_CLAIM).claim_verdict == SUPPORTED
    # Greece is far bigger than the 20 km around Athens: overlaps, so Possibly.
    assert run([clue("GR")], place_claim()).claim_verdict == POSSIBLY


def test_just_outside_the_radius_is_possibly_not_contradicted():
    # Match edge 10 km beyond the claim edge: inside the 20 km near-claim margin.
    near = match(north_of(ATHENS, 20 + 10 + 1), 1)
    assert run([near], place_claim(), target="exact_spot").claim_verdict == POSSIBLY


def test_beyond_the_margin_is_contradicted():
    far = match(north_of(ATHENS, 20 + p.NEAR_CLAIM_MARGIN_KM + 5 + 1), 1)
    assert run([far], place_claim(), target="exact_spot").claim_verdict == CONTRADICTED


@pytest.mark.parametrize("km_beyond_edge, expected", [(15, POSSIBLY), (25, "outside")])
def test_claim_relation_margin(km_beyond_edge, expected):
    shape = circle(*north_of(ATHENS, 20 + km_beyond_edge + 1), 1)
    assert claim_relation(shape, place_claim()) == expected


TURKEY_CLAIM = Claim("country", "TR", "TR", COUNTRIES.geometry_of("TR"), {})


def test_a_neighbouring_country_contradicts_a_country_claim():
    # Greece and Turkey share a border: touching is not overlapping, and country claims
    # get no near-claim margin.
    result = run([clue("GR")], TURKEY_CLAIM, target="city")
    assert (result.claim_verdict, result.claim_rule) == (CONTRADICTED, "C2")


def test_a_match_just_across_a_region_border_is_contradicted():
    region = Claim("region", "R", "GR", box(23, 37, 24, 38), {})
    just_out = Restriction("evidence:1", "inside", circle(37.5, 24.05, 2))  # ~2-6 km east
    assert run([just_out], region, target="exact_spot").claim_verdict == CONTRADICTED
    # The same distance from a place claim is only Possibly (margin).
    assert claim_relation(circle(*north_of(ATHENS, 25), 2), place_claim()) == POSSIBLY


def test_country_claim_overlap_is_possibly():
    result = run([clue("GR", "TR")], TURKEY_CLAIM, target="city")
    assert result.claim_verdict == POSSIBLY


def test_located_across_a_country_border_is_decided_by_its_point():
    # A small area mostly in Greece with a sliver in Turkey: Possibly at C2, then
    # Contradicted for a Turkey claim once located, because its point lies in Greece.
    straddle = Restriction("evidence:1", "inside", box(25.9, 38, 26.02, 38.1))
    assert run([straddle], TURKEY_CLAIM, target="exact_spot").claim_verdict == POSSIBLY
    result = run([straddle], TURKEY_CLAIM, target="city")
    assert (result.location, result.claim_verdict, result.claim_rule) == (LOCATED, CONTRADICTED, "C3")


def test_no_claim_gives_no_claim_verdict():
    result = run([match(ATHENS, 1)])
    assert result.claim_verdict is None and result.claim_rule is None
    assert result.location == LOCATED


# --- C3: precision ------------------------------------------------------------------

@pytest.mark.parametrize("target, largest_km, countries, expected", [
    ("country", 5000, {"RU"}, True),        # size does not matter at country level
    ("country", 50, {"BE", "NL"}, False),   # a small area over a border is not one country
    ("country", 50, set(), False),          # at sea: no country
    ("region", 200, {"GR"}, True),
    ("region", 201, {"GR"}, False),
    ("city", 25, {"GR"}, True),
    ("city", 25.1, {"GR"}, False),
    ("exact_spot", 1, {"GR"}, True),
    ("exact_spot", 1.5, {"GR"}, False),
])
def test_meets_precision(target, largest_km, countries, expected):
    assert meets_precision(target, largest_km, countries) == expected


def test_located_at_country_level_from_one_clue():
    result = run([clue("GR")], target="country")
    assert (result.location, result.location_rule, result.reason) == (LOCATED, "C3", None)
    assert result.measures["countries"] == ["GR"]


def test_two_countries_are_not_located_at_country_level():
    result = run([clue("GR", "BG")], target="country")
    assert (result.location, result.reason) == (OPEN, IMPRECISE)


def test_city_target_needs_a_small_area():
    assert run([match(ATHENS, 10)], target="city").location == LOCATED   # 20 km across
    assert run([match(ATHENS, 15)], target="city").location == OPEN      # 30 km across


def test_located_result_carries_its_measures_and_evidence():
    result = run([clue("GR"), match(ATHENS, 1, "evidence:7")], target="city")
    assert result.evidence_used == ("clue:1", "evidence:7")
    assert result.measures["largest_km"] == pytest.approx(2.0, abs=0.01)
    assert result.measures["area_km2"] == pytest.approx(3.14, abs=0.02)


def test_unknown_target_is_refused():
    with pytest.raises(ValueError):
        run([], target="street")


# --- C3 re-comparison: Possibly + Located -------------------------------------------

def test_located_overlapping_the_claim_edge_is_supported():
    # The area straddles the claim edge, but a point inside it lies in the claim.
    edge = match(north_of(ATHENS, 18), 3)
    assert run([edge], place_claim(), target="exact_spot").claim_verdict == POSSIBLY
    result = run([edge], place_claim(), target="city")
    assert (result.location, result.claim_verdict, result.claim_rule) == (LOCATED, SUPPORTED, "C3")


def test_located_just_outside_the_claim_stays_possibly():
    result = run([match(north_of(ATHENS, 20 + 10 + 1), 1)], place_claim(), target="city")
    assert (result.location, result.claim_verdict, result.claim_rule) == (LOCATED, POSSIBLY, "C3")


def test_located_area_reaching_into_the_margin_but_centred_beyond_it_is_contradicted():
    # A 22 km strip from 15 to 37 km beyond the claim edge: it touches the margin, so C2
    # says Possibly, but its middle lies 26 km beyond the edge.
    lat0 = north_of(ATHENS, 20 + 15)[0]
    lat1 = north_of(ATHENS, 20 + 37)[0]
    strip = Restriction("evidence:1", "inside", box(23.72, lat0, 23.74, lat1))
    assert run([strip], place_claim(), target="exact_spot").claim_verdict == POSSIBLY
    result = run([strip], place_claim(), target="city")
    assert (result.location, result.claim_verdict) == (LOCATED, CONTRADICTED)


def test_recompare_uses_the_representative_point():
    claim = place_claim()
    assert recompare_located(circle(*ATHENS, 1), claim) == SUPPORTED
    assert recompare_located(circle(*ANKARA, 1), claim) == CONTRADICTED


def test_a_decided_claim_is_not_recompared():
    # Within at C2 stays Supported by C2 when also Located.
    result = run([match(ATHENS, 1)], place_claim(), target="city")
    assert (result.location, result.claim_verdict, result.claim_rule) == (LOCATED, SUPPORTED, "C2")


# --- C4: stopping -------------------------------------------------------------------

def test_stop_with_an_area_overlapping_the_claim_is_inconclusive_consistent():
    result = run([clue("GR")], place_claim(), target="city", stopped=True)
    assert (result.location, result.reason, result.claim_verdict) == (INCONCLUSIVE, CONSISTENT, POSSIBLY)
    assert result.finished


def test_not_precise_and_no_claim_goes_on_as_imprecise():
    result = run([clue("GR")], target="city")
    assert (result.location, result.location_rule, result.reason) == (OPEN, "C4", IMPRECISE)
    assert not result.finished
    assert run([clue("GR")], target="city", stopped=True).location == INCONCLUSIVE


def test_supported_but_not_located_is_finished_but_open():
    result = run([clue("GR")], GREECE_CLAIM, target="city")
    assert (result.location, result.claim_verdict, result.finished) == (OPEN, SUPPORTED, True)


def test_dismissing_the_evidence_reopens_the_loop():
    # The tree has no memory: without the restriction it simply runs again.
    assert run([match(ATHENS, 1)], place_claim()).location == LOCATED
    assert run([], place_claim()).location == OPEN


def test_shapes_touching_in_one_point_count_as_a_conflict():
    a = Restriction("evidence:1", "inside", box(23, 37, 24, 38))
    b = Restriction("evidence:2", "inside", box(24, 37, 25, 38))  # shares one edge
    assert run([a, b]).location_rule == "C1"
    assert Point(24, 37.5).intersects(a.geometry)  # they do touch: only no area in common
