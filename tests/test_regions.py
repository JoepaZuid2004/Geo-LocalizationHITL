"""Tests for lookups/regions.py: name matching on synthetic records, plus a few checks on
the real Natural Earth file (skipped when it has not been downloaded)."""

import pytest
from shapely.geometry import box

from lookups.regions import ADMIN1_FILE, Regions, load_regions, region_names

KHARKIV = {"adm1_code": "UKR-328", "name": "Kharkiv", "name_en": "Kharkiv",
           "name_alt": "Charkow|Jarkov|Khar'kov", "name_local": None, "type": "Oblast'",
           "type_en": "Region", "iso_a2": "UA", "iso_3166_2": "UA-63",
           "name_de": "Oblast Charkiw", "name_len": 7}
GEORGIA_US = {"adm1_code": "USA-3521", "name": "Georgia", "name_en": "Georgia",
              "name_alt": "GA|Ga.", "type": "State", "type_en": "State",
              "iso_a2": "US", "iso_3166_2": "US-GA"}
REGIONS = Regions([(KHARKIV, box(34, 49, 38, 51)), (GEORGIA_US, box(-85, 30, -81, 35))])


def test_names_include_alternatives_languages_code_and_type():
    names = region_names(KHARKIV)
    # Names are normalised like place names: lower case, hyphens as spaces.
    assert {"kharkiv", "charkow", "khar'kov", "oblast charkiw", "ua 63",
            "kharkiv oblast", "kharkiv region"} <= names
    assert "7" not in names  # name_len is not a name


@pytest.mark.parametrize("query", ["Kharkiv", "kharkiv oblast", "Charkow", "UA-63"])
def test_find_by_any_name(query):
    assert [r.adm1_code for r in REGIONS.find_all(query)] == ["UKR-328"]


def test_find_within_one_country():
    assert REGIONS.find_all("Georgia", country="GE") == []
    assert REGIONS.find_all("Georgia", country="US")[0].iso_3166_2 == "US-GA"


def test_unknown_name_gives_nothing():
    assert REGIONS.find_all("Atlantis") == []


def province(code, name, group, x, alt=""):
    """A synthetic Italian province in a group (Natural Earth's `region` field)."""
    return ({"adm1_code": code, "name": name, "name_alt": alt, "type_en": "Province",
             "iso_a2": "IT", "region": group}, box(x, 37, x + 1, 38))


def test_provinces_with_the_same_region_field_form_one_group():
    regions = Regions([province("IT-PA", "Palermo", "Sicily", 13, alt="Sicilia"),
                       province("IT-CT", "Catania", "Sicily", 14, alt="Sicilia")])
    group = regions.find_all("Sicily", country="IT")
    assert [g.adm1_code for g in group] == ["group:IT:Sicily"]
    assert group[0].geometry.bounds == (13, 37, 15, 38)  # both provinces merged
    # A name every member carries stands for the group, not for one of the provinces.
    assert [g.adm1_code for g in regions.find_all("Sicilia")] == ["group:IT:Sicily"]
    assert [r.adm1_code for r in regions.find_all("Palermo")] == ["IT-PA"]


def test_a_province_keeps_its_name_over_a_group_of_the_same_name():
    regions = Regions([province("IT-AO", "Aosta", "Aosta", 7), province("IT-TO", "Torino", "Aosta", 8)])
    assert [r.adm1_code for r in regions.find_all("Aosta")] == ["IT-AO"]


@pytest.mark.skipif(not ADMIN1_FILE.exists(), reason="Natural Earth admin-1 not downloaded")
def test_real_file_finds_known_regions():
    regions = load_regions()
    assert {r.iso_3166_2 for r in regions.find_all("Bavaria")} == {"DE-BY"}
    assert "UA-63" in {r.iso_3166_2 for r in regions.find_all("Kharkiv Oblast")}
    # Several regions share this name; all are returned for the journalist to pick.
    assert len(regions.find_all("Limburg")) >= 2
    # Groups of provinces and counties (the `region` field).
    assert [r.name for r in regions.find_all("Tuscany", country="IT")] == ["Toscana"]
    assert [r.name for r in regions.find_all("West Midlands", country="GB")] == ["West Midlands"]
