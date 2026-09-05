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

If you are one of the above picking this up mid-handoff: read this file, then
`docs/profile_schema.md`, then `git log` for what actually landed vs. what was planned.
