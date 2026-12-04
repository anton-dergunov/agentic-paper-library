#!/usr/bin/env python3
"""Look papers up on arXiv before adding them: metadata, abstract, and whether
the library already has them.

    ./scripts/arxiv-lookup.py <arxiv-id-or-url> [...]
    ./scripts/arxiv-lookup.py --title "words from the title" [--title ...]
    ./scripts/arxiv-lookup.py --no-abstract ...

Ids and URLs (abs/, pdf/, html/, with or without a version) go to the export
API in one request. Each --title is a separate search that prints its matches,
best first, and marks the one the words clearly name, if one is (the paper
`paperlib add --title` would add). For every paper it prints the
id and latest version, the publication date, the title, where it already is in
the library if it is, whether it was skipped earlier (catalog/skipped.yaml) and
why, and the abstract.
"""

import re
import sys
import textwrap
import time

from paperlib import (
    ARXIV_API, LIBRARY_DIR, arxiv_reply, arxiv_title_search, fetch, library_arxiv_ids, norm_title, skipped_index,
    title_match,
)

ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")


def query(params):
    return arxiv_reply(fetch(f"{ARXIV_API}?{params}", attempts=5))


def show(arxiv_id, entry, in_library, skipped, abstract, match=False):
    version = f"v{entry['version']}" if entry.get("version") else ""
    print(f"{arxiv_id}{version} | {entry['published']} | {entry['title']}" + ("  <- the title's match" if match else ""))
    if arxiv_id in in_library:
        print(f"  already in library: {in_library[arxiv_id].relative_to(LIBRARY_DIR)}")
    by_id, by_title = skipped
    skip = by_id.get(arxiv_id) or by_title.get(norm_title(entry["title"]))
    if skip:
        print(f"  skipped earlier ({skip.get('date', '')}): {skip['reason']}")
    if abstract:
        print(textwrap.indent(textwrap.fill(entry["abstract"], 100), "  "))
    print()


def main(argv):
    abstract = "--no-abstract" not in argv
    args = [a for a in argv if a != "--no-abstract"]
    titles, ids = [], []
    while args:
        arg = args.pop(0)
        if arg == "--title" and args:
            titles.append(args.pop(0))
        elif ARXIV_ID.search(arg):
            ids.append(ARXIV_ID.search(arg).group(1))
        else:
            sys.exit(f"error: not an arXiv id or URL: {arg}\n\n{__doc__}")
    if not ids and not titles:
        sys.exit(__doc__)

    in_library = library_arxiv_ids()
    skipped = skipped_index()
    failed = False

    if ids:
        entries = query(f"id_list={','.join(dict.fromkeys(ids))}&max_results={len(ids)}")
        if entries is None:
            print("error: arXiv export API gave no usable response", file=sys.stderr)
            failed = True
        else:
            for arxiv_id in dict.fromkeys(ids):
                if arxiv_id in entries:
                    show(arxiv_id, entries[arxiv_id], in_library, skipped, abstract)
                else:
                    print(f"{arxiv_id} | not found on arXiv\n")
                    failed = True

    for title in titles:
        if ids or title is not titles[0]:
            time.sleep(3)  # the export API asks for a pause between requests
        ranked = arxiv_title_search(title)
        print(f"== title search: {title}\n")
        if ranked is None:
            print("  error: arXiv export API gave no usable response\n")
            failed = True
            continue
        if not ranked:
            print("  no matches\n")
            failed = True
            continue
        match = title_match(title, ranked)
        for arxiv_id, entry in ranked[:5]:
            show(arxiv_id, entry, in_library, skipped, abstract, arxiv_id == match)

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
