"""
rerun_truncated.py

Round 2 targeted rerun: only the records that had a truncated LLM call in the
first round 2 runs (max_tokens 16384, no retries), with a higher cap and
empty/truncated retries (loop.run_eval_sentence(empty_retries=N)).

For each target record, the calls BEFORE its first truncated call are replayed
from the stored outputs (no API call; their old token counts are kept and
counted in replayed_calls), and the loop continues live from the first
truncated call onward. The replayed iterations must reproduce the stored
verifier results exactly; a record that does not is written with
replay_mismatch=true and is not merged.

Targets are always computed from the backup of the original files
(backup_before_rerun/), so a resumed or repeated run picks the same records.

    --dry-run           list targets and the cost estimate, no API calls
    --phase artifact    only the 27 loop-artifact records (accepted after an
                        empty output went through the parse-error prompt)
    --phase rest        the other records with a truncated call
    --redo-mismatch     move replay_mismatch records out of rerun/ (to
                        rerun/discarded_mismatch.jsonl) and rerun them
    --merge             replace the rerun records in the round 2 files and
                        re-check the record counts (50/50/50, 100/100)

Settings (no code edit needed): --max-tokens (default 49152 = 3x the old
16384 cap), --thinking-budget (default: not sent), --empty-retries (default 3),
--workers (default 3). Resumable: records already in rerun/<run>.jsonl are
skipped.

Run from the project root:
    python scripts/round2/rerun_truncated_r2.py --dry-run
    python scripts/round2/rerun_truncated_r2.py --phase artifact
    python scripts/round2/rerun_truncated_r2.py --phase rest
    python scripts/round2/rerun_truncated_r2.py --merge
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import shutil
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from guarani.lexicon import lookup_sentence  # noqa: E402
from guarani.loop import (  # noqa: E402
    _DEFAULT_COQ_DIR, _LAST_RESPONSE, Verifier, load_all_lexicons, load_coq_context_once,
    make_deepseek_fn, run_eval_sentence,
)

OUT = ROOT / "results" / "round2_thinking"
BACKUP = OUT / "backup_before_rerun"
RERUN = OUT / "rerun"
RUNS = {  # run -> (context_mode, use_lexicon, expected records)
    "part1_none_thinking": ("none", False, 50),
    "part1_coq_thinking": ("coq", False, 50),
    "part1_coq_lex_thinking": ("coq", True, 50),
    "part2_coq_lex_thinking": ("coq", True, 100),
    "part2_none_thinking": ("none", False, 100),
}
OLD_CAP = 16384
# USD per million tokens (input cache miss, output): official page / upper bound
RATES = {"official": (0.14, 0.28), "upper": (0.30, 0.60)}

logger = logging.getLogger("rerun")


def load(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def ensure_backup() -> None:
    BACKUP.mkdir(exist_ok=True)
    for run in RUNS:
        dst = BACKUP / f"{run}.jsonl"
        if not dst.exists():
            shutil.copy2(OUT / f"{run}.jsonl", dst)


def is_artifact(r: dict) -> bool:
    """Accepted after an empty output went through the parse-error prompt."""
    return r["accepted"] and any(it["failed_predicate"] == "PARSE_ERROR" and not it["guarani_output"].strip()
                                 for it in r["iteration_records"])


def call_outputs(r: dict) -> list[str]:
    """Sanitized output of each LLM call: call 0 = initial, call i = the string
    checked at iteration i, the last call of a non-accepted record = final."""
    its = r["iteration_records"]
    return [r["initial_output"]] + [it["guarani_output"] for it in its[1:]] + ([] if r["accepted"] else [r["final_output"]])


def targets() -> dict[str, list[dict]]:
    out = {}
    for run in RUNS:
        out[run] = [r for r in load(BACKUP / f"{run}.jsonl") if "truncated" in r["call_errors"]]
    return out


def write_artifact_list(t: dict[str, list[dict]]) -> None:
    with (OUT / "loop_artifact_records.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run", "source_sentence", "old_initial_output", "old_final_output", "old_predicate_history"])
        for run, recs in t.items():
            for r in recs:
                if is_artifact(r):
                    w.writerow([run, r["source_sentence"], r["initial_output"], r["final_output"],
                                " > ".join(str(p) for p in r["predicate_history"])])


def estimate(t: dict[str, list[dict]], max_tokens: int, retries: int) -> None:
    """Live calls start at each record's first truncated call."""
    n_rec = sum(map(len, t.values()))
    n_art = sum(is_artifact(r) for recs in t.values() for r in recs)
    live_calls = trunc = 0
    in_live = 0
    for run, recs in t.items():
        for r in recs:
            k = r["call_errors"].index("truncated")
            live_calls += len(r["call_errors"]) - k
            trunc += sum(e == "truncated" for e in r["call_errors"][k:])
            in_live += sum(x or 0 for x in r["prompt_tokens"][k:])
    print(f"targets: {n_rec} records ({n_art} loop-artifact first), {trunc} truncated calls among "
          f"{live_calls} calls from the first truncation on")
    print(f"  per run: " + ", ".join(f"{run} {len(recs)} ({sum(is_artifact(r) for r in recs)} artifact)"
                                    for run, recs in t.items()))
    # Scenarios for the output tokens of the formerly truncated calls:
    #   low:  each finishes at ~1.5x the old cap, once
    #   high: each runs to the new cap on every attempt (1 + retries)
    others = (live_calls - trunc) * 3000  # later calls in the loop, ~3k tokens each (smoke-test median)
    scen = {"low": trunc * 1.5 * OLD_CAP + others,
            "high": trunc * (retries + 1) * max_tokens + others}
    for name, out in scen.items():
        inp = in_live * (1 if name == "low" else retries + 1)
        cost = {k: inp / 1e6 * a + out / 1e6 * b for k, (a, b) in RATES.items()}
        print(f"  {name}: input {inp / 1e6:.2f}M, output {out / 1e6:.2f}M -> "
              f"${cost['official']:.2f} (official) / ${cost['upper']:.2f} (upper rates)")


def replay_fn(old: dict, k: int, live):
    """Returns the stored outputs for calls < k (with the stored usage), then
    calls the live API."""
    outs = call_outputs(old)
    state = {"i": 0}

    def fn(prompt: str) -> str:
        i = state["i"]
        state["i"] += 1
        if i < k:
            _LAST_RESPONSE.model = old["response_models"][i]
            _LAST_RESPONSE.reasoning_tokens = old["reasoning_tokens"][i]
            _LAST_RESPONSE.finish_reason = old["finish_reasons"][i]
            _LAST_RESPONSE.prompt_tokens = old["prompt_tokens"][i]
            _LAST_RESPONSE.completion_tokens = old["completion_tokens"][i]
            return outs[i]
        return live(prompt)

    fn.thinking = live.thinking
    fn.max_tokens = live.max_tokens
    fn.thinking_budget = live.thinking_budget
    return fn


def prefix_check(old: dict, new: dict, k: int) -> str | None:
    """None if the replayed iterations reproduce the stored ones exactly;
    "old_coqc_timeout" if the strings are identical and every difference is a
    stored check that failed only because coqc timed out (COQ_ERROR, an
    environment failure, not a verdict); otherwise "mismatch"."""
    a, b = old["iteration_records"][:k], new["iteration_records"][:k]
    if len(a) != len(b):
        return "mismatch"
    keys = ("guarani_output", "parse_error", "wf", "failed_predicate")
    reason = None
    for x, y in zip(a, b):
        if all(x[key] == y[key] for key in keys):
            continue
        if (x["guarani_output"] == y["guarani_output"] and x["failed_predicate"] == "COQ_ERROR"
                and "timed out" in (x["feedback"] or "")):
            reason = "old_coqc_timeout"
            continue
        return "mismatch"
    return reason


def run_phase(phase: str, args) -> None:
    t = targets()
    RERUN.mkdir(exist_ok=True)
    load_all_lexicons()
    verifier = Verifier()
    coq_context = load_coq_context_once(_DEFAULT_COQ_DIR)
    live = make_deepseek_fn("deepseek-flash", max_tokens=args.max_tokens, thinking="enabled",
                            thinking_budget=args.thinking_budget)
    lock = threading.Lock()
    jobs = []
    for run, recs in t.items():
        path = RERUN / f"{run}.jsonl"
        done = {r["source_sentence"] for r in load(path)} if path.exists() else set()
        for r in recs:
            if (phase == "artifact") != is_artifact(r) or r["source_sentence"] in done:
                continue
            jobs.append((run, r))
    print(f"phase {phase}: {len(jobs)} records to rerun (max_tokens {args.max_tokens}, "
          f"empty_retries {args.empty_retries}, thinking_budget {args.thinking_budget})", flush=True)

    def work(run: str, old: dict) -> tuple[str, dict]:
        mode, use_lex, _ = RUNS[run]
        k = old["call_errors"].index("truncated")
        assert not any(old["call_errors"][:k]), "error before the first truncated call"
        res = run_eval_sentence(
            old["source_sentence"], replay_fn(old, k, live), old["model_name"], verifier,
            context_mode=mode, coq_context=coq_context if mode == "coq" else "",
            lexicon_lookup=lookup_sentence(old["source_sentence"]) if use_lex else None,
            empty_retries=args.empty_retries,
        )
        d = res.to_dict()
        note = prefix_check(old, d, k)
        d.update({"rerun": True, "rerun_phase": phase, "replayed_calls": k,
                  "replay_mismatch": note == "mismatch", "replay_note": note,
                  "was_loop_artifact": is_artifact(old)})
        return run, d

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(work, run, r) for run, r in jobs]
        for n, fut in enumerate(as_completed(futs), 1):
            try:
                run, d = fut.result()
            except Exception as exc:  # logged, record stays unmerged; rerun resumes it
                print(f"  FAILED: {exc!r}", flush=True)
                continue
            with lock, (RERUN / f"{run}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
                f.flush()
            errs = [e for e in d["call_errors"][d["replayed_calls"]:] if e]
            print(f"  [{n}/{len(jobs)}] {run} | {d['source_sentence'][:40]} | accepted={d['accepted']} "
                  f"retries={sum(d['call_retries'][d['replayed_calls']:])} still_empty={d['stop_reason'] is not None} "
                  f"errors={errs} mismatch={d['replay_mismatch']}", flush=True)


def merge() -> None:
    ok = True
    for run, (_, _, expected) in RUNS.items():
        old = load(BACKUP / f"{run}.jsonl")
        new = {}
        path = RERUN / f"{run}.jsonl"
        if path.exists():
            for d in load(path):
                if not d["replay_mismatch"]:
                    new[d["source_sentence"]] = d  # last attempt wins
        merged = [new.get(r["source_sentence"], r) for r in old]
        with (OUT / f"{run}.jsonl").open("w", encoding="utf-8") as f:
            for r in merged:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        sents = Counter(r["source_sentence"] for r in merged)
        dup = [s for s, c in sents.items() if c > 1]
        good = len(merged) == expected and not dup
        ok &= good
        print(f"{run}: {len(merged)} records (expected {expected}), {len(new)} replaced, "
              f"{'OK' if good else 'INCOMPLETE'}{' DUPLICATES ' + str(dup) if dup else ''}")
    print("all OK" if ok else "CHECK FAILED")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--phase", choices=["artifact", "rest"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--redo-mismatch", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=3 * OLD_CAP)
    ap.add_argument("--thinking-budget", type=int, default=None)
    ap.add_argument("--empty-retries", type=int, default=3)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    ensure_backup()
    if args.merge:
        merge()
        return
    if args.redo_mismatch:
        RERUN.mkdir(exist_ok=True)
        moved = 0
        for run in RUNS:
            path = RERUN / f"{run}.jsonl"
            if not path.exists():
                continue
            recs = load(path)
            bad = [d for d in recs if d["replay_mismatch"]]
            if bad:
                with (RERUN / "discarded_mismatch.jsonl").open("a", encoding="utf-8") as f:
                    for d in bad:
                        f.write(json.dumps({**d, "discarded_from": run}, ensure_ascii=False) + "\n")
                with path.open("w", encoding="utf-8") as f:
                    for d in recs:
                        if not d["replay_mismatch"]:
                            f.write(json.dumps(d, ensure_ascii=False) + "\n")
                moved += len(bad)
        print(f"redo-mismatch: moved {moved} record(s) to rerun/discarded_mismatch.jsonl", flush=True)
    t = targets()
    write_artifact_list(t)
    if args.dry_run or not args.phase:
        estimate(t, args.max_tokens, args.empty_retries)
        return
    run_phase(args.phase, args)


if __name__ == "__main__":
    main()
