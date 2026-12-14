"""Tests for audit/events.py: the append-only, hash-chained event log."""

import json

import pytest

from audit.events import GENESIS_HASH, EventLog, event_hash, read_events, verify


def fixed_clock():
    return "2026-12-14T12:00:00+00:00"


def new_log(tmp_path):
    return EventLog(tmp_path / "case" / "events.jsonl", clock=fixed_clock)


def small_case(tmp_path):
    """A few typical steps: image, a clue, its correction, a dismissal."""
    log = new_log(tmp_path)
    log.append("create_case", "journalist", generated=[{"id": "image", "type": "image",
                                                        "sha256": "ab" * 32}])
    log.append("enter_clue", "journalist", used=["image"],
               generated=[{"id": "clue:1@v1", "type": "clue", "clue_type": "script",
                           "value": "GREEK", "text": "ΦΑΡΜΑΚΕΙΟ"}])
    log.append("correct_evidence", "journalist", used=["clue:1@v1"],
               generated=[{"id": "clue:1@v2", "type": "clue", "derived_from": "clue:1@v1",
                           "clue_type": "script", "value": "CYRILLIC"}],
               data={"reason": "misread the sign"})
    log.append("dismiss_layer", "journalist", invalidated=["clue:1@v2"],
               data={"reason": "sign may be imported"})
    return log


def lines(path):
    return path.read_text(encoding="utf-8").splitlines()


def write_lines(path, rows):
    path.write_text("".join(row + "\n" for row in rows), encoding="utf-8")


# --- writing ------------------------------------------------------------------------

def test_events_are_chained(tmp_path):
    log = small_case(tmp_path)
    events = read_events(log.path)
    assert [e["seq"] for e in events] == [1, 2, 3, 4]
    assert events[0]["prev_hash"] == GENESIS_HASH
    for before, after in zip(events, events[1:]):
        assert after["prev_hash"] == before["hash"]
    assert all(e["hash"] == event_hash(e) for e in events)
    assert log.head() == (4, events[-1]["hash"])


def test_reopening_continues_the_chain(tmp_path):
    log = small_case(tmp_path)
    again = EventLog(log.path, clock=fixed_clock)
    assert again.head() == log.head()
    event = again.append("fuse", "rule_code", used=["image"],
                         generated=[{"id": "surface:1", "type": "surface"}])
    assert event["seq"] == 5 and event["prev_hash"] == log.last_hash
    assert verify(log.path).ok


def test_non_ascii_text_is_kept(tmp_path):
    log = small_case(tmp_path)
    assert "ΦΑΡΜΑΚΕΙΟ" in log.path.read_text(encoding="utf-8")


def test_same_events_give_the_same_hashes(tmp_path):
    a = small_case(tmp_path / "a")
    b = small_case(tmp_path / "b")
    assert a.head() == b.head()


# --- refusing bad events ------------------------------------------------------------

def test_unknown_activity_or_agent_is_refused(tmp_path):
    log = new_log(tmp_path)
    with pytest.raises(ValueError, match="activity"):
        log.append("guess", "journalist")
    with pytest.raises(ValueError, match="agent"):
        log.append("create_case", "chatgpt")
    assert not log.path.exists()  # nothing written


def test_an_entity_is_never_overwritten(tmp_path):
    log = small_case(tmp_path)
    with pytest.raises(ValueError, match="exists already"):
        log.append("enter_clue", "journalist", generated=[{"id": "clue:1@v1", "type": "clue"}])
    assert log.head()[0] == 4


def test_used_and_derived_entities_must_exist(tmp_path):
    log = small_case(tmp_path)
    with pytest.raises(ValueError, match="does not exist"):
        log.append("lookup", "rule_code", used=["clue:9@v1"])
    with pytest.raises(ValueError, match="does not exist"):
        log.append("correct_evidence", "journalist",
                   generated=[{"id": "clue:9@v2", "type": "clue", "derived_from": "clue:9@v1"}])


def test_entity_needs_id_and_type(tmp_path):
    with pytest.raises(ValueError, match="id and a type"):
        new_log(tmp_path).append("create_case", "journalist", generated=[{"id": "image"}])


def test_current_versions_keep_dismissed_entities(tmp_path):
    current = small_case(tmp_path).current()
    assert set(current) == {"image", "clue:1@v2"}
    assert current["clue:1@v2"]["status"] == "dismissed"
    assert current["image"]["status"] == "active"


def test_a_dismissed_entity_cannot_be_used_or_revised(tmp_path):
    log = small_case(tmp_path)
    with pytest.raises(ValueError, match="dismissed"):
        log.append("lookup", "rule_code", used=["clue:1@v2"])
    with pytest.raises(ValueError, match="dismissed"):
        log.append("correct_evidence", "journalist",
                   generated=[{"id": "clue:1@v3", "type": "clue", "derived_from": "clue:1@v2"}])
    with pytest.raises(ValueError, match="dismissed"):
        log.append("dismiss_layer", "journalist", invalidated=["clue:1@v2"])


def test_reopened_log_remembers_dismissals(tmp_path):
    log = small_case(tmp_path)
    assert EventLog(log.path).invalidated == {"clue:1@v2"}


# --- plans and attribution ----------------------------------------------------------

GLOBE_PLAN = {"id": "plan:globe_original_v1@3fa2", "prompt_sha256": "3fa2",
              "model": "GLOBE-Qwen2.5VL-7B", "temperature": 0, "seed": 0}


def test_a_plan_can_be_reused_but_not_changed(tmp_path):
    log = small_case(tmp_path)
    log.append("globe_run", "globe", used=["image"], plan=GLOBE_PLAN,
               generated=[{"id": "layer:globe@v1", "type": "layer"}])
    log.append("ai_review", "globe", used=["image"], plan=GLOBE_PLAN,
               generated=[{"id": "review:1", "type": "review"}])
    with pytest.raises(ValueError, match="other attributes"):
        log.append("ai_review", "globe", used=["image"], plan={**GLOBE_PLAN, "seed": 1},
                   generated=[{"id": "review:2", "type": "review"}])
    with pytest.raises(ValueError, match="plan:"):
        log.append("fuse", "rule_code", plan={"id": "parameters"})


def test_accepted_suggestion_is_attributed_to_the_reviewer(tmp_path):
    log = small_case(tmp_path)
    log.append("ai_review", "ai_reviewer", used=["image"],
               generated=[{"id": "review:1", "type": "review"}])
    event = log.append("accept_suggestion", "journalist", used=["review:1"],
                       generated=[{"id": "evidence:1@v1", "type": "external_evidence"}],
                       attributed_to=["ai_reviewer"])
    assert event["agent"] == "journalist" and event["attributed_to"] == ["ai_reviewer"]
    with pytest.raises(ValueError, match="unknown agent"):
        log.append("accept_suggestion", "journalist", attributed_to=["gpt"],
                   generated=[{"id": "evidence:2@v1", "type": "external_evidence"}])
    with pytest.raises(ValueError, match="needs generated"):
        log.append("accept_suggestion", "journalist", attributed_to=["ai_reviewer"])


# --- detecting tampering ------------------------------------------------------------

def test_intact_log_verifies(tmp_path):
    check = verify(small_case(tmp_path).path)
    assert check.ok and check.events == 4 and check.broken_at is None


def test_missing_file_is_an_empty_log(tmp_path):
    assert verify(tmp_path / "none.jsonl").ok
    assert new_log(tmp_path).head() == (0, GENESIS_HASH)


def test_changed_content_is_detected(tmp_path):
    path = small_case(tmp_path).path
    rows = lines(path)
    rows[1] = rows[1].replace("GREEK", "LATIN")
    write_lines(path, rows)
    check = verify(path)
    assert (check.ok, check.broken_at, check.problem) == (False, 2, "content changed after writing")


def test_rehashing_a_changed_line_still_breaks_the_next_one(tmp_path):
    # A forger who also recomputes the changed line's hash breaks the link to line 3.
    path = small_case(tmp_path).path
    rows = lines(path)
    event = json.loads(rows[1])
    event["generated"][0]["value"] = "LATIN"
    event["hash"] = event_hash(event)
    rows[1] = json.dumps(event, ensure_ascii=False)
    write_lines(path, rows)
    check = verify(path)
    assert (check.ok, check.broken_at) == (False, 3)


def test_removed_line_is_detected(tmp_path):
    path = small_case(tmp_path).path
    rows = lines(path)
    write_lines(path, rows[:1] + rows[2:])
    check = verify(path)
    assert (check.ok, check.broken_at) == (False, 2)
    assert "sequence" in check.problem


def test_swapped_lines_are_detected(tmp_path):
    path = small_case(tmp_path).path
    rows = lines(path)
    rows[1], rows[2] = rows[2], rows[1]
    write_lines(path, rows)
    assert verify(path).broken_at == 2


def test_half_written_line_is_detected(tmp_path):
    path = small_case(tmp_path).path
    rows = lines(path)
    rows[-1] = rows[-1][:40]
    write_lines(path, rows)
    check = verify(path)
    assert (check.broken_at, check.problem) == (4, "not valid JSON")


def test_cut_off_end_is_only_seen_through_the_head(tmp_path):
    log = small_case(tmp_path)
    stored_head = log.head()  # what the case database keeps
    write_lines(log.path, lines(log.path)[:-1])
    assert verify(log.path).ok  # the file alone looks fine...
    assert EventLog(log.path).head() != stored_head  # ...the stored head does not match


def test_a_broken_log_cannot_be_extended(tmp_path):
    path = small_case(tmp_path).path
    rows = lines(path)
    write_lines(path, rows[:1] + rows[2:])
    with pytest.raises(ValueError, match="line 2"):
        EventLog(path)
