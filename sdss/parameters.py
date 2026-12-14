"""Tunable parameters of the SDSS, in one place.

These are start values: tune them on the validation set only and freeze them before the
single test run. The hash of this file is logged with every verdict, so it is always
clear which settings produced it.

Within one layer only the ratios between values matter: log-linear pooling rescales the
fused surface at the end, so multiplying a whole layer by a constant changes nothing.
"""

# Lowest value of a clue layer: one clue can make a cell at most 20x less likely,
# never impossible (so one wrong clue cannot rule out the true location).
MIN_VALUE = 0.05

# Lowest value of the AI layers (PLONK; GLOBE's rest of the world). Much lower than for
# clues, because it applies to ~40,000 cells at once: with 0.05 the cells where the AI
# sees nothing held 80-90% of the fused probability and every region became the whole
# world (pilot, 2 Dec 2026). Tune on validation so the truth falls inside the 90% region
# for ~90% of the images (calibration).
PLONK_MIN_VALUE = 0.001
GLOBE_MIN_VALUE = 0.001

# Clue layers: a country listed as "weak" for a clue (e.g. a minority script).
WEAK_VALUE = 0.5

# GLOBE layer: the cell with the predicted city = 1, the rest of the predicted country =
# GLOBE_COUNTRY_VALUE; outside the country the value falls with distance d (km) to it,
# GLOBE_COUNTRY_VALUE * exp(-d / GLOBE_DECAY_KM), down to GLOBE_MIN_VALUE (Tobler's first
# law: the pilot's errors were mostly nearby countries). 500 km gives ~0.4 one cell
# away, ~0.2 at 500 km, ~0.01 at 2,000 km, and the floor beyond ~3,100 km.
GLOBE_COUNTRY_VALUE = 0.5
GLOBE_DECAY_KM = 500.0

# PLONK layer: a Gaussian kernel density over the samples, with this bandwidth (km),
# evaluated at every cell centre. Spreads the 1,000 samples over ~41,000 cells without
# gaps; 100 km is about one cell.
PLONK_BANDWIDTH_KM = 100.0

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

# Decision tree (earlier rule set; replaced when the decision tree is built).
CONTRADICTION_REGION = 0.90  # R6
SUPPORT_REGION = 0.50        # R8
CITY_SCALE_KM = 20.0         # R9
FLAT_ENTROPY = 0.9           # R5: normalised entropy above this = flat surface
