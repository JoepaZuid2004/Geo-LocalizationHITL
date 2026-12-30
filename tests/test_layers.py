"""Tests for sdss/layers.py, with a small synthetic cell -> country table."""

import math

import numpy as np
import pytest
from shapely.geometry import box

from lookups.clues import CountryConstraint
from lookups.places import Place
from sdss import parameters as p
from sdss.countries import CountryShapes
from sdss.grid import CellCountries, all_cells, cell_centre, cell_of, distance_km, neighbours
from sdss.layers import (Layer, clue_layer, globe_layer, land_layer, plonk_layer,
                         top_cell)
from sdss.shapes import distances_to_shape_km

CELLS = all_cells()
AMSTERDAM = cell_of(52.3676, 4.9041)
MAASTRICHT = cell_of(50.8514, 5.6910)
BERLIN = cell_of(52.5200, 13.4050)
PARIS = cell_of(48.8566, 2.3522)
SEA = cell_of(0.0, -30.0)
BORDER = cell_of(51.8, 6.1)  # pretend this cell lies on the Dutch-German border

TABLE = CellCountries(
    cells={AMSTERDAM: frozenset({"NL"}), MAASTRICHT: frozenset({"NL"}),
           BERLIN: frozenset({"DE"}), PARIS: frozenset({"FR"}),
           BORDER: frozenset({"NL", "DE"})},
    sha256="test",
)


class FakeGazetteer:
    """Knows one place: Amsterdam."""

    def find(self, name, country):
        if name == "Amsterdam" and country == "NL":
            return Place(2759794, "Amsterdam", "NL", 52.37403, 4.88969, 741636)
        return None


def test_test_cells_are_distinct():
    assert len({AMSTERDAM, MAASTRICHT, BERLIN, PARIS, SEA, BORDER}) == 6


# PLONK

def centre(cell):
    """(lat, lon) of a cell centre: samples placed there make expected values exact."""
    lon, lat = cell_centre(cell)
    return lat, lon


def test_plonk_peak_is_1_and_values_follow_the_gaussian_kernel():
    lat, lon = centre(AMSTERDAM)
    layer = plonk_layer([lat] * 10, [lon] * 10, CELLS)
    assert layer.values[AMSTERDAM] == 1.0
    neighbour = neighbours(AMSTERDAM)[0]
    n_lat, n_lon = centre(neighbour)
    d = distance_km(lat, lon, n_lat, n_lon)
    expected = math.exp(-0.5 * (d / p.PLONK_BANDWIDTH_KM) ** 2)
    assert layer.values[neighbour] == pytest.approx(expected, rel=1e-6)
    assert layer.values[SEA] == p.PLONK_MIN_VALUE  # ~6,400 km away: far below the floor
    assert layer.details == {"n_samples": 10, "peak_cell": AMSTERDAM,
                             "minimum": p.PLONK_MIN_VALUE,
                             "bandwidth_km": p.PLONK_BANDWIDTH_KM}


def test_plonk_wider_bandwidth_spreads_further():
    lat, lon = centre(AMSTERDAM)
    narrow = plonk_layer([lat], [lon], CELLS, bandwidth_km=50)
    wide = plonk_layer([lat], [lon], CELLS, bandwidth_km=300)
    assert wide.values[BERLIN] > narrow.values[BERLIN]
    assert wide.details["bandwidth_km"] == 300


def test_plonk_covers_every_cell_within_bounds():
    layer = plonk_layer([52.37, 48.86], [4.90, 2.35], CELLS)
    assert set(layer.values) == set(CELLS)
    assert all(p.PLONK_MIN_VALUE <= v <= 1.0 for v in layer.values.values())


def test_plonk_minimum_can_be_overridden_for_tuning():
    layer = plonk_layer([52.37], [4.90], CELLS, minimum=0.2)
    assert layer.values[SEA] == 0.2
    assert layer.details["minimum"] == 0.2


def test_plonk_more_samples_means_higher_value():
    (a_lat, a_lon), (p_lat, p_lon) = centre(AMSTERDAM), centre(PARIS)
    layer = plonk_layer([a_lat] * 3 + [p_lat], [a_lon] * 3 + [p_lon], CELLS, bandwidth_km=100)
    assert layer.values[AMSTERDAM] == 1.0
    # The clusters lie ~430 km apart: with this bandwidth they barely add to each other.
    assert layer.values[PARIS] == pytest.approx(1 / 3, abs=1e-3)


@pytest.mark.parametrize("lats, lons", [([], []), ([52.0], [4.0, 5.0])])
def test_plonk_refuses_empty_or_unequal_lists(lats, lons):
    with pytest.raises(ValueError):
        plonk_layer(lats, lons, CELLS)


# GLOBE

# A rough "Netherlands" polygon for the distance decay.
SHAPES = CountryShapes([("NL", box(3.4, 50.75, 7.2, 53.5))])
ROME = cell_of(41.9028, 12.4964)


def globe(country, city, **kw):
    return globe_layer(country, city, CELLS, TABLE, SHAPES, FakeGazetteer(), **kw)


def test_globe_city_country_and_decay_outside():
    layer = globe("NL", "Amsterdam")
    assert layer.values[AMSTERDAM] == 1.0
    assert layer.values[MAASTRICHT] == p.GLOBE_COUNTRY_VALUE
    assert layer.values[SEA] == p.GLOBE_MIN_VALUE  # thousands of km away
    assert layer.details["city_match"]["geonameid"] == 2759794
    assert layer.details["decay_km"] == p.GLOBE_DECAY_KM


def test_globe_value_falls_with_distance_to_the_country():
    layer = globe("NL", "Amsterdam")
    # Berlin (~350 km), Paris (~300 km) and Rome (~1,200 km) from the box.
    assert p.GLOBE_COUNTRY_VALUE > layer.values[PARIS] > layer.values[ROME] > p.GLOBE_MIN_VALUE
    assert p.GLOBE_COUNTRY_VALUE > layer.values[BERLIN] > layer.values[ROME]


def test_globe_decay_follows_the_formula():
    layer = globe("NL", "Amsterdam")
    lat, lon = centre(ROME)
    d = distances_to_shape_km(np.array([lat]), np.array([lon]), SHAPES.geometry_of("NL"))[0]
    assert layer.values[ROME] == pytest.approx(
        p.GLOBE_COUNTRY_VALUE * math.exp(-d / p.GLOBE_DECAY_KM), rel=1e-9)


def test_globe_decay_can_be_changed_for_tuning():
    assert globe("NL", "Amsterdam", decay_km=1.0).values[PARIS] == p.GLOBE_MIN_VALUE


def test_globe_country_without_polygon_gets_no_decay():
    layer = globe("DE", None)  # no "DE" polygon in SHAPES
    assert layer.values[BERLIN] == p.GLOBE_COUNTRY_VALUE  # from the cell table
    assert layer.values[PARIS] == p.GLOBE_MIN_VALUE
    assert layer.details["country_polygon"] is False


def test_globe_border_cell_counts_as_predicted_country():
    assert globe("NL", "Amsterdam").values[BORDER] == p.GLOBE_COUNTRY_VALUE


def test_globe_city_not_found_uses_country_only():
    layer = globe("NL", "Toronto")
    assert layer.values[AMSTERDAM] == p.GLOBE_COUNTRY_VALUE
    assert layer.details["city_match"] is None


def test_globe_without_city_uses_country_only():
    assert globe("NL", None).values[AMSTERDAM] == p.GLOBE_COUNTRY_VALUE


def test_globe_minimum_can_be_overridden_for_tuning():
    layer = globe("NL", "Amsterdam", minimum=0.2)
    assert layer.values[ROME] == 0.2


def test_ai_minimum_is_far_below_clue_minimum():
    # With ~40,000 cells, an AI minimum near the clue minimum makes every region the
    # whole world (pilot, 2 Dec 2026).
    assert p.PLONK_MIN_VALUE <= p.MIN_VALUE / 10
    assert p.GLOBE_MIN_VALUE <= p.MIN_VALUE / 10


def test_globe_without_country_gives_no_layer():
    assert globe(None, "Amsterdam") is None


# Clues

def constraint(compatible, weak=()):
    return CountryConstraint(clue_type="script", value="TEST", compatible=frozenset(compatible),
                             weak=frozenset(weak), identifying=True, source="test")


def test_clue_compatible_weak_and_rest():
    layer = clue_layer("clue:1", constraint({"NL"}, weak={"FR"}), CELLS, TABLE)
    assert layer.values[AMSTERDAM] == 1.0
    assert layer.values[PARIS] == p.WEAK_VALUE
    assert layer.values[BERLIN] == p.MIN_VALUE
    assert layer.values[SEA] == p.MIN_VALUE
    assert layer.name == "clue:1"
    assert layer.details["compatible"] == ["NL"]


def test_clue_border_cell_is_compatible_if_one_country_fits():
    assert clue_layer("clue:1", constraint({"DE"}), CELLS, TABLE).values[BORDER] == 1.0


def test_clue_without_lookup_match_gives_no_layer():
    assert clue_layer("clue:1", None, CELLS, TABLE) is None


# --- land -----------------------------------------------------------------------------

def test_sea_is_less_likely_but_never_impossible():
    country, island, sea = "831f8dfffffffff", "831f8cfffffffff", "831f8bfffffffff"
    land = land_layer([country, island, sea], CellCountries({country: frozenset({"DE"})}, ""),
                      {island: Place(1, "Islandtown", "PF", 0.0, 0.0, 600)})
    assert land.values == {country: 1.0, island: 1.0, sea: p.SEA_VALUE}
    assert 0 < p.SEA_VALUE < 1


def test_the_top_cell_lies_on_land_unless_the_sea_is_far_ahead():
    land = Layer("land", {"a": 1.0, "b": 1.0, "sea": 0.05})
    assert top_cell(Layer("plonk", {"sea": 1.0, "b": 0.6, "a": 0.6}), land) == "a"
    assert top_cell(Layer("plonk", {"sea": 1.0, "b": 0.01, "a": 0.01}), land) == "sea"
