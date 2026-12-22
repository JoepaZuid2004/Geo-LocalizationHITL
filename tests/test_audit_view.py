"""Tests for the audit trail and case list in the interface (app/audit_view.py,
app/case_list.py), on a synthetic case (fake streams around Athens). Skipped without the
world data."""

import json

import pytest
from streamlit.testing.v1 import AppTest

from app.audit_view import check_log, event_rows, prov_export
from app.case_list import case_rows, image_sha256
from audit.events import read_events
from cases.database import CaseDatabase
from sdss.claim import claim_from_country

World = pytest.importorskip("cases.session").World
from cases.session import CaseSession  # noqa: E402
from test_app import APP, tiny_png  # noqa: E402
from test_session import fake_runs  # noqa: E402


@pytest.fixture(scope="module")
def world():
    try:
        return World.load()
    except FileNotFoundError as error:
        pytest.skip(f"world data missing: {error}")


@pytest.fixture
def case(world, tmp_path):
    image, plonk, globe = fake_runs(tmp_path, image_bytes=tiny_png())
    session = CaseSession.start(world, CaseDatabase(tmp_path / "cases"), image, plonk, globe,
                                "city", claim_from_country("TR", world.country_shapes))
    session.evaluate()
    session.add_clue("script", "GREEK", text="ΦΑΡΜΑΚΕΙΟ")
    session.dismiss("plonk", "samples spread over three continents")
    session.evaluate()
    return session


def events_of(case) -> list[dict]:
    return read_events(case.log.path)


# --- the steps in plain words ---------------------------------------------------------

def test_every_step_becomes_one_row_in_plain_words(case):
    rows = event_rows(events_of(case))
    assert len(rows) == case.log.count
    assert rows[0]["step"] == "case created" and rows[0]["by"] == "journalist"
    assert any(r["step"] == "GLOBE prediction" and r["what"] == "GLOBE: Athens, GR" for r in rows)
    clue = next(r for r in rows if r["step"] == "clue entered")
    assert clue["what"] == 'clue: script GREEK "ΦΑΡΜΑΚΕΙΟ"'
    dismissal = next(r for r in rows if r["step"] == "layer dismissed")
    assert dismissal["what"] == "dismissed plonk: samples spread over three continents"
    tree_steps = [r for r in rows if r["step"] == "decision tree run"]
    assert tree_steps and all(r["what"].startswith("outcome: ") for r in tree_steps)


# --- the chain check --------------------------------------------------------------------

def test_an_untouched_log_is_intact_and_matches_the_database(case):
    check = check_log(case.db, case.case_id)
    assert check.ok and check.message.startswith(f"Intact: {case.log.count} steps")


def test_a_changed_line_is_found(case):
    lines = case.log.path.read_text(encoding="utf-8").splitlines(keepends=True)
    event = json.loads(lines[1])
    event["data"]["choice"] = {"picked": 99}  # changed after writing, hash left as it was
    lines[1] = json.dumps(event) + "\n"
    case.log.path.write_text("".join(lines), encoding="utf-8")
    check = check_log(case.db, case.case_id)
    assert not check.ok and check.message.startswith("Broken at line 2")


def test_lines_cut_off_at_the_end_are_found(case):
    lines = case.log.path.read_text(encoding="utf-8").splitlines(keepends=True)
    case.log.path.write_text("".join(lines[:-2]), encoding="utf-8")
    check = check_log(case.db, case.case_id)
    assert not check.ok and "lines were removed at the end" in check.message


def test_the_prov_export_has_no_violations(case):
    text, violations = prov_export(events_of(case))
    assert violations == []
    assert "wasInvalidatedBy" in json.loads(text)


# --- the case list ------------------------------------------------------------------------

def test_the_case_list_shows_outcome_verdict_and_entry(case):
    case.stop()
    case.close("inconclusive", "possibly", "other", "test")
    (row,) = case_rows(case.db.list_cases())
    assert row["case"] == case.case_id and row["status"] == "closed"
    assert row["claim"] == case.claim.label
    assert row["your verdict"] == "inconclusive / possibly"
    assert row["entry"] == case.db.get(case.case_id).entry_text


def test_the_image_hash_comes_from_the_first_step(case):
    assert image_sha256(events_of(case)) == case.log.entities["image"]["sha256"]


# --- in the interface -----------------------------------------------------------------------

def test_the_case_page_ends_with_the_audit_trail(case):
    app = AppTest.from_file(APP, default_timeout=120)
    app.session_state["case"] = case
    app.run()
    assert not app.exception
    assert app.expander[-1].label == "Audit trail: every step of this case"
    assert app.success[0].value.startswith("Intact")


def view_stored_case(case_dir: str, case_id: str) -> None:
    """Runs as its own Streamlit script in AppTest, so it imports what it needs."""
    from app.case_list import stored_case_page
    from cases.database import CaseDatabase
    stored_case_page(CaseDatabase(case_dir), case_id)


def test_a_stored_case_opens_read_only_with_its_audit_trail(case):
    app = AppTest.from_function(view_stored_case, args=(str(case.db.case_dir), case.case_id),
                                default_timeout=120).run()
    assert not app.exception
    assert app.title[0].value == f"Case {case.case_id}"
    assert "not closed" in app.info[0].value
    assert app.success[0].value.startswith("Intact")
