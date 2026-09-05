# profile.json contract (frozen — Opus-reviewed)

This is the single interface between the three tracks (Anush/engine, Swami/export,
Niked/corpus). Don't change this shape without updating this file and telling the other
two — a mid-afternoon schema change across three parallel sessions is the thing most
likely to blow the day.

`state/profile.json`:

```json
{
  "facts": {
    "<question_id>": {
      "topic": "<topic from the questionnaire, e.g. 'Governance'>",
      "question": "<exact question text>",
      "value": "<answer, plain text, or null if unknown>",
      "status": "verified_from_docs" | "confirmed_by_user" | "conflict" | "unknown",
      "evidence": [
        {"source": "<filename in 'Files By Regodit/'>", "section": "<heading or paragraph ref>", "quote": "<verbatim supporting text>"}
      ],
      "conflict": {
        "claims": [{"source": "...", "quote": "...", "value": "..."}],
        "resolution": "<text, or null while unresolved>",
        "resolved_by": "user" | null
      },
      "history": [ /* prior versions of this fact's {value, status, evidence}, oldest first */ ],
      "asked_at": "<ISO timestamp, or null if never asked>",
      "confidence": "<float 0-1, or null. Only meaningful for verified_from_docs (the grounding pass's own confidence in the quote). Omit/null for other statuses — a user's answer isn't a confidence-scored claim.>",
      "answered_by": "<free-text stakeholder label, e.g. 'Jane Doe, IT Manager', or null. Who supplied a confirmed_by_user answer or resolved a conflict — not meaningful for verified_from_docs/unknown.>"
    }
  },
  "conflicts": [
    {"field": "<question_id>", "description": "...", "sources": ["..."], "resolved": false}
  ]
}
```

Notes:
- `question_id` = the integer from "Security Question ID#" in
  `Files By Regodit/1. Sample_Vendor questionnaire/Regodit_Comprehensive_Vendor_Security_Questionnaire_Clean.xlsx`,
  sheet `Vendor Security Responses`, as a string (`"1"`–`"66"`).
- `status: "conflict"` is an **internal, transient state only**. It must never be what
  gets exported — once the user resolves it, `status` becomes `confirmed_by_user` (the
  `conflict` object stays attached as an audit trail, `resolved_by: "user"`). The
  exporter (Swami's track) only ever writes one of the three *export* tags: Verified
  from company docs / Confirmed by user / Unknown-needs confirmation. If it sees a raw
  `conflict` status, treat it as `unknown` and don't guess.
- Missing question_id key = not yet answered. Not an error.
- `conflict` and `history` are optional per-fact (omit or `null`/`[]` if not applicable)
  but the key names above are fixed if present.

## Corpus contract (Niked's track output)

`state/chunks.jsonl` — one JSON object per line:
```json
{"source": "<filename>", "section": "<heading or paragraph number>", "text": "<200-400 word chunk>"}
```

`seed/question_cards.json` — one entry per question, generated once offline:
```json
{
  "question_id": "1",
  "topic": "Governance",
  "question": "<text>",
  "keywords": ["..."],
  "acronym_expansions": {"MFA": "multi-factor authentication", "...": "..."},
  "expected_doc_types": ["policy", "soc2", "vapt"],
  "expected_answer_shape": "bool" | "enum" | "number+unit" | "list" | "text"
}
```
These two files are frozen inputs to the engine (Anush's track) — BM25 indexes
`chunks.jsonl`, the interview loop reads `question_cards.json` instead of re-deriving
keywords per question.
