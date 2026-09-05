"""HTTP surface: the agent as a product, not a script.

The one design decision that matters here: /api/ask streams. The agent's
reasoning - which property it matched, how many claims it read, what it set
aside as aspirational, whether sources disagree - IS the demo. In v1 that
scrolled past in a terminal. Here each step arrives as a server-sent event, so
the interface shows the agent working rather than a spinner followed by a
verdict.

Run:  ./venv/bin/python -m uvicorn v2.server:app --reload --port 8000
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from v2.answer import (COMPATIBLE, Answer, answer_question, best_per_value, now,
                       record_human_answer)
from v2.store import ClaimStore

WEB = Path(__file__).resolve().parent / "web"
CARDS = REPO_ROOT / "seed" / "question_cards.json"

app = FastAPI(title="Trust But Verify")
store = ClaimStore()

_cards = json.loads(CARDS.read_text()) if CARDS.exists() else []
QUESTIONS = [{"id": c["question_id"], "topic": c["topic"], "question": c["question"]}
             for c in _cards]
CARD_BY_ID = {c["question_id"]: c for c in _cards}


def summary() -> dict:
    answers = store.all_answers()
    counts = {"verified_from_docs": 0, "confirmed_by_user": 0, "unknown": 0, "conflict": 0}
    for a in answers.values():
        counts[a["status"]] = counts.get(a["status"], 0) + 1
    answered = counts["verified_from_docs"] + counts["confirmed_by_user"]
    conflicts = store.contradictions(COMPATIBLE)
    return {
        "total_questions": len(QUESTIONS), "answered": answered, "counts": counts,
        "claims": store.count(), "predicates": len(store.predicates()),
        "open_conflicts": len(conflicts),
        "sources": len({c.source for c in store.all_claims()}),
    }


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/api/summary")
def api_summary():
    return summary()


@app.get("/api/questions")
def api_questions():
    answers = store.all_answers()
    out = []
    for q in QUESTIONS:
        a = answers.get(q["id"])
        out.append({**q,
                    "status": a["status"] if a else "unanswered",
                    "value": a["value"] if a else None,
                    "answered_by": a["answered_by"] if a else None,
                    "confidence": a["confidence"] if a else None,
                    "history": len(store.history(q["id"]))})
    return out


@app.get("/api/conflicts")
def api_conflicts():
    out = []
    for c in store.contradictions(COMPATIBLE):
        out.append({
            "predicate": c["predicate"], "subject": c["subject"], "values": c["values"],
            "claims": [{"value": x.value, "quote": x.quote, "source": x.source,
                        "section": x.section, "doc_type": x.doc_type,
                        "asserted_on": x.asserted_on} for x in best_per_value(c["claims"])],
        })
    return out


@app.get("/api/claims")
def api_claims(predicate: str = ""):
    claims = store.by_predicate(predicate) if predicate else store.all_claims()
    return [{"predicate": c.predicate, "subject": c.subject, "value": c.value,
             "quote": c.quote, "source": c.source, "section": c.section,
             "confidence": c.confidence, "aspirational": bool(c.aspirational)}
            for c in claims]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.get("/api/ask")
async def api_ask(q: str, question_id: str = ""):
    """Stream the reasoning, then the answer."""
    async def gen():
        question = q.strip()
        if not question:
            yield _sse("done", {"status": "unknown", "value": None, "claims": []})
            return
        yield _sse("step", {"kind": "start", "text": f"Question received: “{question}”"})
        await asyncio.sleep(0.25)

        result: Answer = await asyncio.to_thread(
            answer_question, store, question, question_id or None,
            CARD_BY_ID.get(question_id or ""))

        for step in result.steps:
            yield _sse("step", step)
            # Paced so a person can actually read the agent working. This is
            # display pacing only - the work above already finished.
            await asyncio.sleep(0.45)

        yield _sse("done", result.to_json())

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@app.post("/api/answer")
async def api_answer(request: Request):
    body = await request.json()
    qid = str(body.get("question_id") or "").strip()
    value = (body.get("value") or "").strip()
    who = (body.get("answered_by") or "").strip() or None
    if not qid or not value:
        return JSONResponse({"error": "question_id and value are required"}, status_code=400)
    record_human_answer(store, qid, value, who)
    return {"ok": True, "summary": summary(),
            "answer": store.get_answer(qid), "history": store.history(qid)}


@app.post("/api/accept")
async def api_accept(request: Request):
    """Record an agent-proposed answer as verified, with its citations."""
    body = await request.json()
    qid = str(body.get("question_id") or "").strip()
    if not qid:
        return JSONResponse({"error": "question_id required"}, status_code=400)
    store.set_answer(qid, body.get("value"), "verified_from_docs",
                     confidence=body.get("confidence"),
                     rationale=body.get("rationale", ""), now=now())
    return {"ok": True, "summary": summary()}
