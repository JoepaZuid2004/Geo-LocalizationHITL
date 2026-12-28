"""Tests for cases/database.py and cases/config.py, on temporary folders."""

import pytest
from shapely.geometry import box

from audit.events import GENESIS_HASH
from cases.config import REPO, case_dir
from cases.database import CLOSED, OPEN, OUTCOME, CaseDatabase, LogMismatch
from sdss.claim import Claim
from sdss.shapes import circle

KYIV = Claim("place", "Kyiv, UA", "UA", circle(50.45, 30.52, 20),
             {"geonameid": 703448, "lat": 50.45, "lon": 30.52}, 20)
REGION = Claim("region", "Region, GR", "GR", box(23, 37, 24, 38), {"adm1_code": "X"})


@pytest.fixture
def db(tmp_path):
    return CaseDatabase(tmp_path / "cases")


def tree(location="located", claim_verdict="supported", reason=None, finished=True):
    return {"location": location, "claim_verdict": claim_verdict, "reason": reason,
            "finished": finished}


def logged_case(db, events=3):
    case_id = db.create("city", KYIV)
    log = db.open_log(case_id)
    log.append("create_case", "journalist", generated=[{"id": "image", "type": "image"}])
    for i in range(events - 1):
        log.append("enter_clue", "journalist", used=["image"],
                   generated=[{"id": f"clue:{i}@v1", "type": "clue"}])
    db.save_head(case_id, log)
    return case_id, log


# --- creating -----------------------------------------------------------------------

def test_new_case_row(db):
    case_id = db.create("city", KYIV, case_id="case-20261214-001")
    row = db.get(case_id)
    assert (row.status, row.target, row.claim_label) == (OPEN, "city", "Kyiv, UA")
    assert (row.claim_lat, row.claim_lon) == (50.45, 30.52)
    assert (row.event_count, row.last_hash) == (0, GENESIS_HASH)
    assert (db.case_dir / case_id).is_dir()


def test_region_claim_is_stored_as_a_point_inside_it(db):
    row = db.get(db.create("city", REGION))
    assert 37 < row.claim_lat < 38 and 23 < row.claim_lon < 24


def test_case_without_a_claim(db):
    row = db.get(db.create("country"))
    assert row.claim_kind is None and row.claim_lat is None


def test_case_ids_count_up_per_day(db):
    first = db.create("city", case_id=db.new_case_id("20261214"))
    second = db.create("city", case_id=db.new_case_id("20261214"))
    assert (first, second) == ("case-20261214-001", "case-20261214-002")
    assert db.new_case_id("20261215") == "case-20261215-001"


def test_a_case_folder_is_never_reused(db):
    db.create("city", case_id="case-x")
    with pytest.raises(FileExistsError):
        db.create("city", case_id="case-x")


def test_unknown_case(db):
    with pytest.raises(KeyError):
        db.get("nope")


def test_list_newest_first(db):
    ids = [db.create("city", case_id=f"case-20261214-00{i}") for i in (1, 2, 3)]
    assert [row.case_id for row in db.list_cases()] == ids[::-1]


def test_database_survives_reopening(db):
    case_id = db.create("city", KYIV)
    assert CaseDatabase(db.case_dir).get(case_id).claim_label == "Kyiv, UA"


# --- the log head -------------------------------------------------------------------

def test_head_is_stored_after_appending(db):
    case_id, log = logged_case(db)
    row = db.get(case_id)
    assert (row.event_count, row.last_hash) == log.head()


def test_cut_off_log_is_caught(db):
    case_id, log = logged_case(db)
    lines = log.path.read_text(encoding="utf-8").splitlines(keepends=True)
    log.path.write_text("".join(lines[:-1]), encoding="utf-8")  # chain still intact
    with pytest.raises(LogMismatch):
        db.open_log(case_id)


def test_rewritten_log_is_caught(db):
    # A whole new, internally valid log in place of the old one.
    case_id, log = logged_case(db)
    log.path.unlink()
    from audit.events import EventLog
    fake = EventLog(log.path)
    for i in range(3):
        fake.append("create_case", "journalist", generated=[{"id": f"x{i}", "type": "image"}])
    with pytest.raises(LogMismatch):
        db.open_log(case_id)


def test_log_ahead_of_the_database_is_accepted(db):
    # The program stopped after writing an event, before save_head: the log wins.
    case_id, log = logged_case(db)
    log.append("enter_clue", "journalist", used=["image"],
               generated=[{"id": "clue:late@v1", "type": "clue"}])
    reopened = db.open_log(case_id)
    assert db.get(case_id).event_count == 4 == reopened.head()[0]


# --- outcome and verdict ------------------------------------------------------------

def test_outcome_sets_status(db):
    case_id = db.create("city", KYIV)
    db.save_outcome(case_id, tree(location="open", claim_verdict=None, reason="insufficient",
                                  finished=False))
    assert db.get(case_id).status == OPEN
    db.save_outcome(case_id, tree())
    row = db.get(case_id)
    assert (row.status, row.tool_location, row.tool_claim) == (OUTCOME, "located", "supported")


def test_closing_with_the_tools_outcome_needs_no_reason(db):
    case_id = db.create("city", KYIV)
    db.save_outcome(case_id, tree())
    db.close(case_id, "located", "supported")
    row = db.get(case_id)
    assert (row.status, row.final_claim, row.override_reason) == (CLOSED, "supported", None)


def test_overriding_needs_a_reason(db):
    case_id = db.create("city", KYIV)
    db.save_outcome(case_id, tree())
    with pytest.raises(ValueError, match="override reason"):
        db.close(case_id, "located", "contradicted")
    db.close(case_id, "located", "contradicted", "other_evidence", "metadata shows 2019")
    row = db.get(case_id)
    assert (row.tool_claim, row.final_claim) == ("supported", "contradicted")  # both kept
    assert (row.override_reason, row.override_note) == ("other_evidence", "metadata shows 2019")


def test_a_closed_case_cannot_change(db):
    case_id = db.create("city", KYIV)
    db.save_outcome(case_id, tree())
    db.close(case_id, "located", "supported")
    with pytest.raises(ValueError, match="closed"):
        db.save_outcome(case_id, tree(location="inconclusive"))
    with pytest.raises(ValueError, match="closed"):
        db.close(case_id, "located", "supported")


def test_no_claim_verdict_without_a_claim(db):
    case_id = db.create("country")
    db.save_outcome(case_id, tree(claim_verdict=None))
    with pytest.raises(ValueError, match="no claim"):
        db.close(case_id, "located", "supported", "x")
    db.close(case_id, "located", None)


# --- config -------------------------------------------------------------------------

def test_config_reads_the_case_dir(tmp_path):
    config = tmp_path / "config.local.toml"
    config.write_text(f'case_dir = "{(tmp_path / "data").as_posix()}"\n', encoding="utf-8")
    assert case_dir(config) == tmp_path / "data"


def test_config_refuses_a_folder_inside_the_repo(tmp_path):
    config = tmp_path / "config.local.toml"
    config.write_text(f'case_dir = "{(REPO / "cases_data").as_posix()}"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="inside the repository"):
        case_dir(config)


def test_missing_config_says_what_to_write(tmp_path):
    with pytest.raises(FileNotFoundError, match="case_dir ="):
        case_dir(tmp_path / "config.local.toml")


def test_tests_never_use_the_real_config():
    # tests/conftest.py points the config to a temporary file before anything imports
    # cases/config.py; if that ever breaks, tests would touch the real case data.
    from cases.config import CONFIG_FILE
    assert CONFIG_FILE.name == "config.test.toml"
    assert case_dir().parent == CONFIG_FILE.parent  # the temporary test folder
