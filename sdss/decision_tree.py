"""The decision tree: has the loop reached an outcome, and which one?

Runs every time evidence is added, dismissed or corrected (CLAUDE.md, Decision tree).
It looks only at the confirmed area (sdss/confirmed.py), the claim area and the target
precision: never at the search map, so no tuned value or AI output can decide.

    C1  Is the confirmed area empty (evidence conflicts)?  yes -> back to the loop
    C2  How does it relate to the claim?  Within -> Supported, Outside -> Contradicted,
        Possibly (or no claim) -> no claim verdict yet
    C3  Is it as precise as the journalist needs?  yes -> Located
    C4  The journalist stops -> Inconclusive with a reason; otherwise back to the loop

The outcome has two parts: a location conclusion (always) and a claim verdict (only with
a claim). C2 deciding the claim does not stop C3: the loop may go on to locate the image.
When C2 says Possibly and C3 says Located, the located area is compared with the claim
once more by its own position (see recompare_located).
"""

from dataclasses import dataclass, field

from sdss import parameters as p
from sdss.claim import Claim, distance_to_claim_km
from sdss.confirmed import (ConfirmedArea, Restriction, area_km2, conflicts, countries_in,
                            largest_distance_km)
from sdss.countries import CountryShapes

TARGETS = ("country", "region", "city", "exact_spot")

# Location conclusions
LOCATED = "located"
INCONCLUSIVE = "inconclusive"
OPEN = "open"  # no outcome yet: back to the loop

# Claim relations (C2) and verdicts
WITHIN, OUTSIDE, POSSIBLY = "within", "outside", "possibly"
SUPPORTED, CONTRADICTED = "supported", "contradicted"

# Reasons: why Inconclusive (after a stop), or why the loop goes on.
CONFLICTING = "conflicting"    # C1: the confirmed evidence cannot all be true
INSUFFICIENT = "insufficient"  # nothing confirmed yet
CONSISTENT = "consistent"      # the confirmed area overlaps (or nearly touches) the claim
IMPRECISE = "imprecise"        # confirmed, but not as precise as the target

# Slivers left by intersecting nearly equal shapes are not real area: 1e-10 deg² is
# about 1 m² at the equator.
SLIVER_DEG2 = 1e-10


@dataclass(frozen=True)
class TreeResult:
    """The result of one run of the tree.

    location:      LOCATED, INCONCLUSIVE or OPEN.
    location_rule: the rule that set it ("C1", "C3" or "C4").
    claim_verdict: SUPPORTED, CONTRADICTED or POSSIBLY; None without a claim or before
                   anything is confirmed.
    claim_rule:    "C2", or "C3" when the verdict came from re-comparing a located area.
    reason:        CONFLICTING / INSUFFICIENT / CONSISTENT / IMPRECISE, or None when Located.
    finished:      True when an outcome is reached (Located, a claim verdict Supported or
                   Contradicted, or the journalist stopped). The journalist may go on anyway.
    conflicts:     pairs of restriction names that clash (C1).
    evidence_used: the restrictions the confirmed area was built from.
    measures:      size of the confirmed area: largest_km, area_km2, countries.
    """

    location: str
    location_rule: str
    claim_verdict: str | None
    claim_rule: str | None
    reason: str | None
    finished: bool
    conflicts: tuple[tuple[str, str], ...] = ()
    evidence_used: tuple[str, ...] = ()
    measures: dict = field(default_factory=dict)


# Claims drawn as a circle around a point: their edge is a chosen radius, not a real
# border, so they get the near-claim margin. Region and country claims have real borders:
# no margin, so evidence in a neighbouring country contradicts a country claim.
RADIUS_KINDS = ("point", "place")


def is_outside(geometry, claim: Claim) -> bool:
    """Does a shape lie outside the claim: beyond the near-claim margin (point, place), or
    with no area in common (region, country; touching along a border is not enough)?"""
    if claim.kind in RADIUS_KINDS:
        return distance_to_claim_km(claim, geometry) > p.NEAR_CLAIM_MARGIN_KM
    return geometry.intersection(claim.geometry).area <= SLIVER_DEG2


def claim_relation(geometry, claim: Claim) -> str:
    """C2: WITHIN if the confirmed area lies inside the claim area; OUTSIDE (is_outside);
    POSSIBLY otherwise."""
    if geometry.difference(claim.geometry).area <= SLIVER_DEG2:
        return WITHIN
    if is_outside(geometry, claim):
        return OUTSIDE
    return POSSIBLY


def meets_precision(target: str, largest_km: float, countries: set[str]) -> bool:
    """C3: is the confirmed area as precise as the target level?

    Country: within exactly one country (size says nothing: Russia and Luxembourg are both
    one country). Region / city / exact spot: largest distance across within the limit.
    """
    if target == "country":
        return len(countries) == 1
    return largest_km <= p.PRECISION_KM[target]


def recompare_located(geometry, claim: Claim) -> str:
    """The claim verdict when C2 said Possibly but the image is now Located.

    A located area is small (at most the target precision), so its own position is what
    matters: a point inside it (shapely's representative_point, always inside the shape)
    inside the claim area -> SUPPORTED; outside it as in C2 -> CONTRADICTED; else it stays
    POSSIBLY (only for point and place claims: within the near-claim margin, so "just
    outside the radius" does not become a contradiction here either).
    """
    point = geometry.representative_point()
    if claim.geometry.covers(point):
        return SUPPORTED
    if claim.kind not in RADIUS_KINDS or \
            distance_to_claim_km(claim, point) > p.NEAR_CLAIM_MARGIN_KM:
        return CONTRADICTED
    return POSSIBLY


def evaluate(confirmed: ConfirmedArea, restrictions: list[Restriction], claim: Claim | None,
             target: str, countries: CountryShapes, stopped: bool = False) -> TreeResult:
    """Run C1 -> C4 once.

    confirmed:    the confirmed area built from `restrictions`.
    claim:        the claim area, or None without a claim.
    target:       one of TARGETS, set by the journalist at the start.
    stopped:      the journalist has stopped (C4: nothing left to check).
    """
    if target not in TARGETS:
        raise ValueError(f"unknown target precision: {target!r}")
    # The loop either goes on (OPEN) or, after a stop, ends Inconclusive.
    not_done = INCONCLUSIVE if stopped else OPEN

    # C1: evidence that cannot all be true. No claim verdict: the area to compare is gone.
    if confirmed.is_empty:
        return TreeResult(not_done, "C1", None, None, CONFLICTING, stopped,
                          tuple(conflicts(restrictions)), confirmed.used)

    # Nothing confirmed yet: C2 and C3 have nothing to compare.
    if confirmed.geometry is None:
        return TreeResult(not_done, "C4", None, None, INSUFFICIENT, stopped)

    geometry = confirmed.geometry
    found_countries = countries_in(geometry, countries)
    largest = largest_distance_km(geometry)
    measures = {"largest_km": largest, "area_km2": area_km2(geometry),
                "countries": sorted(found_countries)}

    # C2
    relation = claim_relation(geometry, claim) if claim is not None else None
    verdict = {WITHIN: SUPPORTED, OUTSIDE: CONTRADICTED, POSSIBLY: POSSIBLY}.get(relation)
    claim_rule = "C2" if claim is not None else None

    # C3
    if meets_precision(target, largest, found_countries):
        if relation == POSSIBLY:
            verdict, claim_rule = recompare_located(geometry, claim), "C3"
        return TreeResult(LOCATED, "C3", verdict, claim_rule, None, True,
                          evidence_used=confirmed.used, measures=measures)

    # C4: not precise enough yet.
    reason = CONSISTENT if relation == POSSIBLY else IMPRECISE
    finished = stopped or verdict in (SUPPORTED, CONTRADICTED)
    return TreeResult(not_done, "C4", verdict, claim_rule, reason, finished,
                      evidence_used=confirmed.used, measures=measures)
