"""Tests for sdss/claim.py, on synthetic countries and regions."""

import pytest
from shapely.geometry import MultiPolygon, Point, box

from lookups.places import Place
from lookups.regions import Region
from sdss.claim import (claim_from_country, claim_from_place, claim_from_point,
                        claim_from_region, distance_to_claim_km)
from sdss.countries import CountryShapes
from sdss.grid import distance_km
from sdss.shapes import circle

# box(min_lon, min_lat, max_lon, max_lat)
COUNTRIES = CountryShapes([("UA", box(22, 44, 40, 52)), ("GF", box(-55, 2, -51, 6)),
                           ("FR", box(-5, 42, 8, 51))])
KYIV = Place(703448, "Kyiv", "UA", 50.4501, 30.5234, 2_797_553)


def test_circle_edge_lies_at_the_radius():
    shape = circle(50.0, 30.0, 20.0)
    for lon, lat in list(shape.exterior.coords)[:-1]:
        assert distance_km(50.0, 30.0, lat, lon) == pytest.approx(20.0, abs=1e-6)


def test_circle_across_the_antimeridian_is_cut_in_two():
    shape = circle(-17.0, 179.95, 20.0)  # Fiji
    assert isinstance(shape, MultiPolygon)
    min_lon, _, max_lon, _ = shape.bounds
    assert min_lon >= -180 and max_lon <= 180
    assert shape.contains(Point(179.95, -17.0)) and shape.contains(Point(-179.95, -17.0))


def test_point_claim():
    claim = claim_from_point(50.45, 30.52, COUNTRIES)
    assert (claim.kind, claim.country, claim.radius_km) == ("point", "UA", 20.0)
    assert claim.geometry.contains(Point(30.52, 50.45))


def test_point_at_sea_has_no_country():
    assert claim_from_point(0.0, -30.0, COUNTRIES).country is None


def test_place_claim_keeps_the_geonames_id():
    claim = claim_from_place(KYIV)
    assert claim.label == "Kyiv, UA" and claim.country == "UA"
    assert claim.source["geonameid"] == 703448


def test_region_takes_its_country_from_the_polygons():
    # Natural Earth codes Guyane as a French region; the polygons say GF.
    guyane = Region("FRA-2000", "Guyane", "French Guiana", "Overseas department", "FR",
                    "FR-GF", box(-54, 3, -52, 5))
    claim = claim_from_region(guyane, COUNTRIES)
    assert claim.country == "GF"
    assert claim.source["adm1_code"] == "FRA-2000"


def test_country_claim_by_code_and_by_name():
    assert claim_from_country("ua", COUNTRIES).geometry.equals(box(22, 44, 40, 52))
    assert claim_from_country("Ukraine", COUNTRIES).country == "UA"


def test_unknown_country_is_refused():
    with pytest.raises(ValueError):
        claim_from_country("Atlantis", COUNTRIES)


def test_distance_is_zero_when_touching():
    claim = claim_from_place(KYIV)
    assert distance_to_claim_km(claim, Point(30.5234, 50.4501)) == 0.0


def test_distance_from_outside_the_circle():
    claim = claim_from_place(KYIV)
    # A point 50 km north of Kyiv lies 30 km from the 20 km circle.
    north = Point(30.5234, 50.4501 + 50 / 111.2)
    assert distance_to_claim_km(claim, north) == pytest.approx(30.0, abs=0.5)


def test_distance_is_measured_across_the_antimeridian():
    claim = claim_from_point(-17.0, 179.9, COUNTRIES)  # ~10 km west of the meridian
    east = Point(-179.6, -17.0)  # ~53 km east of the claim point
    assert distance_to_claim_km(claim, east) == pytest.approx(53.2 - 20.0, abs=1.0)
