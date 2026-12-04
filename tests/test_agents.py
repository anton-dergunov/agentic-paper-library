#!/usr/bin/env python3
"""The coding agents behind `add`, `info`, `fill-types` and `read`, and those commands
without one.

    paperlib test   (or: uv run python tests/test_agents.py)

Each agent is a stand-in program on a PATH of its own, which records its arguments and stdin
and prints a reply. The Claude Code and Antigravity replies were recorded from real runs
(trimmed); the Codex one follows Codex's documented `exec --json` events, as Codex was not
installed where this was written. No request leaves the machine.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "scripts"))
os.environ.setdefault("PAPER_LIBRARY", tempfile.mkdtemp())  # paperlib reads a library when it loads

import agent_cli  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail and not ok else ""))


CLAUDE_REPLY = json.dumps({
    "type": "result", "subtype": "success", "is_error": False, "result": '{"word": "pong"}',
    "total_cost_usd": 0.00034080000000000004,
    "usage": {"input_tokens": 2, "cache_creation_input_tokens": 1042, "cache_read_input_tokens": 0,
              "output_tokens": 11, "output_tokens_details": {"thinking_tokens": 0}}})
AGY_REPLY = json.dumps({
    "conversation_id": "038699c0-3cb9-46a6-908f-6904ab70d078", "status": "SUCCESS",
    "response": '{"word": "pong"}\n', "duration_seconds": 2.878083, "num_turns": 1,
    "usage": {"input_tokens": 15932, "output_tokens": 34, "thinking_tokens": 27, "cache_read_tokens": 0,
              "total_tokens": 15966}})
AGY_ERROR = json.dumps({
    "conversation_id": "", "status": "ERROR", "response": "",
    "error": 'Error: empty prompt. Usage: agy --print "your prompt here"', "duration_seconds": 0.000163875,
    "num_turns": 0, "usage": {"input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0,
                              "cache_read_tokens": 0, "total_tokens": 0}, "finished_reason": "error"})
CODEX_REPLY = "\n".join(json.dumps(event) for event in [
    {"type": "thread.started", "thread_id": "0199a213-81c0-7800-8aa1-bbab2a035a53"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "item_0", "type": "reasoning", "text": "**Answering**"}},
    {"type": "item.completed", "item": {"id": "item_1", "type": "agent_message", "text": '{"word": "pong"}'}},
    {"type": "turn.completed", "usage": {"input_tokens": 24763, "cached_input_tokens": 24448, "output_tokens": 122}}])
CODEX_LIMIT = "\n".join(json.dumps(event) for event in [
    {"type": "thread.started", "thread_id": "0199a213-81c0-7800-8aa1-bbab2a035a53"},
    {"type": "turn.started"},
    {"type": "error", "message": "You've hit your usage limit. Try again at 3:05 PM."},
    {"type": "turn.failed", "error": {"message": "You've hit your usage limit. Try again at 3:05 PM."}}])

# The stand-in: records what it was given, prints $FAKE_REPLY, exits with $FAKE_EXIT.
FAKE = f"""#!{sys.executable}
import json, os, sys
stdin = "" if sys.stdin.isatty() else sys.stdin.read()
with open(os.environ["FAKE_LOG"], "w") as out:
    json.dump({{"argv": sys.argv, "stdin": stdin, "cwd": os.getcwd()}}, out)
sys.stdout.write(open(os.environ["FAKE_REPLY"]).read())
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


def stand_in(folder, reply, code=0):
    """Make the stand-ins answer `reply`; returns a function giving what the last one was sent."""
    (folder / "reply").write_text(reply)
    os.environ.update(FAKE_REPLY=str(folder / "reply"), FAKE_LOG=str(folder / "log"), FAKE_EXIT=str(code))
    return lambda: json.loads((folder / "log").read_text())


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    for name in ("claude", "codex", "agy", "local-model"):
        (bin_dir / name).write_text(FAKE)
        (bin_dir / name).chmod(0o755)
    saved_path = os.environ["PATH"]
    os.environ["PATH"] = str(bin_dir)

    for agent in ("claude", "codex", "antigravity"):
        ok, found = agent_cli.status(agent)
        check(f"{agent}: found on PATH", ok and found.startswith(str(bin_dir)), found)
    check("none: not available", agent_cli.status("none")[0] is False)
    check("unknown agent: named", "unknown agent `gpt`" in agent_cli.status("gpt")[1])
    check("command without a command line", agent_cli.status("command")[0] is False)
    check("command: its program", agent_cli.status("command", "local-model --flag")[0])

    sent = stand_in(tmp, CLAUDE_REPLY)
    text, usage = agent_cli.ask("claude", "sonnet", "SYSTEM", "PROMPT", effort="high")
    last = sent()
    check("claude: the reply", text == '{"word": "pong"}', text)
    check("claude: usage", usage["input"] == 1044 and usage["output"] == 11 and usage["cache_write"] == 1042
          and usage["usd"] == 0.00034080000000000004, usage)
    check("claude: model, effort, no tools, system prompt", all(
        pair in list(zip(last["argv"], last["argv"][1:]))
        for pair in [("--model", "sonnet"), ("--effort", "high"), ("--tools", ""), ("--system-prompt", "SYSTEM")]),
        last["argv"])
    check("claude: prompt on stdin, in an empty folder", last["stdin"] == "PROMPT" and last["cwd"] != os.getcwd(), last)

    sent = stand_in(tmp, CODEX_REPLY)
    text, usage = agent_cli.ask("codex", None, "SYSTEM", "PROMPT", effort="max")
    last = sent()
    check("codex: the agent's message", text == '{"word": "pong"}', text)
    check("codex: usage", (usage["input"], usage["output"], usage["cache_read"], usage["usd"])
          == (24763, 122, 24448, None), usage)
    check("codex: exec, read-only, JSON events, stdin", last["argv"][1:3] == ["exec", "--json"]
          and "read-only" in last["argv"] and last["argv"][-1] == "-", last["argv"])
    check("codex: no model given, max effort as xhigh", "-m" not in last["argv"]
          and 'model_reasoning_effort="xhigh"' in last["argv"], last["argv"])
    check("codex: system prompt before the prompt", last["stdin"] == "SYSTEM\n\nPROMPT", last["stdin"])
    stand_in(tmp, CODEX_LIMIT, code=1)
    try:
        agent_cli.ask("codex", "gpt-5", "S", "P")
        check("codex: a usage limit raises", False)
    except RuntimeError as error:
        import importlib.util
        spec = importlib.util.spec_from_file_location("rp", ENGINE / "scripts" / "read-papers.py")
        rp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rp)
        check("codex: a usage limit stops `read`", bool(rp.WINDOW_LIMIT.search(str(error))), str(error))

    sent = stand_in(tmp, AGY_REPLY)
    text, usage = agent_cli.ask("antigravity", "gemini-4-hydrogen-high", "SYSTEM", "PROMPT", effort="high")
    last = sent()
    check("antigravity: the response", text.strip() == '{"word": "pong"}', text)
    check("antigravity: usage", (usage["input"], usage["output"], usage["thinking"]) == (15932, 34, 27), usage)
    check("antigravity: the prompt as -p's value", last["argv"][-2:] == ["-p", "SYSTEM\n\nPROMPT"], last["argv"])
    check("antigravity: model and effort", "gemini-4-hydrogen-high" in last["argv"] and "high" in last["argv"]
          and "--sandbox" in last["argv"], last["argv"])
    stand_in(tmp, AGY_ERROR, code=1)
    try:
        agent_cli.ask("antigravity", None, "S", "P")
        check("antigravity: an error raises", False)
    except RuntimeError as error:
        check("antigravity: an error raises with its message", "empty prompt" in str(error), str(error))

    sent = stand_in(tmp, "plain reply\n")
    text, usage = agent_cli.ask("command", "ignored", "SYSTEM", "PROMPT", command="local-model --temp 0")
    last = sent()
    check("command: stdout, stdin, its own arguments", text == "plain reply\n" and last["stdin"] == "SYSTEM\n\nPROMPT"
          and last["argv"][1:] == ["--temp", "0"], last)
    stand_in(tmp, "", code=1)
    try:
        agent_cli.ask("command", None, "S", "P", command="local-model")
        check("command: a failure raises", False)
    except RuntimeError:
        check("command: a failure raises", True)

    # The choice of agent and models, in a library of its own: paperlib reads it when it loads.
    library = tmp / "library"
    (library / "catalog").mkdir(parents=True)
    (library / "catalog" / "topics.yaml").write_text("ml: machine learning\n")
    (library / "library" / "ml").mkdir(parents=True)
    (library / "library" / "ml" / "A Paper.txt").write_text("---\ntitle: A Paper\nsummary: ''\n---\n[page 1]\nText.\n")

    def in_library(config, code, **env):
        (library / "paper-library.yaml").write_text(config)
        run_env = {k: v for k, v in os.environ.items() if k != "PAPERLIB_AGENT"}
        run_env.update(PAPER_LIBRARY=str(library), PAPERS_CACHE=str(tmp / "cache"),
                       PYTHONPATH=str(ENGINE / "scripts"), **env)
        return subprocess.run([sys.executable, "-c", "import paperlib as p\n" + code], env=run_env,
                              capture_output=True, text=True, cwd=library)

    models = "print(p.AGENT, p.model_for('filing'), p.model_for('reader'))"
    result = in_library("", models)
    check("default: claude, sonnet files, opus reads", result.stdout.split() == ["claude", "sonnet", "opus"],
          result.stdout + result.stderr)
    result = in_library("agent: codex\nfiling_model: gpt-5-mini\n", models)
    check("config: codex with its model, its own default to read",
          result.stdout.split() == ["codex", "gpt-5-mini", "None"], result.stdout + result.stderr)
    result = in_library("filing_model: haiku\n", models, PAPERLIB_AGENT="codex")
    check("PAPERLIB_AGENT wins, and Claude's model names stay Claude's",
          result.stdout.split() == ["codex", "None", "None"], result.stdout + result.stderr)
    result = in_library("filing_model: {claude: haiku, codex: gpt-5-mini}\n", models, PAPERLIB_AGENT="codex")
    check("models by agent", result.stdout.split() == ["codex", "gpt-5-mini", "None"], result.stdout + result.stderr)
    result = in_library("agent: none\n", "try:\n    p.ask_model('m', 's', 'p')\n"
                        "except p.NoAgent as e:\n    print('NoAgent', e)")
    check("none: ask_model raises NoAgent with the way out", result.stdout.startswith("NoAgent")
          and "PAPERLIB_AGENT" in result.stdout, result.stdout + result.stderr)
    os.environ["PATH"] = str(tmp)  # no agent installed
    result = in_library("agent: codex\n", "print(p.agent_status())")
    check("a missing program: named, with how to install it", "no `codex` on PATH" in result.stdout
          and "npm install" in result.stdout, result.stdout + result.stderr)
    os.environ["PATH"] = saved_path

    def command(script, *args, config="agent: none\n"):
        (library / "paper-library.yaml").write_text(config)
        env = dict(os.environ, PAPER_LIBRARY=str(library), PAPERS_CACHE=str(tmp / "cache"))
        env.pop("PAPERLIB_AGENT", None)
        return subprocess.run([sys.executable, str(ENGINE / "scripts" / script), *args], env=env,
                              capture_output=True, text=True)

    result = command("add-paper.py", "2305.18290")
    check("add without an agent or --to: says how, adds nothing", result.returncode == 1
          and "--to <topic>" in result.stderr and "Traceback" not in result.stderr, result.stderr)
    result = command("add-paper.py", "--title", "direct preference optimization")
    check("add --title without an agent or --to: says how, before asking arXiv", result.returncode == 1
          and "--to <topic>" in result.stderr and "not an arXiv id" not in result.stderr, result.stderr)
    result = command("add-paper.py", "2305.18290", "--to", "nlp")
    check("add --to an undeclared folder: refused", result.returncode == 1
          and "not a folder declared" in result.stderr, result.stderr)
    result = command("read-papers.py", "ml")
    check("read without an agent: exit 2, says how", result.returncode == 2
          and "PAPERLIB_AGENT" in result.stderr and "Traceback" not in result.stderr, result.stderr)
    result = command("fill-types.py")
    check("fill-types without an agent: counts the rest, exit 0", result.returncode == 0
          and "1 papers left without a type" in result.stdout, result.stdout + result.stderr)
    result = command("paperlib.py", "agent")
    check("paperlib agent: none, and how to set one", result.returncode == 1
          and "agent:  none" in result.stdout and "--to <folder>" in result.stdout, result.stdout)

sys.exit(1 if failures else 0)
