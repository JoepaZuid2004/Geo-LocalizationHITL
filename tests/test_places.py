"""Tests for lookups/places.py, on a small synthetic cities500 file (the real one is not in git)."""

import zipfile

import pytest

from lookups.places import Gazetteer, normalise_place_name


def row(geonameid, name, ascii_name, alternatives, lat, lon, country, population):
    """One line in the GeoNames format (19 tab-separated columns)."""
    fields = [str(geonameid), name, ascii_name, alternatives, str(lat), str(lon), "P", "PPL",
              country, "", "", "", "", "", str(population), "", "0", "UTC", "2026-01-01"]
    return "\t".join(fields)


@pytest.fixture
def gazetteer(tmp_path):
    lines = [
        row(1, "Thessaloníki", "Thessaloniki", "Saloniki,Θεσσαλονίκη", 40.64, 22.93, "GR", 354290),
        row(2, "São Paulo", "Sao Paulo", "Sampa", -23.55, -46.63, "BR", 12400000),
        row(3, "Springfield", "Springfield", "", 39.80, -89.64, "US", 114000),
        row(4, "Springfield", "Springfield", "", 42.10, -72.59, "US", 155000),
        row(5, "Springfield", "Springfield", "", 37.21, -93.29, "US", 155000),
    ]
    path = tmp_path / "cities500.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("cities500.txt", "\n".join(lines) + "\n")
    return Gazetteer(path)


def test_normalise_place_name():
    assert normalise_place_name("  São-Paulo ") == "sao paulo"
    assert normalise_place_name("THESSALONÍKI") == "thessaloniki"


def test_find_by_name_ascii_name_and_alternative_name(gazetteer):
    assert gazetteer.find("Thessaloniki", "GR").geonameid == 1
    assert gazetteer.find("thessaloníki", "GR").geonameid == 1
    assert gazetteer.find("Saloniki", "GR").geonameid == 1
    assert gazetteer.find("Θεσσαλονίκη", "GR").geonameid == 1


def test_accents_and_hyphens_do_not_matter(gazetteer):
    assert gazetteer.find("sao-paulo", "BR").geonameid == 2


def test_only_searches_the_given_country(gazetteer):
    assert gazetteer.find("Thessaloniki", "NL") is None
    assert gazetteer.find("Sao Paulo", "PT") is None


def test_several_matches_takes_largest_then_lowest_id(gazetteer):
    # Ids 4 and 5 have the same, largest population: the lower id wins.
    assert gazetteer.find("Springfield", "US").geonameid == 4


def test_empty_or_unknown_name_gives_none(gazetteer):
    assert gazetteer.find("", "GR") is None
    assert gazetteer.find("Atlantis", "GR") is None


def test_place_fields(gazetteer):
    place = gazetteer.find("Sampa", "BR")
    assert (place.name, place.country, place.lat, place.lon, place.population) == \
        ("São Paulo", "BR", -23.55, -46.63, 12400000)


def test_places_lists_every_place_sorted_by_id(gazetteer):
    places = gazetteer.places()
    assert [place.geonameid for place in places] == [1, 2, 3, 4, 5]
    assert places[1] == gazetteer.find("Sampa", "BR")


def test_records_file_hash(gazetteer):
    assert len(gazetteer.sha256) == 64
