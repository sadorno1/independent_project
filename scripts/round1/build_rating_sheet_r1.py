"""
build_rating_sheet.py

Steps 4 to 6 of the final evaluation: the Part 1 subsample, the blind rating
sheet and its answer key. Reads results/round1_non-thinking/*.jsonl and writes to the
same folder:

    part1_subsample_ids.txt  the 50 in-scope sentence ids (1-100) rated in Part 1
    rating_sheet.csv         blind sheet for raters (UTF-8 with BOM)
    rating_key.csv           answer key, NOT for raters

Part 1 subsample: 50 of the 100 in-scope sentences, stratified by group A-M
(data/scope_and_sentences.txt) in proportion to group size, seed 42.
Allocation is largest remainder; ties are broken by the seeded RNG. Only the
group labels are used, never the results.

Part 1 systems (derived from three runs):
    llm_only     = part1_none    initial_output
    llm_spec     = part1_coq     initial_output
    llm_verifier = part1_none    final_output
    full         = part1_coq_lex final_output
Part 2: part2_coq_lex final_output (system "full").

For the single-pass systems (llm_only, llm_spec) the key's accepted/converged
is the verifier's verdict on that first output, measured post hoc (it was
never fed back for those systems), and iterations_used is 1.

Run from the project root:
    python scripts/round1/build_rating_sheet_r1.py
"""

from __future__ import annotations

import csv
import json
import math
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "round1_non-thinking"
SEED = 42
N_SUBSAMPLE = 50

SYSTEMS = {  # system -> (run, output field, single pass)
    "llm_only": ("part1_none", "initial_output", True),
    "llm_spec": ("part1_coq", "initial_output", True),
    "llm_verifier": ("part1_none", "final_output", False),
    "full": ("part1_coq_lex", "final_output", False),
}
PART2 = {"full": ("part2_coq_lex", "final_output", False)}


def load_groups() -> dict[int, str]:
    """In-scope sentence id (1-100) -> group letter, from the scope file."""
    groups: dict[int, str] = {}
    group = None
    for line in (ROOT / "data" / "scope_and_sentences.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^### ([A-M])\. .* \(\d+\)\s*$", line)
        if m:
            group = m.group(1)
            continue
        m = re.match(r"^(\d+)\. ", line)
        if m and group:
            groups[int(m.group(1))] = group
    return groups


def load_run(run: str) -> dict[str, dict]:
    lines = (OUT / f"{run[:5]}.jsonl").read_text(encoding="utf-8").splitlines()
    return {r["source_sentence"]: r for r in map(json.loads, filter(str.strip, lines)) if r["category"] == run[6:]}


def stratified_subsample(groups: dict[int, str], rng: random.Random) -> list[int]:
    by_group: dict[str, list[int]] = {}
    for sid, g in sorted(groups.items()):
        by_group.setdefault(g, []).append(sid)
    total = len(groups)
    quota = {g: N_SUBSAMPLE * len(ids) / total for g, ids in by_group.items()}
    alloc = {g: math.floor(q) for g, q in quota.items()}
    left = N_SUBSAMPLE - sum(alloc.values())
    order = sorted(by_group, key=lambda g: (-(quota[g] - alloc[g]), rng.random()))
    for g in order[:left]:
        alloc[g] += 1
    picked = []
    for g in sorted(by_group):
        picked += rng.sample(by_group[g], alloc[g])
    return sorted(picked)


def verdict(record: dict, field: str, single_pass: bool) -> tuple[bool, bool, int]:
    """(accepted, converged, iterations_used) for one system's output."""
    if single_pass:
        ok = record["iteration_records"][0]["wf"] is True
        return ok, ok, 1
    return record["accepted"], record["converged"], record["iterations_used"]


def rows_for(sentence: str, runs: dict[str, dict], systems: dict) -> list[dict]:
    """One row per distinct output string, listing every system that produced it."""
    by_output: dict[str, list[tuple[str, dict, tuple]]] = {}
    for name, (run, field, single) in systems.items():
        rec = runs[run][sentence]
        by_output.setdefault(rec[field], []).append((name, rec, verdict(rec, field, single)))
    rows = []
    for output, producers in by_output.items():
        rows.append({
            "spanish": sentence,
            "guarani": output,
            "conditions": "; ".join(n for n, _, _ in producers),
            "model_name": "; ".join(sorted({r["model_name"] for _, r, _ in producers})),
            "accepted": "; ".join(f"{n}={v[0]}" for n, _, v in producers),
            "converged": "; ".join(f"{n}={v[1]}" for n, _, v in producers),
            "iterations_used": "; ".join(f"{n}={v[2]}" for n, _, v in producers),
        })
    return rows


def main() -> None:
    rng = random.Random(SEED)
    groups = load_groups()
    in_scope = [l.strip() for l in (ROOT / "data" / "in_scope_sentences.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(in_scope) == len(groups) == 100

    ids = stratified_subsample(groups, rng)
    (OUT / "part1_subsample_ids.txt").write_text("\n".join(map(str, ids)) + "\n", encoding="utf-8")

    runs = {run: load_run(run) for run, _, _ in list(SYSTEMS.values()) + list(PART2.values())}

    part1 = []
    for sid in ids:
        for row in rows_for(in_scope[sid - 1], runs, SYSTEMS):
            part1.append({**row, "sentence_id": sid, "group": groups[sid]})
    mixed = [l.strip() for l in (OUT / "mixed_sentences.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    sources = {r["spanish"]: r["source"] for r in csv.DictReader((OUT / "mixed_sources.csv").open(encoding="utf-8"))}
    part2 = []
    for s in mixed:
        for row in rows_for(s, runs, PART2):
            part2.append({**row, "sentence_id": "", "group": sources[s]})

    shuffler = random.Random(SEED)
    sheet, key = [], []
    for part, block in (("1", part1), ("2", part2)):
        shuffler.shuffle(block)
        for n, row in enumerate(block, 1):
            item_id = f"{part}-{n:03d}"
            sheet.append({"part": part, "item_id": item_id, "spanish": row["spanish"],
                          "guarani": row["guarani"], "ok": "", "notes": ""})
            key.append({"item_id": item_id, "part": part, "source_sentence": row["spanish"],
                        "sentence_id": row["sentence_id"], "group": row["group"],
                        "model_name": row["model_name"], "conditions": row["conditions"],
                        "accepted": row["accepted"], "converged": row["converged"],
                        "iterations_used": row["iterations_used"]})

    for name, rows in (("rating_sheet.csv", sheet), ("rating_key.csv", key)):
        with (OUT / name).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print(f"subsample: {len(ids)} ids -> part1_subsample_ids.txt")
    print(f"rating_sheet.csv: {len(part1)} Part 1 rows + {len(part2)} Part 2 rows = {len(sheet)}")


if __name__ == "__main__":
    main()
