# Final evaluation: automatic metrics

deepseek-flash, thinking disabled, temperature 0.1, max_tokens 512, max 3 iterations. Part 1 = 100 in-scope sentences, Part 2 = 100 mixed sentences (50 everyday + 50 grammar textbook).

Column definitions:
- **Accepted**: loop systems, the pipeline's flag (some iteration passed the verifier). Single-pass systems (*): **post-hoc measurement only**, the verifier's verdict on the single output, never fed back to the model.
- **Final output wf**: verifier verdict on the exact string shown to raters. It differs from Accepted when a sentence failed all 3 iterations and the loop's 4th (correction) call produced a new string that the pipeline never checked; those strings were verified post hoc (`posthoc_final_verdicts.jsonl`).
- **Changed by verifier**: initial_output differs from final_output.

## Part 1: in-scope sentences (n = 100)

| System | Accepted | Final output wf | Parse error (1st attempt) | Parse error (final) | Mean iterations | Iterations (1/2/3) | Changed by verifier |
|---|---|---|---|---|---|---|---|
| LLM only (none, initial) | 49/100 (49%) * | 49/100 (49%) | 19/100 (19%) | 19/100 (19%) | 1.00 | 100/0/0 | n/a (single pass) |
| LLM + spec (coq, initial) | 44/100 (44%) * | 44/100 (44%) | 20/100 (20%) | 20/100 (20%) | 1.00 | 100/0/0 | n/a (single pass) |
| LLM + verifier (none, final) | 59/100 (59%) | 59/100 (59%) | 19/100 (19%) | 15/100 (15%) | 1.95 | 49/7/44 | 24/100 (24%) |
| Everything (coq_lex, final) | 64/100 (64%) | 65/100 (65%) | 16/100 (16%) | 12/100 (12%) | 1.83 | 54/9/37 | 22/100 (22%) |

\* post-hoc measurement only.

Failed predicates on the final output (sentences not wf):

| System | Failed predicates |
|---|---|
| LLM only (none, initial) | ss_transitivity_ok 20, PARSE_ERROR 19, ss_agree_ok 7, cv_neg_ok 4, ss_hierarchy_ok 1 |
| LLM + spec (coq, initial) | ss_transitivity_ok 27, PARSE_ERROR 20, ss_agree_ok 4, cv_neg_ok 4, ss_hierarchy_ok 1 |
| LLM + verifier (none, final) | PARSE_ERROR 15, ss_transitivity_ok 14, ss_agree_ok 8, cv_neg_ok 3, ss_hierarchy_ok 1 |
| Everything (coq_lex, final) | ss_transitivity_ok 15, PARSE_ERROR 12, ss_agree_ok 5, cv_neg_ok 3 |

## Part 2: mixed sentences (n = 100), everything (coq_lex, final)

| System | Accepted | Final output wf | Parse error (1st attempt) | Parse error (final) | Mean iterations | Iterations (1/2/3) | Changed by verifier |
|---|---|---|---|---|---|---|---|
| Everything (coq_lex, final) | 34/100 (34%) | 35/100 (35%) | 19/100 (19%) | 19/100 (19%) | 2.40 | 27/6/67 | 35/100 (35%) |
| everyday (n = 50) | 17/50 (34%) | 17/50 (34%) | 8/50 (16%) | 9/50 (18%) | 2.40 | 14/2/34 | 20/50 (40%) |
| grammar (n = 50) | 17/50 (34%) | 18/50 (36%) | 11/50 (22%) | 10/50 (20%) | 2.40 | 13/4/33 | 15/50 (30%) |

Failed predicates on the final output: ss_agree_ok 24, ss_transitivity_ok 20, PARSE_ERROR 19, suffixes_ordered 1, cv_neg_ok 1

## Per run: correction-loop statistics (all verifier checks)

| Run | Records | LLM calls | Verifier checks | Accepted | Iterations (1/2/3) | Parse errors (all checks) | Changed by verifier | Top predicates, 1st attempt | Top predicates, all checks |
|---|---|---|---|---|---|---|---|---|---|
| part1_none | 100 | 236 | 195 | 59/100 (59%) | 49/7/44 | 50/195 (26%) | 24/100 (24%) | ss_transitivity_ok 20, PARSE_ERROR 19, ss_agree_ok 7, cv_neg_ok 4, +1 more | PARSE_ERROR 50, ss_transitivity_ok 49, ss_agree_ok 23, cv_neg_ok 10, +2 more |
| part1_coq | 100 | 247 | 202 | 55/100 (55%) | 44/10/46 | 51/202 (25%) | 29/100 (29%) | ss_transitivity_ok 27, PARSE_ERROR 20, ss_agree_ok 4, cv_neg_ok 4, +1 more | ss_transitivity_ok 73, PARSE_ERROR 51, ss_agree_ok 11, cv_neg_ok 10, +1 more |
| part1_coq_lex | 100 | 219 | 183 | 64/100 (64%) | 54/9/37 | 40/183 (22%) | 22/100 (22%) | ss_transitivity_ok 17, PARSE_ERROR 16, ss_agree_ok 7, cv_neg_ok 5, +1 more | ss_transitivity_ok 48, PARSE_ERROR 40, ss_agree_ok 17, cv_neg_ok 11, +1 more |
| part2_coq_lex | 100 | 306 | 240 | 34/100 (34%) | 27/6/67 | 55/240 (23%) | 35/100 (35%) | ss_agree_ok 30, ss_transitivity_ok 22, PARSE_ERROR 19, suffixes_ordered 1, +1 more | ss_agree_ok 78, ss_transitivity_ok 67, PARSE_ERROR 55, suffixes_ordered 3, +1 more |

`part1_coq` final_output (spec + verifier) is not one of the four systems; its loop statistics are listed here for completeness.

## Part 1 by group (A to M)

Accepted per system (single-pass systems post hoc). Changed = changed by verifier.

| Group | n | LLM only * | LLM + spec * | LLM + verifier | Everything | Changed (verifier) | Changed (everything) |
|---|---|---|---|---|---|---|---|
| A | 14 | 11/14 (79%) | 9/14 (64%) | 13/14 (93%) | 11/14 (79%) | 2/14 (14%) | 0/14 (0%) |
| B | 12 | 5/12 (42%) | 7/12 (58%) | 6/12 (50%) | 7/12 (58%) | 2/12 (17%) | 1/12 (8%) |
| C | 6 | 3/6 (50%) | 3/6 (50%) | 3/6 (50%) | 2/6 (33%) | 2/6 (33%) | 1/6 (17%) |
| D | 4 | 2/4 (50%) | 2/4 (50%) | 2/4 (50%) | 3/4 (75%) | 1/4 (25%) | 1/4 (25%) |
| E | 6 | 2/6 (33%) | 1/6 (17%) | 2/6 (33%) | 4/6 (67%) | 1/6 (17%) | 2/6 (33%) |
| F | 8 | 3/8 (38%) | 5/8 (62%) | 5/8 (62%) | 6/8 (75%) | 2/8 (25%) | 2/8 (25%) |
| G | 5 | 1/5 (20%) | 2/5 (40%) | 2/5 (40%) | 4/5 (80%) | 2/5 (40%) | 1/5 (20%) |
| H | 5 | 2/5 (40%) | 1/5 (20%) | 3/5 (60%) | 2/5 (40%) | 1/5 (20%) | 2/5 (40%) |
| I | 4 | 0/4 (0%) | 0/4 (0%) | 1/4 (25%) | 1/4 (25%) | 2/4 (50%) | 2/4 (50%) |
| J | 16 | 10/16 (62%) | 5/16 (31%) | 11/16 (69%) | 10/16 (62%) | 4/16 (25%) | 5/16 (31%) |
| K | 6 | 1/6 (17%) | 1/6 (17%) | 2/6 (33%) | 3/6 (50%) | 2/6 (33%) | 3/6 (50%) |
| L | 6 | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 6/6 (100%) | 0/6 (0%) | 0/6 (0%) |
| M | 8 | 4/8 (50%) | 3/8 (38%) | 4/8 (50%) | 5/8 (62%) | 3/8 (38%) | 2/8 (25%) |

Final-output parse errors and failed predicates by group:

| Group | LLM only * | LLM + spec * | LLM + verifier | Everything |
|---|---|---|---|---|
| A | ss_transitivity_ok 2, PARSE_ERROR 1 | PARSE_ERROR 4, ss_transitivity_ok 1 | ss_transitivity_ok 1 | PARSE_ERROR 2, ss_transitivity_ok 1 |
| B | PARSE_ERROR 3, ss_transitivity_ok 2, ss_agree_ok 2 | ss_transitivity_ok 3, PARSE_ERROR 1, ss_agree_ok 1 | ss_agree_ok 3, PARSE_ERROR 2, ss_transitivity_ok 1 | ss_transitivity_ok 3, PARSE_ERROR 1, ss_agree_ok 1 |
| C | PARSE_ERROR 2, ss_agree_ok 1 | ss_transitivity_ok 1, ss_agree_ok 1, PARSE_ERROR 1 | PARSE_ERROR 2, ss_agree_ok 1 | ss_agree_ok 2, ss_transitivity_ok 1, PARSE_ERROR 1 |
| D | ss_transitivity_ok 1, ss_hierarchy_ok 1 | ss_hierarchy_ok 1, ss_transitivity_ok 1 | ss_transitivity_ok 1, ss_hierarchy_ok 1 | PARSE_ERROR 1 |
| E | ss_transitivity_ok 3, PARSE_ERROR 1 | ss_transitivity_ok 3, ss_agree_ok 1, PARSE_ERROR 1 | ss_transitivity_ok 3, PARSE_ERROR 1 | ss_transitivity_ok 1, ss_agree_ok 1 |
| F | PARSE_ERROR 3, ss_transitivity_ok 2 | PARSE_ERROR 3 | PARSE_ERROR 2, ss_transitivity_ok 1 | PARSE_ERROR 2 |
| G | ss_agree_ok 2, ss_transitivity_ok 2 | ss_transitivity_ok 2, PARSE_ERROR 1 | ss_agree_ok 2, ss_transitivity_ok 1 | PARSE_ERROR 1 |
| H | PARSE_ERROR 2, ss_transitivity_ok 1 | PARSE_ERROR 3, ss_transitivity_ok 1 | PARSE_ERROR 2 | PARSE_ERROR 2 |
| I | cv_neg_ok 4 | cv_neg_ok 4 | cv_neg_ok 3 | cv_neg_ok 3 |
| J | ss_transitivity_ok 5, ss_agree_ok 1 | ss_transitivity_ok 8, PARSE_ERROR 3 | ss_transitivity_ok 4, ss_agree_ok 1 | ss_transitivity_ok 5, PARSE_ERROR 1 |
| K | PARSE_ERROR 4, ss_transitivity_ok 1 | PARSE_ERROR 2, ss_transitivity_ok 2, ss_agree_ok 1 | PARSE_ERROR 3, ss_transitivity_ok 1 | ss_transitivity_ok 2, PARSE_ERROR 1 |
| L | PARSE_ERROR 1 | PARSE_ERROR 1 | PARSE_ERROR 1 | – |
| M | PARSE_ERROR 2, ss_transitivity_ok 1, ss_agree_ok 1 | ss_transitivity_ok 5 | PARSE_ERROR 2, ss_transitivity_ok 1, ss_agree_ok 1 | ss_transitivity_ok 2, ss_agree_ok 1 |
