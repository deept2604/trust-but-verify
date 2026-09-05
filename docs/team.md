# Who's working on this (Trust But Verify — Regodit track, MONEY TALKS hackathon)

Solo builder (deep_anmol / dt443@njit.edu), splitting work across three AI collaborators
to parallelize a one-day build. Names below are how the human refers to each — use them
when reading commit history or picking up a handoff.

- **Anush** — Claude Code, terminal session (this repo's primary local session). Owns
  core agent logic: `agent/`, `trace/`, `main.py`, seed-data ingestion from
  `Files By Regodit/`. Source of truth for `docs/profile_schema.md`.
- **Swami** — Claude Code, web session (separate Claude Team seat, repo-connected,
  no local filesystem access). Owns questionnaire export: reads `state/profile.json`,
  writes the filled real vendor questionnaire under `output/`. Must not edit `agent/`,
  `trace/`, or `main.py` — read `docs/profile_schema.md` as the fixed interface instead
  of touching Anush's code.
- **Niked** — Ornith 1.0 9B, running locally inside GIDE (VS Code fork, mandatory
  hackathon tool). Used for small, well-scoped, isolated tasks assigned directly in
  GIDE's chat — not for core architecture decisions.

If you are one of the above picking this up mid-handoff: read this file, then
`docs/profile_schema.md`, then `git log` for what actually landed vs. what was planned.
