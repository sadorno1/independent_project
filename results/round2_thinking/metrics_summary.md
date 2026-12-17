# Round 2 (thinking enabled): automatic metrics

deepseek-flash, thinking **enabled** on every call, no temperature (ignored under thinking), max 3 iterations, 3 workers. First pass max_tokens 16384, no retries; the 74 records with a truncated call were then rerun from their first truncated call (earlier calls replayed) with max_tokens 49152 and up to 3 retries of an empty or truncated output (`rerun_truncated.py`). Part 1 = the 50 in-scope sentences rated in round 1, Part 2 = 100 mixed sentences. Definitions are those of `scripts/final_metrics.py` (helpers copied verbatim into `final_metrics_r2.py`).

## Round 1 (thinking disabled) vs round 2 (thinking enabled), same 50 in-scope sentences

| System | Accepted r1 | Accepted r2 | Final wf r1 | Final wf r2 | Parse error (final) r1 | r2 | Mean iter r1 | r2 |
|---|---|---|---|---|---|---|---|---|
| LLM only (none, initial) | 23/50 (46%) | 21/50 (42%) | 23/50 (46%) | 21/50 (42%) | 9/50 (18%) | 8/50 (16%) | 1.00 | 1.00 |
| LLM + spec (coq, initial) | 22/50 (44%) | 24/50 (48%) | 22/50 (44%) | 24/50 (48%) | 11/50 (22%) | 5/50 (10%) | 1.00 | 1.00 |
| LLM + verifier (none, final) | 26/50 (52%) | 44/50 (88%) | 26/50 (52%) | 46/50 (92%) | 9/50 (18%) | 2/50 (4%) | 2.06 | 1.80 |
| Everything (coq_lex, final) | 30/50 (60%) | 40/50 (80%) | 31/50 (62%) | 48/50 (96%) | 7/50 (14%) | 0/50 (0%) | 1.86 | 1.84 |

Single-pass systems (llm_only, llm_spec): accepted = post-hoc verifier verdict on the single output.

## Part 1: in-scope sentences (n = 50)

| System | Accepted | Final output wf | Parse error (1st attempt) | Parse error (final) | Mean iterations | Iterations (1/2/3) | Changed by verifier |
|---|---|---|---|---|---|---|---|
| LLM only (none, initial) | 21/50 (42%) * | 21/50 (42%) | 8/50 (16%) | 8/50 (16%) | 1.00 | 50/0/0 | n/a (single pass) |
| LLM + spec (coq, initial) | 24/50 (48%) * | 24/50 (48%) | 5/50 (10%) | 5/50 (10%) | 1.00 | 50/0/0 | n/a (single pass) |
| LLM + verifier (none, final) | 44/50 (88%) | 46/50 (92%) | 8/50 (16%) | 2/50 (4%) | 1.80 | 21/18/11 | 27/50 (54%) |
| Everything (coq_lex, final) | 40/50 (80%) | 48/50 (96%) | 6/50 (12%) | 0/50 (0%) | 1.84 | 23/12/15 | 27/50 (54%) |

\* post-hoc measurement only.

| System | Failed predicates (final output) |
|---|---|
| LLM only (none, initial) | ss_transitivity_ok 16, PARSE_ERROR 8, ss_agree_ok 3, cv_neg_ok 2 |
| LLM + spec (coq, initial) | ss_transitivity_ok 18, PARSE_ERROR 5, cv_neg_ok 2, ss_agree_ok 1 |
| LLM + verifier (none, final) | PARSE_ERROR 2, ss_transitivity_ok 1, ss_agree_ok 1 |
| Everything (coq_lex, final) | ss_agree_ok 2 |

## Part 2: mixed sentences (n = 100)

| System | Accepted | Final output wf | Parse error (1st attempt) | Parse error (final) | Mean iterations | Iterations (1/2/3) | Changed by verifier |
|---|---|---|---|---|---|---|---|
| LLM only (none, initial) | 26/100 (26%) * | 26/100 (26%) | 27/100 (27%) | 27/100 (27%) | 1.00 | 100/0/0 | n/a (single pass) |
| LLM + spec + dict (coq_lex, initial) | 23/100 (23%) * | 23/100 (23%) | 19/100 (19%) | 19/100 (19%) | 1.00 | 100/0/0 | n/a (single pass) |
| LLM + verifier (none, final) | 50/100 (50%) | 54/100 (54%) | 27/100 (27%) | 16/100 (16%) | 2.33 | 26/15/59 | 72/100 (72%) |
| Everything (coq_lex, final) | 56/100 (56%) | 60/100 (60%) | 19/100 (19%) | 14/100 (14%) | 2.28 | 23/26/51 | 74/100 (74%) |

\* post-hoc measurement only.

| System | Failed predicates (final output) |
|---|---|
| LLM only (none, initial) | ss_agree_ok 31, PARSE_ERROR 27, ss_transitivity_ok 11, cv_neg_ok 3, COQ_ERROR 1, ss_hierarchy_ok 1 |
| LLM + spec + dict (coq_lex, initial) | ss_agree_ok 37, PARSE_ERROR 19, ss_transitivity_ok 17, cv_neg_ok 2, ss_hierarchy_ok 1, suffixes_ordered 1 |
| LLM + verifier (none, final) | ss_transitivity_ok 18, PARSE_ERROR 16, ss_agree_ok 9, ss_hierarchy_ok 3 |
| Everything (coq_lex, final) | ss_transitivity_ok 15, PARSE_ERROR 14, ss_agree_ok 9, ss_hierarchy_ok 2 |

### Part 2, everyday (n = 50)

| System | Accepted | Final output wf | Parse error (1st attempt) | Parse error (final) | Mean iterations | Iterations (1/2/3) | Changed by verifier |
|---|---|---|---|---|---|---|---|
| LLM only (none, initial) | 14/50 (28%) * | 14/50 (28%) | 13/50 (26%) | 13/50 (26%) | 1.00 | 50/0/0 | n/a (single pass) |
| LLM + spec + dict (coq_lex, initial) | 12/50 (24%) * | 12/50 (24%) | 7/50 (14%) | 7/50 (14%) | 1.00 | 50/0/0 | n/a (single pass) |
| LLM + verifier (none, final) | 26/50 (52%) | 29/50 (58%) | 13/50 (26%) | 8/50 (16%) | 2.24 | 14/10/26 | 36/50 (72%) |
| Everything (coq_lex, final) | 30/50 (60%) | 31/50 (62%) | 7/50 (14%) | 8/50 (16%) | 2.22 | 12/15/23 | 38/50 (76%) |

### Part 2, grammar (n = 50)

| System | Accepted | Final output wf | Parse error (1st attempt) | Parse error (final) | Mean iterations | Iterations (1/2/3) | Changed by verifier |
|---|---|---|---|---|---|---|---|
| LLM only (none, initial) | 12/50 (24%) * | 12/50 (24%) | 14/50 (28%) | 14/50 (28%) | 1.00 | 50/0/0 | n/a (single pass) |
| LLM + spec + dict (coq_lex, initial) | 11/50 (22%) * | 11/50 (22%) | 12/50 (24%) | 12/50 (24%) | 1.00 | 50/0/0 | n/a (single pass) |
| LLM + verifier (none, final) | 24/50 (48%) | 25/50 (50%) | 14/50 (28%) | 8/50 (16%) | 2.42 | 12/5/33 | 36/50 (72%) |
| Everything (coq_lex, final) | 26/50 (52%) | 29/50 (58%) | 12/50 (24%) | 6/50 (12%) | 2.34 | 11/11/28 | 36/50 (72%) |

## Per run: correction-loop statistics (all verifier checks)

| Run | Records | LLM calls | Verifier checks | Accepted | Iterations (1/2/3) | Parse errors (all checks) | Changed by verifier |
|---|---|---|---|---|---|---|---|
| part1_none_thinking | 50 | 96 | 90 | 44/50 (88%) | 21/18/11 | 15/90 (17%) | 27/50 (54%) |
| part1_coq_thinking | 50 | 95 | 87 | 42/50 (84%) | 24/15/11 | 10/87 (11%) | 25/50 (50%) |
| part1_coq_lex_thinking | 50 | 102 | 92 | 40/50 (80%) | 23/12/15 | 13/92 (14%) | 27/50 (54%) |
| part2_coq_lex_thinking | 100 | 272 | 228 | 56/100 (56%) | 23/26/51 | 50/228 (22%) | 74/100 (74%) |
| part2_none_thinking | 100 | 283 | 233 | 50/100 (50%) | 26/15/59 | 69/233 (30%) | 72/100 (72%) |

## Empty and truncated LLM calls

| Run | LLM calls | Truncated (finish_reason=length) | Empty (not truncated) | Records with any | Empty initial_output | Empty final_output | Reasoning tokens |
|---|---|---|---|---|---|---|---|
| part1_none_thinking | 96 | 0 | 0 | 0 | 0 | 0 | 382,375 |
| part1_coq_thinking | 95 | 0 | 0 | 0 | 0 | 0 | 616,315 |
| part1_coq_lex_thinking | 102 | 0 | 0 | 0 | 0 | 0 | 602,331 |
| part2_coq_lex_thinking | 272 | 0 | 0 | 0 | 0 | 0 | 2,090,650 |
| part2_none_thinking | 283 | 0 | 0 | 0 | 0 | 0 | 1,413,393 |

Token counts include the first-pass calls that were replayed in the rerun (their old usage is kept).

## Retries and the loop artifact

Loop artifact = accepted after an empty output went through the parse-error prompt (which does not contain the Spanish). The 27 such records of the first pass are listed in `loop_artifact_records.csv` and flagged in `systems.csv`.

| Run | Rerun records | Calls retried | Retries | Still empty after retries | In artifact set | Still artifact |
|---|---|---|---|---|---|---|
| part1_none_thinking | 8 | 0 | 0 | 0 | 4 | 0 |
| part1_coq_thinking | 6 | 0 | 0 | 0 | 3 | 0 |
| part1_coq_lex_thinking | 10 | 0 | 0 | 0 | 7 | 0 |
| part2_coq_lex_thinking | 28 | 0 | 0 | 0 | 9 | 0 |
| part2_none_thinking | 22 | 0 | 0 | 0 | 4 | 0 |

