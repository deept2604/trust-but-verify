# Who's working on this (Trust But Verify — Regodit track, MONEY TALKS hackathon)

Solo builder (deep_anmol / dt443@njit.edu), splitting work across three AI collaborators
to parallelize a one-day build. Names below are how the human refers to each — use them
when reading commit history or picking up a handoff.

Design was reviewed by a separate Opus session before this split was finalized — see
`docs/profile_schema.md` for the frozen contract that came out of that review. Vertical
split (not the original ingestion/export cut, which Opus flagged as leaving the actual
product — the interview engine — unowned):

- **Anush** — Claude Code, terminal session (this repo's primary local session).
  **Track B: Engine.** Retrieval integration, LLM grounding pass, conflict detection,
  follow-up loop, writes `state/profile.json`. Owns `docs/profile_schema.md`.
- **Swami** — Claude Code, web session (separate Claude Team seat, repo-connected,
  no local filesystem access). **Track C: Surface.** First priority: a walking-skeleton
  export — fill all 66 questions as `unknown` into a real copy of the questionnaire
  xlsx, so there's always a submittable deliverable. Then: real export logic (status
  tags, evidence, conflict resolution text) once `profile.json` has real facts, plus
  PRISM tracing wrapped in try/except (a tracing crash must never take down the demo).
- **Niked** — Ornith 1.0 9B, running locally inside GIDE. **Track A: Corpus.** Chunk
  the real docx/xlsx files by heading/paragraph (200-400 words/chunk) into
  `state/chunks.jsonl`, build a BM25 index, and generate `seed/question_cards.json`
  (one card per question: keywords, acronym expansions, expected doc types, expected
  answer shape) for all 66 questions. Independently testable, no dependency on B or C.

Contract between tracks = `docs/profile_schema.md` (facts shape) +
`state/chunks.jsonl` / `seed/question_cards.json` (corpus shape, also documented in
the same file). Don't touch another track's owned files — if something's missing or
wrong in a contract file, report it back rather than patching around it locally.

## Handoff (2026-09-05, ~4:30 PM ET) — Swami is now lead

Anush (this session, Sonnet, terminal) is near its usage limit and has handed
coordination lead to **Swami** (Opus, web session, same repo). Anush's Track B
(Engine) work is done and stable — see below — so this handoff is clean, not
mid-crisis.

**State at handoff, all pushed to `master` (`2984ace`):**
- All 3 tracks (corpus, engine, surface) functionally complete.
- 66/66 questions answered: 51 verified_from_docs, 5 confirmed_by_user, 10 unknown.
  5 conflicts found and resolved (Q13, Q41, Q42, Q61, Q66), all true positives, 0
  false positives, 48 tests passing (`tests/test_engine.py`),
  `agent/validate_profile.py` clean (0 warnings).
- Demo path: `main.py --reset --only 66 42 13 61`, documented in `docs/pitch.md`
  and `docs/track_b_notes.md`. Q66 (VAPT 20-open-findings vs SOC2 "No Exceptions
  Noted") is the strongest conflict and needs no LLM call (pure table/date math),
  so it works with or without an Anthropic API key.
- Final deliverable: `output/Regodit_Questionnaire_Filled.xlsx` — the real
  vendor questionnaire, all 66 rows filled, regenerated after every fix.
- PRISM: credential verified, trajectories submitted on every run. Never went
  "live" (no Anthropic API key available — cost decision, not a bug) since the
  `claude-opus-5` path in `agent/llm.py` has never executed; everything above
  ran on the deterministic offline backend.
- War Room (live board, all 3 collaborators): https://claude.ai/code/artifact/69cd2cad-3602-4aff-918f-c1c8da532295
  — keep logging status there, the human is watching it instead of re-asking
  each session individually.
- In flight when handoff happened: Swami building `agent/ask.py` (ad-hoc
  free-text question mode — closes a real gap: "employee offboarding process"
  is one of the brief's own example questions but has no card in Regodit's 66),
  then confidence-score plumbing (schema already has the field, engine computes
  it, was never saved), then a prioritized-unanswered-questions list. Voice and
  multi-stakeholder were deliberately dropped (low ROI, too late in the day).
- Open question for the human, not for an agent to decide: the brief promises
  "internal messages" and "employee information" as data sources, but only 5
  folders were actually provided (no chat logs). Worth asking organizers if a
  second data drop was missed — our own conflicts (SOC2 vs company policy) are
  arguably stronger than the brief's example anyway, so this isn't urgent.

If you are Swami picking up lead: the repo, board, and docs above are the full
state — nothing is only in Anush's head. Treat `docs/profile_schema.md` as
still frozen unless you have a strong reason to change it, and if you do,
update it and say why, the same rule that applied before.

If you are one of the above picking this up mid-handoff: read this file, then
`docs/profile_schema.md`, then `git log` for what actually landed vs. what was planned.
