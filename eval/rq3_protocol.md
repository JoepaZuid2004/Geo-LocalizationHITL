# RQ3 evaluation protocol: the AI streams

Version 3, written on 2026-12-19 (version 1: 2026-12-09; version 2: 2026-12-18). This protocol is fixed before any stream output on test images is looked at. Any later change goes into the change log at the bottom, with a date and a reason. Older versions remain available in git.

RQ3: *How accurate are PLONK and GLOBE, alone and together, and what does (dis)agreement between the two say about the result?*

## 1. Images

The images follow [sampling_protocol.md](sampling_protocol.md), section 11:

- **Screened set** (all screened test images): screening followed a fixed random order within each continent, so this is a random sample stratified by continent, drawn from a pool capped at 30 images per country. It gives the overall performance of the streams.
- **Accepted subset** (images with a checkable clue): the baseline against which the location detection loop is compared in RQ4.
- **Rejected subset**: used only as a comparison group for the effect of the image selection (section 6).

Every measure and comparison in sections 3–5 is computed on both the screened set and the accepted subset, except where a section says otherwise.

- **All images of a set together.** Tests and headline figures are computed over all images of a set at once, so every image counts once and the full sample size is used. Screening stopped at a different point in each continent, so continents with few clues (such as Europe) contribute more screened images and weigh more; this is stated with the results. As a check, each headline figure is also computed as the unweighted mean of the six continent figures.
- **Per continent: descriptive only.** Figures per continent are reported with their bootstrap intervals, without significance tests: splitting a set into six continents (195 to 426 screened images each, 23 to 25 accepted) lowers the power of each test, and six times as many tests raise the chance of a false positive.
- Parameters (such as the AI-layer minimum) are tuned on the validation set only and fixed before the test run.
  - *Grid*: PLONK bandwidth 100 / 250 / 500 / 1,000 km × AI-layer minimum 0.0001 / 0.001 / 0.01 (PLONK and GLOBE alike) × GLOBE distance decay 250 / 500 / 1,000 km: 36 combinations on the 150 validation images (`eval/rq3_tuning.py`).
  - *Second, last round*: PLONK bandwidth 750 / 1,000 / 1,500 km × minimum 0.002 / 0.003 / 0.005 / 0.01 × GLOBE decay 250 / 500 / 1,000 km, with the same rule. If again none qualifies, the combination closest to the nominal levels is taken (measured by the region that is furthest off).
  - *Result*: bandwidth 750 km, minimum 0.005, decay 1,000 km. On validation the 50% / 90% regions contain the truth in 46.0% / 85.3% of the images (start values: 27.3% / 73.3%). In cross-validation the minimum and the decay were the same in all five folds; the bandwidth was 1,000 km in three and 750 km in two.
  - *Land layer, and a third round*: after the second round a fixed land layer is added to every prediction surface (section 2): cells at sea get 0.05, land cells 1. The value is the lowest value of a clue and is not tuned. Because this changes the map, the grid of the second round is run once more with the same rule, and the rule's choice is taken. *Result*: the same values (750 km, 0.005, 1,000 km), with coverage 46.0% / 85.3% and a median 90% region of 10.6 instead of 14.3 million km². In cross-validation they were chosen in three of the five folds; the other two took a bandwidth of 1,000 km, one of them with a minimum of 0.01.
  - *Choice*: calibration of the fused search map first, then sharpness. A combination qualifies when the 50% and the 90% region each contain the truth within 5 percentage points of their nominal level; of those, the smallest median 90% region wins. The distance error plays no part: tuning until fusion wins would decide RQ3 in advance.
  - *Stability*: the choice is repeated in 5-fold cross-validation (choose on four parts, measure on the fifth), to see whether it depends on a few images.

## 2. Three sources

Each image gets results from three sources, all computed from the cached stream outputs. Each source has two outputs, evaluated separately:

- a **point prediction**, the single most likely location; its distance error is the great-circle distance from that point to the true location. A distance is always measured from a point, never from a surface.
- a **prediction surface**, which scores every grid cell on how likely it is to contain the location: for PLONK and GLOBE their evidence layer, for both combined the fused search map. All three also include the same land layer (a cell at sea counts 20× less; a cell is land if it overlaps a country or holds a cities500 place), so a difference between them comes from the streams. A surface is judged as a whole, without reducing it to a point (section 3.2).

| Source | Prediction surface | Raw point prediction |
|---|---|---|
| PLONK | the PLONK layer: a kernel density over all 1,000 samples | the first sample |
| GLOBE | the GLOBE layer | the coordinates of the predicted city (cities500, searched within the predicted country); if the city is not found, the Natural Earth label point of the predicted country |
| Fused | the fused search map (PLONK + GLOBE + land, weight 1 each, log-linear pooling) | the top-cell rule, see below |

**Raw predictions, as the authors intended.** PLONK's raw prediction is the first of the 1,000 cached samples: in the PLONK paper (Dufour et al., 2024, section 4 and appendix A) the point prediction is a single sample with guidance scale 2, without averaging or selection. The cached samples are drawn at guidance scale 2 with a fixed seed, so the first sample is the authors' method and is deterministic. GLOBE's raw prediction is its predicted city. The main comparison (section 4) is between the fused prediction and these raw predictions.

**PLONK top-cell prediction (secondary).** The mean of the samples in the highest-valued cell of the PLONK surface. It follows the same rule as the fused prediction, so it separates the two differences between raw PLONK and fused: raw PLONK → PLONK top-cell is what using all 1,000 samples adds; PLONK top-cell → fused is what adding GLOBE adds.

**Fused prediction: the top-cell rule.** Take the cell with the highest fused value. A res-3 cell is ~110 km across, so its centre alone would add up to ~60 km of error however good the streams are. The point is therefore placed by the most precise prediction inside that cell:

1. GLOBE's predicted city, if it lies in the cell;
2. otherwise, the mean of the PLONK samples in the cell;
3. only if neither applies, the cell centre.

A midpoint between the two stream points is not used: two predictions far apart would put it where neither model points.

**Ties.** Under complete disagreement two peaks can score exactly the same: PLONK's density near GLOBE's city has fallen to its minimum, and its peak lies so far from GLOBE's predicted country that GLOBE's distance-decayed value there has fallen to its minimum too (both peaks then score 1 × the minimum). The data then hold nothing to choose between them, so a fixed convention applies: **the fused prediction follows GLOBE**. Reason: on the independent IM2GPS3K benchmark GLOBE beats RFM-YFCC (the PLONK model used here) at every threshold, e.g. 71.45% vs 61.83% at 750 km (Li et al., 2025, table 2). The number of ties is reported, and tied images are analysed as a separate group (section 5).

A predicted country is the country the point lies in (Natural Earth 1:50m admin 0, `ISO_A2_EH`). For GLOBE this is its own predicted country.

## 3. Metrics

### 3.1 Point accuracy

- **Primary measure: the median distance error** (great-circle, km). Geolocation errors are heavily skewed: a single prediction on the wrong continent weighs as much in a mean as a hundred accurate ones, so the median describes the typical image better than the mean or the maximum. Neither the mean nor the maximum is reported.
- Secondary, as common in the geolocation literature (Hays & Efros, 2008; Vo et al., 2017):
  - **Accuracy at thresholds**: share of images with the point within 1 / 25 / 200 / 750 / 2,500 km (roughly street / city / region / country / continent).
  - **Country accuracy**: share of images whose predicted country equals the truth country.

### 3.2 Prediction-surface quality

**Regions.** The 50% region is formed by adding cells in order of score, highest first, until together they hold half of the surface's total score; the 90% region continues until 90%. The cells of a region need not be adjacent: a surface that is uncertain between places gives a region of several patches. Smaller regions (such as 10% or 25%) are not used: at res 3 they often consist of a single cell, so their size says nothing, and how precisely a surface points is captured by the truth-cell rank. The 50% and 90% regions are also what the tool shows the journalist.

- **Calibration**: the share of images whose true location lies inside the 50% region, and inside the 90% region. A surface is calibrated when its regions contain the truth as often as they claim: the 50% region in about half of the images, the 90% region in about nine out of ten.
- **Sharpness**: how small the area is that the surface points to. Following Gneiting et al. (2007), a forecast should be as sharp as possible while staying calibrated: calibration alone is not enough, because a region covering the whole world always contains the truth. Measured per image as the area in km² of the 50% and 90% regions, summarised by the median. A region holds at least one cell, so at res 3 no region is smaller than one cell (~12,400 km² on average).
- **Truth-cell rank**: the cells are ordered by score, highest first; the truth-cell rank is the position of the cell that contains the true location (1 = the top cell). Cells with equal values share the mean of their positions. Reported as the median and as the share of images with rank ≤ 1, ≤ 5 and ≤ 25. It needs no point and no region threshold, and it links RQ3 to RQ4: without clues, it is the number of checks the simulated journalist of RQ4 needs to find the truth, one cell per check.

### 3.3 Time and memory

Time and peak GPU memory per image, per stream, taken from the run logs and the `duration_s` field of each cached output (UR7). Reported as median and maximum.

## 4. Fused against each stream alone

All tests are paired: the sources are compared on the same images. The main comparison is fused vs raw PLONK vs GLOBE; the PLONK top-cell prediction is a secondary analysis, compared with raw PLONK and with fused in the same way.

1. **Points: omnibus test first.** For each measure, the pairs are compared only if its omnibus test is significant.
   - Distance errors: **Friedman test** over raw PLONK, GLOBE and fused. If significant, three pairs are compared with the **Wilcoxon signed-rank test**: fused vs PLONK (does adding GLOBE improve on PLONK?), fused vs GLOBE (does adding PLONK improve on GLOBE?) and PLONK vs GLOBE (which model is better on its own?), Holm–Bonferroni corrected over the three pairs. Both tests use ranks, so they make no assumption on the skewed error distribution.
   - Accuracy at each threshold and country accuracy (correct / incorrect per image): **Cochran's Q test** over the three sources, Holm–Bonferroni corrected over the six measures (five thresholds and country); where it is significant, the three pairs are compared with **McNemar's test**, Holm–Bonferroni corrected over the pairs.
   - Zero differences are common, because the fused prediction is often exactly GLOBE's city. The standard Wilcoxon test would leave them out and test only the images where the two differ, which can overstate the difference; zero differences are therefore handled with Pratt's method (Pratt, 1959), which keeps them in the ranking without a sign. Tied ranks in the Friedman test get their mean rank with the usual tie correction.
2. **Split by country agreement.** The pairwise comparisons of step 1 repeated for images where the streams agree on the country and images where they do not. When they agree, the fused prediction can improve on both; when they disagree, it largely follows one of the two (GLOBE in a tie), so its gain comes mainly from following the better stream.
3. **Prediction surfaces.** The fused search map against each evidence layer:
   - **Calibration**: coverage (share of images with the truth inside the 50% / 90% region) per surface, with its bootstrap interval. Calibrated = the nominal level lies inside the interval; interval below = overconfident (the regions contain the truth less often than claimed); above = too cautious. Closer to nominal is better, not higher.
   - **Sharpness** (50% and 90% region area) and **truth-cell rank**: Friedman test over the three surfaces, Holm–Bonferroni corrected over these three measures; where significant, the three pairs with the Wilcoxon signed-rank test as in step 1.
   - Fusion counts as an improvement only if its surface is sharper while staying at least as well calibrated.

**Uncertainty.** The models are deterministic, so running them again would give the same results; the remaining uncertainty lies in which images happened to be sampled. Every reported figure and every difference therefore gets a 95% bootstrap confidence interval: from the cached results, the images are resampled with replacement 10,000 times, within each continent (the sample was drawn per continent), and every measure is recomputed on each resample. The 2.5th and 97.5th percentiles form the interval. Significance tests use α = 0.05, with the Holm–Bonferroni correction within each set of related tests; the Friedman test on the median distance error, the primary measure, stands alone.

## 5. (Dis)agreement between PLONK and GLOBE

The unit of analysis is the image; each image is counted once. Both measures use the raw predictions of the two streams:

- **Country agreement**: PLONK's predicted country equals GLOBE's (yes / no).
- **Disagreement distance**: the great-circle distance between PLONK's and GLOBE's raw predictions (km).

Two hypotheses, Holm–Bonferroni corrected over the two:

1. **When the streams agree, the fused country is more often correct.** Each image falls into one of four groups (agree / disagree × fused country correct / wrong): chi-square test of independence. It fits because every image appears once, images are independent, and with the screened set every group is far above the expected count of 5 the test needs. Reported also as two proportions with bootstrap intervals, *fused country correct when the streams agree* and *when they disagree*: these are the figures a journalist needs to read the agreement field.
2. **The further apart the two predictions, the larger the fused distance error.** Disagreement distance vs fused distance error: Spearman rank correlation. Part of this correlation is automatic: when the fused prediction follows one stream and the other was right, the fused error is roughly the disagreement distance. The correlation therefore shows how well disagreement distance works as a warning sign, not why the models fail.

The tests run on the screened set; on the accepted subset the same figures are reported without tests.

Descriptive:

- Median fused distance error for agreeing and for disagreeing images.
- Fused accuracy and calibration per disagreement band: under 200 km, 200–750 km, 750–2,500 km, over 2,500 km.
- When the countries agree: how often that shared country is correct (agreeing and both wrong is the case where agreement gives false confidence).
- When the countries disagree: how often PLONK is right, how often GLOBE is right, and how often neither is.
- Tied images (section 2) as a separate group: how many, and how often PLONK or GLOBE was right on them.

This also shows what the "stream agreement at the claim" field on each outcome is worth.

## 6. Effect of the image selection

Screening keeps images with a checkable clue, which may also be easier for the streams (GLOBE reads text, PLONK does not). This section asks whether the selection changes the performance of PLONK, GLOBE and fused: for all, some or none.

- All measures of sections 3.1 and 3.2 are reported separately for the accepted and the rejected subset, together with the difference (accepted − rejected) and its 95% bootstrap interval. The difference counts as significant when the interval excludes 0.
- The rejected subset comes mostly from continents where clues were rare, so a raw difference could reflect the continent rather than the clue. The difference is therefore computed within each continent first and averaged over the six continents; the bootstrap resamples within continent.
- **Does the selection help one stream more?** The difference for GLOBE is compared with the difference for PLONK in the same way: the difference between the two differences, with its bootstrap interval.

## 7. Comparison with published results

Published results for PLONK and GLOBE are shown next to ours for orientation only, not as a direct comparison: our sample is capped per country and stratified by continent, and the published results are on other benchmarks (as far as known, PLONK_YFCC has no published result on OSV-5M).

## 8. Sample size and power

The sample sizes were fixed by the sampling protocol before any stream was run (25 accepted images per continent, giving 1,847 screened and 148 accepted images). Power is therefore assessed as a sensitivity analysis (Cohen, 1988): for each test, the smallest effect it detects with 80% power at α = 0.05, two-sided. A test reaches that power when the effect is about 2.80 standard errors (1.96 for α plus 0.84 for the power), so each figure below is 2.80 times the standard error of its comparison.

| Test | Images | Smallest detectable effect | Basis |
|---|---|---|---|
| Distance error, pairs (Wilcoxon) | 1,847 / 148 | d = 0.07 / 0.24 | 2.80 / √(0.955 n); d = mean difference / SD of the differences; 0.955 = efficiency of the Wilcoxon test relative to the t-test |
| Within a threshold or country correct, pairs (McNemar) | 1,847 / 148 | 3 / 10–13 percentage points | 2.80 · √(ψ / n) (Connor, 1987), assuming the two sources differ on ψ = 20–30% of the images |
| Agreement × fused country correct (chi-square) | 1,847 | 7 percentage points | 2.80 · √(p(1−p)(1/n₁ + 1/n₂)), assuming 40% of images agree and p = 0.5 |
| Disagreement distance vs fused error (Spearman) | 1,847 | ρ = 0.07 | 2.80 / √(n − 3) |
| Effect of the selection, country accuracy | 148 vs 1,699 | 12 percentage points | as for chi-square, with p = 0.4 |

- The Holm–Bonferroni correction makes the first test of a set stricter (α / 3 for three pairs), which raises these effects by up to about 15%.
- On the screened set the tests detect small effects. On the accepted subset, and for the effect of the selection, only medium effects are detected; a smaller real difference may not reach significance. A non-significant result is then reported as inconclusive, with its confidence interval, not as evidence of no effect.
- The assumptions (ψ, the share of agreeing images, p) are estimated on the validation set before the test run. If they differ clearly from the values above, the table is recomputed and the change logged here before any result on test images is computed.

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-09 | Version 1 | – |
| 2026-12-13 | Section 2: PLONK point in two versions (paper, top-cell); fused point by the top-cell rule instead of the cell centre; ties go to GLOBE. Sections 4–5: significance tests added (Wilcoxon, McNemar, Holm–Bonferroni, chi-square/Fisher, Mann–Whitney, Spearman), step split by country agreement, rule for comparing calibration and sharpness, tied images as a separate group | The cell centre adds up to ~60 km of grid error; one PLONK sample against a fused point built from many samples would not isolate the effect of fusion; ties need a fixed rule, taken from published results rather than tuned; the thesis needs tests, not only intervals. No test output had been looked at. |
| 2026-12-14 | Section 2, ties: wording follows the new AI-layer values | The GLOBE layer now decays with distance to the predicted country instead of a fixed value for land neighbours, and the PLONK layer is a kernel density instead of per-cell counts (CLAUDE.md, SDSS). The tie rule itself is unchanged. No test output had been looked at. |
| 2026-12-18 | Version 2. RQ wording: "(dis)agreement". Section 1: pooled headline, per continent descriptive only, continent mean as a check. Section 2: points and surfaces judged separately. Section 3: median distance error as primary measure, mean secondary, maximum not used; sharpness defined (Gneiting et al., 2007) with the one-cell floor; truth-cell rank added. Section 4: Friedman and Cochran's Q as omnibus tests before the pairwise tests, PLONK–GLOBE added as a pair, Pratt's method for zero differences. Section 5: variables, hypotheses and the fit of each test spelled out, proportions reported, Spearman caveat, Holm over the three tests. Section 6 added: effect of the image selection | Supervisor feedback: a primary measure and an omnibus test were missing, per-continent testing loses power, the distance from a prediction surface and the notion of sharpness were unclear, the (dis)agreement analysis was underspecified, and the effect of the selection on each stream should be tested. The truth-cell rank measures the map without a point and links RQ3 to the RQ4 simulation. Screening and annotation were complete; the test stream outputs had been checked for completeness only, and no accuracy or other result on test images had been computed or looked at. |
| 2026-12-19 | Version 3. Section 1: two sets (screened, accepted) with every measure computed on both; rejected only as comparison group in section 6; per-continent power argument corrected (195–426 screened images per continent). Section 2: the main comparison uses the raw predictions as the authors intended (PLONK first sample, GLOBE city); PLONK top-cell becomes a secondary analysis that separates the effect of the 1,000 samples from that of adding GLOBE; terms: evidence layers and fused search map, together prediction surfaces. Section 3: mean error dropped; regions defined, non-adjacent cells allowed, smaller regions not used. Section 4: the three pairs named, Friedman with Holm also for the surface measures, Pratt's method explained, split-by-agreement wording corrected. Section 5: raw predictions; Mann–Whitney test dropped (descriptive median per group instead); Fisher fallback dropped; Holm over two tests. Section 6: the Cochran–Mantel–Haenszel test and the NO_CLUE-only check replaced by within-continent differences with bootstrap intervals. Section 7: published results are on other benchmarks | Written while drafting the methods text: RQ3 asks whether fusion improves on the models as their authors use them, so the raw predictions are the reference and the top-cell PLONK prediction only explains where a gain comes from; the mean has no role once the median is primary; the Mann–Whitney test repeated what the chi-square test and the Spearman correlation already cover; with 1,847 images no expected count falls below 5; one form of test (differences with intervals) for the selection effect is simpler to report and read. No result on test images had been computed or looked at. |
| 2026-12-28 | Section 8 added: sample size and power (sensitivity analysis: smallest effect detectable with 80% power per test) | Supervisor feedback: show that the tests have enough power for the fixed sample sizes, decided before the analysis. No result on test images had been computed or looked at. |
| 2026-12-30 | Section 1: the parameter grid, the rule for choosing and the stability check written down | Fixed before the tuning run on the validation set, so the outcome cannot shape the rule. At the start values the fused map was overconfident on validation (90% region: 73%). No result on test images had been computed or looked at. |
| 2026-12-30 | Section 1: a second and last round with finer values, and what happens if none qualifies | In the first round no combination qualified. With a minimum of 0.001 the 90% region held the truth in at most 77% of the validation images, with 0.01 in at least 93%, and nothing in between had been tried; the widest PLONK bandwidth (1,000 km) did best and lay at the edge of the grid. Written down before the second round was run. No result on test images had been computed or looked at. |
| 2026-12-30 | Section 1: result of the tuning; `sdss/parameters.py` changed accordingly | The rule picked it in the second round. The values are fixed for good at the parameter freeze, together with the remaining open points (grid resolution, the map after confirmed evidence). No result on test images had been computed or looked at. |
| 2026-12-30 | Sections 1 and 2: a land layer on all three surfaces, and a third tuning round with the grid and rule of the second | The tuned PLONK kernel is wide and also gives open water a high value: on validation the sea held on average 39% of the fused map and the top cell for 14 of 150 images. Leaving out PLONK's samples at sea made no difference (the median image has none). A trial on validation at the values of the second round showed the same coverage (46% / 85%) and a 26% smaller median 90% region; the median distance error rose from 1,275 to 1,322 km, which plays no part in the choice. Written down before the third round was run. No result on test images had been computed or looked at. |
| 2026-12-30 | Section 1: result of the third round; the tuned values stay the same | The rule picked them again. No result on test images had been computed or looked at. |
