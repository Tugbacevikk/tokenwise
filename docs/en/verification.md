# Checking the numbers independently

[Türkçe](../verification.md)

So far only the people who develop this project have measured the numbers in the README and in
[measurements.md](measurements.md). This explains how **others** can check them. There are three
separate questions:

| Question | Who answers it | With | Time |
| --- | --- | --- | --- |
| 1. Does the same code give the same numbers? | Anyone, GitHub's machines | `benchmark/reproduce/run.py` | ~5 min, machine |
| 2. Are the findings right? Is the "troubled commit" label behind the AUC right? | At least two people, separately | `benchmark/labeling/` | 2–3 hours each |
| 3. How often does the Agent succeed on tasks its developers have not seen? | A user who writes the tasks | `tokenwise benchmark` | Half a day each |

## 1. Repeating it

```bash
pip install -e ".[impact]" ruff==0.16.9 bandit==1.9.4
python benchmark/reproduce/run.py --check
```

This clones 12 open source repositories at the fixed commits of
[repos.toml](../../benchmark/reproduce/repos.toml), runs `tokenwise scan --tools ruff,bandit` and
`tokenwise calibrate` on each, and compares with
[expected.json](../../benchmark/reproduce/expected.json). It fails when a number of findings
moves by more than 5% or an AUC by more than 0.02. No model is called and no API key is needed.
GitHub runs the same job every month (**Actions → reproduce measurements**), and anyone who forks
the repository can run it.

This shows that the measurement can be **repeated**, not that it is right: the code and the
yardstick are both ours. Parts 2 and 3 test that.

## 2. Labels by people

The published false alarm rate (about 10%) comes from labels an AI put on 47 findings, and the AUC
rests on the assumption that a fix to the same code within 20 commits means trouble. People should
check both.

The sheets are in [`benchmark/labeling/sheets/`](../../benchmark/labeling/sheets) and open in Excel
or Google Sheets: `findings.csv` (78 findings, at most 12 per rule) and `regressions.csv` (30
commits labelled as troubled), each row with links to the code. Send reviewers only the `.csv`
files.

At least two people who read Python or JavaScript and have nothing to do with the project fill in
the `karar` (verdict) column without seeing each other's answers:

- `d`: right. The finding is real, or the fix repairs something this commit broke.
- `y`: wrong. A false alarm, or the fix has nothing to do with this commit.
- `?`: not sure.

For findings the question is only whether the code has the problem that is claimed, not whether it
is worth fixing. For commits, a fix that merely touches the same file is `y`.

```bash
python benchmark/labeling/score.py benchmark/labeling/sheets first/findings.csv second/findings.csv
python benchmark/labeling/score.py benchmark/labeling/sheets first/regressions.csv second/regressions.csv
```

This prints the rate of wrong labels with a 95% interval for each reviewer, the split by rule, and
how far the two agree beyond chance (Cohen's kappa). Below 0.4 they mean different things by
"right": talk about the rows they disagree on first.

## 3. Tasks we have not seen

- **Tasks:** an outside user writes 10–20 tasks from their own project, each with a check that
  fails before the change and passes after the right one.
- **Locking:** the tasks are committed before anything runs, so they cannot be changed to fit the
  result.
- **Running:** they run `tokenwise benchmark <tasks.toml>` once with their own key and share
  `results.md` as it is.
- **Reporting:** failed tasks stay in the report. A task tokenwise was changed for afterwards
  counts as "seen" from then on.

Until someone does this, `benchmark/unseen` and `benchmark/unseen2` stand in for it: tasks on other
people's projects, written by us but committed before any model ran.

## 4. File selection, quality of the checks, large repositories

Measured on 23 December 2026 without a model, on the project's own 20 tasks.

- **Checks:** 63 deliberate mistakes were put into right solutions; the checks catch 59 (94%). The
  other four do not change behaviour. Before nine checks were rewritten it was 72%.
- **File selection:** the names in the request alone find the needed file in 20 of 20 tasks, with
  two files too many. When a request names no file or function, the choice is the model's.
- **Large repository:** Django (3,047 files, about 4.8 million tokens): the project map takes 2.3 s
  the first time and 0.04 s after that.
