# ResearchBridge

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Version 0.7.14](https://img.shields.io/badge/version-0.7.14-informational.svg)](pyproject.toml)
[![Status: beta](https://img.shields.io/badge/status-beta-yellow.svg)](pyproject.toml)

**Read-only verification of research claims against the run records in a local project directory.**

ResearchBridge reads the reports in a research directory, extracts the concrete claims they make, links each claim to
the run records that are supposed to support it, checks that link with deterministic tools, and writes a Markdown/JSON
report in which **every conclusion points back to a file and a position**.

- **Read-only.** It never writes into the research directory.
- **Deterministic.** The same input always gives the same report; there is no model call unless you ask for one.
- **It abstains instead of guessing.** Evidence that cannot be found is reported as *insufficient evidence*, never as
  a conflict, and a number is only called verified together with the location it was read from.
- **Nothing leaves your machine** unless you explicitly pass `--allow-llm-upload`.

- Development log: [docs/researchbridge/DEVLOG.md](docs/researchbridge/DEVLOG.md)
- Evaluation method, labelling rules and measured results: [docs/researchbridge/EVALUATION.md](docs/researchbridge/EVALUATION.md)

## Table of contents

[Why this exists](#why-this-exists) · [What it looks like](#what-it-looks-like) · [How it works](#how-it-works) ·
[Install](#install) · [Quick start](#quick-start) · [Commands](#commands) · [Output](#output) ·
[Statuses](#statuses) · [What is checked](#what-is-checked) ·
[Generic table verification](#generic-table-verification) ·
[Optional model-assisted investigation](#optional-model-assisted-investigation) ·
[Mutation testing](#mutation-testing) · [Case-set evaluation](#case-set-evaluation) ·
[Known limits](#known-limits) · [Modules](#modules) · [Tests](#tests) ·
[Repository layout](#repository-layout) · [Contributing](#contributing) · [License](#license)

## Why this exists

A research report states numbers: an MAE per method, the best round, how many documents were used, which files were
kept. Checking those against the run directories behind them is slow, and the failure modes are subtle — the same
number appears in three files, a column was copied from another row, a partial evaluation was quoted as final.

Two common approaches both fall short. Doing it by hand does not scale. Handing the report to a language model scales,
but the model writes the verdict, and a verdict without a citation is not checkable.

ResearchBridge takes a third route: **rules read the values, compare them and decide; a model may only propose where
to look.** Every finding carries the file, and the line, JSON pointer, cell or page the evidence came from, so a
reader can check the checker.

## What it looks like

The report under test:

```markdown
| 方法  | MAE    |
|-------|--------|
| alpha | 0.2134 |
| beta  | 0.1786 |   <- one digit was typed wrong
| gamma | 0.3021 |
| delta | 0.2544 |
```

What ResearchBridge writes (excerpt of `report.md`; the tool's output is in Chinese):

```markdown
## 结论概览

| 状态     | 数量 |
|----------|------|
| 存在冲突 | 1    |
| 证据不足 | 0    |
| 尚未检查 | 0    |
| 已验证   | 3    |

## 存在冲突

**F002 · 存在冲突 · table_value** — 主张 C002，report.md:4

- 事实：报告写 "beta"·"MAE" = 0.1786
- 事实：列"MAE"按 3/4 行的数值与行标签一致，推断对应 r.json 中的 /methods/*/mae
- 事实：r.json#/methods/beta/mae = 0.1876（按报告精度 不一致）
- 判断：同一列其他行与该结果字段一致，这一行不一致。
- 建议：核对该行数值或结果文件
- 证据：r.json#/methods/beta/mae sha256 738b8db9a692
```

In words: three rows agree with the result file, so the column mapping is established by the majority; the fourth row
disagrees, so it is reported as a conflict with the exact pointer that was read. The three agreeing rows are listed as
verified, each with its own pointer.

## How it works

```
report (.md / .tex)  →  claims  →  run records  →  evidence  →  findings  →  report.md + report.json
                        (what is   (which run     (file +      (verified /   (every conclusion
                         asserted)  it belongs    position)    conflicting  cites its source)
                                    to)                        / …)
```

A **claim** is a number or a statement the report makes about a run. A **run** is a directory that holds the
artefacts of one training or evaluation (`metrics.json`, `predictions.jsonl`, checkpoints, logs). A **finding** is the
verdict for one claim, and it always carries the location of the evidence it was based on.

## Install

Requires Python 3.11 or newer. The only runtime dependency is `pypdf`, imported lazily and only when a PDF has to be
read; `pytest` comes with the development extra.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

This installs the package and the `researchbridge` console script. Every command below can also be run as
`python -m researchbridge …` from the project root without installing.

## Quick start

```bash
# 1. What is in this directory, and which runs were recognised?
researchbridge scan ./my-research

# 2. Extract the claims, verify them, write the report
researchbridge check ./my-research

# 3. What still needs a person?
researchbridge review ./my-research
```

`scan` prints the inventory:

```
2 个文件：parsed 2
类型：markdown 1，csv 1
0 个运行：
报告候选：report.md
```

`check` prints the verdict counts and where the report went:

```
存在冲突 1，证据不足 0，尚未检查 0，已验证 3；需要确认 0 项
报告：…/var/researchbridge/my-research-188933f8/report.md
数据：…/var/researchbridge/my-research-188933f8/report.json
```

(1 conflicting, 0 insufficient evidence, 0 not checked, 3 verified; 0 items need a decision.) Open `report.md` to read
the findings; `report.json` holds the same result with every tool execution and the full evidence index.

## Commands

| Command | What it does |
|---|---|
| `scan PROJECT` | List the files, their parse status and the runs that were recognised |
| `check PROJECT` | Extract claims, verify them, write the report. By default every `.md` at the project root is checked |
| `review PROJECT` | List the items that need a human decision |
| `decide PROJECT` | Record a decision; it takes effect on the next `check` |
| `verify-report PROJECT` | Check whether a saved report still matches the current files, claims and decisions |

Useful options of `check`:

| Option | Meaning |
|---|---|
| `--report final_summary.md` | Name the reports to check explicitly (default: every `.md` at the project root) |
| `--claims claims.json` | Add claims that are not in the report text |
| `--out DIR` | Write the report somewhere else than the state directory |
| `--agent` | Ask a model to investigate the tables the rules left undecided (nothing is sent without `--allow-llm-upload`) |
| `--agent-replay report.json` | Recompute with stored proposals and no model call, so a result can be repeated |

Recording a decision:

```bash
researchbridge decide PROJECT --claim C012 --run eval_050_epoch_5 --note "the raw run"
researchbridge decide PROJECT --ack F150 --note "known field meaning"
```

## Output

Reports, decisions and the audit log are written to `var/researchbridge/<directory-name>-<hash>/` (override the base
with `RESEARCHBRIDGE_HOME`):

| File | Content |
|---|---|
| `report.md` | The human-readable report |
| `report.json` | Every tool execution, the evidence index and the full machine-readable result |
| `decisions.json` | The decisions recorded with `decide` |
| `runs.jsonl` | The run audit log |

## Statuses

| Status | Meaning |
|---|---|
| Verified | An unambiguous matching run record was found and a deterministic check passed |
| Conflicting | Two locatable sources give incompatible records for the same thing |
| Insufficient evidence | The claim may be right, but material is missing, the run attribution is ambiguous, or the evaluation is incomplete |
| Not checked | The material exists but no check was run (for example a statement no rule can turn into a claim) |

"Verified" is not "reproduced". Evidence that cannot be found is recorded as insufficient evidence, never as a
conflict.

**Language.** This documentation is in English, but the tool itself is not translated: the generated reports, the
command-line help and the status labels it prints are in Chinese — `已验证` (Verified), `存在冲突` (Conflicting),
`证据不足` (Insufficient evidence), `尚未检查` (Not checked) — and the claim patterns are written for Chinese reports.

## What is checked

- **Metric values** — the reported value against the run's `metrics.json` (compared at the precision the report
  prints), independently recomputed from the per-item TP/FP/FN in `predictions.jsonl`.
- **Evaluation completeness** — a run with only `metrics.partial.json` is not accepted as a final result.
- **Best round** — re-selected among all candidate rounds using the recorded selection rule; insufficient evidence
  when not every candidate was evaluated.
- **Counts** — TP/FP/FN, JSON failure counts, number of training documents, dev size, number of evaluations that
  passed verification, seed.
- **Retention and location of files** — predictions, error details, verification files, checkpoints (a directory
  existing is distinguished from weights existing), code, logs.
- **Excluded configurations** and **test set not evaluated** (these only describe records inside this directory).
- **Project level** — summary files (such as `best_models.json`) compared item by item against the raw runs,
  checkpoint steps matched to rounds, comparability of the configurations of the runs being compared, ambiguous
  field meanings, parse failures.
- **Selected weights** — `weight_sha256` in `selection_info.json`-style records compared against the hash of the
  actual weight file, and linked to the training checkpoint and the evaluation result.
- **Hash manifests** — JSON manifests and `sha256sum` text manifests; manifests with a date or release in the name
  are treated as snapshots.
- **Multiple packages** — scanning can start from a parent directory; relative paths in a report are resolved
  against the report's own folder. Claims are not extracted from instruction files such as AGENTS/CLAUDE/CODEX/TASK.
- **Generic tables** (Markdown and LaTeX `tabular`) — see the next section.

## Generic table verification

Every numeric cell of a report table becomes a claim (row label × column header) and is located in the aggregated
result files (JSON/CSV; per-sample files named by hash and files over 5 MB are skipped).

| Rule | Content |
|---|---|
| Row-label gate | A location with the same number but a different row label is not evidence; it is only recorded as "possibly a coincidence" |
| Column mapping | Decided by **more than half of the rows** (at least 2) pointing at the same file and path template; one row cannot prove itself, and the value 0 does not vote |
| Ties | Different files tie as mutual corroboration; inside one file a field with exactly one value per row wins (`selected_epoch` over `history/*/epoch`); a remaining tie means no mapping |
| Conditions | When a row has several records (one per budget, for example), the condition (`budget=0.5`) is inferred from the majority of rows and written into the facts |
| Units | A `%` or millisecond column is tried in both storage forms, and the rows decide |
| Metric \| value tables | A table whose rows are different fields (`Model load \| 12.98 s`): when at least three rows find a different field in the same file whose key name matches the row name *and* whose number matches, each row uses the field in that file whose key name fits best. Row names that are only numbers do not take part; a conflict requires the key name to match the whole row name and the header |
| Numbers with units | `12.98 s`, `131.1 ms`, `35.7 questions/s`, `1,348.9 MB` are compared after unit conversion; times and sizes are never compared with each other. An integer with a unit (`16GB`) is part of the row name |
| Derived columns | When a column header contains the name of a row of the same table and the value equals "source column − that row", it is recomputed at the result file's own precision |
| Several records | When another location agrees on every other row and differs only on this one, it is recorded as a conflict and a human is asked; files alone cannot tell a copy from a different run. Small integers and free text cannot be used for this |
| Integers | Integers below 100 must be exactly equal (a score `3` is not 3.37); from 100 upwards they are compared with rounding, so `165` matches a continuous quantity printed as an integer such as 165.46, while counts are stored exactly anyway |
| Means | When a cell writes `±` or the column header says "mean", the mean is recomputed from the several records and the spread is checked; a single run that happens to be equal is not a source |
| File names | A row name may live in a file or directory name (`logs/alpha.log`, `raw/beta/metrics.json`) |
| Free text | YAML, logs, TXT, notebook output and PDF text are mapped by key name or by position in the line. Only used when there is no structured result, and held to a stricter standard; see `docs/researchbridge/EVALUATION.md` |
| Printed tables | Aligned tables with column names in TXT, logs and notebook output are read as records: the small headings above (`Metric: "auroc"`, `split_name scores_test`) and the column names (`mean`, `std`) are both fields. The number after `±` is compared with `std` of the same record |
| Sections inside a table | A bold row without numbers such as `\| **Gender** \| **AUROC** \|` is a section; the rows below belong to that dataset and metric, and each section infers its column mapping separately |
| Other statistics of the same record | When a record holds a mean, `t_pm`, `t_int_l`, `std` and the like only answer the columns whose header names them |
| Numbers in row names | Must match in full: `0.2` is not `temp_0.25`, and `2` is not a short form of `25`. A leading index (`1 animal`) does not count |
| Records that match equally well | Before calling a conflict: if another record that matches this row equally well, each with a different qualifier (`= Yes` and `= No`), holds the reported number, the status becomes insufficient evidence and a human is asked. A record that merely has an extra qualifier (`uniform` and `uniform_delta`) does not count; copying its number is still a conflict |
| Document sources | A LaTeX report does not accept PDF and TXT (they may have been generated from the report, which would be circular); other reports do not accept a document with the same name or a document inside a build directory; a verification that comes from a document is marked "not a run record" |
| Own directory | When the report sits in a subdirectory, records in the same directory are preferred, and differences in other runs are not contradictions |
| Column header meaning | A small vocabulary checks split names and common metric names, and only judges when both sides hit and differ; words outside the vocabulary produce no conclusion |
| The record itself | A record whose status says failed is not a final result; stored precision, recall and F1 are recomputed from the TP/FP/FN of the same record |

## Optional model-assisted investigation

```bash
researchbridge check PROJECT --agent
```

Without the confirmation flag the command only lists what would be sent and exits; nothing is sent. After
confirmation add `--allow-llm-upload`. The model reads the `NVIDIA_*` settings from `.env` (see `.env.example`), and
usage is recorded in `var/researchbridge/llm_ledger.jsonl`.

The model only proposes correspondences (which file, which path, which key each row and column maps to); it never
draws a conclusion. The code reads the values, compares them and decides the status:

| Rule | Content |
|---|---|
| Scope | Only cells the rules call insufficient evidence are handled; a conclusion the rules already reached is never changed |
| Accepting a proposal | At least 3 distinct numbers must match (small integers do not count), covering at least half of the rows, with a match ratio of at least 80%, and both the name and the meaning must fit |
| Row names | The shared words must single out this row in the table. When they do not, the row must have several numbers all matching, and must not produce a conflict |
| No shared words | A citation that really exists in the file is required, otherwise the cell goes to a human and the status does not change |
| Conflicts | A conflict found through a model proposal is always sent to a human |
| Sources | In-line positions are not accepted; the rule that a document cannot prove itself applies here too |
| Readable files | Only files inside the project can be read, and files that look like credentials (`.env`, `api_key`, …) cannot be read; search looks at names only, never at numbers |
| Budget | 6 rounds and 3 proposals per table; when a proposal in the last two rounds is rejected because its address read no record, one extra round is given to fix the address (at most once per table, still inside the 3 proposals and the total request count; not granted for a numeric mismatch). 12 tables and 40 requests per run. Time is only a 2-hour safety ceiling: when the endpoint is slow, fewer tables are investigated rather than stopping early. Any failure keeps the rules' result |
| Order | Tables whose report text names a result file go first, then tables with records in the same directory, and tables with no records at all go last. Reports take turns within a level; when a table yields no proposal, the remaining tables of the same report move to the back. A repeated read no longer returns content, and when rounds run low the model is told to submit or stop |
| Errors | One endpoint error only skips this table and is retried once later; two errors in a row, a 429 or an exhausted budget end the run, and the results already obtained are kept |
| Human confirmation | A candidate the code cannot confirm is attached only to the cells the proposal covers, stating the record position that was read, the number, whether it agrees with the report, and how many cells of the whole proposal agree. These notes are for people only and are not sent to the model; agreement does not change the status |
| Addresses | List items, CSV rows and rows of a printed table can be selected by name (`/runs/[method=x]/mae`, `[dataset=ml-1m][negative_ratio={col:m}]/f1`, `[block=scores_test][name=x]/mean`), and must select exactly one record. `{col:column}` takes the text of another cell in the same report row and is used to tell same-named rows apart; it cannot take the column being verified, it cannot be a number with a decimal point, and records cannot be selected by value or by the field to be read. One record corresponds to one cell |
| When an address is wrong | The model is told how many cells each kind of problem affects, with examples (one per kind, then per file, at most 4): the file does not exist, the address is malformed, nothing was selected (with the closest names, or the fields and blocks in the file), several records were selected (with the differing blocks). Only what is wrong with the address is said, never a number |
| Keys | A key may be several named parts (`{row.run}`, `{row.method}`); only the parts the template uses count as names. When a key depends on both the row and the column, `cell_keys` (`{cell}`) is used: it can fill only part of an address, it cannot change the folder, every row must have its own name, and a name shared with another row goes to a human |
| Wrong keys | When the record's name is clearly another row of the table, or the file holds another record of this row, the key counts as wrong: it is not evidence and is not shown to a human; the rest of the proposal needs 6 distinct matching numbers to be accepted |
| Connection | Certificates are always verified; when `certifi` is present its root certificates are used |

Proposals are saved in `report.json`. `--agent-replay report.json` recomputes with the same code and no model call,
so the result is repeatable.

## Mutation testing

```bash
python -m researchbridge.mutation PROJECT --json out.json
```

Errors are injected in memory into cells that were verified (last-digit change, +10%, copying another row, digit
transposition, a whole faked column, a tampered result file), and the number of cells still called verified is
counted (the escapes). The research directory is never written to.

This only measures sensitivity on projects the rules were tuned on; it says nothing about generalisation, which is
what the case-set evaluation is for.

## Case-set evaluation

```bash
python -m researchbridge.evaluate                            # the synthetic case set
python -m researchbridge.evaluate --labels DIR --out DIR     # plus your own labelled projects
```

Scores the system against hand-labelled cases. Method, labelling rules and results are in
`docs/researchbridge/EVALUATION.md`. The labels of real projects stay outside the repository; without `--labels` the
command runs the synthetic set that ships with the package.

Status accuracy on held-out data, by version:

| Version | Result | Note |
|---|---|---|
| 0.2.0 | 0% | |
| 0.3.0 | 53.1% | unused tables of the same project |
| 0.4.0 | 19.1% | a project never touched before; false positives 0/150, but 2 of the 5 verified cells cited the wrong source |
| 0.5.0 | 65.6% | fixed what that run found; same tables, so this is an in-sample score |
| 0.6.0 | verified recall 17/45, conflict recall 53/68, false positives 0 | same tables, in-sample |
| 0.6.1 | — | fixed the 2 false conflicts reported below |
| 0.7.14 | verified 90 → 104/146 | in-sample; integers from 100 upwards are compared with rounding |

Out-of-sample runs on public repositories:

- **0.5.0** on the next public repository: false positives 0/482, but verified recall 0/45 and conflict recall 0/68 —
  the tool was essentially only abstaining.
- **0.6.0** on another public repository: verified recall 42/195 with every citation correct, but 2 false conflicts;
  that project has no real differences, so conflict recall could not be measured.
- **0.7.3** (rules + model) on a sixth public repository: verified recall 5/256, false positives 0, the model brought
  no improvement (all 4 mappings were rejected for malformed addresses), and the rules produced 5 false conflicts.
- **0.7.9** on a seventh public repository, rules only: verified recall 8/31, false positives 0, every citation
  correct; but conflict recall 0/7 and 1 false conflict (the name `MLP` also matched records of two other models).
- **0.7.11** on an eighth public repository, rules only: verified recall 39/146, false positives 0/5, no false
  conflicts, every citation correct; that project has no real conflicts. What was missed were mainly two-level row
  names (task + representation), numbers with units, and two numbers in one cell.

In-sample follow-ups on the tables that produced those findings (a repository that revealed a defect becomes dev
once it is fixed):

- **0.7.4** fixed the 5 false conflicts; cells called conflicting whose truth is not a conflict went from 5 to 0.
- **0.7.5** extended the proposal address format; hand-written correct proposals raised verified from 5 to 13 on the
  same tables and adversarial tests caused no misjudgement. These are offline, in-sample results and have not been
  run with a real model.
- **0.7.6** only made it faster, with every field of the result unchanged: the largest repository went from 27
  minutes to about 2 minutes. Running the new format with a real model (dev set): on a beyond-click-sim sample
  verified went from 5 to 18 and all 13 new cells checked out by hand with no misjudgement; on ptls there was no
  improvement — the model got the structure right but the address details wrong.
- **0.7.10** fixed the false conflict above: when one file holds records for several names, only the name that adds
  no words beyond the row name is used. Verified 8 → 13 and false conflicts 1 → 0; the other 35 labelled projects
  were unchanged row by row.
- **0.7.11** learned to read pandas-printed summary tables (the leading integer is a row number, not a name) and
  added a few common model abbreviations (XGB, LGBM, RF, LogReg). Verified 13 → 25/31; other projects unchanged.
- **0.7.12** fixed two-level row names: a column may map to different fields in different blocks, `SST-2` matches
  the key `sst2`, and when the same field of another file in the same directory fits this row's name better and the
  number agrees, that file is used instead (it can only confirm, never produce a conflict). Verified 39 → 69/146,
  false positives and false conflicts still 0.
- **0.7.13** learned to read numbers with units (`12.98 s`, `28.0 ms / 41.0 ms`, where `ms` is converted against a
  `_s` field) and "metric | value" tables: each row looks for the field whose key name fits best in the same file,
  and a conflict requires the key name to match the whole row name and the header. Verified 69 → 90/146, false
  positives and false conflicts still 0.
- **0.7.14** compares integers from 100 upwards with rounding (`165` against 165.46) while integers below 100 must
  still be exactly equal. Verified 90 → 104/146.

## Known limits

- The correspondence between columns is inferred from the numbers. For columns outside the vocabulary (a "style
  gain", say), swapping two whole columns moves the mapping with the values and is not reported.
- The numeric check does not judge whether the object the report talks about is the right one (which reviewer a
  rating belongs to, for example). Those judgements are left to the optional model-assisted investigation.
- Recall on a project the rules were never tuned on is low by design: the tool abstains (insufficient evidence)
  rather than guessing, and every number it does verify carries a citation that was checked.
- Transposed tables (models as columns, metrics as rows) are only verified: a mismatch is reported as insufficient
  evidence, not as a conflict.
- It checks the records inside the directory. Not finding evidence does not mean a result is wrong, and it cannot
  rule out that another record exists elsewhere.
- It never retrains or re-runs an evaluation; "recomputed" always means recomputed from saved per-item counts.

## Modules

`ingest.py` reading and hashing · `resolve.py` run discovery and identity · `claims.py` claim extraction ·
`locate.py` numeric index and column mapping · `verify.py` deterministic checks · `agent.py` model investigation and
proposal checking · `retrieval.py` keyword retrieval · `llm.py` model client and usage ledger · `mutation.py` mutation
testing · `evaluate.py` and `evals/` case-set evaluation · `report.py` report and read-back verification · `cli.py`
command line · `model.py` data objects.

## Tests

258 unit tests, all passing. Synthetic data; the numbers are made up and say nothing about real experiments.

```bash
.venv/bin/python -m pytest -q
```

## Repository layout

```
researchbridge/            the package
  tests/                   unit tests (synthetic data)
  evals/                   labelled synthetic case sets
docs/researchbridge/       DEVLOG.md, EVALUATION.md
pyproject.toml             package metadata and dependencies
.env.example               optional model endpoint settings
```

## Contributing

Issues and pull requests are welcome. A few things that keep the project honest:

- **Rules decide, models propose.** A change must not let a model write a verdict, and every finding must keep the
  location of its evidence.
- **Abstain rather than guess.** New evidence sources should end in *insufficient evidence* when they cannot be
  pinned down, not in a weaker conflict.
- **Determinism.** The same input must give the same report, and a model-assisted run must stay replayable with
  `--agent-replay`.
- **Run the tests** (`.venv/bin/python -m pytest -q`) and, for a rule change, the mutation run and the case-set
  evaluation before opening a pull request.
- Documentation is English; the tool's own output stays Chinese.

## License

MIT. See [LICENSE](LICENSE).
