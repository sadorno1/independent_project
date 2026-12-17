"""
final_metrics_r2.py

Round 2 (thinking enabled) copy of scripts/round1/final_metrics_r1.py. The verdict and
statistics definitions (load_groups, output_verdict, system_stats, run_stats,
pct, fmt_preds, system_table) are copied verbatim from the original; only the
paths, run names and the system lists differ. The original is not edited.

Part 1 = the 50 in-scope sentences rated by the speaker in round 1
(inscope50_sentences.txt), Part 2 = the 100 mixed sentences.

    Part 1:  llm_only     = part1_none_thinking    initial_output  single pass
             llm_spec     = part1_coq_thinking     initial_output  single pass
             llm_verifier = part1_none_thinking    final_output    loop
             full         = part1_coq_lex_thinking final_output    loop
    Part 2:  llm_only     = part2_none_thinking    initial_output  single pass
             spec_dict    = part2_coq_lex_thinking initial_output  single pass
             llm_verifier = part2_none_thinking    final_output    loop
             full         = part2_coq_lex_thinking final_output    loop

Records rerun by rerun_truncated.py (max_tokens 49152, empty/truncated
retries) may end with an unverified EMPTY_OUTPUT iteration record; the
verbatim output_verdict() then returns (False, "EMPTY_OUTPUT"), so they count
as not wf with that predicate. Every record in the 27-record loop-artifact
set (loop_artifact_records.csv) is flagged in systems.csv with whether it is
still affected (accepted after an empty output took the parse-error path).

Also writes systems.csv (one row per part x sentence x system) and compares
round 1 (results/round1_non-thinking, read only) with round 2 on the same 50 in-scope
sentences, using the same definitions on both.

Run from the project root (after posthoc_verify_final_r2.py):
    python scripts/round2/final_metrics_r2.py
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "results" / "round2_thinking"
R1 = ROOT / "results" / "round1_non-thinking"

PART1 = {  # system -> (run, output field, single pass)
    "llm_only": ("part1_none_thinking", "initial_output", True),
    "llm_spec": ("part1_coq_thinking", "initial_output", True),
    "llm_verifier": ("part1_none_thinking", "final_output", False),
    "full": ("part1_coq_lex_thinking", "final_output", False),
}
PART2 = {
    "llm_only": ("part2_none_thinking", "initial_output", True),
    "spec_dict": ("part2_coq_lex_thinking", "initial_output", True),
    "llm_verifier": ("part2_none_thinking", "final_output", False),
    "full": ("part2_coq_lex_thinking", "final_output", False),
}
R1_PART1 = {  # round 1 systems, as in scripts/round1/final_metrics_r1.py
    "llm_only": ("part1_none", "initial_output", True),
    "llm_spec": ("part1_coq", "initial_output", True),
    "llm_verifier": ("part1_none", "final_output", False),
    "full": ("part1_coq_lex", "final_output", False),
}
LABELS = {
    "llm_only": "LLM only (none, initial)",
    "llm_spec": "LLM + spec (coq, initial)",
    "spec_dict": "LLM + spec + dict (coq_lex, initial)",
    "llm_verifier": "LLM + verifier (none, final)",
    "full": "Everything (coq_lex, final)",
}
RUNS = ["part1_none_thinking", "part1_coq_thinking", "part1_coq_lex_thinking",
        "part2_coq_lex_thinking", "part2_none_thinking"]


def load_run(run: str, out: Path = OUT) -> dict[str, dict]:
    lines = (out / f"{run[:5]}.jsonl").read_text(encoding="utf-8").splitlines()
    return {r["source_sentence"]: r for r in map(json.loads, filter(str.strip, lines)) if r["category"] == run[6:]}


def load_posthoc(out: Path = OUT) -> dict[tuple[str, str], dict]:
    path = out / "posthoc_final_verdicts.jsonl"
    return {(d["run"], d["source_sentence"]): d
            for d in map(json.loads, filter(str.strip, path.read_text(encoding="utf-8").splitlines()))}


# ---- verbatim from scripts/round1/final_metrics_r1.py ----
def load_groups() -> dict[int, str]:
    groups, group = {}, None
    for line in (ROOT / "data" / "scope_and_sentences.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^### ([A-M])\. .* \(\d+\)\s*$", line)
        if m:
            group = m.group(1)
            continue
        m = re.match(r"^(\d+)\. ", line)
        if m and group:
            groups[int(m.group(1))] = group
    return groups


def output_verdict(run: str, rec: dict, single: bool, posthoc: dict) -> tuple[bool, str | None]:
    """(wf, failed_predicate) for the system's output string."""
    first = rec["iteration_records"][0]
    if single:
        return first["wf"] is True, first["failed_predicate"]
    if rec["accepted"]:
        return True, None
    last = rec["iteration_records"][-1]
    if rec["final_output"] == last["guarani_output"]:
        return False, last["failed_predicate"]
    d = posthoc[(run, rec["source_sentence"])]
    return d["wf"] is True, d["failed_predicate"]


def system_stats(records: list[dict], run: str, single: bool, posthoc: dict) -> dict:
    n = len(records)
    verdicts = [output_verdict(run, r, single, posthoc) for r in records]
    iters = [1 if single else r["iterations_used"] for r in records]
    stats = {
        "n": n,
        "accepted": sum(v[0] for v in verdicts) if single else sum(r["accepted"] for r in records),
        "final_wf": sum(v[0] for v in verdicts),
        "first_attempt_parse_error": sum(r["iteration_records"][0]["parse_error"] for r in records),
        "final_parse_error": sum(v[1] == "PARSE_ERROR" for v in verdicts),
        "final_predicates": dict(Counter(v[1] for v in verdicts if not v[0]).most_common()),
        "iterations": dict(sorted(Counter(iters).items())),
        "mean_iterations": sum(iters) / n,
        "changed_by_verifier": None if single else sum(r["initial_output"] != r["final_output"] for r in records),
        "posthoc_only": single,
    }
    if not single:
        stats["unverified_final_outputs"] = sum(
            1 for r in records if not r["accepted"]
            and r["final_output"] != r["iteration_records"][-1]["guarani_output"])
    return stats


def run_stats(records: list[dict]) -> dict:
    """Loop statistics over every verifier check in a run."""
    checks = [it for r in records for it in r["iteration_records"]]
    return {
        "records": len(records),
        "checks": len(checks),
        "parse_errors_all_checks": sum(it["parse_error"] for it in checks),
        "predicates_all_checks": dict(Counter(it["failed_predicate"] for it in checks if it["failed_predicate"]).most_common()),
        "predicates_first_attempt": dict(Counter(r["iteration_records"][0]["failed_predicate"] for r in records
                                                 if r["iteration_records"][0]["failed_predicate"]).most_common()),
        "accepted": sum(r["accepted"] for r in records),
        "iterations": dict(sorted(Counter(r["iterations_used"] for r in records).items())),
        "llm_calls": sum(len(r["response_models"]) for r in records),
        "changed_by_verifier": sum(r["initial_output"] != r["final_output"] for r in records),
    }


def pct(k: int, n: int) -> str:
    return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "–"


def fmt_preds(d: dict, top: int = 6) -> str:
    items = list(d.items())
    s = ", ".join(f"{k} {v}" for k, v in items[:top])
    return s + (f", +{len(items) - top} more" if len(items) > top else "") if s else "–"


def system_table(stats: dict[str, dict]) -> list[str]:
    lines = [
        "| System | Accepted | Final output wf | Parse error (1st attempt) | Parse error (final) | Mean iterations | Iterations (1/2/3) | Changed by verifier |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, s in stats.items():
        acc = pct(s["accepted"], s["n"]) + (" *" if s["posthoc_only"] else "")
        it = s["iterations"]
        lines.append(
            f"| {LABELS.get(name, name)} | {acc} | {pct(s['final_wf'], s['n'])} | "
            f"{pct(s['first_attempt_parse_error'], s['n'])} | {pct(s['final_parse_error'], s['n'])} | "
            f"{s['mean_iterations']:.2f} | {it.get(1, 0)}/{it.get(2, 0)}/{it.get(3, 0)} | "
            f"{'n/a (single pass)' if s['changed_by_verifier'] is None else pct(s['changed_by_verifier'], s['n'])} |")
    return lines


# ---- end of verbatim copy ----


def call_errors(records: list[dict]) -> dict:
    """Empty / truncated LLM calls (logged by the thinking runs)."""
    c = Counter(e for r in records for e in r.get("call_errors", []) if e)
    return {"calls": sum(len(r["response_models"]) for r in records), **c,
            "records_with_error": sum(any(r.get("call_errors", [])) for r in records),
            "empty_initial_output": sum(not r["initial_output"].strip() for r in records),
            "empty_final_output": sum(not r["final_output"].strip() for r in records),
            "reasoning_tokens": sum(t or 0 for r in records for t in r["reasoning_tokens"]),
            "prompt_tokens": sum(t or 0 for r in records for t in r.get("prompt_tokens", [])),
            "completion_tokens": sum(t or 0 for r in records for t in r.get("completion_tokens", []))}


def still_artifact(r: dict) -> bool:
    """Accepted after an empty output went through the parse-error prompt."""
    return r["accepted"] and any(it["failed_predicate"] == "PARSE_ERROR" and not it["guarani_output"].strip()
                                 for it in r["iteration_records"])


def retry_stats(records: list[dict]) -> dict:
    return {"rerun_records": sum(bool(r.get("rerun")) for r in records),
            "calls_retried": sum(1 for r in records for k in r.get("call_retries", []) if k),
            "retries": sum(sum(r.get("call_retries", [])) for r in records),
            "still_empty_after_retries": sum(r.get("stop_reason") == "empty_after_retries" for r in records),
            "loop_artifact_now": sum(still_artifact(r) for r in records)}


def main() -> None:
    runs = {run: load_run(run) for run in RUNS}
    artifact_set = {(row["run"], row["source_sentence"]) for row in
                    csv.DictReader((OUT / "loop_artifact_records.csv").open(encoding="utf-8-sig"))}
    posthoc = load_posthoc()
    groups = load_groups()
    in_scope = [l.strip() for l in (ROOT / "data" / "in_scope_sentences.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    ids = sorted(int(l) for l in (R1 / "part1_subsample_ids.txt").read_text(encoding="utf-8").split())
    sents1 = [in_scope[i - 1] for i in ids]
    group_of = {in_scope[i - 1]: groups[i] for i in ids}
    id_of = {in_scope[i - 1]: i for i in ids}
    mixed = [l.strip() for l in (R1 / "mixed_sentences.txt").read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.startswith("#")]
    sources = {r["spanish"]: r["source"] for r in csv.DictReader((R1 / "mixed_sources.csv").open(encoding="utf-8"))}

    part1 = {name: system_stats([runs[run][s] for s in sents1], run, single, posthoc)
             for name, (run, _, single) in PART1.items()}
    part2 = {name: system_stats([runs[run][s] for s in mixed], run, single, posthoc)
             for name, (run, _, single) in PART2.items()}
    part2_by_source = {src: {name: system_stats([runs[run][s] for s in mixed if sources[s] == src], run, single, posthoc)
                             for name, (run, _, single) in PART2.items()}
                       for src in ("everyday", "grammar")}
    per_run = {run: run_stats(list(runs[run].values())) for run in RUNS}
    errors = {run: call_errors(list(runs[run].values())) for run in RUNS}
    retries = {run: retry_stats(list(runs[run].values())) for run in RUNS}

    # Round 1 on the same 50 sentences, same definitions (results/round1_non-thinking read only).
    r1_runs = {run: load_run(run, R1) for run in {v[0] for v in R1_PART1.values()}}
    r1_posthoc = load_posthoc(R1)
    r1_part1 = {name: system_stats([r1_runs[run][s] for s in sents1], run, single, r1_posthoc)
                for name, (run, _, single) in R1_PART1.items()}

    with (OUT / "systems.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["part", "sentence", "sentence_id", "group", "system", "output", "verdict",
                    "failed_predicate", "iterations", "accepted", "converged", "call_errors",
                    "rerun", "in_loop_artifact_set", "still_loop_artifact"])
        for part, systems, sents in (("1", PART1, sents1), ("2", PART2, mixed)):
            for s in sents:
                for name, (run, field, single) in systems.items():
                    r = runs[run][s]
                    wf, pred = output_verdict(run, r, single, posthoc)
                    errs = r.get("call_errors", [])[:1] if single else r.get("call_errors", [])
                    flag = wf if single else r["accepted"]
                    w.writerow([part, s, id_of.get(s, ""), group_of.get(s) or sources[s], name, r[field],
                                "wf" if wf else "not_wf", pred or "", 1 if single else r["iterations_used"],
                                flag, flag if single else r["converged"],
                                ";".join(f"call{i}:{e}" for i, e in enumerate(errs) if e),
                                bool(r.get("rerun")), (run, s) in artifact_set,
                                (still_artifact(r) if not single else False) if (run, s) in artifact_set else ""])

    def cmp_row(name: str) -> str:
        a, b = r1_part1[name], part1[name]
        n = a["n"]
        return (f"| {LABELS[name]} | {pct(a['accepted'], n)} | {pct(b['accepted'], n)} | "
                f"{pct(a['final_wf'], n)} | {pct(b['final_wf'], n)} | "
                f"{pct(a['final_parse_error'], n)} | {pct(b['final_parse_error'], n)} | "
                f"{a['mean_iterations']:.2f} | {b['mean_iterations']:.2f} |")

    md = [
        "# Round 2 (thinking enabled): automatic metrics",
        "",
        "deepseek-flash, thinking **enabled** on every call, no temperature (ignored under thinking), max 3 iterations, "
        "3 workers. First pass max_tokens 16384, no retries; the 74 records with a truncated call were then rerun from "
        "their first truncated call (earlier calls replayed) with max_tokens 49152 and up to 3 retries of an empty or "
        "truncated output (`rerun_truncated.py`). Part 1 = the 50 in-scope sentences rated in round 1, Part 2 = 100 mixed sentences. "
        "Definitions are those of `scripts/round1/final_metrics_r1.py` (helpers copied verbatim into `final_metrics_r2.py`).",
        "",
        "## Round 1 (thinking disabled) vs round 2 (thinking enabled), same 50 in-scope sentences",
        "",
        "| System | Accepted r1 | Accepted r2 | Final wf r1 | Final wf r2 | Parse error (final) r1 | r2 | Mean iter r1 | r2 |",
        "|---|---|---|---|---|---|---|---|---|",
        *[cmp_row(n) for n in PART1],
        "",
        "Single-pass systems (llm_only, llm_spec): accepted = post-hoc verifier verdict on the single output.",
        "",
        "## Part 1: in-scope sentences (n = 50)",
        "",
        *system_table(part1),
        "",
        "\\* post-hoc measurement only.",
        "",
        "| System | Failed predicates (final output) |",
        "|---|---|",
        *[f"| {LABELS[n]} | {fmt_preds(s['final_predicates'], 10)} |" for n, s in part1.items()],
        "",
        "## Part 2: mixed sentences (n = 100)",
        "",
        *system_table(part2),
        "",
        "\\* post-hoc measurement only.",
        "",
        "| System | Failed predicates (final output) |",
        "|---|---|",
        *[f"| {LABELS[n]} | {fmt_preds(s['final_predicates'], 10)} |" for n, s in part2.items()],
        "",
    ]
    for src, st in part2_by_source.items():
        md += [f"### Part 2, {src} (n = {st['llm_only']['n']})", "", *system_table(st), ""]
    md += [
        "## Per run: correction-loop statistics (all verifier checks)",
        "",
        "| Run | Records | LLM calls | Verifier checks | Accepted | Iterations (1/2/3) | Parse errors (all checks) | Changed by verifier |",
        "|---|---|---|---|---|---|---|---|",
        *[f"| {run} | {s['records']} | {s['llm_calls']} | {s['checks']} | {pct(s['accepted'], s['records'])} | "
          f"{s['iterations'].get(1, 0)}/{s['iterations'].get(2, 0)}/{s['iterations'].get(3, 0)} | "
          f"{pct(s['parse_errors_all_checks'], s['checks'])} | {pct(s['changed_by_verifier'], s['records'])} |"
          for run, s in per_run.items()],
        "",
        "## Empty and truncated LLM calls",
        "",
        "| Run | LLM calls | Truncated (finish_reason=length) | Empty (not truncated) | Records with any | Empty initial_output | Empty final_output | Reasoning tokens |",
        "|---|---|---|---|---|---|---|---|",
        *[f"| {run} | {e['calls']} | {e.get('truncated', 0)} | {e.get('empty', 0)} | {e['records_with_error']} | "
          f"{e['empty_initial_output']} | {e['empty_final_output']} | {e['reasoning_tokens']:,} |"
          for run, e in errors.items()],
        "",
        "Token counts include the first-pass calls that were replayed in the rerun (their old usage is kept).",
        "",
        "## Retries and the loop artifact",
        "",
        "Loop artifact = accepted after an empty output went through the parse-error prompt (which does not contain "
        "the Spanish). The 27 such records of the first pass are listed in `loop_artifact_records.csv` and flagged in `systems.csv`.",
        "",
        "| Run | Rerun records | Calls retried | Retries | Still empty after retries | In artifact set | Still artifact |",
        "|---|---|---|---|---|---|---|",
        *[f"| {run} | {x['rerun_records']} | {x['calls_retried']} | {x['retries']} | {x['still_empty_after_retries']} | "
          f"{sum(1 for (rr, _) in artifact_set if rr == run)} | {x['loop_artifact_now']} |"
          for run, x in retries.items()],
        "",
    ]
    (OUT / "metrics_summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "metrics.json").write_text(json.dumps({
        "part1_systems": part1, "part2_systems": part2, "part2_by_source": part2_by_source,
        "round1_part1_same50": r1_part1, "per_run": per_run, "call_errors": errors,
        "retries": retries},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote systems.csv, metrics_summary.md and metrics.json")


if __name__ == "__main__":
    main()
