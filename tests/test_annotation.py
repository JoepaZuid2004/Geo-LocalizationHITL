"""Tests for eval/annotation.py: value checks, append-only corrections, and the summary."""

import csv

import pytest

from eval.annotation import TIERS, Annotation, check_value, read_accepted, route_of
from lookups.clues import CLUE_TYPES
from lookups.tables import load_tables

TABLES = load_tables()


def make(tmp_path, ids=("1", "2")):
    return Annotation(list(ids), tmp_path / "clues.csv", tmp_path / "images.csv",
                      TABLES, annotator="A1")


def test_every_lookup_type_has_a_tier_and_routes_to_lookup():
    for clue_type in CLUE_TYPES:
        assert clue_type in TIERS
        assert route_of(clue_type) == "lookup"
    assert route_of("brand") == "external"


def test_values_are_normalised_to_the_lookup_spelling():
    assert check_value("script", "greek", TABLES) == "GREEK"
    assert check_value("driving_side", "left", TABLES) == "LEFT"
    assert check_value("country_name", "hr", TABLES) == "HR"
    assert check_value("script", "LATIN", TABLES) == "LATIN"


@pytest.mark.parametrize("clue_type, value", [
    ("script", "Greekish"), ("driving_side", "middle"), ("country_name", "Croatia"),
    ("phone_code", "+999999"),
])
def test_values_that_match_no_table_are_refused(clue_type, value):
    with pytest.raises(ValueError):
        check_value(clue_type, value, TABLES)


def test_phone_code_may_be_empty_for_an_area_code_only_number(tmp_path):
    annotation = make(tmp_path)
    row = annotation.save_clue("1", "phone_code", "", "340-555-12", "clear", "a")
    assert row["value"] == "" and row["text"] == "340-555-12"


def test_a_clue_needs_a_value_or_text(tmp_path):
    with pytest.raises(ValueError):
        make(tmp_path).save_clue("1", "brand", "", "  ", "clear", "a")


def test_tier_and_route_follow_from_the_type(tmp_path):
    row = make(tmp_path).save_clue("1", "brand", "fast-food chain", "Pollo Campero",
                                   "clear", "a")
    assert (row["tier"], row["route"]) == ("B", "external")


def test_correction_and_deletion_append_rows_and_last_row_counts(tmp_path):
    annotation = make(tmp_path)
    annotation.save_clue("1", "script", "GREEK", "ΦΑΡΜΑΚΕΙΟ", "clear", "a")
    annotation.save_clue("1", "phone_code", "+30", "+30 210", "partly", "a")
    annotation.save_clue("1", "script", "CYRILLIC", "ΦΑΡΜΑΚΕΙΟ", "clear", "a", clue_id=1)
    annotation.delete_clue("1", 2)

    assert [(c["clue_id"], c["value"]) for c in annotation.active_clues("1")] == [(1, "CYRILLIC")]
    with (tmp_path / "clues.csv").open(newline="", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 4  # nothing was overwritten

    # Starting again rebuilds the same state from the file.
    again = make(tmp_path)
    assert [c["value"] for c in again.active_clues("1")] == ["CYRILLIC"]
    assert again.active_clues("1")[0]["clue_id"] == 1


def test_new_clue_ids_continue_after_deleted_ones(tmp_path):
    annotation = make(tmp_path)
    annotation.save_clue("1", "brand", "x", "", "clear", "a")
    annotation.delete_clue("1", 1)
    assert annotation.save_clue("1", "brand", "y", "", "clear", "a")["clue_id"] == 2


def test_summary_strongest_tier_and_driving_side_only(tmp_path):
    annotation = make(tmp_path, ids=("1", "2", "3"))
    annotation.save_clue("1", "driving_side", "LEFT", "", "clear", "a")
    annotation.save_clue("2", "driving_side", "LEFT", "", "clear", "a")
    annotation.save_clue("2", "phone_code", "+30", "+30 210", "clear", "b")
    for image_id in ("1", "2"):
        annotation.save_image(image_id, "")
    annotation.save_image("1", "Dashcam on a rural road")

    rows = {r["image_id"]: r for r in annotation.summary()}
    assert rows["1"]["strongest_tier"] == "B" and rows["1"]["only_driving_side"] == 1
    assert rows["2"]["strongest_tier"] == "A" and rows["2"]["only_driving_side"] == 0
    assert rows["2"]["n_objects"] == 2
    assert rows["1"]["has_observations"] == 1  # the last save counts
    assert rows["3"]["done"] == 0 and rows["3"]["strongest_tier"] == ""


def test_read_accepted_uses_the_final_row_per_image(tmp_path):
    log = tmp_path / "log.csv"
    log.write_text("id,recorded\n10,ACCEPT\n11,NO_CLUE\n12,ACCEPT\n10,NO_CLUE\n11,ACCEPT\n",
                   encoding="utf-8")
    assert read_accepted(log) == ["11", "12"]
