"""The AI reviewer's input: a plain-text summary of where a case stands.

The reviewer sees the image plus this text (CLAUDE.md, AI reviewer). It holds the
stream outputs, the search map, the candidate areas with their check requests and the
human evidence so far. It never holds the claim or anything derived from it (the claim
verdict, the claim's position on the map): the claim must not steer the search. The
journalist's context goes in only when the journalist chooses to share it.

Countries are written as names and the search map without numbers, as the journalist
sees it; the reviewer gets no information the journalist doesn't have.
"""

from cases.session import CaseSession
from sdss import parameters as p
from sdss.confirmed import largest_distance_km
from sdss.grid import cell_of

# How a share of PLONK's samples is described: no percentages, like the interface.
SHARE_WORDS = [(0.5, "most"), (0.2, "many"), (0.05, "some")]
# Above this many countries the confirmed area is described by its count only.
MAX_LISTED_COUNTRIES = 8

TARGET_WORDS = {"country": "the country", "region": "the region (within about 200 km)",
                "city": "the city (within about 25 km)", "exact_spot": "the exact spot"}
STREAM_NAMES = {"plonk": "PLONK", "globe": "GLOBE"}
EVIDENCE_WORDS = {"location_match": "location match", "area_ruled_out": "area ruled out",
                  "supporting_region": "supporting region"}


def build_summary(session: CaseSession, round_no: int, context: str | None = None) -> str:
    """The summary for one reviewer call. Call session.evaluate() first.

    context: the journalist's free text, only if they chose to share it (logged by the
    caller); None leaves it out.
    """
    if session.surface is None:
        raise ValueError("evaluate the session before summarising it")
    lines = [f"Round {round_no}. The journalist needs to know {TARGET_WORDS[session.target]}.",
             ""]
    lines += _globe_lines(session) + [""]
    lines += _plonk_lines(session) + [""]
    lines += _map_lines(session) + [""]
    lines += _candidate_lines(session) + [""]
    lines += _evidence_lines(session) + [""]
    lines += _confirmed_lines(session)
    if context:
        lines += ["", "Context shared by the journalist (unverified):", context.strip()]
    return "\n".join(lines)


def _name(session: CaseSession, iso: str | None) -> str:
    record = session.world.tables.countries.get(iso or "")
    return record["name"] if record else (iso or "unknown")


def _place_near(session: CaseSession, lat: float, lon: float) -> str:
    """The largest place in the grid cell of a point, else the point itself."""
    place = session.world.places.get(cell_of(lat, lon))
    if place is None:
        return f"{lat:.3f}, {lon:.3f}"
    return f"{place.name}, {_name(session, place.country)}"


def _globe_lines(session: CaseSession) -> list[str]:
    head = "GLOBE (a vision-language model; sees the image only):"
    if "globe" in session.dismissed_streams:
        return [head, f"- Dismissed by the journalist: {session.dismissal_reasons['globe']}"]
    result = session.globe_result or {}
    if not result.get("country"):
        return [head, "- No usable prediction."]
    return [head,
            f"- Prediction: {result.get('city') or 'no city'}, {_name(session, result['country'])}",
            f"- Its reasoning: {result.get('reasoning') or 'none'}"]


def _plonk_lines(session: CaseSession) -> list[str]:
    head = "PLONK (a location model; sees the image only; sampled possible locations):"
    if "plonk" in session.dismissed_streams:
        return [head, f"- Dismissed by the journalist: {session.dismissal_reasons['plonk']}"]
    total = sum(session.plonk_countries.values())
    lines = [head]
    for iso, n in session.plonk_countries.most_common():
        word = next((w for limit, w in SHARE_WORDS if n / total >= limit), None)
        if word is None:
            break  # sorted by count: every following country is smaller still
        where = "at sea or outside any country" if iso == "sea" else f"in {_name(session, iso)}"
        lines.append(f"- {word} samples {where}")
    return lines


def _map_lines(session: CaseSession) -> list[str]:
    """The countries of the 50% region, by their share of it, most first."""
    surface = session.surface
    region = surface.region(p.INNER_REGION)
    mass: dict[str, float] = {}
    for cell in region:
        for iso in session.world.cell_countries.countries_of(cell):
            mass[iso] = mass.get(iso, 0.0) + surface.probabilities[cell]
    ranked = sorted(mass, key=lambda iso: (-mass[iso], iso))[:5]
    names = ", ".join(_name(session, iso) for iso in ranked) or "only sea"
    return ["Search map (all active layers combined):",
            f"- The most likely areas lie in: {names}",
            f"- They cover {len(region)} grid cells of about 110 km across."]


def _candidate_lines(session: CaseSession) -> list[str]:
    lines = ["Candidate areas (from the search map, most likely first) and their check requests:"]
    names = {iso: record["name"] for iso, record in session.world.tables.countries.items()}
    for candidate, request in zip(session.candidates, session.check_requests):
        where = candidate.label_with(names)
        # Only the streams "point" somewhere; human evidence is listed separately below.
        # 0.5 or more: the stream's best cell, or (GLOBE) inside its predicted country.
        sources = [STREAM_NAMES[name] for name, value in candidate.layer_values.items()
                   if name in STREAM_NAMES and value >= 0.5]
        lines.append(f"{candidate.rank}. {where}; streams pointing here: "
                     f"{' and '.join(sources) if sources else 'neither'}")
        lines.append(f"   Check request: {request.text}")
    if not session.candidates:
        lines.append("- None.")
    return lines


def _evidence_lines(session: CaseSession) -> list[str]:
    lines = ["Human evidence so far:"]
    for item in session.items.values():
        status = "" if item.active else \
            f" [dismissed by the journalist: {session.dismissal_reasons.get(item.name, '')}]"
        lines.append(f"- {_describe(session, item)}{status}")
    if len(lines) == 1:
        lines.append("- None yet.")
    return lines


def _describe(session: CaseSession, item) -> str:
    content = item.content
    if item.name.startswith("clue:"):
        text = f" (text: \"{content['text']}\")" if content.get("text") else ""
        found = content.get("_constraint")
        if found is None:
            points = "no lookup match"
        else:
            countries = found["compatible"]
            points = (", ".join(_name(session, c) for c in countries) if len(countries) <= 5
                      else f"{len(countries)} countries")
        return f"Clue from the image: {content['clue_type']} {content['value']}{text}; fits {points}"
    evidence = content["evidence"]
    shape = evidence.geometry
    centre = shape.representative_point()
    origin = "suggested by you, accepted by the journalist; " if evidence.from_reviewer else ""
    note = f"; note: {evidence.note}" if evidence.note else ""
    return (f"{EVIDENCE_WORDS[evidence.kind]} ({evidence.strength}, {origin}via {evidence.source}) "
            f"around {_place_near(session, centre.y, centre.x)}, "
            f"about {largest_distance_km(shape):.0f} km across{note}")


def _confirmed_lines(session: CaseSession) -> list[str]:
    """Where the confirmed area stands, without anything about the claim."""
    result = session.result
    if result is None or not result.evidence_used:
        return ["Confirmed area: none yet (no strong evidence or clue restriction)."]
    if result.location_rule == "C1":
        pairs = "; ".join(f"{a} and {b}" for a, b in result.conflicts) or "see the evidence"
        return [f"Confirmed area: the confirmed evidence conflicts ({pairs})."]
    measures = result.measures
    isos = measures.get("countries", [])
    if len(isos) > MAX_LISTED_COUNTRIES:
        # A driving-side clue alone confirms dozens of countries across the world: a list
        # and a width of ~20,000 km would only bury the rest of the summary.
        return [f"Confirmed area: still {len(isos)} countries; the clues so far only rule "
                "out the others."]
    countries = ", ".join(_name(session, c) for c in isos)
    lines = [f"Confirmed area: about {measures['largest_km']:.0f} km across, in {countries}."]
    if result.location == "located":
        lines.append("The confirmed area meets the precision the journalist needs.")
    return lines
