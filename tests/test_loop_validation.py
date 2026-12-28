"""Tests for eval/make_loop_validation.py: which images, in which order."""

from eval.make_loop_validation import (combined_order, existing_order, pilot_rows,
                                       unscreened_from_the_end)
from eval.screening import Item, Screening

ORDER = [{"continent": "EU", "rank": str(rank), "id": f"e{rank}"} for rank in range(1, 6)] + \
        [{"continent": "SA", "rank": "1", "id": "s1"}, {"continent": "OC", "rank": "1", "id": "o1"}]


def test_new_images_come_from_the_end_and_skip_screened_ones():
    new = unscreened_from_the_end(ORDER, screened={"e1", "e2", "e5"})
    assert new["EU"] == ["e4", "e3"]  # e5 was screened; the front (e1, e2) too


def test_south_america_and_oceania_get_no_new_images():
    new = unscreened_from_the_end(ORDER, screened=set())
    assert "SA" not in new and "OC" not in new


def test_existing_images_are_shuffled_with_a_fixed_seed_whatever_the_input_order():
    rows = [{"id": f"v{i}", "continent": "AF"} for i in range(10)]
    first = existing_order(rows)
    assert first == existing_order(list(reversed(rows)))
    assert sorted(first["AF"]) == sorted(r["id"] for r in rows)
    assert first["AF"] != sorted(first["AF"])  # really shuffled (seed 0)


def test_existing_images_come_before_new_ones_within_a_continent():
    rows = combined_order({"EU": ["v1"], "SA": ["v2"]}, {"EU": ["e4", "e3"]})
    assert [(r["continent"], r["rank"], r["id"]) for r in rows] == [
        ("EU", 1, "v1"), ("EU", 2, "e4"), ("EU", 3, "e3"), ("SA", 1, "v2")]


def test_pilot_images_get_their_continent_from_the_country():
    (row,) = pilot_rows([{"id": "p1", "latitude": "1", "longitude": "2", "country": "UY"}],
                        {"UY": "SA"})
    assert row["continent"] == "SA" and row["truth_country"] == "UY"


def test_screening_takes_its_quota_and_cap_from_the_arguments(tmp_path):
    order = [Item("EU", 1, "a"), Item("EU", 2, "b"), Item("EU", 3, "c")]
    screening = Screening(order, {"a": "NL", "b": "NL", "c": "DE"}, tmp_path / "log.csv",
                          "A1", quota=1, cap=1)
    assert screening.record("a", "a", 1.0) == "ACCEPT"
    assert screening.current() is None  # quota 1 reached
    other = Screening(order, {"a": "NL", "b": "NL", "c": "DE"}, tmp_path / "log2.csv",
                      "A1", quota=3, cap=1)
    other.record("a", "a", 1.0)
    assert other.record("b", "a", 1.0) == "COUNTRY_CAP"  # cap 1 for NL
