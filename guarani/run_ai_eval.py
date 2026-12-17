"""
run_ai_eval.py

Batch translation + verification run (calls the DeepSeek API).

Usage (run from the project root):
    python -m guarani.run_ai_eval --sentences data/in_scope_sentences.txt \
                       --models deepseek-flash --context coq --use-lexicon \
                       --output results/eval.jsonl --workers 3

The sentences file should have one Spanish sentence per line.
Results are written as JSONL, one record per (sentence, model) pair.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

# Ensure the project root (parent of guarani/) is importable so the package's
# relative imports (e.g. loop.py's `from .analyzer import ...`) resolve.
sys.path.insert(0, str(Path(__file__).parent.parent))

from guarani.loop import (
    run_batch_eval,
    LLM_REGISTRY,
    EvalResult,
    make_deepseek_fn,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)


def load_sentences(path: str) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    sentences = [l.strip() for l in lines if l.strip() and not l.startswith("#")]
    logger.info("Loaded %d sentences from %s", len(sentences), path)
    return sentences


def build_llm_fns(model_names: list[str], temperature: float | None = None,
                  thinking: str | None = None, max_tokens: int = 512,
                  thinking_budget: int | None = None) -> dict:
    fns = {}
    for name in model_names:
        if name not in LLM_REGISTRY:
            logger.warning("Unknown model '%s', skipping. Available: %s", name, list(LLM_REGISTRY))
            continue
        # Check required env var is set before building the fn
        if name.startswith("deepseek") and not os.environ.get("DEEPSEEK_API_KEY"):
            logger.error("DEEPSEEK_API_KEY not set, skipping %s", name)
            continue
        if name.startswith("deepseek") and (thinking is not None or max_tokens != 512
                                            or thinking_budget is not None):
            # --thinking / --max-tokens given: build the fn directly so both reach
            # every call (initial and correction). Temperature is ignored by the
            # API when thinking is enabled.
            kw = {} if temperature is None else {"temperature": temperature}
            fns[name] = make_deepseek_fn(name, max_tokens=max_tokens, thinking=thinking,
                                         thinking_budget=thinking_budget, **kw)
        elif temperature is None:
            fns[name] = LLM_REGISTRY[name]()
        elif name.startswith("deepseek"):
            fns[name] = make_deepseek_fn(name, temperature=temperature)
        else:
            fns[name] = LLM_REGISTRY[name]()
        logger.info("Loaded model: %s%s thinking=%s max_tokens=%d", name,
                    f" (temperature={temperature})" if temperature is not None else "",
                    getattr(fns[name], "thinking", None), max_tokens)
    return fns


def print_summary(results: list[EvalResult]) -> None:
    """Prints a quick summary table to stdout after the run."""
    by_model: dict[str, list[EvalResult]] = defaultdict(list)
    for r in results:
        by_model[r.model_name].append(r)

    print("\n" + "=" * 70)
    print("EVALUATION SUMMARY")
    print("=" * 70)

    for model, model_results in sorted(by_model.items()):
        n = len(model_results)
        accepted = sum(1 for r in model_results if r.accepted)
        acceptance_rate = accepted / n * 100 if n else 0

        # Predicate frequency: only count iterations that actually fired
        predicate_counts: Counter = Counter()
        for r in model_results:
            for pred in r.predicate_history:
                if pred is not None:
                    predicate_counts[pred] += 1

        thinking = sorted({str(r.thinking) for r in model_results})
        served_by = Counter(m for r in model_results for m in r.response_models)
        reasoning = sum(t or 0 for r in model_results for t in r.reasoning_tokens)
        call_errors = Counter(e for r in model_results for e in getattr(r, "call_errors", []) if e)

        print(f"\nModel: {model}")
        print(f"  Thinking:        {', '.join(thinking)}")
        print(f"  Served by:       {dict(served_by)}")
        print(f"  Reasoning toks:  {reasoning}")
        print(f"  Empty/truncated: {dict(call_errors) or 0}")
        retried = sum(1 for r in model_results for k in getattr(r, "call_retries", []) if k)
        stopped = sum(1 for r in model_results if getattr(r, "stop_reason", None))
        print(f"  Calls retried:   {retried}; still empty after retries: {stopped}")
        print(f"  Sentences:       {n}")
        print(f"  Accepted:        {accepted}/{n} ({acceptance_rate:.1f}%)")
        print(f"  Top errors:")
        for pred, count in predicate_counts.most_common(5):
            print(f"    {pred:<35} {count}")

    print("\n" + "=" * 70)


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-model Guaraní evaluation")
    parser.add_argument("--sentences", required=True,
                        help="Path to file with one Spanish sentence per line")
    parser.add_argument("--models", nargs="+",
                        default=["deepseek-flash"],
                        help="Model names to evaluate (space-separated)")
    parser.add_argument("--output", default="results/eval.jsonl",
                        help="Output JSONL file path")
    parser.add_argument("--lexicon", default=None,
                        help="Path to merged.csv (default: data/merged.csv relative to package)")
    parser.add_argument("--coq-lib-dir", default=None,
                        help="Path to Coq library directory (default: $COQ_LIB_DIR or ./rocq)")
    parser.add_argument("--workers", type=int, default=4,
                        help="Number of parallel workers")
    parser.add_argument("--max-iterations", type=int, default=3,
                        help="Max correction iterations per sentence")
    parser.add_argument("--rate-limit-delay", type=float, default=0.5,
                        help="Seconds to sleep between API calls per worker")
    parser.add_argument("--limit", type=int, default=None,
                        help="Only run the first N sentences (useful for quick tests)")
    parser.add_argument("--context", choices=["none", "coq"], default="none",
                        help="Grammar context mode (default: none)")
    parser.add_argument("--use-lexicon", action="store_true",
                        help="Add a lexicon hint block (reference words) from "
                             "data/lexicon_flat.json to the translation prompt")
    parser.add_argument("--temperature", type=float, default=None,
                        help="Override LLM sampling temperature (default: each "
                             "model factory's own default, currently 0.3). Ignored "
                             "by the API when thinking is enabled.")
    parser.add_argument("--thinking", choices=["disabled", "enabled"], default=None,
                        help="DeepSeek thinking mode, sent on every call including "
                             "corrections (default: loop.DEEPSEEK_THINKING, i.e. "
                             "disabled for deepseek-flash)")
    parser.add_argument("--max-tokens", type=int, default=512,
                        help="max_tokens per call (default: 512). With thinking "
                             "enabled this budget also covers the reasoning tokens.")
    parser.add_argument("--thinking-budget", type=int, default=None,
                        help="Send thinking.budget_tokens=N (thinking enabled only). "
                             "Default: not sent. Unverified whether DeepSeek honors it.")
    parser.add_argument("--empty-retries", type=int, default=0,
                        help="Retry an empty or truncated output with the same prompt up "
                             "to N times; if it stays empty the loop stops without the "
                             "verifier or the parse-error prompt (default: 0 = old behavior)")
    args = parser.parse_args()

    sentences = load_sentences(args.sentences)
    if args.limit:
        sentences = sentences[: args.limit]
        logger.info("Limited to first %d sentences", args.limit)

    llm_fns = build_llm_fns(args.models, temperature=args.temperature,
                            thinking=args.thinking, max_tokens=args.max_tokens,
                            thinking_budget=args.thinking_budget)
    if not llm_fns:
        logger.error("No valid models found. Exiting.")
        sys.exit(1)

    kwargs = {}
    if args.lexicon:
        kwargs["lexicon_csv"] = args.lexicon
    if args.coq_lib_dir:
        kwargs["coq_lib_dir"] = args.coq_lib_dir

    results = run_batch_eval(
        spanish_sentences=sentences,
        llm_fns=llm_fns,
        output_path=args.output,
        max_workers=args.workers,
        max_iterations=args.max_iterations,
        rate_limit_delay=args.rate_limit_delay,
        context_mode=args.context,
        use_lexicon=args.use_lexicon,
        empty_retries=args.empty_retries,
        **kwargs,
    )

    print_summary(results)
    logger.info("Results written to %s", args.output)

    if not check_complete(results, sentences, list(llm_fns)):
        sys.exit(1)


def check_complete(results: list[EvalResult], sentences: list[str], models: list[str]) -> bool:
    """Checks that every (sentence, model) pair produced exactly one result
    record (a task that raises is logged and dropped by run_batch_eval) and
    prints any missing or duplicated pair."""
    expected = {(s, m) for s in sentences for m in models}
    got = Counter((r.source_sentence, r.model_name) for r in results)
    missing = sorted(expected - set(got))
    duplicated = sorted(k for k, c in got.items() if c > 1)
    print(f"\nRecord check: {len(results)} records, expected {len(sentences)} sentences x "
          f"{len(models)} models = {len(expected)}")
    for s, m in missing:
        print(f"  MISSING [{m}] {s}")
    for s, m in duplicated:
        print(f"  DUPLICATE [{m}] {s}")
    ok = not missing and not duplicated and len(results) == len(expected)
    print("  OK" if ok else "  INCOMPLETE")
    return ok


if __name__ == "__main__":
    main()