# Scan and risk score on real repositories

[Türkçe, with every table](../measurements.md) · To repeat all of it with one command, see
[verification.md](verification.md).

Measured on 17 November 2026. RepoDoctor (the scan) and ReleaseGuard (the risk score) ran on ten
open source repositories: requests, flask, click, httpx, rich, fastapi, typer, attrs, express and
axios.

- The number of findings fell from 1,537 to 394 after the causes of noise were found and fixed.
- About 10% of the remaining findings that were read are false alarms; more among security rules.
- The risk score has an average AUC of 0.68 (0.71 on twelve repositories after the additions
  below). An AUC of 0.5 is a coin toss, 1 is perfect.
- The default weights of the score were not changed: weights learned from the other repositories
  gave only +0.004 on the one left out.

## What the noise was

| Cause | Fix | Effect |
| --- | --- | --- |
| Documentation and example code counted as product code | `docs`, `examples`, `scripts`, `tools`, `benchmarks` and config files are support code: no test, style or cycle rules, but security rules still apply | "No tests" warnings: 407 → 2, together with the next one |
| Tests that go through the package itself (`import httpx`) were not seen | A file counts as tested when a test imports it directly, through a package entry, or with one module in between | |
| Modules without behaviour, such as generated tables | No "no tests" or "large file" warning for files without a function or class | "Large file": 134 → 54 |
| Bandit's low-severity rules (`assert`, `import subprocess`) | Only medium and higher severity and confidence | Bandit: about 430 → 7 |
| Ruff rules the project had not chosen | Without a Ruff configuration only rules that show real errors run | Ruff: 117 → 12 |
| False import cycles (`import json` bound to `flask/json/`) | Standard library names bind only to a top-level module; imports inside functions and under `TYPE_CHECKING` do not count | Cycles: 13 → 4 |

## The 394 findings that remain

47 of them were read with the code open, **by an AI (Claude), not by a person**. That is why
[verification.md](verification.md) asks people to check them.

| Rule | Findings | Read | Right | False alarm |
| --- | ---: | ---: | ---: | ---: |
| `high-complexity` | 179 | 6 | 6 | 0 |
| `long-function` | 128 | 4 | 4 | 0 |
| `large-file` | 54 | 4 | 4 | 0 |
| `ruff:*` | 12 | 12 | 10 | 2 |
| `bandit:*` and `shell-command` | 8 | 8 | 5 | 3 |
| `todo-density` | 7 | 7 | 7 | 0 |
| `import-cycle` | 4 | 4 | 4 | 0 |
| `missing-tests` | 2 | 2 | 2 | 0 |
| **Total** | **394** | **47** | **42** | **5** |

Rules that count something (complexity, length, size) gave no false alarm. False alarms gather in
the security rules, which match patterns; their findings are places to read, and block nothing.

## The risk score

The last 200 suitable commits of each repository were scored like pull requests. A commit counts
as "troubled" when a bug fix touched the same code within the next 20 commits.

| Repository | Troubled / 200 | AUC of the score |
| --- | ---: | ---: |
| requests | 52 | 0.77 |
| flask | 41 | 0.75 |
| fastapi | 33 | 0.74 |
| click | 82 | 0.72 |
| httpx | 41 | 0.71 |
| axios | 100 | 0.69 |
| express | 43 | 0.67 |
| attrs | 45 | 0.63 |
| typer | 18 | 0.59 |
| rich | 77 | 0.53 |
| **Average** | | **0.68** |

- **The "missing tests" signal predicts nothing (0.49).**
- The "criticality" signal is reversed in FastAPI (0.28): files that many others import are
  changed more carefully there.
- On rich and typer the score is hardly better than a coin toss.

Later, complexity was added for JavaScript and TypeScript, imports by package name were resolved,
and two repositories joined: zod (0.81) and got (0.89). axios went from 0.69 to 0.66. In got 166 of
200 commits count as troubled, so its AUC should be read with care.

A project can fit the weights to its own history with `tokenwise calibrate --save`.
