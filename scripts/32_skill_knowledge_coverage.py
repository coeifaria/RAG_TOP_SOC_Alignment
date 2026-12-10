#!/usr/bin/env python
"""Round 5, step 3: deterministic Task / Skill / Knowledge alignment.

    uv run --with numpy --with requests python scripts/32_skill_knowledge_coverage.py

Reads Round 4 Condition B task judgments UNCHANGED (never recomputes or
re-weights them) and adds two new, independent metrics computed in local code:

    SkillAlignment      = sum(IM x credit) / sum(IM) over important skill elements
    KnowledgeAlignment  = sum(IM x credit) / sum(IM) over important knowledge elements
    unweighted and all-rated sensitivity variants reported alongside

There is NO composite Task/Skill/Knowledge score in this round (config_run_005:
"composite": "not_computed").  Zero denominators are reported as
not_evaluable, never as 0%.

Outputs (outputs/run_005/):
    skill_knowledge_alignment.csv               per SOC x component
    round_005_soc_alignment.csv                 the three-component comparison matrix
    program_objective_alignment_skill_knowledge.csv
    manual_review_worklist.csv                  blank human_* fields
    reliability_results.csv                     independent re-draw agreement
    api_usage.csv / api_usage_summary.json
    run_manifest.json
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
OUT4 = os.path.join(OUT1, "run_004")
OUT = os.path.join(OUT1, "run_005")
CACHE = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
COMPONENTS = ("skill", "knowledge")

CONCEPTUAL_OBJECTIVE = re.compile(
    r"\b(understand|articulate|summarize|demonstrate an awareness|"
    r"knowledge of)\b", re.I)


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


def _f(v):
    return None if v in ("", None) else float(v)


def coverage(rows, weight_key, denom_key=None):
    """Rows judged; returns (weighted, unweighted, n, sum_w) or None if the
    denominator is empty (not_evaluable -- never 0%)."""
    sel = [r for r in rows if denom_key is None or r[denom_key] == "Y"]
    if not sel:
        return None
    sum_w = sum(float(r[weight_key]) for r in sel)
    w_num = sum(float(r[weight_key]) * float(r["credit"]) for r in sel)
    u_num = sum(float(r["credit"]) for r in sel)
    if sum_w <= 0:
        return None
    return (w_num / sum_w, u_num / len(sel), len(sel), sum_w)


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_005.json"), encoding="utf-8") as fh:
        r5 = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)

    items = read(os.path.join(OUT, "onet_skill_knowledge_items.csv"))
    prof = read(os.path.join(OUT, "skill_knowledge_profiles.csv"))
    J = read(os.path.join(OUT, "skill_knowledge_judgments.csv"))
    J2 = (read(os.path.join(OUT, "skill_knowledge_judgments_draw2.csv"))
          if os.path.exists(os.path.join(OUT,
                                         "skill_knowledge_judgments_draw2.csv"))
          else [])
    SC = read(os.path.join(OUT, "skill_knowledge_scores.csv"))
    ctx = read(os.path.join(OUT, "skill_work_activities_context.csv"))
    # Round 4 task component: read, never modify
    JB4 = read(os.path.join(OUT4, "condition_b_task_judgments.csv"))
    cov4 = read(os.path.join(OUT4, "task_coverage_results.csv"))
    align4 = read(os.path.join(OUT4, "round_004_soc_alignment.csv"))
    poa4 = read(os.path.join(OUT4, "program_objective_alignment.csv"))
    ranks = read(os.path.join(OUT1, "candidate_soc_rankings.csv"))

    rank_by = {r["onetsoc_code"]: int(r["retrieval_rank"]) for r in ranks}
    title_by = {r["onetsoc_code"]: r["title"] for r in ranks}
    order = [r["onetsoc_code"] for r in
             sorted(ranks, key=lambda x: int(x["retrieval_rank"]))
             if r["judged_top10"] == "Y"]
    item_by = {(r["onetsoc_code"], r["component"], r["element_id"]): r
               for r in items}
    Jd1 = {(r["onetsoc_code"], r["component"], r["element_id"]): r
           for r in J if r["draw"] == "1"}
    Jd2 = {(r["onetsoc_code"], r["component"], r["element_id"]): r
           for r in J2}
    score_by = {(r["onetsoc_code"], r["component"], r["draw"]): r for r in SC}
    cov4_by = {r["onetsoc_code"]: r for r in cov4}
    align4_by = {r["onetsoc_code"]: r for r in align4}
    prof_by = {(r["onetsoc_code"], r["component"]): r for r in prof}

    # ================================================== per SOC x component
    rows_out = []
    for soc in order:
        for comp in COMPONENTS:
            judged = [Jd1[(s, c, e)] for (s, c, e) in sorted(Jd1)
                      if s == soc and c == comp]
            meta_important = [r for (s, c, e), r in item_by.items()
                              if s == soc and c == comp
                              and r["in_denominator_important"] == "Y"]
            meta_all = [r for (s, c, e), r in item_by.items()
                        if s == soc and c == comp
                        and r["in_denominator_all_rated"] == "Y"]
            p = prof_by.get((soc, comp), {})
            prim = coverage(judged, "importance_im", "in_denominator_important")
            allr = coverage(judged, "importance_im", "in_denominator_all_rated")
            counts = defaultdict(int)
            for r in judged:
                if r["in_denominator_important"] == "Y":
                    counts[r["label"]] += 1
            sc_row = score_by.get((soc, comp, "1"), {})
            n_judged_important = sum(1 for r in judged
                                     if r["in_denominator_important"] == "Y")
            expected = len(meta_important)
            row = {
                "run_id": "run_005", "program_key": profile["program_key"],
                "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title_by[soc],
                "retrieval_rank": rank_by[soc],
                "component": comp,
                "n_elements_important": expected,
                "sum_importance_important": round(
                    sum(float(r["im_value"]) for r in meta_important), 4),
                "n_elements_all_rated": len(meta_all),
                "sum_importance_all_rated": round(
                    sum(float(r["im_value"]) for r in meta_all), 4),
                "im_min_threshold": r5["eligibility"]["im_min"],
                "n_judged_important": n_judged_important,
                "missing_important_elements": expected - n_judged_important,
                "weighted_alignment_important": (
                    round(prim[0], 6) if prim else ""),
                "unweighted_alignment_important": (
                    round(prim[1], 6) if prim else ""),
                "weighted_alignment_all_rated": (
                    round(allr[0], 6) if allr else ""),
                "unweighted_alignment_all_rated": (
                    round(allr[1], 6) if allr else ""),
                "n_direct": counts["direct"], "n_partial": counts["partial"],
                "n_none": counts["none"], "n_uncertain": counts["uncertain"],
                "n_positive": counts["direct"] + counts["partial"],
                "n_important_establishes_task_performance": sum(
                    1 for r in judged
                    if r["in_denominator_important"] == "Y"
                    and str(r["establishes_task_performance"]).lower()
                    == "true"),
                "llm_score_component": sc_row.get("llm_score", ""),
                "llm_rationale": sc_row.get("llm_rationale", ""),
                "n_elements_with_official_relationship": p.get(
                    "n_with_official_relationship", ""),
                "official_relationship_note": p.get(
                    "official_relationship_note", ""),
                "denominator_status": (
                    "scorable" if prim else
                    "not_evaluable_zero_denominator"),
                "task_component_note": ("Task coverage for this SOC comes "
                                        "unchanged from Round 4 Condition B "
                                        "(separate denominator, not combined "
                                        "here)"),
            }
            rows_out.append(row)
    write(os.path.join(OUT, "skill_knowledge_alignment.csv"), rows_out)

    # ================================================== comparison matrix
    align_rows = []
    for soc in order:
        sk = next(r for r in rows_out if r["onetsoc_code"] == soc
                  and r["component"] == "skill")
        kn = next(r for r in rows_out if r["onetsoc_code"] == soc
                  and r["component"] == "knowledge")
        a4 = align4_by[soc]
        align_rows.append({
            "run_id": "run_005", "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": soc[:7],
            "occupation_title": title_by[soc],
            "retrieval_rank": rank_by[soc],
            # --- task component: copied, never recomputed ---
            "task_coverage_weighted_condition_b": a4[
                "task_coverage_weighted_condition_b"],
            "task_coverage_unweighted_condition_b": a4[
                "task_coverage_unweighted_condition_b"],
            "n_eligible_core_tasks": a4["n_eligible_core_tasks"],
            "sum_task_importance": a4["sum_task_importance"],
            "task_source": "outputs/run_004/condition_b_task_judgments.csv "
                           "(unchanged)",
            "llm_score_task_condition_b": a4["llm_score_condition_b"],
            "task_program_objective_alignment": a4[
                "program_objective_alignment"],
            # --- new components ---
            "skill_alignment_weighted": sk["weighted_alignment_important"],
            "skill_alignment_unweighted": sk["unweighted_alignment_important"],
            "skill_alignment_all_rated": sk["weighted_alignment_all_rated"],
            "n_skill_elements_important": sk["n_elements_important"],
            "llm_score_skill": sk["llm_score_component"],
            "skill_program_objective_alignment": "",
            "knowledge_alignment_weighted": kn["weighted_alignment_important"],
            "knowledge_alignment_unweighted":
                kn["unweighted_alignment_important"],
            "knowledge_alignment_all_rated": kn["weighted_alignment_all_rated"],
            "n_knowledge_elements_important": kn["n_elements_important"],
            "llm_score_knowledge": kn["llm_score_component"],
            "knowledge_program_objective_alignment": "",
            "knowledge_denominator_status": kn["denominator_status"],
            "composite_task_skill_knowledge": "not_computed",
            "model": cfg["models"]["judge"],
            "prompt_version": r5["prompt_version"],
        })

    # per-component objective alignment (skill / knowledge) + task copy
    obj_rows = []
    obj_text = {o["objective_id"]: o["text"] for o in profile["objectives"]}
    for soc in order:
        for comp in COMPONENTS:
            judged = [r for r in Jd1.values()
                      if r["onetsoc_code"] == soc and r["component"] == comp]
            for o in profile["objectives"]:
                oid = o["objective_id"]
                best, best_e, quote, comp_txt, tp = 0.0, "", "", "", ""
                for r in judged:
                    ids = [x for x in
                           (r["supporting_objective_ids"] or "").split("|")
                           if x]
                    if oid in ids and float(r["credit"]) > best:
                        best = float(r["credit"])
                        best_e = r["element_id"]
                        quote = r["evidence_quote"]
                        comp_txt = r["supported_competency"]
                        tp = r["establishes_task_performance"]
                obj_rows.append({
                    "run_id": "run_005",
                    "program_key": profile["program_key"],
                    "onetsoc_code": soc, "soc6": soc[:7],
                    "retrieval_rank": rank_by[soc],
                    "component": comp,
                    "objective_id": oid,
                    "objective_number": o["objective_number"],
                    "objective_text": o["text"],
                    "objective_wording_is_conceptual":
                        "Y" if CONCEPTUAL_OBJECTIVE.search(o["text"]) else "N",
                    "best_element_credit": best,
                    "best_matching_element_id": best_e,
                    "best_matching_element_name": next(
                        (r["element_name"] for r in judged
                         if r["element_id"] == best_e), ""),
                    "evidence_quote": quote,
                    "supported_competency": comp_txt,
                    "establishes_task_performance": tp,
                    "counts_in_objective_alignment": "Y" if best > 0 else "N",
                    "source": "run_005 judgments",
                })
        # task objective alignment copied from Round 4 (read-only)
        for r in poa4:
            if r["onetsoc_code"] != soc:
                continue
            obj_rows.append({
                "run_id": "run_005",
                "program_key": profile["program_key"],
                "onetsoc_code": soc, "soc6": soc[:7],
                "retrieval_rank": rank_by[soc],
                "component": "task",
                "objective_id": r["objective_id"],
                "objective_number": r["objective_number"],
                "objective_text": r["objective_text"],
                "objective_wording_is_conceptual": r[
                    "conceptual_wording_in_objective"],
                "best_element_credit": r["best_task_credit_condition_b"],
                "best_matching_element_id": r["best_matching_task_id"],
                "best_matching_element_name": "",
                "evidence_quote": r["evidence_quote"],
                "supported_competency": r["supported_competency"],
                "establishes_task_performance": "",
                "counts_in_objective_alignment": r["counts_in_alignment"],
                "source": "outputs/run_004/program_objective_alignment.csv "
                          "(unchanged)",
            })

    # fill objective alignment columns in the matrix
    for r in align_rows:
        for comp, col in (("skill", "skill_program_objective_alignment"),
                          ("knowledge",
                           "knowledge_program_objective_alignment")):
            sel = [o for o in obj_rows
                   if o["onetsoc_code"] == r["onetsoc_code"]
                   and o["component"] == comp]
            if sel:
                r[col] = round(sum(float(o["best_element_credit"])
                                   for o in sel) / len(
                                       profile["objectives"]), 6)
    write(os.path.join(OUT, "round_005_soc_alignment.csv"), align_rows)
    write(os.path.join(OUT, "program_objective_alignment_skill_knowledge.csv"),
          obj_rows)

    # ================================================== ranks (separate, no composite)
    def _rank(rows, key, rank_col, reverse=True):
        def val(r):
            v = _f(r[key])
            return (0.0, r["onetsoc_code"]) if v is None else (-v if reverse
                                                               else v,
                                                               r["onetsoc_code"])
        for i, r in enumerate(sorted(rows, key=val), start=1):
            r[rank_col] = i if _f(r[key]) is not None else ""

    _rank(align_rows, "skill_alignment_weighted", "rank_skill_alignment")
    _rank(align_rows, "knowledge_alignment_weighted",
          "rank_knowledge_alignment")
    # task rank preserved from Round 4
    r4_rank = {r["onetsoc_code"]: r["rank_round4_weighted"] for r in align4}
    for r in align_rows:
        r["rank_task_round4"] = r4_rank.get(r["onetsoc_code"], "")
    # rewrite with rank columns appended in stable column order
    fields = list(align_rows[0].keys())
    for extra in ("rank_task_round4", "rank_skill_alignment",
                  "rank_knowledge_alignment"):
        if extra not in fields:
            fields.append(extra)
    write(os.path.join(OUT, "round_005_soc_alignment.csv"),
          [{k: r.get(k, "") for k in fields} for r in align_rows])

    # ================================================== reliability
    rel_rows = []
    for comp in COMPONENTS:
        second = {k: r for k, r in Jd2.items() if k[1] == comp}
        if not second:
            continue
        common = sorted(set(Jd1) & set(second))
        common = [k for k in common if k[1] == comp]
        if not common:
            continue
        same = sum(1 for k in common
                   if Jd1[k]["label"] == second[k]["label"])
        sc1 = {k[0]: score_by[(k[0], comp, "1")]["llm_score"]
               for k in {(s, comp, "x") for (s, c, e) in common}
               if (k[0], comp, "1") in score_by}
        sc2 = {k[0]: score_by[(k[0], comp, "2")]["llm_score"]
               for k in {(s, comp, "x") for (s, c, e) in common}
               if (k[0], comp, "2") in score_by}
        rel_rows.append({
            "run_id": "run_005", "component": comp,
            "socs": "|".join(sorted(sc2)),
            "items_compared": len(common),
            "label_agreement": round(same / len(common), 4),
            "label_changes": len(common) - same,
            "scores_draw1": json.dumps(sc1),
            "scores_draw2": json.dumps(sc2),
            "score_exact_matches": sum(1 for s in sc2
                                       if sc1.get(s) == sc2.get(s)),
            "score_within_1": sum(1 for s in sc2
                                  if sc1.get(s) is not None
                                  and sc2.get(s) is not None
                                  and abs(float(sc1[s]) - float(sc2[s])) <= 1),
            "positive_label_agreement": round(
                sum(1 for k in common
                    if (Jd1[k]["label"] in ("direct", "partial"))
                    == (second[k]["label"] in ("direct", "partial")))
                / len(common), 4),
            "note": ("draw 2 uses byte-identical inputs at temperature 0.3 "
                     "with a local cache salt, so responses are independent "
                     "draws rather than cache replays"),
        })
    write(os.path.join(OUT, "reliability_results.csv"), rel_rows)

    # ================================================== manual review worklist
    worklist = _build_worklist(order, Jd1, rows_out, item_by, score_by,
                               profile, title_by, rank_by, obj_text, ctx,
                               cov4_by)
    write(os.path.join(OUT, "manual_review_worklist.csv"), worklist)

    # ================================================== api usage + manifest
    rows = []
    if os.path.exists(LEDGER):
        for line in open(LEDGER, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                r["run"] = r.get("run") or "run_001"
                if r["run"] == "run_005":
                    rows.append(r)
    if rows:
        keys = sorted({k for r in rows for k in r})
        write(os.path.join(OUT, "api_usage.csv"),
              [{k: r.get(k, "") for k in keys} for r in rows])
    all_rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8")
                if l.strip()]
    usage = {
        "run_id": "run_005",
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
    for rel in ["agents.md", "config.json", "config_run_005.json",
                "config_run_004.json",
                "pca_program_extraction_csvs/pca_programs.csv",
                "pca_program_extraction_csvs/pca_learning_outcomes.csv",
                "COCI-Program-Export-2026-10-21.csv"]:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            inputs[rel] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
    stamp = json.load(open(os.path.join(CACHE, "onet31_build.json"),
                           encoding="utf-8"))
    manifest = {
        "run_id": "run_005",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "program": {k: profile[k] for k in
                    ["program_key", "program_title", "major_code", "award",
                     "coci_match_status", "objective_count", "input_quality"]},
        "sources": inputs,
        "onet_release": "31.0 (August 2026)",
        "onet_tables_added": {
            t: {"rows": stamp["tables"].get(t),
                "sql_sha256": stamp["source_sha256"].get(t)}
            for t in ["knowledge", "essential_skills", "transferable_skills",
                      "essential_skills_to_work_activities",
                      "transferable_skills_to_work_activities"]},
        "knowledge_element_series": "2.C.* (this release; NOT the classic 3.*)",
        "models": cfg["models"],
        "prompt_version": r5["prompt_version"],
        "parameters": r5,
        "task_component": "Round 4 Condition B read unchanged",
        "composite_score": "not_computed",
        "output_counts": {
            "skill_knowledge_items": len(items),
            "skill_work_activities_context_rows": len(ctx),
            "component_profiles": len(prof),
            "judgments_draw1": sum(1 for r in J if r["draw"] == "1"),
            "judgments_draw2": len(J2),
            "scores": len(SC),
            "alignment_rows": len(rows_out),
            "matrix_rows": len(align_rows),
            "objective_rows": len(obj_rows),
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

    # ---------------------------------------------------------------- print
    def pc(v):
        return "n/a" if v in ("", None) else f"{100 * float(v):.1f}%"

    print(f"\n{'SOC':<12}{'taskB':>8}{'skill':>8}{'know':>8}"
          f"{'scT':>4}{'scS':>4}{'scK':>4}  note")
    for r in align_rows:
        print(f"{r['onetsoc_code']:<12}"
              f"{pc(r['task_coverage_weighted_condition_b']):>8}"
              f"{pc(r['skill_alignment_weighted']):>8}"
              f"{pc(r['knowledge_alignment_weighted']):>8}"
              f"{str(r['llm_score_task_condition_b']):>4}"
              f"{str(r['llm_score_skill']):>4}"
              f"{str(r['llm_score_knowledge']):>4}  "
              f"{r['knowledge_denominator_status']}")
    print(f"\napi: {usage['calls']} calls, "
          f"{usage['prompt_tokens']:,} prompt + "
          f"{usage['completion_tokens']:,} completion "
          f"({usage['reasoning_tokens']:,} reasoning), "
          f"${usage['cost_usd']:.5f} new; cumulative "
          f"${usage['cumulative_all_runs_usd']:.5f} of "
          f"${usage['budget_cap_total_usd']:.2f}")
    print(f"worklist rows: {len(worklist)} | reliability rows: "
          f"{len(rel_rows)} | objective rows: {len(obj_rows)}")
    print("composite Task/Skill/Knowledge score: not_computed (by design)")
    return 0


def _build_worklist(order, Jd1, rows_out, item_by, score_by, profile,
                    title_by, rank_by, obj_text, ctx, cov4_by):
    """Manual-review candidates across both new components; blank human_*."""
    cands = defaultdict(list)
    ctx_pos = {(c["onetsoc_code"], c["element_id"]) for c in ctx
               if c["n_soc_core_tasks_reachable"] and
               int(c["n_soc_core_tasks_reachable"]) > 0}

    for soc in order:
        for comp in COMPONENTS:
            for (s, c, e), j in Jd1.items():
                if s != soc or c != comp:
                    continue
                meta = item_by[(s, c, e)]
                row = {
                    "row_type": "element",
                    "onetsoc_code": soc,
                    "occupation_title": title_by[soc],
                    "retrieval_rank": rank_by[soc],
                    "component": comp,
                    "skill_class": meta["skill_class"],
                    "element_id": e,
                    "element_name": meta["element_name"],
                    "element_description": meta["element_description"],
                    "importance_im": meta["im_value"],
                    "level_lv": meta["lv_value"],
                    "in_denominator_important":
                        meta["in_denominator_important"],
                    "label": j["label"],
                    "credit": j["credit"],
                    "establishes_task_performance":
                        j["establishes_task_performance"],
                    "objective_id": j["supporting_objective_ids"],
                    "objective_text": "|".join(
                        obj_text.get(o, "") for o in
                        (j["supporting_objective_ids"] or "").split("|")
                        if o),
                    "evidence_quote": j["evidence_quote"],
                    "supported_competency": j["supported_competency"],
                    "missing_competency": j["missing_competency"],
                    "explanation": j["explanation"],
                    "relationship_status": j["relationship_status"],
                    "n_official_gwa_links": j["n_official_gwa_links"],
                    "official_path_reaches_task": (
                        "Y" if comp == "skill" and (soc, e) in ctx_pos
                        else "n/a" if comp == "knowledge" else "N"),
                    "llm_score_component": score_by.get(
                        (soc, comp, "1"), {}).get("llm_score", ""),
                    "round4_task_coverage_weighted": cov4_by.get(
                        soc, {}).get("cond_b_weighted_task_coverage", ""),
                }
                pos = j["label"] in ("direct", "partial")
                imp = meta["in_denominator_important"] == "Y"
                im = float(meta["im_value"])
                if comp == "knowledge" and pos:
                    cands["knowledge_positive_not_task_evidence"].append(dict(row))
                if comp == "skill" and pos and str(
                        j["establishes_task_performance"]).lower() != "true":
                    cands["skill_positive_without_task_performance"].append(
                        dict(row))
                if j["label"] == "direct":
                    cands["direct_match"].append(dict(row))
                if pos and not imp:
                    cands["positive_below_importance_threshold"].append(
                        dict(row))
                if not pos and imp and im >= 4.0:
                    cands["high_importance_none"].append(dict(row))
                if j["label"] == "uncertain":
                    cands["uncertain_judgment"].append(dict(row))
                if pos and j["relationship_status"] == \
                        "no_official_relationship":
                    cands["positive_without_official_relationship"].append(
                        dict(row))
                if pos and comp == "knowledge" and str(
                        j["establishes_task_performance"]).lower() == "true":
                    cands["knowledge_claimed_as_task_performance"].append(
                        dict(row))

    caps = {
        "knowledge_positive_not_task_evidence": 25,
        "skill_positive_without_task_performance": 20,
        "direct_match": 20,
        "positive_below_importance_threshold": 20,
        "high_importance_none": 20,
        "uncertain_judgment": 15,
        "positive_without_official_relationship": 15,
        "knowledge_claimed_as_task_performance": 15,
    }
    picked, seen = [], set()
    for reason in caps:
        rows = sorted(cands.get(reason, []),
                      key=lambda r: (-float(r["importance_im"] or 0),
                                     r["onetsoc_code"], r["element_id"]))
        n = 0
        for r in rows:
            key = (reason, r["onetsoc_code"], r["component"], r["element_id"])
            if key in seen or n >= caps[reason]:
                continue
            seen.add(key)
            rr = dict(r)
            rr["priority_reason"] = reason
            picked.append(rr)
            n += 1

    # every occupation represented
    for soc in order:
        if any(r["onetsoc_code"] == soc for r in picked):
            continue
        rows = [r for r in cands.get("high_importance_none", [])
                + cands.get("knowledge_positive_not_task_evidence", [])
                if r["onetsoc_code"] == soc]
        for r in rows[:4]:
            rr = dict(r)
            rr["priority_reason"] = "occupation_representation"
            picked.append(rr)

    if len(picked) < 60:
        pool = [r for k in cands for r in cands[k]]
        for r in pool:
            if len(picked) >= 60:
                break
            key = ("topup", r["onetsoc_code"], r["component"], r["element_id"])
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
            x["onetsoc_code"], x["component"],
            x["priority_reason"], -float(x["importance_im"] or 0))), start=1):
        row = {"review_id": f"MR5-{i:03d}"}
        row.update(r)
        row["human_reviewer"] = ""
        row["human_label"] = ""
        row["human_notes"] = ""
        row["reviewed_date"] = ""
        out.append({k: row.get(k, "") for k in fields})
    return out


if __name__ == "__main__":
    raise SystemExit(main())
