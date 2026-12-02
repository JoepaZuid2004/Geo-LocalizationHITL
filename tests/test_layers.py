"""Tests for sdss/layers.py, with a small synthetic cell -> country table."""

import pytest

from lookups.clues import CountryConstraint
from lookups.places import Place
from sdss import parameters as p
from sdss.grid import CellCountries, all_cells, cell_of, neighbours
from sdss.layers import clue_layer, globe_layer, plonk_layer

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
NEIGHBOURS = {"NL": frozenset({"DE", "BE"}), "DE": frozenset({"NL", "FR"})}


class FakeGazetteer:
    """Knows one place: Amsterdam."""

    def find(self, name, country):
        if name == "Amsterdam" and country == "NL":
            return Place(2759794, "Amsterdam", "NL", 52.37403, 4.88969, 741636)
        return None


def test_test_cells_are_distinct():
    assert len({AMSTERDAM, MAASTRICHT, BERLIN, PARIS, SEA, BORDER}) == 6


# PLONK

def test_plonk_peak_cell_is_1_and_neighbours_get_the_neighbour_weight():
    layer = plonk_layer([52.3676] * 10, [4.9041] * 10, CELLS)
    assert layer.values[AMSTERDAM] == 1.0
    assert layer.values[neighbours(AMSTERDAM)[0]] == p.PLONK_NEIGHBOUR_WEIGHT
    assert layer.values[PARIS] == p.PLONK_MIN_VALUE
    assert layer.details == {"n_samples": 10, "peak_cell": AMSTERDAM,
                             "minimum": p.PLONK_MIN_VALUE}


def test_plonk_covers_every_cell_within_bounds():
    layer = plonk_layer([52.37, 48.86], [4.90, 2.35], CELLS)
    assert set(layer.values) == set(CELLS)
    assert all(p.PLONK_MIN_VALUE <= v <= 1.0 for v in layer.values.values())


def test_plonk_minimum_can_be_overridden_for_tuning():
    layer = plonk_layer([52.37], [4.90], CELLS, minimum=0.2)
    assert layer.values[PARIS] == 0.2
    assert layer.details["minimum"] == 0.2


def test_plonk_more_samples_means_higher_value():
    layer = plonk_layer([52.37, 52.37, 52.37, 48.86], [4.90, 4.90, 4.90, 2.35], CELLS)
    assert layer.values[AMSTERDAM] == 1.0
    assert layer.values[PARIS] == pytest.approx(1 / 3)


@pytest.mark.parametrize("lats, lons", [([], []), ([52.0], [4.0, 5.0])])
def test_plonk_refuses_empty_or_unequal_lists(lats, lons):
    with pytest.raises(ValueError):
        plonk_layer(lats, lons, CELLS)


# GLOBE

def globe(country, city):
    return globe_layer(country, city, CELLS, TABLE, NEIGHBOURS, FakeGazetteer())


def test_globe_city_country_neighbour_and_rest():
    layer = globe("NL", "Amsterdam")
    assert layer.values[AMSTERDAM] == 1.0
    assert layer.values[MAASTRICHT] == p.GLOBE_COUNTRY_VALUE
    assert layer.values[BERLIN] == p.GLOBE_NEIGHBOUR_VALUE
    assert layer.values[PARIS] == p.GLOBE_MIN_VALUE
    assert layer.values[SEA] == p.GLOBE_MIN_VALUE
    assert layer.details["city_match"]["geonameid"] == 2759794
    assert layer.details["neighbours"] == ["BE", "DE"]


def test_globe_border_cell_counts_as_predicted_country():
    assert globe("NL", "Amsterdam").values[BORDER] == p.GLOBE_COUNTRY_VALUE


def test_globe_city_not_found_uses_country_only():
    layer = globe("NL", "Toronto")
    assert layer.values[AMSTERDAM] == p.GLOBE_COUNTRY_VALUE
    assert layer.details["city_match"] is None


def test_globe_without_city_uses_country_only():
    assert globe("NL", None).values[AMSTERDAM] == p.GLOBE_COUNTRY_VALUE


def test_globe_minimum_can_be_overridden_for_tuning():
    layer = globe_layer("NL", "Amsterdam", CELLS, TABLE, NEIGHBOURS, FakeGazetteer(), minimum=0.2)
    assert layer.values[PARIS] == 0.2


def test_ai_minimum_is_far_below_clue_minimum():
    # With ~40,000 cells, an AI minimum near the clue minimum makes every region the
    # whole world (pilot, 2 Dec 2026).
    assert p.PLONK_MIN_VALUE < p.MIN_VALUE / 10
    assert p.GLOBE_MIN_VALUE < p.MIN_VALUE / 10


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
