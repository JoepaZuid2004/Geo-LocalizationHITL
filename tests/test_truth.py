"""Tests for cases/truth.py."""

import pytest

from cases.truth import Truth, distance_to_km, find_truth, truth_settings
from sdss.shapes import circle


def test_found_in_the_first_file_that_has_it_with_either_column_names(tmp_path):
    pool = tmp_path / "pool.csv"
    pool.write_text("id,lat,lon,truth_country\n111,37.98,23.73,GR\n", encoding="utf-8")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("id,file,latitude,longitude\n222,222.jpg,50.45,30.52\n", encoding="utf-8")
    files = [pool, manifest, tmp_path / "missing.csv"]
    assert find_truth("111", files) == Truth("111", 37.98, 23.73)
    assert find_truth("222", files) == Truth("222", 50.45, 30.52)
    assert find_truth("333", files) is None


def test_distance_is_zero_inside_and_positive_outside():
    area = circle(37.98, 23.73, 10)
    assert distance_to_km(Truth("x", 37.98, 23.73), area) == 0
    assert distance_to_km(Truth("x", 38.98, 23.73), area) == pytest.approx(101, abs=2)


def test_settings_default_to_off(tmp_path):
    config = tmp_path / "config.local.toml"
    config.write_text('case_dir = "C:/cases"\n', encoding="utf-8")
    assert truth_settings(config) == (False, [])
    config.write_text('show_truth = true\ntruth_files = ["C:/t.csv"]\n', encoding="utf-8")
    show, files = truth_settings(config)
    assert show and files[0].name == "t.csv"
