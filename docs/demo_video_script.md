# Synthesia script — Trust But Verify (2 min 30 s)

Every figure below is real and reproducible: `./venv/bin/python v2/test_v2.py`.

**How to use this:** one Synthesia scene per block. Paste the **SAY** text into the
scene's script box; drop the screen recording described in **SHOW** onto that scene
as background media, with the avatar in a corner circle (or hidden where noted).

**Voice/avatar settings:** professional, measured pace, British or American English.
Do *not* pick an upbeat "explainer" voice — the subject is audit and risk, and a
salesy read undercuts it.

**Numbers are spelled for speech.** Leave them as written or the TTS will mangle them.

---

## Scene 1 — Hook · 12s
**SHOW:** Avatar full frame. Plain background.
**SAY:**
> A large enterprise sends your startup a security questionnaire. Sixty six questions.
> The answers are scattered across your policies, your audit reports, your contracts.
> Today, a senior engineer loses a day to it.

## Scene 2 — The real problem · 16s
**SHOW:** Avatar, with a text overlay appearing: **"the expensive failure is a confident wrong answer"**
**SAY:**
> But the expensive failure isn't a blank answer. It's a confident wrong one.
> Writing "yes, we are multi region" into a signed questionnaire is a contractual claim.
> And real companies' documents contradict each other more often than anyone admits.

## Scene 3 — What we built · 18s
**SHOW:** Screen recording — the app at `localhost:8000`, header visible, slow scroll down the Questionnaire tab.
**SAY:**
> So we built an A I security analyst that reads the company's own documents first.
> It pulled one hundred and forty three structured claims out of eighteen real files.
> Every claim is a property, a value, and the exact sentence it came from.

## Scene 4 — The contradiction · 30s  ← **the one that matters**
**SHOW:** Screen recording — click the chip *"Have the findings from the most recent penetration test been remediated?"*. Let the reasoning steps stream on screen. **Avatar hidden or very small.** Do not cut the streaming short.
**SAY:**
> Watch it work. It matches the property, reads the claims, and then stops.
> The penetration test report says twenty of twenty findings are still open.
> Worst one, C V S S eight point one, a missing authentication bug.
> The S O C two report, for the same period, says no exceptions noted.
> The company's own audit contradicts its own penetration test. So it refuses to answer.

## Scene 5 — Why that is hard · 14s
**SHOW:** Zoom on the two conflict cards side by side, quotes visible.
**SAY:**
> It isn't pattern matching for this case. Documents become typed claims once.
> A contradiction is then just a query: same property, different value, different source.
> Any new property gets contradiction detection for free.

## Scene 6 — The human decides, once · 22s
**SHOW:** Screen recording — type the resolution, click **Record**, then retype the same question and show it recalled; then ask *"Please provide a copy of your BC/DR policy for review."* and show the same recorded answer reused.
**SAY:**
> A person makes the call, and that decision is recorded with both original quotes
> kept as the audit trail. Ask again, and it doesn't re-litigate.
> Ask a different question about the same disagreement, and your decision carries.
> You settle it once, not once per question.

## Scene 7 — It refuses to guess · 20s
**SHOW:** Screen recording — ask **"Is MFA enabled?"** and let the refusal render.
**SAY:**
> Here is the behaviour we care most about. Asked whether M F A is enabled,
> it finds a line in the penetration test recommending that M F A be implemented.
> That's a recommendation. It's evidence the control is missing.
> So it will not quote it back at you as proof that the control exists.

## Scene 8 — The deliverable · 18s
**SHOW:** Screen recording — terminal running `./venv/bin/python v2/run.py` then `python3 agent/validate_profile.py --profile state/profile.v2.json` showing **PASS**, then the filled Excel workbook opening.
**SAY:**
> It writes the real client workbook. Sixty six rows, every answer tagged,
> every citation carrying its file and section.
> Then a validator checks that every quote actually exists in a source document.

## Scene 9 — Close · 20s
**SHOW:** Avatar full frame. Final text overlay: **"Trust But Verify"**
**SAY:**
> Two things make this trustworthy rather than just fast.
> Every quote is verified word for word against a real document, and a citation
> that can't be found fails the build. Twenty two automated checks enforce that.
> And when the documents disagree, it escalates instead of choosing.
> Fast questionnaires aren't the hard part. Questionnaires you'd sign your name to are.

---

## Screen recordings to capture first

Record these before touching Synthesia. Reset between takes:

```bash
RESET=1 ./v2/start.sh          # RESET matters - see below
```

| Clip | Length | What to capture |
|---|---|---|
| A | 15s | Header, then slow scroll of the Questionnaire tab |
| B | 25s | The findings question — full streaming, uncut |
| C | 8s  | Zoom on the two conflict cards |
| D | 20s | Record a resolution, re-ask, then ask the BC/DR question |
| E | 15s | Ask "Is MFA enabled?" and let the refusal land |
| F | 15s | Terminal: run, validate to PASS, open the workbook |

**Always start with `RESET=1`.** Once a conflict is resolved the agent correctly stops
re-asking it — so without a reset, a second take shows no conflict at all and clip B
is dead. Check the header reads **two conflicts** before you hit record.

Record at 1920 by 1080, browser zoom at 100 percent, and hide your bookmarks bar.

---

## Two lines to have ready if judges ask

**"Which model?"**
> The pipeline is model-agnostic and the demo runs fully deterministic, which is why
> nothing you saw was generated — every answer is a sentence lifted from a real
> document. There's also an open-vocabulary L L M extractor behind a flag. Either way
> the model only proposes; every quote is verified verbatim before it can be cited.

**"Would it work on another company?"**
> The claim graph would. The predicate library is hand-written today, and an
> open-vocabulary extractor is what generalises it. That part is built, not finished.
