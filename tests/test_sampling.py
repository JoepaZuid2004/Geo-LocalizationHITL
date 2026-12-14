"""Tests for eval/sampling.py, on synthetic images (no OSV-5M data needed)."""

import pytest
from shapely.geometry import box

from eval.sampling import (Image, Spacing, draw_pool, draw_validation, load_continents,
                           locate, screening_order)
from sdss.countries import CountryShapes

# About 0.009 degrees of latitude is 1 km.
KM = 0.009


def image(id_, lat, lon, country="AA", continent="EU"):
    return Image(id_, lat, lon, country, country, "polygon", 0.0, continent)


def spread(country, n, continent="EU", lon=0.0):
    """n images of one country, 5 km apart along a meridian."""
    return [image(f"{country}{i:03d}", i * 5 * KM, lon, country, continent) for i in range(n)]


# --- locate -------------------------------------------------------------------------

SHAPES = CountryShapes([("AA", box(0, 0, 1, 1)), ("BB", box(1, 0, 2, 1))])
CONTINENTS = {"AA": "EU", "BB": "AN"}


def row(id_, lat, lon, country):
    return {"id": id_, "latitude": str(lat), "longitude": str(lon), "country": country}


def test_locate_takes_the_country_from_the_polygon_not_the_label():
    images, _ = locate([row("1", 0.5, 0.5, "XX")], SHAPES, CONTINENTS | {"XX": "EU"})
    assert images[0].truth_country == "AA"
    assert images[0].osv_country == "XX"
    assert images[0].truth_source == "polygon"


def test_locate_falls_back_to_the_label_far_at_sea():
    images, _ = locate([row("1", 0.5, -5.0, "AA")], SHAPES, CONTINENTS)
    assert images[0].truth_source == "osv_label"


def test_locate_drops_antarctica_and_images_without_any_country():
    rows = [row("1", 0.5, 1.5, "BB"), row("2", 0.5, -5.0, "")]
    images, dropped = locate(rows, SHAPES, CONTINENTS)
    assert images == []
    assert dropped == {"continent AN": 1, "no country": 1}


def test_continents_come_from_geonames():
    continents = load_continents()
    assert continents["NL"] == "EU"
    assert continents["BR"] == "SA"
    assert continents["AU"] == "OC"


# --- spacing and pool ---------------------------------------------------------------

def test_spacing_rejects_a_point_within_1_km():
    spacing = Spacing(min_km=1.0)
    spacing.add(52.0, 5.0)
    assert not spacing.is_free(52.0 + 0.5 * KM, 5.0)
    assert spacing.is_free(52.0 + 2 * KM, 5.0)


def test_pool_takes_at_most_per_country():
    pool, _ = draw_pool(spread("AA", 50) + spread("BB", 10, lon=10.0), blocked=[])
    countries = [image.truth_country for image in pool]
    assert countries.count("AA") == 30
    assert countries.count("BB") == 10


def test_pool_keeps_images_1_km_apart_and_counts_the_skipped():
    twins = [image("a", 10.0, 10.0), image("b", 10.0 + 0.3 * KM, 10.0)]
    pool, too_close = draw_pool(twins, blocked=[])
    assert len(pool) == 1 and too_close == 1


def test_pool_keeps_distance_from_the_pilot_images():
    pool, too_close = draw_pool([image("a", 10.0, 10.0)], blocked=[(10.0, 10.0 + 0.001)])
    assert pool == [] and too_close == 1


def test_pool_does_not_depend_on_input_order():
    images = spread("AA", 50) + spread("BB", 40, lon=10.0)
    first, _ = draw_pool(images, blocked=[])
    second, _ = draw_pool(list(reversed(images)), blocked=[])
    assert [i.id for i in first] == [i.id for i in second]


# --- validation and screening order -------------------------------------------------

def test_validation_is_a_fixed_random_subset():
    pool = spread("AA", 30) + spread("BB", 30, lon=10.0) + spread("CC", 30, lon=20.0) \
        + spread("DD", 30, lon=30.0)
    validation = draw_validation(pool, n=100)
    assert len({i.id for i in validation}) == 100
    assert validation == draw_validation(list(reversed(pool)), n=100)


def test_validation_needs_a_large_enough_pool():
    with pytest.raises(ValueError):
        draw_validation(spread("AA", 10), n=100)


def test_screening_order_per_continent_is_independent_of_other_continents():
    europe = spread("AA", 20, "EU")
    asia = spread("BB", 20, "AS", lon=10.0)
    with_asia = screening_order(europe + asia)
    without_asia = screening_order(europe)
    assert with_asia["EU"] == without_asia["EU"]
    assert sorted(i.id for i in with_asia["AS"]) == sorted(i.id for i in asia)
