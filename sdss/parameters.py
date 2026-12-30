"""Tunable parameters of the SDSS, in one place.

The AI-layer values were tuned on the validation set (rq3_protocol.md, section 1); the
others are start values. Tune on validation only and freeze all before the single test run. The hash of this file is logged with every verdict, so it is always
clear which settings produced it.

Within one layer only the ratios between values matter: log-linear pooling rescales the
fused surface at the end, so multiplying a whole layer by a constant changes nothing.
"""

import hashlib
import json

# Lowest value of a clue layer: one clue can make a cell at most 20x less likely,
# never impossible (so one wrong clue cannot rule out the true location).
MIN_VALUE = 0.05

# Lowest value of the AI layers (PLONK; GLOBE's rest of the world). Much lower than for
# clues, because it applies to ~40,000 cells at once: with 0.05 the cells where the AI
# sees nothing held 80-90% of the fused probability and every region became the whole
# world (pilot, 2 Dec 2026). Tuned on validation so the truth falls inside the 90% region
# for ~90% of the images (calibration): with 0.001 it did for only 73%.
PLONK_MIN_VALUE = 0.005
GLOBE_MIN_VALUE = 0.005

# Clue layers: a country listed as "weak" for a clue (e.g. a minority script).
WEAK_VALUE = 0.5

# Land layer: the value of a cell at sea (land = 1). The wide PLONK kernel also spreads over
# open water, where hardly any photo is taken. As low as one clue can go (MIN_VALUE), not 0:
# a photo from a ship stays possible.
SEA_VALUE = 0.05

# GLOBE layer: the cell with the predicted city = 1, the rest of the predicted country =
# GLOBE_COUNTRY_VALUE; outside the country the value falls with distance d (km) to it,
# GLOBE_COUNTRY_VALUE * exp(-d / GLOBE_DECAY_KM), down to GLOBE_MIN_VALUE (Tobler's first
# law: the pilot's errors were mostly nearby countries). 1,000 km gives ~0.45 one cell
# away, ~0.3 at 500 km, ~0.07 at 2,000 km, and the floor beyond ~4,600 km.
GLOBE_COUNTRY_VALUE = 0.5
GLOBE_DECAY_KM = 1000.0

# PLONK layer: a Gaussian kernel density over the samples, with this bandwidth (km),
# evaluated at every cell centre. Much wider than a cell (~110 km): an image's samples often
# lie within a few cells of each other but thousands of km from the truth, so a narrow
# kernel made the map far too sure of itself.
PLONK_BANDWIDTH_KM = 750.0

# External evidence, by strength: the value outside a location match or supporting
# region, and inside an area ruled out. Strong = MIN_VALUE: one piece of evidence can
# make a cell at most 20x less likely on the search map, like one clue. (Strong evidence
# also cuts the confirmed area exactly; that is a hard limit, separate from these values.)
EVIDENCE_VALUE = {"weak": 0.5, "moderate": 0.2, "strong": 0.05}

# Claim area: a claimed point or place becomes a circle with this radius (km).
CLAIM_RADIUS_KM = 20.0
# C2: a confirmed area counts as Outside the claim only if it lies further than this
# from the claim area (km); closer is Possibly, so a match just outside the radius is
# not called a contradiction.
NEAR_CLAIM_MARGIN_KM = 20.0

# Regions of the search map: the smallest sets of most likely cells holding 50% and 90%
# of the fused total. Used for the map, the candidates and the claim's position; never
# for an outcome.
INNER_REGION = 0.50
OUTER_REGION = 0.90

# Candidate areas: the most likely cell of the 50% region plus the region cells within
# CANDIDATE_RING steps of it (1: at most 7 cells, ~330 km across), then the next most
# likely cell that neither lies in nor touches an earlier candidate, and so on. Whole
# groups of touching cells were too large to check: on 15 of 25 validation images one
# group held nearly all of the 50% region (200-800 cells). N_CANDIDATES are shown per
# round; the full ranking stays available (e.g. for the RQ4 simulation).
CANDIDATE_RING = 1
N_CANDIDATES = 3

# C3 target precision: the largest distance across the confirmed area (km) per level.
# The "country" level is not a size: the confirmed area must lie within one country.
PRECISION_KM = {"region": 200.0, "city": 25.0, "exact_spot": 1.0}


def parameter_hash() -> str:
    """SHA-256 of all parameter values (the UPPER_CASE names in this module).

    Hashing the values instead of the file means a comment or line-ending change
    (Windows vs the HPC) does not change the hash; a changed value always does.
    """
    values = {name: value for name, value in globals().items() if name.isupper()}
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
