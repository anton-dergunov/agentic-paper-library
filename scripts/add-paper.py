#!/usr/bin/env python3
"""Add arXiv papers without an agent session: a model picks the folder and writes the summary.

    ./scripts/add-paper.py <arxiv-id-or-url> [...] [--title "title words"] [--to <topic>] [--model ID] [--dry-run]

For each paper: arXiv's metadata, then one model request (through the coding agent's command
line, paperlib.ask_model) with the topic tree, the title and the abstract, which answers with
a folder, the paper's type and a one-line summary; then add-arxiv-paper.sh into that folder,
and the type and summary are set. `paperlib read` replaces the type if the whole paper says
otherwise. The indexes are rebuilt and the library checked once at the end.

    --title WORDS a paper named by words from its title (repeatable, and with ids too): arXiv's
                  titles are searched (paperlib.arxiv_title_search), and the paper is added when
                  the words clearly name one: the only match, or the only one whose whole title
                  is the words. Otherwise the closest titles are listed, best first, and none
                  is added; add the right one by its id, or give more of its title's words
    --to TOPIC    file the papers in this declared folder, whatever the model would choose.
                  With no coding agent (`paperlib agent`), it is required, and the papers
                  are added with no summary and no type, to be set later
    --model ID    the filing model (default: `filing_model` in paper-library.yaml, else
                  sonnet for Claude Code; experiments/skill-models compares the candidates)
    --dry-run     print the folder, the reason, the type and the summary, and add nothing

A paper already in the library, or skipped earlier (catalog/skipped.yaml), is not added. No
folder is ever created: when the model finds none that fits, the paper is left out and
reported, for the add-paper skill, where the reader decides on a new folder. Exit code 1
means at least one paper was not added, or the library check failed.
"""

import re
import subprocess
import sys
import time
from urllib.parse import quote

from paperlib import (
    AGENT_HINT, ARXIV_API, FILING_EFFORT, LIBRARY_DIR, SCRIPTS_DIR, agent_status, arxiv_reply, arxiv_title_search,
    ask_model, fetch, filing_choice, filing_prompts, library_arxiv_ids, load_topics, model_for, norm_title,
    read_paper, skipped_index, title_match, write_paper,
)

ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5})(v\d+)?")


def main(argv):
    sys.stdout.reconfigure(line_buffering=True)  # keep our lines in order with the scripts' own
    options = {"--model": None, "--to": None}
    dry_run = "--dry-run" in argv
    args = [a for a in argv if a != "--dry-run"]
    raw, titles = [], []
    while args:
        arg = args.pop(0)
        if arg in options and args:
            options[arg] = args.pop(0)
        elif arg == "--title" and args:
            titles.append(args.pop(0))
        elif ARXIV_ID.search(arg):
            raw.append(arg)
        else:
            sys.exit(f"error: not an arXiv id or URL: {arg}\n\n{__doc__}")
    if not raw and not titles:
        sys.exit(__doc__)
    model = options["--model"] or model_for("filing")
    topics = load_topics()
    given = options["--to"] and options["--to"].strip("/")
    if given and given not in topics:
        sys.exit(f"error: `{given}` is not a folder declared in catalog/topics.yaml; "
                 "add it there first, or name one that is")
    available, why = agent_status()
    if not available and not given:
        sys.exit(f"add: {why}, so no model can choose the folder and write the summary.\n"
                 "Name the folder, and the papers are added with no summary or type:\n"
                 "  paperlib add <arxiv-id> ... --to <topic>   (catalog/topics.yaml lists the topics)\n"
                 f"Or {AGENT_HINT}.")
    # The id with its version, if one was given, is what add-arxiv-paper.sh fetches.
    wanted = {ARXIV_ID.search(r).group(1): ARXIV_ID.search(r).group(0) for r in raw}
    in_library = library_arxiv_ids()
    skipped_by_id, skipped_by_title = skipped_index()
    added, left = 0, 0

    for n, title in enumerate(titles):
        if n:
            time.sleep(3)  # the export API asks for a pause between requests
        ranked = arxiv_title_search(title)
        if not ranked:
            print(f'"{title}": ' + ("error: arXiv export API gave no usable response" if ranked is None
                                    else "no paper on arXiv has these words in its title"))
            left += 1
            continue
        match = title_match(title, ranked)
        if match:
            print(f'"{title}": found {match}')
            wanted.setdefault(match, match)
            continue
        print(f'"{title}": several papers match; not added. The closest titles (add one by its id, or give '
              "more of the title's words):")
        for arxiv_id, entry in ranked[:10]:
            skip = skipped_by_id.get(arxiv_id) or skipped_by_title.get(norm_title(entry["title"]))
            mark = " [in library]" if arxiv_id in in_library else " [skipped earlier]" if skip else ""
            print(f"  {arxiv_id} | {entry['published']} | {entry['title']}{mark}")
        left += 1
    if not wanted:
        print(f"add: 0 added, {left} not added")
        sys.exit(1)
    if titles:
        time.sleep(3)

    data = fetch(f"{ARXIV_API}?id_list={quote(','.join(wanted))}&max_results={len(wanted)}", attempts=5)
    entries = arxiv_reply(data)
    if entries is None:
        sys.exit("error: arXiv export API gave no usable response")

    system, the_paper = filing_prompts(topics)

    for arxiv_id, with_version in wanted.items():
        entry = entries.get(arxiv_id)
        if not entry:
            print(f"{arxiv_id}: not found on arXiv")
            left += 1
            continue
        print(f"{arxiv_id}: {entry['title']}")
        if arxiv_id in in_library:
            print(f"  already in library: {in_library[arxiv_id].relative_to(LIBRARY_DIR)}")
            continue
        skip = skipped_by_id.get(arxiv_id) or skipped_by_title.get(norm_title(entry["title"]))
        if skip:
            print(f"  skipped earlier ({skip.get('date', '')}): {skip['reason']}\n"
                  "  not added; remove it from catalog/skipped.yaml to add it")
            left += 1
            continue
        folder, reason, kind, summary = given, "given with --to", None, ""
        if available:
            try:
                reply, _ = ask_model(model, system, the_paper.format(
                    title=entry["title"], abstract=entry["abstract"]), effort=FILING_EFFORT)
                chosen, reason, kind, summary = filing_choice(reply, topics)
            except RuntimeError as error:
                print(f"  not added: {error}")
                left += 1
                continue
            if given and chosen != given:
                reason = f"given with --to; the model chose {chosen or 'none'}: {reason}"
            folder = given or chosen
        if not folder:
            print(f"  not added: no declared folder fits ({reason})\n"
                  "  use the add-paper skill, which proposes a new folder")
            left += 1
            continue
        print(f"  folder:  {folder} ({reason})\n  type:    {kind or '(none)'}\n  summary: {summary or '(none)'}")
        if dry_run:
            continue
        code = subprocess.run([str(SCRIPTS_DIR / "add-arxiv-paper.sh"), with_version, folder]).returncode
        path = library_arxiv_ids().get(arxiv_id)
        if code or not path:
            print("  not added: the add command failed")
            left += 1
            continue
        meta, body = read_paper(path)
        if summary or kind:
            meta["summary"] = summary
            if kind:
                meta["type"] = kind
            write_paper(path, meta, body)
        added += 1

    # Without an agent the papers have no summary or type yet, which is not a problem here.
    broken = added and any(subprocess.run([sys.executable, str(SCRIPTS_DIR / script)]
                                          + ([] if available or script == "build-index.py" else ["--unfinished-ok"])).returncode
                           for script in ("build-index.py", "check-library.py"))
    print(f"add: {added} added, {left} not added" + (" (dry run)" if dry_run else ""))
    if not available and (added or dry_run):
        print("add: with no coding agent, the summary and type are left empty. Set them with "
              "`paperlib set-summary` and `paperlib set-type`, or once an agent is set up, with "
              "`paperlib fill-types` and an agent session (`paperlib pending-summaries`).")
    sys.exit(1 if left or broken else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
