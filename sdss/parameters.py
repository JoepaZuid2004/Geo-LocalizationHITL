"""Tunable parameters of the SDSS, in one place.

These are start values: tune them on the validation set only and freeze them before the
single test run. The hash of this file is logged with every verdict, so it is always
clear which settings produced it.

Within one layer only the ratios between values matter: log-linear pooling rescales the
fused surface at the end, so multiplying a whole layer by a constant changes nothing.
"""

# Lowest value of any layer: one layer can make a cell at most 20x less likely,
# never impossible (so one wrong clue cannot rule out the true location).
MIN_VALUE = 0.05

# Clue layers: a country listed as "weak" for a clue (e.g. a minority script).
WEAK_VALUE = 0.5

# GLOBE layer: the cell with the predicted city = 1, the rest of the predicted country,
# the countries bordering it (GeoNames neighbours; the pilot's errors were mostly
# neighbouring countries), rest of the world = MIN_VALUE.
GLOBE_COUNTRY_VALUE = 0.5
GLOBE_NEIGHBOUR_VALUE = 0.4

# PLONK layer: a sample counts 1 for its own cell and this much for each neighbouring
# cell, because 1,000 samples over ~41,000 cells leave gaps next to clusters.
PLONK_NEIGHBOUR_WEIGHT = 0.5

# Decision tree.
CONTRADICTION_REGION = 0.90  # R6
SUPPORT_REGION = 0.50        # R8
CITY_SCALE_KM = 20.0         # R9
FLAT_ENTROPY = 0.9           # R5: normalised entropy above this = flat surface
