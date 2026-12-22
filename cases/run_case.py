"""Run one case from the command line, from a JSON description of the journalist's steps.

    uv run python -m cases.run_case CASE.json

CASE.json (paths may be relative to the JSON file):

    {
      "image": "photo.jpg",
      "plonk": "plonk/1234.json",          cached stream results (streams/plonk.py, globe.py)
      "globe": "globe/1234.json",
      "target": "city",                    country | region | city | exact_spot
      "claim": {"place": "Kyiv", "country": "UA", "pick": 0},
                                           or {"point": [lat, lon]}, {"region": "Kharkiv
                                           Oblast", "country": "UA"}, {"country": "UA"}
      "context": "free text",
      "steps": [
        {"clue": {"type": "script", "value": "CYRILLIC", "object_id": "a", "text": "..."}},
        {"evidence": {"kind": "location_match", "point": [50.45, 30.52], "radius_km": 1,
                      "source": "Google Street View", "strength": "strong", "note": ""}},
        {"dismiss": "globe", "reason": "..."},
        {"correct": "clue:1", "reason": "...", "changes": {"value": "GREEK"}},
        {"evaluate": true},
        {"stop": true},
        {"close": {"location": "located", "claim": "supported"}}
      ]
    }

After every clue, evidence, correction or dismissal the search map is fused again and the
decision tree runs, as in the loop. The case goes to the case folder of config.local.toml
(or --case-dir), with its event log and a map (map.html).
"""

import argparse
import json
from pathlib import Path

from cases.config import case_dir
from cases.database import CaseDatabase
from cases.report import exit_summary, format_exit
from cases.session import CaseSession, World
from clues.evidence import geometry_from_drawing
from lookups.regions import load_regions
from sdss.claim import (Claim, claim_from_country, claim_from_place, claim_from_point,
                        claim_from_region)
from sdss.mapview import make_map


def resolve_claim(spec: dict | None, world: World) -> tuple[Claim | None, dict]:
    """The claim area, plus how it was chosen (number of matches, which one was picked)."""
    if not spec:
        return None, {}
    pick = spec.get("pick", 0)
    if "point" in spec:
        lat, lon = spec["point"]
        return claim_from_point(lat, lon, world.country_shapes), {"kind": "point"}
    if "place" in spec:
        matches = world.gazetteer.find_all(spec["place"], spec.get("country"))
        if not matches:
            raise ValueError(f"no place called {spec['place']!r}")
        return claim_from_place(matches[pick]), {"matches": len(matches), "picked": pick}
    if "region" in spec:
        matches = load_regions().find_all(spec["region"], spec.get("country"))
        if not matches:
            raise ValueError(f"no region called {spec['region']!r}")
        return (claim_from_region(matches[pick], world.country_shapes),
                {"matches": len(matches), "picked": pick})
    if "country" in spec:
        return claim_from_country(spec["country"], world.country_shapes), {"kind": "country"}
    raise ValueError(f"cannot read claim {spec!r}")


def evidence_geometry(spec: dict):
    if "point" in spec:
        lat, lon = spec["point"]
        return geometry_from_drawing({"type": "Point", "coordinates": [lon, lat]},
                                     spec["radius_km"])
    return geometry_from_drawing(spec["geojson"])


def describe(record: dict) -> str:
    tree = record["tree"]
    text = f"{tree['location']} ({tree['location_rule']})"
    if tree["reason"]:
        text += f", reason {tree['reason']}"
    if tree["claim_verdict"]:
        text += f"; claim {tree['claim_verdict']} ({tree['claim_rule']})"
    if record["claim"]:
        text += (f"; claim on map: {record['claim']['position']}, "
                 f"streams: {record['claim']['streams']['agreement']}")
    return text


def run(case_file: Path, folder: Path, world: World | None = None) -> CaseSession:
    spec = json.loads(case_file.read_text(encoding="utf-8"))
    base = case_file.parent
    world = world or World.load()
    claim, choice = resolve_claim(spec.get("claim"), world)
    session = CaseSession.start(world, CaseDatabase(folder), base / spec["image"],
                                base / spec["plonk"], base / spec["globe"], spec["target"],
                                claim, choice, spec.get("context", ""))
    print(f"{session.case_id}: start -> {describe(session.evaluate())}")

    for step in spec.get("steps", []):
        if "clue" in step:
            c = step["clue"]
            item = session.add_clue(c["type"], c["value"], c.get("object_id"),
                                    c.get("text", ""), c.get("box"))
            label = f"clue {c['type']}={c['value']} ({item.name})"
        elif "evidence" in step:
            e = step["evidence"]
            item = session.add_evidence(e["kind"], evidence_geometry(e), e["source"],
                                        e["strength"], e.get("note", ""))
            label = f"evidence {e['kind']} {e['strength']} ({item.name})"
        elif "dismiss" in step:
            session.dismiss(step["dismiss"], step["reason"])
            label = f"dismiss {step['dismiss']}"
        elif "correct" in step:
            session.correct(step["correct"], step["reason"], **step.get("changes", {}))
            label = f"correct {step['correct']}"
        elif "evaluate" in step:
            label = "evaluate"
        elif "stop" in step:
            print(f"  stop -> {describe(session.stop())}")
            print("\n" + format_exit(exit_summary(session)) + "\n")
            continue
        elif "close" in step:
            c = step["close"]
            session.close(c["location"], c.get("claim"), c.get("override_reason"),
                          c.get("override_note"))
            print(f"  closed: {c['location']}, claim {c.get('claim')}")
            print(f"  entry: {session.db.get(session.case_id).entry_text}")
            continue
        else:
            raise ValueError(f"unknown step {step!r}")
        print(f"  {label} -> {describe(session.evaluate())}")

    markers = []
    if claim is not None and claim.source.get("lat") is not None:
        markers.append((claim.source["lat"], claim.source["lon"], f"claim: {claim.label}", "red"))
    plonk = session.log.entities["layer:plonk@v1"]
    markers.append((plonk["point"][0], plonk["point"][1], "PLONK point", "orange"))
    city = session.log.entities["layer:globe@v1"].get("city_match")
    if city:
        markers.append((city["lat"], city["lon"], f"GLOBE: {city['name']}", "blue"))
    map_file = folder / session.case_id / "map.html"
    make_map(session.active_layers(), session.surface, markers).save(str(map_file))
    print(f"Case folder: {folder / session.case_id}")
    return session


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("case", type=Path, help="the case description (JSON)")
    parser.add_argument("--case-dir", type=Path, help="default: case_dir in config.local.toml")
    args = parser.parse_args()
    run(args.case, args.case_dir or case_dir())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
