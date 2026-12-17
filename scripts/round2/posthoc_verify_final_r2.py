"""
posthoc_verify_final_r2.py

Measurement only: runs the verifier once on each final_output that the loop
never checked (a sentence that failed all 3 iterations gets a 4th LLM call
whose output becomes final_output unverified). Nothing is fed back to the
model. Writes results/round2_thinking/posthoc_final_verdicts.jsonl, one line
per (run, source_sentence).

Round 2 copy of scripts/round1/posthoc_verify_final_r1.py: same selection and the same
verifier call (run_eval_sentence with max_iterations=1 on the fixed string),
new paths and run names. Additions for the long thinking runs:

  - resumable: each verdict is written and flushed as soon as it finishes;
    verdicts already in the file are reused only when (run, sentence,
    final_output) is unchanged, so a string that changed in the rerun is
    verified again and stale verdicts are dropped;
  - one string at a time, each in its own child process with a wall-clock
    timeout (--timeout, default 600 s), so memory stays low and a stuck
    string cannot block the rest. A timeout is written as
    failed_predicate=POSTHOC_TIMEOUT (wf=null); --retry-timeouts redoes them.

Records whose last call stayed empty after the retries carry an unverified
EMPTY_OUTPUT iteration record, so their final_output equals the last
iteration's string and they are not selected here (never sent to the verifier).

Run from the project root:
    python scripts/round2/posthoc_verify_final_r2.py
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "results" / "round2_thinking"
RUNS = ["part1_none_thinking", "part1_coq_thinking", "part1_coq_lex_thinking",
        "part2_coq_lex_thinking", "part2_none_thinking"]
PATH = OUT / "posthoc_final_verdicts.jsonl"


def one() -> None:
    """Child mode: verify one string read from stdin, print the verdict."""
    sys.path.insert(0, str(ROOT))
    logging.disable(logging.CRITICAL)
    from guarani.loop import Verifier, load_all_lexicons, run_eval_sentence
    # The parent sends UTF-8; sys.stdin would decode it as cp1252 on Windows (mojibake,
    # and undecodable bytes such as 0x9D in ĝ become lone surrogates).
    job = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    load_all_lexicons()
    g = job["final_output"]
    res = run_eval_sentence(job["source_sentence"], lambda p: g, "posthoc", Verifier(), max_iterations=1)
    it = res.iteration_records[0]
    sys.stdout.write(json.dumps({"parse_error": it.parse_error, "wf": it.wf,
                                 "failed_predicate": it.failed_predicate}))


def needed() -> list[dict]:
    jobs = []
    for run in RUNS:
        for line in (OUT / f"{run[:5]}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r["category"] != run[6:] or r["accepted"] or r["final_output"] == r["iteration_records"][-1]["guarani_output"]:
                continue
            jobs.append({"run": run, "source_sentence": r["source_sentence"], "final_output": r["final_output"]})
    return jobs


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--timeout", type=int, default=600, help="seconds per string (default 600)")
    ap.add_argument("--retry-timeouts", action="store_true")
    args = ap.parse_args()
    if args.one:
        one()
        return

    jobs = needed()
    key = lambda d: (d["run"], d["source_sentence"], d["final_output"])  # noqa: E731
    wanted = {key(j) for j in jobs}
    old = []
    if PATH.exists():
        old = [json.loads(l) for l in PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    keep = {}
    for d in old:
        if key(d) in wanted and not (args.retry_timeouts and d.get("failed_predicate") == "POSTHOC_TIMEOUT"):
            keep[key(d)] = d
    dropped = len(old) - len(keep)
    with PATH.open("w", encoding="utf-8") as f:  # reused verdicts first, stale ones dropped
        for d in keep.values():
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    todo = [j for j in jobs if key(j) not in keep]
    print(f"{len(jobs)} unchecked finals; reused {len(keep)} verdicts, dropped {dropped} stale; "
          f"{len(todo)} to verify (timeout {args.timeout}s each)", flush=True)

    failed = 0
    for n, job in enumerate(todo, 1):
        t0 = time.time()
        try:
            p = subprocess.run([sys.executable, __file__, "--one"], input=json.dumps(job, ensure_ascii=False),
                               capture_output=True, text=True, encoding="utf-8", timeout=args.timeout, cwd=ROOT)
            if p.returncode != 0:
                failed += 1
                print(f"  [{n}/{len(todo)}] CHILD FAILED {job['run']} | {job['final_output']} | "
                      f"{p.stderr.strip().splitlines()[-1:]}", flush=True)
                continue
            verdict = json.loads(p.stdout)
        except subprocess.TimeoutExpired:
            verdict = {"parse_error": False, "wf": None, "failed_predicate": "POSTHOC_TIMEOUT"}
        d = {**job, **verdict, "seconds": round(time.time() - t0, 1)}
        with PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        print(f"  [{n}/{len(todo)}] {job['run']} | {job['final_output']} | "
              f"{verdict['failed_predicate'] or 'wf'} ({d['seconds']}s)", flush=True)
    print(f"done: {len(todo) - failed} written, {failed} child failures", flush=True)


if __name__ == "__main__":
    main()
