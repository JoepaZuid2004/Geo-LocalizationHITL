"""Tests for the parts of the PLONK stream that run without a GPU, torch or PLONK."""

from pathlib import Path

import pytest

from streams.plonk import format_samples, read_hf_commit


def test_format_samples_splits_lat_and_lon():
    # PLONK gives [lat, lon]; Athens is lat 37.98, lon 23.73.
    result = format_samples([[37.98, 23.73], [-33.87, 151.21]])
    assert result["lat"] == [37.98, -33.87]
    assert result["lon"] == [23.73, 151.21]


def test_format_samples_rounds_to_four_decimals():
    result = format_samples([[52.123456789, 6.987654321]])
    assert result == {"lat": [52.1235], "lon": [6.9877]}


def test_format_samples_accepts_the_edges():
    result = format_samples([[90.0, 180.0], [-90.0, -180.0]])
    assert result["lat"] == [90.0, -90.0]


def test_format_samples_rejects_swapped_order():
    # Sydney given as [lon, lat]: 151 is not a valid latitude.
    with pytest.raises(ValueError, match="out of range"):
        format_samples([[151.21, -33.87]])


def test_format_samples_rejects_nan():
    with pytest.raises(ValueError, match="NaN"):
        format_samples([[float("nan"), 10.0]])


def test_read_hf_commit_from_cache_layout(tmp_path: Path):
    ref = tmp_path / "models--nicolas-dufour--PLONK_YFCC" / "refs" / "main"
    ref.parent.mkdir(parents=True)
    ref.write_text("4f358d09938a89ed239a847777729e95c5d187bc\n")
    assert read_hf_commit("nicolas-dufour/PLONK_YFCC", tmp_path) == (
        "4f358d09938a89ed239a847777729e95c5d187bc")


def test_read_hf_commit_missing_is_none(tmp_path: Path):
    assert read_hf_commit("nicolas-dufour/PLONK_YFCC", tmp_path) is None
