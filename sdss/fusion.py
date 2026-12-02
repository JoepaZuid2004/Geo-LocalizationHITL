"""Fuse evidence layers into one probability surface, and read regions from it.

Log-linear pooling (Genest & Zidek, 1986): per cell, multiply the layer values, each
raised to the power of its weight, then rescale so all cells add up to 1:

    S(c) = sum_i  w_i * log L_i(c)        p(c) = exp S(c) / sum over cells of exp S

Multiplying (not averaging) means two independent sources that both say "not here"
count heavily. Logs turn the product into a sum, so many small numbers do not run into
the limits of floating-point arithmetic.
"""

import math
from dataclasses import dataclass

from sdss.layers import Layer


@dataclass(frozen=True)
class Surface:
    """The fused result.

    probabilities: cell -> probability; all cells add up to 1.
    levels:        cell -> probability in cells that are MORE likely than this one.
                   0 = the most likely cell. A cell is inside the X% region if its level < X.
    entropy:       0 = all probability in one cell, 1 = completely flat (no information).
    weights:       layer name -> weight used.
    """

    probabilities: dict[str, float]
    levels: dict[str, float]
    entropy: float
    weights: dict[str, float]

    def region(self, mass: float) -> set[str]:
        """The smallest set of most likely cells holding at least `mass` (e.g. 0.9).

        Cells with equal probability are all in or all out, so the region never
        depends on the order of the cells.
        """
        return {cell for cell, level in self.levels.items() if level < mass}


def shared_weights(groups: dict[str, str]) -> dict[str, float]:
    """Weights for layers that share an object: layer name -> object id.

    Clues from the same object (one sign, one shop) are not independent, so together
    they count as one source: each gets 1 / (number of clue layers of that object).
    Example: {"clue:1": "a", "clue:2": "a", "clue:3": "b"} -> 0.5, 0.5, 1.0.
    """
    sizes: dict[str, int] = {}
    for group in groups.values():
        sizes[group] = sizes.get(group, 0) + 1
    return {name: 1.0 / sizes[group] for name, group in groups.items()}


def compute_levels(probabilities: dict[str, float]) -> dict[str, float]:
    """For every cell: the total probability of all cells that are strictly more likely."""
    levels = {}
    above = 0.0  # probability of all cells handled so far, i.e. more likely ones
    # Sort from most to least likely; the cell id only fixes the order, it never
    # changes a level, because equal cells get the same level below.
    ordered = sorted(probabilities.items(), key=lambda item: (-item[1], item[0]))
    i = 0
    while i < len(ordered):
        value = ordered[i][1]
        tied = []
        while i < len(ordered) and ordered[i][1] == value:
            tied.append(ordered[i][0])
            i += 1
        for cell in tied:
            levels[cell] = above
        above += value * len(tied)
    return levels


def normalised_entropy(probabilities: dict[str, float]) -> float:
    """Shannon entropy divided by its maximum (log of the number of cells): 0..1."""
    if len(probabilities) < 2:
        return 0.0
    h = -sum(p * math.log(p) for p in probabilities.values() if p > 0)
    return h / math.log(len(probabilities))


def fuse(layers: list[Layer], cells: list[str],
         weights: dict[str, float] | None = None) -> Surface:
    """Combine layers on `cells` into one surface. A layer missing from `weights` gets 1."""
    weights = {layer.name: (weights or {}).get(layer.name, 1.0) for layer in layers}
    scores = dict.fromkeys(cells, 0.0)
    for layer in layers:
        if layer.values.keys() != scores.keys():
            raise ValueError(f"layer {layer.name!r} does not cover exactly the grid's cells")
        w = weights[layer.name]
        for cell, value in layer.values.items():
            if not 0 < value <= 1:
                raise ValueError(f"layer {layer.name!r} has value {value} outside (0, 1]")
            scores[cell] += w * math.log(value)

    # Subtracting the highest score first changes nothing after rescaling, but keeps
    # exp() away from extremely small numbers that would round to 0.
    top = max(scores.values())
    exps = {cell: math.exp(score - top) for cell, score in scores.items()}
    total = sum(exps.values())
    probabilities = {cell: e / total for cell, e in exps.items()}

    return Surface(probabilities=probabilities, levels=compute_levels(probabilities),
                   entropy=normalised_entropy(probabilities), weights=weights)


def values_at(layers: list[Layer], cell: str) -> dict[str, float]:
    """Each layer's value in one cell (e.g. the claim's), for the verdict's audit record."""
    return {layer.name: layer.values[cell] for layer in layers}
