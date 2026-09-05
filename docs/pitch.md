# Trust But Verify — 3–5 min demo script

**MONEY TALKS · Track 3 · Regodit (Trust & Risk) · submission 3:30 PM, 5 Sept 2026**

> Re-check with `python3 agent/validate_profile.py` and `python3 demo/run_demo.py`
> before going up.
>
> **State check first.** `state/profile.json` currently holds the engine's 3-question
> rehearsal (Q42 / Q13 / Q61 — `main.py --reset --only 42 13 61`), not the full pass.
> The 52/11/3 figures below come from the full 66-question run. Whichever you show,
> make the profile match the claim: run the full pass before quoting corpus-wide
> numbers or regenerating the export, or the workbook regresses to 3 answered rows.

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

## 4. The demo moments — run in this order

```bash
python3 demo/run_demo.py --pause          # the rehearsed three: 42, 13, 61
python3 demo/run_demo.py 1 6 --pause      # moments 1 and 2, needs a full run first
```

### Moment 1 — Verified, with a citation `[Q1, needs full run]`
The happy path, shown once and fast. Answer, plus the exact sentence from
`Regodit_information_security_policy_v1.0.docx` and the section it came from.
> "It didn't summarise. That's the sentence, out of that file."

### Moment 2 — It asks, instead of guessing `[Q6, needs full run]`
A question no document can answer — whether contractors will be used on *this specific
engagement*. Nothing in a policy file can know that.
> "It searched first, found nothing, and only then asked. And it asks once — the answer
> is remembered for every future questionnaire."

### Moment 3 — Two documents disagree — **Q42**  ← **the moment that wins it**
The SOC 2 report claims "automated RDS backups with 35-day retention and **cross-region
replication**". The company's own BC/DR policy says production "runs in a **single cloud
region**", zonal recovery only. Both quotes on screen, side by side.
> "The SOC 2 report asserts a control the company's own policy disclaims. A person
> filling this in picks one and moves on. We refuse — this is withheld and escalated,
> because getting it wrong is a contractual claim about resilience."

Then the human answers, and the resolution is recorded with both original quotes intact.

### Moment 4 — The agent corrects the *human* — **Q13**
The user answers "No, we do not". The HR policy says training "is repeated annually".
The agent catches the contradiction and pushes back; the user accepts and the answer
becomes "Yes — annual role-based training, I was wrong". The prior answer stays in history.
> "This is the direction people don't expect. It doesn't just take dictation — it checks
> the human against the documents too, and the whole exchange stays in the audit trail."

### Bonus if there's time — **Q61**
Password rotation: the secrets policy follows NIST SP 800-63B and deliberately does *not*
rotate; the SOC 2 report reads as enforcing composition rules. Resolved to the policy.

**Then show the artefact.** Open `output/Regodit_Questionnaire_Filled.xlsx` — the real
client workbook, all 66 rows filled, evidence column populated, tags in place. Not a
dashboard. The actual deliverable a compliance team hands over.

## 4b. If a judge asks their own question (~20s, keep it ready)

```bash
python3 agent/ask.py --offline "Do you have an employee offboarding process?"
python3 agent/ask.py --offline                 # interactive, let them type
```

All seven of the brief's example questions resolve. Two are worth inviting:

- **"Do you conduct vulnerability scans?"** answers *"The company does not
  currently operate automated vulnerability scanning"* - a grounded **negative**,
  quoted from Regodit's own policy.
- **"Is MFA enabled?"** the VAPT report says *"Enhance security by implementing
  multi-factor authentication"*. That is a recommendation, i.e. evidence MFA is
  missing - so the analyst refuses to cite it as confirmation and looks further.
  > "It won't quote a recommendation back at you as proof the control exists."

And the triage list, which is the answer to "so what do I do with 10 unknowns?":

```bash
python3 agent/next_questions.py --top 5
```

> "Ranked by what the gap costs, not by question number. Two of these gate whole
> sections, and this one already has a candidate answer waiting for a human to
> confirm."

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
| "Is the conflict count real?" | Yes — 5 found, all true positives, 0 false positives, verified by hand. |
| "Do you score confidence?" | Yes, on every doc-derived answer, and it's in the export. Coarse (0.75/0.85/0.95) because the offline backend scores discretely — we'd rather be honest than falsely precise. |
| "Can several people fill this in?" | `--as "Jane Doe, IT Manager"` attributes every answer that person gives, so you can see who said what. |
| "What's not done?" | Q52 has no question text in the client's own workbook. The diagrams are labelled by the client as illustrative templates, so we cite them as existing but not as proof of the deployed configuration. |

## Pre-flight checklist

```bash
git pull
python3 agent/validate_profile.py          # must print PASS
python3 demo/run_demo.py --pause           # rehearse the beats
python3 agent/next_questions.py --top 5    # the triage list
python3 agent/export_questionnaire.py      # regenerate the workbook, then open it

# ask.py and main.py need the deps; validate/demo/next_questions are stdlib-only
./venv/bin/python agent/ask.py --offline "Is MFA enabled?"
```

If `validate_profile.py` reports a **BLOCKER**, do not demo that question — an unresolved
conflict silently exports as "Unknown", which undercuts Moment 3.
