"""Tests for sdss/confirmed.py, on synthetic countries."""

import pytest
from shapely.geometry import Point, box

from clues.evidence import ExternalEvidence
from lookups.clues import CountryConstraint
from sdss.confirmed import (Restriction, area_km2, clue_restriction, confirmed_area,
                            conflicts, countries_in, evidence_restriction,
                            largest_distance_km)
from sdss.countries import CountryShapes
from sdss.shapes import circle

# box(min_lon, min_lat, max_lon, max_lat): three neighbours in a row.
COUNTRIES = CountryShapes([("GR", box(20, 35, 26, 41)), ("BG", box(26, 41, 29, 44)),
                           ("TR", box(26, 36, 44, 41))])
ATHENS = (37.98, 23.73)


def constraint(compatible, weak=(), clue_type="script"):
    return CountryConstraint(clue_type, "X", frozenset(compatible), frozenset(weak),
                             True, "test")


def evidence(geometry, kind="location_match", strength="strong", status="active"):
    return ExternalEvidence(1, 1, kind, geometry, "Google Street View", strength,
                            status=status)


# --- restrictions -------------------------------------------------------------------

def test_clue_keeps_its_compatible_and_weak_countries():
    r = clue_restriction("clue:1", constraint({"GR"}, weak={"BG"}), COUNTRIES)
    assert r.keep == "inside"
    assert r.geometry.contains(Point(23, 38)) and r.geometry.contains(Point(27, 42))
    assert not r.geometry.contains(Point(35, 38))  # TR


def test_place_names_and_unknown_countries_do_not_restrict():
    assert clue_restriction("clue:1", constraint({"GR"}, clue_type="place_name"), COUNTRIES) is None
    assert clue_restriction("clue:2", constraint({"VA"}), COUNTRIES) is None  # no polygon
    assert clue_restriction("clue:3", None, COUNTRIES) is None


@pytest.mark.parametrize("kind, strength, status, keep", [
    ("location_match", "strong", "active", "inside"),
    ("area_ruled_out", "strong", "active", "outside"),
    ("location_match", "moderate", "active", None),
    ("area_ruled_out", "weak", "active", None),
    ("supporting_region", "strong", "active", None),
    ("location_match", "strong", "dismissed", None),
])
def test_only_strong_active_matches_and_ruled_out_areas_restrict(kind, strength, status, keep):
    r = evidence_restriction("evidence:1", evidence(box(23, 37, 24, 38), kind, strength, status))
    assert (r.keep if r else None) == keep


# --- the area -----------------------------------------------------------------------

def test_nothing_confirmed_gives_no_area():
    area = confirmed_area([])
    assert area.geometry is None and not area.is_empty


def test_clue_and_match_overlap_to_the_match():
    match = circle(*ATHENS, 1.0)
    area = confirmed_area([clue_restriction("clue:1", constraint({"GR"}), COUNTRIES),
                           Restriction("evidence:1", "inside", match)])
    # Same shape; the intersection may start its outline at another corner.
    assert area.geometry.symmetric_difference(match).area < 1e-12
    assert area.used == ("clue:1", "evidence:1")


def test_ruled_out_area_is_cut_away():
    area = confirmed_area([clue_restriction("clue:1", constraint({"GR"}), COUNTRIES),
                           Restriction("evidence:1", "outside", box(20, 35, 23, 41))])
    assert area.geometry.equals(box(23, 35, 26, 41))


def test_conflict_between_a_clue_and_a_match():
    restrictions = [clue_restriction("clue:1", constraint({"TR"}), COUNTRIES),
                    Restriction("evidence:1", "inside", circle(*ATHENS, 1.0))]
    assert confirmed_area(restrictions).is_empty
    assert conflicts(restrictions) == [("clue:1", "evidence:1")]


def test_conflict_between_a_match_and_a_ruled_out_area():
    restrictions = [Restriction("evidence:1", "inside", circle(*ATHENS, 1.0)),
                    Restriction("evidence:2", "outside", circle(*ATHENS, 5.0))]
    assert confirmed_area(restrictions).is_empty
    assert conflicts(restrictions) == [("evidence:1", "evidence:2")]


def test_touching_in_one_point_counts_as_empty():
    restrictions = [Restriction("a", "inside", box(0, 0, 1, 1)),
                    Restriction("b", "inside", box(1, 1, 2, 2))]
    assert confirmed_area(restrictions).is_empty


def test_no_conflict_when_everything_fits():
    restrictions = [clue_restriction("clue:1", constraint({"GR", "TR"}), COUNTRIES),
                    Restriction("evidence:1", "inside", circle(*ATHENS, 1.0))]
    assert conflicts(restrictions) == []


# --- measures -----------------------------------------------------------------------

def test_largest_distance_of_a_circle_is_its_diameter():
    assert largest_distance_km(circle(*ATHENS, 10.0)) == pytest.approx(20.0, rel=0.01)


def test_largest_distance_across_the_antimeridian():
    assert largest_distance_km(circle(-17.0, 179.99, 10.0)) == pytest.approx(20.0, rel=0.01)


def test_countries_in_ignores_touching_borders():
    assert countries_in(circle(*ATHENS, 1.0), COUNTRIES) == {"GR"}
    assert countries_in(box(25, 39, 27, 40), COUNTRIES) == {"GR", "TR"}
    assert countries_in(box(24, 39, 26, 40), COUNTRIES) == {"GR"}  # touches TR at lon 26


def test_area_of_a_circle():
    import math
    assert area_km2(circle(*ATHENS, 10.0)) == pytest.approx(math.pi * 100, rel=0.01)


def test_area_of_one_degree_at_the_equator():
    # 1° x 1° at the equator is about 111.2 km x 111.2 km.
    assert area_km2(box(0, 0, 1, 1)) == pytest.approx(111.19 ** 2, rel=0.001)
