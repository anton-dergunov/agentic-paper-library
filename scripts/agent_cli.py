"""The coding agents that answer paperlib's single requests (`add`, `info`, `fill-types`,
`read`): one prompt in, one reply out, through each agent's own command line, so a request
runs on the reader's subscription to that agent (docs/design.md, "The agent behind the commands").

    ask(agent, model, system, prompt, effort, command) -> (reply text, usage)
    status(agent, command) -> (available, why not)

`agent` is one of AGENTS. `model` None leaves the agent's own configured model; `effort` is
Claude Code's scale (low, medium, high, xhigh, max), mapped for the others. `command` is the
command line of the `command` agent. Usage is a dict: `input` (all input tokens), `output`,
`usd` (None when the agent does not say), `cache_write`, `cache_read`, `thinking` (part of
`output`); a value an agent does not report is 0. Failures raise RuntimeError with the
agent's message, which read-papers.py matches for usage limits.

Imported only by paperlib.ask_model, which chooses the agent from the config.
"""

import json
import os
import shlex
import shutil
import subprocess
import tempfile

# agent: its executable (the `command` agent's comes from its command line).
AGENTS = {"claude": "claude", "codex": "codex", "antigravity": "agy", "command": None, "none": None}
# How each agent is installed, for the message when it is missing.
INSTALL = {
    "claude": "Claude Code: https://claude.com/claude-code",
    "codex": "Codex CLI: npm install -g @openai/codex, then `codex login`",
    "antigravity": "Antigravity CLI: https://antigravity.google/docs/getting-started/",
}


def executable(agent, command=None):
    """The program an agent runs, or None (`none`, or `command` without a command line)."""
    if agent == "command":
        return shlex.split(command)[0] if command else None
    return AGENTS.get(agent)


def status(agent, command=None):
    """(True, path of the program) when the agent can take a request; else (False, why not)."""
    if agent not in AGENTS:
        return False, f"unknown agent `{agent}` (one of: {', '.join(AGENTS)})"
    if agent == "none":
        return False, "no coding agent is set (agent: none)"
    program = executable(agent, command)
    if not program:
        return False, "the agent `command` has no command line (agent_command)"
    found = shutil.which(program)
    if not found:
        how = f" ({INSTALL[agent]})" if agent in INSTALL else ""
        return False, f"the agent `{agent}` is not installed: no `{program}` on PATH{how}"
    return True, found


def _usage(input=0, output=0, usd=None, cache_write=0, cache_read=0, thinking=0):
    return {"input": input or 0, "output": output or 0, "usd": usd, "cache_write": cache_write or 0,
            "cache_read": cache_read or 0, "thinking": thinking or 0}


def _run(cmd, stdin=None, env=None):
    """Run an agent's command in an empty folder, so that no project instructions load."""
    with tempfile.TemporaryDirectory() as empty:
        try:
            return subprocess.run(cmd, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                                  capture_output=True, text=True, cwd=empty, env=env)
        except OSError as error:  # E2BIG: a prompt passed as an argument was too long
            raise RuntimeError(f"`{cmd[0]}` could not start: {error}") from None


def _claude(model, system, prompt, effort):
    """`claude -p` with no tools. The environment keeps the user's CLAUDE.md files and
    background requests out of the request: they are about 800 of its 1,400 fixed tokens
    (experiments/prompt-trim). It also keeps the cache to five minutes: `claude -p` writes the
    whole request, the paper too, to the cache, and a one-hour write costs twice the input
    price where a five-minute one costs 1.25 times (docs/design.md)."""
    env = {**os.environ, "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "FORCE_PROMPT_CACHING_5M": "1"}
    done = _run(["claude", "-p", "--tools", "", "--system-prompt", system, "--output-format", "json",
                 "--no-session-persistence"]
                + (["--model", model] if model else []) + (["--effort", effort] if effort else []),
                stdin=prompt, env=env)
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        raise RuntimeError((done.stderr or done.stdout or "no output").strip()[:300])
    if reply.get("is_error") or not reply.get("result"):
        raise RuntimeError(str(reply.get("result") or reply.get("subtype") or "no reply")[:300])
    usage = reply.get("usage", {})
    return reply["result"], _usage(
        input=sum(usage.get(k, 0) or 0 for k in
                  ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        output=usage.get("output_tokens"), usd=reply.get("total_cost_usd"),
        cache_write=usage.get("cache_creation_input_tokens"), cache_read=usage.get("cache_read_input_tokens"),
        thinking=(usage.get("output_tokens_details") or {}).get("thinking_tokens"))


# Codex's reasoning efforts stop at xhigh.
CODEX_EFFORT = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "xhigh"}


def _codex(model, system, prompt, effort):
    """`codex exec`, read-only, in an empty folder, its events as JSON lines. Codex has no
    system-prompt option, so the system prompt opens the prompt."""
    cmd = ["codex", "exec", "--json", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral"]
    cmd += (["-m", model] if model else []) + (
        ["-c", f'model_reasoning_effort="{CODEX_EFFORT[effort]}"'] if effort in CODEX_EFFORT else [])
    done = _run(cmd + ["-"], stdin=f"{system}\n\n{prompt}")
    text, usage, errors = None, {}, []
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        item = event.get("item") or {}
        if kind == "item.completed" and item.get("type") == "agent_message":
            text = item.get("text")
        elif kind == "turn.completed":
            usage = event.get("usage") or {}
        elif kind == "turn.failed":
            errors.append(str((event.get("error") or {}).get("message") or "the turn failed"))
        elif kind == "error":
            errors.append(str(event.get("message") or "error"))
    if errors or not text:
        raise RuntimeError(("; ".join(errors) or done.stderr.strip() or "no reply")[:300])
    return text, _usage(input=usage.get("input_tokens"), output=usage.get("output_tokens"),
                        cache_read=usage.get("cached_input_tokens"),
                        thinking=usage.get("reasoning_output_tokens"))


def _antigravity(model, system, prompt, effort):
    """`agy -p`, sandboxed, in an empty folder. It takes the prompt only as an argument (an
    empty one is refused rather than read from stdin), and has no system-prompt option."""
    cmd = ["agy", "--output-format", "json", "--disable-slash-commands", "--sandbox"]
    cmd += (["--model", model] if model else []) + (["--effort", effort] if effort else [])
    done = _run(cmd + ["-p", f"{system}\n\n{prompt}"])
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        raise RuntimeError((done.stderr or done.stdout or "no output").strip()[:300])
    if reply.get("status") != "SUCCESS" or not reply.get("response"):
        raise RuntimeError(str(reply.get("error") or reply.get("status") or "no reply")[:300])
    usage = reply.get("usage") or {}
    return reply["response"], _usage(input=usage.get("input_tokens"), output=usage.get("output_tokens"),
                                     cache_read=usage.get("cache_read_tokens"),
                                     thinking=usage.get("thinking_tokens"))


def _command(command, system, prompt):
    """Any program that reads a prompt on stdin and prints the reply (`ollama run <model>`,
    `llm -m <model>`). The model is its command line's; no usage is known."""
    done = _run(shlex.split(command), stdin=f"{system}\n\n{prompt}")
    if done.returncode or not done.stdout.strip():
        raise RuntimeError((done.stderr or done.stdout or "no reply").strip()[:300])
    return done.stdout, _usage()


def ask(agent, model, system, prompt, effort=None, command=None):
    """One request to `agent`: the reply's text and its usage. The caller checks status() first."""
    if agent == "claude":
        return _claude(model, system, prompt, effort)
    if agent == "codex":
        return _codex(model, system, prompt, effort)
    if agent == "antigravity":
        return _antigravity(model, system, prompt, effort)
    if agent == "command":
        return _command(command, system, prompt)
    raise RuntimeError(status(agent, command)[1])
