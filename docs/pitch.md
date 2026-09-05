# Trust But Verify — 3–5 min demo script

**MONEY TALKS · Track 3 · Regodit (Trust & Risk) · submission 3:30 PM, 5 Sept 2026**

> Numbers below are from the current full run. Re-check with
> `python3 agent/validate_profile.py` and `python3 demo/run_demo.py` before going up.
> Question numbers marked `[Qn]` are placeholders until the final four are locked.

---

## 1. The one-liner (~20s)

> "Every vendor security questionnaire is answered by a human copying facts out of
> policy documents they half-remember. We built an AI security analyst that reads the
> company's actual documents, answers what it can prove, and — this is the part that
> matters — refuses to answer what it can't."

## 2. Why this is the Regodit problem (~40s)

The track is about **trust and risk in vendor relationships**. The bottleneck isn't
writing answers, it's *defending* them:

- A 66-question questionnaire is a day of work for someone senior, and it recurs for
  every client, every year.
- The expensive failure isn't a blank answer, it's a **confident wrong answer**. "Yes,
  we're multi-region" in a signed questionnaire is a contractual claim.
- Real companies' documents **contradict each other**. The BCP says one thing, the SOC 2
  report says another. Whoever fills the form in picks one, usually without noticing.

So the product goal isn't coverage. It's **coverage you can audit**. Every answer either
carries a verbatim quote and a filename, or it is openly marked as not yet answered.

## 3. What it does (~30s)

Point at the pipeline, don't narrate every step:

> Retrieve from the real corpus → check whether sources disagree → ground the answer in
> a verbatim quote → verify that quote actually exists in the document → ask the human
> only when the documents genuinely don't say → write the real questionnaire back out.

Corpus is the client's actual file set: **277 chunks across 25 files** — 13 policies, the
SOC 2 Type II report, the VAPT report, contracts, infrastructure records, and the network
diagrams (transcribed, since two of them are images and one PDF has no text layer).

Current full run: **52 verified from docs · 11 unknown · 3 conflicts**, zero schema
violations.

## 4. The four demo moments — run in this order

`python3 demo/run_demo.py [Q-verified] [Q-asked] [Q-conflict] [Q-corrected] --pause`

### Moment 1 — Verified, with a citation `[Q1]`
The happy path, shown once and fast. Answer, plus the exact sentence from
`Regodit_information_security_policy_v1.0.docx` and the section it came from.
> "It didn't summarise. That's the sentence, out of that file."

### Moment 2 — It asks, instead of guessing `[Q6]`
A question no document can answer — whether contractors will be used on *this specific
engagement*. Nothing in a policy file can know that.
> "It searched first, found nothing, and only then asked. And it asks once — the answer
> is remembered for every future questionnaire."

### Moment 3 — Two documents disagree `[Q41]`  ← **the moment that wins it**
BCP/DR plan says recovery can use an alternate AWS region. The BC/DR policy says
production is single-region, zonal recovery only. Both quotes on screen, side by side.
> "A person filling this in picks one and moves on. We refuse. This answer is withheld
> and escalated, because getting this wrong is a contractual claim about resilience."

### Moment 4 — A human corrects it, and it sticks `[Q20]`
The user overrides an answer; the prior version stays attached as history.
> "Correcting it doesn't overwrite the record — the old answer, the new answer, and who
> changed it all stay in the audit trail."

**Then show the artefact.** Open `output/Regodit_Questionnaire_Filled.xlsx` — the real
client workbook, all 66 rows filled, evidence column populated, tags in place. Not a
dashboard. The actual deliverable a compliance team hands over.

## 5. The close (~25s)

> "Two things make this trustworthy rather than just fast.
>
> **The grounding is verified, not asserted.** Every quote is checked to exist verbatim in
> the source corpus — we re-check it independently before every demo with a QA script, and
> a citation that can't be found in a document is treated as a failure, not a warning.
>
> **And every step is traced.** The whole interview runs under PRISM tracing — retrieval,
> grounding, conflict detection, each question asked — so you can audit not just the
> answer, but how the agent arrived at it.
>
> Fast questionnaires aren't the hard part. Questionnaires you'd sign your name to are."

---

## Q&A prep — the honest answers

| Likely question | Answer |
|---|---|
| "What if it hallucinates a quote?" | It can't ship one. Quotes are checked verbatim against the corpus; `agent/validate_profile.py` re-verifies all of them and fails the build if any quote isn't found. |
| "Why are 11 still unknown?" | Because the documents genuinely don't answer them — engagement-specific questions like "will you need physical access to our sites". 8 of the 66 cards are marked upfront as unanswerable from documents. |
| "Could it just answer those too?" | Yes, and that's exactly the failure mode we designed against. |
| "Is the 3-conflict count real?" | Yes — all 3 are true positives, verified by hand. |
| "What's not done?" | Q52 has no question text in the client's own workbook. The diagrams are labelled by the client as illustrative templates, so we cite them as existing but not as proof of the deployed configuration. |

## Pre-flight checklist

```bash
git pull
python3 agent/validate_profile.py          # must print PASS
python3 demo/run_demo.py --pause           # rehearse the four
python3 agent/export_questionnaire.py      # regenerate the workbook, then open it
```

If `validate_profile.py` reports a **BLOCKER**, do not demo that question — an unresolved
conflict silently exports as "Unknown", which undercuts Moment 3.
