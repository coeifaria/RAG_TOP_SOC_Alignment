#!/usr/bin/env python
"""Round 6, step 5: deterministic analysis of the four conditions.

    uv run --with numpy --with requests python scripts/45_round6_analysis.py

Conditions compared (never merged):
    A  PLO    -> DWAs     outputs/run_006/plo_dwa_judgments.csv
    B  course -> DWAs     outputs/run_006/course_dwa_judgments.csv
    C  course -> Tasks    outputs/run_006/course_task_judgments.csv
    R4 PLO    -> Tasks    outputs/run_004/condition_b_task_judgments.csv (read-only)

Outputs (outputs/run_006/):
    plo_dwa_alignment.csv           per-SOC DWA alignment for A (and B)
    dwa_task_consistency.csv        DWA<->Task diagnostic (no credit transfer)
    round_006_soc_comparison.csv    the four conditions side by side
    method_comparison.csv           condition-level comparison, five criteria
    manual_review_worklist.csv      >=80 stratified rows, blank human_* fields
    reliability_results.csv         independent re-draw agreement per condition
    api_usage.csv / api_usage_summary.json / run_manifest.json
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT4 = os.path.join(OUT1, "run_004")
OUT5 = os.path.join(OUT1, "run_005")
OUT6 = os.path.join(OUT1, "run_006")
CACHE = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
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


def pc(v):
    return "n/a" if v in ("", None) else f"{100 * float(v):.1f}%"


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_006.json"),
              encoding="utf-8") as fh:
        r6 = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)

    inv = rd(os.path.join(OUT6, "onet_soc_dwa_inventory.csv"))
    links = rd(os.path.join(OUT6, "onet_task_dwa_links.csv"))
    JA = rd(os.path.join(OUT6, "plo_dwa_judgments.csv"))
    JB = rd(os.path.join(OUT6, "course_dwa_judgments.csv"))
    JC = rd(os.path.join(OUT6, "course_task_judgments.csv"))
    SA = rd(os.path.join(OUT6, "plo_dwa_scores.csv"))
    SB = rd(os.path.join(OUT6, "course_dwa_scores.csv"))
    SC = rd(os.path.join(OUT6, "course_task_scores.csv"))
    # Round 4 baseline (read-only)
    J4 = rd(os.path.join(OUT4, "condition_b_task_judgments.csv"))
    cov4 = rd(os.path.join(OUT4, "task_coverage_results.csv"))
    align4 = rd(os.path.join(OUT4, "round_004_soc_alignment.csv"))
    # Round 5 context (read-only)
    r5 = (rd(os.path.join(OUT5, "round_005_soc_alignment.csv"))
          if os.path.exists(os.path.join(OUT5, "round_005_soc_alignment.csv"))
          else [])
    ranks = rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    courses = rd(os.path.join(OUT6, "program_course_requirements.csv"))
    evidence = rd(os.path.join(OUT6, "course_objectives_verified.csv"))

    order = [r["onetsoc_code"] for r in
             sorted(ranks, key=lambda x: int(x["retrieval_rank"]))
             if r["judged_top10"] == "Y"]
    rank_by = {r["onetsoc_code"]: int(r["retrieval_rank"]) for r in ranks}
    title_by = {r["onetsoc_code"]: r["title"] for r in ranks}
    cov4_by = {r["onetsoc_code"]: r for r in cov4}
    align4_by = {r["onetsoc_code"]: r for r in align4}
    r5_by = {r["onetsoc_code"]: r for r in r5}

    JA1 = {(r["onetsoc_code"], r["dwa_element_id"]): r for r in JA
           if r["draw"] == "1"}
    JB1 = {(r["onetsoc_code"], r["dwa_element_id"]): r for r in JB
           if r["draw"] == "1"}
    JC1 = {(r["onetsoc_code"], r["task_id"]): r for r in JC
           if r["draw"] == "1"}
    J41 = {(r["onetsoc_code"], r["task_id"]): r for r in J4
           if r["draw"] == "1"}
    inv_by = defaultdict(dict)
    for r in inv:
        inv_by[r["onetsoc_code"]][r["dwa_element_id"]] = r
    link_by = defaultdict(lambda: defaultdict(list))
    for r in links:
        if r["dwa_element_id"]:
            link_by[r["onetsoc_code"]][r["dwa_element_id"]].append(r)

    # ============================================ per-SOC DWA alignment (A/B)
    align_rows = []
    for soc in order:
        for cond, J, ev, scores in (("A", JA1, "plo", SA),
                                    ("B", JB1, "course", SB)):
            rows = [J[(soc, d)] for d in inv_by[soc] if (soc, d) in J]
            counts = {k: 0 for k in CREDIT}
            wsum = 0.0
            for r in rows:
                counts[r["label"]] += 1
                wsum += float(r["credit"])
            n = len(inv_by[soc])
            # derived sensitivity weight: split each linked task's importance
            # equally across its DWAs (no task importance double-counted)
            dw = {}
            for d, lks in link_by[soc].items():
                tot = 0.0
                for l in lks:
                    n_d = int(l["n_dwas_for_this_task"] or 1)
                    tot += float(l["task_importance"] or 0) / max(n_d, 1)
                dw[d] = tot
            der_num = sum(dw.get(r["dwa_element_id"], 0) * float(r["credit"])
                          for r in rows)
            der_den = sum(dw.get(d, 0.0) for d in inv_by[soc])
            n_judged = len(rows)
            missing = n - n_judged
            align_rows.append({
                "run_id": "run_006", "program_key": profile["program_key"],
                "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title_by[soc],
                "retrieval_rank": rank_by[soc],
                "condition": cond, "evidence_source": ev,
                "n_unique_dwas": n,
                "n_dwas_judged": n_judged,
                "missing_dwas": missing,
                "n_direct": counts["direct"], "n_partial": counts["partial"],
                "n_none": counts["none"], "n_uncertain": counts["uncertain"],
                "n_positive": counts["direct"] + counts["partial"],
                "dwa_alignment_unweighted": (round(wsum / n, 6)
                                             if n and not missing else ""),
                "positive_dwa_ids": "|".join(
                    r["dwa_element_id"] for r in rows
                    if r["label"] in ("direct", "partial")),
                "sum_derived_weight": round(der_den, 4),
                "derived_weighted_sensitivity": (
                    round(der_num / der_den, 6) if der_den and not missing
                    else ""),
                "derived_weight_formula": (
                    "each linked Core Task's IM is split equally across its "
                    "DWA links; sum of derived weights = sum of linked task "
                    "IM (no double counting)"),
                "native_dwa_importance": "none_published_by_onet",
                "llm_calls": sum(1 for s in scores
                                 if s["onetsoc_code"] == soc
                                 and s["condition"] == cond
                                 and s["draw"] == "1"),
            })
    write(os.path.join(OUT6, "plo_dwa_alignment.csv"), align_rows)

    # ============================================ DWA <-> Task consistency
    def task_pos(cond_key, soc, tid):
        j = (J41 if cond_key == "A" else JC1).get((soc, tid))
        if not j:
            return None
        return float(j["credit"]) > 0

    # evidence quote reuse inside one SOC (signals topic-level support)
    quote_use = defaultdict(lambda: defaultdict(int))
    for cond, J in (("A", JA1), ("B", JB1)):
        for (soc, d), r in J.items():
            if r["label"] in ("direct", "partial") and r["evidence_quote"]:
                quote_use[(cond, soc)][r["evidence_quote"]] += 1

    cons_rows = []
    for cond, J, ev in (("A", JA1, "plo"), ("B", JB1, "course")):
        other = "C" if cond == "A" else "A"
        for (soc, d), r in J.items():
            if r["label"] not in ("direct", "partial"):
                continue
            lks = link_by[soc].get(d, [])
            tids = sorted({l["task_id"] for l in lks})
            states = [task_pos(cond, soc, t) for t in tids]
            states_other = [task_pos(other, soc, t) for t in tids]
            known = [s for s in states if s is not None]
            if len(known) < len(tids):
                klass = "insufficient_evidence"
            elif known and all(known):
                klass = "task_confirmed"
            elif any(known):
                klass = "task_partially_supported"
            elif any(s for s in states_other if s is not None):
                klass = "dwa_only"
            elif quote_use[(cond, soc)][r["evidence_quote"]] > 1:
                klass = "topical_only"
            else:
                klass = "dwa_only"
            cons_rows.append({
                "run_id": "run_006",
                "row_type": "dwa_positive",
                "condition": cond, "evidence_source": ev,
                "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title_by[soc],
                "retrieval_rank": rank_by[soc],
                "dwa_element_id": d, "dwa_text": r["dwa_text"],
                "dwa_label": r["label"], "dwa_credit": r["credit"],
                "task_id": "", "task_text": "", "task_importance": "",
                "linked_core_task_ids": "|".join(tids),
                "n_linked_core_tasks": len(tids),
                "linked_task_labels_same_evidence": "|".join(
                    f"{t}:{((J41 if cond=='A' else JC1).get((soc,t)) or {}).get('label','NA')}"
                    for t in tids),
                "linked_task_positive_count": sum(1 for s in known if s),
                "linked_task_positive_count_other_evidence":
                    sum(1 for s in states_other if s),
                "consistency_class": klass,
                "credit_transferred_to_task": "N (diagnostic only)",
                "dwa_evidence_quote": r["evidence_quote"],
                "dwa_evidence_course": r.get("course_code", "")
                if ev == "course" else "",
                "recycled_quote_within_soc":
                    "Y" if quote_use[(cond, soc)][r["evidence_quote"]] > 1
                    else "N",
                "explanation": r["explanation"],
            })

    # task-positive / DWA-negative cases (both evidence sources)
    for cond, Jt, jdwa in (("A", J41, JA1), ("C", JC1, JB1)):
        wcond = "A" if cond == "A" else "B"
        for (soc, t), r in Jt.items():
            if r["draw"] != "1" and cond == "A":
                continue
            if float(r["credit"]) <= 0:
                continue
            # linked DWAs of this task
            dw_of_t = sorted({l["dwa_element_id"]
                              for l in links
                              if l["onetsoc_code"] == soc
                              and l["task_id"] == t and l["dwa_element_id"]})
            dlabels = {d: jdwa.get((soc, d), {}).get("label", "NA")
                       for d in dw_of_t}
            if not dw_of_t:
                continue
            if any(v in ("direct", "partial") for v in dlabels.values()):
                continue
            cons_rows.append({
                "run_id": "run_006",
                "row_type": "task_positive_dwa_negative",
                "condition": cond, "evidence_source":
                    "plo" if cond == "A" else "course",
                "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title_by[soc],
                "retrieval_rank": rank_by[soc],
                "dwa_element_id": "|".join(dw_of_t),
                "dwa_text": " || ".join(
                    inv_by[soc].get(d, {}).get("dwa_text", "")
                    for d in dw_of_t),
                "dwa_label": "|".join(f"{d}:{v}" for d, v in dlabels.items()),
                "dwa_credit": "",
                "task_id": t, "task_text": _ttext(r),
                "task_importance": r.get("item_importance")
                or r.get("task_importance", ""),
                "linked_core_task_ids": t, "n_linked_core_tasks": 1,
                "linked_task_labels_same_evidence": f"{t}:{r['label']}",
                "linked_task_positive_count": 1,
                "linked_task_positive_count_other_evidence": "",
                "consistency_class": "task_positive_dwa_negative",
                "credit_transferred_to_task": "n/a (task judged directly)",
                "dwa_evidence_quote": "",
                "dwa_evidence_course": "",
                "recycled_quote_within_soc": "N",
                "explanation": r.get("explanation", ""),
            })
    write(os.path.join(OUT6, "dwa_task_consistency.csv"), cons_rows)

    # ============================================ four-condition comparison
    comp_rows = []
    for soc in order:
        a = next(r for r in align_rows if r["onetsoc_code"] == soc
                 and r["condition"] == "A")
        b = next(r for r in align_rows if r["onetsoc_code"] == soc
                 and r["condition"] == "B")
        c_tasks = [JC1[(soc, t)] for (s, t) in JC1 if s == soc]
        sum_im = sum(float(r["item_importance"]) for r in c_tasks)
        c_w = (sum(float(r["item_importance"]) * float(r["credit"])
                   for r in c_tasks) / sum_im) if sum_im else None
        c_u = (sum(float(r["credit"]) for r in c_tasks) / len(c_tasks)) \
            if c_tasks else None
        r4 = align4_by[soc]
        comp_rows.append({
            "run_id": "run_006", "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": soc[:7],
            "occupation_title": title_by[soc],
            "retrieval_rank": rank_by[soc],
            # ---- condition R4 (baseline, read-only)
            "R4_plo_task_weighted_coverage":
                r4["task_coverage_weighted_condition_b"],
            "R4_plo_task_unweighted_coverage":
                r4["task_coverage_unweighted_condition_b"],
            "R4_n_core_tasks": r4["n_eligible_core_tasks"],
            "R4_n_positive_tasks": int(r4["n_direct_condition_b"] or 0)
            + int(r4["n_partial_condition_b"] or 0),
            "R4_llm_score": r4["llm_score_condition_b"],
            # ---- condition A
            "A_plo_dwa_unweighted": a["dwa_alignment_unweighted"],
            "A_n_dwas": a["n_unique_dwas"],
            "A_n_positive_dwas": a["n_positive"],
            "A_n_direct": a["n_direct"], "A_n_partial": a["n_partial"],
            "A_n_uncertain": a["n_uncertain"],
            "A_derived_weighted_sensitivity":
                a["derived_weighted_sensitivity"],
            # ---- condition B
            "B_course_dwa_unweighted": b["dwa_alignment_unweighted"],
            "B_n_positive_dwas": b["n_positive"],
            "B_n_direct": b["n_direct"], "B_n_partial": b["n_partial"],
            "B_derived_weighted_sensitivity":
                b["derived_weighted_sensitivity"],
            # ---- condition C
            "C_course_task_weighted_coverage":
                round(c_w, 6) if c_w is not None else "",
            "C_course_task_unweighted_coverage":
                round(c_u, 6) if c_u is not None else "",
            "C_n_core_tasks": len(c_tasks),
            "C_n_positive_tasks": sum(1 for r in c_tasks
                                      if float(r["credit"]) > 0),
            "C_n_positive_from_required_courses": sum(
                1 for r in c_tasks if float(r["credit"]) > 0
                and r["required_elective_status"] ==
                "required_all_pathways"),
            "C_n_positive_from_conditional_courses": sum(
                1 for r in c_tasks if float(r["credit"]) > 0
                and r["required_elective_status"] !=
                "required_all_pathways"),
            "C_evidence_status": "provisional_partial_coverage: "
                                 "tier-4 catalog descriptions only; "
                                 "tiers 1-3 unavailable",
            # ---- round 5 context (read-only)
            "R5_skill_alignment": r5_by.get(soc, {}).get(
                "skill_alignment_weighted", ""),
            "R5_knowledge_alignment": r5_by.get(soc, {}).get(
                "knowledge_alignment_weighted", ""),
            "composite": "not_computed",
            "model": cfg["models"]["judge"],
            "prompt_version": r6["prompt_version"],
        })
    for key, col in (("A_plo_dwa_unweighted", "rank_A_dwa"),
                     ("B_course_dwa_unweighted", "rank_B_dwa"),
                     ("C_course_task_weighted_coverage", "rank_C_task"),
                     ("R4_plo_task_weighted_coverage", "rank_R4_task")):
        vals = [(r["onetsoc_code"], float(r[key])) for r in comp_rows
                if r[key] != ""]
        vals.sort(key=lambda x: -x[1])
        for i, (soc, _) in enumerate(vals, start=1):
            next(r for r in comp_rows
                 if r["onetsoc_code"] == soc)[col] = i
        for r in comp_rows:
            r.setdefault(col, "")
            if r[col] == "" and r[key] == "":
                r[col] = "not_scorable"
    write(os.path.join(OUT6, "round_006_soc_comparison.csv"), comp_rows)

    # ============================================ method comparison
    def stats(rows, n_items, label_key="label"):
        c = {k: 0 for k in CREDIT}
        for r in rows:
            c[r[label_key]] = c.get(r[label_key], 0) + 1
        pos = c["direct"] + c["partial"]
        return len(rows), c, pos, (pos / len(rows) if rows else 0)

    # shared positives across SOCs (same DWA id positive in >1 SOC)
    def shared(jrows):
        by_dwa = defaultdict(set)
        for (soc, d), r in jrows.items():
            if r["label"] in ("direct", "partial"):
                by_dwa[d].add(soc)
        return sum(1 for s in by_dwa.values() if len(s) > 1), len(by_dwa)

    m_rows = []
    specs = [
        ("A", "plo", "PLO -> DWA", JA1, len(inv) // 1, "program PLOs",
         "tier: program learning objectives (4 verified)"),
        ("B", "course", "Course evidence -> DWA", JB1, len(inv),
         "course records", "tier 4 catalog descriptions only"),
        ("C", "course", "Course evidence -> Core Task", JC1, 174,
         "course records", "tier 4 catalog descriptions only"),
        ("R4", "plo", "PLO -> Core Task (baseline)", None, 174,
         "program PLOs", "Round 4 Condition B, read-only"),
    ]
    for cond, ev, name, jrows, n_items, esrc, tier in specs:
        if cond == "R4":
            rows = [r for r in J4 if r["draw"] == "1"]
            n, c, pos, rate = stats(rows, n_items)
            sh_pos, n_dwa = 0, 0
        else:
            rows = list(jrows.values())
            n, c, pos, rate = stats(rows, n_items)
            sh_pos, n_dwa = shared(jrows)
        m_rows.append({
            "run_id": "run_006", "condition": cond,
            "method": name, "evidence_source": esrc,
            "evidence_tier": tier,
            "target": "DWA" if cond in ("A", "B") else "Core Task",
            "n_items_total": n_items, "n_items_judged": n,
            "n_direct": c["direct"], "n_partial": c["partial"],
            "n_none": c["none"], "n_uncertain": c["uncertain"],
            "n_positive": pos, "positive_rate": round(rate, 6),
            "dwas_positive_in_multiple_socs": sh_pos if cond in ("A", "B") else "n/a",
            "distinct_positive_dwAs": n_dwa if cond in ("A", "B") else "n/a",
            "specificity_note": "",
            "evidence_traceability": (
                "every positive cites >=1 verbatim quote, validated "
                "programmatically"),
            "score_combination_rule": "never combined with other conditions",
        })
    write(os.path.join(OUT6, "method_comparison.csv"), m_rows)

    # ============================================ reliability
    rel_rows = []
    for cond, path, idf in (("A", "plo_dwa_judgments", "dwa_element_id"),
                            ("B", "course_dwa_judgments", "dwa_element_id"),
                            ("C", "course_task_judgments", "task_id")):
        d1 = rd(os.path.join(OUT6, f"{path}.csv"))
        p2 = os.path.join(OUT6, f"{path}_draw2.csv")
        if not os.path.exists(p2):
            continue
        d2 = rd(p2)
        m1 = {(r["onetsoc_code"], r[idf]): r for r in d1
              if r["draw"] == "1"}
        m2 = {(r["onetsoc_code"], r[idf]): r for r in d2
              if r["draw"] == "2"}
        common = sorted(set(m1) & set(m2))
        if not common:
            continue
        same = sum(1 for k in common if m1[k]["label"] == m2[k]["label"])
        pos_same = sum(1 for k in common
                       if (float(m1[k]["credit"]) > 0) ==
                       (float(m2[k]["credit"]) > 0))
        rel_rows.append({
            "run_id": "run_006", "condition": cond,
            "target": ("DWA" if cond in ("A", "B") else "Core Task"),
            "socs": "|".join(sorted({k[0] for k in common})),
            "items_compared": len(common),
            "label_agreement": round(same / len(common), 4),
            "label_changes": len(common) - same,
            "positive_negative_agreement": round(pos_same / len(common), 4),
            "draw1_positives_on_compared_items": sum(
                1 for k in common if float(m1[k]["credit"]) > 0),
            "draw2_positives_on_compared_items": sum(
                1 for k in common if float(m2[k]["credit"]) > 0),
            "note": ("draw 2 used byte-identical inputs at temperature 0.3 "
                     "with a local cache salt; independent draws, not cache "
                     "replays"),
        })
    write(os.path.join(OUT6, "reliability_results.csv"), rel_rows)

    # ============================================ manual review worklist
    worklist = _worklist(order, JA1, JB1, JC1, J41, inv_by, link_by,
                         comp_rows, title_by, rank_by, profile, courses)
    write(os.path.join(OUT6, "manual_review_worklist.csv"), worklist)

    # ============================================ api usage + manifest
    rows = []
    if os.path.exists(LEDGER):
        for line in open(LEDGER, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                r["run"] = r.get("run") or "run_001"
                if r["run"] == "run_006":
                    rows.append(r)
    if rows:
        keys = sorted({k for r in rows for k in r})
        write(os.path.join(OUT6, "api_usage.csv"),
              [{k: r.get(k, "") for k in keys} for r in rows])
    all_rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8")
                if l.strip()]
    usage = {
        "run_id": "run_006",
        "calls": len(rows),
        "prompt_tokens": sum(r.get("prompt_tokens") or 0 for r in rows),
        "completion_tokens": sum(r.get("completion_tokens") or 0
                                 for r in rows),
        "reasoning_tokens": sum(r.get("reasoning_tokens") or 0 for r in rows),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in rows), 6),
        "budget_cap_total_usd": cfg["budget"]["max_run_cost_usd"],
        "cumulative_all_runs_usd": round(sum(r.get("cost_usd") or 0
                                             for r in all_rows), 6),
    }
    with open(os.path.join(OUT6, "api_usage_summary.json"), "w",
              encoding="utf-8") as fh:
        json.dump(usage, fh, indent=2)

    inputs = {}
    for rel in ["agents.md", "config.json", "config_run_006.json",
                "pca_program_extraction_csvs/pca_program_requirements.csv",
                "pca_program_extraction_csvs/pca_learning_outcomes.csv",
                "COCI-Program-Export-2026-10-21.csv"]:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            inputs[rel] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
    for rel in [os.path.join(os.path.dirname(ROOT), "PerkinsVDashboard",
                             "data", "COCI-Course-Export-2026-07-24.csv"),
                os.path.join(os.path.dirname(ROOT), "PerkinsVDashboard",
                             "out", "madera", "courses.csv")]:
        if os.path.exists(rel):
            inputs[os.path.relpath(rel, ROOT)] = {
                "sha256": sha256(rel), "bytes": os.path.getsize(rel),
                "note": "external read-only source inside codingspace"}
    manifest = {
        "run_id": "run_006",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "program": {k: profile[k] for k in
                    ["program_key", "program_title", "major_code", "award",
                     "objective_count", "input_quality"]},
        "program_identity": r6["program_identity"],
        "sources": inputs,
        "onet_release": "31.0 (August 2026)",
        "models": cfg["models"],
        "prompt_version": r6["prompt_version"],
        "parameters": r6,
        "conditions": r6["conditions"],
        "blocked_conditions": [],
        "missing_evidence": {
            "course_outlines_of_record": r6["course_evidence"]["cor_status"],
            "course_objectives_tier_1": "unavailable (not published in the "
                                        "official catalog sources used)",
            "assessment_evidence_tier_3": "unavailable",
            "web_access": "unavailable in this session; no web_search/"
                          "web_extract backend was reachable",
            "coci_program_export_provides": "program identity only, no "
                                            "course learning objectives",
        },
        "output_counts": {
            "dwa_inventory_rows": len(inv),
            "task_dwa_link_rows": len(links),
            "plo_dwa_judgments": len(JA),
            "course_dwa_judgments": len(JB),
            "course_task_judgments": len(JC),
            "round4_task_judgments_read_only": len(J4),
            "plo_dwa_alignment_rows": len(align_rows),
            "consistency_rows": len(cons_rows),
            "comparison_rows": len(comp_rows),
            "method_rows": len(m_rows),
            "worklist_rows": len(worklist),
            "reliability_rows": len(rel_rows),
            "course_requirement_rows": len(courses),
            "course_evidence_rows": len(evidence),
        },
        "api_usage": usage,
        "software": {"python": sys.version.split()[0],
                     "platform": platform.platform()},
        "round3": "not_available (no Round 3 outputs in this project)",
        "crosswalk": "crosswalk_pending",
        "composite_score": "not_computed",
    }
    with open(os.path.join(OUT6, "run_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)

    # ---------------------------------------------------------------- print
    print(f"\n{'SOC':<12}{'R4 task':>9}{'A dwa':>8}{'B dwa':>8}"
          f"{'C task':>8}{'pos A/B/C':>10}")
    for r in comp_rows:
        print(f"{r['onetsoc_code']:<12}"
              f"{pc(r['R4_plo_task_weighted_coverage']):>9}"
              f"{pc(r['A_plo_dwa_unweighted']):>8}"
              f"{pc(r['B_course_dwa_unweighted']):>8}"
              f"{pc(r['C_course_task_weighted_coverage']):>8}"
              f"{r['A_n_positive_dwas']:>4}/"
              f"{r['B_n_positive_dwas']}/"
              f"{r['C_n_positive_tasks']}")
    print("\nmethod comparison (positives / items):")
    for m in m_rows:
        print(f"  {m['condition']:<3} {m['method']:<28} "
              f"{m['n_positive']:>3}/{m['n_items_judged']:<3} "
              f"({100*m['positive_rate']:.1f}%) "
              f"direct={m['n_direct']} partial={m['n_partial']} "
              f"uncertain={m['n_uncertain']}")
    print(f"\nconsistency rows: {len(cons_rows)} "
          f"({sum(1 for r in cons_rows if r['row_type']=='dwa_positive')} "
          "dwa-positive diagnostics)")
    for k in ("task_confirmed", "task_partially_supported", "dwa_only",
              "topical_only", "insufficient_evidence"):
        print(f"  {k:<26} "
              f"{sum(1 for r in cons_rows if r['consistency_class']==k)}")
    print(f"reliability rows: {len(rel_rows)} | worklist rows: "
          f"{len(worklist)}")
    print(f"api: {usage['calls']} calls, ${usage['cost_usd']:.5f} this run; "
          f"cumulative ${usage['cumulative_all_runs_usd']:.5f} of "
          f"${usage['budget_cap_total_usd']:.2f}")
    return 0


def _ttext(r):
    """task text column name differs between Round 4 and Round 6 files."""
    return r.get("task_text") or r.get("item_text") or ""


def _worklist(order, JA1, JB1, JC1, J41, inv_by, link_by, comp_rows,
              title_by, rank_by, profile, courses):
    """Stratified >=80 human-review rows; every human_* field blank."""
    cands = defaultdict(list)

    def base(soc, **kw):
        row = {
            "row_type": "", "onetsoc_code": soc,
            "occupation_title": title_by[soc],
            "retrieval_rank": rank_by[soc],
            "condition": "", "evidence_source": "",
            "dwa_element_id": "", "dwa_text": "",
            "task_id": "", "task_text": "", "task_importance": "",
            "label": "", "credit": "",
            "course_code": "", "course_control_number": "",
            "course_role": "", "evidence_quote": "",
            "linked_core_task_ids": "", "consistency_class": "",
            "round4_label": "", "round4_task_coverage_weighted": "",
            "explanation": "",
        }
        row.update(kw)
        return row

    # 1-3: direct / partial / unsupported DWA judgments (A and B)
    for cond, J in (("A", JA1), ("B", JB1)):
        for (soc, d), r in J.items():
            if r["label"] == "direct":
                cands["direct_dwa_match"].append(base(
                    soc, row_type="dwa_judgment", condition=cond,
                    evidence_source=r["evidence_source"],
                    dwa_element_id=d, dwa_text=r["dwa_text"],
                    label=r["label"], credit=r["credit"],
                    course_code=r.get("course_code", ""),
                    course_control_number=r.get("course_control_number", ""),
                    course_role=r.get("required_elective_status", ""),
                    evidence_quote=r["evidence_quote"],
                    linked_core_task_ids=r["linked_core_task_ids"],
                    explanation=r["explanation"]))
            elif r["label"] == "partial":
                cands["partial_dwa_match"].append(base(
                    soc, row_type="dwa_judgment", condition=cond,
                    evidence_source=r["evidence_source"],
                    dwa_element_id=d, dwa_text=r["dwa_text"],
                    label=r["label"], credit=r["credit"],
                    course_code=r.get("course_code", ""),
                    course_control_number=r.get("course_control_number", ""),
                    course_role=r.get("required_elective_status", ""),
                    evidence_quote=r["evidence_quote"],
                    linked_core_task_ids=r["linked_core_task_ids"],
                    explanation=r["explanation"]))
            elif r["label"] == "uncertain":
                cands["uncertain_dwa_judgment"].append(base(
                    soc, row_type="dwa_judgment", condition=cond,
                    evidence_source=r["evidence_source"],
                    dwa_element_id=d, dwa_text=r["dwa_text"],
                    label=r["label"], credit=r["credit"],
                    explanation=r["explanation"]))

    # 4-5: DWA-positive / Task-negative and the reverse
    for (soc, d), r in JA1.items():
        if r["label"] not in ("direct", "partial"):
            continue
        for cond2, Jt, wcond in (("R4", J41, "A"), ("C", JC1, "B")):
            for l in link_by[soc].get(d, []):
                t = l["task_id"]
                tj = (J41 if cond2 == "R4" else JC1).get((soc, t))
                if tj and float(tj["credit"]) == 0:
                    cands["dwa_positive_task_negative"].append(base(
                        soc, row_type="dwa_vs_task", condition="A vs "
                        + cond2, evidence_source="plo" if cond2 == "R4"
                        else "course",
                        dwa_element_id=d, dwa_text=r["dwa_text"],
                        task_id=t, task_text=l["task_text"],
                        task_importance=l["task_importance"],
                        label=r["label"], credit=r["credit"],
                        evidence_quote=r["evidence_quote"],
                        round4_label=(J41.get((soc, t)) or {}).get("label", ""),
                        round4_task_coverage_weighted=next(
                            x["R4_plo_task_weighted_coverage"]
                            for x in comp_rows
                            if x["onetsoc_code"] == soc),
                        linked_core_task_ids=r["linked_core_task_ids"],
                        explanation=tj["explanation"]))
    for cond5, Jt5, Jdwa5, ev5 in (("R4", J41, JA1, "plo"),
                                   ("C", JC1, JB1, "course")):
        for (soc, t), r in Jt5.items():
            if cond5 == "R4" and r["draw"] != "1":
                continue
            if float(r["credit"]) <= 0:
                continue
            dw_of_t = sorted(d for d, lks in link_by[soc].items()
                             for l in lks if l["task_id"] == t)
            labels = [Jdwa5.get((soc, d), {}).get("label", "NA")
                      for d in dw_of_t]
            if dw_of_t and not any(x in ("direct", "partial")
                                   for x in labels):
                cands["task_positive_dwa_negative"].append(base(
                    soc, row_type="task_vs_dwa",
                    condition=cond5, evidence_source=ev5,
                    dwa_element_id="|".join(dw_of_t),
                    dwa_text=" || ".join(
                        inv_by[soc].get(d, {}).get("dwa_text", "")
                        for d in dw_of_t),
                    task_id=t, task_text=_ttext(r),
                    task_importance=r.get("item_importance")
                    or r.get("task_importance", ""),
                    label=r["label"], credit=r["credit"],
                    evidence_quote=r.get("evidence_quote", ""),
                    round4_label=(J41.get((soc, t)) or {}).get("label", ""),
                    explanation=r.get("explanation", "")))

    # 6: course evidence that changes a previous classification
    for (soc, t), rc in JC1.items():
        r4 = J41.get((soc, t))
        if not r4:
            continue
        p4 = float(r4["credit"]) > 0
        pc_ = float(rc["credit"]) > 0
        if p4 != pc_:
            cands["course_evidence_changes_classification"].append(base(
                soc, row_type="condition_change",
                condition="R4 vs C", evidence_source="plo vs course",
                task_id=t, task_text=_ttext(rc),
                task_importance=rc["item_importance"],
                label=f"R4={r4['label']}|C={rc['label']}",
                credit=rc["credit"],
                course_code=rc["course_code"],
                course_control_number=rc["course_control_number"],
                course_role=rc["required_elective_status"],
                evidence_quote=rc["evidence_quote"],
                round4_label=r4["label"],
                explanation=rc["explanation"]))

    # 7: activities shared across multiple SOCs
    by_dwa = defaultdict(set)
    for src, J in (("A", JA1), ("B", JB1)):
        for (soc, d), r in J.items():
            if r["label"] in ("direct", "partial"):
                by_dwa[(src, d)].add(soc)
    for (src, d), socs in by_dwa.items():
        if len(socs) < 2:
            continue
        J = JA1 if src == "A" else JB1
        for soc in sorted(socs):
            r = J[(soc, d)]
            cands["activity_shared_across_socs"].append(base(
                soc, row_type="cross_soc_shared", condition=src,
                evidence_source=r["evidence_source"],
                dwa_element_id=d, dwa_text=r["dwa_text"],
                label=r["label"], credit=r["credit"],
                course_code=r.get("course_code", ""),
                evidence_quote=r["evidence_quote"],
                linked_core_task_ids=r["linked_core_task_ids"],
                explanation=f"same DWA positive in {len(socs)} SOCs: "
                            + "|".join(sorted(socs)) + " -- "
                            + r["explanation"]))

    # 8: required vs elective course evidence
    for (soc, t), r in JC1.items():
        if float(r["credit"]) <= 0:
            continue
        cands["required_course_evidence" if r["required_elective_status"] ==
              "required_all_pathways"
              else "conditional_course_evidence"].append(base(
            soc, row_type="course_pathway", condition="C",
            evidence_source="course", task_id=t,
            task_text=_ttext(r), task_importance=r["item_importance"],
            label=r["label"], credit=r["credit"],
            course_code=r["course_code"],
            course_control_number=r["course_control_number"],
            course_role=r["required_elective_status"],
            evidence_quote=r["evidence_quote"],
            explanation=r["explanation"]))

    # 9: high-importance occupational tasks (top third by IM)
    im = sorted((float(r["item_importance"]) for r in JC1.values()
                 if r["item_importance"]), reverse=True)
    thr = im[len(im) // 3] if im else 99
    for (soc, t), r in list(JC1.items()) + [(k, v) for k, v in J41.items()
                                            if v["draw"] == "1"]:
        imp = float(r.get("item_importance") or r.get("task_importance") or 0)
        if imp < thr:
            continue
        if float(r["credit"]) <= 0:
            continue
        cands["high_importance_positive_task"].append(base(
            soc, row_type="high_importance",
            condition=("C" if r in JC1.values() else "R4"),
            evidence_source=("course" if r in JC1.values() else "plo"),
            task_id=t, task_text=_ttext(r),
            task_importance=r.get("item_importance")
            or r.get("task_importance", ""),
            label=r["label"], credit=r["credit"],
            course_code=r.get("course_code", ""),
            evidence_quote=r.get("evidence_quote", ""),
            round4_label=(J41.get((soc, t)) or {}).get("label", ""),
            explanation=r["explanation"]))

    # 10: previously questionable Round 4 partial matches (conceptual wording)
    concept = ("understand", "articulate", "summarize", "demonstrate")
    for (soc, t), r in J41.items():
        if r["label"] != "partial":
            continue
        q = (r["evidence_quote"] or "").lower()
        if any(c in q for c in concept):
            cands["round4_questionable_partial"].append(base(
                soc, row_type="round4_partial", condition="R4",
                evidence_source="plo", task_id=t,
                task_text=r["task_text"],
                task_importance=r["task_importance"],
                label=r["label"], credit=r["credit"],
                evidence_quote=r["evidence_quote"],
                round4_label=r["label"],
                explanation=r["explanation"]))

    # 11: unsupported DWAs (sampled)
    for cond, J in (("A", JA1), ("B", JB1)):
        for (soc, d), r in J.items():
            if r["label"] == "none":
                cands["unsupported_dwa"].append(base(
                    soc, row_type="dwa_judgment", condition=cond,
                    evidence_source=r["evidence_source"],
                    dwa_element_id=d, dwa_text=r["dwa_text"],
                    label=r["label"], credit=r["credit"],
                    linked_core_task_ids=r["linked_core_task_ids"],
                    explanation=r["explanation"]))

    caps = {"direct_dwa_match": 20, "partial_dwa_match": 25,
            "uncertain_dwa_judgment": 10,
            "dwa_positive_task_negative": 20,
            "task_positive_dwa_negative": 20,
            "course_evidence_changes_classification": 30,
            "activity_shared_across_socs": 20,
            "required_course_evidence": 20,
            "conditional_course_evidence": 20,
            "high_importance_positive_task": 20,
            "round4_questionable_partial": 20,
            "unsupported_dwa": 15}
    picked, seen = [], set()
    for reason in caps:
        rows = sorted(cands.get(reason, []),
                      key=lambda r: (-float(r["task_importance"] or 0),
                                     r["onetsoc_code"]))
        n = 0
        for r in rows:
            key = (reason, r["onetsoc_code"], r["dwa_element_id"],
                   r["task_id"], r["course_code"])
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
        rows = [r for k in cands for r in cands[k]
                if r["onetsoc_code"] == soc]
        for r in rows[:4]:
            rr = dict(r)
            rr["priority_reason"] = "occupation_representation"
            picked.append(rr)
    if len(picked) < 80:
        pool = [r for k in cands for r in cands[k]]
        for r in pool:
            if len(picked) >= 80:
                break
            key = ("topup", r["onetsoc_code"], r["dwa_element_id"],
                   r["task_id"], r["course_code"])
            if key in seen:
                continue
            seen.add(key)
            rr = dict(r)
            rr["priority_reason"] = "topup_balanced_sample"
            picked.append(rr)
    base_fields = [k for k in picked[0].keys()
                   if k not in ("review_id", "priority_reason")]
    fields = ["review_id", "priority_reason"] + base_fields + [
        "human_reviewer", "human_label", "human_notes", "reviewed_date"]
    out = []
    for i, r in enumerate(sorted(picked, key=lambda x: (
            x["onetsoc_code"], x["priority_reason"],
            -float(x["task_importance"] or 0))), start=1):
        row = {"review_id": f"MR6-{i:03d}"}
        row.update(r)
        row["human_reviewer"] = ""
        row["human_label"] = ""
        row["human_notes"] = ""
        row["reviewed_date"] = ""
        out.append({k: row.get(k, "") for k in fields})
    return out


def tid_key(r, field):
    return r.get(field, "")


if __name__ == "__main__":
    raise SystemExit(main())
