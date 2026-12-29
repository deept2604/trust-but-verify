# Trust But Verify

An AI security analyst that fills in a vendor security questionnaire from a company's own documents, and refuses to answer what it cannot prove.

Built in one day for **MONEY TALKS** (AI x Finance Hackathon, September 5, 2026), in the **Regodit: Trust and Risk** track.

## The problem

When a company sells to a larger customer, the customer sends a security questionnaire. Someone senior spends a day copying answers out of policies, audit reports and contracts. Two things go wrong:

1. **A confident wrong answer is worse than a blank.** "Yes, we are multi-region" in a signed questionnaire is a contractual claim.
2. **A company's documents contradict each other.** The recovery plan says one thing and the audit report says another. Whoever fills in the form picks one, usually without noticing.

So the goal here is not coverage. It is coverage that can be checked.

## What it does

For each of the 66 questions in the questionnaire, the analyst:

1. Searches the company's documents first.
2. Answers only when it can attach a word-for-word quote and the file it came from.
3. Checks that the quote really appears in the document. An answer whose quote is not found is thrown away, not repaired.
4. Flags a conflict when two sources disagree, and shows both sides instead of choosing one.
5. Asks a person only when the documents do not say, records who answered, and never asks the same question twice.
6. Writes everything back into a copy of the real questionnaire workbook.

Every row in the exported workbook carries exactly one status:

| Status | Meaning |
| --- | --- |
| Verified from company docs | Found in a document, with the quote and source in the evidence column |
| Confirmed by user | The documents did not say, or disagreed, so a person answered |
| Unknown - needs confirmation | Neither the documents nor a person has answered yet |

## What it found on the sample documents

The numbers below come from running the code in this repository on the sample document set (277 passages from 25 source files).

| | Version 1 (question by question) | Version 2 (claim graph) |
| --- | --- | --- |
| Verified from documents | 51 | 54 |
| Answered by a person | 5 | 0 (not run interactively) |
| Unknown | 10 | 6 |
| Withheld because sources disagree | 0 open (5 found and resolved) | 6 |

The five conflicts version 1 found:

1. **Q41, disaster recovery.** The recovery plan says to restore to another AWS region. The continuity policy says production runs in a single cloud region and recovers within it.
2. **Q42, backups.** The audit report describes backups with cross-region replication. The same continuity policy describes a single region.
3. **Q61, passwords.** The password policy and the audit report disagree on password rotation.
4. **Q13.** A person's answer contradicted the HR policy.
5. **Q66, penetration test findings.** The audit report gives a clean opinion, but the penetration test report lists 20 of 20 findings still open. The worst is rated High (CVSS 8.1), and the company's own policy says High findings are fixed within 30 days. No single sentence in the documents states that gap. It is computed from the findings table, the policy and the report date.

## How it works

There are two engines in this repository. Version 2 was built the same day, after version 1 showed where the first design was weak.

### Version 1: question by question (`agent/`, `main.py`)

For each question the loop in `agent/interview.py` runs these steps in order:

1. Skip the question if it already has an answer.
2. Retrieve passages with BM25 ranking (`agent/retriever.py`). The ranking score is used only to order passages. It never fills in an answer.
3. Check the findings table against policy deadlines (`agent/findings.py`).
4. Check whether different documents disagree (`agent/conflicts.py`).
5. Ground the answer in a quote and verify the quote word for word (`agent/grounding.py`).
6. Otherwise ask a person. Each question declares the shape its answer must take, and vague answers get a follow-up until they fit (`agent/shapes.py`).
7. Check the person's answer against the documents.
8. Save the fact to `state/profile.json` (`agent/profile_store.py`).

Its limit: every new kind of contradiction needed new hand-written rules.

### Version 2: claim graph (`v2/`)

Version 2 reads the documents once and turns the text into typed claims stored in SQLite (`v2/store.py`): subject, property, value, quote and source. On the sample set that gives 143 claims, and every one keeps a quote that appears word for word in the source.

1. **Finding contradictions** becomes one grouped query over the claim table. Adding a new property is a few lines in a table in `v2/extract.py`, with no new conflict code.
2. **Answering** is a lookup plus a decision (`v2/answer.py`): if the claims disagree, withhold and show both sides; if a person has settled it, use their answer; if one supported value exists, answer and cite it; otherwise say unknown.
3. **Plans are not facts.** A recommendation to add a control, or a statement of intent, is excluded before anything is offered as an answer.
4. **Tables are parsed as tables** (`v2/structured.py`), so a findings table is read row by row and not split as if it were a paragraph.

### Language models are optional

Everything above runs with no API key and no network, using rule-based extraction and matching. That is the path the tests and the numbers in this README use.

1. Version 1 can use the Anthropic API for the grounding step when `ANTHROPIC_API_KEY` is set (`agent/llm.py`). The quote check still applies to whatever the model returns.
2. Version 2 can add open-vocabulary claims through Groq with `python -m v2.ingest --llm` and `GROQ_API_KEY` (`v2/llm_extract.py`). A model's claim is kept only if its quote appears word for word in the documents.
3. Run tracing to PRISM is optional (`trace/tracer.py`, keys in `.env.example`). Every step is always written to a local log first, and tracing can never stop a run.

## Run it

Tested with Python 3.12 on macOS.

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

**Web app (version 2).** Builds the claim graph, answers the 66 questions and opens the page at `http://localhost:8000`:

```bash
./v2/start.sh
```

**Ask one question in the terminal:**

```bash
./venv/bin/python -m agent.ask --offline "Do you have an employee offboarding process?"
```

**See the current profile and the conflicts found:**

```bash
./venv/bin/python main.py --status
```

**See what is still open, most costly first:**

```bash
./venv/bin/python -m agent.next_questions
```

**Write the filled questionnaire** to `output/Regodit_Questionnaire_Filled.xlsx`:

```bash
./venv/bin/python agent/export_questionnaire.py
```

**Run the interview yourself (version 1).** Questions that already have an answer are skipped, so on the saved profile it only asks what is still open:

```bash
./venv/bin/python main.py --offline
```

`main.py --reset` empties `state/profile.json`, which holds the finished 66-question run. To rehearse the conflict questions without losing it, use `demo/stage.sh`, which saves the profile first and puts it back afterwards.

## Tests

```bash
./venv/bin/python tests/test_engine.py
./venv/bin/python v2/test_v2.py
```

1. `tests/test_engine.py` (51 checks): quote verification, answer shapes, the profile format, and conflict detection on the sample documents, including cases that must not raise a conflict.
2. `v2/test_v2.py` (22 checks): every stored quote is word for word in the documents, negations are not turned into their opposite, plans are not treated as facts, contested questions are withheld, an out-of-scope question comes back as unknown, and a corrected answer keeps its earlier version.

Both pass on the sample set. `agent/validate_profile.py` checks the saved profile against the format in `docs/profile_schema.md` before an export.

## What is in this repository

| Path | What it holds |
| --- | --- |
| `main.py`, `agent/` | Version 1 engine, ad-hoc questions, export, validation |
| `v2/` | Version 2 claim graph, web server and page |
| `corpus/`, `tools/` | Scripts that split the documents into passages and build the question cards |
| `trace/` | Local run log and optional PRISM tracing |
| `tests/`, `v2/test_v2.py` | Test suites |
| `demo/` | Display script and the safe rehearsal runner |
| `docs/` | Profile format, pitch and demo scripts, and notes on how the build was split |
| `Files By Regodit/` | The sample documents and the blank questionnaire |
| `state/`, `seed/` | Passages, question cards and saved profiles built from the sample documents |
| `output/` | The filled questionnaires |

## About the sample documents

The files in `Files By Regodit/` are sample documents the track sponsor gave to hackathon participants: policies, a SOC 2 report, a penetration test report, contract templates and infrastructure records. They are test material for the challenge. The conflicts described above are in those sample files.

## Limits

1. It has been run on one document set and one questionnaire. Nothing here shows how it does on another company's documents.
2. The rule-based extractor knows a fixed list of properties. A question outside that list comes back as unknown unless a language model is switched on.
3. Version 2's six withheld questions are waiting for a person. They are not answers.
4. It is a one-day hackathon build. There is no sign-in, no user accounts and no deployment.

## How it was built

I built this solo in one day, directing AI coding assistants and splitting the work across three of them: one on the documents and question cards, one on the engine, and one on the export. `docs/team.md` and `docs/profile_schema.md` record that split and the fixed file format the three parts agreed on.

## License

The code is released under the MIT License (see `LICENSE`). The license covers the code only. The sample documents in `Files By Regodit/`, and the files built from them in `state/`, `seed/` and `output/`, belong to the track sponsor.
