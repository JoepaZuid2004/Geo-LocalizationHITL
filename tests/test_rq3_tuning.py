"""Tests for eval/rq3_tuning.py: the fast regions equal the SDSS's, and the choice rule."""

import numpy as np
import pytest

from eval.rq3_tuning import choose, closest, folds, measure, miss, plonk_densities
from sdss.fusion import fuse
from sdss.grid import cell_centres, cell_of
from sdss.layers import Layer, plonk_layer

CELLS = sorted({cell_of(lat, lon) for lat in range(-60, 61, 12) for lon in range(-170, 171, 17)})


def test_the_fast_version_gives_the_same_regions_as_the_sdss():
    rng = np.random.default_rng(0)
    # Many cells at the minimum, as in real layers: equal cells must be in or out together.
    plonk = np.maximum(rng.random(len(CELLS)) ** 8, 0.05)
    globe = np.maximum(rng.random(len(CELLS)) ** 8, 0.05)
    land = np.where(rng.random(len(CELLS)) < 0.5, 1.0, 0.05)
    surface = fuse([Layer("land", dict(zip(CELLS, land.tolist()))),
                    Layer("plonk", dict(zip(CELLS, plonk.tolist()))),
                    Layer("globe", dict(zip(CELLS, globe.tolist())))], CELLS)
    areas = np.ones(len(CELLS))
    for truth, cell in enumerate(CELLS):
        found = measure(plonk, globe, land, areas, truth)
        for label, mass in (("50", 0.5), ("90", 0.9)):
            region = surface.region(mass)
            assert found[f"in{label}"] == (cell in region)
            assert found[f"area{label}"] == len(region)


def test_the_fast_plonk_layer_is_exactly_the_sdss_layer():
    rng = np.random.default_rng(0)
    lats, lons = list(rng.normal(10, 3, 250)), list(rng.normal(20, 3, 250))
    fast = plonk_densities(lats, lons, *cell_centres(CELLS), [100.0, 1000.0])
    for bandwidth, values in fast.items():
        layer = plonk_layer(lats, lons, CELLS, minimum=0.0, bandwidth_km=bandwidth)
        assert values.tolist() == [layer.values[c] for c in CELLS]


def summary(cover50, cover90, area90, error_km=1000.0):
    return {"cover50": cover50, "cover90": cover90, "area50": 1.0, "area90": area90,
            "error_km": error_km}


def test_calibration_comes_first_then_the_smallest_region():
    table = {("sharp",): summary(0.30, 0.70, 1), ("wide",): summary(0.50, 0.90, 50),
             ("good",): summary(0.55, 0.85, 20)}  # exactly 5 points off still counts
    assert choose(table) == ("good",)
    assert miss(table[("sharp",)]) == pytest.approx(0.2)


def test_the_distance_error_plays_no_part():
    table = {("a",): summary(0.5, 0.9, 10, error_km=9000), ("b",): summary(0.5, 0.9, 11, error_km=1)}
    assert choose(table) == ("a",)


def test_no_calibrated_combination_means_no_choice():
    table = {("a",): summary(0.5, 0.8, 1), ("b",): summary(0.44, 0.9, 9)}
    assert choose(table) is None
    assert closest(table) == ("b",)  # 6 points off instead of 10


def test_folds_hold_every_image_once():
    ids = [str(i) for i in range(23)]
    parts = folds(ids)
    assert sorted(i for part in parts for i in part) == sorted(ids)
    assert parts == folds(ids[::-1])
