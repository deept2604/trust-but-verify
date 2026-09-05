"""Build the claim graph: corpus -> claims -> SQLite. Idempotent."""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from v2 import structured
from v2.extract import PREDICATES, DeterministicExtractor, get_extractor, load_chunks
from v2.store import ClaimStore

COMPATIBLE = {p.name: p.compatible for p in PREDICATES}


def build(deterministic: bool = True, verbose: bool = True,
          use_llm: bool = False, llm_limit: int | None = None) -> ClaimStore:
    chunks = load_chunks()
    store = ClaimStore()
    store.clear_claims()

    extractor = get_extractor(force_deterministic=deterministic)
    claims = extractor.extract(chunks) + structured.extract(chunks)

    # Open-vocabulary claims are ADDITIVE. The curated predicates keep their
    # precision; the LLM widens coverage into properties nobody hand-wrote.
    # Both go through the same verbatim gate below, so a model that paraphrases
    # or invents simply contributes nothing.
    if use_llm:
        try:
            from v2.llm_extract import GroqExtractor
            claims += GroqExtractor(limit=llm_limit).extract(chunks)
        except Exception as e:  # noqa: BLE001
            print(f"[corpus] LLM extraction unavailable ({e}); deterministic only")

    # Every quote must be findable in the corpus, exactly as v1 required. An
    # extractor that paraphrases produces a citation that cannot be checked.
    corpus_text = "\n".join(" ".join(c["text"].split()).lower() for c in chunks)
    grounded, dropped = [], 0
    for c in claims:
        if " ".join(c.quote.split()).lower() in corpus_text:
            grounded.append(c)
        else:
            dropped += 1

    store.add_many(grounded)
    if verbose:
        print(f"{len(chunks)} chunks -> {store.count()} claims "
              f"({extractor.name}; {dropped} dropped as not verbatim)")
        counts = collections.Counter(c.predicate for c in grounded)
        for name, n in counts.most_common():
            print(f"  {name:26} {n}")
        conflicts = store.contradictions(COMPATIBLE)
        print(f"\ncontradictions: {len(conflicts)}")
        for c in conflicts:
            print(f"  {c['predicate']:22} {c['values']}")
    return store


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build the v2 claim graph.")
    ap.add_argument("--llm", action="store_true",
                    help="also extract open-vocabulary claims with an LLM (needs GROQ_API_KEY)")
    ap.add_argument("--llm-limit", type=int, default=None,
                    help="cap how many uncached passages the LLM processes")
    a = ap.parse_args()
    build(deterministic=True, use_llm=a.llm, llm_limit=a.llm_limit)
