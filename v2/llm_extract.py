"""Open-vocabulary claim extraction via an LLM (Groq).

Why this is safe to bolt onto a smaller model: it changes only what gets
PROPOSED, never what gets accepted. Every claim, whatever produced it, still has
to survive the same gate in v2/ingest.py - the quote must appear verbatim in the
corpus - and the same contradiction and aspirational-language rules. A model
that paraphrases, embellishes or invents a source produces claims that are
silently dropped rather than cited.

The deterministic extractor stays the default. This runs only with --llm, so the
rehearsed demo path never depends on a network call.

Note on transport: Groq sits behind Cloudflare, which rejects Python's default
urllib User-Agent with a 403 (error 1010) that looks exactly like an auth
failure. A normal UA header is required - that is a client fingerprint issue,
not a credentials issue.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from v2.store import Claim

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE = REPO_ROOT / "state" / "llm_claims.cache.jsonl"
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
MODEL = os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b")
UA = "trust-but-verify/1.0 (+security-questionnaire-agent)"

SYSTEM = """You extract structured factual claims from corporate security documents.

Return STRICT JSON: {"claims":[{...}]} and nothing else.

Each claim:
  subject   what the claim is about, lowercase noun phrase ("production environment")
  predicate snake_case property name ("encryption_at_rest", "backup_frequency")
  value     the normalised answer as a short snake_case token ("aes_256", "daily",
            "single_region", "enforced", "none"). Never a sentence.
  quote     the EXACT sentence from the passage that supports it, copied
            character-for-character. Never paraphrase, never join two sentences,
            never fix typos. A quote that is not literally in the passage is discarded.

Rules:
- Only extract what the passage ASSERTS. If it says a control is planned,
  recommended, or "not yet" in place, do not claim the control exists.
- If the passage says something is NOT done, the value must express the absence
  ("none", "not_enforced", "no_rotation"), never the positive.
- Prefer predicates a security assessor would ask about.
- 0 to 4 claims per passage. Return {"claims":[]} rather than stretching.
"""


def _key() -> str | None:
    key = os.environ.get("GROQ_API_KEY")
    if key:
        return key
    env = REPO_ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("GROQ_API_KEY="):
                return line.split("=", 1)[1].strip()
    return None


class RateLimited(Exception):
    """429 from the provider. Retryable, and NOT an extraction failure."""

    def __init__(self, wait: float):
        self.wait = wait
        super().__init__(f"rate limited, retry in {wait:.1f}s")


def _call(key: str, passage: str, timeout: int = 45) -> dict:
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": "PASSAGE:\n" + passage}],
        "temperature": 0,
        "max_tokens": 900,
        "response_format": {"type": "json_object"},
    }).encode()
    req = urllib.request.Request(ENDPOINT, data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            # The free tier limits requests AND tokens per minute. Treating a
            # 429 as a failure threw away 26 passages in the first 30 seconds;
            # it is a "wait", not a "cannot".
            retry_after = e.headers.get("retry-after")
            try:
                wait = float(retry_after) if retry_after else 8.0
            except ValueError:
                wait = 8.0
            raise RateLimited(min(wait + 1.0, 30.0)) from e
        raise
    text = payload["choices"][0]["message"]["content"]
    # Some models wrap JSON in prose or a code fence even in JSON mode.
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else {"claims": []}


class GroqExtractor:
    name = f"groq:{MODEL}"

    def __init__(self, limit: int | None = None, sleep: float = 1.1, verbose: bool = True):
        self.key = _key()
        if not self.key:
            raise RuntimeError("No GROQ_API_KEY in the environment or .env")
        self.limit = limit
        self.sleep = sleep          # free tier is rate limited; be a good citizen
        self.verbose = verbose

    @staticmethod
    def available() -> bool:
        return bool(_key())

    def extract(self, chunks: list[dict]) -> list[Claim]:
        from v2.extract import ASPIRATIONAL, doc_type

        cached = self._load_cache()
        todo = [c for c in chunks if self._id(c) not in cached]
        if self.limit is not None:
            todo = todo[: self.limit]

        if self.verbose and todo:
            print(f"[llm] {len(cached)} passage(s) cached, {len(todo)} to extract "
                  f"via {MODEL} (~{len(todo) * self.sleep / 60:.1f} min)")

        failures = 0
        for i, chunk in enumerate(todo, 1):
            data = None
            for attempt in range(4):
                try:
                    data = _call(self.key, chunk["text"])
                    break
                except RateLimited as rl:
                    if self.verbose and attempt == 0:
                        print(f"[llm]   rate limited at {i}/{len(todo)}; waiting {rl.wait:.0f}s")
                    time.sleep(rl.wait * (attempt + 1))
                except (urllib.error.HTTPError, urllib.error.URLError,
                        ValueError, KeyError, TimeoutError):
                    break
            try:
                if data is None:
                    raise ValueError("no response after retries")
                cached[self._id(chunk)] = data.get("claims", [])
                self._append_cache(self._id(chunk), cached[self._id(chunk)])
            except (ValueError, KeyError) as e:
                failures += 1
                cached[self._id(chunk)] = []
                if self.verbose and failures <= 3:
                    print(f"[llm] passage {i} failed ({type(e).__name__}); skipping")
                if failures > 25:
                    print("[llm] too many failures - stopping and keeping what worked")
                    break
            if self.verbose and i % 25 == 0:
                print(f"[llm]   {i}/{len(todo)}")
            time.sleep(self.sleep)

        claims: list[Claim] = []
        for chunk in chunks:
            for raw in cached.get(self._id(chunk), []):
                if not isinstance(raw, dict):
                    continue
                quote = " ".join(str(raw.get("quote", "")).split())
                value = str(raw.get("value", "")).strip().lower().replace(" ", "_")
                predicate = str(raw.get("predicate", "")).strip().lower().replace(" ", "_")
                if not (quote and value and predicate) or len(quote) < 25:
                    continue
                claims.append(Claim(
                    subject=str(raw.get("subject", "")).strip().lower() or predicate,
                    predicate=predicate, value=value, quote=quote,
                    source=chunk["source"], section=chunk.get("section", ""),
                    doc_type=doc_type(chunk["source"]),
                    aspirational=int(bool(ASPIRATIONAL.search(quote))),
                    confidence=0.75, extractor=self.name))
        if self.verbose:
            print(f"[llm] {len(claims)} raw claim(s) proposed "
                  f"({failures} passage(s) failed)")
        return claims

    # ---- cache: extraction is the slow part, so never pay for it twice ----
    @staticmethod
    def _id(chunk: dict) -> str:
        return f"{chunk['source']}::{chunk.get('section', '')}::{hash(chunk['text']) & 0xffffffff}"

    def _load_cache(self) -> dict:
        out: dict = {}
        if CACHE.exists():
            for line in CACHE.read_text().splitlines():
                if line.strip():
                    try:
                        row = json.loads(line)
                        out[row["id"]] = row["claims"]
                    except (json.JSONDecodeError, KeyError):
                        continue
        return out

    @staticmethod
    def _append_cache(cid: str, claims: list) -> None:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with CACHE.open("a") as f:
            f.write(json.dumps({"id": cid, "claims": claims}) + "\n")
