"""Tests for audit/prov.py: the audit trail is a valid W3C PROV document.

Two independent checks:
- the `prov` package (a separate PROV implementation) reads the PROV-JSON export, with
  every record we expect, and writes it as PROV-N;
- check_constraints() finds no violation of PROV-CONSTRAINTS, and does find each kind of
  violation when one is put in on purpose (so the check is not empty).
"""

import copy
import json

import pytest
from prov.model import (PROV_ASSOCIATION, PROV_ATTRIBUTION, PROV_DERIVATION, PROV_GENERATION,
                        PROV_INVALIDATION, PROV_USAGE, ProvDocument)

from audit.events import EventLog, read_events
from audit.prov import check_constraints, qname, to_prov_json

GLOBE_PLAN = {"id": "plan:globe_original_v1@3fa2", "prompt_sha256": "3fa2",
              "model": "GLOBE-Qwen2.5VL-7B", "temperature": 0, "seed": 0}
PARAMETERS_PLAN = {"id": "plan:parameters@9c1e", "parameter_hash": "9c1e"}


def full_case(tmp_path):
    """One case through every kind of step, with real (increasing) times."""
    log = EventLog(tmp_path / "events.jsonl")
    log.append("create_case", "journalist",
               generated=[{"id": "image", "type": "image", "sha256": "ab" * 32}])
    log.append("enter_claim", "journalist",
               generated=[{"id": "claim@v1", "type": "claim", "label": "Kyiv, UA",
                           "target": "city"}])
    log.append("plonk_run", "plonk", used=["image"],
               plan={"id": "plan:plonk@yfcc", "checkpoint": "PLONK_YFCC", "samples": 1000},
               generated=[{"id": "layer:plonk@v1", "type": "layer"}])
    log.append("globe_run", "globe", used=["image"], plan=GLOBE_PLAN,
               generated=[{"id": "layer:globe@v1", "type": "layer",
                           "prediction": {"country": "GR", "city": "Thessaloniki"}}])
    log.append("enter_clue", "journalist", used=["image"],
               generated=[{"id": "clue:1@v1", "type": "clue", "value": "GREEK",
                           "box": [10, 20, 30, 40], "identifying": True}])
    log.append("correct_evidence", "journalist", used=["clue:1@v1"],
               generated=[{"id": "clue:1@v2", "type": "clue", "derived_from": "clue:1@v1",
                           "value": "CYRILLIC"}], data={"reason": "misread"})
    log.append("ai_review", "ai_reviewer", used=["image", "layer:plonk@v1", "layer:globe@v1"],
               plan={"id": "plan:review_v1@77aa", "prompt_sha256": "77aa"},
               generated=[{"id": "review:1", "type": "review"}],
               data={"context_provided": False})
    log.append("accept_suggestion", "journalist", used=["review:1"],
               generated=[{"id": "evidence:1@v1", "type": "external_evidence",
                           "strength": "weak"}], attributed_to=["ai_reviewer"])
    log.append("dismiss_layer", "journalist", invalidated=["layer:globe@v1"],
               data={"reason": "wrong continent"})
    log.append("fuse", "rule_code", used=["layer:plonk@v1", "clue:1@v2", "evidence:1@v1"],
               plan=PARAMETERS_PLAN, generated=[{"id": "surface:1", "type": "surface"}])
    log.append("evaluate_tree", "rule_code", used=["clue:1@v2", "claim@v1"],
               plan=PARAMETERS_PLAN,
               generated=[{"id": "outcome:1", "type": "outcome", "location": "open"}])
    log.append("final_assessment", "journalist", used=["outcome:1"],
               generated=[{"id": "verdict:1", "type": "verdict", "verdict": "inconclusive",
                           "override_reason": None}])
    return to_prov_json(read_events(log.path))


@pytest.fixture
def doc(tmp_path):
    return full_case(tmp_path)


def parsed(doc) -> ProvDocument:
    return ProvDocument.deserialize(content=json.dumps(doc), format="json")


# --- the prov package reads it ------------------------------------------------------

def test_prov_package_reads_every_record(doc):
    records = parsed(doc).get_records()
    count = lambda kind: sum(1 for r in records if r.get_type() == kind)  # noqa: E731
    assert count(PROV_USAGE) == 14
    assert count(PROV_GENERATION) == 11
    assert count(PROV_ASSOCIATION) == 12
    assert count(PROV_DERIVATION) == 1
    assert count(PROV_ATTRIBUTION) == 1
    assert count(PROV_INVALIDATION) == 1


def test_prov_package_writes_provn(doc):
    # PROV-XML would need the prov[xml] extra (lxml); PROV-N is enough to show the
    # document converts to the standard's own notation.
    provn = parsed(doc).get_provn()
    assert "wasDerivedFrom(" in provn and "wasInvalidatedBy(" in provn
    assert "prov:Revision" in provn and "prov:Plan" in provn
    assert "wasAssociatedWith(hitl:assoc_4; hitl:activity_4, hitl:agent_globe, " \
           "hitl:entity_plan_globe_original_v1_3fa2)" in provn


def test_json_round_trip_through_prov_is_unchanged(doc):
    once = parsed(doc)
    twice = ProvDocument.deserialize(content=once.serialize(format="json"), format="json")
    assert once == twice


def test_agents_have_prov_types(doc):
    provn = " ".join(parsed(doc).get_provn().split())  # PROV-N wraps long records
    assert "agent(hitl:agent_journalist, [prov:type='prov:Person'" in provn
    assert "agent(hitl:agent_globe, [prov:type='prov:SoftwareAgent'" in provn


def test_revision_and_plan_are_linked(doc):
    derivation = next(iter(doc["wasDerivedFrom"].values()))
    assert derivation["prov:generatedEntity"] == qname("entity", "clue:1@v2")
    assert derivation["prov:usedEntity"] == qname("entity", "clue:1@v1")
    assert "prov:usage" in derivation  # the old version was used by the correction
    plans = [a["prov:plan"] for a in doc["wasAssociatedWith"].values() if "prov:plan" in a]
    assert plans.count(qname("entity", PARAMETERS_PLAN["id"])) == 2  # one plan entity, used twice
    assert doc["entity"][qname("entity", PARAMETERS_PLAN["id"])]["prov:type"]["$"] == "prov:Plan"


def test_nested_values_become_json_strings(doc):
    clue = doc["entity"][qname("entity", "clue:1@v1")]
    assert clue["hitl:box"] == "[10, 20, 30, 40]"
    assert clue["hitl:identifying"] == "true"


def test_two_ids_with_the_same_prov_name_are_refused():
    events = [{"seq": 1, "time_utc": "2026-12-14T12:00:00+00:00", "activity": "enter_clue",
               "agent": "journalist", "plan": None, "used": [], "attributed_to": [],
               "invalidated": [], "data": {}, "hash": "x",
               "generated": [{"id": "clue:1", "type": "clue"}, {"id": "clue_1", "type": "clue"}]}]
    with pytest.raises(ValueError, match="same PROV name"):
        to_prov_json(events)


# --- PROV-CONSTRAINTS ---------------------------------------------------------------

def test_the_export_meets_the_constraints(doc):
    assert check_constraints(doc) == []


def first(section: dict) -> dict:
    return section[sorted(section)[0]]


def broken(doc, change) -> list[str]:
    bad = copy.deepcopy(doc)
    change(bad)
    return check_constraints(bad)


def test_detects_usage_before_generation(doc):
    def change(d):
        clue = qname("entity", "clue:1@v1")
        usage = next(u for u in d["used"].values() if u["prov:entity"] == clue)
        usage["prov:time"] = "2000-01-01T00:00:00+00:00"
    problems = broken(doc, change)
    assert any(p.startswith("generation-precedes-usage") for p in problems)


def test_detects_usage_after_invalidation(doc):
    def change(d):
        # A fixed late time, not activity 12's own: on a fast machine events 9 (the
        # dismissal) and 12 can get the same timestamp, and then the usage is not "after".
        d["used"]["_:late"] = {"prov:activity": qname("activity", "12"),
                               "prov:entity": qname("entity", "layer:globe@v1"),
                               "prov:time": "2100-01-01T00:00:00+00:00"}
    assert any(p.startswith("usage-precedes-invalidation") for p in broken(doc, change))


def test_detects_a_reference_to_nothing(doc):
    def change(d):
        first(d["used"])["prov:entity"] = "hitl:entity_ghost"
    assert any(p.startswith("typing") for p in broken(doc, change))


def test_detects_an_id_that_is_entity_and_activity(doc):
    def change(d):
        d["entity"][qname("activity", "1")] = {}
    assert any(p.startswith("entity-activity-disjoint") for p in broken(doc, change))


def test_detects_a_second_generation(doc):
    def change(d):
        d["wasGeneratedBy"]["_:again"] = dict(first(d["wasGeneratedBy"]))
    assert any(p.startswith("unique-generation") for p in broken(doc, change))


def test_detects_a_derivation_cycle(doc):
    def change(d):
        d["wasDerivedFrom"]["_:back"] = {"prov:generatedEntity": qname("entity", "clue:1@v1"),
                                         "prov:usedEntity": qname("entity", "clue:1@v2")}
    problems = broken(doc, change)
    assert any(p.startswith("impossible cycle") for p in problems)


def test_detects_activity_ending_before_it_starts(doc):
    def change(d):
        first(d["activity"])["prov:endTime"] = "2000-01-01T00:00:00+00:00"
    assert any(p.startswith("start-precedes-end") for p in broken(doc, change))


def test_detects_generation_outside_its_activity(doc):
    def change(d):
        first(d["wasGeneratedBy"])["prov:time"] = "2099-01-01T00:00:00+00:00"
    assert any(p.startswith("generation-within-activity") for p in broken(doc, change))
