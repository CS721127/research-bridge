# ResearchBridge development log

> The real projects measured in this log are unpublished work of the author. Their names are replaced by neutral
> identifiers — project A, project B, project C — and neither their files nor their labels are part of this repository.
> The rules, the labelling procedure and the synthetic case set are, so every measurement described here can be
> repeated on a project of your own.

## 2026-11-03 · Phase 0 audit and the Phase 1 vertical slice

### What was done

- Phase 0: audited every module of the predecessor product and produced a migration audit (reuse / adapt / replace /
  defer). A local tag was taken as a snapshot; the old code was left untouched.
- Phase 1: created the `researchbridge/` package with a deterministic chain "report claim → run → evidence →
  finding → report", entry point `python -m researchbridge`. No external model is called and the research directory
  is read-only.
- Ideas carried over from the old code (rewritten, not imported): content hashing, deterministic decisions, unknown
  is not a pass, every conclusion carries evidence, results bound to an input fingerprint, recorded human decisions,
  read-back verification of the report, a trace of tool executions.

### Commands actually run and their results

```bash
.venv/bin/python -m pytest researchbridge/tests -q   # 14 passed
.venv/bin/python -m researchbridge check <project-dir>
```

The real directory (a five-round NCBI Disease / Qwen3 experiment, packaged without weights): 356 files, 19 runs
(15 evaluations, 4 trainings). 145 claims were extracted from its three reports and 150 findings produced:
147 verified, 3 insufficient evidence, 0 conflicting, 0 not checked. Re-running on the same input produced a
byte-identical report.

Findings worth recording (all from tool output):

1. The P/R/F1, TP/FP/FN and JSON failure counts in the reports agree with `metrics.json` of the matching evaluation
   directory and can be recomputed from the per-item counts in `predictions.jsonl`; the best round of the three
   fractions, re-selected with the recorded rule (highest F1, earliest on a tie), matches the report. This shows the
   report agrees with the dev-set evaluation records. It does **not** mean the results were reproduced, and it says
   nothing about the test set.
2. The README says "per-round weights and optimizer are in the checkpoint directory", but none of the 15 checkpoints
   in this directory holds weights or optimizer files (it is the without-weights package). "All model checkpoints are
   retained" in the final summary is likewise only partly supported. Recorded as insufficient evidence.
3. In 10 evaluation runs, `fraction=0.1` in `config.json` differs from `training_fraction` (0.25/0.5); the directory
   name agrees with `training_fraction`, so the latter is used. The meaning of the field needs confirmation (listed
   under "needs your confirmation" in the report).
4. The run paths in `status.json`, `best_models.json` and `all_epoch_results.json` are absolute paths from another
   Windows machine; the tool matches them by directory name. Every value agrees with the raw runs, and the cited
   checkpoint steps correspond to the rounds.

### Problems found and fixed during development

- Extraction: "stop and retain evidence" in the README was misread as a file-retention claim, while the real location
  statement ("per-round weights and optimizer: path") was not extracted at first. Added an "item: path pattern" rule
  and excluded "retain evidence".
- Too permissive: a checkpoint directory existing was enough to call the checkpoints retained. Now weight files must
  exist as well.
- The Windows path regex had one backslash too many and therefore never fired; a test found it.

### Not implemented / known limits

- Claim extraction covers tables and a small number of fixed sentence patterns; other statements are not checked
  (they appear as "not checked" in the report).
- Run identity depends on directory naming (`train_050`, `eval_050_epoch_5`) and `config.json` fields; other project
  structures need new rules or a `claims.json`.
- No image evidence, no structural parsing of paper PDFs, no OCR (Phase 3). No script is executed: "recomputation"
  is based only on the saved per-item counts.
- Only one directory is looked at: weights stored separately outside it are not discovered unless the parent
  directory is scanned.
- State is stored in JSON files, with no SQLite index and no web interface.

### Next steps (smallest tasks)

1. Scan the parent directory so that "weights are stored separately" claims can be verified.
2. Once the user confirms the meaning of the `fraction` field, record it with `decide --ack`.
3. Run `scan` on project C, record which structures cannot be recognised, and use that as
   the basis for extending the rules.
4. Before Phase 2, build a small hand-labelled case set (field extraction, matching, conflict P/R, false positive
   rate) as the baseline the agent has to beat.

## 2026-11-03 (continued) · Phase 1 hardening: multi-package directories, weight hashes, hash manifests, a second project diagnosis

### What was done

- **Scanning from a parent directory**: `check <parent-dir>` now finds the reports automatically (every `.md` at a
  project root and in folders that directly contain run directories). Relative path patterns in a report are resolved
  against the report's own folder, and runs in summary files are matched by directory name.
- **Selected-weight verification**: files that record a `checkpoint` and a `weight_sha256` (such as
  `selection_info.json`) are recognised, the hash of the weight file is computed when needed, and the result is linked
  to the training checkpoint and to that round's evaluation F1; a zip with the same name is compared by member names
  and sizes only. Hashes are computed before claim checks, so "all checkpoints are retained" claims also count
  weights that are stored separately and hash-consistent.
- **Packaging notes**: when weights or the optimizer are missing, the sentence in the package's own note saying they
  were excluded is cited as evidence.
- **Hash manifests**: JSON manifests (path + sha256) and `sha256sum`-format text manifests are supported; entries are
  resolved against the manifest directory or the project root. An inconsistency in a manifest without a date is a
  conflict; a manifest with a date or a release marker is treated as a snapshot, and an inconsistency there is
  insufficient evidence (the current file is no longer that version).
- System files such as `.DS_Store` are ignored; claims are not extracted from instruction files such as AGENTS /
  CLAUDE / CODEX / *TASK*; a "retained" claim must list at least two kinds of artefact or say "all retained".

### Commands actually run and their results

```bash
.venv/bin/python -m pytest researchbridge/tests -q    # 19 passed
.venv/bin/python -m researchbridge check <ner-parent-dir>
.venv/bin/python -m researchbridge check <project-dir>
```

- NER parent directory: 150 verified, 3 insufficient evidence, 0 conflicts; 718 tool calls (358 of them hashes);
  repeated runs gave byte-identical reports. The weight hashes of the three selected adapters agree with
  `selection_info.json` and map to the training checkpoint and that round's dev F1; all 355 file hashes listed in
  `file_manifest.json` agree. "Per-round weights and optimizer" in the README is still insufficient evidence: only 3
  of the 15 checkpoints (the best round of each fraction) have their weights stored separately, and the packaging note
  states that the remaining weights and the optimizer were excluded.
- Project C (a diagnostic run, no rules written for it): 1,198 files, **0 runs recognised**. Every
  finding came from 6 hash manifests: 6 files in `records/FILE_SHA256.txt` (README.md, decision_log.jsonl, …) were
  modified after they were recorded (conflict); some files in 4 dated release/fix manifests are no longer the snapshot
  version; 42 files of the dataset manifest are not in this directory (the data may live in Colab or elsewhere). The
  research claims in the README status table (32/32 GPU output hashes agree, single-rater blind review, P2 not run, …)
  were listed as "not checked".

### Conclusions from the second project

- Run recognition currently depends on the NER project's conventions (`config.json` / `metrics.json` / `train_*` /
  `eval_*`) and does nothing for generative projects: the evidence is images, per-image `.png.json`
  metadata, blind-review directories (R1/R2/R3), audit and decision logs.
- Only the example files use the `run_id + status: planned` format and there is no real run manifest, so
  manifest-based run recognition is deliberately not implemented (avoid over-design).
- This belongs to Phase 3 (multimodal and visual evidence) and comes after Phase 2.

### Next steps

1. (Waiting for the user) confirm the meaning of `fraction` in the NER evaluation config and record it with
   `decide --ack`.
2. Build the small hand-labelled case set used to compare the Phase 2 agent with the rule baseline (field extraction,
   run matching, conflict P/R, false positive rate).
3. Phase 2: add a bounded investigation agent on top of the deterministic tools (reusing the old model adapter and
   usage protection), starting with "propose candidates and questions when a claim cannot be linked automatically".

## 2026-11-03 (continued) · Stable keys and human decisions

- Problem: decisions were stored against positional numbers (C012, F154). The same finding gets different numbers
  when scanning the experiment directory and the parent directory (F150 / F154), and adding a line to the report
  shifts every number, so old decisions land on the wrong item.
- Changed to content-derived stable keys: claim key = type + file + original sentence + metric + context; finding key
  = check type + claim key (or the object of a project-level check). `decide` still accepts the visible number and
  converts it internally; a regression test inserts a line before the report and checks that the decision still
  applies to the same claim.
- A human decision may carry `--status`. The change is written into the finding's facts ("status changed from A to B
  by human decision") and into the "Human decisions" section of the report; it never takes effect silently.
- Recorded user confirmation: `fraction=0.1` in the NER evaluation config is the default of `--fraction` written
  through `vars(args)` and is not used by the evaluation; the basis is `code/epoch_runner.py` lines 265, 266, 311 and
  `code/epoch_workflow.py` line 134. In both scan scopes the item is now "verified (human decision)".
- Result: experiment directory 147 verified / 2 insufficient; parent directory 151 verified / 2 insufficient; 0
  conflicts, nothing left to confirm. 20 tests pass.
- User note: the NER data is test data and may be modified; project C must not be modified;
  the next test subject is project A (a finished study whose conclusion failed).

## 2026-11-04 · Generic table verification and mutation testing (project A)

project A (a finished study with a failed conclusion; 18,456 files) became the third test subject. The earlier rules
depended on the NER directory conventions and did almost nothing for it, so instead of writing rules for it, a generic
mechanism was built: every numeric table cell is a claim, and its source is inferred from agreement across rows.

### Mechanism

See "Generic table verification" in the README. The key principle: an equal number is not evidence, the row label must
match as well, and the mapping of a column must be decided by more than half of the rows together.

### Problems exposed by real data (each has a regression test)

- A single-word row label was scored down to 0 by path words: `edge` scored 1, `signals/raw/test/correlation`
  subtracted 1, and the label was filtered out, while multi-word labels passed. The row-label gate became "did it hit
  at all", with the score used only for ranking.
- When only the best-scoring location voted, a single-seed record that happened to round the same beat the aggregated
  record: the 8 cells of reviewer feedback actually belong to `ensemble` and all agree. Now every location that hits
  the label votes.
- `history/*/epoch` contains every round, so any round "matches" and ties with `selected_epoch`. On a tie, prefer the
  field that has exactly one value per row.
- With a strict intersection for conditions, one wrong row erased the whole condition (`budget=0.5`) and the wrong
  cell only became "insufficient evidence". Changed to a majority decision, so the error can show up as a conflict.
  Found while writing a test.
- Camel-case splitting turned `StyTr2` into `sty` and `tr2`; a role note in parentheses ("(primary)") was taken as a
  row label. Both fixed.

### Mutation testing (project A, 204 table cells, 189 verified at baseline)

| Injected error | Called conflicting | Insufficient evidence | Still called verified |
|---|---:|---:|---:|
| Last-digit change | 180 | 9 | 0 |
| +10% | 180 | 9 | 0 |
| Value copied from another row | 179 | 10 | 0 |
| Digit transposition | 156 | 8 | 0 |
| Whole column faked | 0 | 190 | 0 |
| Result file tampered with | 173 | 4 | 0 |
| **Total 1,098** | **868** | **230** | **0** |

The first round had 143 escapes, 142 of them from "result file tampered with": the same result existed as both
`summary.json` and `main.csv`, and after one was changed the mapping simply moved to the other. That produced the rule
"records that disagree in several places are a conflict". The remaining escape was a cell changed to `0.00`, where
the two zeros formed a mapping from 2 of 8 rows; that produced "more than half" and "0 does not vote".

**This 0 must not be read as a generalisation result:** the rules were tuned on this very project, so it is an
in-sample result, and only these error kinds were tried. Of the 104 cells in a whole-column swap, 92 were still called
verified; that is a documented limit and is not counted as an escape.

### Real results

- project A: before decisions 192 verified, 16 insufficient evidence, 1 conflict, 1 to confirm (24 items were
  pending when this stage began); after recording the decisions below, 193 verified, 16 insufficient, 0 conflicts,
  0 pending.
- The 192 verified before decisions = 189 table cells + 3 hash manifests.
- The 16 insufficient = 14 cells of tables that are not result tables (9 design examples, 4 command-line defaults,
  1 hardware note; the report summarises them per table and the JSON keeps the per-cell results) + 2 `seed=42` claims
  (run discovery found no run records in this project).
- The 1 conflict found by the new rules: the VGG content distance of B8 is 1.50807 in `sample-results.json` and
  1.50706 in `runs/sample-evaluation/evaluation.json`. Checked by hand: these are two different runs 6 minutes apart
  (different run ids, 187 numeric fields differ including timing fields), and the minimum brush budget changed from
  1.0% to 1.3% between them; the report agrees with the newer one. So this is probably not a report error, but the
  project really does hold two different records. The user confirmed the report is based on the newer sample-final
  run, which was recorded with `decide --ack --status verified`; the report's facts and its "Human decisions" section
  both note the change.
- NER parent directory 151 verified / 2 insufficient, experiment directory 147 verified / 2 insufficient, unchanged.
- Two `check` runs on the same input gave byte-identical reports; `verify-report` passed.

### What was not verified

- **The table logic has only run on one real project plus synthetic data.** Project C, kept for
  out-of-sample checking (read-only, 1,241 files unchanged before and after) and the default report of the
  biomedical NER project contain no table cells, so nothing was actually tested there.
- Column mappings were only spot-checked by hand: 24 were checked one by one in the previous round; of the new
  mappings only t18, t20, t24 and the derived column of t15 were looked at.
- The false positive rate currently comes only from mutation testing; there is no hand-labelled answer set.
- Only tables and hash manifests were checked in this project: conclusive statements in the report body were not
  extracted, and run discovery does not apply to its directory structure. "192 verified" does not mean the research
  conclusions were verified.

### Next steps

1. Build a hand-labelled case set, ideally including another project with result tables, and measure the out-of-sample
   false positive rate first.
2. Phase 2: a bounded investigation agent, starting with what the rules cannot do: check the meaning of column headers
   (whole-column swaps) and decide whether two records are copies or different runs.

## 2026-11-04 (continued) · Case set and baseline evaluation

The previous section concluded that "zero escapes" was an in-sample result. This section measured out of sample, and
the result was far worse than expected.

### What was done

- `researchbridge/evaluate.py`: scores according to the metrics of the transition document; the system is plugged in
  as a function, so the Phase 2 agent is scored by the same code.
- Case set of 420 rows: 113 synthetic (25 scenarios, committed), 242 real held-out, 65 real dev (the latter two are
  not committed).
- The real held-out rows come from three tables of project C that were never used to tune rules, and
  every real label comes from looking directly at the source files: 24 cells of Table I on page 4 of the PDF, 64 cells
  of PDF appendix F (confirmed by position), 128 cells of the blind-review report and the CSV next to it. Manual
  checking found no real differences, so 26 errors were planted with in-memory overlays as negatives.
- **No rule was changed in this stage**, otherwise the baseline would lose its meaning as a comparison.

### Results (details in `docs/researchbridge/EVALUATION.md`)

| | real/dev | real/heldout | synthetic |
|---|---:|---:|---:|
| Status accuracy | 100.0% | **0.0%** | 50.4% |
| False conflicts | 0 | **32** | 0 |
| False positives | 0 / 11 | 0 / 26 | 22 / 39 |

- Of the 216 held-out cells, the tool got not a single one right: 96 insufficient evidence, 32 false conflicts, the
  rest not extracted or the PDF not read. This is direct evidence of overfitting.
- The false conflicts come from exactly the "several records" rule added in the previous stage to stop mutation
  escapes: the score `3` has no decimals, and `seam_ratio = 3.3715` also counts as "equal after rounding", so an
  unrelated field "agreed" in 31 of 32 rows and was taken as another record of the same column.
  **That rule passed a test of 1,098 injected errors and produced 32 false positives on the first new project.**
  Mutation testing can only show that errors are caught, not that nothing is falsely reported.
- 19 of the 22 false positives need an understanding of the text (the header says test set but the numbers come from
  the validation set, a field with the same name is a different quantity, two columns are swapped, the ratings belong
  to another reviewer), which rules genuinely cannot do. That part is a reasonable target for Phase 2.

### Caveats when reading the numbers

- The false positive rate depends on the mix of scenarios: the synthetic negatives are deliberately designed hard
  cases and do not represent a natural rate.
- The real held-out set is one project with three tables, 88 cells of which come from a PDF; the 100% on run matching
  only covers the `eval_*` directory convention.
- The labeller is Claude, not the researcher, and is not independent of the author of the rules, so spot checks by a
  human are needed.

### An alarm on the way

Comparing the file listing of project C before and after the run showed 3 files with changed
modification times, all under `.fieldnotes/`, with unchanged sizes. All 6 Fieldnotes projects were rewritten in the
same second, including projects this session never touched, so this was the local Fieldnotes workbench syncing, not
this tool writing. Excluding that directory, 1,234 files were unchanged. It also exposed a small problem:
`.fieldnotes/` was counted in the input fingerprint, so a sync that changes content would mark a saved report stale.
It should be added to the ignored directories.

### Next steps

1. Fix the parsing and rule defects (integer rounding, ties in integer columns, a leading index column, bold cells,
   percent signs in cells, `±`, round-half-even, `.fieldnotes`) before considering looking for numbers in PDFs, YAML
   and logs. Otherwise the agent's improvement would be mixed with improvements that never needed a model.
2. After the fixes, those three tables of project C are no longer held out (relabel them dev), and
   another real project with result tables is needed as the new held-out set.
3. Then enter Phase 2, starting from the 19 false positives that need an understanding of the text, and compare with
   the fixed baseline.

## 2026-11-04 (continued) · Fixing the deterministic defects (0.3.0)

The baseline of the previous section scored 0% on the real held-out data. This section fixed every defect that does
not need a model. The full list is in `docs/researchbridge/EVALUATION.md`.

### Results

| | 0.2.0 | 0.3.0 (in-sample) |
|---|---:|---:|
| Status accuracy on the 242 former held-out cells | 0.0% | 70.7% |
| False conflicts | 32 | 0 |
| False positives | 22 | 7 |
| Claim extraction recall | 80.2% | 100.0% |
| Unit tests | 52 | 86 |

Once the 242 former held-out cells are fixed they are no longer held-out data, so 70.7% says nothing about
generalisation. By the rules, every case was relabelled dev, and **there is now no held-out set**.

### The three things most worth remembering from the process

1. **The evaluator and real regressions cover each other's blind spots.** Adding text sources raised both the
   synthetic and the held-out scores, but the real project A run went from 0 conflicts to 15 false positives: a
   passage of paper body text mentioning several methods was taken as "another record". The case set did not notice,
   because those tables were not labelled. 84 cells of labels were added afterwards, and free text is now forbidden to
   contradict a structured result. Looking only at scores would have let this regression through.
2. **One test exposed a scenario that passed by coincidence.** `0.72 ± 0.09` was called verified because the second
   seed happened to equal the mean, so the column mapped to that single file and the spread was never checked. The
   synthetic mean scenario had been passing by coincidence in the same way. A score going from 0 to 3/3 does not show
   the implementation is right; the unit test found it.
3. **Fixing a false positive almost let a real problem through.** To block small-integer coincidences, the first
   version excluded all integers from "another record", so a tampered parameter count such as 1314 was no longer
   detected either. Mutation testing caught it, and integers from 100 upwards still count as informative.

### Still unsolved

- 69 cells of a PDF appendix figure-caption block cannot be found: row names and numbers are spread over several
  lines. No misjudgement, only insufficient evidence.
- The 7 false positives of "the ratings come from another reviewer" cannot be handled by deterministic rules.
- Column-name swaps outside the vocabulary are still undetectable.
- Mutation testing has 8 unmarked cases, all in derived columns; the source column of the same row is called
  conflicting (each one confirmed by hand).

### Correcting the previous section's judgement

The previous section said "19 false positives need an understanding of the text, which is a reasonable target for
Phase 2". 12 of them were solved by a very small vocabulary, so that judgement was too optimistic. What the current
case set leaves for the agent is only 7 false positives and the 69-cell caption block. Doing Phase 2 right now would
leave too little room for improvement to make a comparison meaningful.

### Next steps

1. Use an unused real project as the new held-out set: write the labels first, run once, change no rules. Only that
   can show the real level of 0.3.0.
2. Decide where Phase 2 starts from the result. If most errors on the new project are again parsing and rule problems,
   keep fixing rules and do not rush to an agent.

## 2026-11-04 (continued) · Second held-out measurement

After fixing the deterministic defects there was no held-out set left. Permission to read the federated-learning
project was not granted, so it was not opened; instead, tables of project A that the rules had never touched were
used: the supplementary material, three run reports and the v1 paper tables. Labels were written first, then the tool
was run once with the rules frozen.

### Results

Status accuracy 53.1% (392 rows), false positives 0 / 30, false conflicts 2, evidence citation accuracy 48.7%.

On the surface most errors come from one parsing problem: `\begin{tabular}` on the same line as the header, so all
164 cells were not extracted. Among the tables that could be read, 195 of 198 cells were right and all 13 planted
errors were called conflicting.

### The most important finding is not in the statuses

Looking only at statuses it seems fine. Reading the citations one by one reveals two real problems:

1. **Circular reasoning.** 16 cells of the v1 main table were verified against the PDF that the paper itself compiled.
   When the row names and key names did not match and the structured sources could not gather enough votes, the tool
   fell back to the PDF text — exactly the capability added in the previous section. A wrong number would be compiled
   into the PDF and then verify. Planted errors only change the source files in memory, so this problem cannot be
   detected in principle by that method.
2. **Cited a different run.** 34 cells of the `sample-evaluation` report cite the results of a newer run, because 16
   of the 17 rows are identical between the two runs. The status happens to be right and the evidence is wrong.

Both are "right status, wrong evidence". This shows that evaluation cannot look only at statuses, and that a low false
positive rate does not mean the evidence is reliable.

Another 50 cells cite `sample-results.json`, which is a complete copy of the `sample-final` run; this label is too
strict. The labels were not changed; it is recorded here.

### Next steps

Fix circular reasoning, preference for the report's own directory, header parsing on the same line, and key names that
contain the row name. After the fixes this batch of tables is relabelled dev as well, and a genuinely new project is
needed.

## 2026-11-04 (continued) · Fixing the defects found by the second held-out run (0.4.0)

Fixed the four defects listed in the previous section: header parsing on the same line, circular reasoning,
preference for the report's own directory, and key names that contain the row name.

### Results

| Metric on these 392 rows | 0.3.0 (held out) | 0.4.0 (now dev) |
|---|---:|---:|
| Status accuracy | 53.1% | 74.5% |
| Claim extraction recall | 53.8% | 100.0% |
| False conflicts | 2 | 0 |
| Evidence citation accuracy | 48.7% (195 cells) | 100.0% (268 cells) |
| False positives | 0 / 30 | 0 / 30 |

After the fixes this batch of tables is no longer held-out data and every case is relabelled dev. **There is again no
held-out set, and 74.5% says nothing about generalisation.**

The number of correct statuses on the v1 main table dropped from 31 to 16, and that is good news: 16 cells previously
passed only thanks to the paper's own PDF and are now honestly called insufficient evidence (1 further cell turned
into a pass thanks to the key-name fix, so the net change is −15). The statuses got worse and the evidence got real.

### Mutation testing found another real defect

After the fixes, mutation testing produced 24 more escapes, all in the newly readable supplementary-material tables.
`main.csv` has two backbones and the condition of the column is `backbone=stytr2`; `summary.json` puts the backbone in
the path and has no such field. The code applied the condition to it, every entry was filtered out, and the comparison
was silently skipped. In other words, when these two results disagree the tool would not notice. After the fix only
the 8 derived-column escapes remain, and in each of them the source column of the same row is called conflicting
(each one confirmed by hand).

### Unlabelled cells have to be looked at too

The default project A run now includes the supplementary material and has 327 verified cells, most of them
unlabelled. 24 column mappings and column headers were checked one by one and the meanings are all right — RGB SWD
against `editable_rgb_swd`, for example. This is only a spot check of the mappings, not a per-cell labelling.

### Judgement

Three rounds show a pattern: **every held-out measurement finds a kind of problem the tuning set did not expose, and
each time it is more hidden than the last.** The first time it was parse failures, the second time wrong evidence.
Tuning rules further on data already in hand has very little left to give; the next step must use a new project.

### Next steps

1. Use an unused project for a third held-out measurement. A federated-learning project is a candidate and needs the
   user's permission before it can be read.
2. Again write labels first, freeze the rules, run once, and read the citations one by one.
3. Decide from the result whether to enter Phase 2 or keep fixing rules.

## 2026-11-05 · The third held-out attempt did not measure anything

The user agreed to read-only use of the federated-learning project. A snapshot was taken before the run, the files
were unchanged after it, and the rules were frozen at 0.4.0.

### This project cannot be a held-out set

It has only 10 files: a study plan, notes and reading material (PDF, Markdown, TXT, HTML, DOCX), with no JSON, CSV,
logs or any run record. The only numbers in its tables are study priorities (1, 2, 3). Scoring table verification here
would be meaningless, so it was not scored and nothing was written into the case set.

### A rejection test instead, and it turned out to be vacuous

Agreed in advance: no table cell should be called verified, and no conflict should come from result values. Result: 0
claims extracted, 0 findings, 134 statements listed as not extracted. The expectation held, but **it held vacuously**:
the priorities were taken as row numbers, so the tool never met a numeric claim at all. It therefore says nothing about
"will it refuse when there are numeric claims but no results". That is still covered only by the synthetic scenario
`no_results_at_all`.

### Found on the way

- pypdf's font warnings flood the command-line output and push the summary lines out. This is a small CLI defect and
  has not been changed yet.
- A filename-only search 3 levels deep (`metrics*.json`, `results*.json`, `results*.csv`, `summary.json`) found no
  result files outside the projects already used. This is only a rough check and does not prove that no other usable
  project exists.

### Where things stand

0.4.0 still has no out-of-sample measurement; the latest one remains 53.1% from 0.3.0. There may be no suitable unused
project left locally, so the next step needs the user to provide a project, or a public research repository to be
downloaded.

## 2026-11-05 (continued) · Third held-out measurement: project B, 19.1%

The user asked for a different project. After a rough local search, project B was chosen: it has result documents
as well as `candidates/*/result.json`, scoring JSON and saved logs, and it had never been read before. It is 78 GB,
mostly video, which the tool lists but does not read.

### Method

Rules frozen at `5847fb6`. The 340 cells of 9 reports were labelled by hand first, then the tool was run. When a cell
holds several numbers, it counts as verified only if all of them have a basis, as conflicting if one contradicts the
records, and as insufficient evidence if one has no record. Documents and commit messages do not count as run records.

### Results

Status accuracy 19.1%, extraction recall 48.5%, false positives 0/150, false conflicts 0, verified recall 2.6%,
citation accuracy 3/5. Details in EVALUATION.md.

### A mistake of my own

The first scoring wrote the status as `insufficient` while the tool uses `insufficient_evidence`, so 146 cells could
not possibly be right and the first run gave 1.5%. Only that string was changed and the scoring was repeated. Neither
the rules nor the meaning of the labels changed, but it is true that the evaluation ran twice; recorded here.

### What was learned

- **The biggest problem this time is coverage, not misjudgement.** The earlier projects all had paper-style tables:
  one number per cell, a row per field. Engineering documents often write `97/3/2` in a cell, write decimals as
  `.7792`, transpose tables, and keep the evidence in saved command-line logs. The rules cover almost none of that.
- **The false positive rate hides problems.** The two verified numbers happen to be correct, but the citations point
  at another field of a later model. Both rows hold the value 7, so one coincidence was counted as two votes. Looking
  only at the false positive rate, this would be invisible.
- **A silent miss is worse than a miss.** The rows of 75 unextracted cells are not in the "not extracted" list, and
  composite cells were merged into row names. The user would think the whole row had been checked.
- **The labelling itself found a real problem.** Lines 50 and 51 of `S4_UNSEEN_PROBE.md` disagree with the logs, and
  the net score cannot be recomputed from the numbers in the report either. The tool did not find it; adding the lines
  up by hand did. This is the second real difference found by these measurements; the first was B8 in project A.

### Where things stand

The project B batch is still held out. If the rules are changed on the basis of it, it becomes dev and there is no
next unused project locally. The priorities for fixing: values that coincide by chance must not count as several
votes, composite cells and leading-dot decimals must be extracted, and cells that cannot be extracted must be listed
explicitly.

## 2026-11-05 (continued) · Fixing the defects found by the third held-out run (0.5.0)

The user asked to fix the rules first. That change moves project B from held-out to dev, and there is no next
unused project locally either.

### What changed

- **Values that coincide by chance:** one record can no longer support two rows. Count-like fields are checked against
  a small vocabulary as well, so "wrongly split branches" cannot match `abstained`.
- **Extraction:** when a cell holds several numbers, each number becomes its own claim and the column mapping is
  inferred per position inside the cell. `.7792` is accepted. For a row of only numbers, the first number is the row
  name.
- **Silent misses:** every cell that contains a number but was not extracted is now listed cell by cell under "not
  extracted", instead of being merged into the row name. project B's silent misses went from 75 cells to 0.
- **Transposed tables:** the column names are the keys of the result file, and the mapping only counts when every
  column of the row matches. Verify only, never a conflict.
- **Saved logs:** the 32 in `ensemble@hierarchy:32 [(47, 1, 10), …]` counts as a name. The number of numbers in a row
  is part of the position, so rows of different shapes are no longer confused.

### Regressions I caused during development

Each of these was caught by a regression check; the scores alone do not show all of them:

1. Newly extracted small integers plus single-letter abbreviations ("B" matching `batch`) caused 5 false conflicts.
   Changed so that a small integer must hit a row-name word completely.
2. When that fix was too strict, conflict recall on planted errors fell from 80.7% to 54.4%. Columns that rely only
   on small integers got a threshold of two thirds of the rows, which restored it.
3. Transposed tables stole existing column mappings, raising mutation escapes from 8 to 22. Existing column mappings
   now take priority.
4. Mutation testing on project B alone found 21 escapes: after one record was changed, the mapping moved to a
   same-named subset or another field. Changed so that all rows must share the same parent, and a deeper field with
   the same name does not count. Down to 2.
5. I took `85/7/10` for a date, so 17 cells were not extracted. A date is only recognised with a four-digit year.

### Results

Status accuracy: project B 19.1% → 65.6% (223/340), extraction 100%, false positives 0, false conflicts 0,
citations 77/77. The original 783 cells stay at 78.4%, the original unseen tables at 74.0%, synthetic scenarios
91.2% → 95.6%. 113 tests pass. project A mutation escapes are still 8; project B has 2.

**All of these are in-sample scores.** 0.5.0 has no out-of-sample result yet.

### Still unsolved

- 4 real differences are still undetectable by the tool and can only be seen by adding up log lines by hand.
- Log lines whose wording differs from the row name ("A baseline"), and JSON rows addressed by a numeric key, still
  cannot be found.
- Errors on transposed tables are only called insufficient evidence.

### Project notes

A ResearchBridge project record was created to track progress. The tool list of the current session was out of date
and had no `create_project`, so the same command from the configuration was used to start a bridge once on its own,
with the user's approval quoted. The short-lived tasks created earlier were marked complete.

## 2026-11-05 (continued) · Fourth held-out measurement: a public repository, recall 0

There was no unused project locally, so the user asked for a public repository.

### Method

Screening criteria were written first, then 62 candidates were queried through the GitHub API, looking only at
metadata, file lists and the beginning of reports; the tool was not run. The first to pass in list order was
`pytorch-lifestream/ptls-experiments`. The repository name, source and size were told to the user, and only after
confirmation was it cloned and pinned at `b60ec1f`.

527 cells of 5 reports were labelled, with every truth parsed directly from the record files. Before scoring, the main
metrics and decision points were written into `PREREGISTERED.md`, and after the labels were frozen the evaluation ran
once. The rules stayed at `c6e1c38`; nothing was changed this time.

### Results

Verified recall 0/45, conflict recall 0/68, false positives 0/482, false conflicts 0, extraction recall 83.5%. All
444 claims were called insufficient evidence. Status accuracy 77.6%, below the 78.6% of answering "insufficient
evidence" to everything. Details in EVALUATION.md.

### What was learned

- **Stating the main metric in advance was right.** 414 cells of this project have the truth "insufficient evidence",
  so status accuracy looks good and means nothing at all. Had the metric been chosen after the evaluation, I would
  probably have been misled by 77.6%.
- **The biggest gap this time was a single notation.** `$\pm$` was not recognised, so all 81 cells of the most
  valuable `results.md` were not extracted. The project B round fixed all kinds of composite notations and still
  missed someone else's.
- **Chasing notations never ends.** Four held-out rounds, four new format problems. The other main cause this time was
  not a format either: `contrastive` corresponds to `mles_orig5`, which you only know by reading the directories and
  the configuration. The rules already found candidates (308 rows say "there are candidate sources"); what is missing
  is judging which candidate is right. That is exactly what the Phase 2 agent is for.
- **"Everything not extracted is listed", which I wrote in 0.5.0, does not fully hold.** In a table where a whole row
  is numbers, the first cell is taken as the row name and is neither extracted nor listed. 1 of 87 cells was like
  this.
- **The labelling found a real problem again.** In `results.md`, 48 cells take their mean from test and their standard
  deviation from validation, and several Retail rows have very different means. The tool found none of it. These
  differences are only recorded here and were not reported upstream.

### Where things stand

ptls-experiments is still held out. Fixing rules turns it into dev; doing Phase 2 first keeps it as a comparison set
that neither the agent nor the rule baseline has been tuned on. That trade-off is left to the user. Held-out data is
no longer as scarce as before: this screening pass found other public repositories that meet the criteria.

## 2026-11-05 (continued) · Fixing the defects found by the fourth held-out run (0.6.0)

The user chose to fix the rules first, so ptls-experiments counts as dev from now on. Not a single label was changed
(the cases of the old and new files are identical; only the split differs).

### What changed

- **`$\pm$`, `\pm`, `+/-`, `+-`** are all read as `±`.
- **Sections inside a table:** `| **Gender** | **AUROC** |` is no longer a row to check; the rows below belong to that
  dataset and metric, and each section infers its column mapping separately.
- **Printed tables:** aligned text with column names is read as records, where small headings and column names are
  both fields. Contexts such as `Metric` and `split_name` can finally tell test from validation and AUROC from
  accuracy.
- **The second number of `±`:** always compared when the record has `std`. When it does not, the judgement states
  "only the mean was checked".
- **Silent misses:** when a whole row consists of `±` numbers, the first cell is no longer taken as the row name, and
  every cell is listed.

### Problems caught by regressions

After only the first three fixes, ptls immediately produced 48 more conflicts, but also 1 false positive and 3 false
conflicts, all caused by this round's changes and easy to miss without reading the citations and mappings:

- **Numbers were taken for abbreviations.** `0.2` was split into `0` and `2`, and the single-letter abbreviation rule
  let `2` match `25`, so `temperature 0.2` was verified against `temp_0.25`; `0` could even match `0756`. Abbreviations
  are now limited to letters, and a number in a row name must match in full.
- **The mean voted for the lower bound of an interval.** Every row of the printed table has `t_int_l` and `t_int_h`,
  and a few rows that happened to be equal gathered enough votes to map the column to `t_int_l` of
  `res_bt_tuning.txt`. Now, when a record has a mean, its other statistics only answer the columns that name them.
- **My first row parser was too strict.** Some rows have no trailing `t_*` columns, so the whole alpha_battle section
  fell back to positional reading. It was later changed to align from the left when an index name exists.
- **The 4 missing rows in the NER project were a false alarm.** 151 is the result of scanning the parent directory and
  147 the experiment directory. I compared line by line with the old code and the three real projects show no
  difference at all.

### Results (all in-sample)

On ptls: verified 17/45, conflicts 53/68, false positives 0, false conflicts 0, every source correct, status accuracy
91.1%. That 91.1% needs the usual discount: 414 cells were insufficient evidence to begin with.

The older projects are unaffected: project B 65.6%, project A (unseen tables) 74.0%, the original 783 cells 78.4%,
synthetic 95.6%. Mutation testing: project A 8 escapes, project B 2 escapes (conflicts called went from 309 to
304), ptls 135 injections with 0 escapes.

### Still unsolved

- **Row names that are concepts have barely moved.** `contrastive` corresponds to `mles_orig5`, which you only know by
  reading the directories and the configuration. Most of the 28 verified cells still missing are of this kind; that
  is Phase 2 work.
- **When most rows of a section are wrong, no mapping can be made.** Only 2 of 6 rows of Retail table 1 match, so 4
  obvious errors were only called insufficient evidence. The rules cannot tell "the report is wrong" from "the mapping
  is wrong".
- **Two mappings look suspicious but caused no misjudgement.** Two columns of `random_features` mapped to
  `res_bt_tuning.txt`; those rows all ended as insufficient evidence because they were not unique.
- **0.6.0 has no out-of-sample score.** What was fixed is what this repository exposed; a new repository will most
  likely have new notations.

## 2026-11-05 (continued) · Fifth held-out measurement: a public repository, verified 21.5%

After the user's confirmation, `Artur-Mo/VulnerabilityDetectors-Paper` was cloned and pinned at `3a97f00`. The
repositories listed before it have script-generated reports, which fails "prefer human-written", so they were
skipped.

### Method

Rules frozen at `18db56f`. 196 cells of 5 reports were labelled, with the truth read directly from JSON, CSV and gz
files; the summary table of the three seeds was recomputed from the per-seed files and 30 cells showed no difference.
`PREREGISTERED.md` was written before scoring and the evaluation ran once.

### Results

Verified 42/195, citations 42/42 correct, false conflicts 2, extraction 89.3%, no silent misses. 258 errors were
planted: 207 called conflicting, 1 escape (the recorded value is exactly 0.48005, so both 0.4800 and 0.4801 are
reasonable and it is not a real error). This project has no real differences, so conflict recall cannot be measured.
Details in EVALUATION.md.

### What was learned

- **Saying in advance what cannot be measured was useful here.** The project is too well behaved: the false positive
  rate has only 1 negative case and conflict recall cannot be computed at all. Reporting "0 false positives" alone
  would look great and say nothing.
- **The rules really can check, but only in a narrow setting.** The two tables whose row names almost equal the field
  names were 42/42 right; every other table abstained.
- **The gap moved from notation to context.** seed 42 is written in the table title, `@256` in the column header, and
  `Clean-trained` needs an understanding of the meaning. The first two can still be done by rules; the third needs an
  agent.
- **The first false conflicts on a held-out set.** The statistics block at the end of the CSV has
  `Semantics preserved = Yes, 26` and `= No, 4`; the rules picked `No` and declared the report wrong. When row names
  differ only by `Yes`/`No`, no unique record should be selected. This is a real defect in the rules.

### Where things stand

The rules were not changed and this repository is still held out. Whether to keep fixing rules or start Phase 2 is
left to the user.

## 2026-11-06 · Fixing the false conflicts (0.6.1)

The user chose to fix the false conflicts first, so VulnerabilityDetectors-Paper counts as dev from now on. The
labels were not changed.

### Root cause

The two records `= Yes` and `= No` should have tied and produced insufficient evidence. But the same CSV row also
holds `86.70%` and `13.30%`, and percentages were treated as names. The `30` in `13.30%` happens to repeat the file
name `manual_review_30_completed`, so 0.25 points less were subtracted and `No` became the unique top score. A
completely unrelated number decided which record was chosen.

### What changed

- **A percentage is not a name.** That is the root cause.
- **One more look before calling a conflict.** If another record that matches this row equally well, each with a
  different qualifier, holds the reported number, the report cannot be declared wrong; it becomes insufficient
  evidence and a human is asked.
- **`sample_sd`, `sample_std`** were added to the standard-deviation fields.

### The first version of the guard was too wide

The first version only required "matches this row equally well". The real projects did not change and the false
conflicts were gone, so nothing looked wrong in the scores — but mutation testing called 29 fewer conflicts
(project B 15, project A 13, ptls 1), mostly "copied from another row". For example, `uniform` copying the
number of `uniform_delta` would be let through, although `uniform_delta` is plainly a different thing. After
narrowing it so that the two records must each have a qualifier the other lacks, both the conflict counts and the
escape counts were fully restored. **This is mutation testing once again catching a problem the scores could not
see.**

### Results (all in-sample)

VulnerabilityDetectors-Paper: verified 42/195, false conflicts from 2 to 0. The older projects are unaffected:
project B 65.6%, ptls 91.1%, the original 783 cells 78.4%, synthetic 95.6%, and the old and new results of the
three real projects are identical row by row. Mutation escapes: project A 8, project B 2, ptls 0,
VulnerabilityDetectors-Paper 1. 128 tests pass.

### Still unsolved

None of the other gaps exposed by the fifth measurement were touched: conditions in table titles and column headers
(seed 42, `@256`), numbers with prefixes and intervals, tables that need counting or subtraction, and row names whose
meaning has to be understood. 0.6.1 has no out-of-sample score and there is currently no held-out set.

## 2026-11-06 (continued) · Phase 2: bounded investigation, verified offline first (0.7.0)

The user asked to start Phase 2. The transition document requires stating the scope and getting approval before
uploading research data, so this step **called no real model**; only scripted models and offline tests were used.

### Design

The model only proposes correspondences and never draws a conclusion. It reads files and proposes "which key of
which file each row and column of this table corresponds to"; the code reads the values, compares them and decides the
status. Only cells the rules call insufficient evidence are handled, and a conclusion the rules already reached never
changes. Proposals are stored in the report and can be recomputed without calling a model, so the agent's result is
repeatable too.

The old backend's adapter was not used, because it depends on SQLAlchemy and openai while `researchbridge` depends
only on the standard library and pypdf. Its usage ledger, per-minute rate limit and "stop on 429" were carried over.

### Problems caught by offline testing

Two proposers that never touch the network were written and run on two public repositories:

- **Ideal mapping:** correct mappings written by hand after I read the files, to see whether the thresholds reject
  them wrongly and to estimate the upper bound.
- **Attacker:** ignores meaning and only looks for keys whose numbers match and whose row name shares a word; it may
  try many times per table, simulating the worst possible model.

**The first attack report of "0 accepted" was false.** The attack script did not restrict itself to a column, so its
proposals covered every column and were rejected only because the numbers did not match — not thanks to the
thresholds. After the fix, the second version still had only 5 proposals because it missed the printed tables, where
most of the coincidentally equal numbers are. The third version broke through: among the 351 cells of ptls that have
no records, it produced **3 false positives and 25 false conflicts**.

The reason was a weak alias check. `1 random feature and hidden size x2` counted as matching as long as it shared
`hidden` and `size` with a feature name of `res_bt_tuning.txt`, and that file has dozens of hyperparameter
combinations, so numbers could always be found.

Changed to:

- The shared words must single out this row in the table (`M1-home` against `M1_home` is fine; `hidden size` is not,
  because other rows have it too).
- When they cannot, it counts as a weak alias: the row must have several distinct numbers all matching, and must not
  produce a conflict.
- The mapping must cover at least half of the rows, as the rules require.

### Results (offline, all in-sample)

| Proposer | VulnerabilityDetectors-Paper verified | ptls false positives / false conflicts | Wrong citations |
|---|---:|---:|---:|
| Rules only | 42/195 | 0 / 0 | 0 |
| Attacker (before tightening) | | 3 / 25 | |
| Attacker (after tightening) | 93/195 | 0 / 0 | 0 |
| Ideal mapping | 101/195 | not written | 0 |

The attacker reaching 93 on Vuln is not a loophole: the truth there is almost always "verified" and the citations are
all correct. The 101 of the ideal mapping is only the set I wrote, not a real upper bound — for example all three
columns of `Dirty-trained / raw Juliet` are 1.0000, so the numbers cannot distinguish them and that row is handed to
a human.

### What this still cannot show

- **The thresholds were tightened while looking at the attack results.** I wrote the attacker, it only targets a
  single column, and a smarter model may find another way. The real conclusion has to wait for a held-out set.
- **No real model has been called yet.** How many correct mappings a model can actually propose, and how much time
  and quota it costs, are unknown.
- **Cells a model cannot propose for.** Differences, counts, numbers with prefixes and intervals still cannot be
  handled.

## 2026-11-06 to 11-11 · Phase 2: the first real model calls

The user approved sending the content of two public repositories to DeepSeek V4.1 Flash on NVIDIA. No private project
was sent.

### The first connection failed

Both requests failed within 0.2 seconds. A diagnosis without content and without the key showed that this Python
environment has no root certificates (`cafile None`), while curl uses the system certificates and works. Changed to
use `certifi`, which is already in the environment, with certificate verification still on. Two further problems were
found: the error message only said `URLError`, which hides the reason, and the "characters sent" counter was
incremented before sending, so it also counted failures. Both fixed.

### Results

Details in EVALUATION.md. On Vuln the model's first round raised verified from 42 to 86; the second round only
reached 72 because the endpoint returned 500 repeatedly; on ptls neither round improved anything. All four runs had
no misjudgements, no wrong citations and cost 0.

### What was learned

- **The thresholds are useful, but the bottleneck is investigation efficiency.** Among the mappings the model
  proposed, every accepted one was right; the rejected ones had either too few numbers or a malformed template (a
  `{line}` placeholder that does not exist). What really blocks it is time: the free endpoint takes 50 to 115 seconds
  per call, so 30 minutes is only enough for a few tables.
- **Picking tables by size is wasteful.** All 40 requests of ptls's first round went to experiments with no result
  file. Taking turns between reports helped, but sorting by file name put `results.md` last. Which table is worth
  investigating should be signalled by the rules first — for example whether there are candidate sources.
- **One endpoint error should not end the whole run.** Two consecutive 500s currently stop it, which is why the second
  Vuln round only investigated 2 tables. It should skip that table and retry later.
- **A session interruption loses background tasks.** The second Vuln round was cut in half by the session ending, no
  report was written, and the check scripts in the scratchpad were cleared. The check scripts now live in
  `var/researchbridge/scripts/`.

### Not done yet

- No out-of-sample result. A new public repository is needed, and both cloning and uploading need the user's
  confirmation.
- The three investigation-efficiency problems above were not fixed yet. (Fixed on 11-11, see the next section.)

## 2026-11-11 · Phase 2: improving investigation order and error handling

Only the investigation process changed; the decision code was left alone.

### What changed

- **Ordering by rule signals.** First the tables whose report text names a result file (for example
  `modernbert_summary_42_43_44.json` written above the table), then tables with records in the same directory, and
  last tables with no records at all. Reports still take turns within a level.
- **One endpoint error only skips this table.** The table goes to the back of the queue and is retried once; two
  errors in a row end the run; 429 and an exhausted budget still stop immediately. Errors are recorded in the run
  log's `errors`.

Sorting only by the number of cells where "the rules found a candidate source" was tried before, but real tables and
coincidence tables have similar counts and cannot be told apart, so it is now only used to break ties between the
first two criteria.

### Third round results

One round on each of the two repositories, with the same scope and budget. The ordering worked as intended and ptls
no longer wasted requests on `random_features`. But the endpoint was almost twice as slow as last time (median 101
seconds per request, previously 55, with the same input size), so 30 minutes allowed only 17 to 18 requests and each
repository got through 3 tables. Vuln verified 65/195, below the 86 of the first round; ptls still had no improvement.
No misjudgements, no wrong citations, cost 0.

So this round cannot show that efficiency improved. What it shows is that on this free endpoint the time budget is
the real limit, and ordering only decides which few tables get investigated.

### Found on the way

- **Confirmation items were attached to the wrong cells.** A candidate the model proposed for one column used to be
  attached to every column of the same row. Of the 26 confirmations in Vuln's third round, 12 were extras of this
  kind (the `@2048 F1` column of table 5 and others). Fixed, so they attach only to the cells the proposal covers,
  with a test. Recomputing the three rounds from the saved proposals: not a single status changed, and Vuln's
  confirmations went 17 → 15 in round one, 11 → 8 in round two and 26 → 14 in round three.
- **The proposal format cannot express a key decided by "row × column".** In ptls's fixed-round table the file name and
  the record name depend on both the row and the column, and today only one key per row and one per column can be
  given. Supporting it would mean allowing a key per cell, but then the model could pick a number per cell almost
  freely and the thresholds would have to be redesigned. Noted, not changed.

### Not done yet

- No out-of-sample result.
- Time budget and endpoint speed: either relax the time and limit only by request count, or switch to a faster
  endpoint; both need the user's decision.

## 2026-11-11 · Phase 2: request count only (fourth round)

The user chose to relax the time budget. Each run is now limited only by request count (40), with time as a 2-hour
safety ceiling, and a stop by time is recorded separately as `time_limit`.

### Results

Both repositories ran at the same time, each using all 40 requests, taking 73 and 78 minutes. Vuln verified 103/195
(rules only 42, first round 86), ptls still 17/45. Together, verified recall 50.0% (rules 24.6%), status accuracy
80.8%, no misjudgements, no wrong citations, cost 0. One table hit an HTTP 500, was skipped and retried at the end —
the first time the error handling fired in a real run.

So the low score of the previous round really was caused by the time budget: with the same ordering and enough
requests, the result beats the first round.

### Fixed on the way

- **A candidate whose row number is off by one is no longer handed to a human.** The model used the row number as a
  key in a printed table and wrote `baseline` as line 27 (`cpc_embeddings`). The code did not accept it, but it
  treated it as a possible alias and handed it to a human. Now, whenever the record's name is clearly another row of
  the table, or the file holds a row of its own for this row, it counts as a wrong key: not evidence, and not shown to
  a human.
- **Such a proposal needs more evidence.** Skipping a wrong row makes the remaining rows look cleaner, so as soon as
  one row has a wrong key, the other rows need 6 distinct matching numbers to be accepted, as with a weak name. A
  test was added: 3 correct numbers were enough before, and are not enough when a neighbouring row is read wrongly.
- The existing test `test_a_printed_row_is_named_by_its_own_line` expected this case to be handed to a human and now
  expects it to count as a wrong key; this is an intentional behaviour change.

Recomputing the four rounds from the saved proposals changed not a single status; ptls's fourth-round confirmations
went 25 → 20 and Vuln's were unchanged.

### Not done yet

- No out-of-sample result. All four rounds are on the dev set, and the thresholds were set while looking at them.
- ptls's fixed-round table needs a key per cell, and the thresholds have to be redesigned first.

## 2026-11-12 · Sixth held-out measurement (rules and model)

The first out-of-sample measurement of Phase 2 was done on `agafonovartem/beyond-click-sim`. Labels, sampling and
metrics were written and hashed before any tool output, the code was frozen at f23fa44, and the rules and the model
were each run once. The first scoring was stopped by a session interruption and wrote no result, so it was rerun with
the same code.

### Results

A sample of 313 cells; the two runs gave identical decisions cell by cell: verified 5/256 (2.0%), false positives 0,
false conflicts 5. The model used all 40 requests, investigated 8 tables and proposed 4 mappings, all rejected, and
every rejection was right.

### What was found

- **The model cannot write addresses for this repository.** The results are in `aggregate_summary.json`, a list
  distinguished by the `method` field, and the pointers in the index are subscripts; the model can only write the
  method name, so not a single number can be read. The model also guessed the CSV pointer format. This is the same
  class of problem as ptls's "row × column" key: the proposal format is not enough, not that the thresholds are too
  strict.
- **The rules produced false conflicts.** The `none` row of an ablation table has no committed record, yet the rules
  picked the record of another row with the most similar name and reported "the value does not match";
  `traits candidate only` was also picked wrongly. All 20 conflicts in the whole report sit on these 5 rows, all are
  false, and none asked for human confirmation. The clue is obvious: the same record was used by two rows.
- **Two notation problems in the labels.** The sources list only the per-seed files and not the summary file in the
  same directory, so automatic citation checking is 0/5 while manual checking is 5/5 correct; the row name only has
  the first column, so "field extraction accuracy" is only 52.1%. The labels are not changed; it is explained in the
  evaluation document.
- **The rules are slow.** This repository alone takes about 20 minutes.

### Not done yet

- Fix the false conflicts: when a record is already a strong match for another row, it cannot be used to call this
  row conflicting. After that change this repository becomes dev.
- Proposal format: allow "the item of a list whose field equals this value", and document the pointer for CSV rows.
- Rule performance.
- The user's spot check of the labels (`var/researchbridge/heldout6/SPOTCHECK.md`, 20 cells).

## 2026-11-12 · Fixing the false conflicts (0.7.4)

Fixed the 20 false conflicts of the sixth held-out measurement. beyond-click-sim therefore becomes dev: the `split` of
the label file was changed to `dev`, not a single label was touched, and the frozen copy is still in `heldout6/`.

### What changed

Before a cell is called conflicting, look at whether the selected record belongs to another row: the record agrees
with the number another row reports in the same column, every word of this row that appears in the record name also
appears in that other row, and the record fits the other row's name at least as well as this row's. When all three
hold, the cell becomes insufficient evidence and is handed to a human, with the explanation naming the other row. If
the record name carries all the words of this row it is still a conflict; when two rows are written the other way
round, each record has a word the other lacks, so it is still a conflict.

The rules do not start choosing the correct record; they simply stop drawing a wrong conclusion. The correct record
for `traits candidate only` is in the file, and it is now only insufficient evidence too.

### How the regression was done

A script was written that runs the report, the evaluation and the mutation tests of four projects for every labelled
project with the old code (a worktree at f23fa44) and with the new code, and then compares the decisions and the
human-confirmation flags one by one. It stopped two versions that were too wide:

- The first version only compared how well the names fit, which also turned the planted `Uniform` error of
  project C into insufficient evidence. That record really is the `Uniform` row's; it was only that
  `ROI-uniform` happened to report the same number. Added "if the record carries all the words of this row, it is this
  row's".
- When the record name carries a word specific to this row (`longformer` in `mles_longformer`), it cannot be taken by
  another row. Added "every word of this row that appears in the record must also appear in the other row".

Both cases became unit tests, 5 new tests in total, and all 189 tests of the research package pass.

Compared with the old code, the final version: turned 20 conflicts of beyond-click-sim into insufficient evidence; 1
in ptls (see below); 0 changes to the table decisions of the other projects; identical mutation numbers. Two manifest
checks in project B changed, which turned out to be new commits and new downloads in the project itself between
the two runs, unrelated to this change.

### ptls `results.md:21`

This cell went from conflicting to insufficient evidence, which at first looked like the new rule being too wide. On
investigation, the old version matched line 30 of `scenario_age_pred_baselines_unsupervised.txt`, which is the record
of `mles_embeddings`; that file has no `mles_longformer` at all. The real source is in
`scenario_age_pred_custom_unsupervised.txt` (`longformer_hs768_2_4`). The old conclusion was right by coincidence and
the citation had always been wrong. The current result is more honest, at the cost of ptls conflict recall going from
53/68 to 52/68.

### Numbers

real/dev 2,159 cells (including beyond-click-sim): cells called conflicting whose truth is not a conflict 5 → 0,
conflict recall 76.2% → 75.4%, status accuracy 65.7% → 65.8%, false positives still 0, human intervention rate
2.2% → 2.5%. All in-sample.

### Not done yet

- Proposal format: addressing list items by field value, pointers for CSV rows, combined "row × column" keys.
- Rule performance (a profile is running).
- The user's spot check of the labels (`var/researchbridge/heldout6/SPOTCHECK.md`).
- The next out-of-sample measurement needs a new public repository, and cloning needs the user's confirmation.

## 2026-11-13 · The proposal address format (0.7.5)

The sixth held-out measurement showed that the model understood the files but could not write addresses the code can
read. This round only changed the proposal format and called no model.

### What was added

- List items, CSV rows and rows of a printed table can be selected by name: `[method=x]`,
  `[dataset=ml-1m][negative_ratio=1]`, `[block=scores_test][name=x]`. The code resolves this to a position in the index
  and must select exactly one record.
- `{col:column}` takes the text of another cell in the same report row. Table 29 of beyond-click-sim has 4 rows all
  called `ml-1m`, told apart by `m`; the ptls fixed-round table has two rows both called `contrastive`, told apart by
  `epoch`, and `{col:epoch:03}` pads 10 to `010`.
- A key can have several parts (`{row.run}`, `{column.field}`), and the records of each row or column may be in
  different directories.
- `cell_keys`: the key depends on both the row and the column, such as `orig5` and `hs2048` in ptls.
- When `read_json` meets a list of objects, it lists the text fields of each item, so the model can see the names it
  may select.

### Limits of the new format, and the hole the attacker found

The obvious rules were written first: no selecting by value, no selecting by the field to be read, `{col:}` cannot
take the column being verified, one record corresponds to one cell, and two columns cannot read the same number.
While writing tests another one appeared: when a key has several parts and the name is computed from all of them, the
model can stuff a field that takes no part in addressing (`"note": "M1 home"`) to make the name match. Changed so
that only the parts the template uses count.

Then the attacker was written: it picks a record per cell using `cell_keys`. No misjudgements, but 20 wrong citations
and 1 false conflict on Vuln. The reason is the rule "shared words need several numbers all matching", which rests on
one key having to match several numbers of a row; with a key per cell, each key only has to match one number, so that
line of defence fails. Tightened to: a cell key can fill only part of an address, it cannot change the folder, and
every row must have its own name. After the attacker was changed to obey these rules and rerun, wrong citations and
false conflicts were both 0.

### Results (offline, dev set)

- The 9 saved runs were recomputed with the old and the new code; the decisions are identical one by one.
- Hand-written correct proposals raised verified from 5 to 13 on the beyond-click-sim sample, and all 8 new cells
  check out by hand. Table 1 is still rejected (the records cover less than half of the rows); the 8 cells of the
  ptls fixed-round table all map to the right rows but are handed to a human, because nothing in the files says that
  `orig5` is 1024.
- All 210 tests pass (21 new).

### On the side: performance profiling

The rules alone take about 20 minutes on beyond-click-sim (about 4 hours while profiling). The profile shows 97% of
the time in `infer_aggregate_columns` → `label_hits` → `_token_matches`, called 7.5 billion times. The same pairs of
words are compared over and over, so caching should speed it up a lot. That is the next task.

### Not done yet

- Run the new format with a real model once (the scope of what is sent needs the user's confirmation).
- Column names of printed tables usually do not contain `mean`, so such columns always need a human.
- Rule performance.

## 2026-11-13 · Speeding up the rules (0.7.6)

The rules alone took 27 minutes on beyond-click-sim. The profile shows 97% of the time in
`infer_aggregate_columns`: for every cell, among tens of thousands of records, it counts "how many words of this row
are in this record's name", and `_token_matches` was called 7.5 billion times while only a few pairs of words are
actually compared.

Two things were changed and the results are identical:

- Two words "match" in only three ways: they are equal, one is the first letter of the other, or their first five
  letters are equal. So each group of record names only needs one set of first letters and one set of five-letter
  prefixes, after which each word does three set lookups instead of a comparison against every name. A randomised
  test checks that the old and the new algorithm agree on 4,000 word/name pairs.
- The cells of one row group their candidate records in exactly the same way (it depends only on the row's words and
  the report), so it is computed once per row.

| | Before | After |
|---|---:|---:|
| beyond-click-sim, rules only | 1,617 s | 125 s |
| Full case-set evaluation | 3,740 s | 401 s |

Both timings were taken while another regression was running, so the absolute values are too high; the ratio is
trustworthy.

**How "the results are identical" was confirmed:** the old code (a worktree at a77f394) and the new code each ran the
report, the evaluation and the mutation tests of four projects for every labelled project. The reports are identical
field by field (ignoring time fields), the evaluation's 2,272 rows are identical, and the mutation tests are
identical. project B gained new files between the two runs, so the first comparison differed; a snapshot without
the large files was copied and both versions were run on that same snapshot, where the report and the mutation tests
are identical.

The remaining time is still mostly in the same place (about 100 lines each scanning the candidate records) and in
column-mapping inference. Going faster would mean changing the index structure, which is riskier than it is worth, so
it stops here.

## 2026-11-13 · Fifth real-model round: the new address format

The user approved sending beyond-click-sim and ptls to the model, 40 requests each. The code was at ca8e3df, both
repositories ran at the same time and each took about 90 minutes.

- **beyond-click-sim verified 5 → 18 (sample of 256 cells)**, false positives 0, false conflicts 0. In tables 3 and 4
  the model wrote `/[method={row}]/{column}`. All 13 new cells were checked by hand and are right. That is 5 cells
  more than the hand-written correct proposals, because the model also investigated table 4.
- **ptls did not improve.** In the fixed-round table the model got the structure right with `cell_keys` and
  `{col:epoch:03}`, but the first selector used the printed table's own column name (`feature_name`) and the second
  missed the block; section 6 of `results.md` wrote `line ` before the selector. The code rejected all of them as
  designed.
- **The feedback is not enough.** The model only saw "0 numbers match, no records 8" and could not tell whether
  nothing was selected or two records were.

The ledger shows 385 requests, 357 successful, 86 today, cost 0.

### Not done yet

- When address parsing fails, tell the model how many records were selected (without giving values).
- Whether the selector of a printed table should also accept the index name in the header (`feature_name`).
- The next out-of-sample measurement.

## 2026-11-16 · Telling the model why an address failed (0.7.7)

In the fifth round all three ptls proposals had wrong addresses, and the model only saw "0 numbers match, no records
8"; it could not tell whether nothing was selected or two records were, so it could not fix them.

The proposal result now carries `why_missing` (how many cells each kind of problem affects) and up to three examples,
each being the address the model wrote plus the reason:

| Category | Example |
|---|---|
| The file does not exist | `no such readable file` |
| Malformed | a printed table only accepts `name` and `block`; nothing may precede a selector; the CSV has no such column, with its column names listed |
| Nothing selected | which text fields the list has; which row names the printed table has |
| Several records selected | how many were selected and under which headings, with a hint to add `[block=...]` |
| The record cannot be used | a number taken by position in free text, a document generated from the report, the spread next to a mean |

The reasons contain only key names, field names, column names, blocks and row names, never any value: saying which
numbers disagree would guide the model towards fitting the report. One test checks exactly that.

Two small changes besides: an extra `/` at the start of a CSV or printed-table address is no longer an error (it means
the same), and the system prompt now tells the model to fix the address according to `why_missing`.

Recomputing offline with the ptls proposals saved from the fifth round, the model would now see: for the first
fixed-round proposal "a printed table only accepts name and block", for the second "2 rows selected, under
scores_test and scores_valid, add [block=...]", and "`mles_orig5__010` is not in the `mles_hs2048` file, whose row
names are …"; and for section 6 of `results.md` "nothing may precede a selector".

**The decisions are unchanged:** the 11 saved runs (the first four rounds, the sixth held-out measurement and the
fifth round) were recomputed with the old and the new code and the decisions are identical one by one. The tightened
attacker still gives 0 false positives, 0 false conflicts and 0 wrong citations. 218 tests pass.

The feedback makes it easier for the model to find records, but not easier to fit numbers: values never appear in the
feedback and the thresholds did not change. The real effect has to wait for the next real run.

## 2026-11-23 · Sixth real-model round: ptls rerun with reasoned feedback

The user approved rerunning ptls, within 40 requests. It finished on 2026-11-16 (code 4483e18) and was scored today.

- **The decisions did not change:** verified 17/45, conflicts 52/68, false positives 0, false conflicts 0, identical
  field by field to rules only and to the fifth round.
- **The feedback fixed one thing:** in the fixed-round table the model first wrote `feature_name`, saw the reason and
  changed it to `[block=…][name=…]`. The second attempt still had three errors (number of underscores, the per-cell
  name prefix, the valid/test block), and then it stopped at the limit of 6 conversation turns with no third proposal.
- **This table could never score anyway:** written offline with the correct address, all 8 cells find records, but
  the report's `contrastive`, `hidden 1024` and the file's `orig5` have no verifiable link, so the thresholds still
  hand it to a human. This round therefore cannot measure the effect of the feedback.
- **A gap in the hints was found:** a candidate handed to a human does not say whether the value agrees, so a wrong
  block (valid) looks the same as the right one (test).

The ledger shows 428 requests, 397 successful, 43 in this round, cost 0. No code was changed.

### Not done yet

- For candidates handed to a human, state the record's position, the value and whether it agrees (done in 0.7.8, see
  the next section).
- Give one more chance to fix the address when a table's last proposal has just received address reasons and the round
  limit is reached; list the row names closest to the written name first instead of the first 8; give one example per
  file (done in 0.7.8).
- The next out-of-sample measurement (a new repository is needed, and downloading it needs the user's approval).

## 2026-11-23 · Hints for humans state the record; a last-round address error may be fixed once (0.7.8)

The user asked for both gaps exposed by the sixth round to be fixed.

**Candidates handed to a human.** They used to show only the model's address and keys, so a wrong block and a right
block looked the same. Now every cell states the position of the record that was read, the value, whether it agrees
at the report's precision (the spread is compared too when there is a ±), and how many of the cells of this proposal
that are handed to a human agree; when no record was read it says so plainly. It also states that agreeing values do
not prove the correspondence. This content goes only into the report for people and not into the result returned to
the model (a test checks it), and the status does not change.

Checked against the hand-written ptls fixed-round table: the valid block agrees 0/8, the test block 8/8. It also
distinguishes cases in the saved runs: one Vuln table of run4 agrees 2/2 and another 0/6.

**That 0/6 exposed an old problem.** The report writes `10,717 / 1,531 / 3,063` and the record holds exactly 10717,
1531, 3063, yet it showed disagreement: when a cell holds several numbers, extraction took the thousands separator as
a delimiter and split it into 10, 717, 1, 531, 3, 63 (a single `10,717` is fine). 20 claims in Vuln are affected.
(Correction: at the time only the report was looked at and beyond-click-sim was said to be unaffected; across the
whole project there are 8 cells, see the next section.) This is a problem in the extraction rules, not something
introduced now, and it was not changed here; the hint now includes the report number actually compared ("does not
agree with the report's 10 at the report's precision"), so a person can see the split went wrong.

**Feedback in the last round.**

- A proposal made in the last two rounds that is rejected because its address read no record (file does not exist,
  malformed, nothing selected, several selected) gets one extra round to fix the address. At most once per table, still
  inside the 3 proposals and the total request count. Not granted for a numeric mismatch, an accepted proposal or a
  proposal made too early: an extra round would guide the model towards fitting numbers.
- Examples used to be one per category; now one per category first, then per file, at most 4.
- When nothing is selected in a printed table, the row names closest to the written name are listed for the selected
  block instead of the first 8 alphabetically; when the block name is wrong, the available blocks are listed; JSON
  keys are ordered by closeness too.

Recomputing offline with the second proposal of the sixth round, each of the four files gets one example, and the
first is respectively `mles_orig5__010`, `mles_hs2048__010`, `mles_softmax6__010` and `mles_softmax5_3_h2048__010` —
exactly the names that should be written. That it chose the valid block is still not told to it: saying so would mean
comparing values.

**The decisions are unchanged:** the 11 saved runs with proposals (run1–run6 and the sixth held-out run; one more is
a copy of run1 Vuln) were recomputed with the old code (2901417) and the new code, and every finding is identical
field by field except the text of the candidate hints; each proposal's acceptance and counts are identical. The
attack script was removed with the temporary directory and was not rerun; the threshold logic did not change and
neither did the proposal limit. 228 + 42 tests pass. No model was called.

The new feedback has not been verified with a real model, and the fixed-round table cannot verify its effect; a
project whose names do line up is needed.

### Not done yet

- Extraction: when a cell holds several numbers, a thousands separator must not be taken as a delimiter (done in
  0.7.9, see the next section).
- The next out-of-sample measurement (a new repository is needed, and downloading it needs the user's approval).

## 2026-11-24 · Thousands separators (0.7.9)

A comma had three meanings and they could not be told apart:

| Cell | Before | Now |
|---|---|---|
| `10,717 / 1,531 / 3,063` | 10, 717, 1, 531, 3, 63 | 10717, 1531, 3063 |
| `2,902 (wall-time limit)` | 2, 902 | 2902 |
| `2,000 times …` | 2, 0 | not extracted, listed as not checked |
| `0,1,2` (seeds) | 12 | not extracted, listed as not checked |
| `0.91, 0.82`, `.7696, wrong 3` | two numbers | unchanged |

The rule: one to three digits followed by several groups of exactly three digits counts as a thousands separator (the
first digit is not 0, and it must not be joined to other commas and digits before or after). A cell of pure integers
joined by commas (seeds, layer counts) is a setting, not a measurement; it is listed as not checked and not merged
into the row name.

**`0,1,2` was found while writing tests.** The single-digit rule simply removed all commas. 107 seed cells of
beyond-click-sim were read as 12. The first fix split them into three claims 0, 1, 2, which produced 68 extra items
for human confirmation (matched to the `negative_ratio` column), pure noise, so it was changed to list them as not
checked. A second change merged them into the row name again, which the per-cell comparison caught and which was then
fixed.

**Impact (old code against new, all labelled projects):**

- Extraction: beyond-click-sim changed 8 thousands-separator cells and 107 seed cells, Vuln 5 cells, project A 1
  cell; not a single claim changed in the other projects.
- A summary of beyond-click-sim (not among the labelled reports): the old splitting caused **4 false conflicts**
  (34, 42, 46, 52 matched to `movie_id`), which are gone now; 4 failed-row counts of 0 went from insufficient
  evidence to verified (`qwen_failed_rows`); the other 12 numbers map to the right columns, but the same-named rows
  have several records, so they are handed to a human.
- Vuln: rules only verify 2 more cells (test-set row counts 3,063 and 3,390). **The values are right, but the cited
  source is not the most direct one:** it cites `n_paired` of `holm_confirmatory_family.json` (the sample size of the
  paired test) instead of the data manifest. The labels count the whole cell, and the other two numbers are not
  verified, so it does not count in the evaluation.
- The 12 saved runs recomputed: not a single decision changed for the cells they share. One proposal of run2 Vuln
  used to be rejected (the wrongly split numbers did not match) and is now accepted (all 6 numbers match), adding 4
  numbers citing `DATA_SHA256.json`, consistent with the labels, while the other 2 were already verified by the
  rules; the 3 bogus pending confirmations are gone as well.
- Every metric of the labelled evaluation is unchanged (except timings), and the results of Vuln's mutation testing
  with 250 injected errors are unchanged. 233 + 42 tests pass. No model was called and no label was changed.

An ambiguity is kept: a list such as `120,130` where every item is exactly three digits is still read as one number,
consistent with how a single such cell is read.

### Not done yet

- The next out-of-sample measurement (a new repository is needed, and downloading it needs the user's approval).

## 2026-12-04 · Seventh held-out measurement (0.7.9, rules only)

A new repository, `CanYouImag/WebLogin_Anomaly_Detection` (`bf62ac2`, AGPL-3.0, 804 KB), was cloned with the user's
approval. The reasons for choosing it and the alternatives are written in
`var/researchbridge/heldout7/SELECTION.md`: in list order, it is the first candidate that passed the metadata
screening.

The order was: write the preregistration first (code frozen at c5733a9), then list the cells with my own script
(`cells.json`, 59 cells), then write the labels by looking directly at the logs, the CSV and `src/`
(`labels/_build_weblogin.py`), record the hashes of both files, and only then run the rules, once. No model was
called: uploading this repository was not approved.

Results (details in the "seventh held-out measurement" section of the evaluation document):

- Verified 8/31, false positives 0/28, every citation correct.
- Conflict recall 0/7, false conflicts 1.
- Status accuracy 27.1%.

**The false conflict (`Plain MLP`):** when picking records by name, `MLP` also matched `MLP-TwoStage` and `MVT-MLP`,
so 15 records were averaged together. The records of those two models were already used by two other rows of the same
table.

**The baseline has 14 insufficient-evidence cells**, for two reasons:

- Name aliases: `XGBoost`/`XGB`, `Random Forest`/`RF`.
- The leading integer index and the `dataset` column of a pandas summary table were taken as the row name.

**All 7 real conflicts are in the paper's dataset statistics table:**

- The sample and feature counts of UNSW disagree with the logs.
- The minimum class share and the imbalance ratio of CIC take the test-set counts for the whole set.

A small problem was also seen: `\&` in a LaTeX cell was taken as a column separator, so the numbers of the two
`Duration \& Counts` rows landed in column 3.

No rule has been changed yet. Once they are, this repository becomes dev.

## 2026-12-06 · A mean uses only this row's own records (0.7.10)

Fixed the false conflict of the seventh held-out measurement (`Plain MLP`). WebLogin becomes dev and there is
currently no held-out set.

`locate._aggregate_groups` gained `_one_row_name`. When records with different names appear in the same file (digits
are wildcarded by the group-key rule, so `seed42` and `seed123` count as one name), only the name that carries no
words beyond the row name is kept; when there is none or several, the group is discarded. Only names are looked at,
never values.

The first tests used JSON and both the old and the new code passed, which shows the problem was not reproduced: in
JSON the model name is part of the path, so the records are already grouped. After switching to printed logs, the old
code gave the same false report on two tests.

Results:

- WebLogin verified 8 → 13/31, false conflicts 1 → 0, status accuracy 27.1% → 35.6%. The 5 new cells were checked one
  by one and all cite that model's own 5 rows.
- The results of the other 35 labelled projects are unchanged row by row.
- Vuln mutation testing unchanged; WebLogin mutation testing injected 121 errors with 0 escapes.
- 236 + 42 tests pass.

### Not done yet

- Aliases (`XGBoost`/`XGB`, `Random Forest`/`RF`) and the index column of pandas summary tables being taken as the
  row name leave 9 more baseline cells in WebLogin as insufficient evidence.
- The escaped `\&` in LaTeX being taken as a column separator.
- The next out-of-sample measurement needs a new repository, and cloning needs the user's approval first.

## 2026-12-06 · pandas summary tables and model abbreviations (0.7.11)

Two problems left by 0.7.10 were handled, both in `locate.py`:

- `_aligned_row`: a row that starts with pandas's default integer index (one more word than the column names, the
  first word a leading integer, the second word not a number) is read without that row number.
- `tokens`: `ABBREVIATIONS` expands `xgb`, `lgbm`/`lgb`, `rf`, `logreg` into their full words. Only abbreviations are
  expanded, full names are not changed, and `lr` is not included.

Results (WebLogin, dev, in-sample):

- Verified 13 → 25/31, false positives 0, false conflicts 0, all 25 checkable citations correct, status accuracy
  35.6% → 55.9%.
- The other 35 labelled projects are unchanged row by row.
- Vuln mutation testing unchanged; WebLogin injected 196 errors with 0 escapes.
- 239 + 42 tests pass.

### Not done yet

- The paper's dataset statistics table: candidates were found for the sample and feature counts, but the column
  correspondence cannot be inferred and the ratios need computing. None of the 7 real conflicts was found.
- `MVT-Proto` is in another file, and the rules lock onto the file that holds the other rows of the same table.
- The escaped `\&` in LaTeX being taken as a column separator.
- The next out-of-sample measurement needs a new repository, and cloning needs the user's approval first.

## 2026-12-07 · Eighth held-out measurement (0.7.11, rules only)

The new held-out repository is `bharqav/mini-jepa` (`f821b50`, MIT). In the order of `heldout6/screen_results.txt` it
is the first candidate meeting `heldout6/criteria.md`. The user approved before cloning; the code in the repository is
not run.

- Preregistration: `var/researchbridge/heldout8/PREREGISTERED.md`. Only `docs/experiments.md` is checked, 151 cells, no
  sampling. One correction was added before labelling: a continuous quantity printed without decimals counts as
  agreeing when it is equal after rounding; a setting that exists only in the configuration is insufficient evidence.
- Labels: `var/researchbridge/labels/_build_mini_jepa.py`, with the truth taken from the JSON and CSV committed under
  `results/` (means and sample standard deviations of the per-seed CSVs, benchmarks converted from seconds to
  milliseconds). The result is 146 verifiable cells, 5 insufficient evidence, 0 conflicts. The hashes were frozen
  before the tool ran.
- The rules ran once at 688378b, with no model run: sending this repository to a model was not approved.

Results:

- Verified 39/146.
- False positives 0/5, false conflicts 0.
- Citations 39/39 correct, also checked by hand.
- Extraction recall 86.1%; the 21 cells that were not extracted are all listed under "not extracted".
- F106 and F110 selected the records of another row; the rules called them insufficient evidence and asked for human
  confirmation instead of calling a conflict.

The main reasons for what was missed:

1. The row names of set 8 are built from two columns, "task + representation", and the records are stored in two
   levels as well, while column inference recognises only one wildcard level (44 cells).
2. Numbers with units or in scientific notation were not extracted: `12.98 s`, `28.0 ms / 41.0 ms`, `questions/s`,
   `MB`, `2.4e-6` (20 cells).
3. Set 10 writes two numbers per cell, the records of each row are in a different file, and the row names and keys do
   not match either (16 cells).
4. The baseline of the main result sits under another object of the same file.
5. The `,` and `—` of empty cells were merged into the row name.

The rules have not been changed on the basis of this, so mini-jepa is still held out.

## 2026-12-07 · Two-level row names (0.7.12)

The user chose the category missed most often in the eighth held-out measurement: the two-level "task + representation"
row names of set 8. mini-jepa therefore becomes dev, and there is currently no held-out set.

- `claims.py`: when a row has two or more name cells, the first cell is recorded as `block`.
- `locate.infer_column_maps` → `_block_maps`: when inference for the whole column fails, each block is inferred
  separately, and it is adopted only if at least two blocks succeed. The key is `(table, col, block)` and lookups go
  through `column_map` as usual.
- `locate.claim_tokens` adds the whole word with hyphens removed (`hyphen_joined`); in `names_row` a hyphen-joined
  number can be satisfied by the whole word.
- `locate.better_named_elsewhere` / `row_entries`: when another file in the same directory has the same field, matches
  at least one more whole word, and is the only file that can do so, that file is used instead when the value agrees;
  when it disagrees, the cell is insufficient evidence and a human is asked, and the inferred file's records are not
  used either. Only whole words are counted.
- `mutation._alter_source` now alters the record that is actually read.

Two mistakes along the way (plus two more from later versions):

1. The first version treated a single letter as a first letter in the "another file" comparison, so the `b` of `STS-B`
   matched `bidir` and the causal and frozen rows of STS-B were switched to the bidir file and called insufficient
   evidence. Not a wrong decision, but wrong. Fixed by counting whole words only, with a test.
2. The mutation tool altered the record in the inferred file, so for rows that switched to another file it altered the
   wrong place and produced 20 fake escapes.
3. The second version did not restrict the directory and also allowed conflicts. 12 cells of beyond-click-sim (the
   MAE/RMSE of lines 148, 151, 155) moved from the inferred qwen36_27b comparison experiment to a qwen3_8b ablation
   file in another directory and were called conflicting. Now only the same directory is looked at, and it can only
   confirm, never produce a conflict.
4. The third version fell back to the inferred file when the better-named file disagreed, and mutation testing produced
   6 escapes: changing a `bidirectional JEPA` cell to the causal row's number matched the causal record in the
   inferred file exactly. That case is now insufficient evidence with a request for human confirmation.

Results are in the "0.7.12" section of EVALUATION.md.

### Not done yet

- Continuous quantities printed without decimals such as `effective rank` (165 against 165.46) still require exact
  equality.
- Numbers with units or scientific notation (20 cells), set 10 with two numbers per cell and one file per row
  (16 cells), and the baseline of the main result under another object.
- The 7 real conflicts in WebLogin's paper dataset statistics table.
- The next out-of-sample measurement needs a new repository, and cloning needs the user's approval first.

## 2026-12-10 · Numbers with units and "metric | value" tables (0.7.13)

The user asked for fully autonomous, careful progress. This round took the second most-missed category of mini-jepa:
numbers with units (20 cells).

- `claims.py`:
  - `_with_units` / `UNIT_CELL` read numbers with units, possibly several separated by `/`; `unit_scale` fixes the
    initial scale for comparison.
  - `_first_number` recognises scientific notation.
  - `_unit_measurement`: only a decimal or several numbers end the row name; an integer with a unit still counts as a
    name.
  - `_row_parts` names the parts of a cell by the row name (`part_row`).
  - A cell with a single number no longer carries a `[1]` suffix or the `cell`/`part` fields.
- `locate.py`:
  - `infer_keyed_rows` / `_keyed_hits`: vote per file, and each row looks for the field whose key name fits best.
  - `unit_scales` / `key_unit` handle unit conversion (`per_s` computes a rate).
  - `_column_words` uses the header to pick the field, except for `GENERIC_HEADERS`.
  - `scale_options` gained `us`.
- `verify.check_keyed_cell`: the decision. A conflict requires the row name and the header to match in full.
- `mutation`: `_infer_rest` also infers this kind of table, and altering a result file alters the field such cells
  actually read.

A problem found during regression: the first version let row names that are only numbers (seeds 42, 43, 44) take
part, and ignored the header, which produced 6 false conflicts on Vuln (comparing F1 against `detector_seed`). Now
numeric row names do not take part, the header helps pick the field, and a conflict additionally requires the header
to match in full.

The "whole-column swap" of mutation testing used to count cells that have nothing to swap. In the efficiency table, a
row with a single number has no second part, so those cells' values did not change yet were recorded as "still
verified after the swap", adding 32 cells. Now only cells whose value really changed are counted.

Results are in the "0.7.13" section of EVALUATION.md.

### Not done in this round

- Set 10: the row names (`frozen target, unanchored`, `anchored`) do not contain the key `jepa` of the records, and
  which file should be used is only knowable by reading the body text. Such a table suits a model proposal, not
  another word-matching rule.
- The baseline of the main result: the key name concatenates row and column (`majority_choice`), and words such as
  `acc` against `accuracy` and `(frozen)` do not match. At most 3 more cells, which is not worth the risk of new
  name-matching rules.

## 2026-12-10 · Continuous quantities printed as integers (0.7.14)

- `locate._rounds_to`: an integer cell is compared with rounding from 100 upwards, while below 100 it must still be
  exactly equal (the lesson of the score 3 against 3.3715).
- mini-jepa verified 90 → 104/146. Across the whole case set only these 14 cells changed, and mutation escapes are
  unchanged.
- The first full evaluation was run in a copy of the code, where the label directory could not be found, so only the
  synthetic cases were scored; it was rerun in the repository directory.
- Set 10 (row names and file names do not match) and the WebLogin dataset statistics table (it would need transposed
  tables to produce conflicts, which conflicts with the current design) were not done. Patching holes on the dev set
  has less and less to give; the next step should be a new held-out measurement, and cloning needs the user's
  approval.
