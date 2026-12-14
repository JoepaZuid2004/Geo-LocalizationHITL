"""Tests for sdss/countries.py, with two synthetic square 'countries'."""

from shapely.geometry import MultiPolygon, box

from sdss.countries import CountryShapes, split_overseas

# box(min_lon, min_lat, max_lon, max_lat). AA and BB share the border at lon 1.
SHAPES = CountryShapes([("BB", box(1, 0, 2, 1)), ("AA", box(0, 0, 1, 1))])


def test_point_inside_a_country():
    match = SHAPES.country_at(lat=0.5, lon=0.5)
    assert match.iso == "AA" and match.distance_km == 0


def test_point_on_a_shared_border_gets_the_first_iso_code():
    assert SHAPES.country_at(lat=0.5, lon=1.0).iso == "AA"


def test_point_just_offshore_gets_the_nearest_country():
    # 0.05 degrees east of BB's edge at the equator is about 5.6 km.
    match = SHAPES.country_at(lat=0.5, lon=2.05)
    assert match.iso == "BB"
    assert 5 < match.distance_km < 6


def test_point_far_at_sea_gets_no_country():
    assert SHAPES.country_at(lat=0.5, lon=3.0) is None  # ~111 km away


def test_max_km_can_be_widened():
    assert SHAPES.country_at(lat=0.5, lon=3.0, max_km=150).iso == "BB"


# --- overseas territories -----------------------------------------------------------

# A synthetic "France": a large mainland, an overseas island and a coastal island.
MAINLAND = box(0, 40, 10, 50)
OVERSEAS = box(-50, 3, -49, 4)
CORSICA = box(11, 42, 12, 43)
FRANCE = (["FR"], MultiPolygon([MAINLAND, OVERSEAS, CORSICA]), "France")
PLACES = [
    (45.0, 5.0, "FR"), (46.0, 6.0, "FR"),
    (3.5, -49.5, "GF"), (3.6, -49.4, "GF"), (3.7, -49.3, "FR"),  # one place coded FR
    (42.5, 11.5, "FR"),
]


def codes(parts):
    return [part.isos for part in parts]


def test_overseas_part_gets_the_code_of_its_places():
    parts = split_overseas([FRANCE], PLACES)
    assert codes(parts) == [("FR",), ("GF",), ("FR",)]
    assert all(part.parent == ("FR",) for part in parts)


def test_coastal_place_just_outside_a_simplified_island_still_counts():
    # Christmas Island: its only place lies ~2 km off the 1:50m polygon.
    parts = split_overseas([FRANCE], [(3.5, -48.98, "GF")])  # ~2 km east of the island
    assert codes(parts)[1] == ("GF",)


def test_place_on_a_neighbouring_coast_does_not_count_for_an_island():
    # A small Greek island without places, 5 km off a Turkish coast full of places.
    greece = (["GR"], MultiPolygon([box(20, 36, 25, 41), box(27.05, 37, 27.1, 37.05)]), "Greece")
    turkey = (["TR"], box(27.15, 36, 35, 42), "Turkey")
    places = [(37.02, 27.2, "TR"), (37.03, 27.3, "TR"), (38.0, 22.0, "GR")]
    parts = split_overseas([greece, turkey], places)
    assert codes(parts) == [("GR",), ("GR",), ("TR",)]


def test_a_code_with_its_own_polygon_never_takes_over_a_polygon():
    # An enclave of UZ inside KG whose places GeoNames codes KG stays UZ.
    uzbekistan = (["UZ"], MultiPolygon([box(60, 38, 70, 45), box(71, 40, 71.1, 40.1)]), "Uzbekistan")
    kyrgyzstan = (["KG"], box(72, 39, 80, 43), "Kyrgyzstan")
    parts = split_overseas([uzbekistan, kyrgyzstan], [(40.05, 71.05, "KG"), (40.06, 71.06, "KG")])
    assert codes(parts) == [("UZ",), ("UZ",), ("KG",)]


def test_a_whole_feature_can_be_a_territory():
    # Natural Earth's "Indian Ocean Territories" (AU): Christmas Island is its largest part.
    territories = (["AU"], MultiPolygon([box(105, -11, 106, -10), box(96, -12.5, 96.5, -12)]),
                   "Indian Ocean Ter.")
    australia = (["AU"], box(113, -39, 153, -11), "Australia")
    parts = split_overseas([territories, australia], [(-10.5, 105.5, "CX"), (-12.2, 96.3, "CC")])
    assert codes(parts) == [("CX",), ("CC",), ("AU",)]


def test_part_without_places_keeps_the_parent_codes():
    siachen = (["IN", "PK"], MultiPolygon([MAINLAND, OVERSEAS]), "Siachen")
    assert codes(split_overseas([siachen], [(45.0, 5.0, "IN")])) == [("IN", "PK"), ("IN", "PK")]


def test_single_polygon_is_one_part():
    parts = split_overseas([(["NL"], MAINLAND, "Netherlands")], [(45.0, 5.0, "NL")])
    assert codes(parts) == [("NL",)] and parts[0].geometry == MAINLAND


def test_majority_tie_goes_to_the_first_code():
    parts = split_overseas([FRANCE], [(3.5, -49.5, "GP"), (3.6, -49.4, "GF")])
    assert codes(parts)[1] == ("GF",)
