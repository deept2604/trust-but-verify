"""Grounding + claim-comparison calls.

Two backends behind one interface:
  * AnthropicBackend — claude-opus-5, structured output enforced by
    output_config.format. This is the real path.
  * OfflineBackend   — deterministic, no network. Used when no credential is
    resolvable so the interview loop, the quote check, the conflict detector
    and the demo all still run. It is intentionally conservative: when unsure
    it returns NOT_FOUND rather than a guess.

Nothing downstream branches on which backend answered; `backend` is recorded on
the trace so the reliability story stays honest about which one ran.
"""
import json
import os
import re
from dataclasses import dataclass, field
from typing import Optional

MODEL = "claude-opus-5"

GROUNDING_SCHEMA = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "answer": {"type": ["string", "null"]},
        "verbatim_quote": {"type": ["string", "null"]},
        "source": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
        "reasoning": {"type": "string"},
    },
    "required": ["found", "answer", "verbatim_quote", "source", "confidence", "reasoning"],
    "additionalProperties": False,
}

COMPARE_SCHEMA = {
    "type": "object",
    "properties": {
        "compatible": {"type": "boolean"},
        "description": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "quote": {"type": "string"},
                    "value": {"type": "string"},
                },
                "required": ["source", "quote", "value"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["compatible", "description", "claims"],
    "additionalProperties": False,
}

GROUNDING_SYSTEM = """You are a security analyst filling a vendor security questionnaire \
from a company's own documents. You are given one question and numbered excerpts \
from that company's documents.

Rules, in order of importance:
1. NEVER guess. If the excerpts do not actually answer the question, set found=false.
   "Unknown" is a correct and valuable answer; a plausible invention is a serious error.
2. verbatim_quote MUST be copied character-for-character from ONE excerpt. Do not
   paraphrase, join sentences from different excerpts, fix typos, or add ellipses.
   It is machine-checked against the excerpt text and a mismatch discards your answer.
3. source MUST be that excerpt's exact source filename.
4. answer is a direct, self-contained answer to the question in at most 2 sentences.
5. confidence in [0,1] is how strongly the quote supports the answer. Excerpts that
   are merely on-topic do not support an answer — score those below 0.5.
"""

COMPARE_SYSTEM = """You are a security analyst checking a company's documents for \
contradictions. You are given one questionnaire question and excerpts from two or \
more DIFFERENT documents that each bear on it.

State what each source claims, then decide whether the claims can all be true at once.
Mark compatible=false only for a genuine contradiction: opposite polarity (does X /
does not X), incompatible numbers or cadences, or a status conflict (open vs remediated).
Different wording, different scope, or one source being more detailed than another is
NOT a contradiction. When in doubt, compatible=true.
"""


@dataclass
class Grounding:
    found: bool
    answer: Optional[str]
    verbatim_quote: Optional[str]
    source: Optional[str]
    confidence: float
    reasoning: str = ""
    backend: str = ""


@dataclass
class Comparison:
    compatible: bool
    description: str
    claims: list[dict] = field(default_factory=list)
    backend: str = ""


def _excerpt_block(hits) -> str:
    return "\n\n".join(
        f"[{i}] source: {h.source}\nsection: {h.section}\ntext: {h.text}"
        for i, h in enumerate(hits, 1)
    )


class AnthropicBackend:
    name = "claude-opus-5"

    def __init__(self):
        import anthropic

        self._client = anthropic.Anthropic()

    def _call(self, system: str, prompt: str, schema: dict) -> dict:
        response = self._client.messages.create(
            model=MODEL,
            max_tokens=4000,
            system=system,
            thinking={"type": "adaptive"},
            output_config={"format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in response.content if b.type == "text")
        return json.loads(text)

    def ground(self, card: dict, hits) -> Grounding:
        prompt = (
            f"Question (id {card['question_id']}, topic {card['topic']}):\n"
            f"{card['question']}\n\n"
            f"Expected answer shape: {card['expected_answer_shape']}\n\n"
            f"Excerpts:\n{_excerpt_block(hits)}"
        )
        d = self._call(GROUNDING_SYSTEM, prompt, GROUNDING_SCHEMA)
        return Grounding(
            found=bool(d["found"]), answer=d["answer"], verbatim_quote=d["verbatim_quote"],
            source=d["source"], confidence=float(d["confidence"]),
            reasoning=d.get("reasoning", ""), backend=self.name,
        )

    def compare(self, card: dict, hits) -> Comparison:
        prompt = (
            f"Question (id {card['question_id']}):\n{card['question']}\n\n"
            f"Excerpts:\n{_excerpt_block(hits)}"
        )
        d = self._call(COMPARE_SYSTEM, prompt, COMPARE_SCHEMA)
        return Comparison(bool(d["compatible"]), d["description"], d.get("claims", []), self.name)

    def _user_conflict(self, source, user_answer, user_sig, sentence, doc_sig, why):
        return Comparison(
            False,
            f"Your answer conflicts with {source} — {why}.",
            [{"source": "user", "quote": user_answer, "value": json.dumps(user_sig)},
             {"source": source, "quote": sentence, "value": json.dumps(doc_sig)}],
            self.name,
        )

    def compare_user(self, card: dict, user_answer: str, hits) -> Comparison:
        prompt = (
            f"Question (id {card['question_id']}):\n{card['question']}\n\n"
            f"The person being interviewed answered: {user_answer!r}\n\n"
            f"Company document excerpts:\n{_excerpt_block(hits)}\n\n"
            "Does the person's answer contradict what the documents say? Treat the "
            "person's answer as one claim and each document as another."
        )
        d = self._call(COMPARE_SYSTEM, prompt, COMPARE_SCHEMA)
        return Comparison(bool(d["compatible"]), d["description"], d.get("claims", []), self.name)


# ---------------------------------------------------------------------------
# Offline (deterministic) backend
# ---------------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])|\n")

CADENCE = {
    "annual": "annual", "annually": "annual", "yearly": "annual", "per year": "annual",
    "quarterly": "quarterly", "per quarter": "quarterly",
    "monthly": "monthly", "weekly": "weekly", "daily": "daily",
    "semi-annual": "semi-annual", "semi-annually": "semi-annual", "biannual": "semi-annual",
    "continuous": "continuous", "continuously": "continuous",
}

# Curated antonym axes. Two different poles on the same axis, asserted by two
# different documents, is a contradiction. Patterns are evaluated IN ORDER and
# the first match wins, so the explicitly negated form ("does not operate a
# multi-region deployment") must come before the bare positive form it contains.
AXES = {
    "geo_redundancy": [
        (r"\bsingle (cloud )?region\b|\bdoes not (currently )?operate a multi-?region\b|\bdoes not maintain backups in a second\b|\brecovery approach is zonal\b", "single_region"),
        (r"\bmulti-?region\b|\bmultiple regions\b|\balternate (aws )?region\b|\bsecond geographic region\b|\bcross-?region\b", "multi_region"),
    ],
    # REMOVED: a "finding_status" open/closed axis. On the real corpus it fired
    # only false positives (Q38/Q65/Q66) because it cannot tell a policy
    # describing a remediation *process* ("weaknesses are remediated under the
    # Vulnerability and Patch Management Policy") from a *status claim* about
    # actual findings. Detecting the genuine VAPT-open-vs-SOC2-clean conflict
    # needs the findings table parsed as rows with a status column, not regex
    # over prose. Left out rather than shipped crying wolf in a live demo.
    "password_rotation": [
        (r"\bdoes not force (scheduled|periodic)\b|\bno (forced|periodic) (password )?rotation\b|\bpasswords are changed only on\b|\blength is prioriti(s|z)ed over\b", "no_rotation"),
        (r"\b(password )?complexity (requirements?|standards?) (are )?(enforced|implemented)\b|\bforced (periodic )?rotation is required\b|\bmust be changed every\b", "complexity_enforced"),
    ],
}

# An axis is only meaningful for questions it actually bears on. Without this
# gate, "unremediated exposure" (finding_status=open) in the vulnerability policy
# and "No Exceptions Noted" (finding_status=closed) in the SOC 2 report were
# reported as a conflict on Q59 — a question about ACCESS REVIEW CADENCE.
AXIS_APPLIES = {
    "geo_redundancy": r"disaster|recovery|backup|continuity|resilience|region|bc/dr|failover",
    "password_rotation": r"password|authenticat|credential|nist|secret|login|logon",
}


# Extra query vocabulary per axis. Retrieval is driven by the question's own
# words, so the OPPOSING pole often sits in a chunk the question never reaches:
# Q61 ("are the external authenticators NIST compliant?") retrieved the password
# policy but not the SOC 2 control that contradicts it, because the card has no
# reason to carry the word "password". If an axis applies, we also retrieve for
# the axis's own vocabulary so both poles get a chance to surface.
AXIS_PROBES = {
    "geo_redundancy": "multi-region single region backup failover cross-region availability zone",
    "password_rotation": "password complexity rotation NIST 800-63B credential composition",
}


def axes_for(question: str) -> set:
    q = question.lower()
    return {axis for axis, pattern in AXIS_APPLIES.items() if re.search(pattern, q)}


NEG = re.compile(
    r"\b(do(es)? not|did not|no longer|not currently|never|without|lacks?|absent|"
    r"is not|are not|has not|have not|cannot|non-existent)\b"
)
# Policy documents assert things in the passive voice far more often than the
# active ("Sensitive data IS ENCRYPTED at rest using AES-256"), so a list of
# active verbs alone left most real assertions with no polarity at all.
# NEG is tested first, so "is not encrypted" still reads as negative.
AFFIRM = re.compile(
    r"\b(must|shall|is required|are required|enforced|implemented|maintained|"
    r"performed|conducted|established|in place|provides?|ensures?|applies)\b"
    r"|\b(is|are|was|were)\s+[a-z]+(ed|ing)\b"
)
NUM_UNIT = re.compile(
    r"\b(\d{1,4})\s*(characters?|days?|hours?|business days?|months?|years?|minutes?)\b", re.I
)


def _sentences(text: str) -> list:
    """Real sentences only.

    Headings ("Business Continuity and Disaster Recovery") score very high on
    keyword coverage while asserting nothing, so they made excellent-looking and
    completely useless evidence. Require enough words to carry a claim.
    """
    out = []
    for raw in _SENTENCE.split(text):
        sentence = raw.strip()
        if len(sentence.split()) < 12 or sentence.isupper():
            continue
        out.append(sentence)
    return out


def _coverage(terms: list, text: str) -> float:
    if not terms:
        return 0.0
    low = text.lower()
    return sum(1 for t in terms if t in low) / len(terms)


def signals(text: str, allowed_axes: Optional[set] = None) -> dict:
    """Extract comparable claim signals from a chunk of document text.

    `allowed_axes` restricts which antonym axes are in play — pass axes_for(question)
    so an axis can only fire on a question it bears on.
    """
    low = text.lower()
    out = {"axes": {}}
    for axis, patterns in AXES.items():
        if allowed_axes is not None and axis not in allowed_axes:
            continue
        for pattern, pole in patterns:  # first match wins; see AXES ordering note
            if re.search(pattern, low):
                out["axes"][axis] = pole
                break
    cadences = {norm for word, norm in CADENCE.items() if re.search(rf"\b{re.escape(word)}\b", low)}
    if cadences:
        out["cadence"] = sorted(cadences)
    nums = {(u.lower().rstrip("s"), int(n)) for n, u in NUM_UNIT.findall(text)}
    if nums:
        out["numbers"] = sorted(nums)
    if NEG.search(low):
        out["polarity"] = "negative"
    elif AFFIRM.search(low):
        out["polarity"] = "affirmative"
    return out


def contradiction(a: dict, b: dict):
    """Return (description, kind) if signals a and b contradict, else (None, None).

    `kind` is "axis", "cadence" or "number". Callers treat these differently: an
    axis match already proves both sentences discuss the same specific thing
    (geo redundancy, password rotation), because the axis regexes demand that
    vocabulary on both sides. A shared cadence word proves nothing of the kind.
    """
    for axis, pole_a in a.get("axes", {}).items():
        pole_b = b.get("axes", {}).get(axis)
        if pole_b and pole_b != pole_a:
            return (f"{axis.replace('_', ' ')}: one source indicates '{pole_a}', "
                    f"the other '{pole_b}'"), "axis"
    ca, cb = set(a.get("cadence", [])), set(b.get("cadence", []))
    if ca and cb and not (ca & cb):
        return f"stated cadence differs: {sorted(ca)} vs {sorted(cb)}", "cadence"
    na, nb = dict(a.get("numbers", [])), dict(b.get("numbers", []))
    for unit, va in na.items():
        if unit in nb and nb[unit] != va:
            return f"stated value differs: {va} {unit}(s) vs {nb[unit]} {unit}(s)", "number"
    return None, None


class OfflineBackend:
    """Deterministic, no-network grounding. Conservative by construction.

    It only ever returns text literally present in a retrieved chunk, so the
    quote check downstream always passes on its output — the check still runs,
    because the *Anthropic* backend is the one it exists to police.
    """

    name = "offline-deterministic"
    # All thresholds below are COUNTS of distinct non-generic question terms found
    # in a sentence, never fractions of the term list. A fraction depends on how
    # many keywords a card happens to carry: the same BC/DR sentence scored 0.44
    # against the stub card and 0.07 against Track A's richer card for the same
    # question, which silently switched conflict detection off when the real
    # cards landed.
    MIN_DISTINCTIVE = 3       # terms a sentence must hit before we AUTO-FILL from it
    CLAIM_DISTINCTIVE = 1     # terms a sentence must hit to count as a claim
    POLARITY_DISTINCTIVE = 2  # terms before a sentence may CONTRADICT the user
    PAIR_SHARED_TERMS = 1     # a contradicting pair must be about the SAME subject

    # Words that co-occur in almost any two security sentences. They make the
    # shared-subject test pass on coincidence: "Risk Management Policy" and
    # "deficiencies to management" share "management" and nothing meaningful.
    GENERIC_TERMS = frozenset({
        "management", "policy", "policies", "risk", "security", "information",
        "company", "process", "processes", "control", "controls", "system",
        "systems", "data", "review", "reviews", "procedure", "procedures",
        "organization", "requirement", "requirements", "program", "evidence",
    })

    def _terms(self, card: dict) -> list:
        """Comparable single words from a card's keywords.

        The contract lets `keywords` hold phrases, and Track A's real cards do
        ("disaster recovery", "authenticator assurance") where the stub used bare
        words. Matching is a substring test and a phrase almost never appears
        verbatim in a sentence, so phrase-only cards matched nothing. Split
        phrases into words, and keep the phrase too.
        """
        terms = []
        for keyword in card.get("keywords", []):
            low = keyword.lower().strip()
            if len(low) > 3:
                terms.append(low)
            terms += [w for w in re.split(r"[^a-z0-9-]+", low) if len(w) > 3]
        for acronym, expansion in (card.get("acronym_expansions") or {}).items():
            terms.append(acronym.lower())
            terms += [w for w in expansion.lower().split() if len(w) > 3]
        return list(dict.fromkeys(terms))

    @classmethod
    def _hits(cls, terms: list, text: str) -> list:
        """Distinct non-generic question terms present in `text`."""
        low = text.lower()
        return [t for t in terms if t not in cls.GENERIC_TERMS and t in low]

    @classmethod
    def _shared(cls, terms: list, a: str, b: str) -> list:
        la, lb = a.lower(), b.lower()
        return [t for t in terms
                if t not in cls.GENERIC_TERMS and t in la and t in lb]

    def ground(self, card: dict, hits) -> Grounding:
        """Deliberately hard to satisfy.

        Keyword matching alone happily returned a sentence about the secure
        development lifecycle as the answer to "what is the function of your web
        application?" — topically adjacent, factually useless. Requiring several
        DISTINCTIVE question terms in one sentence separates an answer from a
        neighbour. When in doubt this returns NOT_FOUND and the human is asked,
        which is the correct failure mode.
        """
        terms = self._terms(card)
        best = None
        for rank, hit in enumerate(hits):
            for sentence in _sentences(hit.text):
                n = len(self._hits(terms, sentence))
                if n < self.MIN_DISTINCTIVE:
                    continue
                score = n - 0.15 * rank - 0.004 * len(sentence.split())
                if best is None or score > best[0]:
                    best = (score, n, hit, sentence)
        if best is None:
            return Grounding(
                False, None, None, None, 0.0,
                "No retrieved excerpt hit enough of the question's distinctive terms.",
                self.name,
            )
        _, n, hit, sentence = best
        return Grounding(
            True, sentence, sentence, hit.source, round(min(0.95, 0.45 + 0.1 * n), 2),
            f"Best sentence hit {n} distinctive question terms in {hit.source}.", self.name,
        )

    def _claims(self, card: dict, hits) -> list:
        """On-topic, signal-bearing sentences as (n_terms, source, sentence, signals).

        Two gates, because the signal families fail differently: an antonym AXIS is
        already scoped to questions it bears on (axes_for), so one matched term is
        enough. A CADENCE or NUMBER is scoped by nothing, so any two sentences
        saying "annual" and "continuous" looked like a conflict — those need more
        matched terms AND a question that actually asks for a cadence/number.
        """
        terms = self._terms(card)
        allowed = axes_for(card["question"])
        shape = card.get("expected_answer_shape", "text")
        question = card["question"].lower()
        want_cadence = shape == "enum" or bool(
            re.search(r"cadence|how often|how frequently|at least annually", question))
        want_numbers = shape == "number+unit"
        out = []
        for hit in hits:
            for sentence in _sentences(hit.text):
                n = len(self._hits(terms, sentence))
                if n < self.CLAIM_DISTINCTIVE:
                    continue
                sig = signals(sentence, allowed)
                if not (want_cadence and n >= self.POLARITY_DISTINCTIVE):
                    sig.pop("cadence", None)
                if not (want_numbers and n >= self.POLARITY_DISTINCTIVE):
                    sig.pop("numbers", None)
                if sig.get("axes") or sig.get("cadence") or sig.get("numbers"):
                    out.append((n, hit.source, sentence, sig))
        # Strongest claims first, with a mild penalty for very long sentences: a
        # 400-word SOC 2 table row can out-score a focused policy sentence while
        # being far worse evidence to show a human.
        out.sort(key=lambda c: c[0] - 0.004 * len(c[2].split()), reverse=True)
        return out

    def compare(self, card: dict, hits) -> Comparison:
        claims = self._claims(card, hits)
        terms = self._terms(card)
        for i in range(len(claims)):
            for j in range(i + 1, len(claims)):
                _, src_a, sent_a, sig_a = claims[i]
                _, src_b, sent_b, sig_b = claims[j]
                if src_a == src_b:  # cross-SOURCE only
                    continue
                why, kind = contradiction(sig_a, sig_b)
                if why and kind != "axis" and \
                        len(self._shared(terms, sent_a, sent_b)) < self.PAIR_SHARED_TERMS:
                    # Two sentences can each be on-topic for the question while
                    # discussing different things — a shared cadence word alone
                    # reported a conflict on Q39 (scan cadence) between sentences
                    # about vulnerability trends and about access reviews.
                    # Axis matches are exempt: they already demand the same
                    # specific vocabulary on both sides, and the shared-term test
                    # wrongly blocked Q61, where the shared subject is "password"
                    # but the question never uses that word.
                    continue
                if why:
                    return Comparison(
                        False,
                        f"{src_a} and {src_b} disagree — {why}.",
                        [{"source": src_a, "quote": sent_a,
                          "value": json.dumps(sig_a.get("axes") or sig_a)},
                         {"source": src_b, "quote": sent_b,
                          "value": json.dumps(sig_b.get("axes") or sig_b)}],
                        self.name,
                    )
        return Comparison(True, "No contradiction detected across sources.", [], self.name)

    def _user_conflict(self, source, user_answer, user_sig, sentence, doc_sig, why):
        return Comparison(
            False,
            f"Your answer conflicts with {source} — {why}.",
            [{"source": "user", "quote": user_answer, "value": json.dumps(user_sig)},
             {"source": source, "quote": sentence, "value": json.dumps(doc_sig)}],
            self.name,
        )

    def compare_user(self, card: dict, user_answer: str, hits) -> Comparison:
        allowed = axes_for(card["question"])
        user_sig = signals(user_answer, allowed)
        if card.get("expected_answer_shape") == "bool":
            if re.match(r"^\s*(yes|y|true)\b", user_answer.strip(), re.I):
                user_sig["polarity"] = "affirmative"
            elif re.match(r"^\s*(no|n|false)\b", user_answer.strip(), re.I):
                user_sig["polarity"] = "negative"
        terms = self._terms(card)

        # Axis disagreements are specific enough to check against every source.
        for hit in hits:
            for sentence in _sentences(hit.text):
                if len(self._hits(terms, sentence)) < self.CLAIM_DISTINCTIVE:
                    continue
                why, _ = contradiction(user_sig, signals(sentence, allowed))
                if why:
                    return self._user_conflict(hit.source, user_answer, user_sig, sentence,
                                               signals(sentence, allowed), why)

        # Polarity is a much weaker signal: a document can be negative about a
        # different aspect of the same topic ("Removable media is NOT an approved
        # storage location" flagged a user's correct "Yes, AES-256 at rest").
        # So compare polarity against the single most on-topic sentence in the
        # whole corpus slice — the best evidence — not the first flip found.
        best = None
        for hit in hits:
            for sentence in _sentences(hit.text):
                n = len(self._hits(terms, sentence))
                if best is None or n > best[0]:
                    best = (n, hit.source, sentence)
        if best and best[0] >= self.POLARITY_DISTINCTIVE:
            _, source, sentence = best
            doc_sig = signals(sentence, allowed)
            up, dp = user_sig.get("polarity"), doc_sig.get("polarity")
            if up and dp and up != dp:
                return self._user_conflict(
                    source, user_answer, user_sig, sentence, doc_sig,
                    f"your answer reads as {up}, but the document reads as {dp}")
        return Comparison(True, "User answer is consistent with the documents.", [], self.name)


def get_backend(force_offline: bool = False):
    """Anthropic when a credential resolves, offline otherwise. Never raises."""
    if force_offline or os.environ.get("TBV_OFFLINE"):
        return OfflineBackend()
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        print("[llm] No ANTHROPIC_API_KEY/AUTH_TOKEN found; using deterministic "
              "offline grounding.")
        return OfflineBackend()
    try:
        return AnthropicBackend()
    except Exception as e:  # missing package, bad config
        print(f"[llm] Anthropic backend unavailable ({type(e).__name__}: {e}); "
              f"using deterministic offline grounding.")
        return OfflineBackend()
