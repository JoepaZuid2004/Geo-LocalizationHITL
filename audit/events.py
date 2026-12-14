"""The event log of one case: events.jsonl, append-only, with a hash chain.

Every step of a case is one event, one JSON object per line (CLAUDE.md, Audit trail).
Each event is one W3C PROV activity with everything PROV says about it
(audit/prov.py turns the log into a PROV-JSON document):

- activity:      what happened (enter_clue, fuse, evaluate_tree, ...), with its time;
- agent:         who did it (wasAssociatedWith): the journalist (a prov:Person) or a
                 software agent (PLONK, GLOBE, the AI reviewer, rule code);
- plan:          the instructions the agent followed (hadPlan): a prompt or a parameter
                 set, identified by its hash, e.g. "plan:globe_original_v1@3fa2...";
- used:          existing entities the activity used;
- generated:     new entities (wasGeneratedBy); "derived_from" makes one a revision of
                 an older version (wasDerivedFrom, prov:Revision);
- attributed_to: agents the new entities are also attributed to (wasAttributedTo), e.g.
                 an accepted reviewer suggestion: done by the journalist, attributed to
                 the AI reviewer;
- invalidated:   entities the activity ended (wasInvalidatedBy): a dismissed layer.

Nothing is ever overwritten: entity ids carry their version ("clue:3@v2"), the log
refuses an id that exists already, and an invalidated (dismissed) entity cannot be used
again. These rules also keep the log within the PROV constraints (see audit/prov.py).

Hash chain: each event stores the SHA-256 of the event before it ("prev_hash") and its
own hash over all its other fields. Changing, removing or swapping a line breaks the chain
from that line on, and verify() names the first broken line. Removing lines at the very
end cannot be seen from the file alone, so the case database also stores the number of
events and the last hash (see head()).
"""

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ACTIVITIES = frozenset({
    "create_case", "plonk_run", "globe_run", "enter_claim", "ai_review", "message_reviewer",
    "accept_suggestion", "enter_clue", "lookup", "add_evidence", "correct_evidence",
    "dismiss_layer", "fuse", "propose_candidates", "evaluate_tree", "final_assessment",
})
# Agent -> PROV agent type.
AGENTS = {
    "journalist": "prov:Person",
    "plonk": "prov:SoftwareAgent",
    "globe": "prov:SoftwareAgent",
    "ai_reviewer": "prov:SoftwareAgent",
    "rule_code": "prov:SoftwareAgent",
}

GENESIS_HASH = "0" * 64  # the "previous hash" of the first event


def canonical(obj) -> str:
    """One fixed JSON text for an object: sorted keys, no spaces, unicode kept.

    The hash must not depend on key order or formatting, or the same event could hash
    differently on two machines.
    """
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def event_hash(event: dict) -> str:
    """SHA-256 over every field of the event except "hash" itself."""
    body = {key: value for key, value in event.items() if key != "hash"}
    return hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()


def utc_now() -> str:
    # Microseconds, so the times of quick successive events still tell their order.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class Verification:
    """Result of verify().

    ok:         True if every line is intact and in order.
    events:     number of lines read.
    broken_at:  first broken line (1-based), or None.
    problem:    what is wrong with it.
    last_hash:  hash of the last intact event (GENESIS_HASH for an empty log).
    """

    ok: bool
    events: int
    broken_at: int | None = None
    problem: str = ""
    last_hash: str = GENESIS_HASH


def verify(path: Path) -> Verification:
    """Check the whole chain: every line parses, numbers run 1, 2, 3, ..., every event
    points to the hash of the one before it, and every stored hash is correct."""
    previous, count = GENESIS_HASH, 0
    if not path.exists():
        return Verification(True, 0)
    with path.open(encoding="utf-8") as f:
        for number, line in enumerate(f, start=1):
            count = number
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return Verification(False, count, number, "not valid JSON", previous)
            if event.get("seq") != number:
                return Verification(False, count, number,
                                    f"sequence number {event.get('seq')}, expected {number}",
                                    previous)
            if event.get("prev_hash") != previous:
                return Verification(False, count, number,
                                    "previous hash does not match the line before", previous)
            if event.get("hash") != event_hash(event):
                return Verification(False, count, number, "content changed after writing",
                                    previous)
            previous = event["hash"]
    return Verification(True, count, last_hash=previous)


def read_events(path: Path) -> list[dict]:
    """All events, after checking the chain; a broken chain raises ValueError."""
    check = verify(path)
    if not check.ok:
        raise ValueError(f"{path}: line {check.broken_at}: {check.problem}")
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


class EventLog:
    """Appends events to one case's events.jsonl.

    Opening a log reads and verifies the whole file, so new events are never chained
    onto a damaged log.
    """

    def __init__(self, path: Path, clock=utc_now) -> None:
        self.path = Path(path)
        self.clock = clock  # replaceable in tests, so times are fixed
        self.count, self.last_hash = 0, GENESIS_HASH
        self.entities: dict[str, dict] = {}
        self.plans: dict[str, dict] = {}
        self.invalidated: set[str] = set()
        for event in read_events(self.path):
            self._remember(event)

    def head(self) -> tuple[int, str]:
        """(number of events, hash of the last one): stored in the case database, so a
        log cut short at the end is noticed too."""
        return self.count, self.last_hash

    def append(self, activity: str, agent: str, used: list[str] | None = None,
               generated: list[dict] | None = None, data: dict | None = None,
               plan: dict | None = None, attributed_to: list[str] | None = None,
               invalidated: list[str] | None = None) -> dict:
        """Write one event and return it.

        used:          ids of existing entities the activity used.
        generated:     new entities, each a dict with at least "id" and "type"; an optional
                       "derived_from" names the older version it revises. Other keys are
                       the entity's content.
        data:          anything else worth recording (settings, the journalist's note).
        plan:          the plan the agent followed: a dict with an "id" starting with
                       "plan:" (include a hash, so a changed prompt is a new plan) and its
                       attributes. A plan id used again must have the same attributes.
        attributed_to: agents the generated entities are attributed to.
        invalidated:   ids of entities this activity ends (dismissed).
        """
        event = {
            "seq": self.count + 1,
            "time_utc": self.clock(),
            "activity": activity,
            "agent": agent,
            "plan": dict(plan) if plan else None,
            "used": list(used or []),
            "generated": [dict(entity) for entity in generated or []],
            "attributed_to": list(attributed_to or []),
            "invalidated": list(invalidated or []),
            "data": dict(data or {}),
            "prev_hash": self.last_hash,
        }
        self._check(event)
        event["hash"] = event_hash(event)

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(canonical(event) + "\n")
            f.flush()
            os.fsync(f.fileno())  # on disk before we report success
        self._remember(event)
        return event

    def current(self) -> dict[str, dict]:
        """The latest version of every entity (those no other version revises), with a
        "status": "dismissed" if invalidated, else "active". Dismissed ones stay listed,
        because the audit trail keeps them."""
        revised = {e["derived_from"] for e in self.entities.values() if e.get("derived_from")}
        return {entity_id: {**entity,
                            "status": "dismissed" if entity_id in self.invalidated else "active"}
                for entity_id, entity in self.entities.items() if entity_id not in revised}

    def _remember(self, event: dict) -> None:
        self.count, self.last_hash = event["seq"], event["hash"]
        for entity in event["generated"]:
            self.entities[entity["id"]] = entity
        if event["plan"]:
            self.plans[event["plan"]["id"]] = event["plan"]
        self.invalidated.update(event["invalidated"])

    def _check(self, event: dict) -> None:
        """Refuse anything that would overwrite history or break a PROV constraint."""
        if event["activity"] not in ACTIVITIES:
            raise ValueError(f"unknown activity: {event['activity']!r}")
        for agent in [event["agent"], *event["attributed_to"]]:
            if agent not in AGENTS:
                raise ValueError(f"unknown agent: {agent!r}")
        if event["attributed_to"] and not event["generated"]:
            raise ValueError("attributed_to needs generated entities")

        plan = event["plan"]
        if plan is not None:
            if not str(plan.get("id", "")).startswith("plan:"):
                raise ValueError("a plan id must start with 'plan:'")
            if plan["id"] in self.plans and self.plans[plan["id"]] != plan:
                raise ValueError(f"plan {plan['id']!r} exists with other attributes: "
                                 "a changed plan needs a new id")
            if plan["id"] in self.entities:
                raise ValueError(f"{plan['id']!r} is already an entity")

        # Earlier entities this event refers to must exist and must not be dismissed:
        # PROV allows no use of an entity after its invalidation.
        derived = [e["derived_from"] for e in event["generated"] if e.get("derived_from")]
        for entity_id in [*event["used"], *derived, *event["invalidated"]]:
            if entity_id not in self.entities:
                raise ValueError(f"entity {entity_id!r} does not exist")
            if entity_id in self.invalidated:
                raise ValueError(f"entity {entity_id!r} was dismissed and cannot be used")

        new_ids = set()
        for entity in event["generated"]:
            entity_id = entity.get("id")
            if not entity_id or not entity.get("type"):
                raise ValueError("a generated entity needs an id and a type")
            if entity_id in self.entities or entity_id in new_ids or entity_id in self.plans:
                raise ValueError(f"entity {entity_id!r} exists already; nothing is "
                                 "overwritten: generate a new version with derived_from")
            if entity_id.startswith("plan:"):
                raise ValueError("'plan:' ids are for plans")
            new_ids.add(entity_id)
