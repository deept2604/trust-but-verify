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
- Offline auto-fill is tuned for precision over recall: 22/66 verified, 42 asked.
  Some survivors are still only adjacent to the question (Q9 is the worst).
- Cross-source detection covers three curated antonym axes (geo redundancy, finding
  status, password rotation) plus cadence/number mismatches. It is not general.
