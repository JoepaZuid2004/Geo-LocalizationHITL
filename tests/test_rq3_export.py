"""Tests for eval/rq3_export.py on small, made-up surfaces."""

import csv

import pytest

from eval.rq3_export import (fused_point, mean_in_cell, point_measures, r_value,
                             refuse_test_images, surface_measures, top_cells, truth_rank)
from sdss.fusion import fuse
from sdss.grid import cell_centre, cell_of, cells_area_km2, distance_km
from sdss.layers import Layer

PARIS, LYON, TOKYO = cell_of(48.86, 2.35), cell_of(45.76, 4.84), cell_of(35.68, 139.69)
CELLS = sorted([PARIS, LYON, TOKYO])


def layer(name, paris, lyon, tokyo, city=None):
    return Layer(name, {PARIS: paris, LYON: lyon, TOKYO: tokyo}, {"city_match": city})


PARIS_CITY = {"lat": 48.85341, "lon": 2.3488, "cell": PARIS}


def test_the_fused_point_is_globes_city_when_it_lies_in_the_top_cell():
    globe = layer("globe", 1.0, 0.5, 0.001, PARIS_CITY)
    surface = fuse([layer("plonk", 1.0, 0.2, 0.1), globe], CELLS)
    assert fused_point(surface, [48.9], [2.3], globe) == ((2.3488, 48.85341), False)


def test_else_the_mean_of_the_samples_in_the_top_cell_else_its_centre():
    globe = layer("globe", 1.0, 0.5, 0.001, PARIS_CITY)
    surface = fuse([layer("plonk", 0.001, 1.0, 0.1), globe], CELLS)  # Lyon on top
    (lon, lat), tie = fused_point(surface, [45.7, 45.8, 48.86], [4.8, 4.9, 2.35], globe)
    assert (lon, lat, tie) == (pytest.approx(4.85), pytest.approx(45.75), False)
    assert fused_point(surface, [48.86], [2.35], globe)[0] == cell_centre(LYON)


def test_a_tie_goes_to_globe():
    globe = layer("globe", 0.001, 0.001, 1.0, {"lat": 35.6895, "lon": 139.69171, "cell": TOKYO})
    surface = fuse([layer("plonk", 1.0, 0.1, 0.001), globe], CELLS)
    assert set(top_cells(surface)) == {PARIS, TOKYO}
    assert fused_point(surface, [48.86], [2.35], globe) == ((139.69171, 35.6895), True)


def test_without_globe_the_point_follows_plonk():
    surface = fuse([layer("plonk", 1.0, 0.1, 0.001)], CELLS)
    assert fused_point(surface, [48.86], [2.35], None) == ((pytest.approx(2.35), 48.86), False)


def test_the_mean_across_the_180_degree_meridian_stays_there():
    lats, lons = [-17.0, -17.0], [179.99, -179.99]
    assert cell_of(-17.0, 179.99) == cell_of(-17.0, -179.99)
    lon, lat = mean_in_cell(lats, lons, cell_of(-17.0, 179.99))
    assert distance_km(lat, lon, -17.0, 180.0) < 0.01


def test_equal_cells_share_their_mean_rank():
    surface = fuse([layer("globe", 1.0, 0.5, 0.5)], CELLS)
    assert [truth_rank(surface, c) for c in (PARIS, LYON, TOKYO)] == [1, 2.5, 2.5]


def test_point_measures():
    paris = (2.3488, 48.85341)
    row = point_measures("x", (4.84671, 45.74846), "FR", paris, "FR")  # Paris-Lyon ~392 km
    assert row["x_error_km"] == pytest.approx(392, abs=2)
    assert [row[f"x_within_{km}"] for km in (1, 25, 200, 750, 2500)] == [False] * 3 + [True] * 2
    assert row["x_country_correct"] is True
    assert point_measures("x", (0.0, 0.0), None, paris, "FR")["x_country_correct"] is False
    assert set(point_measures("x", None, None, paris, "FR").values()) == {None}


def test_surface_measures():
    surface = fuse([layer("x", 1.0, 0.5, 0.1)], CELLS)  # shares 62.5%, 31%, 6%
    row = surface_measures("x", surface, LYON)
    assert (row["x_in50"], row["x_in90"], row["x_truth_rank"]) == (False, True, 2)
    assert row["x_area50_km2"] == round(cells_area_km2({PARIS}))
    assert set(surface_measures("x", None, LYON).values()) == {None}


def test_test_images_are_refused(tmp_path):
    log = tmp_path / "screening_log.csv"
    with log.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["id"], ["111"]])
    refuse_test_images([{"id": "222"}], log)
    with pytest.raises(SystemExit, match="test images"):
        refuse_test_images([{"id": "222"}, {"id": "111"}], log)


def test_values_as_r_reads_them():
    assert [r_value(v) for v in (True, False, None, 1.5)] == ["TRUE", "FALSE", "", "1.5"]
