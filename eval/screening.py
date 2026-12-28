"""Screening logic (eval/sampling_protocol.md §4 and §10): which image comes next, quotas,
the country cap and the append-only log. The browser page is in eval/screening_app.py.

Rules implemented here:
- Continents are screened one after another (CONTINENTS order), each in its fixed
  random screening order, until QUOTA images are accepted.
- An image the annotator accepts from a country that already has COUNTRY_CAP accepted
  images is recorded as COUNTRY_CAP. The annotator is never told, so the screen reveals
  nothing about the country (§4.8).
- Every decision is one new row in the log; nothing is ever changed or removed. A
  mistake is corrected by a new row for the same image (§10); the last row counts.
  Only the most recent image can be corrected: a correction further back could change
  which later images hit the country cap.
- If a continent runs out of images before its quota, the tool moves on to the next
  continent and reports the shortfall; lifting the cap (§4.3) is a separate step.
"""

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# The test screening's values (§4.1). The loop validation set uses smaller ones (§3,
# "Loop validation set"), passed to Screening.
QUOTA = 25
COUNTRY_CAP = 5
CONTINENTS = ("AF", "AS", "EU", "NA", "OC", "SA")
KEYS = {"a": "ACCEPT", "n": "NO_CLUE", "b": "BLUR", "d": "NEAR_DUPLICATE"}
LOG_FIELDS = ["time_utc", "annotator", "continent", "rank", "id", "decision", "recorded",
              "seconds", "correction"]


@dataclass(frozen=True)
class Item:
    """One image in the screening order."""

    continent: str
    rank: int
    id: str


def read_order(path: Path) -> list[Item]:
    """screening_order.csv as Items, in file order."""
    with path.open(newline="", encoding="utf-8") as f:
        return [Item(row["continent"], int(row["rank"]), row["id"]) for row in csv.DictReader(f)]


def read_countries(pool_csv: Path) -> dict[str, str]:
    """id -> truth country, from pool.csv. Used only for the cap; never shown."""
    with pool_csv.open(newline="", encoding="utf-8") as f:
        return {row["id"]: row["truth_country"] for row in csv.DictReader(f)}


class Screening:
    """The state of one annotator's screening, rebuilt from the log at every start."""

    def __init__(self, order: list[Item], countries: dict[str, str], log_path: Path,
                 annotator: str, quota: int | None = None, cap: int | None = None) -> None:
        self.order = order
        # Read here rather than as default arguments, so the module values count at the
        # moment a screening starts (the tests change them).
        self.quota = QUOTA if quota is None else quota
        self.cap = COUNTRY_CAP if cap is None else cap
        self.countries = countries
        self.log_path = log_path
        self.annotator = annotator
        self.by_id = {item.id: item for item in order}
        self.recorded: dict[str, str] = {}  # id -> last recorded code
        self.last_id: str | None = None     # most recent image, the only one correctable
        if log_path.exists():
            with log_path.open(newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if row["annotator"] == annotator:
                        self.recorded[row["id"]] = row["recorded"]
                        self.last_id = row["id"]

    def accepted(self, continent: str) -> int:
        return sum(1 for image_id, code in self.recorded.items()
                   if code == "ACCEPT" and self.by_id[image_id].continent == continent)

    def accepted_in_country(self, country: str, leave_out: str | None = None) -> int:
        return sum(1 for image_id, code in self.recorded.items()
                   if code == "ACCEPT" and image_id != leave_out
                   and self.countries[image_id] == country)

    def current(self) -> Item | None:
        """The next image to screen, or None when every continent is finished."""
        for continent in CONTINENTS:
            if self.accepted(continent) >= self.quota:
                continue
            for item in self.order:
                if item.continent == continent and item.id not in self.recorded:
                    return item
            # This continent ran out of images below its quota: go on to the next one.
        return None

    def record(self, image_id: str, key: str, seconds: float, correction: bool = False) -> str:
        """Log a decision for an image and return what was recorded."""
        decision = KEYS[key]
        recorded = decision
        if decision == "ACCEPT":
            # A correction must not count the image's own earlier acceptance.
            country = self.countries[image_id]
            if self.accepted_in_country(country, leave_out=image_id) >= self.cap:
                recorded = "COUNTRY_CAP"
        item = self.by_id[image_id]
        row = {"time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "annotator": self.annotator, "continent": item.continent, "rank": item.rank,
               "id": image_id, "decision": decision, "recorded": recorded,
               "seconds": round(seconds, 1), "correction": int(correction)}
        new_file = not self.log_path.exists()
        # Append mode: earlier rows are never rewritten.
        with self.log_path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=LOG_FIELDS)
            if new_file:
                writer.writeheader()
            writer.writerow(row)
        self.recorded[image_id] = recorded
        self.last_id = image_id
        return recorded

    def progress(self) -> dict[str, dict[str, int]]:
        """Per continent: images screened, accepted, and still available."""
        screened = Counter(self.by_id[i].continent for i in self.recorded)
        total = Counter(item.continent for item in self.order)
        return {c: {"screened": screened[c], "accepted": self.accepted(c),
                    "left": total[c] - screened[c]} for c in CONTINENTS}
