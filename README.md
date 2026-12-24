# tokenwise

**English** · [Türkçe](https://github.com/Tugbacevikk/tokenwise/blob/main/README.tr.md)

**A frugal AI coding assistant: sends less context, writes less code.**

Most tools send a model far more of your project than it needs and let it rewrite whole files.
tokenwise sends a map of the project to a cheap model, lets it pick the files, and asks for
only the lines that change. You see the diff and what it cost before anything is written.

It works with Claude, with free local models through [Ollama](https://ollama.com), with
[OpenRouter](https://openrouter.ai) and with any OpenAI-compatible server.

> The web page and the reports of the command line speak English and Turkish. Reports follow the
> computer's language; `language = "en"` or `"tr"` in `tokenwise.toml` fixes it. Write your requests in any language your model understands.

## Install

Python 3.11 or newer:

```bash
pip install "tokenwise-coder[web,impact]"
```

`web` adds the browser page and `impact` adds the parsers for JavaScript, TypeScript, Go and
Java. Both are optional.

## Quick start

With a free local model:

```bash
ollama pull qwen2.5-coder:7b      # about 5 GB; qwen2.5-coder:3b is smaller and faster
cd your-project
tokenwise init --local
tokenwise doctor                  # is the server up and the model downloaded?
tokenwise ask "add a minimum length check to the login password"
```

With an API key, run `tokenwise init` (Claude) or `tokenwise init --openrouter` instead. The key
is stored in the project's `.env`, which `init` adds to `.gitignore`.

Prefer a browser? `tokenwise serve` opens a page at `http://127.0.0.1:8765`. It is reachable
only from your own computer.

| Command | What it does |
| --- | --- |
| `tokenwise ask "..."` | Propose a change, show the diff, write it if you agree |
| `tokenwise ask "..." --dry-run` | Only show the diff |
| `tokenwise undo` | Take back the last applied change |
| `tokenwise report` | What you spent, by model |
| `tokenwise scan` / `findings` | Find problems in the project, most important first |
| `tokenwise fix 12` | Let the model fix finding 12, then check that it is gone |
| `tokenwise risk --base main` | How risky is this branch, and what to check before merging |

## How it saves tokens

1. **Map.** File paths and signatures, without bodies.
2. **Select.** The cheapest model picks files from the map. Files and functions your request
   names are added without asking a model.
3. **Focus.** From large files only the relevant functions are sent. The model can ask for more.
4. **Route.** The size, complexity and reach of the code decide which model starts. If it fails,
   the next stronger one takes over.
5. **Edit.** The model returns changed lines, not files.
6. **Check.** Set `check = "{python} -m pytest -q"` and every proposal is tested in a throwaway
   copy first. Broken syntax and names that are deleted but still used are caught without tests.

Set `budget_usd_week` or `max_usd_per_request` in `tokenwise.toml` to put a ceiling on spending.

## Project health and release risk

`scan` and `risk` never call a model, so they are free and give the same answer every time.

| | Python | JS/TS | Go | Java | PHP |
| --- | :---: | :---: | :---: | :---: | :---: |
| Complex and long functions | ✓ | ✓ | ✓ | ✓ | – |
| Missing tests, reach of a change, callers of a function | ✓ | ✓ | ✓ | ✓ | – |
| Commands run through a shell | ✓ | ✓ | ✓ | ✓ | ✓ |
| Text run as code | ✓ | ✓ | – | – | ✓ |
| Values pasted into SQL | ✓ | ✓ | ✓ | ✓ | ✓ |
| Computed HTML (XSS) | – | ✓ | ✓ | – | ✓ |
| Certificate checks turned off | – | ✓ | ✓ | – | – |
| Unsafe deserialization | ✓ | – | – | ✓ | ✓ |
| Import cycles | ✓ | ✓ | – | – | – |

The security rules look inside one function at a time; SQL is also followed into the
functions it is handed to, in the same file or in files it imports (in PHP the same file only).
They point at places worth reading; they do not replace a security review. The risk score is a hint built from the project's own
structure and history: on 10 open source projects its mean AUC was 0.68, where 0.5 is a coin
toss.

To get the risk report as a comment on every pull request, copy
[`examples/github/tokenwise.yml`](https://github.com/Tugbacevikk/tokenwise/blob/main/examples/github/tokenwise.yml)
into `.github/workflows/`. It needs no API key.

## How well does it work?

Measured on 24 December 2026 with small free models on GitHub's CPU machines, each task three
times per model. A task counts as solved only if its own check passes.

| Model | 23 known tasks, 1.1.0 | 23 known tasks, 1.2.0 | 12 unseen tasks, 1.1.0 | 12 unseen tasks, 1.2.0 |
| --- | ---: | ---: | ---: | ---: |
| qwen2.5-coder:1.5b | 3/69 | 6/69 | 0/36 | 0/36 |
| qwen2.5-coder:3b | 27/69 | 27/69 | 6/36 | 6/36 |
| qwen2.5-coder:7b | 37/69 | 40/69 | 6/36 | 9/36 |
| Ladder: start small, escalate on failure | 36/69 | **42/69** | 9/36 | 9/36 |

- The known tasks come from the author's projects, and tokenwise was corrected after seeing it
  fail on them. The unseen ones are from other people's projects and were fixed in advance; they
  are the fairer test, and there the ladder did not improve.
- With models this small, expect about three of four attempts on unfamiliar code to fail. Read the
  diff.
- The 1.5b model is too small for this. Neither the 7b model alone nor the ladder is clearly
  better than the other.
- Claude and other large models have not been measured yet.

[Task by task, with the limits](https://github.com/Tugbacevikk/tokenwise/blob/main/docs/en/verification.md#5-small-models-on-real-tasks).

With hand-written ideal answers instead of a model, 20 tasks needed 94% fewer input tokens than
sending the whole project. That is an upper bound for the saving, not a typical result.

## Your data

- tokenwise itself collects nothing. Your code goes only to the model you configured; with a
  local model it stays on your computer.
- Costs, cached answers and scan results are kept in the project's `.tokenwise/` folder.

## More

- [Turkish README](https://github.com/Tugbacevikk/tokenwise/blob/main/README.tr.md): every setting, the router, the benchmark, the VS Code extension
- [Hosting it as a GitHub App](https://github.com/Tugbacevikk/tokenwise/blob/main/docs/en/hosting.md) and [its data and privacy](https://github.com/Tugbacevikk/tokenwise/blob/main/docs/en/privacy.md)
- [Measurements](https://github.com/Tugbacevikk/tokenwise/blob/main/docs/en/measurements.md) and [how to check them](https://github.com/Tugbacevikk/tokenwise/blob/main/docs/en/verification.md)
- [Changelog](https://github.com/Tugbacevikk/tokenwise/blob/main/CHANGELOG.md)

**The most useful thing you can give is a [task from your own project](https://github.com/Tugbacevikk/tokenwise/issues/new?template=benchmark_task.yml)**:
it shows how the tool does on code its author has never seen. Wrong warnings are worth a
[report](https://github.com/Tugbacevikk/tokenwise/issues/new?template=false_alarm.yml) too. For code:
`pip install -e ".[dev]"`, then `ruff check .` and `pytest` should pass.

## License

MIT
