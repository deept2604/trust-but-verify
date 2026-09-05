# Pitch deck + live demo — word for word

**2 min 45 s · Trust But Verify · MONEY TALKS Track 3 (Regodit)**

Read the **SAY** lines as written. **DO** lines are exactly where to click.
`[pause]` means stop talking and let the screen work — those pauses are the demo.

---

## SETUP — before you are called up

```bash
cd ~/Desktop/Hackathons/5th\ Sept/trust-but-verify-swami
RESET=1 ./v2/start.sh
```

Wait for `[3/3] serving`, then **hard-refresh** the browser tab.

**Verify the header reads:** `143 CLAIMS · 18 DOCUMENTS · 54/66 ANSWERED · 2 CONFLICTS`

If CONFLICTS shows **0**, you skipped `RESET=1`. Ctrl-C and rerun — without it
the demo has nothing to show.

Browser at 100% zoom. Bookmarks bar hidden. Second terminal tab open at the repo root.

---

## 1 · THE PROBLEM — 25s
**DO:** Stand away from the laptop. Screen shows the app, untouched.

**SAY:**
> A large enterprise sends your startup a security questionnaire. Sixty-six questions.
> Is MFA enabled. Where is customer data stored. Do you encrypt at rest.
>
> The answers are scattered across policies, audit reports, contracts, and people's heads.
> Today a senior engineer loses a day to it — and does it again for the next customer.
>
> But the expensive failure isn't a blank answer. It's a confident wrong one.
> "Yes, we're multi-region" in a signed questionnaire is a contractual claim.

---

## 2 · WHAT IT IS — 20s
**DO:** Point at the header. Don't click anything yet.

**SAY:**
> So we built an AI security analyst that reads the company's own documents first.
>
> It pulled a hundred and forty-three structured claims out of eighteen real files —
> policies, the SOC 2 report, the penetration test, contracts, even the network diagrams.
> Each claim is a property, a value, and the exact sentence it came from.
>
> Fifty-four of sixty-six answered. And two places where this company's own documents
> contradict each other.

---

## 3 · THE CONTRADICTION — 45s ← **the whole pitch**
**DO:** Click the first chip under the chat box:
**"Have the findings from the most recent penetration test been remediated?"**

**SAY (as steps stream):**
> Watch it work. It matches the property, reads the claims, and then it stops.

`[pause — let all four steps finish. Do not talk over this.]`

**DO:** Point at the two cards side by side.

**SAY:**
> The penetration test says twenty of twenty findings are still open. The worst is
> CVSS eight-point-one — missing authentication, exposing sensitive data.
>
> The SOC 2 report, covering the same period, says "no exceptions noted."
>
> The company's own audit contradicts its own penetration test. A person filling this
> form in picks one and moves on. This refuses. No answer recorded, both quotes on screen.

**If asked how it found it:**
> Documents become typed claims once, up front. A contradiction is then a database
> query — same property, different value, different source. Nobody wrote a rule for
> this case, so any new property gets contradiction detection for free.

---

## 4 · THE HUMAN DECIDES, ONCE — 35s
**DO:** Click into the **"You decide"** box under the two cards. Type:

```
Not remediated. Twenty of twenty findings remain open; the SOC 2 opinion predates this pentest.
```

**DO:** Click **Record**.

**SAY:**
> A person makes the call. It's recorded, and both original quotes stay attached as
> the audit trail.

**DO:** Click the same chip again — *"Have the findings…"*

**SAY:**
> Ask again — it doesn't re-litigate. It reuses what I told it.

**DO:** Click the second chip: **"What is the process for disaster recovery and backups?"**

**SAY:**
> And this is a different question about a different disagreement — single region
> versus multi-region — so it stops again. You settle each disagreement once,
> not once per question.

---

## 5 · IT REFUSES TO GUESS — 25s
**DO:** Click the chip **"Is MFA enabled?"**

**SAY:**
> This is the behaviour we care most about.
>
> It finds a line in the penetration test recommending that MFA be implemented.
> That's a recommendation — it's evidence the control is *missing*.
> So it will not quote it back at you as proof the control exists.

**DO:** Click **"Do you conduct vulnerability scans?"**

**SAY:**
> Same discipline here. The honest answer is negative — the company does not run
> automated scanning — and it says so, quoted from their own policy.

---

## 6 · THE DELIVERABLE — 25s
**DO:** Click the **QUESTIONNAIRE** tab. Scroll once, slowly.

**SAY:**
> All sixty-six, grouped by topic, every answer tagged: verified from documents,
> confirmed by a person, or unknown.

**DO:** Switch to the second terminal tab. Run:

```bash
./venv/bin/python v2/run.py
python3 agent/validate_profile.py --profile state/profile.v2.json
```

**SAY:**
> It re-answers all sixty-six using the decision I just made, writes the real client
> workbook — and then a validator checks that every single quote actually exists in a
> source document.

`[pause — let PASS appear]`

> Green.

---

## 7 · CLOSE — 25s
**DO:** Step back from the laptop.

**SAY:**
> Two things make this trustworthy rather than just fast.
>
> Every quote is verified word-for-word against a real document. A citation that can't
> be found fails the build — twenty-two automated checks enforce that.
>
> And when the documents disagree, it escalates instead of choosing.
>
> Fast questionnaires aren't the hard part. Questionnaires you'd sign your name to are.

---

## Q&A — say these, they are true

| Asked | Say |
|---|---|
| **Which model?** | The pipeline is model-agnostic and this ran fully deterministic — which is why nothing you saw was generated. Every answer is a sentence lifted from a real document. There's also an open-vocabulary LLM extractor behind a flag. Either way the model only *proposes* — every quote is verified verbatim before it can be cited. |
| **False positives?** | The naive version fired ten conflicts and about four were real. Four fixes: negation, refinements like AES-256 versus "yes", subject collisions, and plans versus facts. Now two conflicts, both real. |
| **Why six unknown?** | Because no document can answer them — they're about *this engagement*, like "will you need physical access to our sites". Those go to a person. |
| **Could it answer those anyway?** | Yes, and that's exactly the failure we designed against. |
| **Another company's questionnaire?** | The claim graph would carry over. The predicate library is hand-written today; the open-vocabulary extractor is what generalises it. Built, not finished. |
| **Hosted?** | Runs locally, code is on GitHub. No deployment. |
| **What broke?** | A missing dependency once made seven questions return "unknown" — indistinguishable from an honest "the documents don't say". That's the exact failure this product exists to prevent, and we'd written it ourselves. It fails loudly now. |

## If it breaks on stage

- **Header shows 0 conflicts** → no `RESET=1`. Ctrl-C, rerun, refresh.
- **Page won't load** → check terminal for `[3/3] serving`.
- **Unexpected "unknown"** → *"that's the honest answer — it won't guess"*, move on. It is never a wrong answer, only a missing one.
- **Everything dies** → `./venv/bin/python v2/test_v2.py` proves all twenty-two behaviours in the terminal with no UI.

## Timing

| | |
|---|---|
| Problem | 0:00 – 0:25 |
| What it is | 0:25 – 0:45 |
| **Contradiction** | **0:45 – 1:30** |
| Human decides | 1:30 – 2:05 |
| Refuses to guess | 2:05 – 2:30 |
| Deliverable | 2:30 – 2:55 |
| Close | 2:55 – 3:20 |

Running long? Cut **section 5** (refuses to guess) — sections 3 and 4 carry the pitch.
Never cut the pause in section 3.
