#!/usr/bin/env python
"""Round 4, step 4: deterministic coverage, objective alignment, round
comparison, manual-review worklist, API usage and run manifest.

    uv run --with numpy --with requests python scripts/23_task_coverage.py

Headline metric (Condition B = task + DWA + official SOC description):
    TaskCoverage            = sum(importance x credit) / sum(importance)
    UnweightedTaskCoverage  = sum(credit) / n_eligible_Core_Tasks
    ProgramObjectiveAlignment = sum(best task credit per objective) / 4
Condition A (no description) is reported alongside so the description's effect
is measurable; Condition C never changes task judgments.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import re
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_004")
CACHE = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}

PHYSICAL = re.compile(
    r"\b(harvest|harvesting|operate|operating|tractor|repair|repairs|"
    r"repairing|mix|mixing|apply|applying|spray|spraying|load|loading|"
    r"drive|driving|lift|lifting|install|instal|prune|pruning|planting|"
    r"seeds?|fertiliz|irrigation equipment|drench|fumigat)\b", re.I)
ADVISORY = re.compile(
    r"\b(recommend|advis|consult|inform|determine|evaluate|decide|suggest|"
    r"report|interpret|identify|inspect|assess|analys|analyz|prescrib)\b", re.I)
CONCEPTUAL_OBJECTIVE = re.compile(
    r"\b(understand|articulate|summarize|demonstrate an awareness|knowledge of)\b",
    re.I)


def rd(p):
    return read(p)


def read(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows):
    if not rows:
        print(f"  (nothing to write for {os.path.basename(p)})")
        return
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_004.json"), encoding="utf-8") as fh:
        r4cfg = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)

    JA = read(os.path.join(OUT, "condition_a_task_judgments.csv"))
    JB = read(os.path.join(OUT, "condition_b_task_judgments.csv"))
    JC = read(os.path.join(OUT, "condition_c_context_evaluations.csv"))
    SC = read(os.path.join(OUT, "condition_scores.csv"))
    relA = (read(os.path.join(OUT, "condition_a_task_judgments_draw2.csv"))
            if os.path.exists(os.path.join(OUT,
                                           "condition_a_task_judgments_draw2.csv"))
            else [])
    relB = (read(os.path.join(OUT, "condition_b_task_judgments_draw2.csv"))
            if os.path.exists(os.path.join(OUT,
                                           "condition_b_task_judgments_draw2.csv"))
            else [])
    tasks_ctx = read(os.path.join(OUT, "onet_task_dwa_context.csv"))
    profiles = read(os.path.join(OUT, "soc_occupation_profiles.csv"))
    wcp = read(os.path.join(OUT, "work_context_profiles.csv"))
    ranks = read(os.path.join(OUT1, "candidate_soc_rankings.csv"))

    # one row per task (context file is task->DWA, many rows per task)
    task_meta = {}
    for r in tasks_ctx:
        task_meta.setdefault((r["onetsoc_code"], r["task_id"]), r)
    rank_by = {r["onetsoc_code"]: int(r["retrieval_rank"]) for r in ranks}
    title_by = {r["onetsoc_code"]: r["title"] for r in ranks}
    order = [r["onetsoc_code"] for r in
             sorted(ranks, key=lambda x: int(x["retrieval_rank"]))
             if r["judged_top10"] == "Y"]

    JAi = {(r["onetsoc_code"], r["task_id"]): r for r in JA if r["draw"] == "1"}
    JBi = {(r["onetsoc_code"], r["task_id"]): r for r in JB if r["draw"] == "1"}
    score_by = {(r["onetsoc_code"], r["condition"], r["draw"]): r for r in SC}
    jc_by = defaultdict(list)
    for r in JC:
        jc_by[r["onetsoc_code"]].append(r)

    # ================================================================ coverage
    cov_rows, obj_rows = [], []
    for soc in order:
        tids = [t for (s, t) in sorted(task_meta) if s == soc]
        sum_im = sum(float(task_meta[(soc, t)]["task_importance"]) for t in tids)
        row = {
            "run_id": "run_004", "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": soc[:7],
            "occupation_title": title_by[soc],
            "retrieval_rank": rank_by[soc],
            "n_eligible_core_tasks": len(tids),
            "sum_task_importance": round(sum_im, 4),
        }
        for cond, J, tag in (("A", JAi, "cond_a"), ("B", JBi, "cond_b")):
            w_sum = u_sum = 0.0
            counts = defaultdict(int)
            missing = 0
            for t in tids:
                j = J.get((soc, t))
                if not j:
                    missing += 1
                    continue
                c = float(j["credit"])
                im = float(task_meta[(soc, t)]["task_importance"])
                w_sum += im * c
                u_sum += c
                counts[j["label"]] += 1
            row[f"{tag}_weighted_task_coverage"] = (
                round(w_sum / sum_im, 6) if sum_im and not missing else "")
            row[f"{tag}_unweighted_task_coverage"] = (
                round(u_sum / len(tids), 6) if tids and not missing else "")
            row[f"{tag}_missing_tasks"] = missing
            for lab in ("direct", "partial", "none", "uncertain"):
                row[f"{tag}_n_{lab}"] = counts[lab]
        n_judged_b = sum(1 for t in tids if (soc, t) in JBi)
        row["n_judged_tasks_condition_b"] = n_judged_b
        row["label_changes_a_to_b"] = (
            sum(1 for t in tids if (soc, t) in JAi and (soc, t) in JBi
                and JAi[(soc, t)]["label"] != JBi[(soc, t)]["label"])
            if n_judged_b else "")
        row["score_a"] = score_by.get((soc, "A", "1"), {}).get("llm_score", "")
        row["score_b"] = score_by.get((soc, "B", "1"), {}).get("llm_score", "")
        row["score_c"] = score_by.get((soc, "C", "1"), {}).get("llm_score", "")
        fit = next((r["overall_work_context_fit"] for r in jc_by.get(soc, [])),
                   "")
        row["work_context_fit"] = fit
        row["score_delta_c_minus_b"] = (
            round(float(row["score_c"]) - float(row["score_b"]), 2)
            if row["score_c"] != "" and row["score_b"] != "" else "")
        cov_rows.append(row)

        # ---- program objective alignment (reverse direction) ----------
        for o in profile["objectives"]:
            oid = o["objective_id"]
            best, best_t, quote, comp = 0.0, "", "", ""
            for t in tids:
                j = JBi.get((soc, t)) or JAi.get((soc, t))
                if not j:
                    continue
                ids = (j["supporting_objective_ids"] or "").split("|")
                if oid in ids and float(j["credit"]) > best:
                    best = float(j["credit"])
                    best_t = t
                    quote = j["evidence_quote"]
                    comp = j["supported_competency"]
            obj_rows.append({
                "run_id": "run_004", "program_key": profile["program_key"],
                "onetsoc_code": soc, "soc6": soc[:7],
                "retrieval_rank": rank_by[soc],
                "objective_id": oid,
                "objective_number": o["objective_number"],
                "objective_text": o["text"],
                "best_task_credit_condition_b": best,
                "best_matching_task_id": best_t,
                "best_matching_task_text":
                    task_meta.get((soc, best_t), {}).get("task_text", ""),
                "evidence_quote": quote,
                "supported_competency": comp,
                "counts_in_alignment": "Y" if best > 0 else "N",
                "conceptual_wording_in_objective":
                    "Y" if CONCEPTUAL_OBJECTIVE.search(o["text"]) else "N",
            })
        n_judged_b = sum(1 for t in tids if (soc, t) in JBi)
        poa = (sum(float(r["best_task_credit_condition_b"]) for r in obj_rows
                   if r["onetsoc_code"] == soc) / 4) if n_judged_b else None
        for r in obj_rows:
            if r["onetsoc_code"] == soc:
                r["program_objective_alignment_for_soc"] = (
                    "" if poa is None else round(poa, 6))
    write(os.path.join(OUT, "task_coverage_results.csv"), cov_rows)
    write(os.path.join(OUT, "program_objective_alignment.csv"), obj_rows)

    # ================================================================ round 4 alignment
    r1 = {r["onetsoc_code"]: r for r in
          read(os.path.join(OUT1, "soc_alignment_results.csv"))
          if r["condition"] == "independent"}
    r2 = {r["onetsoc_code"]: r for r in
          read(os.path.join(OUT1, "run_002", "hierarchical_soc_alignment.csv"))}
    poa_by = {r["onetsoc_code"]: r["program_objective_alignment_for_soc"]
              for r in obj_rows}
    align_rows = []
    for c in cov_rows:
        soc = c["onetsoc_code"]
        align_rows.append({
            "run_id": "run_004", "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": c["soc6"],
            "occupation_title": c["occupation_title"],
            "retrieval_rank": c["retrieval_rank"],
            "n_eligible_core_tasks": c["n_eligible_core_tasks"],
            "sum_task_importance": c["sum_task_importance"],
            "task_coverage_weighted_condition_b":
                c["cond_b_weighted_task_coverage"],
            "task_coverage_unweighted_condition_b":
                c["cond_b_unweighted_task_coverage"],
            "task_coverage_weighted_condition_a":
                c["cond_a_weighted_task_coverage"],
            "task_coverage_unweighted_condition_a":
                c["cond_a_unweighted_task_coverage"],
            "program_objective_alignment": poa_by.get(soc, ""),
            "judged": "Y" if c.get("n_judged_tasks_condition_b") else "N",
            "llm_score_condition_a": c["score_a"],
            "llm_score_condition_b": c["score_b"],
            "llm_score_condition_c": c["score_c"],
            "work_context_fit": c["work_context_fit"],
            "score_delta_c_minus_b": c["score_delta_c_minus_b"],
            "label_changes_a_to_b": c["label_changes_a_to_b"],
            "n_direct_condition_b": c["cond_b_n_direct"],
            "n_partial_condition_b": c["cond_b_n_partial"],
            "n_none_condition_b": c["cond_b_n_none"],
            "n_uncertain_condition_b": c["cond_b_n_uncertain"],
            "round1_task_coverage": r1.get(soc, {}).get("task_coverage", ""),
            "round1_pooled_coverage": r1.get(soc, {}).get("pooled_coverage", ""),
            "round1_llm_score": r1.get(soc, {}).get("llm_score", ""),
            "round2_task_coverage": r2.get(soc, {}).get("task_coverage", ""),
            "round2_combined_coverage": r2.get(soc, {}).get(
                "combined_coverage", ""),
            "round2_llm_score": r2.get(soc, {}).get("llm_score", ""),
            "round3_task_coverage": "not_available",
            "model": cfg["models"]["judge"],
            "prompt_version": r4cfg["prompt_version"],
        })
    # ranks: headline = weighted Condition B
    for i, r in enumerate(sorted(
            align_rows,
            key=lambda r: (-(float(r["task_coverage_weighted_condition_b"])
                             if r["task_coverage_weighted_condition_b"] != ""
                             else -1),
                           -float(r["llm_score_condition_b"] or -1),
                           r["onetsoc_code"])), start=1):
        r["rank_round4_weighted"] = i
    for i, r in enumerate(sorted(
            align_rows,
            key=lambda r: (-(float(r["task_coverage_unweighted_condition_b"])
                             if r["task_coverage_unweighted_condition_b"] != ""
                             else -1),
                           r["onetsoc_code"])), start=1):
        r["rank_round4_unweighted"] = i
    r2_rank = {r["onetsoc_code"]: r["rank_by_combined_coverage"]
               for r in r2.values()}
    for r in align_rows:
        r["rank_round2"] = r2_rank.get(r["onetsoc_code"], "")
        r["rank_change_vs_round2"] = (
            int(r["rank_round2"]) - int(r["rank_round4_weighted"])
            if r["rank_round2"] else "")
    write(os.path.join(OUT, "round_004_soc_alignment.csv"), align_rows)

    # ================================================================ round comparison
    comp_rows = []
    for r in align_rows:
        soc = r["onetsoc_code"]
        w = float(r["task_coverage_weighted_condition_b"]
                  if r["task_coverage_weighted_condition_b"] != "" else 0)
        u = float(r["task_coverage_unweighted_condition_b"]
                  if r["task_coverage_unweighted_condition_b"] != "" else 0)
        r2u = float(r["round2_task_coverage"] or 0)
        comp_rows.append({
            "run_id": "run_004", "onetsoc_code": soc, "soc6": r["soc6"],
            "occupation_title": r["occupation_title"],
            "retrieval_rank": r["retrieval_rank"],
            "round1_task_coverage_unweighted": r["round1_task_coverage"],
            "round1_pooled_coverage_gwa_based": r["round1_pooled_coverage"],
            "round2_task_coverage_unweighted": r["round2_task_coverage"],
            "round2_combined_coverage_gwa_based": r["round2_combined_coverage"],
            "round3_task_coverage": "not_available",
            "round4_unweighted_task_coverage": r[
                "task_coverage_unweighted_condition_b"],
            "round4_weighted_task_coverage": r[
                "task_coverage_weighted_condition_b"],
            "round4_program_objective_alignment": r[
                "program_objective_alignment"],
            "round4_score_condition_a": r["llm_score_condition_a"],
            "round4_score_condition_b": r["llm_score_condition_b"],
            "round4_score_condition_c": r["llm_score_condition_c"],
            "round1_llm_score": r["round1_llm_score"],
            "round2_llm_score": r["round2_llm_score"],
            "rank_round2": r["rank_round2"],
            "rank_round4_weighted": r["rank_round4_weighted"],
            "rank_round4_unweighted": r["rank_round4_unweighted"],
            "rank_change_vs_round2": r["rank_change_vs_round2"],
            # decomposition of the change (percentage points)
            "judgment_effect_vs_round2_pp": round(100 * (u - r2u), 2),
            "importance_weight_effect_pp": round(100 * (w - u), 2),
            "description_effect_on_labels":
                r["label_changes_a_to_b"],
            "measure_definition_note": (
                "round1/round2 task coverage and round4 unweighted share the "
                "same denominator (eligible Core Tasks) and are comparable as "
                "judgment changes; the weighted round4 value uses "
                "task importance and is NOT definitionally identical to them; "
                "pooled/combined values are GWA-based and are historical only"),
        })
    write(os.path.join(OUT, "round_comparison.csv"), comp_rows)

    # ================================================================ reliability
    rel_rows = []
    for tag, first, second in (("A", JAi, {(r["onetsoc_code"], r["task_id"]): r
                                           for r in relA}),
                               ("B", JBi, {(r["onetsoc_code"], r["task_id"]): r
                                           for r in relB})):
        if not second:
            continue
        common = sorted(set(first) & set(second))
        if not common:
            continue
        same = sum(1 for k in common
                   if first[k]["label"] == second[k]["label"])
        sc2 = {r["onetsoc_code"]: r["llm_score"] for r in SC
               if r["condition"] == tag and r["draw"] == "2"}
        sc1 = {r["onetsoc_code"]: r["llm_score"] for r in SC
               if r["condition"] == tag and r["draw"] == "1"
               and r["onetsoc_code"] in sc2}
        rel_rows.append({
            "condition": tag,
            "socs": "|".join(sorted(sc2)),
            "items_compared": len(common),
            "label_agreement": round(same / len(common), 4),
            "label_changes": len(common) - same,
            "scores_draw1": json.dumps(sc1),
            "scores_draw2": json.dumps(sc2),
            "score_exact_matches": sum(1 for s in sc2
                                       if sc1.get(s) == sc2[s]),
            "score_within_1": sum(1 for s in sc2
                                  if sc1.get(s) is not None
                                  and abs(float(sc1[s]) - float(sc2[s])) <= 1),
            "note": ("draw 2 uses byte-identical inputs at temperature 0.3 "
                     "with a local cache salt, so responses are independent "
                     "draws rather than cache replays"),
        })
    write(os.path.join(OUT, "reliability_results.csv"), rel_rows)

    # ================================================================ manual review
    worklist = _build_worklist(order, JAi, JBi, jc_by, score_by, task_meta,
                               profile, title_by, rank_by, align_rows)
    write(os.path.join(OUT, "manual_review_worklist.csv"), worklist)

    # ================================================================ api usage + manifest
    rows = []
    if os.path.exists(LEDGER):
        for line in open(LEDGER, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                r["run"] = r.get("run") or "run_001"
                if r["run"] == "run_004":
                    rows.append(r)
    if rows:
        keys = sorted({k for r in rows for k in r})
        write(os.path.join(OUT, "api_usage.csv"),
              [{k: r.get(k, "") for k in keys} for r in rows])
    all_rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8")
                if l.strip()]
    usage = {
        "run_id": "run_004",
        "calls": len(rows),
        "prompt_tokens": sum(r.get("prompt_tokens") or 0 for r in rows),
        "completion_tokens": sum(r.get("completion_tokens") or 0 for r in rows),
        "reasoning_tokens": sum(r.get("reasoning_tokens") or 0 for r in rows),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in rows), 6),
        "budget_cap_total_usd": cfg["budget"]["max_run_cost_usd"],
        "cumulative_all_runs_usd": round(sum(r.get("cost_usd") or 0
                                             for r in all_rows), 6),
    }
    with open(os.path.join(OUT, "api_usage_summary.json"), "w",
              encoding="utf-8") as fh:
        json.dump(usage, fh, indent=2)

    inputs = {}
    for rel in ["agents.md", "config.json", "config_run_004.json",
                "COCI-Program-Export-2026-10-21.csv",
                "pca_program_extraction_csvs/pca_programs.csv",
                "pca_program_extraction_csvs/pca_learning_outcomes.csv",
                "pca_program_extraction_csvs/pca_program_requirements.csv"]:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            inputs[rel] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
    manifest = {
        "run_id": "run_004",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "program": {k: profile[k] for k in
                    ["program_key", "program_title", "major_code", "award",
                     "coci_match_status", "objective_count", "input_quality"]},
        "sources": inputs,
        "onet_release": "31.0 (August 2026)",
        "models": cfg["models"],
        "prompt_version": r4cfg["prompt_version"],
        "parameters": r4cfg,
        "conditions": r4cfg["conditions"],
        "prompt_input_audit": "outputs/run_004/prompt_input_audit.json",
        "output_counts": {
            "task_dwa_context_rows": len(tasks_ctx),
            "soc_profiles": len(profiles),
            "work_context_profile_rows": len(wcp),
            "condition_a_judgments": len(JA),
            "condition_b_judgments": len(JB),
            "condition_c_rows": len(JC),
            "condition_scores": len(SC),
            "coverage_rows": len(cov_rows),
            "objective_rows": len(obj_rows),
            "alignment_rows": len(align_rows),
            "comparison_rows": len(comp_rows),
            "worklist_rows": len(worklist),
            "reliability_rows": len(rel_rows),
        },
        "api_usage": usage,
        "software": {"python": sys.version.split()[0],
                     "platform": platform.platform()},
        "round3": "not_available (no Round 3 outputs in this project)",
        "crosswalk": "crosswalk_pending",
    }
    with open(os.path.join(OUT, "run_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)

    print(f"\n{'SOC':<12}{'wA%':>7}{'wB%':>7}{'uB%':>7}{'POA':>7}"
          f"{'scA':>5}{'scB':>5}{'scC':>5}{'fit':>12}{'ΔA→B':>6}")
    for r in sorted(align_rows, key=lambda x: x["rank_round4_weighted"]):
        print(f"{r['onetsoc_code']:<12}"
              f"{_pc(r['task_coverage_weighted_condition_a']):>7}"
              f"{_pc(r['task_coverage_weighted_condition_b']):>7}"
              f"{_pc(r['task_coverage_unweighted_condition_b']):>7}"
              f"{_pc(r['program_objective_alignment']):>7}"
              f"{str(r['llm_score_condition_a']):>5}"
              f"{str(r['llm_score_condition_b']):>5}"
              f"{str(r['llm_score_condition_c']):>5}"
              f"{str(r['work_context_fit'])[:11]:>12}"
              f"{str(r['label_changes_a_to_b']):>6}")
    print(f"\napi: {usage['calls']} calls, "
          f"{usage['prompt_tokens']:,} prompt + "
          f"{usage['completion_tokens']:,} completion "
          f"({usage['reasoning_tokens']:,} reasoning), "
          f"${usage['cost_usd']:.5f} new; cumulative "
          f"${usage['cumulative_all_runs_usd']:.5f} of "
          f"${usage['budget_cap_total_usd']:.2f}")
    print(f"worklist rows: {len(worklist)} | reliability rows: {len(rel_rows)}")
    return 0


def _pc(v):
    return "n/a" if v in ("", None) else f"{100*float(v):.1f}%"


def _build_worklist(order, JAi, JBi, jc_by, score_by, task_meta, profile,
                    title_by, rank_by, align_rows):
    """>=60 examples across occupations and the required priority reasons."""
    obj_text = {o["objective_id"]: o["text"] for o in profile["objectives"]}
    cands = defaultdict(list)

    for soc in order:
        for (s, t), jb in JBi.items():
            if s != soc:
                continue
            ja = JAi.get((s, t))
            meta = task_meta[(s, t)]
            common = {
                "row_type": "task", "onetsoc_code": soc,
                "occupation_title": title_by[soc],
                "retrieval_rank": rank_by[soc],
                "task_id": t, "task_text": meta["task_text"],
                "task_importance": meta["task_importance"],
                "condition_a_label": ja["label"] if ja else "",
                "condition_b_label": jb["label"],
                "label_changed_with_description":
                    "Y" if ja and ja["label"] != jb["label"] else "N",
                "objective_id": jb["supporting_objective_ids"],
                "objective_text": "|".join(
                    obj_text.get(o, "") for o in
                    (jb["supporting_objective_ids"] or "").split("|") if o),
                "evidence_quote": jb["evidence_quote"],
                "principal_occupational_action":
                    jb["principal_occupational_action"],
                "supported_competency": jb["supported_competency"],
                "missing_competency": jb["missing_competency"],
                "explanation_condition_b": jb["explanation"],
                "explanation_condition_a": ja["explanation"] if ja else "",
                "wc_dimension": "", "wc_classification": "",
                "wc_explanation": "",
                "score_condition_b": score_by.get((soc, "B", "1"), {}).get(
                    "llm_score", ""),
                "score_condition_c": score_by.get((soc, "C", "1"), {}).get(
                    "llm_score", ""),
            }
            if ja and ja["label"] != jb["label"]:
                cands["A_vs_B_label_change"].append(dict(common))
            if jb["label"] in ("direct", "partial") and \
                    PHYSICAL.search(meta["task_text"]) and \
                    (CONCEPTUAL_OBJECTIVE.search(jb.get("supported_competency", "")
                                                  + " " + jb["evidence_quote"])
                     or not jb.get("supported_competency")):
                cands["positive_match_on_physical_task"].append(dict(common))
            if jb["label"] in ("direct", "partial") and \
                    PHYSICAL.search(meta["task_text"]):
                cands["physical_performance_task"].append(dict(common))
            if ADVISORY.search(meta["task_text"]) and \
                    jb["label"] in ("direct", "partial"):
                cands["decision_making_or_advising"].append(dict(common))
            if jb["label"] in ("direct", "partial") and \
                    CONCEPTUAL_OBJECTIVE.search(jb["evidence_quote"] or "zzz"):
                cands["conceptual_objective_positive"].append(dict(common))
            if jb["label"] == "uncertain":
                cands["uncertain_judgment"].append(dict(common))

    for soc in order:
        rows = jc_by.get(soc, [])
        sb = score_by.get((soc, "B", "1"), {}).get("llm_score", "")
        sc = score_by.get((soc, "C", "1"), {}).get("llm_score", "")
        if sb != "" and sc != "" and abs(float(sc) - float(sb)) >= 2:
            for r in rows:
                cands["work_context_changed_score"].append({
                    "row_type": "soc_context", "onetsoc_code": soc,
                    "occupation_title": title_by[soc],
                    "retrieval_rank": rank_by[soc], "task_id": "",
                    "task_text": "", "task_importance": "",
                    "condition_a_label": "", "condition_b_label": "",
                    "label_changed_with_description": "N",
                    "objective_id": "", "objective_text": "",
                    "evidence_quote": "", "principal_occupational_action": "",
                    "supported_competency": "", "missing_competency": "",
                    "explanation_condition_b": "",
                    "explanation_condition_a": "",
                    "wc_dimension": r["dimension"],
                    "wc_classification": r["classification"],
                    "wc_explanation": r["explanation"],
                    "score_condition_b": sb, "score_condition_c": sc,
                })
        if any(r["classification"] == "suppressed_to_insufficient_evidence"
               for r in rows) or rows and rows[0].get(
                   "overall_work_context_fit") == "insufficient_evidence":
            for r in rows:
                if r["classification"] != "suppressed_to_insufficient_evidence":
                    continue
                cands["insufficient_contextual_evidence"].append({
                    "row_type": "soc_context", "onetsoc_code": soc,
                    "occupation_title": title_by[soc],
                    "retrieval_rank": rank_by[soc], "task_id": "",
                    "task_text": "", "task_importance": "",
                    "condition_a_label": "", "condition_b_label": "",
                    "label_changed_with_description": "N",
                    "objective_id": "", "objective_text": "",
                    "evidence_quote": "", "principal_occupational_action": "",
                    "supported_competency": "", "missing_competency": "",
                    "explanation_condition_b": "",
                    "explanation_condition_a": "",
                    "wc_dimension": r["dimension"],
                    "wc_classification": r["classification"],
                    "wc_explanation": r["explanation"],
                    "score_condition_b": score_by.get((soc, "B", "1"),
                                                      {}).get("llm_score", ""),
                    "score_condition_c": score_by.get((soc, "C", "1"),
                                                      {}).get("llm_score", ""),
                })

    # assemble: take every row from each priority bucket, then top up to 60
    picked, seen = [], set()

    def add(reason, rows, cap):
        rows = sorted(rows, key=lambda r: (-float(r["task_importance"] or 0),
                                           r["onetsoc_code"]))
        n = 0
        for r in rows:
            key = (reason, r["onetsoc_code"], r["task_id"], r["wc_dimension"])
            if key in seen or n >= cap:
                continue
            seen.add(key)
            rr = dict(r)
            rr["priority_reason"] = reason
            picked.append(rr)
            n += 1

    caps = {"A_vs_B_label_change": 30,
            "positive_match_on_physical_task": 20,
            "physical_performance_task": 20,
            "decision_making_or_advising": 15,
            "conceptual_objective_positive": 15,
            "uncertain_judgment": 10,
            "work_context_changed_score": 15,
            "insufficient_contextual_evidence": 15}
    for reason in caps:
        add(reason, cands.get(reason, []), caps[reason])

    # ensure every occupation is represented
    missing_soc = [s for s in order
                   if not any(r["onetsoc_code"] == s for r in picked)]
    for soc in missing_soc:
        rows = [r for r in cands.get("physical_performance_task", [])
                + cands.get("decision_making_or_advising", [])
                if r["onetsoc_code"] == soc]
        for r in rows[:4]:
            rr = dict(r)
            rr["priority_reason"] = "occupation_representation"
            picked.append(rr)
    if len(picked) < 60:
        pool = [r for r in cands.get("physical_performance_task", [])
                + cands.get("decision_making_or_advising", [])
                + cands.get("conceptual_objective_positive", [])]
        for r in pool:
            if len(picked) >= 60:
                break
            key = ("topup", r["onetsoc_code"], r["task_id"], "")
            if key in seen:
                continue
            seen.add(key)
            rr = dict(r)
            rr["priority_reason"] = "topup_balanced_sample"
            picked.append(rr)

    base = [k for k in picked[0].keys()
            if k not in ("review_id", "priority_reason")]
    fields = ["review_id", "priority_reason"] + base + [
        "human_reviewer", "human_label", "human_notes", "reviewed_date"]
    out = []
    for i, r in enumerate(sorted(picked, key=lambda x: (
            x["onetsoc_code"], x["priority_reason"],
            -float(x["task_importance"] or 0))), start=1):
        row = {"review_id": f"MR4-{i:03d}"}
        row.update(r)
        row["human_reviewer"] = ""
        row["human_label"] = ""
        row["human_notes"] = ""
        row["reviewed_date"] = ""
        out.append({k: row.get(k, "") for k in fields})
    return out


if __name__ == "__main__":
    raise SystemExit(main())