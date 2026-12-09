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
| PLONK | the PLONK layer | the first of the 1,000 cached samples |
| GLOBE | the GLOBE layer | the coordinates of the predicted city (cities500, searched within the predicted country); if the city is not found, the Natural Earth label point of the predicted country |
| Fused | the fused search map (PLONK + GLOBE, weight 1 each) | the centre of the H3 cell with the highest fused value |

**Why the first PLONK sample.** In the PLONK paper (Dufour et al., 2024, section 4 and appendix A) the point prediction for the reported results is a single sample with guidance scale 2, without averaging or selection. The cached samples are drawn at guidance scale 2 with a fixed seed, so the first sample is the paper's method and is deterministic. The other 999 samples are used only for the PLONK layer.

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

Fused is compared with PLONK and with GLOBE on the same images, per image: the difference in distance, and the difference in country accuracy, calibration and region area.

**Uncertainty.** Every reported figure and every difference gets a 95% bootstrap confidence interval: the images are resampled with replacement 10,000 times, within each continent, and the analysis is repeated on each resample. The 2.5th and 97.5th percentiles form the interval. A difference counts as clear when its interval excludes 0.

## 5. Disagreement between PLONK and GLOBE

Two measures, both computed from the point predictions:

- **Country agreement**: PLONK's predicted country equals GLOBE's (yes / no).
- **Disagreement distance**: the great-circle distance between the PLONK point and the GLOBE point, in bands: under 200 km, 200–750 km, 750–2,500 km, over 2,500 km.

Analysis:

1. Fused point accuracy and calibration (section 3), split by country agreement and by distance band.
2. When the countries disagree: how often PLONK is right, how often GLOBE is right, and how often neither is.

This also shows what the "stream agreement at the claim" field on each outcome is worth.

## 6. Comparison with published results

The PLONK and GLOBE papers report results on OSV-5M. Our sample is capped per country and stratified by continent, so it differs from the full test split. Published figures are shown next to ours for orientation only, not as a direct comparison.

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-09 | Version 1 | – |
