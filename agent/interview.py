"""The interview loop.

Per question, in order:
  1. skip if already answered              (req 5 — never ask twice)
  2. retrieve, source-diverse              (BM25 + conflict-axis probes)
  3. findings-table conflict check         (req 4 — structured, checked first)
  4. cross-source conflict check           (req 4)
  5. ground + verify quote                 (req 1 — evidence before asking)
  6. otherwise ask, with follow-ups        (req 2, req 3)
  7. doc-vs-user conflict check            (req 4)
  8. write the fact                        (req 6 — persistent, updatable)

Every step is traced; tracing is best-effort and cannot abort the loop.
"""
import re

from agent import (conflicts, corpus, findings, grounding, llm,
                   profile_store as store, shapes)
from agent.retriever import Retriever
from trace.tracer import RegoditTracer

TOP_K = 8
COVERED_OVERLAP = 0.72  # question-token overlap that counts as a near-duplicate

_STOP = set("""a an the do does is are will have has can did you your our we they this that in on at to
of for and or with any all as be by if it its from into not no than then there what which who how why
when where organization organizations company please provide""".split())


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if w not in _STOP and len(w) > 2}


def _claims_to_evidence(claims: list[dict], hits) -> list[dict]:
    """Recover each claim's section from the retrieved hits it came from.

    llm.py's claims only carry {source, quote} — no section — so without this
    every conflict's evidence exports with section '-', losing the citation's
    location. A claim's quote is a sentence lifted verbatim from one hit's
    text; find that hit by substring match.

    conflicts.findings_status() is the exception: it parses the findings table
    directly and already knows each claim's section, so it supplies one. Trust
    that over the substring search — its SLA claim is a summary of a policy
    table rather than a verbatim sentence, so it would never match a hit.
    """
    evidence = []
    for c in claims:
        if c.get("source") == "user":
            continue
        section = c.get("section") or "-"
        for h in hits:
            if section != "-":
                break
            if h.source == c["source"] and c["quote"].strip() and c["quote"] in h.text:
                section = h.section
                break
        evidence.append({"source": c["source"], "section": section, "quote": c["quote"]})
    return evidence


def find_covered(profile: dict, card: dict) -> tuple[str, dict] | None:
    """Requirement 6: spot a near-duplicate of an already-answered question."""
    mine = _tokens(card["question"])
    if not mine:
        return None
    best = None
    for qid, fact in profile["facts"].items():
        if qid == str(card["question_id"]) or fact.get("status") not in (
            store.VERIFIED, store.CONFIRMED
        ):
            continue
        theirs = _tokens(fact.get("question", ""))
        if not theirs:
            continue
        overlap = len(mine & theirs) / len(mine | theirs)
        if overlap >= COVERED_OVERLAP and (best is None or overlap > best[0]):
            best = (overlap, qid, fact)
    return (best[1], best[2]) if best else None


def _print_evidence(evidence: list[dict]) -> None:
    for e in evidence:
        print(f"    source : {e['source']} — {e['section']}")
        quote = e["quote"]
        print(f"    quote  : \"{quote[:300]}{'...' if len(quote) > 300 else ''}\"")


def _ask_with_shape(ask_fn, card: dict, prompt: str) -> tuple[str, bool]:
    """Ask, re-asking until the answer fits expected_answer_shape.

    Returns (answer, usable). usable=False means the person told us they don't
    know, or never produced an answer of the right shape — either way the fact
    is Unknown-needs-confirmation, not a confirmed user answer.
    """
    shape = card.get("expected_answer_shape", "text")
    answer = ask_fn(prompt)
    if shapes.is_disclaimer(answer):
        return answer, False
    for _ in range(shapes.MAX_FOLLOW_UPS):
        ok, follow_up = shapes.validate(shape, answer)
        if ok:
            return answer, True
        print(f"    ↳ follow-up ({shape}): {follow_up}")
        # input() echoes whatever prompt it is given, and the line above has
        # already shown the question - passing it again printed it twice.
        answer = ask_fn("    > ")
        if shapes.is_disclaimer(answer):
            return answer, False
    return answer, shapes.validate(shape, answer)[0]


def run_question(tracer, backend, retriever, profile, card, ask_fn, assessment,
                 answered_by=None) -> dict:
    qid = card["question_id"]

    if store.is_answered(profile, qid):
        return profile["facts"][str(qid)]

    with tracer.step("tool_call", f"search:Q{qid}", tool_name="bm25.search",
                     input_summary=card["question"]) as rec:
        hits = retriever.search_for_conflicts(card, top_k=TOP_K)
        rec["output_summary"] = (
            f"{len(hits)} chunks from {len({h.source for h in hits})} source(s): "
            + ", ".join(dict.fromkeys(h.source for h in hits))[:200]
        )

    # ---- 3. conflict checks ------------------------------------------------
    # Structured findings-table check first: when it fires it carries counted
    # rows and dated arithmetic, which is stronger evidence than anything the
    # prose comparison can produce for the same question.
    with tracer.step("reasoning", f"conflict_check:findings_status:Q{qid}") as rec:
        conflict = conflicts.findings_status(card, assessment)
        rec["output_summary"] = conflict.description if conflict else "no findings-table conflict"

    if conflict is None:
        with tracer.step("reasoning", f"conflict_check:cross_source:Q{qid}") as rec:
            conflict = conflicts.cross_source(backend, card, hits)
            rec["output_summary"] = (conflict.description if conflict
                                     else "no cross-source conflict")

    if conflict:
        print(f"\n[Q{qid}] ⚠️  CONFLICT BETWEEN SOURCES")
        print(f"    {conflict.description}")
        for claim in conflict.claims:
            print(f"    · {claim['source']}: \"{claim['quote'][:200]}\"")
        store.set_fact(profile, card, None, store.CONFLICT,
                       evidence=_claims_to_evidence(conflict.claims, hits),
                       conflict={"claims": conflict.claims, "resolution": None, "resolved_by": None})
        store.record_conflict(profile, conflict)

        with tracer.step("ask_user", f"resolve_conflict:Q{qid}") as rec:
            answer, usable = _ask_with_shape(
                ask_fn, card,
                f"[Q{qid}] {card['question']}\n"
                f"    Sources disagree (above). Which is correct for the questionnaire?")
            rec["output_summary"] = answer
        if not usable:
            print("    ↳ left as unknown — needs confirmation (conflict stays on record)")
            return profile["facts"][str(qid)]
        fact = store.resolve_conflict(
            profile, qid, answer,
            f"User resolved conflict: {conflict.description} -> {answer}",
            answered_by=answered_by)
        print(f"    ✔ resolved → confirmed_by_user")
        return fact

    # ---- 4. ground from docs ----------------------------------------------
    with tracer.step("reasoning", f"ground:Q{qid}", tool_name=backend.name) as rec:
        result = grounding.ground_question(backend, card, hits)
        rec["output_summary"] = (f"{result.status} conf={result.confidence} "
                                 f"quote_verified={result.quote_verified} :: {result.reason[:120]}")

    if result.status == store.VERIFIED:
        print(f"\n[Q{qid}] ✅ VERIFIED FROM DOCS (confidence {result.confidence})")
        print(f"    {result.value}")
        _print_evidence(result.evidence)
        return store.set_fact(profile, card, result.value, store.VERIFIED, result.evidence,
                              confidence=result.confidence)

    # ---- 5. ask the user ---------------------------------------------------
    print(f"\n[Q{qid}] {card['question']}")
    print(f"    (not answered by the docs — {result.reason})")

    covered = find_covered(profile, card)
    if covered:
        prior_id, prior = covered
        print(f"    ↳ this looks already covered by Q{prior_id}: \"{str(prior['value'])[:160]}\"")
        with tracer.step("ask_user", f"reuse_check:Q{qid}") as rec:
            reuse = ask_fn(f"    Reuse the answer from Q{prior_id}? [Y/n]")
            rec["output_summary"] = reuse
        if not re.match(r"^\s*n", reuse or "", re.I):
            print(f"    ✔ reused from Q{prior_id} (not re-asked)")
            return store.set_fact(profile, card, prior["value"], store.CONFIRMED,
                                  evidence=prior.get("evidence", []), asked=False,
                                  answered_by=answered_by)

    if result.evidence:
        print("    closest doc match (not confident enough to auto-fill):")
        _print_evidence(result.evidence)

    with tracer.step("ask_user", f"ask:Q{qid}") as rec:
        answer, usable = _ask_with_shape(ask_fn, card, "    Your answer:")
        rec["output_summary"] = answer + ("" if usable else "  [not usable -> unknown]")

    if not usable:
        print("    ↳ recorded as unknown — needs confirmation")
        return store.set_fact(profile, card, None, store.UNKNOWN,
                              evidence=result.evidence, asked=True)

    # ---- 6. doc-vs-user conflict ------------------------------------------
    with tracer.step("reasoning", f"conflict_check:doc_vs_user:Q{qid}") as rec:
        user_conflict = conflicts.doc_vs_user(backend, card, answer, hits)
        rec["output_summary"] = user_conflict.description if user_conflict else "consistent with docs"

    if user_conflict:
        print(f"    ⚠️  CONFLICT: {user_conflict.description}")
        for claim in user_conflict.claims:
            print(f"    · {claim['source']}: \"{claim['quote'][:200]}\"")
        store.set_fact(profile, card, answer, store.CONFLICT,
                       evidence=_claims_to_evidence(user_conflict.claims, hits),
                       conflict={"claims": user_conflict.claims, "resolution": None,
                                 "resolved_by": None},
                       asked=True, answered_by=answered_by)
        store.record_conflict(profile, user_conflict)
        with tracer.step("ask_user", f"resolve_conflict:Q{qid}") as rec:
            final, final_usable = _ask_with_shape(
                ask_fn, card,
                "    The documents say otherwise. What should go in the questionnaire?")
            rec["output_summary"] = final
        if not final_usable:
            print("    ↳ left as unknown — needs confirmation (conflict stays on record)")
            return profile["facts"][str(qid)]
        fact = store.resolve_conflict(
            profile, qid, final,
            f"User resolved doc-vs-user conflict: {user_conflict.description} -> {final}",
            answered_by=answered_by)
        print(f"    ✔ resolved → confirmed_by_user")
        return fact

    return store.set_fact(profile, card, answer, store.CONFIRMED, asked=True,
                          answered_by=answered_by)


def run_interview(ask_fn=input, only=None, force_offline=False, limit=None,
                  answered_by=None) -> dict:
    tracer = RegoditTracer()
    backend = llm.get_backend(force_offline=force_offline)
    retriever = Retriever.load()
    cards, cards_real = corpus.load_cards()
    profile = store.load()
    # Parsed once over the whole corpus, not per question — the findings table's
    # own vocabulary ("Clickjacking", "HSTS") looks nothing like the question
    # that needs it, so retrieval is the wrong way to find it.
    assessment = findings.extract(retriever.chunks)

    print(f"[corpus] {corpus.describe()}")
    if assessment.findings:
        print(f"[findings] parsed {len(assessment.findings)} finding(s) from "
              f"{', '.join(assessment.sources)} — {len(assessment.open_findings)} open; "
              f"remediation SLAs: {assessment.slas}")
    print(f"[llm]    backend = {backend.name}\n")

    if only:
        # Preserve the caller's order — a rehearsed demo depends on it.
        by_id = {str(c["question_id"]): c for c in cards}
        missing = [q for q in only if str(q) not in by_id]
        if missing:
            print(f"[interview] warning: no such question id(s): {missing}")
        cards = [by_id[str(q)] for q in only if str(q) in by_id]
    if limit:
        cards = cards[:limit]

    try:
        for card in cards:
            try:
                run_question(tracer, backend, retriever, profile, card, ask_fn, assessment,
                             answered_by=answered_by)
            except (KeyboardInterrupt, EOFError):
                raise
            except Exception as e:
                # One bad question must not lose the other 65.
                print(f"\n[Q{card['question_id']}] ERROR ({type(e).__name__}: {e}) — "
                      f"recorded as unknown, continuing.")
                store.set_fact(profile, card, None, store.UNKNOWN)
    finally:
        store.save(profile)
        tracer.submit()

    return profile
