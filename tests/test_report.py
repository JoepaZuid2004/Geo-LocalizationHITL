"""Tests for cases/report.py (entry text and exit summary) and the entry_text column.
The case tests use the real world data with fake streams around Athens; they are skipped
if the large data files are missing."""

import sqlite3

import pytest

from cases.database import CaseDatabase
from cases.report import join_words, precision_reached
from sdss.claim import claim_from_country, claim_from_place
from sdss.shapes import circle

World = pytest.importorskip("cases.session").World
from cases.report import entry_text, exit_summary, format_exit  # noqa: E402
from cases.session import CaseSession  # noqa: E402
from test_session import ATHENS, fake_runs  # noqa: E402

THESSALONIKI = (40.64, 22.94)


# --- helpers without world data ------------------------------------------------------

def test_join_words():
    assert join_words([]) == ""
    assert join_words(["a"]) == "a"
    assert join_words(["a", "b"]) == "a and b"
    assert join_words(["a", "b", "c"]) == "a, b and c"


def test_precision_reached_takes_the_finest_level_met():
    assert precision_reached(0.5, ["GR"]) == "exact_spot"
    assert precision_reached(20, ["GR"]) == "city"
    assert precision_reached(150, ["GR", "MK"]) == "region"   # size counts below 200 km
    assert precision_reached(900, ["GR"]) == "country"
    assert precision_reached(900, ["CY", "GR"]) is None


def test_an_old_database_gets_the_entry_text_column(tmp_path):
    old = sqlite3.connect(tmp_path / "cases.sqlite")
    old.execute("CREATE TABLE cases (case_id TEXT PRIMARY KEY, created_utc TEXT NOT NULL, "
                "updated_utc TEXT NOT NULL, target TEXT NOT NULL, claim_kind TEXT, "
                "claim_label TEXT, claim_lat REAL, claim_lon REAL, status TEXT NOT NULL, "
                "tool_location TEXT, tool_claim TEXT, tool_reason TEXT, final_location TEXT, "
                "final_claim TEXT, override_reason TEXT, override_note TEXT, "
                "events_path TEXT NOT NULL, event_count INTEGER NOT NULL, last_hash TEXT NOT NULL)")
    old.close()
    db = CaseDatabase(tmp_path)
    case_id = db.create("city")
    assert db.get(case_id).entry_text is None


# --- whole cases ---------------------------------------------------------------------

@pytest.fixture(scope="module")
def world():
    try:
        return World.load()
    except FileNotFoundError as error:
        pytest.skip(f"world data missing: {error}")


@pytest.fixture
def new_case(world, tmp_path):
    count = iter(range(100))

    def make(claim=None, target="city"):
        folder = tmp_path / f"case{next(count)}"
        folder.mkdir()
        image, plonk, globe = fake_runs(folder)
        return CaseSession.start(world, CaseDatabase(folder / "cases"), image, plonk, globe,
                                 target, claim)
    return make


def test_located_with_a_contradicted_claim(world, new_case):
    session = new_case(claim_from_country("TR", world.country_shapes))
    session.add_clue("script", "GREEK")
    session.add_evidence("location_match", circle(*ATHENS, 2), "Google Street View", "strong")
    session.evaluate()
    assert entry_text(session) == (
        "Located: Athens, Greece, confirmed via the image and Google Street View. "
        "The claim of Turkey is Contradicted: Greek script and a strong location match "
        "via Google Street View.")


def test_supported_place_claim_names_the_country(world, new_case):
    claim = claim_from_place(world.gazetteer.find("Athens", "GR"))
    session = new_case(claim)
    session.add_evidence("location_match", circle(*ATHENS, 2), "Google Street View", "strong")
    session.evaluate()
    assert "The claim of Athens, Greece is Supported" in entry_text(session)


def test_insufficient_without_evidence(new_case):
    session = new_case()
    session.stop()
    assert entry_text(session) == "Inconclusive (insufficient): nothing was confirmed."


def test_consistent_names_no_finer_than_the_area(world, new_case):
    session = new_case(claim_from_country("GR", world.country_shapes))
    session.add_clue("script", "GREEK")            # Greece and Cyprus: no single country
    session.stop()
    text = entry_text(session)
    assert text.startswith("Inconclusive (consistent): the confirmed area (an area across "
                           "Cyprus and Greece, about 1387 km across)")
    assert text.endswith("The claim of Greece could not be decided.")


def test_imprecise_states_the_precision_reached(new_case):
    session = new_case(target="city")
    session.add_evidence("location_match", circle(*THESSALONIKI, 40), "Google Earth", "strong")
    session.stop()
    assert entry_text(session).startswith(
        "Inconclusive (imprecise): located to region level (the area around Thessaloníki, "
        "Greece, about 80 km across); the city level was needed.")


def test_conflicting_names_both_pieces_of_evidence(new_case):
    session = new_case()
    session.add_evidence("location_match", circle(*THESSALONIKI, 20), "Google Earth", "strong")
    session.add_evidence("location_match", circle(*ATHENS, 2), "Google Street View", "strong")
    session.stop()
    assert entry_text(session) == (
        "Inconclusive (conflicting): the confirmed evidence cannot all be true (a strong "
        "location match via Google Earth versus a strong location match via Google Street View).")


def test_an_override_follows_the_journalist_and_keeps_the_tools_outcome(world, new_case):
    session = new_case(claim_from_country("GR", world.country_shapes), target="region")
    session.add_evidence("location_match", circle(*THESSALONIKI, 20), "Google Earth", "strong")
    session.evaluate()
    text = entry_text(session, "inconclusive", "supported", "precision_insufficient",
                      "only one frame")
    assert text == ("Inconclusive: by the journalist's own assessment. The claim of Greece is "
                    "Supported: a strong location match via Google Earth. The tool's outcome "
                    "was located, claim supported; the journalist's verdict differs "
                    "(precision insufficient: only one frame).")


def test_close_stores_the_entry_text_in_the_database_and_the_log(new_case):
    session = new_case()
    session.add_evidence("location_match", circle(*ATHENS, 2), "Google Street View", "strong")
    session.evaluate()
    session.close("located", None)
    expected = "Located: Athens, Greece, confirmed via Google Street View."
    assert session.db.get(session.case_id).entry_text == expected
    assert session.log.entities["verdict"]["entry_text"] == expected


def test_exit_summary(new_case):
    session = new_case(target="region")
    session.add_evidence("location_match", circle(*THESSALONIKI, 40), "Google Earth", "strong")
    session.add_evidence("area_ruled_out", circle(*ATHENS, 10), "Google Street View", "weak")
    session.dismiss("evidence:2", "wrong frame")
    session.stop()
    summary = exit_summary(session)
    assert summary.confirmed_name == "the area around Thessaloníki, Greece"
    assert summary.confirmed_area_km2 == pytest.approx(5_000, rel=0.05)  # pi * 40²
    assert 0 < summary.region_50_km2 <= summary.region_90_km2
    assert summary.countries_90[0] == "Greece"
    assert summary.evidence_areas == [
        "location match, strong, at Thessaloníki, Greece (Google Earth)",
        "area ruled out, weak, at Athens, Greece (Google Street View) (dismissed)"]
    assert format_exit(summary).startswith("Confirmed area: the area around Thessaloníki")
