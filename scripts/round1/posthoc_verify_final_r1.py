"""
posthoc_verify_final.py

Measurement only: runs the verifier once on each final_output that the loop
never checked (a sentence that failed all 3 iterations gets a 4th LLM call
whose output becomes final_output unverified). Nothing is fed back to the
model. Writes results/round1_non-thinking/posthoc_final_verdicts.jsonl, one line per
(run, source_sentence).

Run from the project root:
    python scripts/round1/posthoc_verify_final_r1.py
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from guarani.loop import Verifier, load_all_lexicons, run_eval_sentence

OUT = ROOT / "results" / "round1_non-thinking"
RUNS = ["part1_none", "part1_coq", "part1_coq_lex", "part2_coq_lex"]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_all_lexicons()
    verifier = Verifier()
    path = OUT / "posthoc_final_verdicts.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for run in RUNS:
            for line in (OUT / f"{run[:5]}.jsonl").read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                if r["category"] != run[6:] or r["accepted"] or r["final_output"] == r["iteration_records"][-1]["guarani_output"]:
                    continue
                g = r["final_output"]
                res = run_eval_sentence(r["source_sentence"], lambda p: g, "posthoc", verifier, max_iterations=1)
                it = res.iteration_records[0]
                f.write(json.dumps({"run": run, "source_sentence": r["source_sentence"], "final_output": g,
                                    "parse_error": it.parse_error, "wf": it.wf,
                                    "failed_predicate": it.failed_predicate}, ensure_ascii=False) + "\n")
                print(run, "|", g, "|", it.failed_predicate or "wf")


if __name__ == "__main__":
    main()
