#!/usr/bin/env python3
"""Read papers and write their notes, one model request per paper.

    ./scripts/read-papers.py <scope or paper.txt> ... [--limit N] [--jobs N] [--model ID]
                             [--focus FILE] [--redo | --flagged] [--appendix]
    ./scripts/read-papers.py --all [--limit N] ...

For every paper named, or under a scope (a folder of the library), that has no digest in
notes/<stem>.md yet, sends the paper's reading view (paperlib read-view: its text layer cut
at the references) to a model through the coding agent's
command line (paperlib.ask_model), at high effort, and writes the reply as the note. It needs
a coding agent (`paperlib agent`). The prompt in
guide/reading-prompt.md, with the focus and the scope's papers, is the system prompt: the
same for every paper of a scope, so the requests after the first read it from the prompt
cache. Each paper is its own request, so nothing read earlier is paid for again, and a run
that is stopped loses only the papers in progress: run it again and it continues. An
existing note's Q&A is kept. The note's `type:` replaces the paper's frontmatter type when
they differ: the whole paper is better evidence than the abstract it was filed from.

    --limit N     read at most N papers in this run (to spend a known budget)
    --jobs N      requests at a time (default 4)
    --model ID    the reading model (default: `reader_model` in paper-library.yaml, else
                  opus for Claude Code; experiments/reading-models compares the candidates)
    --focus FILE  a few lines on what the area's review will ask, put before the paper
    --redo        read again every paper named, whatever its note says
    --flagged     read again the papers named whose note is marked `reread:` (paperlib
                  reading lists them)
    --appendix    give the reader the whole paper, appendices and references included (for
                  papers whose note says the main results are in them); use with --redo
    --all         every review scope (`review_scopes` in paper-library.yaml), in its order,
                  so the areas to review first are read first

Prints a line per paper with its tokens and any change of type, and appends the same to
<cache>/read-papers.jsonl (`type_before`, `type_after`: how often filing's type held).

A request refused for a moment (rate limit, service busy) is retried after a pause. When
the account's usage window is used up, no further requests are sent, the message with its
reset time is printed, and the exit code is 3: the notes written are kept, and the same
command continues, after the reset or on another account.
"""

import json
import re
import sys
import threading
import time
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from pathlib import Path

from paperlib import (
    AGENT, AGENT_HINT, CACHE_DIR, ENGINE_ROOT, LIBRARY_DIR, NOTES_DIR, agent_status, ask_model, model_for,
    note_fields, note_path, paper_files, paper_index, paper_stem, read_paper, reread_reason, text_view, write_paper,
)

SYSTEM = "You read research papers carefully and write precise notes on them."
RELATED_MAX = 150
# Set here, not left to the user's Claude Code setting: medium and low wrote worse notes
# (experiments/reading-effort).
EFFORT = "high"


def note_state(stem):
    """(has a digest, Q&A text) of a paper's note."""
    note = NOTES_DIR / f"{stem}.md"
    if not note.exists():
        return False, ""
    text = note.read_text(encoding="utf-8")
    qa = re.search(r"^## Q&A[ \t]*\n(.*)\Z", text, re.M | re.S)
    return "## Digest" in text, (qa.group(1).strip() if qa else "")


_INDEX = []
_INDEX_LOCK = threading.Lock()


def _index():
    """The library's frontmatter index, built once for the run: papers are read in threads."""
    with _INDEX_LOCK:
        if not _INDEX:
            _INDEX.append(paper_index())
    return _INDEX[0]


def related_list(paper, scope_dir):
    """The papers of the area, one line each, for the note's "Related in library".

    The paper itself is listed too, so that the list, and with it the system prompt, is the
    same for every paper of the area and is read from the prompt cache.
    """
    index = _index()

    def lines(folder):
        return [f"- {paper_stem(o)}: " + " ".join(str(index.get(o, {}).get("summary") or "").split())
                for o in paper_files(folder)]
    found = lines(scope_dir)
    if len(found) > RELATED_MAX:
        # A large area: keep the paper's own folder, which holds its nearest neighbours.
        found = lines(paper.parent)[:RELATED_MAX]
    return "\n".join(found)


class UsageLimit(RuntimeError):
    """The account's usage window is used up: nothing more can be read until it resets."""


# What `claude -p` (and Codex) says when the usage window is used up ("You've hit your session limit ·
# resets 1:10am"), and when a request was refused for a moment (too many at once, the
# service busy). The first stops the run; the second is retried after a pause.
WINDOW_LIMIT = re.compile(r"(session|usage|weekly|daily|monthly) limit|resets? (at )?\d|quota|credit balance", re.I)
TRANSIENT = re.compile(r"rate.?limit|too many requests|\b429\b|overloaded|\b529\b|\b50[234]\b|timed? ?out", re.I)
RETRY_PAUSES = [30, 60, 120]  # seconds before each retry of a transient refusal
stop = threading.Event()  # set at a usage limit: requests not yet sent are not sent


def ask(model, system, prompt):
    """ask_model, with transient refusals retried and a usage limit raised as UsageLimit."""
    for pause in RETRY_PAUSES + [None]:
        if stop.is_set():
            raise UsageLimit("stopped: the usage limit was reached")
        try:
            return ask_model(model, system, prompt, effort=EFFORT)
        except RuntimeError as error:
            if WINDOW_LIMIT.search(str(error)):
                stop.set()
                raise UsageLimit(str(error)) from None
            if pause is None or not TRANSIENT.search(str(error)):
                raise
            time.sleep(pause)


def read_one(paper, scope_dir, model, focus, template, appendix):
    if stop.is_set():
        raise UsageLimit("not started: the usage limit was reached")
    meta, body = read_paper(paper)
    system = (SYSTEM + "\n\n" + template.replace("{{focus}}", focus)
              .replace("{{related}}", related_list(paper, scope_dir)))
    start = time.time()
    view = text_view(meta, body, appendix=appendix)
    try:
        note, usage = ask(model, system, "The paper:\n\n" + view)
    except RuntimeError:
        # A request in flight when the limit was reached fails with an empty or odd message.
        if stop.is_set():
            raise UsageLimit("stopped: the usage limit was reached") from None
        raise
    note = note.strip()
    if note.startswith("```"):
        note = note.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    if "## Digest" not in note or not note.startswith("# "):
        raise RuntimeError("the reply is not a note: " + note[:120].replace("\n", " "))
    if "## Related in library" not in note:
        note += "\n\n## Related in library\n"
    _, qa = note_state(paper_stem(paper))
    note = note.rstrip() + "\n\n## Q&A\n" + (f"\n{qa}\n" if qa else "")
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    note_path(paper).write_text(note, encoding="utf-8")
    meta, body = read_paper(paper)  # read again: the request took a minute
    before, after = meta.get("type"), note_fields(paper).get("type")
    if after and after != before:
        meta["type"] = after
        write_paper(paper, meta, body)
    usage.update(paper=paper_stem(paper), model=model or AGENT, seconds=round(time.time() - start), chars=len(view),
                 type_before=before, type_after=after)
    return usage


def main(argv):
    options = {"--limit": None, "--jobs": "4", "--model": None, "--focus": None}
    flags, targets = set(), []
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg in options:
            if not args:
                sys.exit(__doc__)
            options[arg] = args.pop(0)
        elif arg in ("--redo", "--flagged", "--appendix", "--all"):
            flags.add(arg)
        elif arg.startswith("-"):
            sys.exit(__doc__)
        else:
            targets.append(arg)
    if "--all" in flags:
        from paperlib import review_scopes
        targets += [s for _, scopes in review_scopes() for s in scopes]
    if not targets:
        sys.exit(__doc__)
    available, why = agent_status()
    if not available:
        print(f"read: paperlib read writes notes with a coding agent, and {why}.\nTo read papers, {AGENT_HINT}.",
              file=sys.stderr)
        sys.exit(2)
    model = options["--model"] or model_for("reader")
    focus = ""
    if options["--focus"]:
        focus = ("What the area's review will ask, so that the note captures it:\n\n"
                 + Path(options["--focus"]).read_text(encoding="utf-8").strip() + "\n\n")
    template = (ENGINE_ROOT / "guide" / "reading-prompt.md").read_text(encoding="utf-8")

    papers = []  # (paper, the folder whose papers are offered as related)
    for target in targets:
        path = Path(target)
        if path.is_file():
            papers.append((path.resolve(), path.resolve().parent))
        elif (LIBRARY_DIR / target.strip("/")).is_dir():
            scope_dir = LIBRARY_DIR / target.strip("/")
            papers += [(p.resolve(), scope_dir) for p in paper_files(scope_dir)]
        else:
            sys.exit(f"read: `{target}` is neither a paper nor a folder of the library")
    seen = set()
    papers = [(p, s) for p, s in papers if not (p in seen or seen.add(p))]
    todo, done_before = [], 0
    for paper, scope_dir in papers:
        has_digest, _ = note_state(paper_stem(paper))
        if "--flagged" in flags:
            if has_digest and reread_reason(paper):
                todo.append((paper, scope_dir))
            else:
                done_before += 1
        elif "--redo" in flags or not has_digest:
            todo.append((paper, scope_dir))
        else:
            done_before += 1
    if options["--limit"]:
        todo = todo[:int(options["--limit"])]
    print(f"read: {len(papers)} papers, {done_before} already have a digest, reading {len(todo)} with {model or AGENT}")

    log = CACHE_DIR / "read-papers.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    read = failed = stopped = 0
    totals = {"input": 0, "output": 0}
    limit_message = None
    with ThreadPoolExecutor(max_workers=int(options["--jobs"])) as pool:
        waiting = {pool.submit(read_one, paper, scope_dir, model, focus, template,
                               "--appendix" in flags): paper
                   for paper, scope_dir in todo}
        for future in as_completed(waiting):
            paper = waiting[future]
            try:
                usage = future.result()
            except UsageLimit as error:
                stopped += 1
                if not str(error).startswith(("stopped:", "not started:")):
                    limit_message = str(error)
                    print(f"  LIMIT {paper_stem(paper)}: {error}", flush=True)
                    for other in waiting:
                        other.cancel()
                continue
            except CancelledError:
                stopped += 1
                continue
            except Exception as error:  # one failed paper should not stop the others
                failed += 1
                print(f"  FAILED {paper_stem(paper)}: {error}", flush=True)
                continue
            read += 1
            totals["input"] += usage["input"]
            totals["output"] += usage["output"]
            with log.open("a", encoding="utf-8") as out:
                out.write(json.dumps(usage, ensure_ascii=False) + "\n")
            changed = usage["type_after"] and usage["type_after"] != usage["type_before"]
            print(f"  read {paper_stem(paper)} ({usage['input']} in, {usage['output']} out, "
                  f"{usage['seconds']} s)" + (f"; type {usage['type_before'] or 'none'} → {usage['type_after']}"
                                               if changed else ""), flush=True)
    print(f"read: {read} notes written, {failed} failed, {stopped} not read because of the limit; "
          f"{totals['input']} input and {totals['output']} output tokens")
    if stop.is_set():
        print(f"read: stopped at the usage limit ({limit_message or 'no message'}). The notes written "
              "are kept; the same command continues, after the reset or on another account.")
        sys.exit(3)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
