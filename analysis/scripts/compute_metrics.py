"""
Accuracy metrics for the native-speaker ratings (Carlos Lugo), Rounds 2 and 3.

Run:  python analysis/scripts/compute_metrics.py   (or run_all.py)
Writes analysis/outputs/metrics.xlsx, analysis/outputs/tables/metrics__*.csv
and analysis/reports/metrics.md. Inputs are read only.

Round 3 cells are the 400 real outputs in results/inscope_v3/outputs.csv (sentence x
condition x thinking mode). Round 2 conditions come from results/round2_thinking/systems.csv
(part 2) by normalized string; an output produced by several conditions counts in each
condition but once overall. Wilson 95% CIs; paired differences use Newcombe's interval and
an exact McNemar test. Statistics on fewer than 15 cases are flagged low_n.
"""
from __future__ import annotations

import json
import math
from itertools import combinations

import pandas as pd

from common import (OUT_DIR, R2_CONDS, R3_CONDS, R3_DIR, REPORTS_DIR, R3_RUN, acc_row, binom_two_sided,
                    find_file, load_r3_cells, load_r3_master, load_round2, md_table, newcombe_paired, norm,
                    r3_rating, require_sanity, setup_stdout, wilson, write_workbook, LOW_N)


# ---------------------------------------------------------------- Round 3 checks
def check_round3_runs(master: pd.DataFrame, cells: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, tuple]:
    issues = []
    key = pd.read_csv(R3_DIR / "rating_key.csv").set_index("item_id")
    for r in master.itertuples(index=False):
        if r.item_id not in key.index:
            issues.append({"check": "item_id missing from rating_key.csv", "item_id": r.item_id, "detail": r.guarani})
            continue
        if norm(key.at[r.item_id, "guarani"]) != r.n:
            issues.append({"check": "Guaraní differs from rating_key.csv", "item_id": r.item_id,
                           "detail": f"master={r.guarani!r} key={key.at[r.item_id, 'guarani']!r}"})
        if norm(key.at[r.item_id, "source_sentence"]) != r.sp:
            issues.append({"check": "Spanish differs from rating_key.csv", "item_id": r.item_id, "detail": r.spanish})
    used = set(cells["item_id"].dropna())
    for r in master[~master.item_id.isin(used)].itertuples(index=False):
        issues.append({"check": "rated row matches no output in outputs.csv", "item_id": r.item_id, "detail": r.guarani})

    meta = pd.read_csv(R3_DIR / "sentences_meta.csv")
    sid_of = {norm(s): i for s, i in zip(meta.spanish, meta.sentence_id)}
    out = pd.read_csv(R3_DIR / "outputs.csv")
    raw = {}
    for f in sorted((R3_DIR / "runs").glob("*.jsonl")):
        mode, run = f.stem.split("_", 1)
        for line in f.open(encoding="utf-8"):
            rec = json.loads(line)
            raw[(mode, run, sid_of.get(norm(rec["source_sentence"])))] = rec
    for o in out.itertuples(index=False):
        rec = raw.get((o.thinking_mode, o.run, o.sentence_id))
        field = R3_RUN[o.system][1] + "_output"
        if rec is None:
            issues.append({"check": "output missing from runs/*.jsonl", "item_id": None,
                           "detail": f"{o.thinking_mode}/{o.run}/sentence {o.sentence_id}"})
        elif norm(rec[field]) != norm(o.guarani):
            issues.append({"check": "outputs.csv differs from runs/*.jsonl", "item_id": None,
                           "detail": f"{o.thinking_mode}/{o.system}/sentence {o.sentence_id}: "
                                     f"{o.guarani!r} vs {rec[field]!r}"})

    real = set(zip(cells.item_id, cells.condition, cells.thinking_mode))
    recon = []
    for r in master.itertuples(index=False):
        for c in r.conds:
            for m in r.modes:
                if (r.item_id, c, m) not in real:
                    recon.append({"item_id": r.item_id, "sentence_id": r.sentence_id, "condition": c,
                                  "thinking_mode": m, "guarani": r.guarani, "rating": r.y})
    rated = master[master.y.notna()]
    totals = (sum(len(c) * len(m) for c, m in zip(master.conds, master.modes)),
              sum(len(c) * len(m) for c, m in zip(rated.conds, rated.modes)),
              sum(len(c) * len(m) for c, m, y in zip(rated.conds, rated.modes, rated.y) if y == 1))
    return pd.DataFrame(issues, columns=["check", "item_id", "detail"]), pd.DataFrame(recon), totals


def check_actualizacion(master: pd.DataFrame) -> dict:
    upd = pd.read_excel(find_file("actualizacion", "third"), header=1)
    col = next(c for c in upd.columns if "correcta" in str(c).lower())
    upd = upd[upd["item_id"].notna()].copy()
    upd["y"] = upd[col].map(r3_rating)
    m = master.set_index("item_id")
    rows = []
    for r in upd.itertuples(index=False):
        if r.item_id not in m.index:
            rows.append({"item_id": r.item_id, "issue": "not in master"})
            continue
        if not (r.y == m.at[r.item_id, "y"] or (pd.isna(r.y) and pd.isna(m.at[r.item_id, "y"]))):
            rows.append({"item_id": r.item_id, "issue": f"rating: update={r.y} master={m.at[r.item_id, 'y']}"})
        if norm(r.guarani) != m.at[r.item_id, "n"]:
            rows.append({"item_id": r.item_id, "issue": f"Guaraní differs: {r.guarani!r}"})
    bad = sum(1 for x in rows if x["issue"].startswith(("rating", "not in")))
    return {"items": len(upd), "agree": len(upd) - bad, "issues": pd.DataFrame(rows, columns=["item_id", "issue"])}


# ---------------------------------------------------------------- paired comparisons
def paired_row(x: pd.Series, y: pd.Series, sentence, **keys) -> dict:
    x, y = x.astype(int).values, y.astype(int).values
    a = int(((x == 1) & (y == 1)).sum()); b = int(((x == 1) & (y == 0)).sum())
    c = int(((x == 0) & (y == 1)).sum()); d = int(((x == 0) & (y == 0)).sum())
    n = a + b + c + d
    delta, lo, hi = newcombe_paired(a, b, c, d)
    l1, h1 = wilson(a + b, n); l2, h2 = wilson(a + c, n)
    diff = pd.Series(x - y, index=sentence).groupby(level=0).sum()
    pos, neg = int((diff > 0).sum()), int((diff < 0).sum())
    return {**keys, "pairs": n,
            "acc_first_pct": round(100 * (a + b) / n, 1), "first_ci95": f"{100 * l1:.1f}-{100 * h1:.1f}",
            "acc_second_pct": round(100 * (a + c) / n, 1), "second_ci95": f"{100 * l2:.1f}-{100 * h2:.1f}",
            "diff_pp": round(100 * delta, 1), "diff_ci95_low_pp": round(100 * lo, 1),
            "diff_ci95_high_pp": round(100 * hi, 1),
            "only_first_correct": b, "only_second_correct": c,
            "mcnemar_exact_p": round(binom_two_sided(b, b + c), 4),
            "sentences_first_better": pos, "sentences_second_better": neg,
            "sentence_sign_test_p": round(binom_two_sided(pos, pos + neg), 4), "low_n": n < LOW_N}


# ---------------------------------------------------------------- Round 3 metrics
def round3_metrics(cells: pd.DataFrame) -> dict[str, pd.DataFrame]:
    rated = cells[cells.correct.notna()]
    order = {c: i for i, c in enumerate(R3_CONDS)}
    key = lambda s: s.map(order) if s.name == "condition" else s

    def table(by):
        rows = []
        for keys, g in rated.groupby(by, sort=False):
            keys = keys if isinstance(keys, tuple) else (keys,)
            rows.append(acc_row(int(g.correct.sum()), len(g), **dict(zip(by, keys))))
        return pd.DataFrame(rows)

    t = {"R3_A_condition": table(["condition"]).sort_values("condition", key=key),
         "R3_A_mode": table(["thinking_mode"]).sort_values("thinking_mode"),
         "R3_A_cond_x_mode": table(["condition", "thinking_mode"]).sort_values(["condition", "thinking_mode"], key=key),
         "R3_A_overall": pd.DataFrame([acc_row(int(rated.correct.sum()), len(rated), scope="all cells")]),
         "R3_B_group": table(["group"]).sort_values("group"),
         "R3_B_cond_x_group": table(["condition", "group"]).sort_values(["group", "condition"], key=key)}

    n_sent = cells.sentence_id.nunique()
    rows = []
    for c in R3_CONDS + ["any condition"]:
        g = rated if c == "any condition" else rated[rated.condition == c]
        per = g.groupby("sentence_id").correct.agg(["sum", "count"])
        rows.append({"condition": c, "sentences": n_sent, "sentences_with_rated_outputs": len(per),
                     "at_least_one_correct": int((per["sum"] > 0).sum()),
                     "all_correct": int((per["sum"] == per["count"]).sum()),
                     "all_wrong": int((per["sum"] == 0).sum())})
    t["R3_C_sentence"] = pd.DataFrame(rows)

    piv = rated.pivot_table(index=["sentence_id", "thinking_mode"], columns="condition", values="correct")
    rows = []
    for mode in ["both", "off", "on"]:
        sub = piv if mode == "both" else piv.xs(mode, level="thinking_mode", drop_level=False)
        for c1, c2 in combinations(R3_CONDS, 2):
            p = sub[[c1, c2]].dropna()
            rows.append(paired_row(p[c1], p[c2], p.index.get_level_values("sentence_id"),
                                   comparison=f"{c1} - {c2}", thinking_mode=mode, pair_unit="sentence x mode"))
    t["R3_D_conditions"] = pd.DataFrame(rows)

    pivm = rated.pivot_table(index=["sentence_id", "condition"], columns="thinking_mode", values="correct")
    rows = []
    for c in ["all conditions"] + R3_CONDS:
        sub = pivm if c == "all conditions" else pivm.xs(c, level="condition", drop_level=False)
        p = sub[["on", "off"]].dropna()
        rows.append(paired_row(p["on"], p["off"], p.index.get_level_values("sentence_id"),
                               comparison="thinking on - off", condition=c, pair_unit="sentence x condition"))
    t["R3_D_thinking"] = pd.DataFrame(rows)
    return t


# ---------------------------------------------------------------- Round 2 metrics
def round2_metrics(s2: pd.DataFrame, cells: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], int]:
    rated = s2[s2.rating.notna()]
    rows = []

    def add(g, **keys):
        for v in ["lenient", "strict"]:
            rows.append(acc_row(int(g[v].sum()), len(g), **keys, version=v))
    add(rated, scope="overall (each output once)")
    ex = rated.explode("condition_list")
    for c in R2_CONDS + ["unassigned"]:
        g = ex[ex.condition_list == c]
        if len(g):
            add(g, scope=f"condition: {c}")
    for th, g in rated.groupby("thinking"):
        add(g, scope=f"thinking: {th}")
    shared = int((rated.condition_list.map(len) > 1).sum())
    t = {"R2_E_accuracy": pd.DataFrame(rows),
         "R2_E_rating_counts": (rated.rating.value_counts().reindex(["Y", "Y-", "N"], fill_value=0)
                                .rename_axis("rating").reset_index(name="outputs"))}

    rc = cells[cells.rating.notna()]
    rows = []
    for v in ["lenient", "strict"]:
        for g, d in rated.groupby("group"):
            rows.append(acc_row(int(d[v].sum()), len(d), group=g, condition="all (each output once)", version=v))
        for (g, c), d in rc.groupby(["group", "condition"]):
            rows.append(acc_row(int(d[v].sum()), len(d), group=g, condition=c, version=v))
    order = {c: i for i, c in enumerate(["all (each output once)"] + R2_CONDS)}
    t["R2_B_group"] = pd.DataFrame(rows).sort_values(
        ["version", "group", "condition"], key=lambda s: s.map(order) if s.name == "condition" else s)

    n_sent = cells.sentence.nunique()
    rows = []
    for v in ["lenient", "strict"]:
        for c in R2_CONDS + ["any condition"]:
            d = rc if c == "any condition" else rc[rc.condition == c]
            per = d.groupby("sentence")[v].agg(["sum", "count"])
            rows.append({"version": v, "condition": c, "sentences": n_sent, "sentences_with_rated_outputs": len(per),
                         "at_least_one_correct": int((per["sum"] > 0).sum()),
                         "all_correct": int((per["sum"] == per["count"]).sum()),
                         "all_wrong": int((per["sum"] == 0).sum())})
    t["R2_C_sentence"] = pd.DataFrame(rows)

    rows = []
    for v in ["lenient", "strict"]:
        piv = rc.pivot_table(index="sentence", columns="condition", values=v)
        for c1, c2 in combinations(R2_CONDS, 2):
            p = piv[[c1, c2]].dropna()
            rows.append(paired_row(p[c1], p[c2], p.index, comparison=f"{c1} - {c2}", version=v, pair_unit="sentence"))
    t["R2_D_conditions"] = pd.DataFrame(rows)
    return t, shared


# ---------------------------------------------------------------- consistency
def consistency(master, cells, s2) -> dict[str, pd.DataFrame]:
    t = {"F_unrated_cells": cells[cells.correct.isna()][["item_id", "sentence_id", "condition", "thinking_mode", "guarani"]],
         "F_unrated_r2": s2[s2.rating.isna()][["ID", "Spanish", "Guaraní output"]],
         "F_unassigned_r2": s2[s2.source == "unassigned"][["ID", "Spanish", "Guaraní output", "rating"]]}
    d3 = master[master.duplicated(["sp", "n"], keep=False)][
        ["item_id", "sentence_id", "thinking_mode", "conditions", "spanish", "guarani", "Correcto?"]].assign(round="R3")
    d2 = s2[s2.duplicated(["sp", "n"], keep=False)][["ID", "Spanish", "Guaraní output", "rating"]].assign(round="R2")
    t["F_duplicate_pairs"] = pd.concat([d3, d2], ignore_index=True)
    conf = master[master.y.notna()].groupby(["sp", "n"]).y.nunique()
    conf = conf[conf > 1]
    t["F_conflicting_ratings"] = master[master.set_index(["sp", "n"]).index.isin(conf.index)][
        ["item_id", "sentence_id", "spanish", "guarani", "Correcto?"]]
    return t


# ---------------------------------------------------------------- main
def main() -> None:
    setup_stdout()
    master = load_r3_master()
    cells, unmatched = load_r3_cells(master)
    r2 = load_round2()
    s2 = r2["s2"]
    require_sanity(cells, s2)

    run_issues, recon, (declared, declared_rated, declared_correct) = check_round3_runs(master, cells)
    upd = check_actualizacion(master)
    t3 = round3_metrics(cells)
    t2, shared = round2_metrics(s2, r2["cells"])
    tf = consistency(master, cells, s2)
    n_cells, n_rated = len(cells), int(cells.correct.notna().sum())
    n_r2 = int(s2.rating.notna().sum())

    summary = pd.DataFrame([
        ("Round 3 cells (real outputs, condition x mode x sentence)", n_cells),
        ("Round 3 rated cells", n_rated),
        ("Round 3 unrated cells (excluded)", n_cells - n_rated),
        ("Round 3 cell-to-rating matches", "; ".join(f"{k}: {v}" for k, v in cells["match"].value_counts().items())),
        ("Round 3 run-file issues", len(run_issues)),
        ("Round 3 update file agreement", f"{upd['agree']}/{upd['items']}"),
        ("Cross-product expansion (not used): rated cells / correct",
         f"{declared_correct}/{declared_rated} ({declared} declared); {len(recon)} cells have no real output"),
        ("Round 2 rated outputs", n_r2),
        ("Round 2 condition source", "; ".join(f"{k}: {v}" for k, v in r2["match_counts"].items())),
        ("Round 2 outputs shared by more than one condition", shared),
        ("Round 2 sheet footer (not used)", "; ".join(r2["footer"])),
    ], columns=["item", "value"])

    sheets = {"summary": summary, **t3, **t2, "R2_E_coverage": r2["coverage"], **tf,
              "F_update_disagreements": upd["issues"], "F_r3_run_issues": run_issues,
              "F_unmatched_outputs": unmatched, "recon_crossproduct_extra": recon,
              "data_R3_cells": cells, "data_R2_cells": r2["cells"],
              "data_R2_outputs": s2.drop(columns=["n", "sp", "condition_list"], errors="ignore")}
    write_workbook(sheets, OUT_DIR / "metrics.xlsx", "metrics")

    md = ["# Rating metrics: Carlos Lugo, Rounds 2 and 3", "",
          "Generated by `analysis/scripts/compute_metrics.py`. Round 1 is excluded. CIs are Wilson 95%. "
          "Round 3 is in scope (thinking off and on); Round 2 is out of scope (thinking enabled). "
          f"`low_n` marks statistics on fewer than {LOW_N} cases. All ratings come from one native speaker.", "",
          "## Method notes", "",
          f"- **Round 3 cells are real outputs.** Each of the {n_cells} outputs in `results/inscope_v3/outputs.csv` "
          "(50 sentences x 4 conditions x 2 thinking modes) is one cell, rated by the master row with the same sentence and "
          "normalized Guaraní string whose `thinking_mode` and `conditions` include it. Unrated cells are excluded from denominators.",
          f"- **The cross-product expansion is not used.** Expanding every master row as conditions x thinking modes gives "
          f"{declared_correct}/{declared_rated} = {100 * declared_correct / declared_rated:.1f}%, but {len(recon)} of those cells "
          "were never produced by that condition in that mode. They are listed in sheet `recon_crossproduct_extra`.",
          "- **v3-100 is rated** (`y`) in the current master file and is included.",
          "- **Round 2 conditions** are `llm_only`, `spec_dict` (spec + dictionary), `llm_verifier` and `full`, taken from "
          "`results/round2_thinking/systems.csv` (part 2) by exact match on the normalized output. "
          f"An output produced by several conditions (here {shared} of {n_r2}) counts once in each of those conditions but "
          "once in the overall total, so per-condition denominators sum to more than the overall one.",
          "- **Round 2 versions:** lenient counts `Y-` as correct, strict counts it as incorrect.",
          "- **Effect sizes** (section D) are paired: condition pairs on the same (sentence, mode), thinking on/off on the same "
          "(sentence, condition). Newcombe's paired interval and an exact McNemar test; a sentence-level sign test is also given "
          "because cells of one sentence are not independent. Holm-corrected tests, Cochran Q and GEE models are in "
          "`verifier_analysis.md` section 6.",
          "- **Round 2 breakdowns** use one cell per (rated sentence, condition). Pairs with `llm_verifier` cover only 16 "
          "sentences because most of its outputs were not rated. Round 2 has no thinking comparison.", "",
          "## Summary", "", md_table(summary)]
    sections = [
        ("A. Round 3 accuracy", ["R3_A_overall", "R3_A_condition", "R3_A_mode", "R3_A_cond_x_mode"]),
        ("B. Round 3 by group", ["R3_B_group", "R3_B_cond_x_group"]),
        ("C. Round 3 sentence level", ["R3_C_sentence"]),
        ("D. Round 3 effect sizes", ["R3_D_conditions", "R3_D_thinking"]),
        ("E. Round 2 accuracy", ["R2_E_accuracy", "R2_E_rating_counts", "R2_E_coverage", "R2_B_group",
                                 "R2_C_sentence", "R2_D_conditions"]),
        ("F. Consistency report", ["F_unrated_cells", "F_unrated_r2", "F_unassigned_r2", "F_duplicate_pairs",
                                   "F_conflicting_ratings", "F_update_disagreements", "F_r3_run_issues",
                                   "F_unmatched_outputs"]),
    ]
    for title, names in sections:
        md += [f"## {title}", ""]
        for nm in names:
            md += [f"### {nm}", "", md_table(sheets[nm]), ""]
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "metrics.md").write_text("\n".join(md), encoding="utf-8")

    ov = t3["R3_A_overall"].iloc[0]
    a = t3["R3_A_condition"][["condition", "correct", "rated", "accuracy_pct"]]
    print(md_table(summary))
    print("Round 3 (real outputs)")
    print(md_table(pd.concat([a, pd.DataFrame([{"condition": "overall", "correct": ov.correct,
                                                 "rated": ov.rated, "accuracy_pct": ov.accuracy_pct}])])))
    print("Round 2")
    print(md_table(t2["R2_E_accuracy"][["scope", "version", "correct", "rated", "accuracy_pct"]]))
    print(f"Wrote {OUT_DIR / 'metrics.xlsx'} and {REPORTS_DIR / 'metrics.md'}")


if __name__ == "__main__":
    main()
