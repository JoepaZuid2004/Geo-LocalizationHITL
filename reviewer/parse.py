"""Split the AI reviewer's answer into its sections and suggested evidence items.

The prompt (prompts/reviewer_v1.txt) asks for five fixed sections and a fixed line format
for each suggested item. The model does not always keep to it, so nothing here guesses:
a line that cannot be read as an item is kept as text ("unreadable") and shown as such,
and a strength other than weak or moderate is never passed on (only the journalist may
set strong).
"""

import re
from dataclasses import dataclass, field

SECTIONS = ["Known so far", "Possibly overlooked", "Suggested evidence", "Next check",
            "Best guess"]
# From reviewer_v2 on, the answer starts with a reply to the journalist's last message.
# Optional, so answers to reviewer_v1 still parse.
ANSWER_SECTION = "Answer to the journalist"
SUGGESTION_KINDS = {"location match": "location_match", "area ruled out": "area_ruled_out",
                    "supporting region": "supporting_region"}
SUGGESTION_STRENGTHS = ("weak", "moderate")
ITEM_FIELDS = ("type", "place", "strength", "feature", "check")


@dataclass(frozen=True)
class Suggestion:
    """One suggested evidence item, as the reviewer wrote it.

    kind:     one of clues.evidence.KINDS.
    place:    the place, region or country name, e.g. "Alsace, France".
    strength: "weak" or "moderate".
    feature:  the visible feature it rests on.
    check:    how the journalist could confirm it.
    """

    kind: str
    place: str
    strength: str
    feature: str
    check: str


@dataclass(frozen=True)
class NextCheck:
    area: str   # e.g. "Fujairah, United Arab Emirates"; "" if the line is missing
    tool: str
    why: str


@dataclass(frozen=True)
class Review:
    """The parsed answer. sections_ok: all five required headings, in order (and the
    answer to the journalist, if there, before them). answer_to_journalist: "" if there
    is none or there was no message."""

    known: str
    overlooked: list[str]
    suggestions: list[Suggestion]
    unreadable: list[str]
    next_check: NextCheck
    best_guess: str
    sections_ok: bool
    missing_sections: list[str] = field(default_factory=list)
    answer_to_journalist: str = ""


def strip_thought(text: str) -> str:
    """Remove Gemma 4's empty thought block, which it writes even with thinking off."""
    return re.sub(r"<\|channel>thought.*?<channel\|>", "", text, flags=re.DOTALL).strip()


def split_sections(text: str) -> tuple[dict[str, str], list[str], bool]:
    """Heading -> body text, the missing headings, and whether all are there in order."""
    positions = {}
    for name in [ANSWER_SECTION, *SECTIONS]:
        match = re.search(rf"^##\s*{re.escape(name)}\s*$", text,
                          flags=re.MULTILINE | re.IGNORECASE)
        if match:
            positions[name] = match
    missing = [name for name in SECTIONS if name not in positions]
    found = sorted(positions.items(), key=lambda item: item[1].start())
    order = [name for name, _ in found]
    in_order = not missing and [n for n in order if n != ANSWER_SECTION] == SECTIONS \
        and (ANSWER_SECTION not in order or order[0] == ANSWER_SECTION)
    bodies = {}
    for i, (name, match) in enumerate(found):
        end = found[i + 1][1].start() if i + 1 < len(found) else len(text)
        bodies[name] = text[match.end():end].strip()
    return bodies, missing, in_order


def bullet_lines(body: str) -> list[str]:
    """The "- ..." lines of a section, without the dash; "None" counts as no line."""
    lines = [line.strip()[1:].strip() for line in body.splitlines()
             if line.strip().startswith("-")]
    return [line for line in lines if line.rstrip(".").lower() != "none"]


def parse_suggestion(line: str) -> Suggestion | None:
    """"type: ... | place: ... | strength: ... | feature: ... | check: ..." or None."""
    fields = {}
    for part in line.split("|"):
        key, sep, value = part.partition(":")
        if sep:
            fields[key.strip().lower()] = value.strip()
    if any(not fields.get(name) for name in ITEM_FIELDS):
        return None
    kind = SUGGESTION_KINDS.get(fields["type"].lower())
    strength = fields["strength"].lower()
    if kind is None or strength not in SUGGESTION_STRENGTHS:
        return None
    return Suggestion(kind, fields["place"], strength, fields["feature"],
                      fields["check"].rstrip("."))


def labelled(body: str, label: str) -> str:
    """The text after "Label:" on its own line, or ""."""
    match = re.search(rf"^{label}:\s*(.+)$", body, flags=re.MULTILINE | re.IGNORECASE)
    return match.group(1).strip() if match else ""


def parse_review(text: str) -> Review:
    """The reviewer's answer as a Review; never raises on a badly formatted answer."""
    bodies, missing, in_order = split_sections(strip_thought(text))
    suggestions, unreadable = [], []
    for line in bullet_lines(bodies.get("Suggested evidence", "")):
        item = parse_suggestion(line)
        if item is None:
            unreadable.append(line)
        else:
            suggestions.append(item)
    next_body = bodies.get("Next check", "")
    reply = bodies.get(ANSWER_SECTION, "")
    if reply.lstrip("- ").rstrip(".").lower() == "no message":
        reply = ""
    return Review(
        answer_to_journalist=reply,
        known=bodies.get("Known so far", ""),
        overlooked=bullet_lines(bodies.get("Possibly overlooked", "")),
        suggestions=suggestions,
        unreadable=unreadable,
        next_check=NextCheck(labelled(next_body, "Area to check"), labelled(next_body, "Tool"),
                             labelled(next_body, "Why")),
        best_guess=bodies.get("Best guess", ""),
        sections_ok=in_order,
        missing_sections=missing,
    )
