#!/usr/bin/env python3
"""Finding an arXiv paper by words from its title: the ranking of arXiv's matches, and when
the words clearly name one (`paperlib add --title`, `paperlib lookup --title`, carrel's Add).

    paperlib test   (or: uv run python tests/test_title_search.py)

The matches are written here as the export API's reply would give them, so no request leaves
the machine.
"""

import os
import sys
import tempfile
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "scripts"))
os.environ.setdefault("PAPER_LIBRARY", tempfile.mkdtemp())  # paperlib reads a library when it loads

from paperlib import find_by_title, rank_titles, title_match, title_words  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail and not ok else ""))


def entries(*titles):
    """arXiv's matches in its own order, as arxiv_reply gives them: id -> metadata."""
    return {f"2401.{n:05d}": {"title": title} for n, title in enumerate(titles, 1)}


def ranked_titles(words, found):
    return [entry["title"] for _, entry in rank_titles(words, found)]


check("content words: no stop words or short words, numbers kept",
      title_words("The Llama 2 of a model, for: chat") == ["llama", "2", "model", "chat"],
      title_words("The Llama 2 of a model, for: chat"))

found = entries("Attention Is All You Need In Speech Separation", "Attention Is All You Need",
                "Is Attention All You Need?")
check("the title itself first", ranked_titles("attention is all you need", found)[0] == "Attention Is All You Need")
check("the title itself is the match", title_match("attention is all you need", rank_titles("attention is all you need", found))
      == "2401.00002")
check("case and punctuation do not matter",
      title_match("ATTENTION is all, you need!", rank_titles("ATTENTION is all, you need!", found)) == "2401.00002")

found = entries("Direct Preference Optimization with an Offset",
                "Direct Preference Optimization: Your Language Model is Secretly a Reward Model",
                "Towards Analyzing and Understanding the Limitations of Direct Preference Optimization")
words = "direct preference optimization"
check("the part before a colon ranks first, but the reader chooses", title_match(words, rank_titles(words, found)) is None)
check("then the phrase, with the fewest other words",
      ranked_titles(words, found) == ["Direct Preference Optimization: Your Language Model is Secretly a Reward Model",
                                      "Direct Preference Optimization with an Offset",
                                      "Towards Analyzing and Understanding the Limitations of Direct Preference Optimization"],
      ranked_titles(words, found))

found = entries("Diffusion Models Beat GANs on Image Synthesis", "Diffusion Models: A Comprehensive Survey",
                "Denoising Diffusion Probabilistic Models")
check("a general name before a colon: first, for the reader to choose",
      ranked_titles("diffusion models", found)[0] == "Diffusion Models: A Comprehensive Survey"
      and title_match("diffusion models", rank_titles("diffusion models", found)) is None)
found = entries("Diffusion Models Beat GANs on Image Synthesis", "Score-Based Generative Modeling of Diffusion Models")
check("words in several titles, none of them the title: the reader chooses",
      title_match("diffusion models", rank_titles("diffusion models", found)) is None)

found = entries("Generative Agents: Interactive Simulacra of Human Behavior")
check("the only match is the match", title_match("simulacra human", rank_titles("simulacra human", found)) == "2401.00001")
check("no match, none named", title_match("anything", []) is None)

found = entries("Attention Is All You Need", "Attention is all you need")
check("a title posted twice: the reader chooses",
      title_match("attention is all you need", rank_titles("attention is all you need", found)) is None)

found = entries("Graph Neural Networks for Molecules", "Neural Networks on Graphs: molecules and more",
                "Networks of neural graphs")
check("loose words: the share of them held ranks first",
      ranked_titles("graph neural molecules", found)[-1] == "Networks of neural graphs", ranked_titles("graph neural molecules", found))
check("arXiv's order breaks a tie",
      [i for i, _ in rank_titles("x", entries("Alpha beta", "Gamma delta"))] == ["2401.00001", "2401.00002"])


check("a camel-case name's words are split, dashes ignored",
      title_words("SWE-ContextBench") == ["swe", "context", "bench"], title_words("SWE-ContextBench"))
check("acronyms stay whole", title_words("LLMs GPT") == ["llms", "gpt"], title_words("LLMs GPT"))

found = entries("ContextBench: A Benchmark for Context Retrieval in Coding Agents", "An Unrelated Study of Benches",
                "SWE Context Bench: A Benchmark for Context Learning in Coding")
check("SWE-ContextBench ranks the title that has the words apart first",
      ranked_titles("SWE-ContextBench", found)[0].startswith("SWE Context Bench"), ranked_titles("SWE-ContextBench", found))
check("the words apart rank a one-word title first", ranked_titles("Context Bench", found)[0].startswith("ContextBench"),
      ranked_titles("Context Bench", found))
check("a title with a subtitle is for the reader to choose",
      title_match("SWE-ContextBench", rank_titles("SWE-ContextBench", found)) is None)
check("the whole title, written joined, is the match", title_match("ContextBench", rank_titles("ContextBench", entries(
      "Context Bench", "Context Bench Again"))) == "2401.00001")
check("a library title with the words apart is found by the joined name",
      find_by_title("SWE-ContextBench", {"a": "SWE Context Bench: A Benchmark", "b": "Other"}) == ["a"])
check("and the other way round", find_by_title("Context Bench", {"a": "ContextBench: A Benchmark"}) == ["a"])

sys.exit(1 if failures else 0)
