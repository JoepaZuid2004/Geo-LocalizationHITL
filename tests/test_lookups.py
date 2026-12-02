"""Tests for the clue lookups, on the real GeoINT tables in data/geoint/."""

import pytest

from lookups.clues import clue_to_countries, country_phone_codes
from lookups.tables import load_neighbours, load_tables


@pytest.fixture(scope="module")
def tables():
    return load_tables()


# --- tables -------------------------------------------------------------------------

def test_tables_load_without_meta(tables):
    assert "_meta" not in tables.countries
    assert tables.countries["GR"]["name"] == "Greece"
    assert "GREEK" in tables.scripts


def test_tables_have_a_hash_per_file(tables):
    assert set(tables.hashes) == {"countries.json", "text_signals.json"}
    assert all(len(h) == 64 for h in tables.hashes.values())


# --- script -------------------------------------------------------------------------

def test_greek_is_identifying(tables):
    c = clue_to_countries("script", "GREEK", tables)
    assert c.compatible == {"GR", "CY"}
    assert c.identifying
    assert c.source == "text_signals.json"


def test_script_name_is_case_insensitive(tables):
    assert clue_to_countries("script", " greek ", tables).compatible == {"GR", "CY"}


def test_cyrillic_has_weak_countries_and_is_not_identifying(tables):
    c = clue_to_countries("script", "CYRILLIC", tables)
    assert "RU" in c.compatible
    assert "UZ" in c.weak
    assert not c.identifying


def test_latin_is_neutral(tables):
    # Latin script is used too widely to constrain anything.
    assert clue_to_countries("script", "LATIN", tables) is None


# --- driving side -------------------------------------------------------------------

def test_left_hand_traffic(tables):
    c = clue_to_countries("driving_side", "LEFT", tables)
    assert {"GB", "JP", "AU"} <= c.compatible
    assert "NL" not in c.compatible
    assert not c.identifying


def test_right_hand_traffic(tables):
    c = clue_to_countries("driving_side", "right", tables)
    assert "NL" in c.compatible
    assert "GB" not in c.compatible


def test_unknown_driving_side_is_never_penalised(tables):
    unknown = {iso for iso, c in tables.countries.items() if c.get("drive") is None}
    assert unknown, "expected some countries without a driving side in the table"
    assert unknown <= clue_to_countries("driving_side", "LEFT", tables).compatible
    assert unknown <= clue_to_countries("driving_side", "RIGHT", tables).compatible


def test_invalid_driving_side_raises(tables):
    with pytest.raises(ValueError):
        clue_to_countries("driving_side", "UP", tables)


# --- phone code ---------------------------------------------------------------------

@pytest.mark.parametrize("field, codes", [
    ("30", ["30"]),
    ("+1-242", ["1242"]),
    ("+1-809 and 1-829", ["1809", "1829"]),
    (" ", []),
])
def test_country_phone_codes(field, codes):
    assert country_phone_codes(field) == codes


@pytest.mark.parametrize("value, expected", [
    ("+30", {"GR"}),
    ("0030", {"GR"}),
    ("30", {"GR"}),                       # exact code without "+"
    ("+30 210 3413 200", {"GR"}),         # a whole number (the Athens van)
    ("+1 242 555 0100", {"BS"}),          # longest match: Bahamas, not the US
    ("+44 1481 700 000", {"GG"}),         # Guernsey, not the UK
    ("+44 20 7946 0000", {"GB"}),
    ("+7", {"RU", "KZ"}),
])
def test_phone_code(tables, value, expected):
    assert clue_to_countries("phone_code", value, tables).compatible == expected


def test_phone_code_1_is_shared(tables):
    c = clue_to_countries("phone_code", "+1 212 555 0100", tables)
    assert {"US", "CA"} <= c.compatible


@pytest.mark.parametrize("value", ["+999", "", "abc", "2103413200"])
def test_unknown_or_local_phone_number_is_neutral(tables, value):
    # "2103413200" has no "+": it could be a local Athens number, so no match.
    assert clue_to_countries("phone_code", value, tables) is None


# --- country name and place name ----------------------------------------------------

def test_country_name_is_identifying(tables):
    c = clue_to_countries("country_name", "gr", tables)
    assert c.compatible == {"GR"}
    assert c.identifying


def test_unknown_country_code_raises(tables):
    with pytest.raises(ValueError):
        clue_to_countries("country_name", "XX", tables)


def test_place_name_is_not_a_country_constraint(tables):
    assert clue_to_countries("place_name", "Athens", tables) is None


def test_unknown_clue_type_raises(tables):
    with pytest.raises(ValueError, match="unknown clue type"):
        clue_to_countries("licence_plate", "ABC-123", tables)


# Neighbouring countries (GeoNames countryInfo.txt)

def test_neighbours_land_borders():
    neighbours = load_neighbours()
    assert neighbours["NL"] == {"DE", "BE"}
    assert neighbours["GR"] == {"AL", "MK", "TR", "BG"}
    assert neighbours["GB"] == {"IE"}


def test_island_state_has_no_neighbours():
    assert load_neighbours()["IS"] == frozenset()
