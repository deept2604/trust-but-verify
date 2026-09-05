# Trust But Verify

An AI Security Analyst that interviews a company for its vendor security
questionnaire — and does the parts that are usually slow and error-prone
automatically.

Built for **MONEY TALKS** (AI x Finance Hackathon, Sept 5, 2026), for the
**Regodit — Trust & Risk** track.

## What it does

Instead of a person manually digging through policies, reports, and contracts
to answer a 66-question vendor security questionnaire, this agent:

1. Searches the company's real documents first — policies, SOC2 report, VAPT
   report, contracts, infrastructure notes
2. Grounds every answer it can find in a direct quote and its source document
3. Flags conflicts when two sources disagree, instead of picking one silently
4. Only asks the human when the documents genuinely don't say — and remembers
   the answer so it's never asked twice
5. Exports a fully filled copy of the real questionnaire at the end

Every answer in the final export carries exactly one status:

- **Verified from company docs** — found and cited in a real document
- **Confirmed by user** — the documents didn't say, so a person answered
- **Unknown - needs confirmation** — neither documents nor the user have
  answered this yet

## How it works

The agent searches the company's real documents before asking anything;
when it finds a strong enough match, it grounds the answer in a verbatim
quote from that document and cites the source. When the documents don't
answer a question, or two documents disagree, it asks the person directly —
recording whichever answer resolves it so the same question is never asked
twice. Once every question has an answer (from a document or a person), the
agent writes it back into a real copy of the vendor questionnaire, so the
output is something a compliance team can hand off as-is.
