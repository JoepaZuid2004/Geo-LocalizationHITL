"""Tests for reviewer/summary.py on a whole synthetic case (real world data, fake streams).
Skipped if the large data files are missing."""

import pytest

from audit.events import read_events
from cases.database import CaseDatabase
from sdss.claim import claim_from_country
from sdss.shapes import circle

World = pytest.importorskip("cases.session").World
from cases.session import CaseSession  # noqa: E402
from reviewer.summary import build_summary  # noqa: E402
from test_session import ATHENS, fake_runs  # noqa: E402


@pytest.fixture(scope="module")
def world():
    try:
        return World.load()
    except FileNotFoundError as error:
        pytest.skip(f"world data missing: {error}")


@pytest.fixture
def session(world, tmp_path):
    image, plonk, globe = fake_runs(tmp_path)
    db = CaseDatabase(tmp_path / "cases")
    # A claim far away (Brazil), so any trace of it in the summary is easy to spot.
    claim = claim_from_country("BR", world.country_shapes)
    return CaseSession.start(world, db, image, plonk, globe, "city", claim,
                             {"kind": "country"}, "Source says this is Rio.")


def test_round_one_has_both_streams_the_map_and_the_candidates(session):
    session.evaluate()
    text = build_summary(session, 1)
    assert text.startswith("Round 1. The journalist needs to know the city")
    assert "Prediction: Athens, Greece" in text
    assert "Its reasoning: Greek script." in text
    assert "most samples in Greece" in text
    assert "The most likely areas lie in: Greece" in text
    assert "1. Athens, Greece; streams pointing here: PLONK and GLOBE" in text
    assert "Check request: Check around Athens, Greece: compare" in text
    assert "Human evidence so far:\n- None yet." in text
    assert "Confirmed area: none yet" in text


def test_never_contains_the_claim_or_the_context_unless_shared(session):
    session.add_evidence("location_match", circle(*ATHENS, 2), "Google Street View", "strong")
    session.evaluate()
    text = build_summary(session, 2)
    assert "Brazil" not in text and "claim" not in text.lower()
    assert "Rio" not in text and "contradicted" not in text.lower()
    shared = build_summary(session, 2, context="Source says this is Rio.")
    assert shared.endswith("Context shared by the journalist (unverified):\n"
                           "Source says this is Rio.")


def test_human_evidence_is_described(session):
    session.add_clue("script", "GREEK", text="ΦΑΡΜΑΚΕΙΟ")
    session.add_evidence("area_ruled_out", circle(40.64, 22.94, 30), "Google Earth", "moderate",
                         note="no such coast", from_reviewer=True)
    session.evaluate()
    text = build_summary(session, 2)
    assert "Clue from the image: script GREEK (text: \"ΦΑΡΜΑΚΕΙΟ\"); fits Cyprus, Greece" in text
    assert ("area ruled out (moderate, suggested by you, accepted by the journalist; "
            "via Google Earth) around Thessaloníki, Greece, about 60 km across; "
            "note: no such coast") in text
    # A ruled-out area or a clue does not "point" at a candidate: only the streams do.
    assert "streams pointing here: PLONK and GLOBE\n" in text


def test_dismissed_layers_show_the_reason_instead_of_their_content(session):
    session.add_clue("script", "GREEK")
    session.dismiss("globe", "reasoning describes another image")
    session.dismiss("clue:1", "imported sign")
    session.evaluate()
    text = build_summary(session, 3)
    assert "Dismissed by the journalist: reasoning describes another image" in text
    assert "Prediction:" not in text
    assert "[dismissed by the journalist: imported sign]" in text


def test_a_confirmed_area_of_many_countries_is_given_as_a_count(session):
    session.add_clue("driving_side", "LEFT")  # fits dozens of countries
    session.evaluate()
    text = build_summary(session, 1)
    assert "Confirmed area: still" in text and "countries; the clues so far" in text
    assert "Australia" not in text  # not listed one by one


def test_confirmed_area_after_a_strong_match(session):
    session.add_evidence("location_match", circle(*ATHENS, 2), "Google Street View", "strong")
    session.evaluate()
    text = build_summary(session, 2)
    assert "Confirmed area: about 4 km across, in Greece." in text
    assert "meets the precision the journalist needs" in text


def test_needs_an_evaluated_session(session):
    with pytest.raises(ValueError, match="evaluate"):
        build_summary(session, 1)


def test_evaluate_logs_the_candidates_shown(session):
    session.evaluate()
    events = [e for e in read_events(session.log.path) if e["activity"] == "propose_candidates"]
    assert len(events) == 1
    shown = events[0]["generated"][0]["shown"]
    assert shown[0]["label"] == "Athens, GR"
    assert shown[0]["check_request"].startswith("Check around Athens, Greece")
    assert "google_street_view" in shown[0]["tools"]
