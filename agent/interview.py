"""Core interview loop: for each questionnaire field, search evidence first,
only ask the user when the docs don't answer it, then record a tagged fact.

Conflict detection across sources is NOT in this slice yet — see main.py.
"""
import json
from pathlib import Path

from agent import profile_store, retriever
from trace.tracer import RegoditTracer

QUESTIONNAIRE_PATH = Path(__file__).resolve().parent.parent / "seed" / "questionnaire_template.json"

# Below this keyword-overlap score, we don't trust the search result enough
# to auto-fill the field — ask the user instead.
CONFIDENCE_THRESHOLD = 2


def load_questionnaire() -> list[dict]:
    return json.loads(QUESTIONNAIRE_PATH.read_text())


def run_field(tracer: RegoditTracer, profile: dict, item: dict, ask_fn) -> None:
    field, question, query = item["field"], item["question"], item["search_query"]

    if profile_store.get_fact(profile, field):
        return  # never ask the same question twice

    with tracer.step("tool_call", f"search: {field}", tool_name="retriever.search", input_summary=query) as rec:
        hits = retriever.search(query)
        rec["output_summary"] = f"{len(hits)} chunk(s), top source(s): " + ", ".join(h.source for h in hits[:2])

    top_hit = hits[0] if hits else None
    best_score = retriever._score(query, top_hit.text) if top_hit else 0

    if top_hit and best_score >= CONFIDENCE_THRESHOLD:
        with tracer.step("reasoning", f"auto-fill from evidence: {field}") as rec:
            profile_store.set_fact(
                profile,
                field,
                value=top_hit.text,
                status=profile_store.VERIFIED,
                evidence=[{"source": top_hit.source, "quote": top_hit.text}],
            )
            rec["output_summary"] = f"verified_from_docs, source={top_hit.source}"
        print(f"\n[{field}] VERIFIED FROM DOCS ({top_hit.source}):\n  \"{top_hit.text}\"")
        return

    print(f"\n[{field}] {question}")
    if top_hit:
        print(f"  (closest doc match, source={top_hit.source}, not confident enough to auto-fill:)")
        print(f"  \"{top_hit.text}\"")

    with tracer.step("tool_call", f"ask_user: {field}", tool_name="ask_fn", input_summary=question) as rec:
        answer = ask_fn(question)
        rec["output_summary"] = answer

    with tracer.step("reasoning", f"record user answer: {field}") as rec:
        profile_store.set_fact(profile, field, value=answer, status=profile_store.CONFIRMED, evidence=[])
        rec["output_summary"] = "confirmed_by_user"


def run_interview(ask_fn=input) -> dict:
    tracer = RegoditTracer()
    profile = profile_store.load()
    questionnaire = load_questionnaire()

    for item in questionnaire:
        run_field(tracer, profile, item, ask_fn)

    profile_store.save(profile)
    tracer.submit()
    return profile
