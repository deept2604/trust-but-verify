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


def build(deterministic: bool = True, verbose: bool = True) -> ClaimStore:
    chunks = load_chunks()
    store = ClaimStore()
    store.clear_claims()

    extractor = get_extractor(force_deterministic=deterministic)
    claims = extractor.extract(chunks) + structured.extract(chunks)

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
    ap.add_argument("--llm", action="store_true", help="use the Claude extractor if a key exists")
    a = ap.parse_args()
    build(deterministic=not a.llm)
