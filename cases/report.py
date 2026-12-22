"""The texts at the end of a case: the database entry and the exit summary.

entry_text()   One or two sentences for the case database, from a fixed template
               (CLAUDE.md, step 5): the location conclusion, and with a claim the claim
               verdict, each with the evidence behind it. For example:
               "Located: Kathmandu, Nepal, confirmed via Google Street View. The claim
               of Kyiv, UA is Contradicted: Devanagari script and a strong location match."
               When the journalist's verdict differs from the tool's outcome, the text
               follows the journalist and adds the tool's outcome and the override reason.
exit_summary() What the tool shows at the exit (CLAUDE.md, step 4): the confirmed area,
               the size of the 50% and 90% regions in km², the countries in the 90%
               region and the areas checked or ruled out.

Both are plain code over the session's state: no language model writes them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import shapely

from sdss import parameters as p
from sdss.decision_tree import (CONFLICTING, CONSISTENT, CONTRADICTED, IMPRECISE,
                                INSUFFICIENT, LOCATED, SUPPORTED)
from sdss.grid import cells_area_km2, distances_km

if TYPE_CHECKING:  # only for type hints: cases.session imports this module
    from cases.session import CaseSession, Item

EVIDENCE_WORDS = {"location_match": "location match", "area_ruled_out": "area ruled out",
                  "supporting_region": "supporting region"}
TARGET_WORDS = {"country": "country", "region": "region", "city": "city",
                "exact_spot": "exact-spot"}


# --- small helpers -----------------------------------------------------------------

def join_words(words: list[str]) -> str:
    """["a"] -> "a"; ["a", "b"] -> "a and b"; ["a", "b", "c"] -> "a, b and c"."""
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"


def precision_reached(largest_km: float, countries: list[str]) -> str | None:
    """The finest target level a confirmed area meets (rule C3's levels), or None when it
    spans several countries."""
    for level in ("exact_spot", "city", "region"):
        if largest_km <= p.PRECISION_KM[level]:
            return level
    return "country" if len(countries) == 1 else None


def place_in_or_near(geometry, session: CaseSession) -> tuple[str, bool]:
    """The largest cities500 place inside a shape, else the nearest one to it.

    Returns ("Name, Country", inside).
    """
    places = session.world.place_list
    min_lon, min_lat, max_lon, max_lat = geometry.bounds
    # The bounding box first: testing ~200,000 points against a shape is slow.
    in_box = [pl for pl in places
              if min_lon <= pl.lon <= max_lon and min_lat <= pl.lat <= max_lat]
    if in_box:
        inside = shapely.contains_xy(geometry, [pl.lon for pl in in_box],
                                     [pl.lat for pl in in_box])
        found = [pl for pl, ok in zip(in_box, inside) if ok]
        if found:
            best = max(found, key=lambda pl: (pl.population, -pl.geonameid))
            return f"{best.name}, {session.world.country_name(best.country)}", True
    centre = geometry.representative_point()
    km = distances_km(centre.y, centre.x, np.array([pl.lat for pl in places]),
                      np.array([pl.lon for pl in places]))
    nearest = places[int(np.argmin(km))]
    return f"{nearest.name}, {session.world.country_name(nearest.country)}", False


def area_name(session: CaseSession) -> str:
    """A name for the confirmed area that is no more precise than the area itself."""
    measures = session.result.measures
    countries = measures["countries"]
    level = precision_reached(measures["largest_km"], countries)
    if level is None:
        return f"an area across {join_words([session.world.country_name(c) for c in countries])}"
    if level == "country":
        return session.world.country_name(countries[0])
    place, inside = place_in_or_near(session.confirmed.geometry, session)
    if level == "region":
        return f"the area around {place}"
    return place if inside else f"near {place}"


def describe_evidence(item: Item, session: CaseSession) -> str:
    """A short phrase for one piece of evidence, e.g. "Greek script" or "a strong location
    match via Google Street View"."""
    content = item.content
    if item.name.startswith("clue:"):
        kind, value = content["clue_type"], content["value"]
        if kind == "script":
            return f"{value.replace('_', ' ').title()} script"
        if kind == "driving_side":
            return f"driving on the {value.lower()}"
        if kind == "phone_code":
            return f"phone code {value}"
        if kind == "country_name":
            return f"the country name {session.world.country_name(value)}"
        return f"the place name {value}"
    evidence = content["evidence"]
    return f"a {evidence.strength} {EVIDENCE_WORDS[evidence.kind]} via {evidence.source}"


def evidence_used(session: CaseSession) -> list[Item]:
    """The evidence the confirmed area was built from, in the order it was added."""
    return [session.items[name] for name in session.result.evidence_used]


def sources(items: list[Item]) -> list[str]:
    """Where the evidence came from, each once: "the image" for clues, else the tool."""
    found = []
    for item in items:
        source = "the image" if item.name.startswith("clue:") else item.content["evidence"].source
        if source not in found:
            found.append(source)
    return found


# --- the database entry --------------------------------------------------------------

def location_sentence(session: CaseSession, location: str) -> str:
    result = session.result
    used = evidence_used(session)
    if location == LOCATED:
        if session.confirmed is None or session.confirmed.geometry is None or not result.measures:
            return "Located: by the journalist's own assessment."
        return f"Located: {area_name(session)}, confirmed via {join_words(sources(used))}."
    reason = result.reason
    target = TARGET_WORDS[session.target]
    if reason == CONFLICTING:
        pairs = [f"{describe_evidence(session.items[a], session)} versus "
                 f"{describe_evidence(session.items[b], session)}" for a, b in result.conflicts]
        return ("Inconclusive (conflicting): the confirmed evidence cannot all be true"
                + (f" ({'; '.join(pairs)})." if pairs else "."))
    if reason == INSUFFICIENT or not result.measures:
        return "Inconclusive (insufficient): nothing was confirmed."
    size = f"about {result.measures['largest_km']:.0f} km across"
    if reason == CONSISTENT:
        return (f"Inconclusive (consistent): the confirmed area ({area_name(session)}, {size}) "
                "overlaps the claim but is not precise enough to decide it.")
    if reason == IMPRECISE:
        level = precision_reached(result.measures["largest_km"], result.measures["countries"])
        reached = f"{TARGET_WORDS[level]} level" if level else "no single country"
        return (f"Inconclusive (imprecise): located to {reached} ({area_name(session)}, {size}); "
                f"the {target} level was needed.")
    # The tool located the image, but the journalist does not accept it.
    return "Inconclusive: by the journalist's own assessment."


def claim_sentence(session: CaseSession, verdict: str | None) -> str:
    claim = session.claim
    # Claim labels carry ISO codes ("TR", "Kyiv, UA"); the entry reads "Turkey", "Kyiv, Ukraine".
    label = claim.label
    if claim.kind == "country":
        label = session.world.country_name(claim.country)
    elif claim.kind == "place":
        label = f"{claim.label.rsplit(', ', 1)[0]}, {session.world.country_name(claim.country)}"
    if verdict in (SUPPORTED, CONTRADICTED):
        evidence = join_words([describe_evidence(item, session) for item in evidence_used(session)])
        word = "Supported" if verdict == SUPPORTED else "Contradicted"
        return f"The claim of {label} is {word}" + (f": {evidence}." if evidence else ".")
    return f"The claim of {label} could not be decided."


def entry_text(session: CaseSession, location: str | None = None,
               claim_verdict: str | None = None, override_reason: str | None = None,
               override_note: str | None = None) -> str:
    """The database entry for the journalist's verdict (location, claim_verdict); without
    them, for the tool's latest outcome. Call session.evaluate() (or stop()) first."""
    result = session.result
    if result is None:
        raise ValueError("no outcome yet: evaluate before writing the entry")
    tool = (result.location, result.claim_verdict)
    final = (location or result.location, claim_verdict if location else result.claim_verdict)
    parts = [location_sentence(session, final[0])]
    if session.claim is not None:
        parts.append(claim_sentence(session, final[1]))
    if final != tool:
        tool_words = tool[0] + (f", claim {tool[1]}" if session.claim is not None else "")
        why = (override_reason or "no reason given").replace("_", " ")
        parts.append(f"The tool's outcome was {tool_words}; the journalist's verdict differs "
                     f"({why}{': ' + override_note if override_note else ''}).")
    return " ".join(parts)


# --- the exit summary ----------------------------------------------------------------

@dataclass(frozen=True)
class ExitSummary:
    """What the tool shows when the loop ends. Areas in km²; countries as names."""

    confirmed_name: str | None
    confirmed_largest_km: float | None
    confirmed_area_km2: float | None
    region_50_km2: float
    region_90_km2: float
    countries_90: list[str]       # most of the 90% region first
    evidence_areas: list[str]     # the areas checked or ruled out, with their status


def exit_summary(session: CaseSession) -> ExitSummary:
    """Call session.evaluate() (or stop()) first."""
    if session.result is None or session.surface is None:
        raise ValueError("no outcome yet: evaluate before the exit summary")
    measures = session.result.measures
    surface = session.surface
    region_90 = surface.region(p.OUTER_REGION)
    mass: dict[str, float] = {}
    for cell in region_90:
        for iso in session.world.cell_countries.countries_of(cell):
            mass[iso] = mass.get(iso, 0.0) + surface.probabilities[cell]
    countries_90 = [session.world.country_name(iso)
                    for iso in sorted(mass, key=lambda iso: (-mass[iso], iso))]
    areas = []
    for item in session.items.values():
        if item.name.startswith("evidence:"):
            evidence = item.content["evidence"]
            place, inside = place_in_or_near(evidence.geometry, session)
            status = "" if item.active else " (dismissed)"
            areas.append(f"{EVIDENCE_WORDS[evidence.kind]}, {evidence.strength}, "
                         f"{'at' if inside else 'near'} {place} ({evidence.source}){status}")
    return ExitSummary(
        confirmed_name=area_name(session) if measures else None,
        confirmed_largest_km=measures.get("largest_km"),
        confirmed_area_km2=measures.get("area_km2"),
        region_50_km2=cells_area_km2(surface.region(p.INNER_REGION)),
        region_90_km2=cells_area_km2(region_90),
        countries_90=countries_90,
        evidence_areas=areas)


def format_exit(summary: ExitSummary) -> str:
    """The exit summary as lines of text (command line; the interface lays it out itself)."""
    if summary.confirmed_name is None:
        confirmed = "nothing confirmed"
    else:
        confirmed = (f"{summary.confirmed_name}, about {summary.confirmed_largest_km:,.0f} km "
                     f"across, {summary.confirmed_area_km2:,.0f} km²")
    countries = summary.countries_90[:10]
    more = len(summary.countries_90) - len(countries)
    lines = [f"Confirmed area: {confirmed}",
             f"Most likely areas (50%): {summary.region_50_km2:,.0f} km²",
             f"Likely areas (90%): {summary.region_90_km2:,.0f} km², in "
             f"{', '.join(countries)}{f' and {more} more' if more > 0 else ''}",
             "Areas checked or ruled out:"]
    lines += [f"- {area}" for area in summary.evidence_areas] or ["- none"]
    return "\n".join(lines)
