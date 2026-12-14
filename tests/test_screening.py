"""Tests for eval/screening.py, on a small synthetic screening order."""

import csv

import pytest

from eval import screening as s
from eval.screening import Item, Screening


@pytest.fixture
def small_quota(monkeypatch):
    """Quota 2 and cap 1, so a few images are enough to test the rules."""
    monkeypatch.setattr(s, "QUOTA", 2)
    monkeypatch.setattr(s, "COUNTRY_CAP", 1)


ORDER = [Item("AF", 1, "a1"), Item("AF", 2, "a2"), Item("AF", 3, "a3"), Item("AF", 4, "a4"),
         Item("EU", 1, "e1"), Item("EU", 2, "e2")]
COUNTRIES = {"a1": "KE", "a2": "KE", "a3": "TZ", "a4": "UG", "e1": "NL", "e2": "DE"}


def new(tmp_path, annotator="A1"):
    return Screening(ORDER, COUNTRIES, tmp_path / "log.csv", annotator)


def test_starts_with_the_first_image_of_the_first_continent(tmp_path):
    assert new(tmp_path).current().id == "a1"


def test_country_cap_is_recorded_silently(tmp_path, small_quota):
    screening = new(tmp_path)
    assert screening.record("a1", "a", 3.0) == "ACCEPT"
    assert screening.record("a2", "a", 3.0) == "COUNTRY_CAP"  # KE already has 1
    assert screening.current().id == "a3"


def test_continent_stops_at_its_quota(tmp_path, small_quota):
    screening = new(tmp_path)
    screening.record("a1", "a", 1.0)
    screening.record("a2", "n", 1.0)
    screening.record("a3", "a", 1.0)
    assert screening.current().id == "e1"  # AF has 2 accepted: go on to EU


def test_continent_out_of_images_moves_on(tmp_path, small_quota):
    screening = new(tmp_path)
    for image_id in ["a1", "a2", "a3", "a4"]:
        screening.record(image_id, "n", 1.0)
    assert screening.current().id == "e1"
    assert screening.progress()["AF"] == {"screened": 4, "accepted": 0, "left": 0}


def test_correction_is_a_new_row_and_the_last_row_counts(tmp_path, small_quota):
    screening = new(tmp_path)
    screening.record("a1", "n", 1.0)
    screening.record("a1", "a", 1.0, correction=True)
    assert screening.recorded["a1"] == "ACCEPT"
    rows = list(csv.DictReader((tmp_path / "log.csv").open(encoding="utf-8")))
    assert [(r["decision"], r["correction"]) for r in rows] == [("NO_CLUE", "0"), ("ACCEPT", "1")]


def test_re_accepting_an_image_does_not_hit_its_own_cap(tmp_path, small_quota):
    screening = new(tmp_path)
    screening.record("a1", "a", 1.0)
    assert screening.record("a1", "a", 1.0, correction=True) == "ACCEPT"


def test_resume_from_the_log(tmp_path, small_quota):
    first = new(tmp_path)
    first.record("a1", "a", 1.0)
    first.record("a2", "a", 1.0)
    again = new(tmp_path)
    assert again.current().id == "a3"
    assert again.last_id == "a2"
    assert again.recorded == {"a1": "ACCEPT", "a2": "COUNTRY_CAP"}


def test_annotators_do_not_see_each_others_decisions(tmp_path):
    new(tmp_path, "A1").record("a1", "a", 1.0)
    assert new(tmp_path, "A2").current().id == "a1"


def test_done_when_every_continent_is_finished(tmp_path, small_quota):
    screening = new(tmp_path)
    for image_id in ["a1", "a3", "e1", "e2"]:
        screening.record(image_id, "a", 1.0)
    assert screening.current() is None
