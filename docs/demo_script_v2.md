# Demo script — Trust But Verify (v2)

**MONEY TALKS · Track 3 · Regodit · 4 minutes · v2 only**

---

## Before you stand up

```bash
cd ~/Desktop/Hackathons/5th\ Sept/trust-but-verify-swami
RESET=1 ./v2/start.sh
```

`RESET=1` matters. Once a conflict has been resolved the agent correctly stops
re-asking it — so without a reset, a second run-through never shows the conflict
the whole demo is built on. Use it before every rehearsal and before the real thing.

Wait for `[3/3] serving on http://localhost:8000`, then **hard-refresh the tab**.

Check the header reads: **143 claims · 18 documents · 54/66 answered · 2 conflicts.**
If conflicts shows 0, you forgot the reset.

Have a second terminal tab open and ready at the repo root.

---

## Beat 0 — the frame (15s)

Say this before touching anything:

> "A customer sends a startup a 66-question security questionnaire. Today someone
> spends a day digging through policies to answer it. The expensive failure isn't a
> blank answer — it's a confident wrong one, because 'yes, we're multi-region' in a
> signed questionnaire is a contractual claim."

## Beat 1 — the header (15s)

> "This read 18 of the company's real documents and pulled out 143 typed claims —
> not chunks, claims. Each one is a property, a value, and the exact sentence it came
> from. 54 of 66 answered. And two places where the company's own documents
> contradict each other."

Don't scroll. Let them read it.

## Beat 2 — the contradiction (75s) ← **this is the demo**

Click the chip: **"Have the findings from the most recent penetration test been remediated?"**

**Stop talking.** Let the reasoning stream — matched property, claims read, sources
disagree. That pause is the whole pitch; narrating over it wastes it.

When the two cards land:

> "The VAPT report says 20 of 20 findings are still open — worst one CVSS 8.1, a
> missing-authentication bug. The SOC 2 report, for the same period, says no
> exceptions noted. The company's own audit contradicts its own penetration test.
>
> A person filling this in picks one and moves on. This refuses. No answer is
> recorded, and both quotes are on screen."

If asked how it found it: *"It's a database query — same property, different value,
different document. Not a rule someone wrote for this case."*

## Beat 3 — memory (45s)

Type into the box:

```
Not remediated. 20 of 20 VAPT findings remain open; the SOC 2 clean opinion predates the current pentest.
```

Hit **Record**. Then **retype the same question** in the composer:

> "Asked again — it doesn't re-litigate. It reuses what I told it."

Then ask a *different* question about the same disagreement:

```
Please provide a copy of your BC/DR policy for review.
```

> "Different question, same underlying disagreement — my decision carries. You settle
> a disagreement once, not once per question."

## Beat 4 — hand them the keyboard (45s)

> "Ask it anything about this company."

If they hesitate, offer these two — both are refusals, which is the point:

- **`Do you conduct vulnerability scans?`** → answers **"The company does not currently
  operate automated vulnerability scanning"**. A grounded *negative*, quoted from
  Regodit's own policy.
- **`Is MFA enabled?`** → the VAPT report says *"Enhance security by implementing MFA"*.
  > "That's a recommendation — evidence MFA is missing. It won't quote a suggestion
  > back at you as proof the control exists."

## Beat 5 — the artefact (45s)

Click **QUESTIONNAIRE** — all 66, grouped by topic, every one tagged.

Then in the second terminal:

```bash
./venv/bin/python v2/run.py
python3 agent/validate_profile.py --profile state/profile.v2.json
```

> "It re-answers all 66 using the decision I just made, writes the real client
> workbook, and then a validator checks every single quote actually appears in a
> source document. Green."

Open the workbook if there's time: `open output/Regodit_Questionnaire_Filled_v2.xlsx`

## Close (20s)

> "Two things make this trustworthy rather than just fast. Every quote is verified to
> exist verbatim in a source document — 22 automated checks assert that, and a
> citation that can't be found fails the build. And when the documents disagree, it
> escalates instead of choosing.
>
> Fast questionnaires aren't the hard part. Questionnaires you'd sign your name to are."

---

## Q&A — the honest answers

| Question | Answer |
|---|---|
| **Which model?** | None today. No API key was available, so it ran on a deterministic backend — pure Python. The Claude path is wired in `agent/llm.py` and `v2/extract.py` and has never executed. Upside: nothing it says was generated; every answer is a sentence lifted from a real document, and the demo can't fail on network. |
| **How does it find contradictions?** | Documents become typed claims once, up front. A contradiction is then a `GROUP BY` — same property, different value, different source. No rule is written per contradiction type, so a new property gets detection for free. |
| **False positives?** | The naive version fired 10 and only ~4 were real. Four fixes: negation ("does not operate multi-region" was being stored as multi-region), refinements (AES-256 vs "yes" is one fact at two resolutions), subject collisions (a 90-day background-check window read as backup retention), and plans-vs-facts. Now 2 conflicts, both real. |
| **Why are 6 still unknown?** | Because no document answers them — they're about *this engagement* ("will you need physical access to our sites?"). Those go to a person. |
| **Could it just answer those?** | Yes, and that's exactly the failure we designed against. |
| **Is it hosted?** | No. It runs locally; there's no server deployment. Code is on GitHub. |
| **Would it work on another company's questionnaire?** | The claim graph would, but ~22 predicates are hand-written and the question cards are curated for these 66. An LLM extractor with an open vocabulary is what generalises it — that's the next thing, not a thing that's done. |
| **What broke while building it?** | Best answer: a missing dependency made 7 questions return "unknown", which is indistinguishable from an honest "the documents don't say". That's the exact failure the product exists to prevent, and we'd written it ourselves. It now fails loudly. |

## If something breaks on stage

- **Header shows 0 conflicts** → you skipped `RESET=1`. Ctrl-C, rerun with it.
- **Page won't load** → check the terminal for `[3/3] serving`. Deps missing? `./venv/bin/pip install -r requirements.txt`
- **A question returns "unknown" unexpectedly** → say *"that's the honest answer — it won't guess"* and move to the next chip. It's never a wrong answer, only a missing one.
- **Total failure** → `./venv/bin/python v2/test_v2.py` runs the 22 checks in the terminal and proves the behaviour without the UI.
