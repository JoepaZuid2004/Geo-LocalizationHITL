"""The audit trail as a W3C PROV document, and a check of the PROV constraints.

Two W3C recommendations (30 April 2013) are involved:

- PROV-DM / PROV-JSON: the data model and its JSON serialisation. to_prov_json() turns a
  case's events.jsonl into a PROV-JSON document. The tests read it back with the `prov`
  package (an independent implementation), which also writes it as PROV-N.
- PROV-CONSTRAINTS: the rules a valid PROV document must follow. `prov` does not check
  them, so check_constraints() does, for the rules that can apply to this log (see its
  docstring). It reads only the PROV-JSON document, not the log, so it checks the export
  itself rather than trusting the code that wrote it.

Mapping (one log event = one PROV activity):
    event                     -> activity, prov:type hitl:<activity name>, start = end = time
    event.agent               -> wasAssociatedWith (with hadPlan if the event has a plan)
    event.plan                -> entity with prov:type prov:Plan
    event.used                -> used
    event.generated           -> entity + wasGeneratedBy
    entity.derived_from       -> wasDerivedFrom with prov:type prov:Revision
    event.attributed_to       -> wasAttributedTo, for every generated entity
    event.invalidated         -> wasInvalidatedBy
    the five agents           -> agent, prov:type prov:Person or prov:SoftwareAgent
"""

import json
import re
from datetime import datetime

from audit.events import AGENTS

NAMESPACE = {"hitl": "urn:geo-localization-hitl:"}


def qname(kind: str, log_id: str) -> str:
    """A PROV qualified name for a log id: "clue:3@v2" -> "hitl:entity_clue_3_v2".

    Relation records get names too ("hitl:gen_6_0"), not blank nodes: a derivation
    points to its generation and usage records by name, which PROV-JSON only allows for
    qualified names.

    Only letters, digits, "_", "-" and "." are kept, which are valid in every PROV
    serialisation; the original id is kept as the attribute hitl:log_id.
    """
    return f"hitl:{kind}_" + re.sub(r"[^A-Za-z0-9_.-]", "_", log_id)


def literal(value):
    """An attribute value: JSON strings and numbers as they are, anything else (lists,
    dicts, booleans) as a JSON string, because PROV attribute values are literals."""
    if isinstance(value, str) or (isinstance(value, (int, float)) and not isinstance(value, bool)):
        return value
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def qualified(name: str) -> dict:
    """A value that is itself a qualified name, e.g. prov:Person."""
    return {"$": name, "type": "prov:QUALIFIED_NAME"}


def attributes(content: dict, skip: tuple[str, ...]) -> dict:
    return {f"hitl:{key}": literal(value) for key, value in sorted(content.items())
            if key not in skip and value is not None}


def to_prov_json(events: list[dict]) -> dict:
    """The PROV-JSON document of one case's events (read with audit.events.read_events)."""
    doc = {"prefix": dict(NAMESPACE), "entity": {}, "activity": {}, "agent": {},
           "used": {}, "wasGeneratedBy": {}, "wasAssociatedWith": {}, "wasAttributedTo": {},
           "wasDerivedFrom": {}, "wasInvalidatedBy": {}}
    names: dict[str, str] = {}  # qualified name -> log id, to catch two ids mapping to one

    def name_of(kind: str, log_id: str) -> str:
        name = qname(kind, log_id)
        if names.setdefault(name, log_id) != log_id:
            raise ValueError(f"{log_id!r} and {names[name]!r} give the same PROV name")
        return name

    for agent, agent_type in sorted(AGENTS.items()):
        doc["agent"][name_of("agent", agent)] = {"prov:type": qualified(agent_type),
                                                 "hitl:log_id": agent}

    for event in events:
        seq, time = event["seq"], event["time_utc"]
        activity = name_of("activity", str(seq))
        doc["activity"][activity] = {
            "prov:type": qualified(f"hitl:{event['activity']}"),
            "prov:startTime": time, "prov:endTime": time,
            "hitl:log_id": str(seq), "hitl:hash": event["hash"],
            **({"hitl:data": literal(event["data"])} if event["data"] else {}),
        }

        association = {"prov:activity": activity,
                       "prov:agent": name_of("agent", event["agent"])}
        if event["plan"]:
            plan = name_of("entity", event["plan"]["id"])
            if plan not in doc["entity"]:
                doc["entity"][plan] = {"prov:type": qualified("prov:Plan"),
                                       "hitl:log_id": event["plan"]["id"],
                                       **attributes(event["plan"], skip=("id",))}
            association["prov:plan"] = plan
        doc["wasAssociatedWith"][f"hitl:assoc_{seq}"] = association

        usages = {}
        for i, used in enumerate(event["used"]):
            usage_id = f"hitl:use_{seq}_{i}"
            usages[used] = usage_id
            doc["used"][usage_id] = {"prov:activity": activity,
                                     "prov:entity": name_of("entity", used), "prov:time": time}

        for i, entity in enumerate(event["generated"]):
            name = name_of("entity", entity["id"])
            doc["entity"][name] = {"hitl:log_id": entity["id"],
                                   **attributes(entity, skip=("id",))}
            generation_id = f"hitl:gen_{seq}_{i}"
            doc["wasGeneratedBy"][generation_id] = {"prov:entity": name,
                                                    "prov:activity": activity,
                                                    "prov:time": time}
            if entity.get("derived_from"):
                derivation = {"prov:generatedEntity": name,
                              "prov:usedEntity": name_of("entity", entity["derived_from"]),
                              "prov:activity": activity, "prov:generation": generation_id,
                              "prov:type": qualified("prov:Revision")}
                if entity["derived_from"] in usages:
                    derivation["prov:usage"] = usages[entity["derived_from"]]
                doc["wasDerivedFrom"][f"hitl:der_{seq}_{i}"] = derivation
            for j, agent in enumerate(event["attributed_to"]):
                doc["wasAttributedTo"][f"hitl:attr_{seq}_{i}_{j}"] = {
                    "prov:entity": name, "prov:agent": name_of("agent", agent)}

        for i, ended in enumerate(event["invalidated"]):
            doc["wasInvalidatedBy"][f"hitl:inv_{seq}_{i}"] = {
                "prov:entity": name_of("entity", ended), "prov:activity": activity,
                "prov:time": time}

    return {key: value for key, value in doc.items() if value}  # PROV-JSON omits empty sections


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def check_constraints(doc: dict) -> list[str]:
    """Violations of the PROV-CONSTRAINTS rules that can apply to this log; [] if none.

    Checked (names as in PROV-CONSTRAINTS, section numbers of the 2013 recommendation):
    - typing (5.3, constraint 50): every relation points to a declared element of the
      right kind (used: activity + entity; wasAssociatedWith: activity + agent, plan an
      entity; wasAttributedTo: entity + agent; ...);
    - entity-activity-disjoint (5.4, constraint 55): no id is both entity and activity;
    - unique-generation and unique-invalidation (5.1, constraints 24-25), here
      strengthened to: an entity is generated at most once and invalidated at most once;
    - event ordering (5.2): start-precedes-end, usage- and generation-within-activity,
      generation-precedes-usage, generation-precedes-invalidation, usage-precedes-
      invalidation, derivation-usage-generation-ordering and derivation-generation-
      generation-ordering, compared by time (equal times are allowed, as PROV's
      "precedes" is not strict);
    - strict precedence has no cycles (5.4): derivations form no cycle.

    Not applicable: constraints on collections, bundles, specialization/alternate,
    wasStartedBy/wasEndedBy, delegation and communication, which the log does not use.
    Agents have no start or end in the log, so association and attribution ordering
    hold trivially.
    """
    problems = []
    entities, activities, agents = (doc.get(k, {}) for k in ("entity", "activity", "agent"))

    def expect(kind: str, ident, where: str) -> None:
        table = {"entity": entities, "activity": activities, "agent": agents}[kind]
        if ident not in table:
            problems.append(f"typing: {where} refers to {ident!r}, not a declared {kind}")

    for ident in set(entities) & set(activities):
        problems.append(f"entity-activity-disjoint: {ident!r} is both")

    for ident, act in activities.items():
        if _time(act["prov:startTime"]) > _time(act["prov:endTime"]):
            problems.append(f"start-precedes-end: {ident}")

    generated_at, invalidated_at = {}, {}
    for rel, record in doc.get("wasGeneratedBy", {}).items():
        expect("entity", record["prov:entity"], rel)
        expect("activity", record["prov:activity"], rel)
        if record["prov:entity"] in generated_at:
            problems.append(f"unique-generation: {record['prov:entity']} generated twice")
        generated_at[record["prov:entity"]] = record
    for rel, record in doc.get("wasInvalidatedBy", {}).items():
        expect("entity", record["prov:entity"], rel)
        expect("activity", record["prov:activity"], rel)
        if record["prov:entity"] in invalidated_at:
            problems.append(f"unique-invalidation: {record['prov:entity']} invalidated twice")
        invalidated_at[record["prov:entity"]] = record

    def within(rel: str, record: dict, label: str) -> None:
        act = activities.get(record["prov:activity"])
        if act and not (_time(act["prov:startTime"]) <= _time(record["prov:time"])
                        <= _time(act["prov:endTime"])):
            problems.append(f"{label}-within-activity: {rel}")

    for rel, record in doc.get("wasGeneratedBy", {}).items():
        within(rel, record, "generation")
    for rel, record in doc.get("used", {}).items():
        expect("activity", record["prov:activity"], rel)
        expect("entity", record["prov:entity"], rel)
        within(rel, record, "usage")
        entity, t = record["prov:entity"], _time(record["prov:time"])
        if entity in generated_at and _time(generated_at[entity]["prov:time"]) > t:
            problems.append(f"generation-precedes-usage: {rel}")
        if entity in invalidated_at and t > _time(invalidated_at[entity]["prov:time"]):
            problems.append(f"usage-precedes-invalidation: {rel}")
    for rel, record in doc.get("wasInvalidatedBy", {}).items():
        entity = record["prov:entity"]
        if entity in generated_at and \
                _time(generated_at[entity]["prov:time"]) > _time(record["prov:time"]):
            problems.append(f"generation-precedes-invalidation: {rel}")

    for rel, record in doc.get("wasAssociatedWith", {}).items():
        expect("activity", record["prov:activity"], rel)
        expect("agent", record["prov:agent"], rel)
        if "prov:plan" in record:
            expect("entity", record["prov:plan"], rel)
    for rel, record in doc.get("wasAttributedTo", {}).items():
        expect("entity", record["prov:entity"], rel)
        expect("agent", record["prov:agent"], rel)

    sources: dict[str, set[str]] = {}
    usage_records = doc.get("used", {})
    for rel, record in doc.get("wasDerivedFrom", {}).items():
        new, old = record["prov:generatedEntity"], record["prov:usedEntity"]
        expect("entity", new, rel)
        expect("entity", old, rel)
        if "prov:activity" in record:
            expect("activity", record["prov:activity"], rel)
        sources.setdefault(new, set()).add(old)
        if new in generated_at and old in generated_at and \
                _time(generated_at[old]["prov:time"]) > _time(generated_at[new]["prov:time"]):
            problems.append(f"derivation-generation-generation-ordering: {rel}")
        usage = usage_records.get(record.get("prov:usage"))
        if usage and new in generated_at and \
                _time(usage["prov:time"]) > _time(generated_at[new]["prov:time"]):
            problems.append(f"derivation-usage-generation-ordering: {rel}")

    # Derivation is strict precedence: following derived-from links must never come back.
    def reaches(start: str, target: str, seen: set[str]) -> bool:
        for source in sources.get(start, ()):
            if source == target or (source not in seen and
                                    reaches(source, target, seen | {source})):
                return True
        return False

    for entity in sources:
        if reaches(entity, entity, set()):
            problems.append(f"impossible cycle: {entity} is derived from itself")
    return problems
