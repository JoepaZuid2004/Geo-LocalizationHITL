"""Tests for cases/session.py: a whole case on the real world data with synthetic stream
results (no model output, no real image). Skipped if the large data files are missing."""

import json

import pytest

from audit.events import read_events, verify
from audit.prov import check_constraints, to_prov_json
from cases.database import CLOSED, CaseDatabase
from sdss.claim import claim_from_country
from sdss.shapes import circle

World = pytest.importorskip("cases.session").World
from cases.session import CaseSession  # noqa: E402

ATHENS = (37.98, 23.73)


@pytest.fixture(scope="module")
def world():
    try:
        return World.load()
    except FileNotFoundError as error:
        pytest.skip(f"world data missing: {error}")


def fake_runs(folder, image_bytes=b"fake image", globe_country="GR", globe_city="Athens"):
    """An image and PLONK/GLOBE cache files in the format of streams/plonk.py and globe.py."""
    import hashlib
    image = folder / "image.jpg"
    image.write_bytes(image_bytes)
    sha = hashlib.sha256(image_bytes).hexdigest()
    plonk = {"image": {"file": "image.jpg", "sha256": sha},
             "model": {"id": "nicolas-dufour/PLONK_YFCC", "hf_commit": "4f358d09aaaa"},
             "settings": {"n_samples": 50, "cfg": 2.0, "seed": 0},
             "hardware": {"gpu": "NVIDIA A40"}, "created_utc": "2026-12-01T00:00:00+00:00",
             # 50 samples around Athens
             "samples": {"lat": [ATHENS[0] + 0.01 * (i % 5) for i in range(50)],
                         "lon": [ATHENS[1] + 0.01 * (i % 7) for i in range(50)]}}
    globe = {"image": {"file": "image.jpg", "sha256": sha},
             "model": {"dir": "GLOBE-Qwen2.5VL-7B", "hf_commit": "a8fa8464bbbb"},
             "prompt": {"file": "globe_original_v1.txt", "sha256": "034862d7cccc"},
             "settings": {"temperature": 0.0, "seed": 0},
             "hardware": {"gpu": "NVIDIA A40"}, "created_utc": "2026-12-01T00:00:00+00:00",
             "result": {"reasoning": "Greek script.", "country": globe_country,
                        "city": globe_city, "parse_ok": True}}
    (folder / "plonk.json").write_text(json.dumps(plonk), encoding="utf-8")
    (folder / "globe.json").write_text(json.dumps(globe), encoding="utf-8")
    return image, folder / "plonk.json", folder / "globe.json"


@pytest.fixture
def session(world, tmp_path):
    image, plonk, globe = fake_runs(tmp_path)
    db = CaseDatabase(tmp_path / "cases")
    claim = claim_from_country("TR", world.country_shapes)
    return CaseSession.start(world, db, image, plonk, globe, "city", claim,
                             {"kind": "country"}, "synthetic")


def test_start_builds_both_stream_layers(session):
    assert set(session.streams) == {"plonk", "globe"}
    assert session.stream_countries == {"plonk": "GR", "globe": "GR"}
    record = session.evaluate()
    assert record["tree"]["reason"] == "insufficient"
    assert record["claim"]["streams"]["agreement"] == "neither"  # claim TR, streams GR


def test_a_cache_of_another_image_is_refused(world, tmp_path):
    image, plonk, globe = fake_runs(tmp_path)
    image.write_bytes(b"another image")
    with pytest.raises(ValueError, match="another image"):
        CaseSession.start(world, CaseDatabase(tmp_path / "cases"), image, plonk, globe, "city")


def test_clue_evidence_and_outcome(session):
    session.add_clue("script", "GREEK", object_id="a", text="ΦΑΡΜΑΚΕΙΟ")
    record = session.evaluate()
    assert record["tree"]["claim_verdict"] == "contradicted"  # Greek script, claim Turkey
    session.add_evidence("location_match", circle(*ATHENS, 2), "Google Street View", "strong")
    record = session.evaluate()
    assert (record["tree"]["location"], record["tree"]["location_rule"]) == ("located", "C3")
    row = session.db.get(session.case_id)
    assert (row.tool_location, row.tool_claim) == ("located", "contradicted")


def test_clues_of_one_object_share_their_weight(session):
    session.add_clue("script", "GREEK", object_id="sign")
    session.add_clue("phone_code", "+30", object_id="sign")
    session.add_clue("driving_side", "RIGHT", object_id="road")
    session.evaluate()
    assert session.surface.weights == {"land": 1.0, "plonk": 1.0, "globe": 1.0, "clue:1": 0.5,
                                       "clue:2": 0.5, "clue:3": 1.0}


def test_the_search_map_makes_the_sea_less_likely(session):
    session.evaluate()
    probabilities, land = session.surface.probabilities, session.world.land.values
    streams = {c: session.streams["plonk"].values[c] * session.streams["globe"].values[c]
               for c in probabilities}
    top = max(streams, key=lambda c: streams[c] * land[c])
    for cell in list(probabilities)[::400]:
        assert probabilities[cell] / probabilities[top] == pytest.approx(
            streams[cell] * land[cell] / (streams[top] * land[top]))
    # Background, not evidence: never offered as a layer to view or dismiss.
    assert "land" not in [layer.name for layer in session.active_layers()]


def test_a_clue_without_lookup_match_makes_no_layer(session):
    item = session.add_clue("script", "LATIN")
    assert item.layer is None and item.restriction is None
    assert "clue:1" not in session.evaluate()["tree"]["evidence_used"]


def test_dismiss_and_correct(session):
    session.add_clue("script", "GREEK")
    session.dismiss("globe", "test")
    assert [layer.name for layer in session.active_layers()] == ["plonk", "clue:1"]
    corrected = session.correct("clue:1", "misread", value="CYRILLIC")
    assert corrected.entity == "clue:1@v2"
    session.dismiss("clue:1", "imported sign")
    assert [layer.name for layer in session.active_layers()] == ["plonk"]
    with pytest.raises(ValueError):
        session.dismiss("clue:1", "again")
    record = session.evaluate()
    assert record["claim"]["streams"]["globe"] is None  # dismissed stream not counted


def test_close_needs_an_outcome_and_a_reason_to_override(session):
    with pytest.raises(ValueError):
        session.close("located", "supported", "other_evidence")  # nothing evaluated yet
    session.add_clue("script", "GREEK")
    session.stop()
    with pytest.raises(ValueError, match="override reason"):
        session.close("located", "contradicted")
    session.close("located", "contradicted", "other_evidence", "found the exact street")
    row = session.db.get(session.case_id)
    assert (row.status, row.final_location, row.tool_location) == (CLOSED, "located",
                                                                   "inconclusive")


def test_the_case_log_is_intact_and_valid_prov(session):
    session.add_clue("script", "GREEK", object_id="a")
    session.add_evidence("area_ruled_out", circle(40.64, 22.94, 30), "Google Earth", "strong",
                         from_reviewer=True)
    session.dismiss("plonk", "test")
    session.correct("clue:1", "misread", value="CYRILLIC")
    session.stop()
    session.close("inconclusive", "contradicted")
    path = session.log.path
    assert verify(path).ok
    events = read_events(path)
    assert events[0]["activity"] == "create_case"
    assert check_constraints(to_prov_json(events)) == []
    accepted = next(e for e in events if e["activity"] == "accept_suggestion")
    assert accepted["attributed_to"] == ["ai_reviewer"]
    row = session.db.get(session.case_id)
    assert (row.event_count, row.last_hash) == session.log.head()
    assert (session.db.case_dir / session.case_id / "image.jpg").exists()
