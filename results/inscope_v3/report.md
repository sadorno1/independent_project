# In-scope v3: run report (not scored)

- Sentences: 50
- Outputs: 400 (2 modes x 4 systems x 50); empty after retries: 0
- Distinct (sentence, string) rows in the rating sheet: 210 (thinking off 131, thinking on 105, produced by both modes 26)
- Sheet order: shuffled with seed 20261110

| System | Rows (off) | Rows (on) | First-pass accepted (off) | First-pass accepted (on) |
|---|---|---|---|---|
| llm_only | 50 | 50 | 39/50 | 44/50 |
| llm_spec | 50 | 50 | 32/50 | 46/50 |
| llm_verifier | 50 | 50 | 39/50 | 44/50 |
| full | 50 | 50 | 38/50 | 45/50 |

Rows per system count every sheet row that system produced; a row shared by several systems or both modes counts once for each. First-pass accepted is the verifier verdict on the first attempt. llm_only and llm_verifier come from the same `none` run, so their first-pass counts are identical by construction.
