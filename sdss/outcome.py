"""The outcome record: the tree's result plus information that never decides.

Stored with every outcome (CLAUDE.md, Decision tree): the reason and the rule, the
evidence used, the claim's position on the search map, stream agreement at the claim,
the layer values at the claim and the parameter hash. The information fields help the
journalist (and the RQ3 analysis) judge the result, but the tree never reads them.
"""

from dataclasses import asdict

from sdss import parameters as p
from sdss.claim import Claim
from sdss.decision_tree import TreeResult
from sdss.fusion import Surface, values_at
from sdss.grid import cell_of
from sdss.layers import Layer, cell_coverage

INSIDE_INNER, INSIDE_OUTER, OUTSIDE_REGIONS = "inside_50", "inside_90", "outside"


def claim_cells(claim: Claim, cells: list[str]) -> set[str]:
    """The grid cells the claim area touches (a 20 km circle: 1-3 cells; a country: many)."""
    grid = set(cells)
    return {cell for cell in cell_coverage(claim.geometry) if cell in grid}


def claim_position(surface: Surface, touched: set[str]) -> str:
    """Where the claim lies on the search map: the best position of any cell it touches.

    "Best" because a claim area that reaches into the 50% region is, for the journalist,
    a claim the map does not argue against.
    """
    best = min(surface.levels[cell] for cell in touched)
    if best < p.INNER_REGION:
        return INSIDE_INNER
    if best < p.OUTER_REGION:
        return INSIDE_OUTER
    return OUTSIDE_REGIONS


def stream_agreement(claim: Claim, plonk_country: str | None,
                     globe_country: str | None) -> dict:
    """Which of PLONK and GLOBE point at the claim: "both", "one" or "neither".

    A stream points at the claim when its predicted country is the claimed country: the
    same country agreement RQ3 analyses (rq3_protocol.md, section 5), so the thesis can
    say what this field is worth. A region-based test (does the claim touch the stream's
    own 90% region?) does not work: a single AI layer has ~41,000 cells at its minimum
    value, which together hold most of its total, so its own 90% region is nearly the
    whole world.

    plonk_country / globe_country: ISO-2, or None for a dismissed stream or no prediction;
    recorded as None and not counted. A claim without a country (a point at sea) gives
    None for both.
    """
    found = {}
    for name, country in (("plonk", plonk_country), ("globe", globe_country)):
        found[name] = None if country is None or claim.country is None \
            else country == claim.country
    count = sum(1 for value in found.values() if value)
    found["agreement"] = ("neither", "one", "both")[count]
    return found


def outcome_record(result: TreeResult, claim: Claim | None, surface: Surface,
                   layers: list[Layer], cells: list[str],
                   plonk_country: str | None = None,
                   globe_country: str | None = None) -> dict:
    """Everything stored with one outcome, as a plain dict for the audit trail.

    layers: the active layers that were fused into `surface`.
    plonk_country / globe_country: each active stream's predicted country (see
    stream_agreement); None for a dismissed stream. Layer values at the claim
    are read in the cell of the claim's centre (for a region or country: a point
    inside it), because a large claim has no single value.
    """
    record = {"tree": asdict(result), "parameter_hash": p.parameter_hash(), "claim": None}
    if claim is None:
        return record
    touched = claim_cells(claim, cells)
    inside = claim.geometry.representative_point()
    centre_cell = cell_of(inside.y, inside.x)
    record["claim"] = {
        "label": claim.label,
        "kind": claim.kind,
        "position": claim_position(surface, touched),
        "streams": stream_agreement(claim, plonk_country, globe_country),
        "centre_cell": centre_cell,
        "layer_values": values_at(layers, centre_cell),
    }
    return record
