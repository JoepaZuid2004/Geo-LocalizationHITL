# RQ4 evaluation protocol: the location detection loop

Version 2, written on 2026-12-20 (version 1: 2026-12-09). This protocol is fixed before any loop run on test images. Any later change goes into the change log at the bottom, with a date and a reason. Older versions remain available in git.

RQ4: *To what extent can the HITL system, including the location detection loop, narrow down where an image was taken?*

RQ4 is evaluated with a simulated journalist on all accepted test images, without human participants. How journalists actually use the system is not part of this protocol: it is described qualitatively in the user-evaluation chapter of the thesis.

## 1. Images

- The simulation uses the 148 accepted test images ([sampling_protocol.md](sampling_protocol.md), sections 4 and 11), with the clues annotated under section 10 of that protocol.
- The baseline is the streams alone on the same images (RQ3 on the accepted subset), so every comparison between the streams and the loop is made on the same images.

## 2. Decision-tree settings

These two settings also hold for the tool itself (see CLAUDE.md, Decision tree).

**Target precision.** Four levels:

| Level | Reached when |
|---|---|
| Country | the confirmed area lies within a single country |
| Region | the confirmed area's largest distance across is at most 200 km |
| City | … at most 25 km |
| Exact spot | … at most 1 km |

Size does not work at country level, because Russia and Luxembourg are both one country. The largest distance across is the greatest great-circle distance between two points of the confirmed area.

The simulation runs at **city** level (25 km): in this setting a journalist needs the location at city level at most.

**Strength.** Only strong location matches, strong ruled-out areas and clues shape the confirmed area. Weak and moderate external evidence shapes only the prediction surface. The confirmed area is a hard cut-off, so evidence the journalist is unsure about should not make it smaller.

## 3. The simulated journalist

The simulated journalist follows the same fixed steps for every image, so that the results depend only on the system and the annotations and can be reproduced exactly.

**Step 0: streams only.** The prediction surface from PLONK and GLOBE. This is the baseline: the same surface as in RQ3 on the accepted subset.

**Step 1: clues.** All annotated clues with route `lookup` (script, driving side, phone code, country name, place name) are entered exactly as annotated, including partly legible ones. The annotator could not see the coordinates, so these clues contain real human reading errors, and that is intended. The surface is fused again and the decision tree runs.

**Step 2: checks.** A check is **one grid cell** (res 3, about 110 km across). Which cell is checked depends on the run (section 4):

- **Without the reviewer**: the unchecked land cell with the highest fused value; cells at sea come only after all land cells. A cell counts as land if it overlaps a country (Natural Earth) or holds a cities500 place, the same rule as for the candidate areas in the app (`sdss/candidates.py`). Cells with exactly equal values are taken in order of their H3 index, so the order is deterministic.
- **With the reviewer**: before each check the AI reviewer receives the image, a text summary of the prediction surface, the evidence so far (including the cells already checked) and the annotated observations of the image: the clues with route `external` as "Observation: {type}: {value} ({text})", and the free-text observations. It names one area on its "Area to check: {place}, {country}" line. The name is resolved locally with the same resolver as a claim (GeoNames cities500 places, Natural Earth regions and countries). A place gives the cell it lies in; a region or country gives its unchecked cell with the highest fused value. If the name cannot be resolved, or its cell has already been checked, the highest-scoring unchecked land cell is checked instead (the fallback). A cell is never checked twice.

The ground truth answers each check, as a perfect check in Street View or satellite imagery would:

- truth inside the cell → a **strong location match**: a circle 1 km across, centred on the true location, source "simulated check". The confirmed area then lies within it, which meets the city-level target, so the outcome is *Located*.
- truth outside → a **moderate area ruled out**: the cell. The simulation knows the location is not there, but a real journalist who does not find a place in Street View cannot prove that it is absent, so the miss lowers the cell on the prediction surface but does not shape the confirmed area and cannot by itself contradict a claim (section 2).

After every check the surface is fused again and the decision tree runs. Without the reviewer, a miss lowers only the checked cell, so the order of the other cells does not change: checks until found then equals the truth-cell rank on the surface after step 1, with land cells ranked before cells at sea.

Why a cell and not a candidate area: a candidate area can span many cells and several countries, so one check would cover an area no journalist can search. One cell is roughly a city and its surroundings, so every check has the same size.

**Stopping.**

- The loop stops when the decision tree reaches *Located*, or after **5 checks** (*Inconclusive*). Until then the answer to C4 ("anything left to check?") is always yes.
- If C2 decides a claim (*Supported* or *Contradicted*) before *Located*, that verdict is recorded and the loop goes on to locate the image.
- **Conflicts (C1).** A misread clue can conflict with a location match: the confirmed area is then empty. The simulated journalist trusts the match, which comes from a perfect check, dismisses every clue whose layer excludes it (reason "conflicts with a location match"), and the loop continues. The number of dismissed clues is reported.

**Simplifications.** The checks are perfect: a journalist who checks the right cell is assumed to find the exact spot, so the share located follows directly from whether the right cell is reached within five checks. The main result is therefore whether, and after how many checks, the system leads the search to the right cell. The simulated journalist always follows the reviewer, so the reviewer runs show the most the reviewer can add, not how a journalist would weigh its advice. Both are reported as limitations: the simulation measures how well the system points to the places worth checking, an upper bound on what the loop can achieve.

## 4. Claims and runs

**Claims** ([sampling_protocol.md](sampling_protocol.md), section 8):

- The true claim is the cities500 place nearest to the true location.
- The false claim is a cities500 place at 25, 200, 750 or 2,500 km from the true location (±10%). The distances rotate over the accepted images in screening order, so every distance gets the same number of images, and the place within a distance is drawn at random (seed 0). Whether the false place lies in the same country as the true location is recorded.
- A claim is a place claim: the place plus the claim radius (20 km), with the near-claim margin (20 km) for *Contradicted* (CLAUDE.md, Decision tree).

A claim never enters the prediction surface; the decision tree compares it with the confirmed area after every step. The only way a claim can steer the search is through the AI reviewer, when the journalist shares it as context.

**Four runs per image:**

1. **Without the reviewer.**
2. **With the reviewer, without a claim.**
3. **With the reviewer, which receives the true claim as context.**
4. **With the reviewer, which receives the false claim as context.**

The context is the fixed sentence "The source says this photo was taken in {place}, {country}." In runs 1 and 2 the claim cannot influence the checks, so the verdicts for the true and the false claim are both read from the same run (the decision tree is evaluated once for each claim after every step). In runs 3 and 4 the verdict is read for the claim that was shared.

## 5. Measures and comparisons

### 5.1 Detection

**Checks until found** (main measure): the number of checks until the cell containing the truth is checked, 1 to 5, or "not found". "Not found" is ranked as the worst value, so no number has to be invented for it. Compared across three stages on the same images:

- the streams alone: the truth-cell rank on the fused surface of RQ3, with land cells ranked before cells at sea as in section 3 (rank > 5 = not found);
- the streams plus the clues: run 1;
- the streams plus the clues and the reviewer: run 2.

Omnibus test first, as in RQ3: checks until found with the **Friedman test**, found within five checks (yes / no) with **Cochran's Q test**. Only if the omnibus test is significant are the three pairs compared: the **Wilcoxon signed-rank test** (zero differences by Pratt's method) and **McNemar's test** respectively, Holm–Bonferroni corrected over the pairs. Streams → clues is what the human clues add; clues → reviewer is what the AI reviewer adds.

**Narrowing by the clues.** Per image, the surface after step 0 against the surface after step 1: the area of the 50% and 90% regions with the Wilcoxon signed-rank test, and whether each region contains the truth with McNemar's test. Narrowing is only useful if the truth stays inside.

**Outcomes.** The share of *Located* and *Inconclusive* per run.

**Reviewer behaviour** (descriptive): how often its suggested area lies in GLOBE's predicted cell or in the top cell of the PLONK layer (both are in its input), and how often the fallback is needed.

**Clue errors** (descriptive): the number of images where the entered clues exclude the true country, and the number of clues dismissed because of a conflict.

### 5.2 Verification

- **Confusion matrix** per run: true / false claim against *Supported* / *Contradicted* / *Inconclusive* (with its reason). *Supported* for a true claim and *Contradicted* for a false claim are correct.
- **Precision and recall of *Supported* and of *Contradicted***; those of *Contradicted* also per false-claim distance. Expected by design: a false claim at 25 km lies within the claim radius plus the near-claim margin of the truth, so it can rarely be contradicted.
- **False-support rate**: false claims that end *Supported*, with its exact 95% interval (Clopper & Pearson, 1934). The safety measure; should be close to 0. A bootstrap interval does not work here: if no false claim ends *Supported*, every resample gives 0 as well and the interval would be 0 to 0.
- **Checks until a verdict** per run.

### 5.3 Sharing the claim with the reviewer

Runs 3 and 4 against run 2, on the same images:

- **Checks until found**: Wilcoxon signed-rank test (run 3 vs 2; run 4 vs 2).
- **Reviewer bias**, on the reviewer's first suggestion per image (later suggestions depend on the first): whether it lies within the claim area, run 4 vs run 2, with McNemar's test; its distance to the claimed place, run 4 vs run 2, with the Wilcoxon signed-rank test. Both also per false-claim distance, descriptively. A suggestion that cannot be resolved is counted separately.
- **Significance level.** The three run 4 tests (checks until found, first suggestion within the claim area, distance to the claimed place) look for harm: does a false claim steer the reviewer? Missing a real bias is the worse mistake there, so they use α = 0.10, Holm–Bonferroni corrected over the three. Run 3 vs 2 asks whether a true claim helps and uses α = 0.05.

### 5.4 Uncertainty

- The same bootstrap as in the RQ3 protocol, section 4: 10,000 resamples within each continent, 95% intervals (the false-support rate has an exact interval, section 5.2). Tests use α = 0.05, with the Holm–Bonferroni correction within each set of related tests; only the tests for harm by a false claim use α = 0.10 (section 5.3). The level follows from which mistake is worse, a false alarm or a missed effect (Lakens et al., 2018), and is fixed before any result on test images.
- With 23 to 25 images per continent, continent-level results are descriptive only.
- Whole population: the acceptance rate times the share located among the accepted images (sampling protocol, section 11), descriptive.

## 6. The AI reviewer

- **Model**: an open-weight vision-language model with an open-source licence, not GLOBE (GLOBE's fine-tuning targets location prediction, not following a structured review prompt). The model is chosen and recorded here before the test run.
- **Settings**: temperature 0, seed 0, on an A40 GPU; model version, prompt hash and GPU type logged with every call. Determinism is checked on validation images, as for GLOBE.
- **Prompt**: developed and fixed on validation images only, before any reviewer run on test images. The prompt file is versioned in `prompts/`.
- In the runs the reviewer never sees the ground truth, the coordinates or the country label, and sees a claim only as the context of runs 3 and 4.

## 7. Seeds

| Draw | Seed |
|---|---|
| False-claim places | 0 (sampling protocol, section 9) |
| Bootstrap | 0 |
| Reviewer inference | 0 |

## 8. Sample size and power

The 148 accepted images were fixed by the sampling protocol before any stream was run. Power is assessed as a sensitivity analysis, in the same way as the RQ3 protocol, section 8: the smallest effect each test detects with 80% power at α = 0.05, two-sided, about 2.80 standard errors.

| Test | Images | Smallest detectable effect | Basis |
|---|---|---|---|
| Checks until found, pairs of stages or runs (Wilcoxon) | 148 | d = 0.24 | 2.80 / √(0.955 n) |
| Found within five checks; region contains the truth (McNemar) | 148 | 10–13 percentage points | 2.80 · √(ψ / n) (Connor, 1987), assuming the two conditions differ on ψ = 20–30% of the images |
| The two run 4 vs run 2 Wilcoxon tests, α = 0.10 | 148 | d = 0.21 | 2.49 / √(0.955 n) (1.64 + 0.84) |
| First suggestion within the claim area, run 4 vs run 2 (McNemar), α = 0.10 | 148 | 9–11 percentage points | 2.49 · √(ψ / n), ψ = 20–30% |
| False-support rate, if no false claim ends *Supported* | 148 | exact 95% interval 0–2.5% | 1 − 0.025^(1/n) (Clopper & Pearson, 1934) |
| The same, per false-claim distance | 37 | exact 95% interval 0–9.5% | as above |

- The Holm–Bonferroni correction raises these effects by up to about 15% for the first test of a set.
- The simulation detects medium effects: for example, the reviewer must raise the share found within five checks by at least 10 to 13 percentage points to be detected reliably. A smaller real gain may not reach significance; it is then reported as inconclusive, with its confidence interval, not as evidence of no effect.
- Results per false-claim distance and per continent stay descriptive (37 and 23–25 images).
- ψ is estimated on the validation set before the test run (how often the clues or the reviewer change whether the truth is found). If it differs clearly from 20–30%, the table is recomputed and the change logged here before any loop run on test images.

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-09 | Version 1 | – |
| 2026-12-13 | Section 2: simulation at city level (25 km) only, no longer also at country level. Section 4: claim verdicts as a confusion matrix with precision and recall of *Contradicted*; Wilcoxon and McNemar tests for loop vs streams; continent results descriptive only | City level is the most precise location a journalist needs in this setting; tests in line with the RQ3 protocol. No loop output had been looked at. |
| 2026-12-13 | Section 3: a check is one grid cell instead of a candidate area; a miss is a moderate instead of a strong area ruled out; at most 5 instead of 10 checks; a cell is never checked twice | A candidate area can be too large to search in one check; not finding a place does not prove it is absent; fewer checks because of time constraints. No loop output had been looked at. |
| 2026-12-13 | Section 4.2: "Located correct" removed from the simulation measures | In the simulation the match is placed on the truth, so *Located* is always correct; correctness is measured in the sessions (section 5). |
| 2026-12-20 | Version 2. Simulation only: the journalist sessions move to the user evaluation (qualitative, outside this protocol). 148 instead of 150 images. The AI reviewer joins the simulation: it chooses each check (with a fallback to the highest-scoring cell) and receives the annotated observations; the observation step without effect is removed. Four runs per image (without reviewer; with reviewer without claim; with the true / the false claim as context). Measures: checks until found across streams → clues → reviewer as the main measure, with Friedman / Cochran's Q before Wilcoxon / McNemar as in RQ3; narrowing by the clues; precision and recall of *Supported* added; reviewer bias on the first suggestion per image; reviewer behaviour and clue errors. Removed: loop vs streams on city precision (trivial: the streams never locate), distance from the top candidate, the observations crop (no boxes are recorded). Section 6 added: the reviewer, not GLOBE | Supervisor feedback: an MSc thesis cannot do both user research and computational research properly, so RQ4 is evaluated computationally and the journalist part becomes a qualitative showcase. The reviewer is part of the loop RQ4 asks about and the only component that can use the clues without a lookup table and the free-text observations. Tests follow the RQ3 protocol. Screening and annotation were complete; no loop or reviewer run on test images had been made, and no result on test images had been looked at. |
| 2026-12-28 | Section 8 added: sample size and power (sensitivity analysis: smallest effect detectable with 80% power per test; rule of three for the false-support rate) | Supervisor feedback: show that the tests have enough power for the fixed sample size, decided before the analysis. No loop or reviewer run on test images had been made. |
| 2026-12-30 | Sections 5.3, 5.4 and 8: α = 0.10 for the three tests of whether a false claim steers the reviewer, with Holm–Bonferroni over those three; run 3 vs 2 separate at α = 0.05. Section 5.2: exact instead of bootstrap interval for the false-support rate | The supervisor advised to choose α by what a test should find: for harm, a missed effect is the worse mistake. A bootstrap interval has no width when the rate is 0. No loop or reviewer run on test images had been made. |
| 2026-12-30 | Sections 3 and 5.1: land cells are checked before cells at sea | The tuned PLONK kernel is wide (750 km) and gives open water a high value: on validation the top fused cell lay at sea for 14 of 150 images. A journalist cannot check open water in Street View, so such a check would be wasted. The land layer added to the surface the same day (rq3_protocol.md) lowers the sea but does not exclude it, so the rule stays. No loop or reviewer run on test images had been made. |
