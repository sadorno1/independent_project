"""
Verifier analyses for the Guaraní study: Round 3 (in scope) and Round 2 (out of scope), separately.

Run:  python analysis/scripts/verifier_analysis.py   (or run_all.py)
Writes analysis/outputs/verifier_analysis.xlsx, outputs/tables/verifier__*.csv,
outputs/figures/*.png and reports/verifier_analysis.md. Inputs are read only.

Units
- Cell: one real output of one condition (R3: sentence x condition x thinking mode; R2: rated
  sentence x condition), rated by normalized string, as in compute_metrics.py.
- Loop run: one run record of a condition that used the correction loop (llm_verifier = the
  `none` run's final output, full = the `coq_lex` run's final output).
Verifier verdicts come from the run logs' iteration_records. Both rounds ran the 3-check loop:
when all 3 checks fail, a 4th correction call runs and its output is stored unchecked as
final_output. Round 2 has post hoc verdicts for those strings; Round 3 does not, so those
finals are "unverified" and left out of every verdict-based statistic.
Speaker ratings come from one native speaker and are treated as one rater's judgment.
"""
from __future__ import annotations

import math
import warnings
from itertools import combinations

import numpy as np
import pandas as pd

from common import (FIG_DIR, LOW_N, OUT_DIR, R2_CONDS, R2_RUN, R3_CONDS, R3_RUN, REPORTS_DIR, LENIENT, STRICT,
                    binom_two_sided, ci_str, dunn_test, holm, load_r2_runs, load_r3_cells, load_r3_master,
                    load_r3_runs, load_round2, md_table, newcombe_paired, norm, paired_odds_ratio, pct,
                    require_sanity, setup_stdout, wilson, write_workbook)

warnings.filterwarnings("ignore", category=RuntimeWarning)
LOOP_RUN = {"R3": {"none": "llm_verifier", "coq_lex": "full"},
            "R2": {"none_thinking": "llm_verifier", "coq_lex_thinking": "full"}}
ROUND_NAME = {"R3": "Round 3 (in scope)", "R2": "Round 2 (out of scope)"}
SKIPPED: list[str] = []


# ================================================================ data
def load_rounds() -> dict:
    master = load_r3_master()
    c3, _ = load_r3_cells(master)
    r2 = load_round2()
    require_sanity(c3, r2["s2"])

    c3["skey"] = c3["sentence_id"]
    c2 = r2["cells"].copy()
    c2["skey"] = c2["sp"]
    c2["spanish"] = c2["sentence"]
    runs3, runs2 = load_r3_runs(), load_r2_runs()
    runs3["skey"], runs2["skey"] = runs3["sentence_id"], runs2["sentence_id"]

    rated3 = {(s, n): y for s, n, y in zip(master.sentence_id, master.n, master.y) if not pd.isna(y)}
    s2 = r2["s2"]
    rated2 = {(s, n): r for s, n, r in zip(s2.sp, s2.n, s2.rating) if r}

    rounds = {
        "R3": {"cells": c3, "runs": runs3, "conds": R3_CONDS, "run_map": R3_RUN, "modes": ["off", "on"],
               "groups": sorted(c3.group.unique()), "versions": [("y/n", "correct")],
               "first_rating": lambda skey, s: {"correct": rated3.get((skey, norm(s)))}},
        "R2": {"cells": c2, "runs": runs2, "conds": R2_CONDS, "run_map": R2_RUN, "modes": ["enabled"],
               "groups": ["grammar", "everyday"], "versions": [("lenient", "lenient"), ("strict", "strict")],
               "first_rating": lambda skey, s: {"lenient": LENIENT.get(rated2.get((skey, norm(s)))),
                                                "strict": STRICT.get(rated2.get((skey, norm(s))))}},
    }
    for name, R in rounds.items():
        R["cells"] = attach_verdicts(R["cells"], R["runs"], R["run_map"])
        loop = R["runs"][R["runs"].run.isin(LOOP_RUN[name])].copy()
        loop["condition"] = loop["run"].map(LOOP_RUN[name])
        ycols = [y for _, y in R["versions"]]
        lc = R["cells"][R["cells"].condition.isin(LOOP_RUN[name].values())]
        loop = loop.merge(lc[["thinking_mode", "run", "skey", *ycols]], on=["thinking_mode", "run", "skey"], how="left")
        R["loop"] = loop
    return rounds


def attach_verdicts(cells: pd.DataFrame, runs: pd.DataFrame, run_map: dict) -> pd.DataFrame:
    idx = runs.set_index(["thinking_mode", "run", "skey"])
    out = []
    for c in cells.itertuples(index=False):
        run, which = run_map[c.condition]
        rec = idx.loc[(c.thinking_mode, run, c.skey)]
        if norm(rec[f"{which}_output"]) != norm(c.guarani):
            raise SystemExit(f"Cell does not match its run record: {c}")
        loop = which == "final"
        out.append({"verdict": rec.final_verdict if loop else rec.first_verdict,
                    "predicate": rec.final_predicate if loop else rec.first_predicate,
                    "in_loop": loop, "label": rec.label if loop else None,
                    "iterations": rec.iterations if loop else np.nan,
                    "iter_cat": rec.iter_cat if loop else None,
                    "predicates_ever": rec.predicates_ever if loop else
                    ([rec.first_predicate] if rec.first_verdict == "fail" else []),
                    "verdict_source": rec.final_verdict_source if loop else "loop"})
    return pd.concat([cells.reset_index(drop=True), pd.DataFrame(out)], axis=1)


def breakdowns(df: pd.DataFrame, R: dict, name: str, cols=("condition", "thinking_mode", "group"), conds=None):
    yield "overall", "all", df
    for col in cols:
        if col == "thinking_mode" and name == "R2":
            continue
        levels = {"condition": conds or R["conds"], "thinking_mode": R["modes"], "group": R["groups"]}[col]
        for lvl in levels:
            sub = df[df[col] == lvl]
            if len(sub):
                yield col, lvl, sub


def ratio(prefix: str, k: int, n: int) -> dict:
    return {f"{prefix}_pct": pct(k, n), f"{prefix}_ci95": ci_str(k, n), f"{prefix}_n": n}


def low_stats(row: dict) -> str:
    return "; ".join(f"{k[:-2]}(n={v})" for k, v in row.items() if k.endswith("_n") and isinstance(v, (int, np.integer))
                     and v < LOW_N)


# ================================================================ 1. agreement
def agreement_row(d: pd.DataFrame, y: str, **keys) -> dict:
    from scipy.stats import fisher_exact
    unver = int((d.verdict == "unverified").sum())
    d = d[d.verdict.isin(["pass", "fail"]) & d[y].notna()]
    fail, wrong = d.verdict.eq("fail"), d[y].eq(0)
    TP, FP = int((fail & wrong).sum()), int((fail & ~wrong).sum())
    FN, TN = int((~fail & wrong).sum()), int((~fail & ~wrong).sum())
    n = TP + FP + FN + TN
    po = (TP + TN) / n if n else float("nan")
    pe = ((TP + FP) * (TP + FN) + (FN + TN) * (FP + TN)) / n ** 2 if n else float("nan")
    kappa = (po - pe) / (1 - pe) if n and pe < 1 else float("nan")
    orr, p = fisher_exact([[TP, FP], [FN, TN]]) if n else (float("nan"), float("nan"))
    row = {**keys, "n": n, "unverified_excluded": unver,
           "fail_and_incorrect": TP, "fail_but_correct": FP, "pass_but_incorrect": FN, "pass_and_correct": TN,
           **ratio("fail_precision", TP, TP + FP), **ratio("error_recall", TP, TP + FN),
           **ratio("pass_precision", TN, TN + FN), **ratio("accuracy", TP + TN, n),
           "kappa": round(kappa, 3) if not math.isnan(kappa) else kappa,
           "fisher_or": round(float(orr), 3) if np.isfinite(orr) else orr, "fisher_p": p, "low_n": n < LOW_N}
    row["low_n_stats"] = low_stats(row)
    return row


def analysis_agreement(rounds) -> pd.DataFrame:
    rows = []
    for name, R in rounds.items():
        cells = R["cells"]
        loop = cells[cells.in_loop]
        for vname, y in R["versions"]:
            for col, lvl, d in breakdowns(loop, R, name, conds=list(LOOP_RUN[name].values())):
                rows.append(agreement_row(d, y, round=name, version=vname,
                                          scope="loop conditions, final output", breakdown=col, level=lvl))
            for col, lvl, d in breakdowns(cells, R, name, cols=("condition",)):
                rows.append(agreement_row(d, y, round=name, version=vname,
                                          scope="all conditions, verdict on the rated string", breakdown=col, level=lvl))
    return pd.DataFrame(rows)


# ================================================================ 2. correction success
def label_row(d: pd.DataFrame, **keys) -> dict:
    c = d.label.value_counts()
    fp, co, nv, se = (int(c.get(k, 0)) for k in ["first_pass", "corrected", "never_passed", "stopped_empty"])
    n = len(d)
    row = {**keys, "runs": n, "first_pass": fp, "first_pass_pct": pct(fp, n), "corrected": co,
           "corrected_pct": pct(co, n), "never_passed": nv, "never_passed_pct": pct(nv, n), "stopped_empty": se,
           **ratio("correction_success", co, co + nv), "low_n": n < LOW_N}
    row["low_n_stats"] = low_stats(row)
    return row


def analysis_correction(rounds) -> dict[str, pd.DataFrame]:
    counts, within, first = [], [], []
    for name, R in rounds.items():
        loop = R["loop"]
        for col, lvl, d in breakdowns(loop, R, name, conds=list(LOOP_RUN[name].values())):
            counts.append(label_row(d, round=name, breakdown=col, level=lvl))
        for vname, y in R["versions"]:
            for cond in ["all"] + list(LOOP_RUN[name].values()):
                d = loop if cond == "all" else loop[loop.condition == cond]
                for lab in ["first_pass", "corrected", "never_passed"]:
                    g = d[(d.label == lab) & d[y].notna()]
                    k = int(g[y].sum())
                    within.append({"round": name, "version": vname, "condition": cond, "label": lab,
                                   "runs_with_label": int((d.label == lab).sum()), "rated": len(g), "speaker_correct": k,
                                   **ratio("speaker_correct", k, len(g)), "low_n": len(g) < LOW_N})
        # first-iteration outputs matched to a rating by string
        ratings = [R["first_rating"](s, o) for s, o in zip(loop.skey, loop.initial_output)]
        for vname, y in R["versions"]:
            loop[f"first_{y}"] = [r[y] for r in ratings]
            for cond in ["all"] + list(LOOP_RUN[name].values()):
                d = loop if cond == "all" else loop[loop.condition == cond]
                for lab in ["all labels", "first_pass", "corrected", "never_passed"]:
                    g = d if lab == "all labels" else d[d.label == lab]
                    m = g[g[f"first_{y}"].notna() & g[y].notna()]
                    f1, fz = m[f"first_{y}"].astype(int), m[y].astype(int)
                    row = {"round": name, "version": vname, "condition": cond, "label": lab, "runs": len(g),
                           "first_output_matched_to_rating": int(g[f"first_{y}"].notna().sum()),
                           "both_rated": len(m), "first_correct": int(f1.sum()), "final_correct": int(fz.sum()),
                           **ratio("first_correct", int(f1.sum()), len(m)), **ratio("final_correct", int(fz.sum()), len(m)),
                           "wrong_to_right": int(((f1 == 0) & (fz == 1)).sum()),
                           "right_to_wrong": int(((f1 == 1) & (fz == 0)).sum()),
                           "unchanged_rating": int((f1 == fz).sum()), "low_n": len(m) < LOW_N}
                    first.append(row)
    return {"V2a_correction_labels": pd.DataFrame(counts), "V2b_speaker_correct_by_label": pd.DataFrame(within),
            "V2c_first_vs_final_rated": pd.DataFrame(first)}


# ================================================================ 3. iterations
def analysis_iterations(rounds) -> dict[str, pd.DataFrame]:
    from scipy.stats import kruskal, mannwhitneyu, pointbiserialr, spearmanr
    dist, tests, kw, dunn = [], [], [], []
    cats = ["1", "2", "3", "cap hit"]
    for name, R in rounds.items():
        loop = R["loop"]
        for col, lvl, d in breakdowns(loop, R, name, conds=list(LOOP_RUN[name].values())):
            c = d.iter_cat.value_counts()
            row = {"round": name, "breakdown": col, "level": lvl, "runs": len(d)}
            for k in cats:
                row[f"iter_{k}"] = int(c.get(k, 0))
                row[f"iter_{k}_pct"] = pct(int(c.get(k, 0)), len(d))
            row.update({"mean_iterations": round(d.iterations.mean(), 3), "median_iterations": d.iterations.median(),
                        "low_n": len(d) < LOW_N})
            dist.append(row)
        for vname, y in R["versions"]:
            for cond in ["all"] + list(LOOP_RUN[name].values()):
                d = loop if cond == "all" else loop[loop.condition == cond]
                d = d[d[y].notna()]
                ok, bad = d[d[y] == 1].iterations, d[d[y] == 0].iterations
                row = {"round": name, "version": vname, "condition": cond, "rated_runs": len(d),
                       "n_correct": len(ok), "n_incorrect": len(bad),
                       "mean_iter_correct": round(ok.mean(), 3), "mean_iter_incorrect": round(bad.mean(), 3)}
                if len(ok) and len(bad):
                    u, p = mannwhitneyu(ok, bad, alternative="two-sided")
                    row.update({"mannwhitney_u": float(u), "mannwhitney_p": float(p),
                                "rank_biserial": round(2 * u / (len(ok) * len(bad)) - 1, 3)})
                if d.iterations.nunique() > 1 and d[y].nunique() > 1:
                    rho, ps = spearmanr(d.iterations, d[y])
                    r, pp = pointbiserialr(d[y], d.iterations)
                    row.update({"spearman_rho": round(float(rho), 3), "spearman_p": float(ps),
                                "pointbiserial_r": round(float(r), 3), "pointbiserial_p": float(pp)})
                row["low_n"] = min(len(ok), len(bad)) < LOW_N
                tests.append(row)
        splits = [("condition", loop.condition)]
        if name == "R3":
            splits.append(("condition x mode", loop.condition + "/" + loop.thinking_mode))
        for label, key in splits:
            groups = {g: loop.iterations[key == g].tolist() for g in sorted(key.unique())}
            h, p = kruskal(*groups.values())
            kw.append({"round": name, "factor": label, "groups": len(groups),
                       "sizes": "; ".join(f"{g}={len(v)}" for g, v in groups.items()),
                       "means": "; ".join(f"{g}={np.mean(v):.2f}" for g, v in groups.items()),
                       "kruskal_h": round(float(h), 3), "kruskal_p": float(p)})
            dt = dunn_test(groups)
            dt.insert(0, "factor", label)
            dt.insert(0, "round", name)
            dunn.append(dt)
    return {"V3a_iteration_distribution": pd.DataFrame(dist), "V3b_iterations_vs_correctness": pd.DataFrame(tests),
            "V3c_kruskal_wallis": pd.DataFrame(kw), "V3d_dunn_posthoc": pd.concat(dunn, ignore_index=True)}


# ================================================================ 4. predicates
def stage_value(d: pd.DataFrame, stage: str) -> pd.Series:
    if stage == "iteration 1":
        return d.first_predicate.where(d.first_verdict == "fail", "PASS")
    return d.final_predicate.where(d.final_verdict == "fail",
                                   d.final_verdict.map({"pass": "PASS", "unverified": "UNVERIFIED"}))


def analysis_predicates(rounds) -> dict[str, pd.DataFrame]:
    from scipy.stats import chi2_contingency, fisher_exact
    dist, per, misses_sum, misses, gtests = [], [], [], [], []
    for name, R in rounds.items():
        loop = R["loop"]
        for col, lvl, d in breakdowns(loop, R, name, conds=list(LOOP_RUN[name].values())):
            for stage in ["iteration 1", "final"]:
                v = stage_value(d, stage)
                fails = v[~v.isin(["PASS", "UNVERIFIED"])]
                for p, k in v.value_counts().items():
                    dist.append({"round": name, "breakdown": col, "level": lvl, "stage": stage, "predicate": p,
                                 "count": int(k), "share_of_runs_pct": pct(k, len(d)),
                                 "share_of_failures_pct": pct(k, len(fails)) if p not in ("PASS", "UNVERIFIED") else np.nan,
                                 "runs": len(d), "low_n": len(d) < LOW_N})

        preds = sorted({p for p in loop.first_predicate.dropna()} | {p for p in loop.final_predicate.dropna()}
                       | {p for ps in loop.predicates_ever for p in ps})
        rated_loop = R["cells"][R["cells"].in_loop]
        for p in preds:
            f1 = loop[loop.first_predicate == p]
            ver = f1[f1.final_verdict != "unverified"]
            persisted = int((ver.final_predicate == p).sum())
            to_pass = int((ver.final_verdict == "pass").sum())
            row = {"round": name, "predicate": p, "failed_at_iteration1": len(f1),
                   "failed_at_final": int((loop.final_predicate == p).sum()),
                   "ever_failed_runs": int(loop.predicates_ever.map(lambda s: p in s).sum()),
                   "final_unverified": len(f1) - len(ver), "fixed_to_pass": to_pass,
                   "changed_to_other_predicate": len(ver) - persisted - to_pass, "persisted": persisted,
                   **ratio("fix_rate", len(ver) - persisted, len(ver)), **ratio("persistence_rate", persisted, len(ver))}
            ever = rated_loop[rated_loop.predicates_ever.map(lambda s: p in s)]
            for vname, y in R["versions"]:
                e = ever[ever[y].notna()]
                k = int((e[y] == 0).sum())
                tag = vname.replace("/", "")
                row.update(ratio(f"speaker_incorrect_{tag}", k, len(e)))
                row[f"flag_{tag}"] = ("low n" if len(e) < LOW_N else "reliable (>=80% speaker-incorrect)"
                                      if k / len(e) >= 0.8 else "unreliable (<80% speaker-incorrect)")
            row["low_n_stats"] = low_stats(row)
            per.append(row)

        cells = R["cells"]
        lc = cells[cells.in_loop & cells.verdict.isin(["pass", "fail"])]
        for vname, y in R["versions"]:
            d0 = lc[lc[y].notna()]
            for col, lvl, d in breakdowns(d0, R, name, conds=list(LOOP_RUN[name].values())):
                wrong = d[d[y] == 0]
                missed = int((wrong.verdict == "pass").sum())
                misses_sum.append({"round": name, "version": vname, "breakdown": col, "level": lvl,
                                   "speaker_incorrect": len(wrong), "missed_by_verifier": missed,
                                   **ratio("miss_rate", missed, len(wrong)), "low_n": len(wrong) < LOW_N})
            m = d0[(d0[y] == 0) & (d0.verdict == "pass")]
            for r in m.itertuples(index=False):
                misses.append({"round": name, "version": vname, "condition": r.condition,
                               "thinking_mode": r.thinking_mode, "group": r.group, "spanish": r.spanish,
                               "guarani": r.guarani, "iterations": r.iterations,
                               "predicate_history": "; ".join(r.predicates_ever) or "none"})

        for stage in ["iteration 1", "final"]:
            v = stage_value(loop, stage)
            keep = v != "UNVERIFIED"
            d, v = loop[keep], v[keep]
            tested = [p for p in v.unique() if p != "PASS"] + ["ANY_FAIL"]
            rows = []
            for p in tested:
                hit = (v != "PASS") if p == "ANY_FAIL" else (v == p)
                tab = pd.crosstab(d.group, hit).reindex(columns=[False, True], fill_value=0)
                row = {"round": name, "stage": stage, "predicate": p,
                       "counts_by_group": "; ".join(f"{g}={int(tab.loc[g, True])}/{int(tab.loc[g].sum())}"
                                                    for g in tab.index)}
                if len(tab) == 2:
                    _, pv = fisher_exact(tab.values)
                    row.update({"test": "Fisher exact", "statistic": np.nan, "p_raw": float(pv), "min_expected": np.nan})
                elif tab[True].sum() and tab[False].sum():
                    chi, pv, dof, exp = chi2_contingency(tab.values)
                    row.update({"test": f"chi-square (df={dof})", "statistic": round(float(chi), 3),
                                "p_raw": float(pv), "min_expected": round(float(exp.min()), 2)})
                else:
                    row.update({"test": "not testable", "statistic": np.nan, "p_raw": np.nan, "min_expected": np.nan})
                rows.append(row)
            adj = holm([r["p_raw"] for r in rows])
            for r, a in zip(rows, adj):
                r["p_holm"] = a
                r["note"] = ("chi-square approximation unreliable (expected < 5)"
                             if r.get("min_expected") == r.get("min_expected") and r.get("min_expected", 99) < 5 else "")
            gtests += rows
    per = pd.DataFrame(per)
    for col in [c for c in per.columns if c.startswith("speaker_incorrect_") and c.endswith("_pct")]:
        per[col.replace("_pct", "_rank")] = per[col].rank(ascending=False, method="min")
    return {"V4a_predicate_distribution": pd.DataFrame(dist), "V4b_predicate_summary": per,
            "V4c_verifier_misses_summary": pd.DataFrame(misses_sum), "V4d_verifier_misses_list": pd.DataFrame(misses),
            "V4e_predicate_group_tests": pd.DataFrame(gtests)}


# ================================================================ 5. per group
def analysis_groups(rounds) -> pd.DataFrame:
    rows = []
    for name, R in rounds.items():
        cells, loop = R["cells"], R["loop"]
        for vname, y in R["versions"]:
            for g in R["groups"]:
                c, lp = cells[cells.group == g], loop[loop.group == g]
                r = c[c[y].notna()]
                a = agreement_row(c[c.in_loop], y)
                ver = lp[lp.final_verdict.isin(["pass", "fail"])]
                co, nv = int((lp.label == "corrected").sum()), int((lp.label == "never_passed").sum())
                row = {"round": name, "version": vname, "group": g, "rated_outputs": len(r),
                       **ratio("speaker_accuracy", int(r[y].sum()), len(r)),
                       **ratio("verifier_pass_rate", int((ver.final_verdict == "pass").sum()), len(ver)),
                       "verifier_fail_precision_pct": a["fail_precision_pct"],
                       "verifier_fail_precision_n": a["fail_precision_n"],
                       **ratio("correction_success", co, co + nv),
                       "mean_iterations": round(lp.iterations.mean(), 3), "loop_runs": len(lp),
                       "low_n_group (<5 rated)": len(r) < 5}
                row["low_n_stats (<15)"] = low_stats(row)
                rows.append(row)
    return pd.DataFrame(rows)


# ================================================================ 6. significance
def paired_stats(x, y, sentence, **keys) -> dict:
    x, y = np.asarray(x, int), np.asarray(y, int)
    a = int(((x == 1) & (y == 1)).sum()); b = int(((x == 1) & (y == 0)).sum())
    c = int(((x == 0) & (y == 1)).sum()); d = int(((x == 0) & (y == 0)).sum())
    n = a + b + c + d
    delta, lo, hi = newcombe_paired(a, b, c, d)
    orr, olo, ohi = paired_odds_ratio(b, c)
    diff = pd.Series(x - y, index=sentence).groupby(level=0).sum()
    pos, neg = int((diff > 0).sum()), int((diff < 0).sum())
    return {**keys, "pairs": n, "acc_first_pct": pct(a + b, n), "first_ci95": ci_str(a + b, n),
            "acc_second_pct": pct(a + c, n), "second_ci95": ci_str(a + c, n),
            "diff_pp": round(100 * delta, 1), "diff_ci95": f"{100 * lo:.1f} to {100 * hi:.1f}",
            "only_first_correct": b, "only_second_correct": c,
            "paired_or": round(orr, 3) if np.isfinite(orr) else orr,
            "paired_or_ci95": f"{olo:.2f} to {ohi:.2f}" if np.isfinite(olo) else f"{olo} to {ohi}",
            "mcnemar_p_raw": binom_two_sided(b, b + c),
            "sentences_first_better": pos, "sentences_second_better": neg,
            "sign_test_p_raw": binom_two_sided(pos, pos + neg), "low_n": n < LOW_N}


def add_holm(rows: list[dict]) -> list[dict]:
    for col in ["mcnemar_p", "sign_test_p"]:
        adj = holm([r[f"{col}_raw"] for r in rows])
        for r, a in zip(rows, adj):
            r[f"{col}_holm"] = a
    return rows


def analysis_significance(rounds) -> dict[str, pd.DataFrame]:
    from statsmodels.stats.contingency_tables import cochrans_q
    pairs, qs, gee = [], [], []
    # R3
    R = rounds["R3"]
    c = R["cells"][R["cells"].correct.notna()]
    piv = c.pivot_table(index=["sentence_id", "thinking_mode"], columns="condition", values="correct")
    for mode in ["both", "off", "on"]:
        sub = piv if mode == "both" else piv.xs(mode, level="thinking_mode", drop_level=False)
        fam = []
        for c1, c2 in combinations(R3_CONDS, 2):
            p = sub[[c1, c2]].dropna()
            fam.append(paired_stats(p[c1], p[c2], p.index.get_level_values(0), round="R3", version="y/n",
                                    family=f"condition pairs, thinking {mode}", comparison=f"{c1} vs {c2}",
                                    pair_unit="sentence x mode"))
        pairs += add_holm(fam)
        full = sub[R3_CONDS].dropna()
        q = cochrans_q(full.values)
        qs.append({"round": "R3", "version": "y/n", "thinking_mode": mode, "conditions": ", ".join(R3_CONDS),
                   "blocks": len(full), "q": round(float(q.statistic), 3), "df": int(q.df), "p": float(q.pvalue),
                   "low_n": len(full) < LOW_N})
    pivm = c.pivot_table(index=["sentence_id", "condition"], columns="thinking_mode", values="correct")
    fam = []
    for cond in ["all conditions"] + R3_CONDS:
        sub = pivm if cond == "all conditions" else pivm.xs(cond, level="condition", drop_level=False)
        p = sub[["on", "off"]].dropna()
        fam.append(paired_stats(p["on"], p["off"], p.index.get_level_values(0), round="R3", version="y/n",
                                family="thinking on vs off", comparison=f"on vs off ({cond})",
                                pair_unit="sentence x condition"))
    pairs += add_holm(fam)
    gee += gee_models(c.assign(y=c.correct), "R3", "y/n", R3_CONDS, with_mode=True)

    # R2
    R = rounds["R2"]
    for vname, y in R["versions"]:
        c = R["cells"][R["cells"][y].notna()]
        piv = c.pivot_table(index="skey", columns="condition", values=y)
        fam = []
        for c1, c2 in combinations(R2_CONDS, 2):
            p = piv[[c1, c2]].dropna()
            fam.append(paired_stats(p[c1], p[c2], p.index, round="R2", version=vname, family=f"condition pairs ({vname})",
                                    comparison=f"{c1} vs {c2}", pair_unit="sentence"))
        pairs += add_holm(fam)
        for conds in [["llm_only", "spec_dict", "full"], R2_CONDS]:
            full = piv[conds].dropna()
            q = cochrans_q(full.values)
            qs.append({"round": "R2", "version": vname, "thinking_mode": "enabled", "conditions": ", ".join(conds),
                       "blocks": len(full), "q": round(float(q.statistic), 3), "df": int(q.df), "p": float(q.pvalue),
                       "low_n": len(full) < LOW_N})
        gee += gee_models(c.assign(y=c[y]), "R2", vname, R2_CONDS, with_mode=False)
    return {"V6a_paired_tests": pd.DataFrame(pairs), "V6b_cochran_q": pd.DataFrame(qs), "V6c_gee": pd.DataFrame(gee)}


def gee_models(d: pd.DataFrame, rnd: str, version: str, conds: list[str], with_mode: bool) -> list[dict]:
    """Logistic GEE, exchangeable correlation, sentence as cluster, robust SEs."""
    import statsmodels.api as sm
    import statsmodels.formula.api as smf
    from scipy.stats import norm as normal
    d = d.copy()
    d["cluster"] = pd.factorize(d["skey"])[0]
    d["y"] = d["y"].astype(float)
    ref = conds[0]
    formula = f"y ~ C(condition, Treatment('{ref}'))" + (" + C(thinking_mode, Treatment('off'))" if with_mode else "")
    try:
        res = smf.gee(formula, groups="cluster", data=d, family=sm.families.Binomial(),
                      cov_struct=sm.cov_struct.Exchangeable()).fit()
    except Exception as e:  # noqa: BLE001
        return [{"round": rnd, "version": version, "term": "model failed", "note": str(e)}]
    params, cov = res.params, res.cov_params()
    term = lambda cnd: f"C(condition, Treatment('{ref}'))[T.{cnd}]"
    n_by = d.condition.value_counts()

    def contrast(vec: dict, **keys) -> dict:
        L = pd.Series(0.0, index=params.index)
        for k, v in vec.items():
            if k in L.index:
                L[k] = v
        est = float(L @ params)
        se = float(np.sqrt(L @ cov @ L))
        z = est / se if se > 0 else float("nan")
        return {"round": rnd, "version": version, "model": formula.replace("y ~ ", "correct ~ "),
                "clusters": d.cluster.nunique(), "observations": len(d), **keys,
                "log_or": round(est, 4), "se_robust": round(se, 4), "odds_ratio": round(math.exp(est), 3),
                "or_ci95": f"{math.exp(est - 1.96 * se):.2f} to {math.exp(est + 1.96 * se):.2f}",
                "p_raw": 2 * (1 - normal.cdf(abs(z))) if not math.isnan(z) else float("nan")}
    rows = []
    for c1, c2 in combinations(conds, 2):
        vec = {}
        if c1 != ref:
            vec[term(c1)] = 1.0
        if c2 != ref:
            vec[term(c2)] = vec.get(term(c2), 0) - 1.0
        rows.append(contrast(vec, family="condition pairs", term=f"{c1} vs {c2}",
                             low_n=min(n_by.get(c1, 0), n_by.get(c2, 0)) < LOW_N))
    for r, a in zip(rows, holm([r["p_raw"] for r in rows])):
        r["p_holm"] = a
    if with_mode:
        t = contrast({"C(thinking_mode, Treatment('off'))[T.on]": 1.0}, family="thinking", term="on vs off", low_n=False)
        t["p_holm"] = t["p_raw"]
        rows.append(t)
    return rows


# ================================================================ 7. figures
def make_figures(rounds, tables) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 10, "axes.titlesize": 11, "axes.spines.top": False, "axes.spines.right": False})
    made = []
    blue, orange, grey = "#3b6ea8", "#d9822b", "#9aa3ad"
    cond_colors = {"llm_only": "#9aa3ad", "llm_spec": "#d9822b", "spec_dict": "#d9822b",
                   "llm_verifier": "#5b9bd5", "full": "#1f4e79"}

    # confusion matrices
    panels = [("R3", "y/n", "correct"), ("R2", "lenient", "lenient"), ("R2", "strict", "strict")]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4))
    for ax, (name, vname, y) in zip(axes, panels):
        a = agreement_row(rounds[name]["cells"][rounds[name]["cells"].in_loop], y)
        m = np.array([[a["fail_and_incorrect"], a["fail_but_correct"]], [a["pass_but_incorrect"], a["pass_and_correct"]]])
        ax.imshow(m, cmap="Blues", vmin=0)
        for i in range(2):
            for j in range(2):
                ax.text(j, i, str(m[i, j]), ha="center", va="center", fontsize=14,
                        color="white" if m[i, j] > m.max() * 0.6 else "black")
        ax.set_xticks([0, 1], ["speaker:\nincorrect", "speaker:\ncorrect"])
        ax.set_yticks([0, 1], ["verifier:\nfail", "verifier:\npass"])
        title = ROUND_NAME[name] + ("" if name == "R3" else f", {vname}")
        ax.set_title(f"{title}\nkappa {a['kappa']}, n={a['n']}")
    fig.suptitle("Verifier verdict vs speaker rating (final outputs of llm_verifier and full)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "verifier_confusion.png", dpi=150); plt.close(fig); made.append("verifier_confusion.png")

    # predicate failures, iteration 1 vs final
    for name in rounds:
        d = tables["V4a_predicate_distribution"]
        d = d[(d["round"] == name) & (d.breakdown == "overall") & (d.predicate != "PASS")]
        pv = d.pivot_table(index="predicate", columns="stage", values="count", fill_value=0)
        pv = pv.reindex(columns=["iteration 1", "final"], fill_value=0).sort_values("iteration 1")
        fig, ax = plt.subplots(figsize=(8, 0.45 * len(pv) + 1.6))
        yy = np.arange(len(pv))
        ax.barh(yy + 0.2, pv["iteration 1"], height=0.4, color=orange, label="iteration 1")
        ax.barh(yy - 0.2, pv["final"], height=0.4, color=blue, label="final output")
        for i, (a, b) in enumerate(zip(pv["iteration 1"], pv["final"])):
            ax.text(a + 0.3, i + 0.2, str(int(a)), va="center", fontsize=9)
            ax.text(b + 0.3, i - 0.2, str(int(b)), va="center", fontsize=9)
        ax.set_yticks(yy, pv.index)
        ax.set_xlabel("loop runs (llm_verifier + full)")
        ax.set_title(f"{ROUND_NAME[name]}: failed predicate at iteration 1 vs final")
        ax.legend(frameon=False, loc="lower right")
        fig.tight_layout()
        fn = f"predicate_failures_{name}.png"
        fig.savefig(FIG_DIR / fn, dpi=150); plt.close(fig); made.append(fn)

    # iteration distribution per condition
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), gridspec_kw={"width_ratios": [2, 1]})
    cat_colors = {"1": "#1f4e79", "2": "#5b9bd5", "3": "#a9c8e8", "cap hit": "#c0504d"}
    for ax, name in zip(axes, ["R3", "R2"]):
        loop = rounds[name]["loop"]
        key = loop.condition + ("\n" + loop.thinking_mode if name == "R3" else "")
        order = sorted(key.unique(), key=lambda s: (s.split("\n")[0] != "llm_verifier", s))
        share = pd.crosstab(key, loop.iter_cat, normalize="index").reindex(index=order, columns=list(cat_colors), fill_value=0)
        bottom = np.zeros(len(share))
        for cat, col in cat_colors.items():
            ax.bar(share.index, 100 * share[cat], bottom=bottom, color=col, label=cat if name == "R3" else None)
            bottom += 100 * share[cat].values
        ax.set_ylabel("% of runs"); ax.set_ylim(0, 100)
        ax.set_title(f"{ROUND_NAME[name]}\n(n={len(loop) // max(1, len(order))} per bar)")
    axes[0].legend(title="verifier checks", frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.75, -0.18))
    fig.suptitle("Checks used by the correction loop (cap hit = 3 failed checks)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "iterations_by_condition.png", dpi=150); plt.close(fig); made.append("iterations_by_condition.png")

    # per-group accuracy by condition
    R = rounds["R3"]
    c = R["cells"][R["cells"].correct.notna()]
    acc = c.groupby(["group", "condition"]).correct.agg(["mean", "count"]).reset_index()
    fig, ax = plt.subplots(figsize=(13, 4.5))
    w = 0.2
    for i, cond in enumerate(R3_CONDS):
        a = acc[acc.condition == cond].set_index("group").reindex(R["groups"])
        x = np.arange(len(R["groups"])) + (i - 1.5) * w
        ax.bar(x, 100 * a["mean"], width=w, color=cond_colors[cond], label=cond,
               hatch=["//" if n < LOW_N else "" for n in a["count"]], edgecolor="white")
    ax.set_xticks(np.arange(len(R["groups"])), R["groups"])
    ax.set_ylabel("speaker accuracy (%)"); ax.set_ylim(0, 105)
    ax.set_title(f"{ROUND_NAME['R3']}: accuracy per group and condition (hatched: fewer than {LOW_N} outputs)")
    ax.legend(frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.1))
    fig.tight_layout()
    fig.savefig(FIG_DIR / "group_accuracy_R3.png", dpi=150); plt.close(fig); made.append("group_accuracy_R3.png")

    R = rounds["R2"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    for ax, (vname, y) in zip(axes, R["versions"]):
        c = R["cells"][R["cells"][y].notna()]
        acc = c.groupby(["group", "condition"])[y].agg(["mean", "count"]).reset_index()
        for i, cond in enumerate(R2_CONDS):
            a = acc[acc.condition == cond].set_index("group").reindex(R["groups"])
            x = np.arange(len(R["groups"])) + (i - 1.5) * w
            ax.bar(x, 100 * a["mean"], width=w, color=cond_colors[cond], label=cond,
                   hatch=["//" if n < LOW_N else "" for n in a["count"].fillna(0)], edgecolor="white")
        ax.set_xticks(np.arange(len(R["groups"])), R["groups"])
        ax.set_title(f"{vname}"); ax.set_ylim(0, 105)
    axes[0].set_ylabel("speaker accuracy (%)")
    axes[0].legend(frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(1.0, -0.1))
    fig.suptitle(f"{ROUND_NAME['R2']}: accuracy per group and condition (hatched: fewer than {LOW_N} outputs)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "group_accuracy_R2.png", dpi=150); plt.close(fig); made.append("group_accuracy_R2.png")
    return made


# ================================================================ report
FIELD_MAP = pd.DataFrame([
    ("per-iteration outputs", "runs/*.jsonl `iteration_records[].guarani_output`",
     "part2.jsonl `iteration_records[].guarani_output`"),
    ("per-iteration verifier pass/fail", "`iteration_records[].wf` (true/false), `parse_error`",
     "same; post hoc final verdicts in posthoc_final_verdicts.jsonl (`wf`, `parse_error`)"),
    ("failed predicate names", "`iteration_records[].failed_predicate`, `predicate_history`",
     "same, plus systems.csv `failed_predicate` (final string of each system)"),
    ("iteration count", "`iterations_used` (verifier checks, 1-3); outputs.csv `iterations_used`",
     "`iterations_used`; systems.csv `iterations`"),
    ("condition", "outputs.csv `system` + `run` (none/coq/coq_lex); file name {mode}_{run}.jsonl",
     "systems.csv `system`; part2.jsonl `category` (none_thinking / coq_lex_thinking)"),
    ("thinking mode", "outputs.csv `thinking_mode`; jsonl `thinking` (disabled/enabled)",
     "jsonl `thinking` (always enabled)"),
    ("group", "outputs.csv / sentences_meta.csv `group` (A-M)", "systems.csv `group` (grammar / everyday)"),
    ("final verdict of the unchecked 4th-call output", "missing (no post hoc file)",
     "posthoc_final_verdicts.jsonl, 80/80 part-2 strings covered"),
], columns=["what", "Round 3: results/inscope_v3", "Round 2: results/round2_thinking"])


def pick(df, **eq):
    for k, v in eq.items():
        df = df[df[k] == v]
    return df.iloc[0] if len(df) else None


def findings(rounds, T) -> list[str]:
    out = []
    ag = T["V1_agreement"]
    for name, R in rounds.items():
        for vname, _ in R["versions"]:
            a = pick(ag, round=name, version=vname, scope="loop conditions, final output", breakdown="overall")
            s = pick(ag, round=name, version=vname, scope="all conditions, verdict on the rated string", breakdown="overall")
            v = "" if name == "R3" else f" ({vname})"
            out.append(
                f"**{ROUND_NAME[name]}{v}, verifier vs speaker.** On the {a.n} final outputs of the loop conditions, the verifier "
                f"failed {a.fail_and_incorrect + a.fail_but_correct} and passed {a.pass_but_incorrect + a.pass_and_correct}. "
                f"When it failed an output, the speaker also rated it incorrect {a.fail_precision_pct}% of the time "
                f"(n={a.fail_precision_n}); of the {a.error_recall_n} outputs the speaker rated incorrect, it caught "
                f"{a.error_recall_pct}%; of its passes, {a.pass_precision_pct}% were rated correct. Cohen's kappa {a.kappa}, "
                f"Fisher p = {a.fisher_p:.3g}. Across all conditions' rated strings (n={s.n}), kappa is {s.kappa}."
                + (f" {a.unverified_excluded} final outputs have no verdict and are excluded." if a.unverified_excluded else ""))
    lab = T["V2a_correction_labels"]
    for name in rounds:
        r = pick(lab, round=name, breakdown="overall")
        out.append(f"**{ROUND_NAME[name]}, correction loop.** Of {r.runs} loop runs, {r.first_pass} passed at the first "
                   f"check ({r.first_pass_pct}%), {r.corrected} were corrected later and {r.never_passed} never passed. "
                   f"Correction success (corrected / first-check failures) is {r.correction_success_pct}% "
                   f"(n={r.correction_success_n}).")
    wl = T["V2b_speaker_correct_by_label"]
    for name, R in rounds.items():
        vname = R["versions"][0][0]
        parts = []
        for labl in ["first_pass", "corrected", "never_passed"]:
            r = pick(wl, round=name, version=vname, condition="all", label=labl)
            parts.append(f"{labl.replace('_', ' ')} {r.speaker_correct}/{r.rated} ({r.speaker_correct_pct}%"
                         + (", low n" if r.low_n else "") + ")")
        out.append(f"**{ROUND_NAME[name]}, speaker-correct by label{'' if name == 'R3' else ' (' + vname + ')'}:** "
                   + "; ".join(parts) + ".")
    it = T["V3b_iterations_vs_correctness"]
    for name, R in rounds.items():
        vname = R["versions"][0][0]
        r = pick(it, round=name, version=vname, condition="all")
        out.append(f"**{ROUND_NAME[name]}, iterations and correctness{'' if name == 'R3' else ' (' + vname + ')'}.** "
                   f"Correct final outputs used {r.mean_iter_correct} checks on average, incorrect ones {r.mean_iter_incorrect} "
                   f"(Mann-Whitney p = {r.get('mannwhitney_p', float('nan')):.3g}, Spearman rho {r.get('spearman_rho', float('nan'))}).")
    ps = T["V4b_predicate_summary"]
    for name, R in rounds.items():
        tag = R["versions"][0][0].replace("/", "")
        d = ps[ps["round"] == name].sort_values("failed_at_iteration1", ascending=False).head(3)
        bits = [f"`{r.predicate}` {int(r.failed_at_iteration1)} at iteration 1, fix rate {r.fix_rate_pct}% "
                f"(n={int(r.fix_rate_n)}), speaker-incorrect when ever failed {r[f'speaker_incorrect_{tag}_pct']}% "
                f"(n={int(r[f'speaker_incorrect_{tag}_n'])}, {r[f'flag_{tag}']})" for _, r in d.iterrows()]
        out.append(f"**{ROUND_NAME[name]}, most frequent predicates:** " + "; ".join(bits) + ".")
    ms = T["V4c_verifier_misses_summary"]
    for name, R in rounds.items():
        for vname, _ in R["versions"]:
            r = pick(ms, round=name, version=vname, breakdown="overall")
            out.append(f"**{ROUND_NAME[name]}{'' if name == 'R3' else ' (' + vname + ')'}, verifier misses:** "
                       f"{r.missed_by_verifier} of {r.speaker_incorrect} speaker-incorrect final outputs passed their final "
                       f"verifier check ({r.miss_rate_pct}%), so no predicate flagged the error.")
    g = T["V6c_gee"]
    t = pick(g, round="R3", term="on vs off")
    if t is not None:
        out.append(f"**{ROUND_NAME['R3']}, significance.** Holding condition fixed, thinking on has odds ratio {t.odds_ratio} "
                   f"({t.or_ci95}) for a correct output (GEE, sentence clusters, p = {t.p_raw:.3g}).")
    for _, r in g[(g["round"] == "R3") & (g.family == "condition pairs")].iterrows():
        if r.p_holm < 0.05:
            out.append(f"- GEE {r.term}: OR {r.odds_ratio} ({r.or_ci95}), Holm p = {r.p_holm:.3g}.")
    for vname in ["lenient", "strict"]:
        for _, r in g[(g["round"] == "R2") & (g.version == vname) & (g.family == "condition pairs")].iterrows():
            if r.p_holm < 0.05:
                out.append(f"- {ROUND_NAME['R2']} ({vname}) GEE {r.term}: OR {r.odds_ratio} ({r.or_ci95}), "
                           f"Holm p = {r.p_holm:.3g}.")
    return out


def write_report(rounds, T, figs) -> None:
    md = ["# Verifier analysis: Rounds 2 and 3", "",
          "Generated by `analysis/scripts/verifier_analysis.py`. Round 3 is in scope (50 sentences, groups A-M, thinking "
          "off and on); Round 2 is out of scope (100 sentences, groups grammar and everyday, thinking enabled; 49 sentences "
          "rated). Full tables: `outputs/verifier_analysis.xlsx` and `outputs/tables/verifier__*.csv`.", "",
          "## Read this first", "",
          "- **The speaker rating is one rater's judgment.** All ratings come from one native speaker. Agreement statistics "
          "measure how the verifier lines up with that rater, not with ground truth.",
          "- **Verifier conditions.** Only `llm_verifier` (the `none` run) and `full` (the `coq_lex` run) feed outputs back "
          "through the verifier. `llm_only` and `llm_spec`/`spec_dict` outputs were also verified once, but the verdict was "
          "never shown to the model; they appear only in the \"all conditions\" agreement rows.",
          "- **The loop had 3 checks.** If all 3 failed, a 4th correction call ran and its output became the final output "
          "unchecked. Round 2 has post hoc verdicts for those strings. Round 3 does not: 7 loop-condition finals "
          "(and 4 in the `coq` run) have no verdict and are excluded from verdict-based statistics.",
          "- **Fail precision** = of outputs the verifier failed, share the speaker rated incorrect. **Error recall** = of "
          "speaker-incorrect outputs, share the verifier failed. **Pass precision** = of verifier passes, share rated correct.",
          f"- **low n**: statistics on fewer than {LOW_N} cases are flagged (`low_n`, `low_n_stats`).", "",
          "## Where the fields are", "", md_table(FIELD_MAP), "",
          "## Findings", ""] + [f"- {f}" if not f.startswith("- ") else f for f in findings(rounds, T)] + [""]
    md += ["## Skipped or limited", ""] + [f"- {s}" for s in SKIPPED] + [""]
    sections = [
        ("1. Verifier vs speaker agreement", ["V1_agreement"], None),
        ("2. Correction success", ["V2a_correction_labels", "V2b_speaker_correct_by_label", "V2c_first_vs_final_rated"], None),
        ("3. Iterations", ["V3a_iteration_distribution", "V3b_iterations_vs_correctness", "V3c_kruskal_wallis",
                           "V3d_dunn_posthoc"], None),
        ("4. Predicate failures", ["V4b_predicate_summary", "V4c_verifier_misses_summary", "V4e_predicate_group_tests"], None),
        ("5. Per-group table", ["V5_group_table"], None),
        ("6. Significance", ["V6a_paired_tests", "V6b_cochran_q", "V6c_gee"], None),
    ]
    trim = {"V1_agreement": ["round", "version", "scope", "breakdown", "level", "n", "fail_and_incorrect", "fail_but_correct",
                             "pass_but_incorrect", "pass_and_correct", "fail_precision_pct", "error_recall_pct",
                             "pass_precision_pct", "accuracy_pct", "kappa", "fisher_p", "low_n_stats"],
            "V6a_paired_tests": ["round", "version", "family", "comparison", "pairs", "acc_first_pct", "acc_second_pct",
                                 "diff_pp", "diff_ci95", "paired_or", "paired_or_ci95", "mcnemar_p_raw", "mcnemar_p_holm",
                                 "sign_test_p_raw", "sign_test_p_holm", "low_n"],
            "V4b_predicate_summary": None}
    for title, names, _ in sections:
        md += [f"## {title}", ""]
        for nm in names:
            df = T[nm]
            cols = trim.get(nm)
            md += [f"### {nm}", "", md_table(df[cols] if cols else df, max_rows=80), ""]
    md += ["## Figures", ""] + [f"![{f}](../outputs/figures/{f})" for f in figs] + [""]
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "verifier_analysis.md").write_text("\n".join(md), encoding="utf-8")


# ================================================================ main
def main() -> None:
    setup_stdout()
    rounds = load_rounds()
    T = {"V1_agreement": analysis_agreement(rounds)}
    T.update(analysis_correction(rounds))
    T.update(analysis_iterations(rounds))
    T.update(analysis_predicates(rounds))
    T["V5_group_table"] = analysis_groups(rounds)
    T.update(analysis_significance(rounds))

    SKIPPED.extend([
        "Round 3: final verdicts are missing for 11 outputs of the unchecked 4th correction call (7 in llm_verifier/full). "
        "They are excluded from verdict-based rows, not guessed (see README Gaps).",
        "Round 2: no thinking-mode breakdowns or on/off tests; every Round 2 output was generated with thinking enabled.",
        "Round 2: Cochran Q across all four conditions uses only sentences where all four outputs were rated (low n); a "
        "three-condition test (llm_only, spec_dict, full) is given alongside.",
        "Intermediate iteration outputs were not rated; only the condition outputs were. First-iteration outputs are "
        "matched to a rating by string (table V2c).",
    ])
    unv = rounds["R3"]["cells"]
    unv = unv[unv.in_loop & (unv.verdict == "unverified")]
    T["V0_unverified_finals"] = unv[["round", "condition", "thinking_mode", "group", "spanish", "guarani"]]
    T["data_cells"] = pd.concat([r["cells"].assign(predicates_ever=r["cells"].predicates_ever.map("; ".join))
                                 for r in rounds.values()], ignore_index=True)
    T["data_loop_runs"] = pd.concat([r["loop"].assign(predicates_ever=r["loop"].predicates_ever.map("; ".join))
                                     for r in rounds.values()], ignore_index=True)
    T["field_map"] = FIELD_MAP
    figs = make_figures(rounds, T)
    write_workbook(T, OUT_DIR / "verifier_analysis.xlsx", "verifier")
    write_report(rounds, T, figs)

    print("\nVerifier analysis summary")
    ag = T["V1_agreement"]
    ag = ag[(ag.scope == "loop conditions, final output") & (ag.breakdown == "overall")]
    print(md_table(ag[["round", "version", "n", "fail_precision_pct", "error_recall_pct", "pass_precision_pct",
                       "accuracy_pct", "kappa", "fisher_p"]]))
    lab = T["V2a_correction_labels"]
    print(md_table(lab[lab.breakdown == "overall"][["round", "runs", "first_pass", "corrected", "never_passed",
                                                     "correction_success_pct"]]))
    print(f"Tables: {len(T)}; figures: {', '.join(figs)}")
    print(f"Wrote {OUT_DIR / 'verifier_analysis.xlsx'} and {REPORTS_DIR / 'verifier_analysis.md'}")


if __name__ == "__main__":
    main()
