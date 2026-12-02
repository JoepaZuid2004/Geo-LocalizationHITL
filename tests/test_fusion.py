"""Tests for sdss/fusion.py, on tiny made-up grids (fusion does not care what a cell is)."""

import math

import pytest

from sdss.fusion import compute_levels, fuse, normalised_entropy, shared_weights, values_at
from sdss.layers import Layer

CELLS = ["a", "b", "c"]
PLONK = Layer("plonk", {"a": 1.0, "b": 0.5, "c": 0.05})
GLOBE = Layer("globe", {"a": 0.5, "b": 1.0, "c": 0.05})


def test_worked_example_from_the_explanation():
    # Multiply per cell: a 0.5, b 0.5, c 0.0025; rescale by their sum 1.0025.
    p = fuse([PLONK, GLOBE], CELLS).probabilities
    assert p["a"] == pytest.approx(0.5 / 1.0025)
    assert p["b"] == pytest.approx(0.5 / 1.0025)
    assert p["c"] == pytest.approx(0.0025 / 1.0025)


def test_probabilities_add_up_to_1():
    assert math.fsum(fuse([PLONK, GLOBE], CELLS).probabilities.values()) == pytest.approx(1.0)


def test_only_ratios_within_a_layer_matter():
    halved = Layer("plonk", {cell: v / 2 for cell, v in PLONK.values.items()})
    assert fuse([halved, GLOBE], CELLS).probabilities == \
        pytest.approx(fuse([PLONK, GLOBE], CELLS).probabilities)


def test_weight_2_is_like_using_a_layer_twice():
    twice = fuse([PLONK, Layer("plonk2", PLONK.values), GLOBE], CELLS).probabilities
    weighted = fuse([PLONK, GLOBE], CELLS, weights={"plonk": 2.0}).probabilities
    assert weighted == pytest.approx(twice)


def test_weight_0_switches_a_layer_off():
    alone = fuse([GLOBE], CELLS).probabilities
    assert fuse([PLONK, GLOBE], CELLS, weights={"plonk": 0.0}).probabilities == pytest.approx(alone)


def test_unspecified_weights_are_1():
    assert fuse([PLONK, GLOBE], CELLS).weights == {"plonk": 1.0, "globe": 1.0}


def test_no_layers_gives_a_flat_surface():
    surface = fuse([], CELLS)
    assert surface.probabilities == pytest.approx({"a": 1 / 3, "b": 1 / 3, "c": 1 / 3})
    assert surface.entropy == pytest.approx(1.0)


def test_layer_must_cover_the_grid():
    with pytest.raises(ValueError, match="cover"):
        fuse([Layer("x", {"a": 1.0, "b": 1.0})], CELLS)


@pytest.mark.parametrize("bad", [0.0, -0.1, 1.5])
def test_layer_values_must_be_in_0_1(bad):
    with pytest.raises(ValueError, match="outside"):
        fuse([Layer("x", {"a": 1.0, "b": bad, "c": 1.0})], CELLS)


def test_entropy_low_when_peaked_high_when_flat():
    assert normalised_entropy({"a": 0.98, "b": 0.01, "c": 0.01}) < 0.2
    assert normalised_entropy({"a": 0.34, "b": 0.33, "c": 0.33}) > 0.99


def test_levels_are_probability_of_more_likely_cells():
    levels = compute_levels({"a": 0.5, "b": 0.3, "c": 0.2})
    assert levels == pytest.approx({"a": 0.0, "b": 0.5, "c": 0.8})


def test_tied_cells_get_the_same_level():
    levels = compute_levels({"a": 0.4, "b": 0.3, "c": 0.3})
    assert levels["b"] == levels["c"] == pytest.approx(0.4)


def test_regions():
    surface = fuse([Layer("x", {"a": 1.0, "b": 0.6, "c": 0.4})], CELLS)  # p = 0.5, 0.3, 0.2
    assert surface.region(0.5) == {"a"}
    assert surface.region(0.8) == {"a", "b"}
    assert surface.region(0.9) == {"a", "b", "c"}


def test_region_keeps_tied_cells_together():
    # p = 0.4, 0.3, 0.3: reaching 50% needs b or c; taking only one would be arbitrary.
    surface = fuse([Layer("x", {"a": 0.4, "b": 0.3, "c": 0.3})], CELLS)
    assert surface.region(0.5) == {"a", "b", "c"}


def test_shared_weights_per_object():
    assert shared_weights({"clue:1": "a", "clue:2": "a", "clue:3": "b"}) == \
        {"clue:1": 0.5, "clue:2": 0.5, "clue:3": 1.0}


def test_values_at_a_cell():
    assert values_at([PLONK, GLOBE], "b") == {"plonk": 0.5, "globe": 1.0}
