# profile.json contract

This is the single interface between the ingestion/agent side (agent/, trace/, main.py)
and the questionnaire-export side. Don't change this shape from the export side —
if a field is missing or wrong, that's a bug to report back, not something to patch
around locally.

`state/profile.json`:

```json
{
  "facts": {
    "<question_id>": {
      "question": "<exact question text from the questionnaire>",
      "value": "<answer, plain text>",
      "status": "verified_from_docs" | "confirmed_by_user" | "unknown_needs_confirmation",
      "evidence": [
        {"source": "<filename inside 'Files By Regodit/'>", "quote": "<supporting text>"}
      ]
    }
  },
  "conflicts": [
    {"field": "<question_id>", "description": "...", "sources": ["..."], "resolved": false}
  ]
}
```

`question_id` is the integer from the "Security Question ID#" column in
`Files By Regodit/1. Sample_Vendor questionnaire/Regodit_Comprehensive_Vendor_Security_Questionnaire_Clean.xlsx`,
sheet `Vendor Security Responses`, as a string (e.g. `"1"`, `"23"`). There are 66 of them.

A fact may not exist yet for every question_id — the interview loop fills them in
incrementally. Treat a missing key as "not yet answered," not an error.
