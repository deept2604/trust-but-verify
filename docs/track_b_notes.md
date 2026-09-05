# Track B (Engine) — status, and what the other tracks need to know

## What runs today

```bash
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
./.venv/bin/python tools/build_stub_corpus.py     # only until Track A lands
./.venv/bin/python main.py --offline --only 41 20 61   # the rehearsed demo path
./.venv/bin/python main.py --status                    # summary + open conflicts
./.venv/bin/python tests/test_engine.py                # 27 checks
```

Pipeline per question: BM25 retrieve (source-diverse) -> cross-source conflict check ->
ground -> **verbatim quote check** -> ask the user if unresolved -> shape-validated
follow-ups -> doc-vs-user conflict check -> write `state/profile.json`.

## Running against Track A's real corpus (as of this commit)

`state/chunks.jsonl` + `seed/question_cards.json` **have landed and are what runs
now** — the stub is only a fallback. Full 66-question pass on the real corpus:

| | |
|---|---|
| verified_from_docs | 51 |
| unknown (asked, user said don't know) | 11 |
| conflict (awaiting a human) | 4 |
| conflicts detected, all true positives | 4 / 66 (all resolved in the committed profile) |
| schema violations | 0 |

Two bugs the real corpus exposed that the stub never would have, both now fixed:

- **Phrase keywords.** The contract lets `keywords` hold phrases and Track A's cards
  use them ("disaster recovery"); the stub used bare words. Matching is a substring
  test, so phrases matched nothing and conflict detection silently switched off.
- **Fractional thresholds.** Scores were fractions of the term list, so the same
  sentence scored 0.44 against a stub card and 0.07 against the richer real card for
  the same question. All thresholds are now absolute counts of matched terms.

## Corpus: stub vs real  (FOR NIKED / TRACK A)

The engine reads `state/chunks.jsonl` and `seed/question_cards.json` — your files —
and falls back to `state/chunks.stub.jsonl` / `seed/question_cards.stub.json` when
they're absent. **Drop your files in and re-run; no code change.** `main.py` prints
which source won on every run. I did not touch your two contract paths.

Three things the stub had to solve that your version will hit too:

1. **Split oversized blocks.** A docx table arrives as one block. The SOC 2 control
   matrix came out as a single **6,930-word** chunk — it breaks the 200-400 word
   contract, buries its keywords under BM25 length normalisation, and is useless as
   a quotable citation. Hard-split on row/sentence boundaries.
2. **Repair mojibake at ingest.** `VAPT Report 01.docx` genuinely contains
   `applicationâ€™s` (UTF-8 read as cp1252). Repair it in the chunker — quotes are
   matched verbatim against chunk text, so chunk and quote must agree, and this text
   ends up in the delivered questionnaire.
3. **Cards need synonyms, not just question words.** Questionnaire wording rarely
   matches policy wording ("background checks" vs "pre-employment screening"). The
   `keywords` list is what makes or breaks retrieval; `expected_answer_shape` drives
   the follow-up loop, so get those two right ahead of the rest.

## For Swami / Track C (export)

- `state/profile.json` is populated for all 66 ids and schema-validated.
- `status: "conflict"` still appears (2 today) — that is the documented internal
  state. Per the schema doc, export it as **Unknown - needs confirmation**. It only
  becomes `confirmed_by_user` once a human resolves it in the loop.
- Evidence entries are always `{source, section, quote}`; `quote` is verbatim from
  the source document and safe to paste into the "Source of information / Evidence"
  column.
- `history` holds prior versions oldest-first — useful if you want to show a
  correction trail.

## Known-rough (honest list)

- **No Anthropic credential in my environment**, so the `claude-opus-5` path in
  `agent/llm.py` is written but **never executed**. Everything verified here ran on
  the deterministic offline backend. Set `ANTHROPIC_API_KEY` and drop `--offline` to
  use the real one — expect the auto-fill rate and answer quality to jump, and
  re-check the quote gate at that point.
- Cross-source detection covers two curated antonym axes (geo redundancy, password
  rotation) plus cadence/number mismatches. It is not general.
- I removed a regex-over-prose `finding_status` (open vs remediated) axis — it
  produced only false positives, because it cannot tell a policy describing a
  remediation *process* from a *status claim* about real findings. **That conflict
  is now caught properly** by parsing the findings table as rows instead
  (`agent/findings.py`); see below.
- Offline auto-fill precision is roughly 3-in-4 on a manual spot check; Q37 and Q66
  quote adjacent material rather than answering. The `claude-opus-5` path should
  close most of that, and is exactly the thing I could not run.

## Structured findings check (`agent/findings.py`)

A findings table is not prose — it is a table with a status column — so it is
parsed as rows rather than matched with regex. Over the real corpus this yields
20 findings, all `Open`, worst `#1 Missing Authentication Throughout the
Application, CVSS 8.1, High`; the remediation SLAs (Critical 7 / High 30 /
Medium 90 / Low best-effort) and the report delivery date (2025-11-05) are read
out of the documents too — nothing is hardcoded, so the numbers move if Regodit
edits the policy.

Claim quotes are the **verbatim** lines the numbers were read from (the table row,
the policy's own SLA line), not summaries — `agent/validate_profile.py` checks every
evidence quote against `chunks.jsonl` and rejects a paraphrase.

`conflicts.findings_status()` then reports two independent contradictions:
findings still open past the window the company's own policy commits to
(date arithmetic against the report's own date), and a different document
asserting those findings were remediated. It makes **no LLM call**, so it
behaves identically with or without a credential.

It is deliberately narrow — it fires on Q66 and nothing else across the 66.
Q40 ("what are the documented remediation timelines") asks about the policy,
not about whether anything was fixed, and is excluded by test.

## Rehearsed demo path (verified working on the real corpus)

```bash
./.venv/bin/python main.py --reset --only 66 42 13 61
```

Four beats, in order — `--only` preserves the order you give:

0. **Q66** the strongest one, and it needs no model at all: *"VAPT Report 01.docx
   lists 20 of 20 findings still Open (worst: #1 Missing Authentication Throughout
   the Application, CVSS 8.1, High); 5 of them are past the remediation window the
   company's own policy commits to — High findings within 30 days, and 304 days
   have passed since the report was delivered on 2025-11-05; the SOC 2 report
   nonetheless reports findings as remediated / no exceptions noted."*

1. **Q42** cross-source conflict. SOC 2 claims "automated RDS backups with 35-day
   retention and **cross-region replication**"; the BC/DR policy says the production
   environment "runs in a **single cloud region** ... recovery approach is zonal".
   The SOC 2 report asserts a control the company's own policy disclaims.
2. **Q13** doc-vs-user conflict. Answer "No, we do not" — the HR policy says training
   "is repeated annually". Fires on demand, which is what you want on stage.
3. **Q61** cross-source conflict. SOC 2: "password complexity standards are
   implemented ... No Exceptions Noted". Password policy: "Consistent with NIST SP
   800-63B, passwords are changed only on evidence or suspicion of compromise" —
   NIST 800-63B specifically discourages composition rules.

Then `main.py --status` for the tally, and `state/trace_log.jsonl` for the trace.
