# RQ3 evaluation protocol: the AI streams

Version 1, written on 2026-12-09. This protocol is fixed before any stream output on test images is looked at. Any later change goes into the change log at the bottom, with a date and a reason. Older versions remain available in git.

RQ3: *How accurate are PLONK and GLOBE, alone and together, and what does disagreement between the two say about the result?*

## 1. Images

The images and analysis sets follow [sampling_protocol.md](sampling_protocol.md), section 11:

- Every result is reported on three sets: all screened test images, the accepted images and the rejected images.
- On the screened and rejected sets, results are computed per continent, and the headline figure is the unweighted mean over the six continents. The accepted set is balanced by design and is reported directly.
- Parameters (such as the AI-layer minimum) are tuned on the validation set only and fixed before the test run.

## 2. Three sources

Each image gets results from three sources, all computed from the cached stream outputs:

| Source | Search map | Point prediction |
|---|---|---|
| PLONK | the PLONK layer (all 1,000 samples) | two versions, see below |
| GLOBE | the GLOBE layer | the coordinates of the predicted city (cities500, searched within the predicted country); if the city is not found, the Natural Earth label point of the predicted country |
| Fused | the fused search map (PLONK + GLOBE, weight 1 each) | the top-cell rule, see below |

**PLONK point, two versions.**

1. **Paper version**: the first of the 1,000 cached samples. In the PLONK paper (Dufour et al., 2024, section 4 and appendix A) the point prediction for the reported results is a single sample with guidance scale 2, without averaging or selection. The cached samples are drawn at guidance scale 2 with a fixed seed, so the first sample is the paper's method and is deterministic. Used only for comparison with published PLONK results.
2. **Top-cell version**: the mean of the samples in the highest-valued cell of the PLONK layer. It follows the same rule as the fused point, so the comparison fused vs PLONK measures the effect of adding GLOBE, not of using 1,000 samples instead of one. Used everywhere else in this protocol (sections 4 and 5).

**Fused point: the top-cell rule.** Take the cell with the highest fused value. A res-3 cell is ~110 km across, so its centre alone would add up to ~60 km of error however good the streams are. The point is therefore placed by the most precise prediction inside that cell:

1. GLOBE's predicted city, if it lies in the cell;
2. otherwise, the mean of the PLONK samples in the cell;
3. only if neither applies, the cell centre.

A midpoint between the two stream points is not used: two predictions far apart would put it where neither model points.

**Ties.** Under complete disagreement two peaks can score exactly the same: PLONK's density near GLOBE's city has fallen to its minimum, and its peak lies so far from GLOBE's predicted country that GLOBE's distance-decayed value there has fallen to its minimum too (both peaks then score 1 × 0.001). The data then hold nothing to choose between them, so a fixed convention applies: **the fused point follows GLOBE**. Reason: on the independent IM2GPS3K benchmark GLOBE beats RFM-YFCC (the PLONK model used here) at every threshold, e.g. 71.45% vs 61.83% at 750 km (Li et al., 2025, table 2). The number of ties is reported, and tied images are analysed as a separate group (section 5).

A predicted country is the country the point lies in (Natural Earth 1:50m admin 0, `ISO_A2_EH`). For GLOBE this is its own predicted country.

## 3. Metrics

### 3.1 Point accuracy

- **Distance** to the true location (great-circle, km): median per source.
- **Accuracy at thresholds**: share of images with the point within 1 / 25 / 200 / 750 / 2,500 km (roughly street / city / region / country / continent).
- **Country accuracy**: share of images whose predicted country equals the truth country.

### 3.2 Search-map quality

- **Calibration**: the share of images where the true location lies inside the 50% region, and inside the 90% region. Well calibrated means about 50% and 90%.
- **Sharpness**: the median area of the 50% and 90% regions in km². Calibration alone is not enough: a region that covers the whole world always contains the truth.

### 3.3 Time and memory

Time and peak GPU memory per image, per stream, taken from the run logs (UR7). Reported as median and maximum.

## 4. Fused against each stream alone

Three steps, each a paired comparison on the same images:

1. **Points.** Fused point against the PLONK point (top-cell version) and the GLOBE point.
   - Distance errors: Wilcoxon signed-rank test (paired, no assumption on the skewed error distribution).
   - Accuracy at each threshold and country accuracy (correct / incorrect per image): McNemar's test.
   - Holm–Bonferroni correction over the thresholds.
2. **Split by country agreement.** Step 1 repeated for images where the streams agree on the country and images where they do not. When they agree, the fused point can beat both; under complete disagreement it follows one stream and cannot.
3. **Search maps.** Fused map against each single map:
   - **Calibration**: coverage (share of images with the truth inside the 50% / 90% region) per source, with its bootstrap interval. Calibrated = the nominal level lies inside the interval; interval below = overconfident; above = too cautious. Closer to nominal is better, not higher.
   - **Sharpness**: region areas compared per image with the Wilcoxon signed-rank test.
   - Fusion counts as an improvement only if its map is sharper while staying at least as well calibrated.

**Uncertainty.** Every reported figure and every difference gets a 95% bootstrap confidence interval: the images are resampled with replacement 10,000 times, within each continent, and the analysis is repeated on each resample. The 2.5th and 97.5th percentiles form the interval. Significance tests use α = 0.05.

## 5. Disagreement between PLONK and GLOBE

Two measures, both computed from the point predictions (PLONK: top-cell version):

- **Country agreement**: PLONK's predicted country equals GLOBE's (yes / no).
- **Disagreement distance**: the great-circle distance between the PLONK point and the GLOBE point.

Tests whether disagreement is related to error:

1. Country agreement × fused country correct: chi-square test, or Fisher's exact test when a cell count is small.
2. Fused distance errors of agreeing vs disagreeing images: Mann–Whitney U test.
3. Disagreement distance vs fused distance error: Spearman rank correlation.

Descriptive:

- Fused point accuracy and calibration per disagreement band: under 200 km, 200–750 km, 750–2,500 km, over 2,500 km.
- When the countries disagree: how often PLONK is right, how often GLOBE is right, and how often neither is.
- Tied images (section 2) as a separate group.

This also shows what the "stream agreement at the claim" field on each outcome is worth.

## 6. Comparison with published results

Published results for PLONK and GLOBE are shown next to ours for orientation only, not as a direct comparison: our sample is capped per country and stratified by continent, and some published results are on other benchmarks.

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-09 | Version 1 | – |
| 2026-12-13 | Section 2: PLONK point in two versions (paper, top-cell); fused point by the top-cell rule instead of the cell centre; ties go to GLOBE. Sections 4–5: significance tests added (Wilcoxon, McNemar, Holm–Bonferroni, chi-square/Fisher, Mann–Whitney, Spearman), step split by country agreement, rule for comparing calibration and sharpness, tied images as a separate group | The cell centre adds up to ~60 km of grid error; one PLONK sample against a fused point built from many samples would not isolate the effect of fusion; ties need a fixed rule, taken from published results rather than tuned; the thesis needs tests, not only intervals. No test output had been looked at. |
| 2026-12-14 | Section 2, ties: wording follows the new AI-layer values | The GLOBE layer now decays with distance to the predicted country instead of a fixed value for land neighbours, and the PLONK layer is a kernel density instead of per-cell counts (CLAUDE.md, SDSS). The tie rule itself is unchanged. No test output had been looked at. |
