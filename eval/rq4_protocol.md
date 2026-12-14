# RQ4 evaluation protocol: the location detection loop

Version 1, written on 2026-12-09. This protocol is fixed before any loop run on test images. Any later change goes into the change log at the bottom, with a date and a reason. Older versions remain available in git.

RQ4: *To what extent can the HITL system, including the location detection loop, narrow down where an image was taken?*

RQ4 has two parts: a simulation on all accepted test images, which gives the main numbers, and sessions with two journalists, which test the loop with real people.

## 1. Images and sets

- The simulation uses the 150 accepted test images ([sampling_protocol.md](sampling_protocol.md), section 4).
- Each image runs in the three claim conditions of the sampling protocol, section 8: no claim, a true claim and a false claim.
- The loop is compared with the streams alone on the same images, and the result for the whole population is reported as the sampling protocol, section 11 describes.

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

**Strength.** Only strong location matches, strong ruled-out areas and clues shape the confirmed area. Weak and moderate external evidence shapes only the search map. The confirmed area is a hard cut-off, so evidence the journalist is unsure about should not make it smaller.

## 3. The simulated journalist

The simulated journalist follows the same fixed steps for every image, so that the results depend only on the system and the annotations.

**Step 0: streams only.** The search map from PLONK and GLOBE. This is the baseline: the same numbers as RQ3 on the accepted set.

**Step 1: clues.** All annotated clues with route `lookup` (script, driving side, phone code, country name, place name) are entered exactly as annotated, including partly legible ones. The annotator could not see the coordinates, so these clues contain real human reading errors, and that is intended. The map is fused again and the decision tree runs.

**Step 2: observations for the AI reviewer.** Clues with route `external` (road markings, bollards, brands, …) have no lookup table. The simulated journalist sends each one to the AI reviewer as a fixed message, "Observation: {value} ({text})", with a crop of its box if it has one. These messages do not change the search map. With the checks of step 3 the reviewer's answers cannot change any outcome either, so evaluating the reviewer is not part of this protocol.

**Step 3: checks.** A check is **one grid cell** (res 3, about 110 km across). The simulated journalist checks the cell with the highest fused value that has not been checked yet; a cell is never checked twice. The ground truth answers each check, as a perfect check in Street View or satellite imagery would:

- truth inside the cell → a **strong location match**: a circle 1 km across, centred on the true location, source "simulated check";
- truth outside → a **moderate area ruled out**: the cell. Not finding a place in Street View does not prove that it is absent, so the miss lowers the cell on the search map but does not shape the confirmed area (section 2).

After every check the map is fused again and the decision tree runs. A miss lowers only the checked cell, so the order of the other cells does not change: the simulated journalist works down the ranking of the map after step 1, and checks until found equals the rank of the true cell. The rule "never twice" is needed because ×0.2 does not always push a dominant cell below the next one.

Why a cell and not a candidate area: a candidate area can span many cells and several countries, so one check would cover an area no journalist can search. One cell is roughly a city and its surroundings, so every check has the same size.

**Stopping.**

- The loop stops when the decision tree reaches *Located*, or after **5 checks** (*Inconclusive*). Until then the answer to C4 ("anything left to check?") is always yes.
- If C2 decides the claim (*Supported* or *Contradicted*) before *Located*, that claim verdict is recorded and the loop goes on to locate the image.
- **Conflicts (C1).** A wrong clue can conflict with a location match. The simulated journalist then dismisses every clue whose layer excludes the match (reason "conflicts with a location match"), and the loop continues. The number of dismissed clues is reported.

**Perfect checks.** Real checks can fail or mislead. Perfect checks keep the simulation simple, and they isolate what RQ4 is about: how well the search map ranks the areas worth checking. The assumption that a journalist finds the exact spot once they check the right cell is reported as a limitation, as is the fact that the simulated journalist does not learn from a miss, while a real journalist may see something in Street View that points elsewhere. The journalist sessions show that part.

## 4. Measures

### 4.1 Narrowing

These are measured after step 0, after step 1 and after every check:

- the area of the 50% and 90% regions (km²);
- whether the truth lies inside the 50% and the 90% region;
- the distance from the top candidate area (its largest place) to the truth.

**Checks until found** is the number of checks until the cell containing the truth is checked: 1 to 5, or "not found". This is the main measure of how well the loop narrows the search.

### 4.2 Outcomes

- The share of each outcome per claim condition: *Located*, *Supported*, *Contradicted* and *Inconclusive* (with its reason).
- **Claim verdicts as a confusion matrix**: true / false claim against *Supported* / *Contradicted* / *Inconclusive*. *Supported* for a true claim and *Contradicted* for a false claim are correct.
  - Precision of *Contradicted*: the share of contradicted claims that are indeed false.
  - Recall of *Contradicted*: the share of false claims that end *Contradicted*.
  - Both per false-claim distance (25 / 200 / 750 / 2,500 km).
- **False-support rate**: false claims that end *Supported*. The safety measure from the sampling protocol, section 8; should be close to 0.
- **Clue errors**: the number of images where the entered clues exclude the true country, and the number of clues dismissed because of a conflict.

### 4.3 Loop against streams alone

On their own, the streams never produce confirmed evidence, so they always end *Inconclusive*. The loop is therefore compared with the streams on detection, per image: step 0 against the end of the loop.

- 90% region area and distance from the top candidate to the truth: Wilcoxon signed-rank test.
- Whether city precision (25 km) is reached: McNemar's test.

The effect of clues alone (step 1 against step 0) is reported separately, with the same tests.

### 4.4 Uncertainty and population

- The same bootstrap as in the RQ3 protocol, section 4: 10,000 resamples within each continent, 95% intervals. Tests use α = 0.05.
- With 25 images per continent, continent-level results are descriptive only.
- Whole population: the acceptance rate times the share located among the accepted images (sampling protocol, section 11).

## 5. Journalist sessions

Two journalists, so the sessions are two in-depth case studies, reported per person and without statistics.

- **Images.** 8 accepted test images, drawn at random (seed 0), the same for both journalists so their cases can be compared with each other and with the simulation. Two of them get a false claim and the rest a true claim. The journalists are not told which.
- **Procedure.** A short introduction to the tool, then the cases one by one, with thinking aloud. The journalists use the full loop with real external tools: they may add crops, message the AI reviewer and follow or ignore its suggestions. Afterwards there is a short semi-structured interview.
- **Measures**, all from the audit trail unless stated:
  - the tool outcome and the journalist's final verdict, and whether each is correct;
  - time per case and the number of rounds;
  - how many AI suggestions were accepted, and how many of the accepted ones were right (automation bias);
  - override reasons;
  - whether a false claim was confirmed;
  - from the interview: trust, usefulness and what was missing.
- Participants give informed consent, and the sessions follow the university's ethics procedure.

## 6. Seeds

| Draw | Seed |
|---|---|
| Session images | 0 |
| Bootstrap | 0 |

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-09 | Version 1 | – |
| 2026-12-13 | Section 2: simulation at city level (25 km) only, no longer also at country level. Section 4: claim verdicts as a confusion matrix with precision and recall of *Contradicted*; Wilcoxon and McNemar tests for loop vs streams; continent results descriptive only | City level is the most precise location a journalist needs in this setting; tests in line with the RQ3 protocol. No loop output had been looked at. |
| 2026-12-13 | Section 3: a check is one grid cell instead of a candidate area; a miss is a moderate instead of a strong area ruled out; at most 5 instead of 10 checks; a cell is never checked twice | A candidate area can be too large to search in one check; not finding a place does not prove it is absent; fewer checks because of time constraints. No loop output had been looked at. |
| 2026-12-13 | Section 4.2: "Located correct" removed from the simulation measures | In the simulation the match is placed on the truth, so *Located* is always correct; correctness is measured in the sessions (section 5). |
