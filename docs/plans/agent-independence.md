# Plan: the library without Claude Code

The aim: the library is usable on a machine without Claude Code. On such a machine there may be another coding agent (Codex, at work) or none, and a local model might do some of the work.

## Done (2026-12-04)

- **Choosing the agent.** `PAPERLIB_AGENT` sets it on one machine, `agent:` in `paper-library.yaml` for a library; the default is `claude`. The choices are `claude`, `codex`, `antigravity`, `command` (any program reading a prompt on stdin, `agent_command`) and `none`. `paperlib agent` shows the choice and whether its program is installed. A missing program is reported, with how to install it, instead of the earlier traceback.
- **Without an agent.**
  - `add --to <topic>` files a paper with an empty summary and type. `add` without `--to` explains and adds nothing.
  - `info` gives the facts, and `fill-types` takes the notes' types.
  - `read` stops with the setup hint, and `check --unfinished-ok` does not count empty summaries and types.
- **Backends** (`scripts/agent_cli.py`):
  - Claude Code: unchanged.
  - Codex (`codex exec --json`): written from its documentation and tested only with a stand-in program, since Codex was not installed.
  - Antigravity (`agy -p --output-format json`): run for real. A dry-run `add` and an `info` of 1711.05101 matched Claude's folder and type. Each request carries about 16,000 input tokens of the agent's own prompt.
  - `command`: tested with a stand-in.
- **Interactive side.**
  - `init` links the skills into `.agents/skills/` (Codex) besides `.claude/skills/`.
  - The `AGENTS.md` template's import is now a sentence: "The library's conventions, which every session follows: @.claude/library-guide.md". An agent that does not expand `@` imports still sees the path.
- Docs: [configuration.md#agents](../configuration.md#agents); the decision in [design.md](../design.md) ("The agent behind the commands").

## Next

### 1. Codex on the work laptop

Not measured yet. Run in a library there, with `PAPERLIB_AGENT=codex` or `agent: codex`:

1. `paperlib agent`: found, and models "(the agent's default)".
2. `paperlib add --dry-run <3 arXiv ids>`: a folder, type and summary each. If it fails, the error is the first 300 characters of Codex's events or stderr. Check the flags in `agent_cli._codex`, which were written from the docs and never run: `--ephemeral`, `--sandbox read-only`, `--skip-git-repo-check`, `-c model_reasoning_effort=...`, and the prompt on stdin as `-`.
3. `paperlib info <id>`, then `paperlib fill-types` on a scope with a few untyped papers.
4. `paperlib read --limit 1 <paper>`: a note with a `## Digest`. This one is long, so it tests Codex's limits and how long a turn takes.
5. In a Codex session opened on the library, check four things:
   - Does it list the skills from `.agents/skills/`?
   - Does `/add-paper <id>` (or "use the add-paper skill") work?
   - Does it read `.claude/library-guide.md` after seeing the line in `AGENTS.md`, or ignore it? If it ignores it, the options are a generated block in `AGENTS.md` between markers, or Codex's `project_doc_fallback_filenames`. Measure the tokens either way.
   - How does it reach PDFs outside the library (its sandbox's writable or readable roots)? Write the answer into configuration.md#agents, which says it is not settled.
6. Record what changed in `tests/test_agents.py`: replace the written Codex events with a recorded run.

### 2. Measure the other agents' models

The models were chosen on Claude alone: [skill-models](../../experiments/skill-models/README.md) for filing, [reading-models](../../experiments/reading-models/README.md) for notes. Rerun both with the Codex models available at work, and with Antigravity's Gemini 4 Hydrogen levels (`agy models`), then set the per-agent defaults in `paperlib.DEFAULT_MODELS` from the results. Until then, each agent uses its own default. Budget: the skill-models run is 60 small requests per model; the reading run is six papers per model.

### 3. Local models (no agent at all)

Two of the three things `add` asks a model could come from models on the laptop, which `meaning` already uses.

- **The folder, from embedding neighbours.** Leave-one-out over a real library: for each paper, vote among the folders of its k nearest papers, using the Qwen3 vectors already cached by `paperlib embed`. Compare the vote with the paper's actual folder. This sends no request and takes minutes. Report top-1 and top-3 accuracy, and accuracy against the margin between the top two folders. Then decide:
  - If top-3 is high, `add` with no agent and no `--to` prints the top three folders and the command to run.
  - If top-1 is high above a margin, it files the paper itself there, saying so.
  - Write it up as `experiments/local-filing/`.
- **The type**, by the neighbours' types or a logistic regression on the vectors, measured against the labels in [paper-type](../../experiments/paper-type/README.md).
- **The summary, from a small local LLM** through the `command` agent: `ollama run qwen3:4b` or `:8b` (ollama is installed here), or MLX. Judge it against the library's Sonnet summaries with a blind judge, as in skill-models. Follow the 16 GB memory rule: one model at a time, run with `nice`. If it is good enough, document `agent: command` with that model as the no-subscription setup.

### 4. Antigravity, interactive side

Where `agy` looks for skills (whether `.agents/skills/` works), how it treats `AGENTS.md` and the guide line, and `paperlib read --limit 1` through it. `agy` keeps every `-p` run as a conversation (there is no option to skip that); `agy conversations clean` removes them. Consider calling that after a long `read` run.

### 5. More agents, when asked for

cursor-agent, opencode, GitHub Copilot CLI: each has a `-p`-style mode. Each would be a small function in `agent_cli.py` plus a recorded reply in `tests/test_agents.py`. Until then, the `command` agent covers any of them that prints a plain reply.
