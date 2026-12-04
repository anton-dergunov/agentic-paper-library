# Configuration

A library is a folder with `paper-library.yaml` at its root. `paperlib` finds it from the working directory, searching that folder and its parents, or from `$PAPER_LIBRARY`; `paperlib -C <library> <command>` names it for one call, from anywhere. `paperlib init` writes the file with comments; every key is optional. Creating a library is in the [user guide](user-guide.md#2-create-a-library).

| Key | Default | What it sets |
|---|---|---|
| `reader` | your user name | Who reads the library. The skills address notes and questions to them, and the guide names them. |
| `pdf_root` | `pdfs` | Where the original PDFs go, mirroring `library/`. Keep it out of git: a synced folder (Dropbox, Yandex Disk, iCloud) makes the PDFs readable on a tablet. |
| `pdf_link` | none (`init` writes `pdf`) | A symlink in the library to `pdf_root`, made by `paperlib init` and ignored by git. An editor opened on the library then shows both trees, and the indexes link each paper's PDF through it. |
| `overview_dir` | none | A folder for your own note per paper, which the `overview` skill writes, e.g. a folder in an Obsidian vault. Without it, the skill asks where notes should go. |
| `library`, `catalog`, `notes`, `reviews`, `inbox` | `library`, `catalog`, `notes`, `reviews`, `INBOX.txt` | The library's own folders and files, if you want other names. |
| `review_scopes` | the top-level folders | The areas to read and review, in the order to do them: a list of folders, or of groups of them (`- Primary areas: [llm/evaluation, search-and-ranking]`). `paperlib reading` shows each one's progress and cost. |
| `agent` | `claude` | The coding agent that `paperlib add`, `info`, `fill-types` and `read` send their requests to: `claude`, `codex`, `antigravity`, `command` or `none` ([Agents](#agents)). |
| `agent_command` | none | The program the `command` agent runs, e.g. `ollama run qwen3:8b`. |
| `filing_model` | `sonnet` with Claude Code | The model `paperlib add` asks for a paper's folder, type and summary ([measured](../experiments/skill-models/README.md), [type](../experiments/paper-type/README.md)), and `paperlib fill-types` for a type. |
| `info_model` | `sonnet` with Claude Code | The model `paperlib info` asks what a paper proposes and how it relates to the folder's papers. |
| `reader_model` | `opus` with Claude Code | The model `paperlib read` gives each paper to for its note ([measured](../experiments/reading-models/README.md)). |
| `cache` | `~/.cache/papers` | The saved index of the papers' frontmatter, `info`'s answers and the log of `paperlib read`, shared by every library. |
| `chrome` | found on PATH, then the macOS app | Headless Chrome, for web articles. |

Relative paths are taken from the library root, and `~` is expanded. The environment variables `LIBRARY_DIR`, `PDF_ROOT` and `PAPERS_CACHE` override the config, for example on a machine where the PDFs are mounted somewhere else.

## Agents

Four commands send a model one request at a time, through a coding agent's own command line, so the requests run on your subscription to it: `paperlib add` (a paper's folder, type and summary), `info` (what a paper proposes), `fill-types` (a paper's type) and `read` (a paper's note). The agent is chosen by `PAPERLIB_AGENT` on one machine, else by `agent:` in `paper-library.yaml`, else Claude Code. `paperlib agent` shows the one in use, whether it is installed, and its models.

| `agent` | Program | Notes |
|---|---|---|
| `claude` | [Claude Code](https://claude.com/claude-code) (`claude`) | The default, and the one the models were measured with. |
| `codex` | [Codex CLI](https://developers.openai.com/codex/noninteractive) (`codex exec`) | Read-only, in an empty folder. Not yet run on real papers. |
| `antigravity` | [Antigravity CLI](https://antigravity.google/docs/getting-started/) (`agy -p`) | Google's successor to the Gemini CLI. Sandboxed, in an empty folder. `agy models` lists its models. |
| `command` | the program in `agent_command` | Anything that reads a prompt on stdin and prints its reply: a local model with `ollama run <model>`, or `llm -m <model>`. Its quality is not measured. |
| `none` | | No agent: the commands do what they can without one (below). |

The model keys take an agent's own model names. One name is for the agent the config names; to give names for several agents, use a mapping: `filing_model: {claude: sonnet, codex: gpt-5-mini}`. An agent with no model given uses its own configured default. A machine that chooses another agent with `PAPERLIB_AGENT` therefore never sends it Claude's model names.

Without an agent, or when its program is not installed:

| Command | What it does |
|---|---|
| `paperlib add <id> --to <topic>` | Adds the paper to the folder you name, with an empty summary and no type. Without `--to` it adds nothing and says so. |
| `paperlib info` | The facts (arXiv, citations, which library papers name it), as with `--facts`. |
| `paperlib fill-types` | Takes types from the papers' notes, and counts the papers still without one. |
| `paperlib read` | Not available. |
| `paperlib check --unfinished-ok` | Counts papers without a summary or type as unfinished, not as problems. |

Fill in what was left empty with `paperlib set-summary` and `set-type`, or later with an agent: `paperlib fill-types` for the types, and `paperlib pending-summaries` in an agent session for the summaries. Every other command works without an agent.

The skills are linked into `.claude/skills/` for Claude Code and `.agents/skills/` for Codex. `AGENTS.md` imports the guide with `@.claude/library-guide.md`; Claude Code expands it, and another agent reads the path. Only Claude Code is given access to PDFs outside the library (the `pdf_root`, by `.claude/settings.local.json`); how another agent is let read them is not settled yet ([plan](plans/agent-independence.md)).

## What else lives in a library

| File | Who writes it |
|---|---|
| `AGENTS.md` | You: who reads this library, their focus, how they like papers explained, other places on the machine the agent may use. It ends with a line that imports `@.claude/library-guide.md`. |
| `CLAUDE.md` | `@AGENTS.md`, so that Claude Code reads it. |
| `.claude/library-guide.md` | `paperlib build-index`, from the engine's [guide](../guide/library-guide.md) with your paths filled in. Commit it, so an agent without the engine still knows the conventions. |
| `.claude/skills/`, `.agents/skills/` | `paperlib init`: symlinks to the engine's skills, for Claude Code and for Codex, ignored by git. |
| `catalog/reader.yaml` | You, through carrel: the papers you starred to read and the tags you gather papers under, each tag with an optional line on what it is for. `paperlib move`, `rename` and `remove` keep its paths in step; agents only read it. |
| `.vscode/settings.json` | `paperlib init`, once: the PDF viewer's root, and search settings that show the PDFs. |

Run `paperlib init` again after updating the engine, or on a new machine. It only adds what is missing.
