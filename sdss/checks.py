"""Check requests: what the journalist is asked to check for each candidate area.

The text is a fixed template, filled in by code, so the same candidate always gets the
same request (the AI reviewer passes these on and may add its own suggestions, which
are hints). Each request lists the tools from data/tools.json that fit its kinds of check.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from sdss.candidates import Candidate

REPO = Path(__file__).resolve().parent.parent
TOOLS_FILE = REPO / "data" / "tools.json"

# One template for every candidate: compare what is visible in the image with what is
# there in reality. Street level first (roads, signs, buildings), satellite for the
# layout of roads, fields and terrain.
CHECK_TEMPLATE = ("Check around {label}: compare the road, buildings, vegetation and "
                  "terrain in the image with street-level and satellite imagery.")
CHECK_KINDS = ["street_level", "satellite"]


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    url: str
    checks: list[str]


@dataclass(frozen=True)
class CheckRequest:
    """A fixed check request for one candidate."""

    candidate_rank: int
    text: str
    point: tuple[float, float]  # (lat, lon) the journalist can copy
    tools: list[Tool]


def load_tools(path: Path = TOOLS_FILE) -> list[Tool]:
    """The tool list, in file order."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Tool(**tool) for tool in data["tools"]]


def check_request(candidate: Candidate, tools: list[Tool],
                  country_names: dict[str, str] | None = None) -> CheckRequest:
    """The check request for one candidate, with the tools that fit it.

    country_names (ISO-2 -> name) makes "Athens, Greece" instead of "Athens, GR".
    """
    fitting = [tool for tool in tools if any(kind in tool.checks for kind in CHECK_KINDS)]
    return CheckRequest(candidate_rank=candidate.rank,
                        text=CHECK_TEMPLATE.format(label=candidate.label_with(country_names or {})),
                        point=candidate.point, tools=fitting)
