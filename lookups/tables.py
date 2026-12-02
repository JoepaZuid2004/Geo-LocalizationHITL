"""Load the local lookup tables (GeoINT) and record a hash per table for the audit trail."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA_DIR = REPO / "data" / "geoint"
COUNTRY_INFO = REPO / "data" / "geonames" / "countryInfo.txt"
COUNTRIES_FILE = "countries.json"
TEXT_SIGNALS_FILE = "text_signals.json"


@dataclass(frozen=True)
class LookupTables:
    """The tables the clue lookups use.

    countries: ISO-2 code -> country record (name, drive, phone, ...).
    scripts:   script name (e.g. "GREEK") -> {"countries": [...], "weak_countries": [...]}.
    hashes:    file name -> SHA-256, so a case can be re-run with exactly these tables.
    """

    countries: dict[str, dict]
    scripts: dict[str, dict]
    hashes: dict[str, str]


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    # Every GeoINT table has a "_meta" entry (source, date); it is not a country or script.
    data.pop("_meta", None)
    return data


def load_tables(data_dir: Path = DATA_DIR) -> LookupTables:
    """Load countries.json and text_signals.json from data_dir."""
    files = [COUNTRIES_FILE, TEXT_SIGNALS_FILE]
    hashes = {name: hashlib.sha256((data_dir / name).read_bytes()).hexdigest() for name in files}
    countries = _read_json(data_dir / COUNTRIES_FILE)
    scripts = _read_json(data_dir / TEXT_SIGNALS_FILE)["scripts"]
    return LookupTables(countries=countries, scripts=scripts, hashes=hashes)


def load_neighbours(country_info: Path = COUNTRY_INFO) -> dict[str, frozenset[str]]:
    """ISO-2 code -> ISO-2 codes of the countries sharing a land border (GeoNames)."""
    neighbours = {}
    for line in country_info.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields = line.split("\t")
        # Column 17 is "neighbours", e.g. "DE,BE"; empty for islands.
        neighbours[fields[0]] = frozenset(code for code in fields[17].split(",") if code)
    return neighbours
