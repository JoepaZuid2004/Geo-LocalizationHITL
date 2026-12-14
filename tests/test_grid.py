"""Tests for sdss/grid.py.

The cell -> countries tests read data/h3/cell_countries_res3.json, so run
`uv run python -m data.prepare_cell_countries` once before running them.
"""

import json

import h3
import pytest

from sdss.grid import (RESOLUTION, all_cells, cell_centre, cell_of, cell_polygon,
                       cells_outline, distance_km, load_cell_countries, neighbours)

AMSTERDAM = (52.3676, 4.9041)  # (lat, lon) for readability in these tests only
UTRECHT = (52.0907, 5.1214)


@pytest.fixture(scope="module")
def table():
    return load_cell_countries()


def test_all_cells_covers_the_world_once():
    cells = all_cells()
    assert len(cells) == h3.get_num_cells(RESOLUTION) == 41_162
    assert len(set(cells)) == len(cells)


def test_cell_of_gives_a_cell_at_the_grid_resolution():
    assert h3.get_resolution(cell_of(*AMSTERDAM)) == RESOLUTION


def test_cell_centre_is_lon_lat_and_near_the_point():
    lon, lat = cell_centre(cell_of(*AMSTERDAM))
    # A res-3 cell is ~110 km across, so its centre is at most ~70 km from any point in it.
    assert distance_km(lat, lon, *AMSTERDAM) < 100


def test_a_cell_has_six_neighbours():
    cell = cell_of(*AMSTERDAM)
    assert len(neighbours(cell)) == 6
    assert cell not in neighbours(cell)


def test_cell_polygon_is_a_closed_lon_lat_ring():
    ring = cell_polygon(cell_of(*AMSTERDAM))
    assert len(ring) == 7  # 6 corners + the first one again
    assert ring[0] == ring[-1]
    lon, lat = ring[0]
    assert 2 < lon < 8 and 50 < lat < 55  # (lon, lat), not (lat, lon)


def test_cell_polygon_on_the_antimeridian_stays_in_one_piece():
    lons = [lon for lon, _ in cell_polygon(cell_of(0.0, 179.99))]
    assert max(lons) - min(lons) < 5


def test_cells_outline():
    cells = {cell_of(*AMSTERDAM), *neighbours(cell_of(*AMSTERDAM))}
    assert cells_outline(cells)["type"] in ("Polygon", "MultiPolygon")
    assert cells_outline(set()) is None


def test_distance_amsterdam_utrecht():
    assert 33 < distance_km(*AMSTERDAM, *UTRECHT) < 37


def test_distance_across_the_antimeridian_is_short():
    # 0.2 degrees of longitude on the equator is ~22 km, not ~40,000 km.
    assert distance_km(0, 179.9, 0, -179.9) < 25


@pytest.mark.parametrize("lat, lon, iso", [
    (52.3676, 4.9041, "NL"),     # Amsterdam
    (49.6116, 6.1319, "LU"),     # Luxembourg: smaller than one cell
    (1.3521, 103.8198, "SG"),    # Singapore: smaller than one cell
    (55.7558, 37.6173, "RU"),    # Moscow
    (-18.1248, 178.4501, "FJ"),  # Suva, Fiji: near the antimeridian
    (61.2181, -149.9003, "US"),  # Anchorage
    (37.9838, 23.7275, "GR"),    # Athens
    (9.5624, 44.0770, "SO"),     # Hargeisa, Somaliland: no ISO code of its own
    (4.9224, -52.3135, "GF"),    # Cayenne: Natural Earth merges French Guiana into France
    (-10.4217, 105.6791, "CX"),  # Christmas Island: merged into Australia
    (78.2232, 15.6267, "SJ"),    # Longyearbyen, Svalbard: merged into Norway
    (48.8566, 2.3522, "FR"),     # Paris: the mainland keeps its code
])
def test_cell_contains_the_right_country(table, lat, lon, iso):
    assert iso in table.countries_of(cell_of(lat, lon))


def test_overseas_territory_no_longer_counts_as_its_parent(table):
    assert "FR" not in table.countries_of(cell_of(4.9224, -52.3135))  # Cayenne


def test_border_cell_has_both_countries(table):
    # Strasbourg lies on the Rhine, the French-German border.
    assert {"FR", "DE"} <= table.countries_of(cell_of(48.5734, 7.7521))


def test_open_sea_has_no_country(table):
    assert table.countries_of(cell_of(0.0, -30.0)) == frozenset()


def test_table_records_its_hash(table):
    assert len(table.sha256) == 64


def test_table_for_another_resolution_is_refused(tmp_path):
    path = tmp_path / "cells.json"
    path.write_text(json.dumps({"_meta": {"resolution": 4}, "cells": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="resolution 4"):
        load_cell_countries(path)
