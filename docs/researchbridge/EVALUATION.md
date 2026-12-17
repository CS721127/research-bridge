# ResearchBridge case sets and evaluation

> The real projects scored here are unpublished work of the author. Their names are replaced by neutral identifiers —
> project A, project B, project C — and their files and labels stay outside this repository. What is published is the
> method: the labelling rules below, the case-set builder and the mutation procedure, so the same evaluation can be
> reproduced on a project of your own.

This corresponds to the evaluation requirements of section 7 of the transition document. It answers one question:
does the Phase 2 agent really improve on the no-agent baseline?

## Running it

```bash
.venv/bin/python -m researchbridge.evaluate
```

Results are written to `var/researchbridge/eval/rules.{md,json}`. The research directory is read-only; planted errors
are applied as in-memory overlays and never written to disk.

The system is a function `(project, reports, overlays) -> report`, so the agent and the rule baseline are scored by
the same code.

## Composition of the case set

| Group | Cases | Source | Location |
|---|---:|---|---|
| synthetic/dev | 113 | 25 hand-written scenarios, some deliberately beyond what the rules can do | `researchbridge/evals/synthetic.py` (committed) |
| real/dev | 2,369 | 2,313 table cells from eight real projects, plus 56 in-memory planted errors | `var/researchbridge/labels/` (not committed) |

**Held-out set:** there is none at the moment. The 151 cells of `mini-jepa` were evaluated once on 0.7.11 (the frozen
copy is in `var/researchbridge/heldout8/`, results in "eighth held-out measurement" below); 0.7.12 changed the rules
on the basis of that, so it now counts as dev. The 59 cells of `WebLogin_Anomaly_Detection` were evaluated once on
0.7.9 (frozen copy in `var/researchbridge/heldout7/`, results in "seventh held-out measurement" below); 0.7.10 changed
the rules on the basis of that, so it now counts as dev. The 313 cells of `beyond-click-sim` were evaluated once on
0.7.3 (frozen copy in `var/researchbridge/heldout6/`, results in "sixth held-out measurement" below); 0.7.4 changed
the rules on the basis of that, so it now counts as dev. The 196 cells of VulnerabilityDetectors-Paper were evaluated
once on 0.6.0 (frozen copy in `var/researchbridge/heldout5/`); 0.6.1 changed the rules on the basis of that, so it
now counts as dev. The 527 cells of ptls-experiments were evaluated once on 0.5.0 (frozen copy in
`var/researchbridge/heldout4/`); 0.6.0 changed the rules on the basis of that, so it also counts as dev. The 340 cells
of project B likewise became dev at 0.5.0. A federated-learning project was tried, but it is study material with
no run records and cannot be used (see the development log for 2026-11-05). The next out-of-sample measurement will
look for a public repository, and cloning needs the user's confirmation.

The real labels cite private research results and stay outside git, so they are **not protected by version control**.
`_build_labels.py` and `_build_unseen.py` sit in the same directory as the labels and can regenerate them.

## Labelling rules

1. A label records what a careful reader concludes after reading the files, regardless of whether any tool can reach
   that conclusion.
2. Labels come before tool output. Real labels come from looking directly at the source files (PDF positions, CSV
   cells, JSON paths, per-run `metrics.json`); ResearchBridge is not used.
3. A label must not be changed to make the tool pass. If a label really is wrong, the reason is written in the
   development log and the old result is kept as a record.
4. Once a rule has been changed because of the errors of some group, that group is no longer held out: it is
   relabelled dev, and new held-out data has to be found.
5. Human decisions are not applied: a human confirmation cannot raise the score, and its cost shows separately in the
   "human intervention rate".

## Phase 2: the real model against the rule baseline (0.7.0, dev set)

The model is `deepseek-ai/deepseek-v4.1-flash` on the NVIDIA API (free tier), used only for two public repositories
whose scope of upload the user approved. Both repositories are dev, and the thresholds were set while looking at them,
so **this is not an out-of-sample result**. Scoring recomputes from the saved proposals and calls no model.

| | Vuln verified | ptls verified | ptls conflicts | False positives | False conflicts | Wrong citations |
|---|---:|---:|---:|---:|---:|---:|
| Rules only | 42/195 | 17/45 | 53/68 | 0 | 0 | 0 |
| Model round 1 | **86/195** | 17/45 | 53/68 | 0 | 0 | 0 |
| Model round 2 | 72/195 | 17/45 | 53/68 | 0 | 0 | 0 |
| Model round 3 (new ordering) | 65/195 | 17/45 | 53/68 | 0 | 0 | 0 |
| Model round 4 (request count only) | **103/195** | 17/45 | 53/68 | 0 | 0 | 0 |

| Round | Repository | Tables investigated | Requests | Input / output tokens | Time (s) | Why it ended |
|---|---|---:|---:|---:|---:|---|
| 1 | Vuln | 6/12 | 34 | 163,748 / 6,601 | 1,942 | time budget |
| 1 | ptls | 7/28 | 40 | 245,854 / 4,479 | 1,800 | request budget |
| 2 | Vuln | 2/12 | 9 | 40,698 / 1,608 | 948 | endpoint returned 500 repeatedly |
| 2 | ptls | 4/28 | 24 | 163,324 / 4,235 | 1,936 | time budget |
| 3 | Vuln | 3/12 | 17 | 81,122 / 4,419 | 2,158 | time budget |
| 3 | ptls | 3/28 | 18 | 111,127 / 3,020 | 1,893 | time budget |
| 4 | Vuln | 8/12 | 40 | 181,941 / 8,021 | 4,351 | request budget |
| 4 | ptls | 7/28 (one table retried once) | 40 | 239,834 / 5,951 | 4,687 | request budget |

The cost was 0. At the end of these four rounds the ledger held 253 requests, 237 successful, 16 failed (2
certificate problems, since fixed, 12 HTTP 500, 2 timeouts); with the sixth held-out measurement, 299 requests, 277
successful, 22 failed; with the fifth round, 385 requests, 357 successful, 28 failed; with the sixth round (the ptls
rerun), 428 requests, 397 successful, 31 failed. In the first two rounds the median successful request took 55
seconds; in the third round the input size per request was about the same (median about 4,900 tokens) but the median
was 101 seconds and the longest 284 seconds.

### How to read this

- **The model really helps on Vuln.** The 30 cells of the seed 42 detail table were found in two rounds; the first
  round also found the 12 cells of Claim E and 2 cells of the threshold diagnostics. The rules cannot do this, because
  the condition is written in the table title and the row name has to be understood.
- **Not a single misjudgement and not a single wrong citation in the four runs.** But remember the lesson of the
  offline testing: the thresholds were tightened only after an attacker had broken through them once.
- **No improvement on ptls in either round.** All 40 requests of the first round went to the `random_features` tables,
  an experiment with no result file at all, and the model read the same README 16 times. The second round took turns
  between reports and stopped returning content on repeated reads, but the endpoint got slower, only 24 requests
  fitted in 30 minutes, and `results.md` was never reached. The only accepted mapping covered cells the rules had
  already verified.
- **The results are unstable, mostly because of the endpoint.** Vuln's second round hit two consecutive 500s after
  the 9th request and only finished 2 tables, hence 72 instead of 86. The free endpoint takes 50 to 115 seconds per
  request, so a 30-minute budget only covers 4 to 7 tables.
- **Human confirmations increased.** Vuln went from 5 with rules only to between 8 and 15 (the numbers after fixing
  the problem of attaching them to the wrong cells, see below), mostly weak-alias rows and candidates the model
  proposed but the code cannot confirm.

### Third round: after ordering by rule signals

The third round changed only the investigation order and the error handling; the decision code was untouched: tables
whose report text names a result file go first, then tables with records in the same directory, and last tables with
no records at all; one endpoint error only skips that table, which is retried once later.

- **The ordering worked as intended.** Vuln investigated t5, t6 and t8 first, all three naming a summary file; ptls
  investigated the softmax README and `results.md` first, and `random_features` and `agg_features` were never
  reached.
- **But the score is lower than in the first round, because the endpoint got slower.** The input size was the same as
  in the first two rounds, yet each request took 101 seconds (55 before), so 30 minutes allowed only 17 to 18 requests
  and each repository got through 3 tables. Per request, Vuln's third round is 27 cells / 17 requests against 48
  cells / 34 requests in the first round — close, no clear improvement. So this round **cannot show that the ordering
  improved efficiency**; it only shows that it did not waste the budget on tables without records.
- **The error handling was not really exercised in this round.** There was a single HTTP 500, the client's automatic
  retry succeeded, the skip logic never fired, and it is currently covered only by unit tests.
- **The ptls fixed-round table cannot be proposed for.** This table (`contrastive / softmax × round × hidden
  1024 / 2048`) is labelled verifiable and its records live in four files. But the file name and the record name
  depend on both the row and the column (`epochs_mles_original.txt` holds `mles_orig5__010`, while
  `epochs_mles_softmax_h2048.txt` holds `mles_softmax5_3_h2048__010`). The current proposal format can give one key
  per row and one key per column and cannot express that combination; the model proposed twice and got 0 matches both
  times. That is a limit of the proposal format, not a problem of the model.
- **A problem with confirmation items was found and fixed.** A candidate the model proposed for one column and the
  code cannot confirm used to be attached to every cell of the same row: Vuln table 5 had a candidate only for the
  `512−256` column, yet the cells of the `@2048 F1` column were also marked as needing human confirmation, with an
  explanation naming the wrong object. The statuses were not affected. Now they attach only to the cells the proposal
  actually covers; recomputing from the saved proposals changed not a single status, and Vuln's confirmations went
  17 → 15 in round one, 11 → 8 in round two and 26 → 14 in round three.

### Fourth round: request count only

The user decided to relax the time. Each run still makes at most 40 requests, time is only a safety ceiling (2 hours),
and a stop by time is recorded as `time_limit`, separately from running out of requests. Both repositories ran at the
same time.

- **Vuln verified 103/195, the best result so far.** 40 requests investigated 8 tables and added 65 cells, all cited
  correctly. Compared with the third round it also found the 30 cells of the seed 42 detail table of table 2 (which
  the first round had found too) and 8 cells of E4's n=2279. Per request that is 1.6 cells against 1.4 in the first
  round.
- **ptls still did not improve.** 40 requests investigated 7 tables. The fixed-round table still cannot express a
  "row × column" key; `random_features` and `agg_features` were reached at the end of the ordering, have no records,
  as expected.
- **Skipping a failed table was used for real for the first time.** The first request for section 6 of `results.md`
  hit an HTTP 500; the table was skipped, moved to the back of the queue and finally retried for 4 rounds with the
  remaining requests. The ledger shows 87 requests in this round with 7 failures (5 HTTP 500, 2 timeouts); this was
  the only one that still failed after the client's retry and reached the investigation flow.
- **The endpoint is still slow.** The median request took 97 seconds and the longest 198. The two repositories took
  73 and 78 minutes.

A second confirmation-item problem was fixed: when the model writes a row number off by one in a printed table
(`baseline` written as line 27, which is really `cpc_embeddings`), the candidate used to be handed to a human. Now,
if the record's name is clearly another row of the table, or the file holds a row of its own for this row, the key
counts as wrong: that cell is not evidence and is not handed to a human, and the other rows of the same proposal need
6 distinct matching numbers to be accepted, exactly as when the name only matches weakly, so skipping a wrong row
does not make acceptance easier. Recomputing the four rounds from the saved proposals changed not a single status,
and ptls's fourth-round confirmations went from 25 to 20.

## 0.7.14: continuous quantities printed as integers (dev set)

The `effective rank` column of mini-jepa set 8 writes `165` and `236`, while the records hold 165.461 and 235.686. An
integer cell used to have to be exactly equal to the record: that rule came from beyond-click-sim, where a score `3`
was "equal" by rounding to the unrelated field 3.3715 and caused a false conflict.

Now it depends on the size:

- Integers below 100 must still be exactly equal; the existing tests are unchanged.
- From 100 upwards they are compared with rounding: an integer of three or more digits is far less likely to coincide
  by rounding with an unrelated continuous quantity, and counts are stored exactly anyway, so they are unaffected.
- The same comparison function was changed, so candidate lookup, column inference and the decision all change
  together.

Result (mini-jepa, dev, in-sample): verified 90 → **104**/146, with all 49 cells of set 8 verified. False positives
0/5, false conflicts 0, all 104 checkable citations correct. The 14 new cells were checked cell by cell for both the
field (`causal JEPA` against `jepa`, `BERT MLM` against `mlm_bert`, the 4 bidirectional rows against
`jepa_probe_bidir_results.json`) and the value.

**Regression.**

- Snapshot: the only status changes are these 14 cells of mini-jepa. In other projects only the count of "locations
  with the same number but a different row label" changed (more locations that are equal after rounding).
- Comparing the whole case set of 2,482 cells row by row, again only these 14 cells changed. real/dev verified recall
  51.7% → 52.6%, false positives 0, false conflicts 1 (a cell project B already had), conflict recall unchanged
  at 71.5%.
- Mutation testing: mini-jepa's baseline verified went 213 → 241 cells, called conflicting 796 → 896, escapes still
  2; Vuln and WebLogin unchanged. Changing the last digit of `effective rank` (166 against 165.46) is called
  conflicting, with a test.
- 258 + 42 tests pass.

**Not done.** The dataset statistics table of the WebLogin paper (columns are datasets, rows are the keys `samples`
and `features` in the logs) is still insufficient evidence. Handling it would mean letting transposed tables produce
conflicts, while the current design explicitly says transposed tables only verify. That table would add at most 2
verified cells and 2 conflicts, which is not worth overturning the rule for.

## 0.7.13: numbers with units and "metric | value" tables (dev set)

The two efficiency tables of mini-jepa are `| Metric | Value |`, where each row is a different field: `Model load |
12.98 s` corresponds to `model_load_s` of `benchmark_gpu.json`, and `Batch 1 median / p95 | 28.0 ms / 41.0 ms`
corresponds to `batches/1/median_s` and `p95_s`. None of these 20 cells used to be extracted: numbers with units were
not recognised.

**Extraction.**

- Numbers with units (`12.98 s`, `131.1 ms`, `35.7 questions/s`, `1,348.9 MB`, and several such numbers separated by
  `/`) are now extracted as claims, with the unit recorded.
- Scientific notation (`2.4e-6`) is extracted too.
- Only a decimal or several numbers count as a measurement: an integer with a unit such as `16GB` or `80 GB` is more
  often a setting inside a row name, so it stays in the row name as before (existing test).
- When a cell holds several numbers and the header does not separate them, the row name does: the two parts of
  `Batch 1 median / p95` are called `Batch 1 median` and `Batch 1 p95`.

**"Metric | value" tables.** Such a table has no field corresponding to a whole column, so column inference always
fails. The new rule is only looked at when neither column inference nor a transposed table applies:

- At least three rows, and no fewer than half of the rows, must find in the same file a field whose key name matches
  the row and whose number matches too. These fields must have at least three different names; if the names are all
  the same it is an ordinary column and belongs to column inference.
- Each row then looks in that file for the field whose key name fits best. All the words of the row name must match, or
  at least two words with only one missing (`Peak inference VRAM` against `peak_vram_mb`).
- The units must fit: `ms` against an `_s` field is multiplied by 10⁻³, `questions/s` against `_qps` or `_per_s`, and
  a time can never match a size.
- A conflict requires the field name to match all the words of the row and all the words of the header (a header that
  is just "Value" does not count); when only part matches, the cell is insufficient evidence and a human is asked.
- Row names that are only numbers (seed numbers such as `42`, `43`) do not take part. The first version lacked this,
  and in Vuln's per-seed table the row `42` matched `per_seed/42/detector_seed = 42`, producing 6 false conflicts.
  Found during regression; this rule was added, the header's words now help pick the field, and each has a test.
- Zero and small integers can be checked, but cannot be used to choose a file.

Result (mini-jepa, dev, in-sample):

| Metric (151 cells) | 0.7.12 | 0.7.13 |
|---|---:|---:|
| Verified | 69/146 | **90/146** |
| Claim extraction recall | 86.1% | 99.3% |
| False positives | 0/5 | 0/5 |
| False conflicts | 0 | 0 |
| Checkable citations | all 69 correct | all 90 correct |
| Needs human confirmation | 0 | 0 |

All 20 cells of the efficiency tables agree with the labels: 19 verified, and the one cell of the CPU table that has
no token field is insufficient evidence. The other two cells are in scientific notation (`order TV`).

**Regression.**

- Snapshot (nine real projects plus the synthetic ones, comparing report rows and the first fact row by row): all
  status changes are in mini-jepa, where the 27 newly extracted cells are called verified; their key names were
  checked cell by cell above.
- Changes in other projects:
  - A cell with a single number no longer carries a `[1]` suffix, so the claim name changed while the status did not.
  - In insufficient-evidence explanations, the count of "locations with the same number but a different row label"
    changed (a few more numbers in scientific notation).
  - Vuln extracted 4 more McNemar p values (such as `1.05e-06`), all insufficient evidence. Two of those cells are
    labelled verified: that table has only two rows, so column inference does not hold and the candidate fields are
    only listed as candidates.
- Comparing the whole case set (2,482 cells) row by row with 0.7.12, only those 25 cells changed: 21 mini-jepa cells
  became verified and 4 Vuln cells went from "not extracted" to insufficient evidence. real/dev false positives 0,
  false conflicts 1 (a cell project B already had), verified recall 50.3% → 51.7%, conflict recall unchanged at
  71.5%, claim extraction recall 98.3%.
- 256 + 42 tests pass.
- Mutation testing:
  - mini-jepa escapes are still 2 (the 0.600/0.601 that `notes.md` already had), Vuln 1 and WebLogin 0, all unchanged.
  - The whole-column swap used to count "cells with nothing to swap" (a row with a single number, whose second part
    does not exist); now only cells whose value really changed are counted. Under the new definition, 89 cells of
    mini-jepa are still called verified after a whole-column swap. The 6 cells more than 0.7.12 are the median and
    p95 swaps in the two efficiency tables: the p95 column can itself be inferred as a column by its numbers, so like
    the other columns it follows the values. This is a known limit, not a new hole.

## 0.7.12: two-level row names (dev set)

What the eighth held-out measurement missed most is the table of set 8: a row consists of two cells, "task +
representation" (`SST-2 | causal JEPA`), and the record is at `tasks/sst2/jepa/linear_accuracy` of
`jepa_probe_results.json`. This version changed three things.

**A column may map to different fields in different blocks.** In the same column "linear", the SST-2 rows are
accuracies (`linear_accuracy`) and the STS-B rows are Spearman correlations (`linear_spearman`), so no single field
can be inferred for the whole column. The first cell of the row name (when there are two or more name cells) is now
recorded as that row's block. When inference for the whole column fails, each block is inferred separately with the
same rules as the whole column (at least two rows, no fewer than half). It is adopted only if at least two blocks
succeed: a single successful block cannot show that the column changes meaning between blocks.

**Names joined by a hyphen.** The extracted `SST-2` is two words, `sst` and `2`, while the key in the record is
`sst2`. The old rule treated `2` as a number that distinguishes rows and required a separate `2` in the record, so
the SST-2 rows got no votes at all. Now the row's words also include the whole word with hyphens removed (`sst2`,
`stsb`, `vgg16`), and a number that distinguishes rows can be satisfied by that whole word. `ResNet-18` still does
not match the records of `resnet50` (there is a test).

**The same field in another file whose name fits this row better.** The column of `SST-2 | bidirectional JEPA` was
inferred to `jepa_probe_results.json`, where the `jepa` records have no "bidirectional"; `jepa_probe_bidir_results.json`
has the same field and the `bidir` in its file name matches. The old rules noticed that the record looked more like
the causal row's, called it insufficient evidence and asked for human confirmation. Now, if another file in the same
directory has a record of the same field that matches at least one more whole word than the inferred file, and only
one file can do so, that file is used instead, with the reason written into the facts. Three restrictions, each
added after a regression found a problem, each with a test:

- A single letter does not count: the `b` of `STS-B` cannot be taken as the first letter of `bidir`. The first version
  did, and switched the causal and frozen rows of STS-B to the bidir file.
- Only the same directory is looked at: the first version moved the qwen36_27b comparison rows of beyond-click-sim to
  the `aggregate_summary.json` of a qwen3_8b ablation experiment in another directory (one more word in the path
  matched), producing 12 false conflicts.
- It can only confirm, never produce a conflict: the file is chosen by this row's own name, without the support of
  several rows. When that file's record disagrees with the report, the cell is insufficient evidence and a human is
  asked, with both records written into the facts. It must not fall back to the inferred file either: the second
  version did, and mutation testing changed a `bidirectional JEPA` cell to the causal row's 0.828, which matched the
  causal `jepa` record of the inferred file exactly and was called verified (6 escapes).

Result (mini-jepa, now dev, in-sample):

| Metric (151 cells) | 0.7.11 (held-out measurement) | 0.7.12 |
|---|---:|---:|
| Verified | 39/146 | **69/146** |
| False positives | 0/5 | 0/5 |
| False conflicts | 0 | 0 |
| Checkable citations | all 39 correct | all 69 correct |
| Needs human confirmation | 2 | 0 |
| Status accuracy | 28.5% | 48.3% |

The 30 new cells were checked one by one for file, field and value, and all are right; 10 of them come from the
`bidir` file. Set 8 still has 14 unverified cells, all `effective rank`: the report writes 165 and the record holds
165.46. The rules require exact equality for an integer print (so that 3.37 is not taken for a score of 3), and that
was not changed.

Regression (all labelled projects and the synthetic cases, old code against new, cell by cell):

- The only changed decisions are these 30 cells of mini-jepa.
- 28 cells of beyond-click-sim are still insufficient evidence, but no longer ask for human confirmation. The reason
  is that the row name `ml-1m` can now also match `ml1m` in the directory name, so the setting column `m` (negative
  ratio, 1, 2, 3, 9) no longer maps to `summary.csv`; it used to map there, but only as "several entries match
  equally well".
- The other changes are only candidate lists, counts and file times.
- Whole case set: real/dev 2,369 cells, false positives 0, false conflicts 1 (a cell project B already had,
  unchanged this time), verified recall 50.3%, conflict recall 71.5%.
- 249 + 42 tests pass.

Mutation testing (whether a cell is still called verified after an error is injected):

- mini-jepa: baseline verified 97 → 157, escapes still 2 (both the 0.600/0.601 that `results/notes.md` already had).
  For the cells that switched to the `bidir` file, an injected error is called insufficient evidence with a request
  for human confirmation rather than a conflict; that is the price of the third restriction above.
- Vuln and WebLogin: every item unchanged.
- The whole-column swap is a known limit: columns are inferred from the numbers, so after the `linear` and `kNN`
  columns are swapped as a whole, each is inferred to the other's field. On mini-jepa the cells called verified in
  that case went from 27 to 83.
- The mutation tool used to alter the record in the inferred file. For rows that switched to another file it altered
  the wrong record and produced 20 fake escapes the first time. Now it alters the record the check actually reads.

## Eighth held-out measurement (0.7.11, commit 688378b, rules only)

The project is `bharqav/mini-jepa` (`f821b50`, MIT), which does JEPA-style pretraining and frozen-representation
evaluation on Qwen3-0.6B. The repository only commits summary results (JSON and CSV under `results/`); per-run logs
are not committed. Only one report is checked, `docs/experiments.md`, and the scope is every cell with a number in
the Markdown tables (except the first column), 151 cells in total, with no sampling. The scope, the labelling rules
and the code version were written into `var/researchbridge/heldout8/PREREGISTERED.md` before any tool output. One
correction was added before labelling: a continuous quantity printed without decimals counts as agreeing when it is
equal after rounding; a setting that appears only in the configuration is insufficient evidence. The cell list
`cells.json` was generated before the labels, and the hashes were recorded when the labels were frozen. The rules
ran once. Sending this repository to a model was not approved, so there was no model run.

| Metric (151 cells) | Rules only |
|---|---:|
| Labels | 146 verifiable, 5 insufficient evidence, 0 conflicts |
| Status accuracy | 28.5% (43/151) |
| Verified recall | **26.7%** (39/146) |
| False positives | 0/5 (95% upper bound 43.4%; the sample is too small to say much) |
| Conflict recall | cannot be measured (no real conflicts) |
| False conflicts | 0 |
| Citations of verified cells | 39/39 correct automatically, and all correct when checked by hand |
| Claim extraction recall | 86.1% (the 21 unextracted cells are all listed under "not extracted") |
| Needs human confirmation | 2 (F106, F110, see below) |

| Scenario | Cells | Label | Tool |
|---|---:|---|---|
| Main result: mean ± std over three seeds | 20 | verifiable | 10 verified, 8 insufficient, 2 not extracted |
| Main result: majority-class, next-token and zero-shot baselines | 6 | verifiable | all insufficient evidence |
| Set 7: pretrained and frozen backbone probes | 36 | verifiable | 24 verified, 12 insufficient |
| Set 8: task × representation | 49 | verifiable | 5 verified (all R@1), 44 insufficient |
| Set 10: anchored and top-layer-only | 16 / 4 | verifiable / insufficient (the setting exists only in the configuration) | all insufficient / 3 insufficient, 1 not extracted |
| GPU / CPU efficiency | 11 / 9 | 19 verifiable, 1 insufficient | 18 not extracted, 2 insufficient |

### The 21 cells that were not extracted

All are numbers with units or special notations: `12.98 s`, `28.0 ms / 41.0 ms`, `35.7 questions/s`, `1,348.9 MB`,
the scientific notation `2.4e-6` and `9.0e-8`, and one cell with the setting `last 2`. They are all in the report's
"not extracted" list, so the reader can see which cells were not checked.

### Why 103 cells are called insufficient evidence

All are conservative judgements; not one is wrong. By reason:

- **The row name is built from two columns and the records are stored in two levels.** A row of set 8 is "task +
  representation", for example `SST-2 | causal JEPA`; the record is at `tasks/sst2/jepa/linear_accuracy` of
  `jepa_probe_results.json`, with task and representation taking one level each. Column inference recognises only one
  wildcard level, so all 44 cells are "this column cannot be inferred to a consistent result field from several
  rows". R@1 exists only for STS-B, and its path differs only at the representation level, so the R@1 column was
  verified.
- **Two numbers in one cell.** `0.828 / 0.752` (linear / kNN) of set 10 is split into two claims, but the records of
  each row are in a different file (`jepa_probe_anchor.json`, `jepa_probe_top2.json`, `jepa_probe_results.json`) and
  the row names do not match the keys in the records, so all 16 cells are insufficient evidence. The `165 / 369` of
  `sentence rank` is 165.46 in the record, and the rules require exact equality for an integer print, so it says it
  cannot be found.
- **The baseline is not in the same object.** The main result table's column is inferred to
  `controlled_comparison_same_epochs_3/*` of `final_metrics.json`, while the baseline numbers are under
  `vs_baselines_same_test_split/` of the same file, so the majority-class, next-token and zero-shot rows "find no
  matching entry in the inferred result field". The Brier, ECE, noul and macro-F1 columns of the same table are means
  computed from the per-seed CSVs, and fewer than half of the rows match, so no column can be inferred.
- **The row name swallowed placeholders.** `majority , , , ,` and `pretrained Qwen, causal — —`: the commas and
  dashes of empty cells were merged into the row name. This does not affect the decisions here, but it makes name
  matching harder.
- **The MSE and cosine columns of set 7** cannot be inferred to a result field, and the row `pretrained Qwen, causal`
  does not match `baseline_pretrained_qwen`.

### Two items needing human confirmation

F106 (line 171, `STS-B bidirectional JEPA R@1 0.019`) and F110 (line 172, `bidirectional frozen Qwen 0.247`): the
column is inferred to `jepa_probe_results.json`, but the numbers of these two rows are in
`jepa_probe_bidir_results.json`. The rules picked the record of another row (causal), whose value differs, and also
noticed that this record looks more like another row's, so they called it insufficient evidence and asked for human
confirmation instead of calling a conflict. The check added in 0.7.4 did its job here.

### How to read this

- **No false positives, no false conflicts, every citation correct.** But only 5 cells are labelled something other
  than "verified", so the upper bound of the false positive rate is very wide. This project also has no real
  conflicts, so only recall and citations were measured this time.
- **Verified recall 26.7%.** About the same as the seventh measurement (25.8%). The missed cells fall mainly into
  three groups: two-level row names (44 cells), numbers with units or scientific notation (20 cells), and two numbers
  per cell with one file per row (16 cells).
- At the time of the measurement this repository was held out. 0.7.12 fixed the two-level row names on the basis of
  it, so it is now dev (see the previous section).

## 0.7.11: pandas summary tables and model abbreviations (dev set)

WebLogin had 9 baseline cells left as insufficient evidence, for two reasons, and this version fixed both.

**pandas summary tables.** The summary table printed at the end of the log uses pandas's default integer index, for
example `0  cicids2017  LGBM  0.1972  0.0715`, with the column names `dataset model mean std`. The leading `0` is a
number, so the rules took it as the start of a value, the row had no name, and it could only be read as plain text.
The judgement now is: when a row has exactly one word more than the column names, the first word is a leading integer
and the second word is not a number, the first word is dropped as a row number. Rows whose word count equals the
column count (for example `3 0.51 0.62` under `epoch loss acc`) are unaffected. The `std` column of the summary table
is in the same record as the mean, and the number after `±` is compared with it directly.

**Model abbreviations.** `tokens` expands a few common abbreviations into their full words:

- `xgb` → `xgboost`
- `lgbm`, `lgb` → `lightgbm`
- `rf` → `random forest`
- `logreg` → `logistic regression`

Only abbreviations are expanded and full names are left alone, so spellings such as `RandomForestClassifier` match as
before. `lr` is not expanded, because it is used as often for a learning rate as for logistic regression. The
vocabulary is deliberately small.

| WebLogin (59 cells, dev) | 0.7.10 | 0.7.11 |
|---|---:|---:|
| Verified recall | 13/31 | **25/31** |
| False positives | 0 | 0 |
| False conflicts | 0 | 0 |
| Conflict recall | 0/7 | 0/7 |
| Status accuracy | 35.6% | 55.9% |
| Checkable citations | 13, all correct | 25, all correct |

**The 12 new cells:**

- XGBoost, Random Forest and LightGBM of the CIC main table.
- All 7 cells of the UNSW main table.
- The two means of the two-stage model.

In addition, 7 cells that were already verified now cite the summary rows stored in the log directly instead of being
recomputed from the per-seed records, which is a more direct source. The 20 changes were checked one by one against
the row order of the summary table (for example LGBM of UNSW is on line 51 and XGB on line 57), and each cites the
row of the corresponding model.

The 6 verifiable cells still not verified:

- `MVT-Proto` is in another CSV, and the rules lock onto the file that holds the other three rows of the same table.
- The sample and feature counts of the paper's dataset statistics table (4 cells) and CIC's 80.3%: line 5 of the log
  is a candidate, but the column correspondence cannot be inferred and the ratio would have to be computed.

Not one of the 7 real conflicts was found.

**Regression:**

- Comparing old and new code row by row on all 36 labelled projects, only WebLogin's 20 rows changed. The
  abbreviations changed not a single result in any other project.
- Mutation testing: Vuln identical. WebLogin's baseline verified went from 21 to 33 rows, injected errors from 121 to
  196, escapes 0, called conflicting from 41 to 114.
- 3 new tests (pandas index, a row starting with an integer that fills the columns is unchanged, abbreviations), all
  3 failing on the old code.
- 239 + 42 tests pass. No model was called and no label was changed.

## 0.7.10: a mean uses only this row's own records (dev set)

Fixes the false conflict of the seventh held-out measurement. WebLogin therefore becomes dev, and the numbers below
are in-sample scores.

**Cause.** When the report stores no mean, the rules group the records of the same position and different seeds and
compute the mean and standard deviation. The records of a group are picked by "how many words they share with the row
name": `Plain MLP` shares only the word `MLP` with `MLP`, `MLP-TwoStage` and `MVT-MLP`, so they tie. In JSON the model
name is part of the path, so the three are already in different groups; but the log prints a pandas table per seed
with the model name as a mere column, so the 15 records of the three models landed in one group and were averaged
together.

**The fix.** When records with different names appear in the same file (numbers such as seed ids do not count as a
difference), only the name that carries no words beyond the row name is kept: `MLP` has no extra word, `MLP-TwoStage`
has the extra `TwoStage`, and `MVT-MLP` has the extra `MVT`. If there is no such name, or more than one, the group is
not formed, and the cell does not become a conflict because of that.

| WebLogin (59 cells, now dev) | 0.7.9 | 0.7.10 |
|---|---:|---:|
| Verified recall | 8/31 | **13/31** |
| False conflicts | 1 | **0** |
| False positives | 0 | 0 |
| Conflict recall | 0/7 | 0/7 |
| Status accuracy | 27.1% | 35.6% |

The 5 new cells (`MVT-MLP`, `MLP-TwoStage`, `Plain MLP` and `LogReg` of the CIC main table, and `Plain MLP` of the
ablation table) were checked one by one: each cites that model's own row within its 5 seed blocks, and the mean and
sample standard deviation agree with the report. The CIC main table gained these 4 cells because the previously mixed
group prevented the column from gathering a majority; now 4 of 7 rows match, so the column's aggregation holds.
`XGBoost`, `Random Forest` and `LightGBM` (3 cells) are still insufficient evidence: the log calls them `XGB`, `RF`
and `LGBM`, and aliases were not handled this time.

**Regression:**

- Comparing old and new code row by row on all 36 labelled projects (synthetic scenarios, planted errors and 9 real
  projects), only these 5 rows of WebLogin changed.
- Mutation testing: Vuln results identical. WebLogin's baseline verified went from 16 to 21 rows, injected errors from
  94 to 121, escapes still 0.
- 3 new tests (the three names in a printed log, a wrong mean is still called conflicting, no conflict when two names
  match equally well). Two of them fail on the old code, and they fail exactly the way this false report did.
- 236 + 42 tests pass. No model was called and no label was changed.

## Seventh held-out measurement (0.7.9, commit c5733a9, rules only)

The project is `CanYouImag/WebLogin_Anomaly_Detection` (`bf62ac2`, AGPL-3.0), network intrusion detection, which
commits run logs, per-seed CSVs and per-class CSVs. Every numeric table cell (except the first column) of the three
reports `RESULTS.md`, `README.md` and `paper/main.tex` is checked, 59 cells in total, with no sampling. The scope, the
labelling rules and the code version were written into `var/researchbridge/heldout7/PREREGISTERED.md` before any tool
output; the cell list `cells.json` was generated before the labels; the hashes were recorded when the labels were
frozen. The rules ran once. Sending this repository to a model was not approved, so there was no model run.

| Metric (59 cells) | Rules only |
|---|---:|
| Labels | 31 verifiable, 21 insufficient evidence, 7 conflicts |
| Status accuracy | 27.1% (16/59) |
| Verified recall | **25.8%** (8/31) |
| False positives | 0/28 (95% upper bound 12.1%) |
| Conflict recall | **0/7** |
| False conflicts | **1** (with no request for human confirmation) |
| Citations of verified cells | 8/8 correct automatically; all 16 numbers checked one by one are right too |
| Claim extraction recall | 74.6% (the 15 unextracted cells are all insufficient evidence: 9 feature-group cells, 4 parameter counts such as `33K`, and two `174,717:1` ratios) |

| Scenario | Cells | Label | Tool |
|---|---:|---|---|
| CIC / UNSW baseline mean ± std | 14 | all verifiable | all insufficient evidence |
| Two-stage model mean / per seed | 2 / 2 | verifiable | insufficient / **verified** |
| Ablation without SMOTE | 4 | verifiable | 3 verified, **1 false conflict** |
| 30k subsampling | 4 | verifiable | 3 verified, 1 insufficient |
| README results table | 8 | insufficient evidence (no dataset or source written, the four F1 values cannot be found in the records) | insufficient evidence |
| Paper dataset statistics | 12 | 5 verifiable, 7 conflicts | 10 insufficient, 2 not extracted |
| Paper feature groups and parameter counts | 13 | insufficient evidence | not extracted |

### The false conflict: `Plain MLP`

Line 64 of the ablation table, `Plain MLP 0.7009 ± 0.0101`. The log calls this model `MLP` and the mean over 5 seeds
is 0.70092, so the cell is right. When the rules looked for records by name, the word `MLP` also appears in
`MLP-TwoStage` and `MVT-MLP`, so 3 models and 15 records took part in the mean, giving 0.736259; that was called a
conflict, with no request for human confirmation. The other three rows of the same table have exactly the same name
and were all verified. This is the same class of problem as the false report of the sixth held-out measurement: the
row correspondence holds at table level, but when picking records row by row the records already used by other rows
were not excluded. Here the records of `MLP-TwoStage` and `MVT-MLP` had just been used by lines 62 and 63.

### Why all 14 baseline cells are insufficient evidence

- **The names differ.** The report writes `XGBoost`, `Random Forest`, `LightGBM`, `Plain MLP`, while the log writes
  `XGB`, `RF`, `LGBM`, `MLP`. Only 3 of 7 rows have names that match directly, which probably cannot reach the
  proportion needed to infer the column, so no mean was recomputed from the per-seed results (the 4-row ablation
  table, whose names all match, did compute one).
- **The summary table's row name was read wrongly.** Each log ends with a pandas summary table (`dataset model mean
  std`) whose mean and standard deviation are the numbers in the report. But this table starts with an integer index
  and a `dataset` column, and the rules took them as the row name, so even rows with exactly the same name such as
  `MVT-MLP`, `LogReg` and `MVT-2Soft` were reported as "same number but different row label" and not used as evidence.
- `MVT-Proto` is in another CSV (`b3_val_seed42_sub30k.csv`); the rules lock onto the file that holds the other three
  rows of the same table, cannot find this row, and call it insufficient evidence. The judgement itself is
  conservative.

### The 7 real conflicts, none of which the tool found

They are all in the paper's dataset statistics table (`paper/main.tex` lines 257–262):

- UNSW-NB15 is written as 254,616 samples and 49 features; the actual run recorded in the log is 175,341 samples and
  62 features (the training CSV, after one-hot encoding). The 78 written for CIC is the number of features after
  processing, so the two columns do not even use the same definition.
- The class shares were computed from the test set (stratified split, and the CIC test set is exactly 20% of the
  whole set, so the share of each class is off by at most one sample):
  - CIC's 80.3% is right.
  - 0.0005% and 174,717:1 are wrong. The test set has 13 `Other_Attack` rows and the whole set about 65. The paper's
    numbers equal 13 divided by the whole set's sample count, and the whole set's BENIGN (454,264×5) divided by 13.
    In other words, the denominator used the test-set count and the numerator the whole-set count.
  - The UNSW column writes 54.6% / 45.4% / 1.20:1, while the actual run data is 68.1% / 31.9% / 2.13:1.

The tool's reaction: for the sample and feature counts it found the candidate on line 5 of the log, but could not
determine the column correspondence, so it called them insufficient evidence; the ratios need computing and the rules
cannot compute. **The labels of these 6 ratio cells depend on one step of computation and were not looked up
directly** (tag `dataset_ratio`), so they can be read separately.

### How to read this

- **No false positives, every citation correct.** As in the previous measurements.
- **There is 1 false conflict, with no request for human confirmation, and the same class of problem that 0.7.4 fixed
  is still present.** 0.7.4 fixed "picked another row's record"; this time it is "averaged the records of several rows
  together". This matters more than the low recall.
- **Verified recall 25.8%**, higher than the sixth measurement (2.0%), but this project's tables are small and the
  problems are mainly names and the summary-table format, so it does not show the rules got better overall.
- **Conflict recall 0/7.** None of the problems a reader really needs to know (the paper's dataset statistics disagree
  with the actual run) was found, because they either need computing or the column correspondence cannot be inferred.
- At the time of the measurement this repository was held out. 0.7.10 fixed the false conflict on the basis of it, so
  it is now dev (see the previous section).

## 0.7.9: thousands separators (offline, dev set)

When a cell holds several numbers, `10,717` used to be split into 10 and 717, and the seed list `0,1,2` was read as
12. After the fix, every metric of the labelled evaluation is unchanged, the decisions for the cells shared by the 12
saved runs are unchanged, and an unlabelled summary of beyond-click-sim lost 4 false conflicts. **Unchanged evaluation
metrics mean the labels do not cover such cells, not that the change carries no risk.** Details, and one citation that
is not the most direct (`n_paired` in Vuln), are in the development log for 2026-11-24.

## Sixth real-model round: feedback with reasons (0.7.7, dev set, ptls only)

The user approved one rerun of ptls-experiments with 0.7.7 (within 40 requests, the same scope as the fifth round).
It ran on 2026-11-16 with the code at 4483e18 and was scored on 2026-11-23. ptls is a dev set and the feedback was
designed while looking at its fifth-round failures, so **this is not an out-of-sample result**. It ran once, and the
model is stochastic.

| | Verified | Conflicts | False positives | False conflicts |
|---|---:|---:|---:|---:|
| Rules only | 17/45 | 52/68 | 0 | 0 |
| Fifth round (feedback without reasons) | 17/45 | 52/68 | 0 | 0 |
| **Sixth round (feedback with reasons)** | **17/45** | **52/68** | **0** | **0** |

7/29 tables, 40 requests, 245,993 / 5,356 input/output tokens, 4,883 seconds, ended by the request budget. The ledger
for this round shows 43 requests, 40 successful, 3 failed (1 HTTP 500, 2 timeouts); the median successful request took
90 seconds and the longest 293, cost 0. The decisions, evidence and pending items of the two rounds are identical
field by field.

**The feedback worked, but not enough.** There were only two proposals in the whole round, both on the fixed-round
table:

| Proposal | Address | The reason the model saw |
|---|---|---|
| 1 | `[model_name=lgbm][feature_name={row}_{col:epoch:03}]` | a printed table only accepts `name` and `block` (8 cells) |
| 2 | `[block=scores_valid][name={row}_{col:epoch:03}]` | not a single row selected; the row names `mles_orig5__000`… were listed (8 cells) |

The model corrected the selector according to the first reason and also added the block. In the fifth round it had
fixed the selector but missed the block. The second proposal still had three errors: the name has two underscores;
the four files have different name prefixes (`mles_orig5`, `mles_hs2048`, `mles_softmax6`, `mles_softmax5_3_h2048`)
while it gave only two, by row; and it wrote the block as valid while the report's numbers come from test. The table
then stopped at the limit of 6 conversation turns with no third proposal (the report has no per-round record, so it
is unknown in which round the second proposal came). The previous round's proposals for sections 6 and 2 of
`results.md` did not appear this time: `s6` ran out of request budget in conversation turn 4 and `s2` was never
reached.

**Even with a fully correct address this table cannot be verified.** Writing the correct address offline and
recomputing, all 8 cells find records, but the thresholds still reject them: `contrastive` and `original`, `hidden
1024` and `orig5` share no words, and nothing in the project connects them. This is the same conclusion as in the
0.7.5 section, and it is handed to a human by design. So 17/45 not moving shows neither that the feedback is useless
nor that it is useful; this table is not suitable for measuring it.

**A problem found on the way:** writing the block as valid (wrong) or test (right) produced exactly the same hint for
the human, with no statement of whether the candidate record's number agrees with the report. A person cannot tell
which is more trustworthy. 0.7.8 changed this: it now states the record that was read, the value and whether it
agrees; valid agrees 0/8 and test 8/8.

## Fifth real-model round: the new address format (0.7.6, dev set)

The user approved sending beyond-click-sim and ptls-experiments to the model (within 40 requests each). Both
repositories ran at the same time with the code at ca8e3df. Both are dev sets, and the address format was designed
while looking at them, so **this is not an out-of-sample result**.

| | beyond-click-sim verified | ptls verified | ptls conflicts | False positives | False conflicts |
|---|---:|---:|---:|---:|---:|
| Rules only | 5/256 | 17/45 | 52/68 | 0 | 0 |
| Model of the sixth held-out measurement (old format) | 5/256 | | | 0 | 0 |
| Hand-written correct proposals (offline) | 13/256 | | | 0 | 0 |
| **Fifth-round model (new format)** | **18/256** | 17/45 | 52/68 | 0 | 0 |

| Run | Tables investigated | Requests | Input / output tokens | Time (s) | Why it ended |
|---|---:|---:|---:|---:|---|
| beyond-click-sim | 7/35 | 40 | 285,287 / 9,807 | 5,316 | request budget |
| ptls | 8/29 | 40 (1 further HTTP 500 reached the investigation flow) | 251,572 / 6,490 | 5,380 | request budget |

The ledger for this round shows 86 requests, 80 successful, 6 failed; the median request took 131 seconds and the
longest 211, cost 0.

**beyond-click-sim: the model used the new notation.** Tables 3 and 4 were both written as `/[method={row}]/{column}`
and each was accepted (50 and 35 matches, no mismatches). The 13 new cells were checked by hand cell by cell: the
method name and the summary position match in every cell and the values agree (in table 4, `none` corresponds to
`_full` without a summary). Automatic checking is 0/13 for the same reason as in the previous two sections: the
labels list only the per-seed files. That is 5 cells more than my hand-written correct proposals, because the model
also investigated table 4, which I had not written. The two proposals for table 1 were rejected (one read the same
number for every column, the other used the same key for two rows) and both rejections were right. Table 29 was never
reached before the budget ran out.

**ptls: no improvement, but the reasons for failure are concrete.**

- Fixed-round table: the model matched the four files with `cell_keys` and used `{col:epoch:03}` correctly. The
  first time it wrote `[model_name=lgbm][feature_name=…]`, using the printed table's own column names while the
  selector only accepts `name` and `block`; the second time it changed to `[name=…]` but wrote no block, and each
  name appears once in the valid block and once in the test block. Both times not a single record was selected for
  the 8 cells.
- Section 6 of `results.md`: it wrote `line ` before the selector, which makes the address invalid.
- Section 2 of `results.md`: the proposal was accepted, but the cells it covers were already verified by the rules,
  so nothing was added.

In all three cases the model only saw "0 numbers match, no records 8" and could not tell whether nothing was selected
or two records were. Saying in the feedback how many records were selected (without giving values) should let it fix
the address itself. 0.7.7 already added that feedback (see the development log for 2026-11-16), and the sixth real
run's result is in the previous section.

**How to read this:** the new format worked on beyond-click-sim, all 13 cells right and no misjudgement. On ptls the
model understood the structure but got the address details wrong, and the code rejected it as designed. Both
repositories are dev sets; only the next out-of-sample measurement can say anything about generalisation.

## 0.7.5: the proposal address format (offline, dev set)

In the sixth held-out measurement the model added not a single cell, because it could not write the address: list
items could only be addressed by subscript, CSV row pointers had to be guessed, and a key decided by both row and
column could not be expressed. 0.7.5 extended the proposal format; the decision thresholds did not change, and
restrictions were added only for the new format. **This whole section is offline; no model was called**, and the
repositories used are dev sets.

**The new notations:**

| Notation | Example | Used for |
|---|---|---|
| Select a list item by name | `/runs/[method={row}]/mae` | lists distinguished by a `method` field, such as `aggregate_summary.json` |
| Select a CSV row by field | `[dataset={row}][negative_ratio={col:m}]/f1_mean` | `summary.csv` |
| Select a printed table's row by name and block | `[block=scores_test][name={row}__{col:epoch:03}]/mean` | pandas-printed results such as ptls, where a same-named row appears once in the valid block and once in the test block |
| Another cell of the same report row | `{col:m}`, `{col:epoch:03}` | two rows with the same name, told apart by the number in another column |
| A key in several parts | `{row.run}`, `{column.field}` | the records of each row or column are in different run directories |
| A key per cell | `cell_keys` → `{cell}` | the file name and the record name depend on both row and column |

**New restrictions:** exactly one record must be selected; selecting by value is not allowed (neither a value with a
decimal point nor the column being verified), and neither is selecting by the field to be read; one record
corresponds to one cell; two columns cannot read the same number. Of the several parts of a key, only the parts the
template uses count as the name. A key per cell is the loosest, so three more rules apply: it can fill only part of
an address, it cannot change the folder, and every row must have its own name.

**Compatibility:** the 9 saved runs (4 rounds each on Vuln and ptls, plus the sixth held-out measurement) were
recomputed with the old and the new code and the decisions are identical row by row. Only the rejection reason for
table 3 of the sixth held-out measurement changed ("several rows map to the same key" became the earlier-triggered
"the template does not vary with the column"); it is still rejected.

**Hand-written correct proposals (beyond-click-sim):**

| Table | Result |
|---|---|
| Table 3 (summary-position ablation, `[method=…]`) | accepted, 50 matches, 0 mismatches |
| Table 29 (preference F1, CSV + `{col:m}` + a two-part column key) | accepted, 16 matches; the `Qwen3.6-27B F1` column is handed to a human, because the `6` in the column name is not a whole word of the key (the key is `qwen36_27b`) |
| Table 1 (the 39-row overall table) | rejected: the two summary files hold records for only 18 rows, less than half; the `--` row's name is a subset of other rows' names and the rules cannot tell them apart |
| ptls fixed-round table (`cell_keys` + block + `{col:epoch:03}`) | all 8 cells map to the right rows and every value agrees, but it is handed to a human: nothing in the files says that `orig5` is hidden 1024 |

Scored on the 313-cell sample: verified 5 → 13 (256 verifiable cells), false positives 0, cells called conflicting
whose truth is not a conflict 0. The 8 new cells were checked by hand cell by cell and all are right; automatic
checking is 0/8 for the same reason as in the sixth measurement, that the labels list only the per-seed files. Most
cells of the sample are in other tables (per-seed runs, popularity runs), which this format extension cannot help.

**The attacker (simulating the worst possible model):** for every undecided cell it picks a record with `cell_keys`,
in one variant picking only records whose numbers match and whose name is close (looking for false positives), and in
another picking only the record whose name is most similar regardless of the number (looking for false conflicts).

| | ptls verified | Vuln verified | False positives | False conflicts | Wrong citations |
|---|---:|---:|---:|---:|---:|
| Rules only | 17/45 | 42/195 | 0 | 0 | 0 |
| Attacker, first thresholds (picking values) | 20/45 | 127/195 | 0 | 0 | **20** |
| Attacker, first thresholds (picking names) | 17/45 | 93/195 | 0 | **1** | **19** |
| Attacker, after tightening (picking values) | 17/45 | 67/195 | 0 | 0 | 0 |
| Attacker, after tightening (picking names) | 17/45 | 51/195 | 0 | 0 | 0 |

The first thresholds produced no misjudgements, but every cell could pick its own file: the F1 of `M1-home` was
matched to an `f1_a` with the same value in `compare_E1_m1_vs_m2.json`, with the name only close through `m1` (`M1-away`
has that word too). The old rule "shared words need several numbers all matching" rested on one key having to match
several numbers of a row; with a key per cell, each key only matches one number, so the rule no longer bites. Hence
the three restrictions above. I wrote the attacker, and the tightening was done while looking at its results, so a
smarter model may find another way.

**Still unsolved:** the column names of printed tables usually do not contain `mean`, so when checking by column name,
columns such as `hidden 1024` always need a human; and cells that need averaging over several seeds (the baseline row
of table 1) still cannot be expressed. Whether a real model can use these notations well has to wait for the next real
run.

## 0.7.4: no conflict when the selected record belongs to another row (dev set)

This fixes the false conflicts found by the sixth held-out measurement (see the next section). The rules were changed
using that very repository, so beyond-click-sim counts as dev from this version on and the numbers below are
in-sample; the next out-of-sample measurement needs a new repository.

**The rule.** When a cell is about to be called conflicting, first look at whether the selected record looks more like
another row of the same column. If all three of the following hold, the cell becomes insufficient evidence and is
flagged for human confirmation, with the explanation naming the other row:

1. The record agrees with the value another row of the same table and column reports;
2. Every word of this row that appears in the record's name also appears in the other row's name;
3. The record fits the other row's name at least as well as this row's.

Two cases are still called conflicting: when the record's name carries all the words of this row, it is this row's
record; and when the two rows are written the other way round, each record has a word the other lacks, so condition 2
fails. The rule only stops drawing a conclusion; it **does not start selecting the correct record**: the two
`traits candidate only` cells (truth: verifiable) are now insufficient evidence, not verified.

**Regression.** Before the change (f23fa44) and 0.7.4 each ran the report on every labelled project, and the decisions
and human-confirmation flags were compared row by row:

| Project | Change |
|---|---|
| beyond-click-sim | all 20 conflicts became insufficient evidence with a human-confirmation flag; the other 1,527 rows unchanged |
| ptls-experiments | 1 row: `mles_longformer` at `results.md:21` went from conflicting to insufficient evidence (needs human confirmation), for the reason below |
| project B | 0 changes to table decisions; 2 manifest checks changed because the project had new commits and downloads between the two runs (batch13, batch14), unrelated to this change |
| The other 5 projects | 0 changes |

The injection, capture and escape counts of mutation testing are exactly the same as before: project A
1,898 / 1,531 / 8, project B 1,410 / 513 / 30, Vuln 250 / 207 / 1, ptls 135 / 84 / 0. (project B's table cell
count went from 1,176 to 1,194, again because the project itself changed.)

**Why this ptls cell should change.** The old version matched line 30 of
`scenario_age_pred_baselines_unsupervised.txt`, which is the record of `mles_embeddings`; that file has no
`mles_longformer` at all. The labelled real source is `longformer_hs768_2_4` in
`scenario_age_pred_custom_unsupervised.txt`. The old "conflict" conclusion was right by coincidence while the citation
was wrong, and it had always been counted as a citation error in the evaluation. It is now insufficient evidence and
handed to a human. ptls's conflict recall therefore goes from 53/68 to 52/68.

**Evaluation (beyond-click-sim counted as dev, both versions using the same labels):**

| Metric (real/dev, 2,159 cells) | f23fa44 | 0.7.4 |
|---|---:|---:|
| Status accuracy | 65.7% | 65.8% |
| Verified recall | 49.9% | 49.9% |
| False positives | 0 | 0 |
| Conflict recall | 76.2% (99/130) | 75.4% (98/130) |
| Cells called conflicting whose truth is not a conflict | **5** | **0** |
| of which the truth is verified (the "false conflicts" of the evaluation table) | 2 | 0 |
| Evidence citation accuracy | 99.3% (699) | 99.3% (699) |
| Human intervention rate | 2.2% | 2.5% |

The 113 synthetic cells are unchanged (status accuracy 95.6%, false positives 4). The 313 cells of beyond-click-sim:
status accuracy 18.5% → 19.5%, cells called conflicting 5 → 0.

**Versions that were too wide and were stopped by the regression.** The first version compared only condition 3, and
during regression it also turned the planted `Uniform` error of project C into insufficient evidence: that record
really is the `Uniform` row's, and another row (`ROI-uniform`) just happened to report the same number. So "if the
record carries all the words of this row, it is this row's" was added; condition 2 prevents a record whose name carries
a word specific to this row (such as `longformer` in `mles_longformer`) from being taken by another row. Both cases
became unit tests.

## Sixth held-out measurement (0.7.3, commit f23fa44, rules and model)

The rules were changed after this (see the previous section), so it now counts as dev. The project is
`agafonovartem/beyond-click-sim` (`ae84db9`, no licence, analysed locally only, read-only), and only `final_results.md`
is checked. The sampling, the labelling rules, the main metrics and the known limits were written into
`var/researchbridge/heldout6/PREREGISTERED.md` before any tool output; the hashes were recorded when the labels were
frozen and checked before scoring, and nothing had changed. The rules and the model each ran once with the code frozen
at f23fa44. The user approved sending this repository to the model (within 40 requests).

The first scoring process was stopped by a session interruption and wrote no result at all; it was rerun with the same
code and the same labels, and that is the only score seen.

| Metric (313-cell sample) | Rules only | Rules + model |
|---|---:|---:|
| Labels | 256 verifiable, 56 insufficient evidence, 1 conflict | same |
| Verified recall | **2.0%** (5/256) | **2.0%** (5/256) |
| False positives | 0/57 | 0/57 |
| False conflicts | **5** | **5** |
| Citations of verified cells (checked by hand) | 5/5 correct | same |
| Citations of verified cells (automatic, against the sources the labels list) | 0/5 | same |
| Claim extraction recall | 100% | 100% |

Comparing the two runs cell by cell, **the decisions for all 313 cells are identical**: not a single mapping of the
model was accepted.

| Model run | |
|---|---|
| Tables investigated | 8/35 |
| Requests | 40 successful, plus 5 HTTP 500 and 1 timeout (46 in the ledger) |
| Tokens | 286,772 input / 8,543 output |
| Time | 6,547 seconds (median 134 seconds per request, longest 298) |
| Why it ended | request budget exhausted |
| Cost | 0 |

The rules alone take about 20 minutes on this repository (2,354 files, 676 runs, 1,546 claims), which is a usability
problem. After the 0.7.6 speed-up it takes about 2 minutes with every field of the result unchanged (see the
development log for 2026-11-13).

### Why the model added not a single cell

The model proposed 4 mappings, the code rejected all of them, and the rejections were right:

- **Table 3:** two rows (`none` and `history + candidate`) pointed at the same method name. "Several rows map to the
  same key" rejects it outright.
- **Table 1:** `aggregate_summary.json` is a list whose items are distinguished by a `method` field. The model wrote
  the pointer with the method name (`/{row}/macro_user_mae_mean`), but the pointers in the index are list subscripts
  (`/2/macro_user_mae_mean`), so not a single number could be read.
- **Table 29 (twice):** the pointer format of `summary.csv` was guessed by the model (`line {row}/column {column}`),
  and the row key gave only the dataset, not `m`. Again not a single number could be read.

Three further tables proposed no mapping within 6 rounds, one table hit an endpoint error, and the last table used up
the budget after a single request. So the limit this time is mainly the **proposal format**: the model has no way to
say "the item of the list whose `method` equals this value", and it was never told how to write a CSV row pointer. This
is the same class of problem as the "row × column" key of the ptls fixed-round table: the model understood, but could
not write an address the code can read.

### The 5 false conflicts (a defect in the rules)

They all come from the same table (`summary placement` ablation, lines 110–123) and none is flagged for human
confirmation. All 20 conflicts of the whole report sit on 5 rows of this table, and **all are false**.

| Row | The record the rules matched | What is really the case |
|---|---|---|
| `History + item stats / none` | `/0`: `..._history_summary_full` | the `none` run was not committed; `/0` is the `history only` row (line 111, which the rules already verified) |
| `Agent4Rec traits + item stats / none` | `/3`: `..._traits_summary_full` | same, not committed; `/3` is really the next row, `candidate only` |
| `Agent4Rec traits + item stats / candidate only` | `/8`: `..._traits_taste_..._candidate_summary_full` | the correct record is `/3`, with an identical value; `/8` is line 122, which the rules already used to verify line 122 |
| `Agent4Rec taste + item stats / none` | `/6`: `..._taste_..._summary_full` | not committed; `/6` is the `history + candidate` row |
| `Agent4Rec traits + taste + item stats / none` | `/9` | not committed; `/9` is the `history + candidate` row |

The reason is the same in every case: the column correspondence holds at table level (8 of 14 rows agree), and then each
row picks the record whose name is most similar. The word `none` appears in no method name, and the difference is only
"one word fewer", so the record carrying `history` was picked; the real record name of `traits candidate only` has no
`candidate`, so the one with an extra `taste` was picked. **The same record was used by two rows** (`/0` served lines
110 and 111, `/8` served lines 115 and 122), which itself shows one of the rows is wrong, but the rules did not check
this.

This is the same class of error as the `Yes / No` statistics rows of the fifth held-out measurement: the record
describes another row, yet the tool treated it as a value mismatch of this row.

### Other points

- **The 5 verified cells cite correctly.** Automatic checking is 0/5 because the labels list only the per-seed
  `metrics.json` and not the `aggregate_summary.json` in the same directory; the latter is a committed record and is
  equally valid under the labelling rules. Checked by hand cell by cell: lines 111, 117, 118 and 122 (two cells)
  correspond to `/0`, `/4`, `/5` and `/8`, with the values and the `±` agreeing. The labels are not changed.
- **"Field extraction accuracy" of 52.1% is a problem of how the labels are written.** All 150 mismatching cells are
  the same case: the label writes only the first column (`History + item stats`) while the tool combines the first few
  columns into the row name (`History + item stats none`). It is not an extraction error.
- **The single labelled conflict** (line 671, column 3, `0.00074974` written as `0.0008`) was called insufficient
  evidence by the tool. This is a rounding boundary, and it was written before scoring that conflict recall cannot be
  measured here.
- **Verified recall is low, but there is no misjudgement.** Of the 256 verifiable cells, 249 are called insufficient
  evidence. The two largest groups, `popularity_run` (74 cells) and `seed_run` (59 cells), are entirely insufficient
  evidence; where exactly each table gets stuck has not been analysed table by table.

### How to read this

- **The model brought no improvement at all this time.** The +61 cells on Vuln did not carry over to this repository,
  and the reason is the address format, not the thresholds. The thresholds behaved correctly here: all 4 proposals
  that could not read a number were rejected, with no misjudgement.
- **The rules have a real false-conflict defect**, more concentrated than in previous rounds: all 20 conflicts of one
  table are wrong, and none asks for human confirmation. That matters more than low recall.
- At the time of the measurement this repository was held out. 0.7.4 fixed the false conflicts on the basis of it, so
  it is now dev (see the previous section).

## Fifth held-out measurement (rules version 0.6.0, commit 18db56f, kept as a record)

Newer out-of-sample results exist since then (see the previous section). The rules were changed afterwards (only the
false conflicts and `sample_sd`), so it now counts as dev. The project is `Artur-Mo/VulnerabilityDetectors-Paper`
(`3a97f00`, GPL-3.0, read-only), chosen from the same candidate list as the previous time:
`neuromorphic-sleep-staging-pipeline` came before it, but its report is script-generated, which fails "prefer
human-written", so it was skipped. The labels come before tool output, and the main metrics and decision points were
written into `var/researchbridge/heldout5/PREREGISTERED.md` before scoring. It was evaluated once, and neither the
rules nor the labels were changed.

| Metric | Result |
|---|---:|
| Cases (5 reports) | 196 (195 verifiable, 1 insufficient evidence, 0 conflicts) |
| Verified recall | **21.5%** (42/195) |
| Evidence citation accuracy | 42/42, rows and fields checked one by one by hand |
| False conflicts | **2** |
| False positives | 0/1 (only 1 negative case, so this number is meaningless) |
| Claim extraction recall | 89.3% (175/196); the 21 unextracted cells are all listed cell by cell, no silent misses |
| Status accuracy | 21.9% (43/196) |
| Processing time | 4.0 seconds, no model cost |

**This project is very well behaved:** labelling found not a single difference, the only exception being the v2 AUC
change at `RESULTS.md:217`, which has no record in the committed history directory. So conflict recall cannot be
measured here and the false positive rate is meaningless; both were stated before scoring.

Planted errors (run afterwards on this project, again as predetermined): 258 injections on 43 verified cells, 207
called conflicting, 50 called insufficient evidence, 1 escape. The escape is the AUC of `M5-away`: the recorded value
is exactly 0.48005, so both 0.4800 and 0.4801 are reasonable roundings and it is not a real error. All 24 whole-column
swaps were called conflicting.

### What was and was not found

| Table | Cells | Called verified | Main reason |
|---|---:|---:|---|
| Overall table of the three seeds (`aggregate/M1_home/...`) | 30 | **30** | row names and field names agree |
| ModernBERT@2048 (`runs/M5_home.../f1`) | 12 | **12** | same |
| seed 42 detail | 30 | 0 | the table title says seed 42, the rules do not read titles, and the same row exists in all 3 seeds |
| Claim E | 15 | 0 | `Clean-trained / cleaned Juliet` corresponds to `clean_home`, which needs understanding the meaning |
| Context length (`@256 F1`) | 18 | 0 | the difference is the number in the column header; the records are in `endpoint_metrics/256/` |
| Context difference | 12 | 0 | subtraction is needed; the column mapping did not hold either |
| E4 per seed, means, cross-model | 23 | 0 | row names and paths do not match, partly not extracted |
| E4 v2 against v4 | 16 | 0 | the row names are fields (`Rows processed` against `processed_rows`), and the transposed-table rule does not support two files each taking a column |
| n=2,279 table, threshold diagnostics | 20 | 0 | conceptual row names, partly not extracted |
| Manual review, dataset row counts | 14 | 0 | counting from CSV or gz files, including 2 false conflicts |
| `M1 0.8910` reference column | 6 | 0 | numbers with a prefix were not extracted |

| Notation not extracted (21 cells in total) | Example |
|---|---|
| Text before the number | `M1 0.8910`, `M1-away 0.3745` |
| Interval | `[−0.0458, −0.0121]` |
| Scientific notation | `1.05e-06` |
| Interval and percentage range | `1.4%--7.6%`, `51–61%` |

Of the 173 cells called insufficient evidence, most say "there are candidate sources, but the column correspondence
cannot be determined". The rules still find candidates; they just cannot confirm them.

### The 2 false conflicts

`results/historical/.../MANUAL_REVIEW_RESULT.md` writes `Semantics preserved | 26 / 30`, and the CSV in the same
directory ends with a statistics block: `Semantics preserved = Yes, 26` and `Semantics preserved = No, 4`. The rules
mapped this column to the CSV's `label` column, and for this row selected the `= No` record, so it reported "26 and 4
contradict". `Vulnerability label preserved` behaves the same way. **The tool called a correct report a conflict, and
did not flag it for human confirmation.** This is a real defect: when row names differ only by `Yes` / `No`, no unique
record should be selected.

It was also found that `sample_sd` is not in the list of standard-deviation fields (only `std`, `stdev`, `sd`,
`stderr`). None of those columns mapped successfully this time, so it caused no misjudgement, but once the mapping
succeeds the number after `±` would only be reported as "only the mean was checked".

### How to read this

- **0.6.0's verified recall on a well-behaved project is 21.5%.** Everything it finds is correct, but only when the
  row name and the field name are nearly identical. This is the first out-of-sample result with a clear verified share,
  though it cannot be compared directly with ptls's 0/45, since the projects differ.
- **Most gaps this time are not notation problems.** The information that distinguishes the conditions sits in the
  table title, in a number in the column header, or in a conceptual name (seed 42, `@256`, `Clean-trained`). Tables
  like table 2 can still be fixed with rules; things like Claim E need an understanding of the meaning, which is
  exactly what the Phase 2 agent is for.
- **False conflicts matter more than misses.** The tool's promise is that it does not draw conclusions lightly, and
  these 2 break that promise; the proportion is small, but it has to be fixed.
- **The labels involve judgement.** 26 cells (12 differences, 14 counts) get their truth from arithmetic or counting,
  which the rules may not manage but a reader can, so they still count as verifiable. The labels were done by Claude;
  the overall tables were recomputed from the per-seed files (30 cells, no differences), and the user has not yet spot
  checked them.

## Fourth held-out measurement (rules version 0.5.0, commit c6e1c38, kept as a record)

This is the first time someone else's public repository was used. The rules were changed afterwards, so it now counts
as dev. The project is `pytorch-lifestream/ptls-experiments` (`b60ec1f`, Apache-2.0), chosen from 62 candidates with
criteria written in advance: the first to pass in list order. The labels come before tool output, and the metrics and
decision points were written into `var/researchbridge/heldout4/PREREGISTERED.md` before scoring. It was evaluated once,
and neither the rules nor the labels were changed.

| Metric | Result |
|---|---:|
| Cases (5 reports) | 527 (45 verifiable, 68 conflicting with the records, 414 insufficient evidence) |
| Verified recall | **0/45** |
| Conflict recall | **0/68** |
| False positives | 0/482 (95% upper bound 0.8%) |
| False conflicts | 0 |
| Evidence citation accuracy | nothing to check (not a single verified cell) |
| Claim extraction recall | 83.5% (440/527) |
| Status accuracy | 77.6% (409/527) |
| Human intervention rate | 10.4% (55/527) |
| Processing time | 293.6 seconds (96.3 on a second run), no model cost |

**Status accuracy is meaningless here.** 414 cells have the truth "insufficient evidence", so answering "insufficient
evidence" to everything scores 78.6%, one point higher than the tool. That is why it was decided in advance not to use
it as the main metric. On this project the tool called all 444 claims insufficient evidence, which amounts to finding
nothing at all.

### Where it went wrong

| Reason | Cells | Note |
|---|---:|---|
| `$\pm$` not recognised | 81 | the whole `results.md` table writes `0.877 $\pm$ 0.010`; none of it was extracted, but each cell is listed under "not extracted" |
| Other notations not extracted | 6 | `0.862 + 0.05`, `0.0005 improvement`, and the silent miss below |
| The row name is a concept while the record holds an experiment name | most | `contrastive` / `hidden 2048` corresponds to `mles_hs2048__010` of `epochs_mles_hs2048.txt`, which you only know by reading the directories and the configuration |
| Sectioned text reports cannot be read | 55 decisions | the same row name repeats per metric and split in one file (`Metric:` / `split_name` are the small headings above), and the rules only take values by position in the line, so they cannot tell test from valid or AUROC from accuracy |

Of the 444 cells called insufficient evidence, 308 say "there are candidate sources, but the column correspondence
cannot be determined" and 55 say "cannot uniquely determine which result this row corresponds to". **The rules had
already found the candidates; they just had no way to confirm them.**

0.5.0 claims that "all unextracted cells are listed", and here is a counterexample:
`experiments/transformers/readme.md:12` is a row of nothing but numbers, and its first cell `0.643 ± 0.004` was taken
as the row name, so it was neither extracted nor listed. Of 87 unextracted cells, 86 were listed and 1 was silently
missed.

### The conservative side

351 cells belong to experiments with no committed result file, and for 127 of them the mean and standard deviation
happen to equal some other record. 350 were actually checked and called insufficient evidence, 1 was not extracted,
and not one was called verified. This is the strongest confirmation so far of "coincidentally equal is not evidence".
But the false positive rate of 0 cannot be read on its own: the tool did not call a single cell verified, so a false
positive could not happen.

### Real differences the tool did not find

These were found while labelling, and the tool found none of them:

- **48 cells of `results.md` take the standard deviation and the mean from different splits.** The mean equals test,
  while the standard deviation differs from test and equals validation. For example `barlow_twins` writes
  `0.865 ± 0.007` while the record is test `0.865 ± 0.004` and valid `0.851 ± 0.007`. This pattern runs through almost
  the whole table and is very likely a wrong column taken when the table was made.
- **4 cells take their value from validation.** The means of `mlmnsp`, `tabformer` and `gpt` are valid, and the number
  after ± is the half-width of the confidence interval `t_pm`, not a standard deviation; `mles_longformer` is valid
  too. Every other row is test.
- **9 cells have means that disagree with the records.** The largest are Retail's `nsp_embeddings` writing 0.425
  against a record of 0.522, `sop_embeddings` writing 0.428 against 0.450, and `cpc_finetuning` writing 0.549 against
  0.525.
- **7 cells differ only in the standard deviation.** A few cells of the softmax document are off by an order of
  magnitude (`0.882 ± 0.03` against a record of 0.003), which may be a typo.

These are all comparisons between the report and the records inside the repository; the table may also come from
another run that was not committed, so one can only say "they do not match", not that the original author was wrong.

### How to read this

- **It cannot be compared with 0.4.0's 19.1%.** The project type and the proportion of truths differ, and 77.6% comes
  mainly from the 414 insufficient-evidence cells.
- **It cannot be read as recall 0 alone either.** This project's conventions differ from all the previous ones, and
  the single `$\pm$` gap blocked the most valuable 81 cells. How much could be found after fixing it cannot be measured
  from this run.
- **The labels involve judgement.** "Test mean with validation standard deviation" being a conflict is my judgement.
  Looking only at the means, `results.md` has 69 verified cells, 11 conflicts and 1 insufficient evidence; the tool
  extracted not a single cell, so recall is still 0 and the conclusion does not change. 4 cells (`mles_longformer`,
  `mlmnsp`, `tabformer`, `gpt`) only match the records through the validation values. Table 2 was recomputed from the
  per-fold JSON and table 1's standard deviations from the printed per-fold values, but the user has not spot checked
  them.
- **I looked at part of the content.** When choosing the project I looked at the beginning of the report and at the
  record format. The rules were frozen before the project was chosen, so this does not affect the rules.

## Third held-out measurement (rules version 0.4.0, commit 5847fb6, kept as a record)

This is the first time a completely untouched project was used. The rules were changed afterwards, so it now counts as
dev. project B is not a paper but a continuously iterated model project whose results are written in Markdown
engineering documents, with evidence scattered across JSON, saved command-line logs and lists. Everything was
read-only and the rules were not changed.

| Metric | Result |
|---|---:|
| Cases (9 reports) | 340 (190 verifiable, 146 with no run record, 4 conflicting with the records) |
| Status accuracy | **19.1%** (65/340) |
| Claim extraction recall | 48.5% (165/340) |
| False positives | 0/150 (95% upper bound 2.5%) |
| False conflicts | 0 |
| Verified recall | 2.6% (5/190) |
| Conflict recall | 0/4 |
| Evidence citation accuracy | **3/5** |
| Processing time | 31.6 seconds, no model cost |

"Called verified with a correct source" is only 3/190, that is 1.6%. The 38 cells that need counting list lengths or
adding up log lines could never be expected from the rules; removing them only raises status accuracy to 20.9%
(63/302), which is not a big difference.

### Where it went wrong

| Reason for the miss | Cells | Note |
|---|---:|---|
| Several numbers in one cell | 123 | `97/3/2`, `18(11)`, `.7696, fine class wrong 3`; not extracted |
| Decimal without the leading zero | 33 | `.7792` is not recognised as a number |
| Row whose first column is a number | 18 | for example `20 \| 0.826 \| 76.69%`; the whole row was not extracted |
| Number with a text annotation | 1 | `1(a vlog title)` |
| Transposed table | 27 | the columns are models and the rows are metrics (`v1 / v2 / v3`), and `batch*-score.json` plainly holds those values |
| Saved logs | about 37 | the evidence is tuples such as `[(46, 2, 10), (37, 4, 17), …]` |
| Counting list lengths or adding up | 26 | the rules do not do that kind of arithmetic |

Two further problems matter more than the scores:

1. **2 "verified" cells have no basis.** "Wrongly split branches = 7" in `S4_UNSEEN_PROBE.md` was matched to
   `abstained = 7` of a later model (v7): a different field, a different model, and the document predates that model.
   Both rows happen to hold 7, which was enough for the two votes the column mapping needs. The number itself is
   right, so the false positive rate stays 0 and only reading the citation reveals it.
2. **75 cells were silently missed.** Of the 175 unextracted cells, 75 sit in rows that are not in the "not extracted"
   list, because other cells of the same row were extracted. In most cases the composite cell was also merged into
   the row name, so the user has no way of knowing it was not checked.

### Real differences the tool did not find

`S4_UNSEEN_PROBE.md:50-51` writes that the second batch of probes got `25(18)` right inside the tree and `6` wrong,
and with the cap `27(0)` and `3`. Adding up the saved logs line by line gives 23(16)with 7 wrong, and 26(0)with 4
wrong. From the logs, 23+17−7=33 and 26+17−4=39, exactly the net scores both the logs and the report write; the
numbers in the report do not add back to the net score. The conclusion (the net score and the cap not being adopted)
is unaffected. The tool called 2 of those cells insufficient evidence and did not extract the other 2.

### How to read this

- **There is no regression, only insufficient coverage.** 0.4.0 scored 80.0% in-sample and 19.1% here; it cannot be
  compared directly with 0.3.0's 53.1% because the project type differs. The rules clearly fit paper-style tables
  where "the row name corresponds to a field and each cell holds one number".
- **The conservative side holds, with a discount.** 146 cells have no run record, and quite a few of their numbers
  happen to exist in other candidates, yet none was misjudged as verified. But 86 cells were only safe because they
  were never extracted; the cells actually checked and correctly called insufficient evidence number 60.
- **The labels have two limitations.** They were done independently by Claude and the user has not spot checked them.
  In the first scoring I wrote the status as `insufficient` (the tool uses `insufficient_evidence`), and after
  changing only that string the scoring was repeated; neither the meaning nor the rules changed, and the first
  1.5% is meaningless, with the file hash going from `36e2129d` to `1689dbf4`.
- **The project is alive.** During the measurement another job was adding files to project B and editing its
  engineering log. The sizes and modification times of these 9 reports are the same before and after, and the tool
  does not write into the project.

## Second held-out measurement (rules version 0.3.0, kept as a record)

The rules were frozen and ran once. These tables belonged to project A, the same project as the tuning set; the
rules were changed afterwards, so they now count as dev.

| Metric | real/heldout |
|---|---:|
| Cases | 392 |
| Claim extraction recall | 53.8% |
| Field extraction accuracy | 100.0% |
| Status accuracy | 53.1% |
| False positives / non-"verified" cases | 0 / 30 (95% upper bound 11.4%) |
| Verified precision / recall | 100.0% / 53.9% |
| Conflict precision / recall | 86.7% / 43.3% |
| False conflicts | 2 |
| Evidence citation accuracy (checkable) | 48.7% (195) |
| Human intervention rate | 0.5% |
| Processing time (seconds) | 23.1 |

By scenario:

| Scenario | Right / cases | Note |
|---|---:|---|
| Tables of the supplementary material | 0 / 164 | `\begin{tabular}` on the same line as the header, so the whole table was not extracted |
| Planted errors | 13 / 30 | the other 17 fall in the table that was not extracted; all 13 readable ones were called conflicting |
| Three run reports | 148 / 150 | 2 false conflicts: the report sits in its own run directory, so an earlier run should not count as a contradiction |
| v1 prediction table | 16 / 16 | |
| v1 main table (row names differ from key names) | 31 / 32 | 1 insufficient evidence: the key `vgg_delta_uniform` contains the row name, and the path template was wrong |

### A wrong citation is worse than a wrong status

Of the 195 cells whose status was right, 100 have citations that do not match the labels. Checked by category:

| Cells | What the tool cited | Judgement |
|---:|---|---|
| 50 | the `sample-final` report cites `sample-results.json` | that file is a complete copy of this run, so the label is too strict. The labels were not changed |
| 34 | the `sample-evaluation` report cites the results of another run | **a real error**: 16 of the 17 rows are identical between the two runs, so they match by coincidence |
| 16 | `paper/v1/tables/main.tex` cites `output/pdf/v1/paper-ieee.pdf` | **circular reasoning**: verifying the paper's table against the PDF the paper itself compiled |

The consequences of circular reasoning are the worst: a wrong number written in the `.tex` is compiled into the PDF
and then "verifies". Planted errors only change the source files in memory, so **neither mutation testing nor planted
errors can detect it, and a false positive rate of 0 / 30 cannot rule it out**.

### Not measured yet

- The negatives are all planted errors and there are 0 real negatives: when checked, these tables agree completely
  with the result records.
- One single project, which says nothing about the naming and directory structure of other projects.
- Run matching has 0 cases on this data.

## 0.6.1 results (all in-sample, kept as a record; the latest in-sample numbers are in the "0.7.4" section)

| Metric | All | real/dev | synthetic/dev |
|---|---:|---:|---:|
| Cases | 1,959 | 1,846 | 113 |
| Claim extraction recall | 98.6% | 98.5% | 100% |
| Status accuracy | 74.9% | 73.7% | 95.6% |
| False positives | 4 | 0 | 4 |
| Verified recall | 63.0% | 60.6% | 100% |
| Conflict recall | 79.3% | 76.7% | 100% |
| False conflicts | 0 | 0 | 0 |
| Evidence citation accuracy | 100% (768) | 100% (694) | 100% (74) |

The "All" column is lower than 0.6.0 only because the 196 cells of VulnerabilityDetectors-Paper were added; the older
projects did not regress.

| Project | Cases | Result when held out | 0.6.1 |
|---|---:|---|---:|
| VulnerabilityDetectors-Paper | 196 | 0.6.0: verified 42/195, false conflicts 2 | verified 42/195, false conflicts 0 |
| ptls-experiments | 527 | 0.5.0: verified 0/45, conflicts 0/68 | verified 17/45, conflicts 53/68 |
| project B | 340 | 0.4.0: 19.1% | 65.6% |
| The original 783 real cases | 783 | | 78.4% |
| Synthetic scenarios | 113 | | 95.6% |

Mutation testing: project A 1,898 injections with 8 escapes; project B 657 injections with 2 escapes;
VulnerabilityDetectors-Paper 258 injections with 1 escape (a rounding boundary, not a real error); ptls 135 injections
with 0 escapes. ptls has only 17 cells called verified, so there are few places to inject and that 0 does not say
much. Mutation testing only alters the mean and not the number after `±`, which unit tests cover.

**All of these are in-sample results; 0.6.1 has no out-of-sample score.** 0.6.1 only fixed the false conflicts and
`sample_sd`, so the closest out-of-sample reference is still the fifth measurement on 0.6.0. ptls's improvement does
not represent generalisation, and its 91.1% comes mainly from the 414 insufficient-evidence cells; look at verified and
conflict recall instead.

Still unsolved: tables whose row names are concepts rather than record names (`contrastive` against `mles_orig5`)
can basically not be checked; and when most rows of a section are wrong no mapping can be made — Retail table 1 has
only 2 of 6 rows matching, so 4 obvious errors were only called insufficient evidence.

## 0.5.0 results (all in-sample, kept as a record)

| Metric | All | real/dev | synthetic/dev |
|---|---:|---:|---:|
| Cases | 1236 | 1123 | 113 |
| Claim extraction recall | 100.0% | 100.0% | 100.0% |
| Field extraction accuracy | 100.0% | 100.0% | 100.0% |
| Status accuracy | 76.5% | 74.5% | 95.6% |
| False positives | 4 | 0 | 4 |
| Non-"verified" cases | 256 | 217 | 39 |
| False positive rate | 1.6% | 0.0% | 10.3% |
| 95% upper bound of the false positive rate | 3.9% | 1.7% | 23.6% |
| Verified precision | 99.4% | 100.0% | 94.9% |
| Verified recall | 72.3% | 70.1% | 100.0% |
| Conflict precision | 98.4% | 100.0% | 94.1% |
| Conflict recall | 80.5% | 75.4% | 100.0% |
| False conflicts | 0 | 0 | 0 |
| Evidence citation accuracy | 100.0% | 100.0% | 100.0% |
| Run matching precision | 100.0% | 100.0% | 100.0% |
| Run matching recall | 100.0% | 100.0% | 100.0% |
| Human intervention rate | 1.8% | 1.0% | 9.7% |
| Processing time (seconds) | 92.0 | 92.0 | 0.1 |
| Model cost | 0 | 0 | 0 |

The 291 cells that were not decided correctly:

| Scenario | Wrong / cases | Tool decision | Reason |
|---|---:|---|---|
| project B: saved logs | 51 / 93 | insufficient evidence | the row name and the log use different words ("A baseline" against `A ensemble OOF`), or a line holds several records of the same shape |
| project B: JSON records | 24 / 59 | insufficient evidence | the row is addressed by a numeric key (`real_groups = 15`), or the source is a subset report |
| project B: counting lists and adding up logs | 38 / 38 | insufficient evidence | the rules do not do that kind of arithmetic |
| project B: real differences | 4 / 4 | insufficient evidence | only visible by adding up the log line by line |
| PDF appendix caption block (including planted errors) | 69 / 69 | insufficient evidence | row names and numbers are spread over several lines and are not table rows |
| Strategy diagnostics table | 40 / 40 | insufficient evidence | the rows of one column come from two different structures, neither reaching a majority |
| Difference column of the artists table | 24 / 72 | insufficient evidence | the stored value is a decimal, the column header has no `%`, so the unit cannot be inferred |
| v1 main table | 16 / 32 | insufficient evidence | row names differ from key names |
| Median column of the latency table | 14 / 28 | insufficient evidence | `median` was taken as a statistic name and the path template split by row |
| Ratings from another reviewer | 5 / 10 | 4 verified, 1 conflict | the file structure and the values match; only "whose ratings these are" does not. All 4 false positives are here |
| Planted errors (new tables) | 6 / 30 | insufficient evidence | they fall in the columns that cannot be found above |

Except for the reviewer scenario, everything else is simply not found; no error was called verified.

Mutation testing:

| Project | Cells | Baseline verified | Injected errors | Called conflicting | Still called verified |
|---|---:|---:|---:|---:|---:|
| project A | 459 | 323 | 1,898 | 1,531 | 8 |
| project B (9 reports) | 512 | 121 | 657 | 309 | 2 |

project A's 8 are still the same derived columns as before: after one record is altered the mapping moves to an
intact copy, and the source column of the same row is called conflicting. project B's 2 are cases where a faked
whole column happened to equal a value in a multi-level wildcard field
(`/candidates/*/oof/levels/*/correct`), which is a known limit. Errors on transposed tables are only called
insufficient evidence, not conflicts, so the conflict count is low. Whole-column swaps are still undetectable (135 of
project A's 176 cells are still called verified).

### How to read 0.5.0's numbers

- **All of these are in-sample results; 0.5.0's out-of-sample result is in the fourth held-out measurement.**
  project B went from 19.1% to 65.6% because exactly the problems it exposed were fixed. On the next new project,
  ptls-experiments, both verified and conflict recall are 0.
- **The old scores were not sacrificed.** The original 783 real cases are still at 78.4% and the original unseen
  tables' 362 cells still at 74.0%; the synthetic scenarios went from 91.2% to 95.6% and false positives from 7 to 4.
  The "All" column dropped only because project B was added.
- **The definition of citation accuracy became stricter.** When a cell holds several numbers, the source of every
  number has to be correct for the cell to count as right.
- **Preferring the report's own directory is an assumption.** When a report sits in the wrong directory it distorts the
  result.
- **The column-header vocabulary was written while looking at these scenarios.** It is small, and columns outside it
  are not judged.
- **The labeller is still Claude**, the same as the author of the rules, and has not been spot checked by a
  researcher.

## Baseline results (rules version 0.2.0, kept for comparison)

The group names in the table below are the groups of that time. "real/heldout" really was not used to tune the rules
then.

| Metric | All | real/dev | real/heldout | synthetic/heldout |
|---|---:|---:|---:|---:|
| Cases | 420 | 65 | 242 | 113 |
| Claim extraction recall | 80.2% | 100.0% | 69.0% | 92.9% |
| Field extraction accuracy | 99.1% | 100.0% | 98.2% | 100.0% |
| Status accuracy | 29.0% | 100.0% | 0.0% | 50.4% |
| False positives / non-"verified" cases | 22 / 76 | 0 / 11 | 0 / 26 | 22 / 39 |
| False positive rate | 28.9% | 0.0% | 0.0% | 56.4% |
| 95% upper bound of the false positive rate | 40.0% | 25.9% | 12.9% | 70.7% |
| Verified precision | 81.8% | 100.0% | — | 67.2% |
| Verified recall | 28.8% | 100.0% | 0.0% | 60.8% |
| Conflict precision | 10.3% | 100.0% | 0.0% | 50.0% |
| Conflict recall | 9.3% | 100.0% | 0.0% | 18.8% |
| False conflicts | 32 | 0 | 32 | 0 |
| Evidence citation accuracy (checkable) | 100.0% (99) | 100.0% (54) | — (0) | 100.0% (45) |
| Run matching precision / recall (cases) | 100% / 100% (27) | 100% / 100% (9) | — (0) | 100% / 100% (18) |
| Human intervention rate | 8.1% | 1.5% | 13.2% | 0.9% |
| Processing time (seconds) | 14.5 | 12.6 | 1.9 | 0.0 |
| Model cost | 0 | 0 | 0 | 0 |

### How to read these numbers

- **dev 100% and real held-out 0% is direct evidence of overfitting.** The rules are completely right on the project
  they were tuned on and get not a single cell right on another project. The previous stage's "zero escapes out of
  1,098 errors" says nothing about generalisation.
- **The false positive rate depends on the mix of scenarios, not on a natural rate.** The negatives of the synthetic
  set are deliberately designed hard cases, and 56.4% only shows that these types cannot be defended against. The
  0.0% on the real held-out set comes from 26 planted errors, and the tool confirmed almost nothing there (0 verified
  cells), so that 0 is not proof of ability.
- **The real held-out coverage is very narrow.** 216 cells come from three tables of one project, 88 of them from a
  PDF, and the tool does not currently look for numbers in PDFs.
- **The 100% on run matching covers only one directory convention** (`eval_*`). On projects without that convention
  the metric is empty (0 cases).
- **Citation accuracy only counts verified cases that were decided correctly**, and says nothing about the citations
  when the decision was wrong.
- **The labeller is Claude, not the researcher, and is not independent of the author of the rules.** The same holds
  for the synthetic scenarios. Only a human spot check can mitigate this.

## Failures that have been fixed

| Failure | Impact | Handling | Version |
|---|---:|---|---|
| A row has no record of its own (the run was not committed) or its name differs by one word, and the rules picked another row's record of the same column and used it to call a conflict | 20 false conflicts (beyond-click-sim) | When the record agrees with the number another row reports, every word of this row that appears in the record also appears in the other row, and it fits the other row at least as well, the cell becomes insufficient evidence and is handed to a human | 0.7.4 |
| Two rows both write 7 and both contain `ensemble`, giving two votes that matched a later model's `abstained` | 2 verified cells with no basis | One record cannot support two rows; a small vocabulary additionally checks correct/wrong/abstained | 0.5.0 |
| Cells such as `97/3/2` and `18(11)` were not extracted and were merged into the row name | 123 cells | One claim per number, each inferred by its position | 0.5.0 |
| `.7792` was not recognised as a number | 33 cells | Decimals without the leading zero are accepted | 0.5.0 |
| A row of nothing but numbers had no row name | 18 cells | The first number is the row name | 0.5.0 |
| Unextracted cells disappeared silently | 75 cells | Listed cell by cell under "not extracted" | 0.5.0 |
| Transposed tables (columns are models, rows are metrics) could not be found | 27 cells | The column names are the file's keys and the mapping only counts when the whole row matches; verify only, never a conflict | 0.5.0 |
| Saved logs (`name:32 [(47, 1, 10), …]`) could not be found | about 42 cells | Numbers in the name count as part of the name, and the number of numbers is part of the position | 0.5.0 |
| After the new extraction, single-letter abbreviations plus small integers caused false conflicts (found during development) | 5 cells | A small integer must hit a row-name word completely; columns relying only on small integers do not count as a half-row mapping and are not lightly called conflicting | 0.5.0 |
| Transposed tables stole existing column mappings and attached to a subset or another field (found during development) | 14 + 18 mutation escapes | Existing column mappings take priority; all rows must share the same parent and a deeper field with the same name does not count | 0.5.0 |
| Small integers were rounded to 0 decimals, so 3.3715 also counted as "equal to 3"; other fields thus formed a fake "another record" | 32 false conflicts | Integers must be exactly equal; small integers cannot be the basis of "another record" | 0.3.0 |
| An integer column tied between several files and fields and no mapping could be formed | 96 cells insufficient evidence | Only the location that hits the row name most completely votes | 0.3.0 |
| Column mapping required more than half of the rows to agree, so 2 swapped rows out of 4 prevented a mapping | 4 cells insufficient evidence | Half is enough | 0.3.0 |
| When the first column is an index, the whole row was not extracted | 72 cells not extracted | The index counts as part of the row name | 0.3.0 |
| Bold numbers could not be parsed and were mixed into the row label | 8 cells not extracted, 3 field errors | Markup is stripped before parsing | 0.3.0 |
| `85.3%` writes the percent sign only in the cell; round-half-even; label fields not listed | 10 cells insufficient evidence | Fixed item by item | 0.3.0 |
| `0.82 ± 0.02` | 3 cells not extracted | Recomputed from several records only when the report states it is a mean, with the spread checked | 0.3.0 |
| Numbers were not looked up in PDF, YAML, logs or notebook output | misses | Text sources added, with the restrictions below | 0.3.0 |
| The header says test set but the numbers come from validation; two columns swapped as a whole; a field with the same name is really a different quantity | 12 false positives | A small vocabulary, judging only when both sides hit and differ | 0.3.0 |
| A summary contradicts the raw runs; a stored metric contradicts the counts; a value comes from a failed run | 3 false positives | Per-row result files, TP/FP/FN recomputation, status fields | 0.3.0 |
| The locator of a LaTeX table's first row miscounted the rule lines and cited the wrong line | locator error | Rule lines are counted | 0.3.0 |
| Verifying a paper's table against the PDF the paper itself compiled (circular reasoning) | 16 citation errors | A LaTeX report does not accept PDF and TXT; other reports do not accept a document with the same name or one inside a build directory; a verification from a document is marked "not a run record" | 0.4.0 |
| A run report cites the results of another run | 34 citation errors, 2 false conflicts | Records in the report's own directory are preferred, and other runs are not contradictions | 0.4.0 |
| `\begin{tabular}` on the same line as the header | 164 cells not extracted | Parsing starts after the column format; `tabularx` and `tabular*` are supported | 0.4.0 |
| A key name or file name contains the row name (`vgg_delta_uniform`, `when_local_budgets`) | 1 cell insufficient evidence | Every word of the name must point at this row | 0.4.0 |
| The condition of the mapped file was applied to records elsewhere, and the comparison was silently skipped | 24 escapes in mutation testing | A condition applies only when that position has several values in one row | 0.4.0 |
| `$\pm$` not recognised | 81 cells not extracted | Read as `±`, with `\pm`, `+/-` and `+-` supported as well | 0.6.0 |
| Sectioned text reports were read only by position in the line and could not tell split from metric | 53 conflicts missed (together with the row above) | Read as records by column name and small headings; sections inside a table are mapped separately; the number after `±` is compared with the record's `std` | 0.6.0 |
| When a whole row consists of `±` numbers, the first cell was taken as the row name | 1 silent miss | Listed cell by cell as not extracted | 0.6.0 |
| A number was taken for a single-letter abbreviation (`2` matching `25`); a number in a row name matched only partly | 1 false positive (appeared during the fix) | Abbreviations are limited to letters, and a number in a row name must match in full | 0.6.0 |
| The mean voted for fields such as `t_int_l` of the same record | 3 false conflicts (appeared during the fix) | When a record has a mean, its other statistics only answer the columns that name them | 0.6.0 |
| A percentage of the same row was taken for a name, and its number made `= No` the unique top score | 2 false conflicts | A percentage is not a name; before calling a conflict, if another record that matches this row equally well, each with a different qualifier, holds the reported number, the cell becomes insufficient evidence and a human is asked | 0.6.1 |
| `sample_sd` was not in the list of standard-deviation fields | caused no misjudgement | `sample_sd` and `sample_std` added | 0.6.1 |

Free text is weak evidence, so it carries extra restrictions: it is used only when there is no structured result; it
does not count as "another record"; the row name must come before the first number and the line must not mention
other rows of the same table; and either all rows must agree, or a majority must agree and sit on adjacent rows. All
of these restrictions come from one regression: after text sources were first added, project A went from 0 conflicts
to 15 false positives, which the case set did not notice because those tables were not labelled. Labels were added
afterwards.
