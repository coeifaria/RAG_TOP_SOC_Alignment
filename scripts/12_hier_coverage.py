#!/usr/bin/env python
"""Round 2, step 3: deterministic coverage, program-objective alignment,
Round 1 vs Round 2 comparison, and the run_002 API usage table.

    uv run --with numpy --with requests python scripts/12_hier_coverage.py

Metrics (all computed locally, never by the model):

  Combined Coverage (PRIMARY)
      = (sum of unique eligible task credits + sum of unique eligible GWA
         credits) / (n eligible Core Tasks + n eligible GWAs)
      Each task counts ONCE no matter how many DWA/GWA branches show it.

  Task Coverage / GWA Coverage       diagnostic components
  75/25 measure                      carried over from Round 1 for comparison
  Hierarchy-constrained (SENSITIVITY)
      for an eligible GWA with eligible descendant Core tasks:
          gwa credit := mean credit of its unique eligible descendant tasks
      for an eligible GWA with none: keep its own LLM judgment, flag standalone
  Program Objective Alignment (reverse direction, task-based)
      = sum over the 4 objectives of that objective's highest task credit / 4
      GWA-only objective evidence is reported separately.
"""

from __future__ import annotations

import csv
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_002")
CACHE = os.path.join(ROOT, "cache")
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}


def read_csv(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(p, rows):
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def safe(n, d):
    return None if not d else n / d


def r6(x):
    return None if x is None else round(x, 6)


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_002.json"), encoding="utf-8") as fh:
        r2cfg = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)
    with open(os.path.join(OUT, "onet_task_activity_hierarchy.json"),
              encoding="utf-8") as fh:
        hier = json.load(fh)

    judg = read_csv(os.path.join(OUT, "hierarchical_llm_judgments.csv"))
    scores = read_csv(os.path.join(OUT, "hierarchical_llm_scores.csv"))
    by_soc = defaultdict(list)
    for j in judg:
        by_soc[j["onetsoc_code"]].append(j)
    score_by = {s["onetsoc_code"]: s for s in scores}
    soc_meta = {s["onetsoc_code"]: s for s in hier["socs"]}
    order = sorted(soc_meta, key=lambda s: soc_meta[s]["retrieval_rank"])

    # Round 1 (independent condition)
    r1_rows = [r for r in read_csv(os.path.join(OUT1,
                                                "soc_alignment_results.csv"))
               if r["condition"] == "independent"]
    r1_by = {r["onetsoc_code"]: r for r in r1_rows}
    r1_judg = [r for r in read_csv(os.path.join(OUT1,
                                                "task_gwa_judgments.csv"))
               if r["condition"] == "independent"]
    r1_j = defaultdict(dict)
    for r in r1_judg:
        r1_j[r["onetsoc_code"]][(r["item_type"], r["item_id"])] = r

    # ==================================================================
    # 1. coverage + program objective alignment
    # ==================================================================
    align_rows, obj_rows, result_rows = [], [], []
    for soc in order:
        meta = soc_meta[soc]
        rows = by_soc.get(soc, [])
        if not rows:
            print(f"  (skipping {soc}: no hierarchical judgments yet)")
            continue
        exp_t = [str(t) for t in meta["eligible_task_ids"]]
        exp_g = list(meta["eligible_gwa_ids"])
        trows = {r["item_id"]: r for r in rows if r["item_type"] == "task"}
        grows = {r["item_id"]: r for r in rows if r["item_type"] == "gwa"}

        # ---- program objective alignment (task-based, reverse direction)
        obj_stats = {}
        for o in profile["objectives"]:
            oid = o["objective_id"]
            best_t, best_t_id, best_g, best_g_id = 0.0, "", 0.0, ""
            for tid, r in trows.items():
                ids = (r["supporting_objective_ids"] or "").split("|")
                if oid in ids and float(r["credit"]) > best_t:
                    best_t, best_t_id = float(r["credit"]), tid
            for gid, r in grows.items():
                ids = (r["supporting_objective_ids"] or "").split("|")
                if oid in ids and float(r["credit"]) > best_g:
                    best_g, best_g_id = float(r["credit"]), gid
            obj_stats[oid] = (best_t, best_t_id, best_g, best_g_id)
            obj_rows.append({
                "run_id": "run_002", "program_key": profile["program_key"],
                "onetsoc_code": soc, "soc6": soc[:7],
                "objective_id": oid,
                "objective_number": o["objective_number"],
                "objective_text": o["text"],
                "max_task_credit": best_t,
                "best_matching_task_id": best_t_id,
                "best_matching_task_text":
                    trows[best_t_id]["item_text"] if best_t_id in trows else "",
                "max_gwa_credit_separate": best_g,
                "best_matching_gwa_id": best_g_id,
                "gwa_only_evidence": "Y" if (best_t == 0 and best_g > 0) else "N",
                "objective_counts_in_alignment": "Y" if best_t > 0 else "N",
            })
        poa = sum(v[0] for v in obj_stats.values()) / len(obj_stats)
        poa_gwa = sum(v[2] for v in obj_stats.values()) / len(obj_stats)
        gwa_only = sum(1 for v in obj_stats.values() if v[0] == 0 and v[2] > 0)

        # ---- coverage -----------------------------------------------------
        n_t, n_g = len(exp_t), len(exp_g)
        task_credit = sum(float(trows[t]["credit"]) for t in exp_t if t in trows)
        gwa_credit = sum(float(grows[g]["credit"]) for g in exp_g if g in grows)

        # hierarchy-constrained sensitivity
        capped, standalone = {}, []
        for g in exp_g:
            desc = [str(d) for d in meta["gwa_descendant_task_ids"].get(g, [])
                    if str(d) in trows]
            if desc:
                capped[g] = sum(float(trows[d]["credit"]) for d in desc) / len(desc)
            else:
                capped[g] = float(grows[g]["credit"]) if g in grows else 0.0
                standalone.append(g)
        gwa_credit_adj = sum(capped[g] for g in exp_g)

        tc = safe(task_credit, n_t)
        gc = safe(gwa_credit, n_g)
        pool = safe(task_credit + gwa_credit, n_t + n_g)
        comb = (None if (tc is None or gc is None)
                else 0.75 * tc + 0.25 * gc)
        combined_primary = safe(task_credit + gwa_credit, n_t + n_g)
        combined_hier = safe(task_credit + gwa_credit_adj, n_t + n_g)

        complete = (len(trows) == n_t and len(grows) == n_g
                    and set(trows) == set(exp_t) and set(grows) == set(exp_g))
        s = score_by.get(soc, {})
        r1 = r1_by.get(soc, {})

        labels_t = defaultdict(int)
        labels_g = defaultdict(int)
        for t in exp_t:
            if t in trows:
                labels_t[trows[t]["label"]] += 1
        for g in exp_g:
            if g in grows:
                labels_g[grows[g]["label"]] += 1

        flags = []
        if not complete:
            flags.append("incomplete")
        if s and combined_primary is not None:
            gap = abs(float(s["llm_score"]) / 10 - combined_primary)
            if gap >= 0.35:
                flags.append(f"score_coverage_gap_{gap:.2f}")
        if n_t == 0 and n_g == 0:
            flags.append("not_evaluable")

        result_rows.append({
            "run_id": "run_002", "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": soc[:7],
            "occupation_title": meta["occupation_title"],
            "retrieval_rank": meta["retrieval_rank"],
            "n_eligible_tasks": n_t, "n_eligible_gwas": n_g,
            "n_judged_tasks": len(trows), "n_judged_gwas": len(grows),
            "judgments_complete": complete,
            # ---- primary + diagnostics
            "combined_coverage": r6(combined_primary),
            "task_coverage": r6(tc), "gwa_coverage": r6(gc),
            "pooled_coverage": r6(pool),
            "combined_coverage_75_25": r6(comb),
            "combined_coverage_hierarchy_constrained": r6(combined_hier),
            # ---- label counts
            "n_direct": labels_t["direct"] + labels_g["direct"],
            "n_partial": labels_t["partial"] + labels_g["partial"],
            "n_none": labels_t["none"] + labels_g["none"],
            "n_uncertain": labels_t["uncertain"] + labels_g["uncertain"],
            "n_direct_tasks": labels_t["direct"],
            "n_partial_tasks": labels_t["partial"],
            "n_direct_gwas": labels_g["direct"],
            "n_partial_gwas": labels_g["partial"],
            # ---- hierarchy sensitivity bookkeeping
            "n_gwas_capped": n_g - len(standalone),
            "n_gwas_standalone": len(standalone),
            "gwa_credit_sum": round(gwa_credit, 4),
            "gwa_credit_sum_capped": round(gwa_credit_adj, 4),
            "gwa_credit_removed_by_cap": round(gwa_credit - gwa_credit_adj, 4),
            # ---- reverse direction
            "program_objective_alignment": r6(poa),
            "program_objective_alignment_gwa_only_measure": r6(poa_gwa),
            "n_objectives_gwa_only_evidence": gwa_only,
            # ---- round 2 score
            "llm_score": s.get("llm_score", ""),
            "llm_rationale": s.get("llm_rationale", ""),
            "n_inconsistencies": s.get("n_inconsistencies", ""),
            "model": s.get("model", cfg["models"]["judge"]),
            "prompt_version": r2cfg["prompt_version"],
            "cost_usd": s.get("cost_usd", ""),
            "prompt_tokens": s.get("prompt_tokens", ""),
            "completion_tokens": s.get("completion_tokens", ""),
            # ---- round 1 for reference
            "round1_task_coverage": r1.get("task_coverage", ""),
            "round1_gwa_coverage": r1.get("gwa_coverage", ""),
            "round1_pooled_coverage": r1.get("pooled_coverage", ""),
            "round1_combined_75_25": r1.get("combined_coverage_75_25", ""),
            "round1_llm_score": r1.get("llm_score", ""),
            "flags": "|".join(flags),
        })

    # ranks (R2): by combined coverage desc, then llm score desc
    for i, r in enumerate(sorted(
            result_rows,
            key=lambda r: (-(r["combined_coverage"] or -1),
                           -float(r["llm_score"] or -1), r["onetsoc_code"])),
            start=1):
        r["rank_by_combined_coverage"] = i
    r1_rank = {r["onetsoc_code"]: r["rank_by_combined_coverage"]
               for r in r1_rows}
    for r in result_rows:
        r["round1_rank_by_combined_coverage"] = r1_rank.get(r["onetsoc_code"], "")

    write_csv(os.path.join(OUT, "hierarchical_soc_alignment.csv"), result_rows)
    write_csv(os.path.join(OUT, "program_objective_alignment.csv"), obj_rows)

    # ==================================================================
    # 2. Round 1 vs Round 2 comparison
    # ==================================================================
    comp_rows = []
    judged = [r["onetsoc_code"] for r in result_rows]
    for soc in judged:
        r2 = next(r for r in result_rows if r["onetsoc_code"] == soc)
        r1 = r1_by.get(soc, {})
        cur = {(j["item_type"], j["item_id"]): j for j in by_soc.get(soc, [])}
        old = r1_j.get(soc, {})
        common = sorted(set(cur) & set(old))
        changes = []
        t_chg = g_chg = 0
        for k in common:
            if cur[k]["label"] != old[k]["label"]:
                changes.append({
                    "item_type": k[0], "item_id": k[1],
                    "round1": old[k]["label"], "round2": cur[k]["label"],
                    "round1_credit": old[k]["credit"],
                    "round2_credit": cur[k]["credit"],
                })
                if k[0] == "task":
                    t_chg += 1
                else:
                    g_chg += 1
        same = len(common) - len(changes)
        d_score = (float(r2["llm_score"]) - float(r1["llm_score"])
                   if r2["llm_score"] != "" and r1.get("llm_score") else "")
        d_comb = (float(r2["combined_coverage"]) - float(r1["pooled_coverage"])
                  if r2["combined_coverage"] is not None
                  and r1.get("pooled_coverage") else "")
        notes = []
        if t_chg:
            notes.append(f"{t_chg} task label(s) changed vs Round 1")
        if g_chg:
            notes.append(f"{g_chg} GWA label(s) changed vs Round 1")
        if r2["n_gwas_capped"]:
            notes.append(
                f"{r2['n_gwas_capped']} GWA credit(s) capped at descendant-task "
                f"mean (removed {r2['gwa_credit_removed_by_cap']} credit)")
        if not t_chg and not g_chg:
            notes.append("no per-item label change vs Round 1")
        comp_rows.append({
            "run_id": "run_002", "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": r2["soc6"],
            "occupation_title": r2["occupation_title"],
            "retrieval_rank": r2["retrieval_rank"],
            "round1_task_coverage": r1.get("task_coverage", ""),
            "round1_gwa_coverage": r1.get("gwa_coverage", ""),
            "round1_pooled_coverage": r1.get("pooled_coverage", ""),
            "round1_combined_75_25": r1.get("combined_coverage_75_25", ""),
            "round1_llm_score": r1.get("llm_score", ""),
            "round1_rank": r1.get("rank_by_combined_coverage", ""),
            "round2_task_coverage": r2["task_coverage"],
            "round2_gwa_coverage": r2["gwa_coverage"],
            "round2_combined_coverage": r2["combined_coverage"],
            "round2_combined_75_25": r2["combined_coverage_75_25"],
            "round2_hierarchy_constrained": r2[
                "combined_coverage_hierarchy_constrained"],
            "round2_program_objective_alignment": r2[
                "program_objective_alignment"],
            "round2_llm_score": r2["llm_score"],
            "round2_rank": r2["rank_by_combined_coverage"],
            "delta_llm_score": d_score,
            "delta_combined_vs_round1_pooled": r6(d_comb) if d_comb != "" else "",
            "delta_rank": (int(r2["round1_rank_by_combined_coverage"])
                           - int(r2["rank_by_combined_coverage"])
                           if r2["round1_rank_by_combined_coverage"] else ""),
            "items_compared": len(common),
            "label_agreement_rate": round(same / len(common), 4)
                                     if common else "",
            "task_label_changes": t_chg,
            "gwa_label_changes": g_chg,
            "label_changes_json": json.dumps(changes, ensure_ascii=False),
            "round2_inconsistencies": r2["n_inconsistencies"],
            "difference_notes": "; ".join(notes),
        })
    write_csv(os.path.join(OUT, "round_001_vs_002.csv"), comp_rows)

    # ==================================================================
    # 3. run_002 API usage
    # ==================================================================
    ledger = os.path.join(CACHE, "api_usage.jsonl")
    rows = []
    if os.path.exists(ledger):
        for line in open(ledger, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                r["run"] = r.get("run") or "run_001"
                if r["run"] == "run_002":
                    rows.append(r)
    if rows:
        keys = sorted({k for r in rows for k in r})
        write_csv(os.path.join(OUT, "api_usage.csv"),
                  [{k: r.get(k, "") for k in keys} for r in rows])
        with open(os.path.join(OUT, "api_usage_summary.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({
                "run_id": "run_002",
                "calls": len(rows),
                "prompt_tokens": sum(r.get("prompt_tokens") or 0 for r in rows),
                "completion_tokens": sum(r.get("completion_tokens") or 0
                                         for r in rows),
                "reasoning_tokens": sum(r.get("reasoning_tokens") or 0
                                        for r in rows),
                "cost_usd": round(sum(r.get("cost_usd") or 0 for r in rows), 6),
                "budget_cap_total_usd": cfg["budget"]["max_run_cost_usd"],
                "cumulative_all_runs_usd": round(
                    sum(json.loads(l).get("cost_usd") or 0
                        for l in open(ledger, encoding="utf-8") if l.strip()), 6),
            }, fh, indent=2)

    # ==================================================================
    print(f"SOCs with hierarchical judgments: {len(result_rows)}")
    print(f"{'SOC':<12}{'T-cov':>8}{'G-cov':>8}{'COMB':>8}{'HIER':>8}"
          f"{'75/25':>8}{'POA':>7}{'R1':>4}{'R2':>4}")
    for r in sorted(result_rows,
                    key=lambda x: x["rank_by_combined_coverage"]):
        print(f"{r['onetsoc_code']:<12}"
              f"{(r['task_coverage'] or 0):>8.3f}"
              f"{(r['gwa_coverage'] or 0):>8.3f}"
              f"{(r['combined_coverage'] or 0):>8.3f}"
              f"{(r['combined_coverage_hierarchy_constrained'] or 0):>8.3f}"
              f"{(r['combined_coverage_75_25'] or 0):>8.3f}"
              f"{(r['program_objective_alignment'] or 0):>7.2f}"
              f"{str(r['round1_llm_score']):>4}{str(r['llm_score']):>4}")
    tot = json.load(open(os.path.join(OUT, "api_usage_summary.json"),
                         encoding="utf-8")) if rows else {}
    print(f"\nrun_002 spend: ${tot.get('cost_usd', 0):.5f} over "
          f"{tot.get('calls', 0)} calls; cumulative all runs "
          f"${tot.get('cumulative_all_runs_usd', 0):.5f} of "
          f"${cfg['budget']['max_run_cost_usd']:.2f}")
    print("wrote hierarchical_soc_alignment.csv, program_objective_alignment.csv,"
          " round_001_vs_002.csv, api_usage.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())