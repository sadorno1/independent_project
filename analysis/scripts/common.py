"""
Shared loaders and helpers for the Guaraní rating analyses.

Everything here reads inputs only (rating workbooks in "carlos lugo/" and the
run outputs in results/). Conventions:
- Strings are matched after NFC normalization, whitespace collapsing and lowercasing.
- One cell per real output row in the run files; never cross conditions with modes.
- Round 3 ratings: y = correct, n = incorrect. Round 2: Y, Y- correct (lenient),
  only Y correct (strict).
"""
from __future__ import annotations

import json
import math
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd

# ---------------------------------------------------------------- paths
ROOT = Path(__file__).resolve().parents[2]
DA = ROOT / "analysis"
RATINGS_DIR = ROOT / "carlos lugo"
R3_DIR = ROOT / "results" / "inscope_v3"
R2_DIR = ROOT / "results" / "round2_thinking"
OUT_DIR = DA / "outputs"
TABLES_DIR = OUT_DIR / "tables"
FIG_DIR = OUT_DIR / "figures"
REPORTS_DIR = DA / "reports"

# ---------------------------------------------------------------- design
R3_CONDS = ["llm_only", "llm_spec", "llm_verifier", "full"]
R2_CONDS = ["llm_only", "spec_dict", "llm_verifier", "full"]
LOOP_CONDS = ["llm_verifier", "full"]          # conditions whose output went through the correction loop
MODES = ["off", "on"]
# condition -> (run, which output of that run is the condition's output)
R3_RUN = {"llm_only": ("none", "initial"), "llm_spec": ("coq", "initial"),
          "llm_verifier": ("none", "final"), "full": ("coq_lex", "final")}
R2_RUN = {"llm_only": ("none_thinking", "initial"), "spec_dict": ("coq_lex_thinking", "initial"),
          "llm_verifier": ("none_thinking", "final"), "full": ("coq_lex_thinking", "final")}
R2_THINKING = "enabled"
LOW_N = 15
Z = 1.959963984540054

SANITY = {
    "R3_overall": (280, 400),
    "R3_llm_only": (69, 100), "R3_llm_spec": (61, 100), "R3_llm_verifier": (68, 100), "R3_full": (82, 100),
    "R2_lenient": (92, 131), "R2_strict": (59, 131),
}


def setup_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


# ---------------------------------------------------------------- strings
def norm(s) -> str | None:
    if s is None or (isinstance(s, float) and math.isnan(s)):
        return None
    s = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(s))).strip().lower()
    return s or None


def split_list(s) -> list[str]:
    return [x.strip() for x in str(s).split(";") if x.strip()]


def to_bool(v) -> bool | None:
    if isinstance(v, bool):
        return v
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    s = str(v).strip().lower()
    return True if s == "true" else False if s == "false" else None


def find_file(*tokens: str) -> Path:
    """The one workbook in RATINGS_DIR whose squashed name contains all tokens."""
    def squash(x: str) -> str:
        return re.sub(r"[^a-z0-9]", "", x.lower())
    hits = [p for p in RATINGS_DIR.glob("*.xlsx")
            if not p.name.startswith("~$") and all(squash(t) in squash(p.stem) for t in tokens)]
    if len(hits) != 1:
        sys.exit(f"Expected one file matching {tokens} in {RATINGS_DIR}, found {[h.name for h in hits]}")
    return hits[0]


# ---------------------------------------------------------------- statistics
def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + Z * Z / n
    c = (p + Z * Z / (2 * n)) / d
    h = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / d
    return c - h, c + h


def pct(k, n, digits=1) -> float:
    return round(100 * k / n, digits) if n else float("nan")


def ci_str(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return "" if n == 0 else f"{100 * lo:.1f}-{100 * hi:.1f}"


def acc_row(k: int, n: int, **keys) -> dict:
    lo, hi = wilson(k, n)
    return {**keys, "correct": k, "rated": n, "accuracy_pct": pct(k, n),
            "ci95_low_pct": round(100 * lo, 1), "ci95_high_pct": round(100 * hi, 1),
            "low_n": n < LOW_N}


def binom_two_sided(x: int, n: int) -> float:
    """Exact two-sided binomial p at p = 0.5 (exact McNemar on discordant pairs, sign test)."""
    if n == 0:
        return 1.0
    k = min(x, n - x)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def clopper_pearson(k: int, n: int) -> tuple[float, float]:
    from scipy.stats import beta
    if n == 0:
        return float("nan"), float("nan")
    lo = 0.0 if k == 0 else beta.ppf(0.025, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(0.975, k + 1, n - k)
    return float(lo), float(hi)


def paired_odds_ratio(b: int, c: int) -> tuple[float, float, float]:
    """Conditional (McNemar) odds ratio b/c with an exact CI from b ~ Bin(b + c, p)."""
    if b + c == 0:
        return float("nan"), float("nan"), float("nan")
    lo, hi = clopper_pearson(b, b + c)
    f = lambda p: p / (1 - p) if p < 1 else float("inf")
    return (b / c if c else float("inf")), f(lo), f(hi)


def newcombe_paired(a: int, b: int, c: int, d: int) -> tuple[float, float, float]:
    """p1 - p2 for paired binary data with Newcombe's (1998, method 10) 95% CI.
    a = both correct, b = only first correct, c = only second, d = neither."""
    n = a + b + c + d
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    p1, p2 = (a + b) / n, (a + c) / n
    l1, u1 = wilson(a + b, n)
    l2, u2 = wilson(a + c, n)
    den = (a + b) * (c + d) * (a + c) * (b + d)
    phi = (a * d - b * c) / math.sqrt(den) if den > 0 else 0.0
    delta = p1 - p2
    dl = math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))
    du = math.sqrt(max(0.0, (u1 - p1) ** 2 - 2 * phi * (u1 - p1) * (p2 - l2) + (p2 - l2) ** 2))
    return delta, delta - dl, delta + du


def holm(pvals) -> list[float]:
    """Holm-Bonferroni adjusted p-values (NaN entries are left as NaN)."""
    idx = [i for i, p in enumerate(pvals) if p is not None and not math.isnan(p)]
    m = len(idx)
    out = [float("nan")] * len(pvals)
    running = 0.0
    for rank, i in enumerate(sorted(idx, key=lambda i: pvals[i])):
        running = max(running, min(1.0, (m - rank) * pvals[i]))
        out[i] = running
    return out


def dunn_test(groups: dict[str, list[float]]) -> pd.DataFrame:
    """Dunn's post hoc test (tie-corrected) after Kruskal-Wallis; Holm-adjusted."""
    from itertools import combinations
    from scipy.stats import norm as normal, rankdata
    labels = [g for g in groups if len(groups[g])]
    allv = [v for g in labels for v in groups[g]]
    N = len(allv)
    ranks = rankdata(allv)
    pos, mean_rank = 0, {}
    for g in labels:
        n = len(groups[g])
        mean_rank[g] = ranks[pos:pos + n].mean()
        pos += n
    counts = pd.Series(allv).value_counts().values
    tie = sum(t ** 3 - t for t in counts) / (12 * (N - 1)) if N > 1 else 0
    rows = []
    for g1, g2 in combinations(labels, 2):
        se = math.sqrt((N * (N + 1) / 12 - tie) * (1 / len(groups[g1]) + 1 / len(groups[g2])))
        z = (mean_rank[g1] - mean_rank[g2]) / se if se > 0 else float("nan")
        rows.append({"group_1": g1, "group_2": g2, "mean_rank_1": round(mean_rank[g1], 2),
                     "mean_rank_2": round(mean_rank[g2], 2), "z": round(z, 3),
                     "p_raw": 2 * (1 - normal.cdf(abs(z))) if not math.isnan(z) else float("nan")})
    df = pd.DataFrame(rows)
    if len(df):
        df["p_holm"] = holm(df["p_raw"].tolist())
    return df


# ---------------------------------------------------------------- ratings
def r3_rating(v) -> float:
    s = norm(v)
    if s is None:
        return float("nan")
    if s in {"y", "yes", "sí", "si", "1"}:
        return 1.0
    if s in {"n", "no", "0"}:
        return 0.0
    raise ValueError(f"Unrecognized Round 3 rating {v!r}")


def r2_rating(v) -> str | None:
    s = norm(v)
    if s is None:
        return None
    s = s.replace(" ", "").upper()
    if s in {"Y", "N", "Y-"}:
        return s
    raise ValueError(f"Unrecognized Round 2 rating {v!r}")


LENIENT = {"Y": 1, "Y-": 1, "N": 0}
STRICT = {"Y": 1, "Y-": 0, "N": 0}


# ---------------------------------------------------------------- Round 3 (in scope)
def load_r3_master() -> pd.DataFrame:
    master = pd.read_excel(find_file("master", "ratings", "third"), sheet_name="rating")
    master["n"] = master["guarani"].map(norm)
    master["sp"] = master["spanish"].map(norm)
    master["y"] = master["Correcto?"].map(r3_rating)
    master["conds"] = master["conditions"].map(split_list)
    master["modes"] = master["thinking_mode"].map(split_list)
    return master


def load_r3_cells(master: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One cell per row of results/inscope_v3/outputs.csv, rated from the master row with
    the same sentence and normalized string whose modes and conditions include the cell."""
    out = pd.read_csv(R3_DIR / "outputs.csv")
    out["n"] = out["guarani"].map(norm)
    cells, unmatched = [], []
    for o in out.itertuples(index=False):
        cand = master[(master.sentence_id == o.sentence_id) & (master.n == o.n)]
        exact = cand[[o.thinking_mode in m and o.system in c for m, c in zip(cand.modes, cand.conds)]]
        by_mode = cand[[o.thinking_mode in m for m in cand.modes]]
        pick, how = ((exact, "exact") if len(exact) else (by_mode, "mode only") if len(by_mode)
                     else (cand, "string only") if len(cand) else (None, "unmatched"))
        if pick is None or len(pick) != 1:
            unmatched.append({"sentence_id": o.sentence_id, "system": o.system, "thinking_mode": o.thinking_mode,
                              "guarani": o.guarani,
                              "issue": how if pick is None else f"{len(pick)} candidate rows ({how})"})
        row = pick.iloc[0] if pick is not None and len(pick) else None
        cells.append({"round": "R3", "sentence_id": o.sentence_id, "group": o.group, "condition": o.system,
                      "thinking_mode": o.thinking_mode, "run": o.run, "spanish": o.spanish, "guarani": o.guarani,
                      "item_id": None if row is None else row.item_id,
                      "correct": float("nan") if row is None else row.y, "match": how})
    return pd.DataFrame(cells), pd.DataFrame(unmatched)


# ---------------------------------------------------------------- Round 2 (out of scope)
def load_round2() -> dict:
    """SAMANTA2 ratings with conditions looked up in results/round2_thinking/systems.csv (part 2),
    falling back to Master Rating (Round 1) "Out of scope" rows with Round == R2.
    Returns s2 (one row per rated output), cells (one per rated sentence x condition), systems, coverage."""
    s2 = pd.read_excel(find_file("samanta2", "second"), sheet_name="Rate")
    footer = [str(f).strip() for f in s2[s2["ID"].isna()].to_numpy().ravel().tolist() if norm(f)]
    s2 = s2[s2["ID"].notna()].copy()
    s2["ID"] = s2["ID"].astype(int)
    s2["rating"] = s2["Correct (y/n)"].map(r2_rating)
    s2["n"] = s2["Guaraní output"].map(norm)
    s2["sp"] = s2["Spanish"].map(norm)

    sy = pd.read_csv(R2_DIR / "systems.csv")
    sy = sy[sy["part"] == 2].copy()
    sy["n"] = sy["output"].map(norm)
    sy["sp"] = sy["sentence"].map(norm)
    lookup = sy.groupby("n")["system"].apply(lambda x: sorted(set(x), key=R2_CONDS.index))

    r1 = pd.read_excel(find_file("master", "rating", "round1"), sheet_name="Out of scope")
    r1 = r1[r1["Round"].astype(str).str.strip() == "R2"].copy()
    r1["n"] = r1["Guaraní output"].map(norm)
    fallback = r1.groupby("n")["Condition key"].apply(lambda x: sorted(set(x)))

    conds, src = [], []
    for n in s2["n"]:
        if n in lookup.index:
            conds.append(lookup[n]); src.append("round2_thinking/systems.csv")
        elif n in fallback.index:
            conds.append(fallback[n]); src.append("Master Rating (Round 1) R2")
        else:
            conds.append(["unassigned"]); src.append("unassigned")
    s2["conditions"] = [";".join(c) for c in conds]
    s2["condition_list"] = conds
    s2["source"] = src
    s2["thinking"] = [R2_THINKING if x == "round2_thinking/systems.csv" else "unknown" for x in src]
    s2["lenient"] = s2["rating"].map(LENIENT)
    s2["strict"] = s2["rating"].map(STRICT)
    s2["group"] = s2["sp"].map(dict(zip(sy.sp, sy.group)))

    sent = set(s2["sp"])
    rated_n = set(s2.loc[s2["rating"].notna(), "n"])
    cov = []
    for c in R2_CONDS:
        g = sy[(sy.system == c) & sy.sp.isin(sent)]
        cov.append({"condition": c, "sentences_in_sheet": len(sent), "outputs_for_those_sentences": len(g),
                    "outputs_rated": int(g.n.isin(rated_n).sum()),
                    "outputs_not_rated": int((~g.n.isin(rated_n)).sum())})

    rating_of = s2.dropna(subset=["rating"]).set_index("n")["rating"].to_dict()
    cells = sy[sy.sp.isin(sent)][["sentence", "sp", "group", "system", "output", "n"]].rename(
        columns={"system": "condition", "output": "guarani"}).copy()
    cells.insert(0, "round", "R2")
    cells["thinking_mode"] = R2_THINKING
    cells["run"] = cells["condition"].map(lambda c: R2_RUN[c][0])
    cells["rating"] = cells["n"].map(rating_of)
    cells["lenient"] = cells["rating"].map(LENIENT)
    cells["strict"] = cells["rating"].map(STRICT)
    return {"s2": s2, "cells": cells.drop(columns="n"), "systems": sy, "coverage": pd.DataFrame(cov),
            "footer": footer, "match_counts": s2["source"].value_counts().to_dict()}


# ---------------------------------------------------------------- sanity checks
def sanity_check(r3_cells: pd.DataFrame, s2: pd.DataFrame) -> list[str]:
    got = {}
    r = r3_cells[r3_cells.correct.notna()]
    got["R3_overall"] = (int(r.correct.sum()), len(r))
    for c in R3_CONDS:
        g = r[r.condition == c]
        got[f"R3_{c}"] = (int(g.correct.sum()), len(g))
    q = s2[s2.rating.notna()]
    got["R2_lenient"] = (int(q.lenient.sum()), len(q))
    got["R2_strict"] = (int(q.strict.sum()), len(q))
    return [f"{k}: expected {SANITY[k][0]}/{SANITY[k][1]}, got {v[0]}/{v[1]}"
            for k, v in got.items() if v != SANITY[k]]


def require_sanity(r3_cells: pd.DataFrame, s2: pd.DataFrame) -> None:
    bad = sanity_check(r3_cells, s2)
    if bad:
        print("SANITY CHECK FAILED, no outputs written:")
        for b in bad:
            print("  " + b)
        sys.exit(2)
    print("Sanity checks passed (R3 280/400; R2 92/131 lenient, 59/131 strict).")


# ---------------------------------------------------------------- run logs
def _verdict(rec: dict) -> tuple[str, str | None]:
    """('pass' | 'fail' | 'no_check', failed predicate) for one iteration record."""
    fp = rec.get("failed_predicate")
    if fp == "EMPTY_OUTPUT":
        return "no_check", fp
    if to_bool(rec.get("wf")) is True:
        return "pass", None
    return "fail", fp or "UNKNOWN"


def _run_row(rec: dict, final_override: tuple[str, str | None] | None) -> dict:
    its = rec["iteration_records"]
    if isinstance(its, str):
        its = json.loads(its)
    checks = [r for r in its if r.get("failed_predicate") != "EMPTY_OUTPUT"]
    first_v, first_p = _verdict(its[0])
    final_checked = its[-1]["guarani_output"] == rec["final_output"]
    if final_checked:
        final_v, final_p, final_src = (*_verdict(its[-1]), "loop")
    elif final_override is not None:
        final_v, final_p, final_src = (*final_override, "post hoc")
    else:
        final_v, final_p, final_src = "unverified", None, "missing"
    accepted = bool(to_bool(rec["accepted"]))
    empty = any(r.get("failed_predicate") == "EMPTY_OUTPUT" for r in its)
    label = ("stopped_empty" if empty and not accepted else "first_pass" if first_v == "pass"
             else "corrected" if accepted else "never_passed")
    preds = [p for p in (_verdict(r)[1] for r in checks) if p]
    if final_v == "fail" and final_p:
        preds.append(final_p)
    iters = int(rec["iterations_used"])
    return {"initial_output": rec["initial_output"], "final_output": rec["final_output"],
            "accepted": accepted, "iterations": iters, "n_records": len(its),
            "iteration_outputs": " || ".join(r["guarani_output"] for r in its),
            "predicate_history": " > ".join(str(_verdict(r)[1] or "PASS") for r in its),
            "first_verdict": first_v, "first_predicate": first_p,
            "final_verdict": final_v, "final_predicate": final_p, "final_verdict_source": final_src,
            "final_from_unchecked_call": not final_checked,
            "label": label, "iter_cat": (str(iters) if accepted else "cap hit"),
            "predicates_ever": sorted(set(preds))}


def load_r3_runs() -> pd.DataFrame:
    meta = pd.read_csv(R3_DIR / "sentences_meta.csv")
    sid_of = {norm(s): i for s, i in zip(meta.spanish, meta.sentence_id)}
    group_of = dict(zip(meta.sentence_id, meta.group))
    rows = []
    for f in sorted((R3_DIR / "runs").glob("*.jsonl")):
        mode, run = f.stem.split("_", 1)
        for line in f.open(encoding="utf-8"):
            rec = json.loads(line)
            sid = sid_of[norm(rec["source_sentence"])]
            rows.append({"round": "R3", "thinking_mode": mode, "run": run, "sentence_id": sid,
                         "group": group_of[sid], "spanish": rec["source_sentence"], **_run_row(rec, None)})
    return pd.DataFrame(rows)


def load_r2_runs() -> pd.DataFrame:
    ph = {}
    for line in (R2_DIR / "posthoc_final_verdicts.jsonl").open(encoding="utf-8"):
        p = json.loads(line)
        if not p["run"].startswith("part2_"):
            continue
        v = ("pass", None) if to_bool(p.get("wf")) else ("fail", p.get("failed_predicate") or
                                                         ("PARSE_ERROR" if to_bool(p.get("parse_error")) else "UNKNOWN"))
        ph[(p["run"][len("part2_"):], norm(p["source_sentence"]), norm(p["final_output"]))] = v
    sy = pd.read_csv(R2_DIR / "systems.csv")
    group_of = {norm(s): g for s, g in zip(sy[sy.part == 2].sentence, sy[sy.part == 2].group)}
    rows = []
    for line in (R2_DIR / "part2.jsonl").open(encoding="utf-8"):
        rec = json.loads(line)
        key = (rec["category"], norm(rec["source_sentence"]), norm(rec["final_output"]))
        rows.append({"round": "R2", "thinking_mode": R2_THINKING, "run": rec["category"],
                     "sentence_id": norm(rec["source_sentence"]), "group": group_of.get(norm(rec["source_sentence"])),
                     "spanish": rec["source_sentence"], **_run_row(rec, ph.get(key))})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- output
def md_table(df: pd.DataFrame | None, max_rows: int | None = None) -> str:
    if df is None or len(df) == 0:
        return "_none_\n"
    extra = ""
    if max_rows and len(df) > max_rows:
        extra = f"\n_{len(df) - max_rows} more rows in the workbook._\n"
        df = df.head(max_rows)
    cols = list(df.columns)

    def fmt(v):
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return ""
        if isinstance(v, float):
            return f"{v:.4g}" if abs(v) < 1e-3 and v != 0 else f"{v:.4f}".rstrip("0").rstrip(".")
        return str(v).replace("|", "\\|").replace("\n", " ")
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(fmt(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines) + "\n" + extra


def write_workbook(sheets: dict[str, pd.DataFrame], xlsx: Path, csv_prefix: str) -> None:
    """Writes every table to one xlsx (one sheet each) and to TABLES_DIR/<prefix>__<name>.csv."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    for old in TABLES_DIR.glob(f"{csv_prefix}__*.csv"):
        old.unlink()
    with pd.ExcelWriter(xlsx, engine="openpyxl") as xw:
        for name, df in sheets.items():
            df = df if len(df.columns) else pd.DataFrame({"note": ["none"]})
            df = df.map(lambda v: "; ".join(map(str, v)) if isinstance(v, (list, tuple, set)) else v)
            df.to_csv(TABLES_DIR / f"{csv_prefix}__{name}.csv", index=False, encoding="utf-8-sig")
            sheet = name[:31]
            df.to_excel(xw, sheet_name=sheet, index=False)
            ws = xw.sheets[sheet]
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max(len(str(c.value)) if c.value is not None else 0 for c in col[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 60)
