"""
final_metrics.py

Step 7 of the final evaluation: automatic metrics on all 200 sentences
(100 in-scope = Part 1, 100 mixed = Part 2). Writes
results/round1_non-thinking/metrics_summary.md and metrics.json.

Part 1 systems (derived from three runs):
    llm_only     = part1_none    initial_output   single pass
    llm_spec     = part1_coq     initial_output   single pass
    llm_verifier = part1_none    final_output     correction loop
    full         = part1_coq_lex final_output     correction loop
Part 2: full = part2_coq_lex final_output.

Verdict on a system's output:
  - single pass: the verifier's verdict on iteration 0, measured post hoc
    (never fed back for these systems);
  - loop, accepted: wf;
  - loop, not accepted: the verdict of the last checked iteration, or, when
    the loop's 4th (correction) call produced a new string that was never
    checked, the post-hoc verdict from posthoc_final_verdicts.jsonl.
"accepted" for loop systems is the pipeline's own flag (some iteration
passed); "final wf" is the verdict on the exact string shown to raters.

Run from the project root (after scripts/round1/posthoc_verify_final_r1.py):
    python scripts/round1/final_metrics_r1.py
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "round1_non-thinking"

SYSTEMS = {  # system -> (run, output field, single pass)
    "llm_only": ("part1_none", "initial_output", True),
    "llm_spec": ("part1_coq", "initial_output", True),
    "llm_verifier": ("part1_none", "final_output", False),
    "full": ("part1_coq_lex", "final_output", False),
}
LABELS = {
    "llm_only": "LLM only (none, initial)",
    "llm_spec": "LLM + spec (coq, initial)",
    "llm_verifier": "LLM + verifier (none, final)",
    "full": "Everything (coq_lex, final)",
}
RUNS = ["part1_none", "part1_coq", "part1_coq_lex", "part2_coq_lex"]


def load_run(run: str) -> dict[str, dict]:
    lines = (OUT / f"{run[:5]}.jsonl").read_text(encoding="utf-8").splitlines()
    return {r["source_sentence"]: r for r in map(json.loads, filter(str.strip, lines)) if r["category"] == run[6:]}


def load_posthoc() -> dict[tuple[str, str], dict]:
    path = OUT / "posthoc_final_verdicts.jsonl"
    return {(d["run"], d["source_sentence"]): d
            for d in map(json.loads, filter(str.strip, path.read_text(encoding="utf-8").splitlines()))}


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


def main() -> None:
    runs = {run: load_run(run) for run in RUNS}
    posthoc = load_posthoc()
    groups = load_groups()
    in_scope = [l.strip() for l in (ROOT / "data" / "in_scope_sentences.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    sources = {r["spanish"]: r["source"] for r in csv.DictReader((OUT / "mixed_sources.csv").open(encoding="utf-8"))}

    part1 = {name: system_stats([runs[run][s] for s in in_scope], run, single, posthoc)
             for name, (run, _, single) in SYSTEMS.items()}
    mixed = list(runs["part2_coq_lex"])
    part2 = {"full": system_stats(list(runs["part2_coq_lex"].values()), "part2_coq_lex", False, posthoc)}
    part2_by_source = {src: system_stats([runs["part2_coq_lex"][s] for s in mixed if sources[s] == src],
                                         "part2_coq_lex", False, posthoc)
                       for src in ("everyday", "grammar")}
    by_group = {}
    for g in sorted(set(groups.values())):
        sents = [in_scope[i - 1] for i, gg in sorted(groups.items()) if gg == g]
        by_group[g] = {name: system_stats([runs[run][s] for s in sents], run, single, posthoc)
                       for name, (run, _, single) in SYSTEMS.items()}
    per_run = {run: run_stats(list(runs[run].values())) for run in RUNS}

    md = [
        "# Final evaluation: automatic metrics",
        "",
        "deepseek-flash, thinking disabled, temperature 0.1, max_tokens 512, max 3 iterations. "
        "Part 1 = 100 in-scope sentences, Part 2 = 100 mixed sentences (50 everyday + 50 grammar textbook).",
        "",
        "Column definitions:",
        "- **Accepted**: loop systems, the pipeline's flag (some iteration passed the verifier). "
        "Single-pass systems (*): **post-hoc measurement only**, the verifier's verdict on the single output, never fed back to the model.",
        "- **Final output wf**: verifier verdict on the exact string shown to raters. It differs from Accepted when a sentence failed all 3 "
        "iterations and the loop's 4th (correction) call produced a new string that the pipeline never checked; those strings were "
        "verified post hoc (`posthoc_final_verdicts.jsonl`).",
        "- **Changed by verifier**: initial_output differs from final_output.",
        "",
        "## Part 1: in-scope sentences (n = 100)",
        "",
        *system_table(part1),
        "",
        "\\* post-hoc measurement only.",
        "",
        "Failed predicates on the final output (sentences not wf):",
        "",
        "| System | Failed predicates |",
        "|---|---|",
        *[f"| {LABELS[n]} | {fmt_preds(s['final_predicates'], 10)} |" for n, s in part1.items()],
        "",
        "## Part 2: mixed sentences (n = 100), everything (coq_lex, final)",
        "",
        *system_table({**{"full": part2["full"]},
                       **{f"{src} (n = {s['n']})": s for src, s in part2_by_source.items()}}),
        "",
        f"Failed predicates on the final output: {fmt_preds(part2['full']['final_predicates'], 10)}",
        "",
        "## Per run: correction-loop statistics (all verifier checks)",
        "",
        "| Run | Records | LLM calls | Verifier checks | Accepted | Iterations (1/2/3) | Parse errors (all checks) | Changed by verifier | Top predicates, 1st attempt | Top predicates, all checks |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *[f"| {run} | {s['records']} | {s['llm_calls']} | {s['checks']} | {pct(s['accepted'], s['records'])} | "
          f"{s['iterations'].get(1, 0)}/{s['iterations'].get(2, 0)}/{s['iterations'].get(3, 0)} | "
          f"{pct(s['parse_errors_all_checks'], s['checks'])} | {pct(s['changed_by_verifier'], s['records'])} | "
          f"{fmt_preds(s['predicates_first_attempt'], 4)} | {fmt_preds(s['predicates_all_checks'], 4)} |"
          for run, s in per_run.items()],
        "",
        "`part1_coq` final_output (spec + verifier) is not one of the four systems; its loop statistics are listed here for completeness.",
        "",
        "## Part 1 by group (A to M)",
        "",
        "Accepted per system (single-pass systems post hoc). Changed = changed by verifier.",
        "",
        "| Group | n | LLM only * | LLM + spec * | LLM + verifier | Everything | Changed (verifier) | Changed (everything) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for g, st in by_group.items():
        n = st["llm_only"]["n"]
        md.append(f"| {g} | {n} | {pct(st['llm_only']['accepted'], n)} | {pct(st['llm_spec']['accepted'], n)} | "
                  f"{pct(st['llm_verifier']['accepted'], n)} | {pct(st['full']['accepted'], n)} | "
                  f"{pct(st['llm_verifier']['changed_by_verifier'], n)} | {pct(st['full']['changed_by_verifier'], n)} |")
    md += ["", "Final-output parse errors and failed predicates by group:", "",
           "| Group | LLM only * | LLM + spec * | LLM + verifier | Everything |", "|---|---|---|---|---|"]
    for g, st in by_group.items():
        md.append(f"| {g} | " + " | ".join(fmt_preds(st[name]["final_predicates"], 3) for name in SYSTEMS) + " |")

    (OUT / "metrics_summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "metrics.json").write_text(json.dumps({
        "part1_systems": part1, "part2": part2, "part2_by_source": part2_by_source,
        "part1_by_group": by_group, "per_run": per_run}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote metrics_summary.md and metrics.json")


if __name__ == "__main__":
    main()
