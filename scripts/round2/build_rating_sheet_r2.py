"""
build_rating_sheet_r2.py

Round 2 (thinking enabled), Steps 6 and 7.

Step 6, reference answers from round 1. Reads the speaker's returned round 1
spreadsheet (--speaker-xlsx, default results/round1_non-thinking/speaker_round1.xlsx;
otherwise the first .xlsx under results/ with a "Guarani corregido" column)
and joins it to results/round1_non-thinking/rating_key.csv on item_id. Gold for a
sentence = the rated Guaraní string when her "Guarani corregido" cell says ok
("ok", "ok.", "0k", "Ok", ...), otherwise her corrected string; no gold when
the cell is empty. Writes judged_round1.csv (every string she judged, with her
answers) and exact_match.csv / exact_match_summary.md: every rerun output on a
sentence with a gold, marked as equal to a gold after normalization or not.
That rate is a LOWER BOUND: a valid translation that differs from her
version does not match.

Step 7, the new rating sheet. Candidates = distinct Guaraní strings per
sentence across llm_only and spec_dict on the 100 mixed sentences (Part 2).
Removed: (a) the same sentence + string was judged in round 1
(reused_judgment), (b) the string equals a gold after normalization
(matches_gold). Removed rows go to skipped_rows.csv. An empty string
(truncated call) is never sent to a rater: it is removed as empty_output.
Near-misses (normalized edit distance <= 2 from a gold, not equal) stay and
are flagged in the key.

    --no-filter          keep every candidate row (empty outputs still removed)
    --include-inscope    also add the distinct in-scope (Part 1) strings of the
                         four systems that are not already judged or equal to gold

When the speaker's file is not found, Step 6 and the filtering are skipped,
and the sheet header falls back to results/round1_non-thinking/rating_sheet.csv (the
sheet that was sent), with the Sí/No dropdown on its "ok" column.

Writes rating_sheet_round2.xlsx / .csv (no condition names) and
rating_key_round2.csv (do not share). Rows shuffled with seed 42, item ids
R2-001, ... assigned after shuffling.

Run from the project root (after final_metrics_r2.py wrote systems.csv):
    python scripts/round2/build_rating_sheet_r2.py [--no-filter] [--include-inscope]
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "results" / "round2_thinking"
R1 = ROOT / "results" / "round1_non-thinking"
SEED = 42
THINKING = "enabled"

PART1 = {  # system -> (run, output field, single pass); same as final_metrics_r2.py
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
SHEET_SYSTEMS_PART2 = ("llm_only", "spec_dict")  # the only Part 2 systems sent to the speaker

OK_VALUES = {"ok", "ok.", "0k", "0k."}
APOSTROPHES = "’‘ʼʻ´`′'＇"
G_TILDE = "g̃"
G_VARIANTS = ["ĝ", "ǧ", "ğ", "ḡ"]  # ĝ ǧ ğ ḡ, used for g̃ by some keyboards


# ---------------------------------------------------------------------------
# normalization and distance
# ---------------------------------------------------------------------------

def normalize(s: str) -> str:
    """NFC, lowercase, apostrophe variants -> ', g-with-tilde variants -> g̃,
    punctuation stripped (the apostrophe/puso is a letter and is kept),
    whitespace collapsed."""
    s = unicodedata.normalize("NFC", s or "").lower()
    for a in APOSTROPHES:
        s = s.replace(a, "'")
    s = unicodedata.normalize("NFD", s)
    for v in G_VARIANTS:
        s = s.replace(unicodedata.normalize("NFD", v), G_TILDE)
    s = "".join(ch for ch in s if ch == "'" or not unicodedata.category(ch).startswith("P"))
    s = unicodedata.normalize("NFC", s)
    return " ".join(s.split())


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def same_string(a: str, b: str) -> bool:
    """Identity used for 'already judged': NFC + surrounding whitespace only."""
    return unicodedata.normalize("NFC", a).strip() == unicodedata.normalize("NFC", b).strip()


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------

def load_run(run: str) -> dict[str, dict]:
    lines = (OUT / f"{run[:5]}.jsonl").read_text(encoding="utf-8").splitlines()
    return {r["source_sentence"]: r for r in map(json.loads, filter(str.strip, lines)) if r["category"] == run[6:]}


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _fold(s) -> str:
    s = unicodedata.normalize("NFD", str(s or "")).lower()
    return "".join(ch for ch in s if not unicodedata.combining(ch)).strip()


def _header_row(ws) -> tuple[int, list[str]] | None:
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=10, values_only=True), 1):
        if any(_fold(c) == "guarani corregido" for c in row if c is not None):
            return i, ["" if c is None else str(c) for c in row]
    return None


def find_speaker_file(given: Path) -> Path | None:
    import openpyxl
    candidates = [given] if given.exists() else []
    candidates += sorted(p for p in (ROOT / "results").rglob("*.xlsx")
                         if p.resolve() != given.resolve() and not p.name.startswith("~$")
                         and OUT not in p.resolve().parents)
    for p in candidates:
        try:
            wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        except Exception:
            continue
        if any(_header_row(ws) for ws in wb.worksheets):
            return p
    return None


def read_speaker_file(path: Path) -> tuple[list[str], list[dict]]:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        hr = _header_row(ws)
        if hr:
            break
    i, header = hr
    rows = []
    for vals in ws.iter_rows(min_row=i + 1, values_only=True):
        if all(v is None or str(v).strip() == "" for v in vals):
            continue
        rows.append({h: ("" if v is None else str(v)) for h, v in zip(header, vals)})
    return header, rows


def column(header: list[str], *keys: str, exclude: str | None = None) -> str | None:
    for h in header:
        f = _fold(h)
        if any(k in f for k in keys) and not (exclude and exclude in f):
            return h
    return None


def yes_no_columns(header: list[str], rows: list[dict]) -> list[str]:
    """Columns whose header says sí/no, or whose filled cells are mostly sí/no."""
    out = []
    for h in header:
        f = _fold(h)
        vals = [_fold(r.get(h, "")).rstrip(".") for r in rows if str(r.get(h, "")).strip()]
        mostly = vals and sum(v in {"si", "no"} for v in vals) / len(vals) >= 0.8
        if "si/no" in f or "si / no" in f or mostly:
            out.append(h)
    return out


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--speaker-xlsx", type=Path, default=R1 / "speaker_round1.xlsx")
    ap.add_argument("--no-filter", action="store_true", help="keep every candidate row")
    ap.add_argument("--include-inscope", action="store_true",
                    help="also add distinct in-scope (Part 1) strings of the four systems")
    args = ap.parse_args()

    key1 = {r["item_id"]: r for r in read_csv(R1 / "rating_key.csv")}
    sheet1 = {r["item_id"]: r for r in read_csv(R1 / "rating_sheet.csv")}
    runs = {run: load_run(run) for run, _, _ in list(PART1.values()) + list(PART2.values())}
    systems_rows = read_csv(OUT / "systems.csv")
    mixed = [l.strip() for l in (R1 / "mixed_sentences.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    sources = {r["spanish"]: r["source"] for r in csv.DictReader((R1 / "mixed_sources.csv").open(encoding="utf-8"))}
    meta1 = {r["sentence"]: (r["sentence_id"], r["group"]) for r in systems_rows if r["part"] == "1"}

    # ---- Step 6 -----------------------------------------------------------
    speaker = find_speaker_file(args.speaker_xlsx)
    judged: dict[tuple[str, str], dict] = {}   # (sentence, string) -> her row
    golds: dict[str, set[str]] = {}            # sentence -> gold strings
    header: list[str]
    yn_cols: list[str]
    if speaker is None:
        print(f"Step 6: speaker file NOT FOUND ({args.speaker_xlsx} missing, and no .xlsx "
              "with a 'Guarani corregido' column under results/). Step 6 and the Step 7 filtering are skipped.")
        filtering = False
        with (R1 / "rating_sheet.csv").open(encoding="utf-8-sig", newline="") as f:
            header = next(csv.reader(f))
        yn_cols = [h for h in header if h == "ok"]
        print(f"  sheet header falls back to results/round1_non-thinking/rating_sheet.csv: {header}")
    else:
        print(f"Step 6: speaker file {speaker}")
        filtering = not args.no_filter
        header, her_rows = read_speaker_file(speaker)
        yn_cols = yes_no_columns(header, her_rows)
        c_id = column(header, "item")
        c_corr = column(header, "guarani corregido")
        if not c_id:
            sys.exit(f"no item_id column in {speaker}: {header}")
        out_rows = []
        for r in her_rows:
            iid = r[c_id].strip()
            if iid not in key1:
                print(f"  WARNING: item {iid!r} not in rating_key.csv, skipped")
                continue
            k = key1[iid]
            sentence, string = k["source_sentence"], sheet1[iid]["guarani"]
            corr = r[c_corr].strip()
            if _fold(corr) in OK_VALUES:
                gold = string
            else:
                gold = corr or None
            if gold:
                golds.setdefault(sentence, set()).add(gold)
            judged[(sentence, string)] = {**r, "_gold": gold or ""}
            out_rows.append({"item_id": iid, "part": k["part"], "source_sentence": sentence,
                             "guarani": string, "conditions": k["conditions"],
                             **{f"speaker:{h}": r[h] for h in header if h},
                             "gold_from_this_row": gold or ""})
        with (OUT / "judged_round1.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(out_rows[0]))
            w.writeheader()
            w.writerows(out_rows)
        print(f"  judged_round1.csv: {len(out_rows)} strings, {len(golds)} sentences with a gold; "
              f"sí/no columns: {yn_cols}")

        # exact-match check on every rerun output
        em_rows, tally = [], Counter()
        for r in systems_rows:
            g = golds.get(r["sentence"])
            if not g:
                continue
            n_out = normalize(r["output"])
            match = any(n_out == normalize(x) for x in g)
            dist = min(edit_distance(n_out, normalize(x)) for x in g)
            tally[(r["part"], r["system"], "n")] += 1
            tally[(r["part"], r["system"], "match")] += match
            tally[(r["part"], r["system"], "near")] += (not match and dist <= 2)
            em_rows.append({**{k: r[k] for k in ("part", "sentence", "system", "output")},
                            "gold": " | ".join(sorted(g)), "exact_match": match, "edit_distance": dist})
        with (OUT / "exact_match.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(em_rows[0]) if em_rows else ["part"])
            w.writeheader()
            w.writerows(em_rows)
        md = ["# Exact match with the speaker's round 1 reference (LOWER BOUND)", "",
              "Normalized match (NFC, lowercase, punctuation stripped, apostrophe and g-tilde variants unified) "
              "against the gold from round 1. A valid translation that differs from her version does not match, "
              "so these rates are a lower bound on correctness, not an accuracy.", "",
              "| Part | System | Sentences with gold | Exact match | Near miss (dist <= 2) |", "|---|---|---|---|---|"]
        for part, sys_name in sorted({(p, s) for p, s, _ in tally}):
            n = tally[(part, sys_name, "n")]
            m, nm = tally[(part, sys_name, "match")], tally[(part, sys_name, "near")]
            md.append(f"| {part} | {sys_name} | {n} | {m}/{n} ({100 * m / n:.0f}%) | {nm} |")
        (OUT / "exact_match_summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        print("  exact_match.csv, exact_match_summary.md written")

    # ---- Step 7 -----------------------------------------------------------
    def candidates(part: str, sents: list[str], systems: dict, names) -> list[dict]:
        rows = []
        for s in sents:
            by_out: dict[str, list[tuple[str, dict, bool]]] = {}
            for name in names:
                run, field, single = systems[name]
                rec = runs[run][s]
                by_out.setdefault(rec[field], []).append((name, rec, single))
            for output, producers in by_out.items():
                vs = []
                for n, rec, single in producers:
                    if single:
                        ok = rec["iteration_records"][0]["wf"] is True
                        vs.append((n, ok, ok, 1))
                    else:
                        vs.append((n, rec["accepted"], rec["converged"], rec["iterations_used"]))
                sid, grp = meta1.get(s, ("", sources.get(s, "")))
                rows.append({"part": part, "spanish": s, "guarani": output, "sentence_id": sid, "group": grp,
                             "model_name": "; ".join(sorted({r["model_name"] for _, r, _ in producers})),
                             "conditions": "; ".join(v[0] for v in vs),
                             "accepted": "; ".join(f"{v[0]}={v[1]}" for v in vs),
                             "converged": "; ".join(f"{v[0]}={v[2]}" for v in vs),
                             "iterations_used": "; ".join(f"{v[0]}={v[3]}" for v in vs)})
        return rows

    cands = candidates("2", mixed, PART2, SHEET_SYSTEMS_PART2)
    if args.include_inscope:
        sents1 = list(dict.fromkeys(r["sentence"] for r in systems_rows if r["part"] == "1"))
        cands += candidates("1", sents1, PART1, list(PART1))

    keep, skipped, reasons = [], [], Counter()
    for row in cands:
        s, g = row["spanish"], row["guarani"]
        reason, applied = None, ""
        prior = next((v for (ps, pg), v in judged.items() if ps == s and same_string(pg, g)), None)
        if not g.strip():
            reason, applied = "empty_output", "not rated (empty model output, truncated call)"
        elif filtering and prior is not None:
            reason = "reused_judgment"
            applied = "; ".join(f"{h}={prior.get(h, '')}" for h in header if h and h in prior)
        elif filtering and any(normalize(g) == normalize(x) for x in golds.get(s, ())):
            reason, applied = "matches_gold", "correct (equals round 1 gold after normalization)"
        if reason:
            reasons[(row["part"], reason)] += 1
            skipped.append({"part": row["part"], "sentence": s, "string": g, "systems": row["conditions"],
                            "reason": reason, "judgment_applied": applied})
        else:
            gs = golds.get(s, ())
            near = [x for x in gs if normalize(g) != normalize(x) and edit_distance(normalize(g), normalize(x)) <= 2]
            keep.append({**row, "near_miss_of_gold": near[0] if near else ""})

    with (OUT / "skipped_rows.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["part", "sentence", "string", "systems", "reason", "judgment_applied"])
        w.writeheader()
        w.writerows(skipped)

    random.Random(SEED).shuffle(keep)
    c_id = column(header, "item") or "item_id"
    c_part = column(header, "part") or "part"
    c_es = column(header, "spanish", "espan", "castellano") or "spanish"
    c_gn = column(header, "guarani", exclude="corregido") or "guarani"
    sheet, key = [], []
    for n, row in enumerate(keep, 1):
        iid = f"R2-{n:03d}"
        sheet.append({h: {c_id: iid, c_part: row["part"], c_es: row["spanish"], c_gn: row["guarani"]}.get(h, "")
                      for h in header})
        key.append({"item_id": iid, "part": row["part"], "source_sentence": row["spanish"],
                    "sentence_id": row["sentence_id"], "group": row["group"], "model_name": row["model_name"],
                    "conditions": row["conditions"], "accepted": row["accepted"], "converged": row["converged"],
                    "iterations_used": row["iterations_used"], "near_miss_of_gold": row["near_miss_of_gold"],
                    "thinking": THINKING})

    with (OUT / "rating_sheet_round2.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(sheet)
    key_cols = list(read_csv(R1 / "rating_key.csv")[0]) + ["near_miss_of_gold", "thinking"]
    with (OUT / "rating_key_round2.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=key_cols)
        w.writeheader()
        w.writerows(key)

    import openpyxl
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "rating"
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in sheet:
        ws.append([r[h] for h in header])
    last = max(ws.max_row, 2)
    for h in yn_cols:
        col = get_column_letter(header.index(h) + 1)
        dv = DataValidation(type="list", formula1='"Sí,No"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{last}")
    for i, h in enumerate(header, 1):
        width = max([len(str(h))] + [len(str(r[h])) for r in sheet]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 8), 70)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    wb.save(OUT / "rating_sheet_round2.xlsx")

    print(f"Step 7: {len(cands)} candidate rows "
          f"({sum(r['part'] == '2' for r in cands)} mixed"
          f"{', ' + str(sum(r['part'] == '1' for r in cands)) + ' in-scope' if args.include_inscope else ''}); "
          f"filtering {'on' if filtering else 'OFF'}")
    for (part, reason), c in sorted(reasons.items()):
        print(f"  removed part {part} {reason}: {c}")
    print(f"  rows to send: {len(sheet)} -> rating_sheet_round2.xlsx/.csv; key rating_key_round2.csv; "
          f"near misses flagged: {sum(bool(k['near_miss_of_gold']) for k in key)}; "
          f"sí/no dropdown on: {yn_cols}")


if __name__ == "__main__":
    main()
