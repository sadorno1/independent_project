# Verified Spanish-to-Guaraní translation

A formal grammar of Paraguayan Guaraní in Rocq (Coq), and a Python pipeline that translates Spanish into Guaraní with an LLM, checks the output against the grammar with `coqc`, and sends failures back to the model as correction prompts. The repo also holds the stored model outputs, the native-speaker ratings and the analysis scripts.

The verifier checks grammatical form only, not meaning.

## Layout

| Path | Contents |
|---|---|
| `rocq/` | The grammar: `Syntax.v`, `Numbers.v`, `verb.v`, `noun_phrases.v`, `sentence.v`, `_CoqProject` |
| `guarani/` | Pipeline: `analyzer.py`, `types.py`, `verifier.py`, `loop.py` (prompts and correction loop), `lexicon.py`, `coq_context.py`, `run_ai_eval.py` (batch runner) |
| `scripts/` | `build_rocq.py`, `check.py`, `run_benchmark.py`; run and scoring scripts per round in `round1/`, `round2/` |
| `data/` | Lexicons (`merged.csv` for the analyzer, `lexicon_flat.json` for the prompt hint), sentence sets, `benchmark/` |
| `carlos lugo/` | Native-speaker rating workbooks, all rounds |
| `results/` | Model outputs: `round1_non-thinking/`, `round2_thinking/` (out of scope), `inscope_v3/` (in scope, round 3) |
| `analysis/` | Analysis scripts, tables, figures and reports for rounds 2 and 3 |
| `references/` | Source dictionaries and grammar notes |
| `tests/` | Unit tests |

## Setup

Python 3.12 and the Rocq Platform 9.0 (`coqc` on the `PATH`).

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/build_rocq.py         # compile the grammar
```

Run all commands from the top folder of the repo.

Only `guarani.run_ai_eval` (new translations) calls the DeepSeek API. It reads the key from a `.env` file in the top folder containing one line, `DEEPSEEK_API_KEY=your-key`. Everything else works without a key.

## Usage

```bash
python scripts/check.py -v "Che aha"            # check one sentence (always quote it)
python -m unittest tests.test_lexicon
python scripts/run_benchmark.py                  # grammar benchmark, 408 rows

python analysis/scripts/run_all.py               # rating and verifier analyses -> analysis/outputs, analysis/reports
python scripts/round2/final_metrics_r2.py        # round 2 metrics -> results/round2_thinking/
python scripts/round1/final_metrics_r1.py        # round 1 metrics -> results/round1_non-thinking/

python -m guarani.run_ai_eval --sentences data/in_scope_sentences.txt --models deepseek-flash \
    --context coq --use-lexicon --output results/eval.jsonl      # new run, calls the API
```

## Rounds

All rounds used `deepseek-flash` with up to 3 verifier checks per sentence.

| Round | Folder | Thinking | Temperature | max_tokens |
|---|---|---|---|---|
| 1 | `results/round1_non-thinking/` | off | 0.1 | 512 |
| 2 | `results/round2_thinking/` | on | ignored | 16,384 (49,152 on reruns) |
| 3 | `results/inscope_v3/` | off / on | 0.1 / ignored | 512 / 49,152 |

Systems: LLM only = `none` run, first output; LLM + spec = `coq` run, first output; LLM + verifier = `none` run, final output; Everything = `coq_lex` run, final output.

## Known limitations

- Meaning is not checked, and word order mostly is not.
- `wf_sentence` does not call `wf_np`, so noun phrases in verbal sentences are not checked.
- PARSE_ERROR reflects analyzer coverage, not grammar.
- After the third failed check the loop makes one more correction call and stores it unchecked. Rounds 1 and 2 verified those afterwards (`posthoc_final_verdicts.jsonl`); round 3 did not.
- One rater, one run per condition.
- `CS_Counterfactual` cannot be satisfied.

## License

Code and grammar: MIT (`LICENSE`). Own data, outputs and ratings: CC BY 4.0. Third-party material in `references/` and the lexicons derived from it are not covered.
