"""The audit trail of one case in the interface: every step, the chain check, downloads.

The log itself is <case_dir>/<case_id>/events.jsonl (audit/events.py); this module only
reads it. Each step is shown in plain words ("clue: script GREEK") so a journalist can
follow it; the full event and the files are one click away for anyone who wants to check.
"""

import json
from dataclasses import dataclass

import streamlit as st

from audit.events import read_events, verify
from audit.prov import check_constraints, to_prov_json
from cases.database import CaseDatabase

STEP_WORDS = {
    "create_case": "case created", "enter_claim": "claim and precision entered",
    "plonk_run": "PLONK prediction", "globe_run": "GLOBE prediction",
    "ai_review": "AI review", "message_reviewer": "message to the reviewer",
    "accept_suggestion": "reviewer suggestion accepted", "enter_clue": "clue entered",
    "lookup": "clue looked up", "add_evidence": "evidence added",
    "correct_evidence": "evidence corrected", "dismiss_layer": "layer dismissed",
    "fuse": "search map made", "propose_candidates": "candidate areas proposed",
    "evaluate_tree": "decision tree run", "final_assessment": "final verdict",
}
AGENT_WORDS = {"journalist": "journalist", "plonk": "PLONK", "globe": "GLOBE",
               "ai_reviewer": "AI reviewer", "rule_code": "rule code"}


def short(text: str, limit: int = 80) -> str:
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def entity_summary(entity: dict) -> str:
    """One entity in plain words; unknown types fall back to their id."""
    kind = entity.get("type")
    if kind == "image":
        return f"image {entity['file']} (SHA-256 {entity['sha256'][:12]}…)"
    if kind == "context":
        return f"context: {short(entity['text']) or '(empty)'}"
    if kind == "claim":
        claim = f"claim: {entity['label']}" if entity.get("kind") else "no claim"
        return f"{claim}; needed precision: {entity['target']}"
    if kind == "layer" and entity["id"].startswith("layer:plonk"):
        where = f"in {entity['country']}" if entity.get("country") else "at sea"
        return f"PLONK: {entity['samples']} samples, most likely point {where}"
    if kind == "layer" and entity["id"].startswith("layer:globe"):
        return f"GLOBE: {entity.get('city') or 'no city'}, {entity.get('country')}"
    if kind == "search_map":
        return (f"search map: {entity['cells_50']} cells in the 50% region, "
                f"{entity['cells_90']} in the 90% region")
    if kind == "candidate_areas":
        return "candidates: " + "; ".join(f"{c['rank']}. {c['label']}" for c in entity["shown"])
    if kind == "outcome":
        tree = entity["tree"]
        claim = f", claim {tree['claim_verdict']}" if tree.get("claim_verdict") else ""
        return f"outcome: {tree['location']}{claim} ({tree['reason']}, rule {tree['location_rule']})"
    if kind == "clue":
        text = f' "{entity["text"]}"' if entity.get("text") else ""
        box = ", box marked" if entity.get("box") else ""
        return f"clue: {entity['clue_type']} {entity['value']}{text}{box}"
    if kind == "lookup_result":
        if not entity.get("match"):
            return "lookup: no match (clue left out)"
        identifying = ", identifying" if entity.get("identifying") else ""
        return f"lookup: fits {len(entity.get('compatible', []))} countries{identifying}"
    if kind == "external_evidence":
        note = f": {short(entity['note'])}" if entity.get("note") else ""
        return (f"{entity['kind'].replace('_', ' ')}, {entity['strength']}, "
                f"via {entity['source']}{note}")
    if kind == "message":
        return f"message: {short(entity['text'])}"
    if kind == "verdict":
        claim = f", claim {entity['claim']}" if entity.get("claim") else ""
        override = f" (override: {entity['override_reason']})" if entity.get("override_reason") else ""
        return f"verdict: {entity['location']}{claim}{override}"
    return entity.get("id", "?")


def event_rows(events: list[dict]) -> list[dict]:
    """One table row per event, in plain words."""
    rows = []
    for event in events:
        what = [entity_summary(entity) for entity in event["generated"]]
        reason = event["data"].get("reason")
        if event["activity"] == "dismiss_layer":
            what.append(f"dismissed {event['data']['layer']}: {reason}")
        elif reason:
            what.append(f"reason: {reason}")
        rows.append({"#": event["seq"],
                     "time (UTC)": event["time_utc"][:19].replace("T", " "),
                     "step": STEP_WORDS.get(event["activity"], event["activity"]),
                     "by": AGENT_WORDS.get(event["agent"], event["agent"]),
                     "what": "; ".join(what),
                     "used": ", ".join(event["used"])})
    return rows


@dataclass(frozen=True)
class LogCheck:
    ok: bool
    message: str


def check_log(db: CaseDatabase, case_id: str) -> LogCheck:
    """Is the case's log intact, and does it still hold the head the database stored?

    Read-only, unlike CaseDatabase.open_log, which also brings the row up to date: a
    view must not change what it shows.
    """
    row = db.get(case_id)
    path = db.case_dir / row.events_path
    chain = verify(path)
    if not chain.ok:
        return LogCheck(False, f"Broken at line {chain.broken_at}: {chain.problem}.")
    if chain.events < row.event_count:
        return LogCheck(False, f"The database expects {row.event_count} steps, the log has "
                               f"only {chain.events}: lines were removed at the end.")
    if row.event_count and read_events(path)[row.event_count - 1]["hash"] != row.last_hash:
        return LogCheck(False, f"Step {row.event_count} is not the one the database stored.")
    ahead = chain.events - row.event_count
    extra = f" ({ahead} newer step(s) not yet in the database)" if ahead else ""
    return LogCheck(True, f"Intact: {chain.events} steps, hash chain unbroken, matches the "
                          f"database{extra}. Last hash {chain.last_hash[:16]}…")


def prov_export(events: list[dict]) -> tuple[str, list[str]]:
    """The PROV-JSON text of the case and its PROV-CONSTRAINTS violations ([] if none)."""
    doc = to_prov_json(events)
    return json.dumps(doc, indent=2, ensure_ascii=False), check_constraints(doc)


def audit_panel(db: CaseDatabase, case_id: str) -> None:
    """The audit trail section at the bottom of a case."""
    path = db.case_dir / db.get(case_id).events_path
    check = check_log(db, case_id)
    with st.expander("Audit trail: every step of this case", expanded=False):
        (st.success if check.ok else st.error)(check.message)
        if not check.ok:
            return  # a damaged log is not shown as if it were true
        events = read_events(path)
        st.dataframe(event_rows(events), hide_index=True, width="stretch")
        number = st.selectbox("Show one step in full", [e["seq"] for e in events],
                              index=len(events) - 1, key=f"audit_step_{case_id}")
        st.json(events[number - 1], expanded=False)
        prov_text, violations = prov_export(events)
        st.caption("PROV check: " + ("no violations of the PROV constraints" if not violations
                                     else "; ".join(violations)))
        left, right = st.columns(2)
        left.download_button("Download events.jsonl", path.read_bytes(),
                             file_name=f"{case_id}_events.jsonl", mime="application/x-ndjson",
                             key=f"dl_events_{case_id}")
        right.download_button("Download PROV-JSON", prov_text,
                              file_name=f"{case_id}_prov.json", mime="application/json",
                              key=f"dl_prov_{case_id}")
