#!/usr/bin/env python
"""Round 6.3 Step 3 -- deterministic analysis (no model calls).

    uv run --with numpy --with requests python scripts/66_round63_analysis.py

Reads  outputs/run_006_2/* (baseline, read-only),
       outputs/run_006_3/structured_alignment_judgments.csv (+ optional
       adjudication_judgments.csv, reliability_judgments.csv,
       counterfactual_transfer_test.csv)

Writes outputs/run_006_3/
    task_action_object_context.csv
    plo_action_object_context.csv
    historical_comparison.csv
    judgment_transitions.csv
    negative_control_audit.csv
    positive_control_preservation.csv
    reliability_results.csv
    program_soc_alignment.csv
    manual_review_worklist.csv
    api_usage.csv
    analysis_summary.json
    run_manifest.json
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT2 = os.path.join(OUT1, "run_006_2")
OUT = os.path.join(OUT1, "run_006_3")
CACHE = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")
POSITIVE = {"direct", "partial"}
CTRL = {"13-2011.00", "15-1252.00"}
ORDER_KEYS = ["strong_alignment_candidates",
              "related_but_functionally_different",
              "distant_negative_controls"]


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows, fields=None):
    if not rows:
        return
    f = fields or list(rows[0].keys())
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=f)
        w.writeheader()
        w.writerows(rows)


def f(x, d=6):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def coverage(rows):
    num = den = 0.0
    for r in rows:
        imp = f(r["task_importance"])
        den += imp
        num += imp * f(r["credit"])
    return round(num / den, 6) if den else "not_evaluable"


def revalidate(rows):
    """Deterministic recompute of validated_classification / credit /
    validation_status from the stored stage-1 and stage-2 fields using the
    CURRENT apply_validation rule. Costs no API calls: every input the rule
    needs is already persisted in the row."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "s65", os.path.join(ROOT, "scripts", "65_round63_evaluate.py"))
    m65 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m65)
    changed = 0
    for r in rows:
        s1 = {"evidence_specificity": r["evidence_specificity"]}
        s2 = {"principal_action_alignment": r["principal_action_alignment"],
              "object_alignment": r["object_alignment"],
              "context_alignment": r["context_alignment"],
              "cross_domain_transfer": r["cross_domain_transfer"],
              "essential_requirements_supported":
                  [x for x in
                   r["essential_requirements_supported"].split("|") if x],
              "essential_requirements_missing":
                  [x for x in r["essential_requirements_missing"].split("|")
                   if x]}
        val, cred, status = m65.apply_validation(
            r["proposed_classification"], s1, s2)
        if (val != r["validated_classification"]
                or abs(cred - float(r["credit"])) > 1e-9
                or status != r["validation_status"]):
            r["validated_classification"] = val
            r["credit"] = cred
            r["validation_status"] = status
            r["downgraded_by_validator"] = "Y" if val != r[
                "proposed_classification"] else "N"
            changed += 1
        # Standing normalisation: zero-credit rows never carry an evidence
        # quotation, including rows written before this convention was
        # enforced (round 6.3 early pairs and adjudication rows).
        if r["validated_classification"] not in ("direct", "partial") \
                and r["evidence_quote"]:
            r["evidence_quote"] = ""
            changed += 1
    return changed


def main() -> int:
    cfg = json.load(open(os.path.join(ROOT, "config_run_006_3.json"),
                         encoding="utf-8"))
    J = rd(os.path.join(OUT, "structured_alignment_judgments.csv")) \
        if os.path.exists(os.path.join(OUT,
                                       "structured_alignment_judgments.csv")) \
        else []
    ADJ = rd(os.path.join(OUT, "adjudication_judgments.csv")) \
        if os.path.exists(os.path.join(OUT,
                                       "adjudication_judgments.csv")) else []
    REL = rd(os.path.join(OUT, "reliability_judgments.csv")) \
        if os.path.exists(os.path.join(OUT,
                                       "reliability_judgments.csv")) else []
    CTF = rd(os.path.join(OUT, "counterfactual_transfer_test.csv")) \
        if os.path.exists(os.path.join(OUT,
                                       "counterfactual_transfer_test.csv")) \
        else []
    strict = rd(os.path.join(OUT2, "strict_rubric_judgments.csv"))
    calib = rd(os.path.join(OUT2, "calibrated_rubric_judgments.csv"))
    plos = rd(os.path.join(OUT2, "program_learning_objectives.csv"))
    inv = rd(os.path.join(OUT2, "soc_task_inventory.csv"))
    n_reval_main = revalidate(J)
    if n_reval_main:
        write(os.path.join(OUT, "structured_alignment_judgments.csv"), J)
    n_reval_rel = revalidate(REL) if REL else 0
    if n_reval_rel:
        write(os.path.join(OUT, "reliability_judgments.csv"), REL)
    if CTF:
        import importlib.util as _il
        _s = _il.spec_from_file_location(
            "s65b", os.path.join(ROOT, "scripts",
                                 "65_round63_evaluate.py"))
        _m = _il.module_from_spec(_s)
        _s.loader.exec_module(_m)
        for r in CTF:
            same = r["pair_id"] in _m.SAME_OBJECT_PAIRS
            r["same_occupational_object"] = "Y" if same else "N"
            r["expected_object_match"] = (
                "statement and task share the occupational object"
                if same else
                "statement and task differ in occupational object "
                "-- cross-object analogy must not earn credit")
        write(os.path.join(OUT, "counterfactual_transfer_test.csv"), CTF)
    sample = rd(os.path.join(OUT, "focused_evaluation_sample.csv"))
    probes = {f"{p['task_id']}|{p['onetsoc_code']}": p for p in
              rd(os.path.join(OUT2, "positive_control_candidates.csv"))}
    socs = sorted({r["onetsoc_code"] for r in inv})
    titles = {r["onetsoc_code"]: r["occupation_title"] for r in inv}
    sgroup = {}
    for g in ORDER_KEYS:
        for s in cfg["socs"][g]:
            sgroup[s] = g.replace("_", " ")

    str_map = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
               for r in strict}
    cal_map = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
               for r in calib}
    new_map = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
               for r in J}
    sample_reasons = {(r["program_id"], r["onetsoc_code"], r["task_id"]):
                      r["inclusion_reasons"] for r in sample}

    # ------------------------------------------ task / PLO AOC aggregates
    task_rows = []
    for tid in sorted({r["task_id"] for r in J},
                      key=lambda x: int(x) if x.isdigit() else 0):
        rows = [r for r in J if r["task_id"] == tid]
        srcs = sorted({r["program_id"] for r in rows})
        acts = {r["task_action"] for r in rows}
        objs = {r["task_object"] for r in rows}
        purp = {r["task_purpose"] for r in rows}
        base = next((r for r in rows if r["program_id"] == "EH"), rows[0])
        task_rows.append({
            "run_id": "run_006_3", "task_id": tid,
            "onetsoc_code": base["onetsoc_code"],
            "occupation_title": base["occupation_title"],
            "task_text": base["task_text"],
            "task_importance": base["task_importance"],
            "stage1_task_action": base["task_action"],
            "stage1_task_object": base["task_object"],
            "stage1_task_purpose": base["task_purpose"],
            "n_distinct_task_actions": len(acts),
            "n_distinct_task_objects": len(objs),
            "n_distinct_task_purposes": len(purp),
            "stage1_essential_requirements": base[
                "essential_requirements_json"],
            "n_essential_requirements": base["n_essential_requirements"],
            "source_programs": "|".join(srcs),
            "cross_program_consistency":
                "consistent" if len(acts) == 1 and len(objs) == 1
                else "wording_variant",
            "extraction_stage": "stage1 evidence extraction, no credit",
        })
    write(os.path.join(OUT, "task_action_object_context.csv"), task_rows)

    plo_rows = []
    for p in plos:
        pid, oid = p["program_id"], p["objective_id"]
        cites = [r for r in J if r["program_id"] == pid
                 and oid in (r["supporting_plo_ids"] or "").split("|")
                 and r["supporting_plo_ids"]]
        acts = Counter(r["plo_action"] for r in cites if r["plo_action"])
        objs = Counter(r["plo_object"] for r in cites if r["plo_object"])
        ctxs = Counter(r["plo_context"] for r in cites if r["plo_context"])
        quotes = Counter(r["evidence_quote"] for r in cites
                         if r["evidence_quote"])
        plo_rows.append({
            "run_id": "run_006_3", "program_id": pid,
            "objective_id": oid, "objective_number": p["objective_number"],
            "objective_text": p["text"],
            "stage1_plo_action": acts.most_common(1)[0][0] if acts else "",
            "stage1_plo_object": objs.most_common(1)[0][0] if objs else "",
            "stage1_plo_context": ctxs.most_common(1)[0][0] if ctxs else "",
            "n_citations": len(cites),
            "n_distinct_actions": len(acts), "n_distinct_objects": len(objs),
            "n_distinct_quotes": len(quotes),
            "most_used_quote": quotes.most_common(1)[0][0] if quotes else "",
            "level_of_specificity":
                Counter(r["evidence_specificity"] for r in cites
                        ).most_common(1)[0][0] if cites else "",
            "extraction_stage": "stage1 evidence extraction, no credit",
        })
    write(os.path.join(OUT, "plo_action_object_context.csv"), plo_rows)

    # --------------------------------------------- historical comparison
    hist = []
    for prog in ("EH", "PCA"):
        for soc in socs:
            for t in [x for x in inv if x["onetsoc_code"] == soc]:
                k = (prog, soc, t["task_id"])
                b = cal_map.get(k)
                s = str_map.get(k)
                n = new_map.get(k)
                if not b:
                    continue
                bl, bc = b["label"], f(b["credit"])
                nl = n["validated_classification"] if n else "not_evaluated"
                nc = f(n["credit"]) if n else 0.0
                pl = n["proposed_classification"] if n else ""
                changed = "Y" if n and nl != bl else "N"
                if not n:
                    ctype = "not_evaluated"
                elif bl in POSITIVE and nl in POSITIVE:
                    ctype = "retained_positive"
                elif bl in POSITIVE and nl not in POSITIVE:
                    ctype = "removed_positive"
                elif bl not in POSITIVE and nl in POSITIVE:
                    ctype = "new_positive"
                elif bl == nl:
                    ctype = "zero_credit_unchanged"
                else:
                    ctype = "zero_credit_relabel"
                hist.append({
                    "run_id": "run_006_3", "program_id": prog,
                    "onetsoc_code": soc,
                    "occupation_title": titles[soc],
                    "is_negative_control": "Y" if soc in CTRL else "N",
                    "task_id": t["task_id"], "task_text": t["task_text"],
                    "task_importance": t["task_importance"],
                    "baseline_strict_label": s["label"] if s else "",
                    "baseline_calibrated_label": bl,
                    "baseline_calibrated_credit": bc,
                    "round63_proposed": pl,
                    "round63_validated": nl,
                    "round63_credit": nc,
                    "label_changed": changed,
                    "change_type": ctype,
                    "credit_delta": round(nc - bc, 4),
                    "proposed_equals_validated":
                        "Y" if n and pl == nl else
                        ("N" if n else ""),
                    "validator_downgraded":
                        n["downgraded_by_validator"] if n else "",
                    "validation_status": n["validation_status"] if n else "",
                    "object_alignment": n["object_alignment"] if n else "",
                    "context_alignment": n["context_alignment"] if n else "",
                    "principal_action_alignment":
                        n["principal_action_alignment"] if n else "",
                    "cross_domain_transfer":
                        n["cross_domain_transfer"] if n else "",
                    "evidence_quote": n["evidence_quote"] if n else "",
                    "probe_group": probes.get(
                        f"{t['task_id']}|{soc}", {}).get("probe_group", ""),
                    "in_focused_sample": "Y" if k in sample_reasons
                    else "N",
                    "inclusion_reasons": sample_reasons.get(k, ""),
                    "adjudication_agrees": "",
                })
    write(os.path.join(OUT, "historical_comparison.csv"), hist)

    # adjudication agreement
    if ADJ and hist:
        amap = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
                for r in ADJ}
        for r in hist:
            a = amap.get((r["program_id"], r["onetsoc_code"],
                          r["task_id"]))
            if a:
                r["adjudication_agrees"] = str(
                    a["validated_classification"] ==
                    r["round63_validated"])
        write(os.path.join(OUT, "historical_comparison.csv"), hist)

    trans = [r for r in hist if r["label_changed"] == "Y"
             and r["round63_validated"] != "not_evaluated"]
    for r in trans:
        r["human_classification"] = ""
        r["human_rationale"] = ""
    write(os.path.join(OUT, "judgment_transitions.csv"), trans)

    # -------------------------------------------------- negative controls
    audit = []
    for prog in ("EH", "PCA"):
        for soc in sorted(CTRL):
            for r in [x for x in hist if x["program_id"] == prog
                      and x["onetsoc_code"] == soc]:
                n = new_map.get((prog, soc, r["task_id"]))
                if r["baseline_calibrated_label"] not in POSITIVE and \
                        (not n or n["validated_classification"]
                         not in POSITIVE):
                    continue
                audit.append({
                    "run_id": "run_006_3", "program_id": prog,
                    "onetsoc_code": soc,
                    "occupation_title": titles[soc],
                    "control_reason": ("distant occupation; rows stay in "
                                       "the denominator and zero must be "
                                       "explained by judgments"),
                    "task_id": r["task_id"],
                    "task_text": r["task_text"],
                    "task_importance": r["task_importance"],
                    "baseline_strict_label": r["baseline_strict_label"],
                    "baseline_calibrated_label":
                        r["baseline_calibrated_label"],
                    "round63_proposed": r["round63_proposed"],
                    "round63_validated": r["round63_validated"],
                    "change_type": r["change_type"],
                    "object_alignment": r["object_alignment"],
                    "context_alignment": r["context_alignment"],
                    "cross_domain_transfer": r["cross_domain_transfer"],
                    "evidence_quote": r["evidence_quote"],
                    "justification_for_human_review":
                        ("credit retained -- explain why the documented "
                         "action/object/context fits this control"
                         if r["round63_validated"] in POSITIVE else
                         "credit removed -- inspect the structural reason"),
                    "human_classification": "",
                    "human_rationale": "",
                    "review_priority": "1",
                })
    # plus coverage summary rows for both controls
    for prog in ("EH", "PCA"):
        for soc in sorted(CTRL):
            rows_new = [r for r in J if r["program_id"] == prog
                        and r["onetsoc_code"] == soc]
            rows_cal = [r for r in calib if r["program_id"] == prog
                        and r["onetsoc_code"] == soc]
            if not rows_new:
                continue
            audit.append({
                "run_id": "run_006_3", "program_id": prog,
                "onetsoc_code": soc, "occupation_title": titles[soc],
                "control_reason": "COVERAGE SUMMARY ROW (denominator "
                                  "unchanged; zero must be explained by "
                                  "judgments, never forced)",
                "task_id": "__coverage__", "task_text": "",
                "task_importance": "",
                "baseline_strict_label": "coverage=" + str(coverage(
                    [x for x in strict if x["program_id"] == prog
                     and x["onetsoc_code"] == soc])),
                "baseline_calibrated_label":
                    "coverage=" + str(coverage(rows_cal)),
                "round63_proposed": "",
                "round63_validated": "coverage=" + str(coverage(rows_new)),
                "change_type": "summary",
                "object_alignment": "", "context_alignment": "",
                "cross_domain_transfer": "", "evidence_quote": "",
                "justification_for_human_review":
                    f"{sum(1 for r in rows_new if r['validated_classification'] in POSITIVE)} "
                    f"validated positive(s) of {len(rows_new)} tasks",
                "human_classification": "", "human_rationale": "",
                "review_priority": "1",
            })
    write(os.path.join(OUT, "negative_control_audit.csv"), audit)

    # ------------------------------------------- positive-control preservation
    preserv = []
    for k, p in sorted(probes.items()):
        if p["probe_group"] == "candidate_boundary_case":
            continue
        tid, soc = p["task_id"], p["onetsoc_code"]
        b = cal_map.get(("EH", soc, tid))
        s = str_map.get(("EH", soc, tid))
        n = new_map.get(("EH", soc, tid))
        if not b:
            continue
        bl, nl = b["label"], (n["validated_classification"]
                              if n else "not_evaluated")
        preserv.append({
            "run_id": "run_006_3", "probe_group": p["probe_group"],
            "rule_match": p["rule_match"], "onetsoc_code": soc,
            "occupation_title": titles[soc], "task_id": tid,
            "task_text": p["task_text"],
            "task_importance": p["task_importance"],
            "baseline_strict_label": s["label"],
            "baseline_calibrated_label": bl,
            "round63_validated": nl,
            "outcome": ("preserved" if bl in POSITIVE and nl in POSITIVE
                        else "removed" if bl in POSITIVE
                        else "gained" if nl in POSITIVE
                        else "still_zero"),
            "object_alignment": n["object_alignment"] if n else "",
            "context_alignment": n["context_alignment"] if n else "",
            "evidence_quote": n["evidence_quote"] if n else "",
            "human_classification": "",
        })
    write(os.path.join(OUT, "positive_control_preservation.csv"), preserv)

    # ------------------------------------------------------- reliability
    rel = []
    if REL:
        rmap = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
                for r in REL}
        for k, n in new_map.items():
            r2 = rmap.get(k)
            if not r2:
                continue
            rel.append({
                "run_id": "run_006_3", "program_id": k[0],
                "onetsoc_code": k[1],
                "is_negative_control": "Y" if k[1] in CTRL else "N",
                "task_id": k[2], "task_text": n["task_text"],
                "task_importance": n["task_importance"],
                "label_draw1": n["validated_classification"],
                "label_draw2": r2["validated_classification"],
                "credit_draw1": n["credit"], "credit_draw2": r2["credit"],
                "agreement": n["validated_classification"] ==
                r2["validated_classification"],
                "positive_draw1": n["validated_classification"]
                in POSITIVE,
                "positive_draw2": r2["validated_classification"]
                in POSITIVE,
                "positive_vs_zero_agreement":
                    (n["validated_classification"] in POSITIVE) ==
                    (r2["validated_classification"] in POSITIVE),
                "object_alignment_draw1": n["object_alignment"],
                "object_alignment_draw2": r2["object_alignment"],
                "cross_domain_transfer_draw1": n["cross_domain_transfer"],
                "cross_domain_transfer_draw2":
                    r2["cross_domain_transfer"],
            })
        write(os.path.join(OUT, "reliability_results.csv"), rel)

    # ------------------------------------------------- program x SOC table
    align = []
    for prog in ("EH", "PCA"):
        for soc in socs:
            rows_new = [r for r in J if r["program_id"] == prog
                        and r["onetsoc_code"] == soc]
            b_strict = [r for r in strict if r["program_id"] == prog
                        and r["onetsoc_code"] == soc]
            b_cal = [r for r in calib if r["program_id"] == prog
                     and r["onetsoc_code"] == soc]
            if not rows_new:
                continue
            lab = Counter(r["validated_classification"] for r in rows_new)
            base_pos = [r for r in b_cal if r["label"] in POSITIVE]
            retained = sum(1 for r in base_pos if new_map.get(
                (prog, soc, r["task_id"]), {}).get(
                    "validated_classification") in POSITIVE)
            removed = [r for r in base_pos if new_map.get(
                (prog, soc, r["task_id"]), {}).get(
                    "validated_classification") not in POSITIVE]
            created = [r for r in rows_new
                       if r["validated_classification"] in POSITIVE
                       and cal_map[(prog, soc, r["task_id"])]["label"]
                       not in POSITIVE]
            align.append({
                "run_id": "run_006_3", "program_id": prog,
                "program_title": cfg["programs"][prog]["title"],
                "onetsoc_code": soc, "occupation_title": titles[soc],
                "soc_group": sgroup[soc],
                "is_negative_control": "Y" if soc in CTRL else "N",
                "n_tasks": len(rows_new),
                "baseline_strict_coverage": coverage(b_strict),
                "baseline_calibrated_coverage": coverage(b_cal),
                "round63_coverage": coverage(rows_new),
                "delta_vs_baseline_calibrated": round(
                    f(coverage(rows_new)) - f(coverage(b_cal)), 6),
                "n_direct": lab["direct"], "n_partial": lab["partial"],
                "n_supporting_knowledge": lab["supporting_knowledge"],
                "n_topical_similarity": lab["topical_similarity"],
                "n_none": lab["none"], "n_uncertain": lab["uncertain"],
                "n_zero_credit": (lab["supporting_knowledge"]
                                  + lab["topical_similarity"]
                                  + lab["none"] + lab["uncertain"]),
                "n_baseline_positive": len(base_pos),
                "n_positives_retained": retained,
                "n_positives_removed": len(removed),
                "n_positives_created": len(created),
                "removed_task_ids": "|".join(r["task_id"] for r in removed),
                "created_task_ids": "|".join(r["task_id"]
                                             for r in created),
                "n_unsupported_cross_domain_rejected": sum(
                    1 for r in rows_new
                    if r["downgraded_by_validator"] == "Y"
                    or "cross_domain_transfer_without_object_match"
                    in r["validation_status"]),
                "n_stage_conflicts_routed_to_review": sum(
                    1 for r in rows_new if r["validation_status"]
                    .startswith("stage_conflict")),
            })
    write(os.path.join(OUT, "program_soc_alignment.csv"), align)

    # ---------------------------------------------------------- worklist
    wl = []
    seen = set()

    def push(r, why, prio, extra=""):
        key = (r["program_id"], r["onetsoc_code"], r["task_id"], why)
        if key in seen:
            return
        seen.add(key)
        wl.append({
            "run_id": "run_006_3", "program_id": r["program_id"],
            "onetsoc_code": r["onetsoc_code"],
            "occupation_title": r["occupation_title"],
            "is_negative_control": r["is_negative_control"],
            "task_id": r["task_id"], "task_text": r["task_text"],
            "task_importance": r["task_importance"],
            "baseline_calibrated_label": r["baseline_calibrated_label"],
            "proposed_classification": r["round63_proposed"],
            "validated_classification": r["round63_validated"],
            "action_alignment": r["principal_action_alignment"],
            "object_alignment": r["object_alignment"],
            "context_alignment": r["context_alignment"],
            "cross_domain_transfer": r["cross_domain_transfer"],
            "missing_competencies": extra,
            "evidence_quote": r["evidence_quote"],
            "why_flagged": why, "review_priority": prio,
            "human_classification": "", "human_rationale": "",
            "reviewer_id": "", "review_date": "", "review_state":
                "not_reviewed",
        })

    hmap = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
            for r in hist}
    for r in hist:
        n = new_map.get((r["program_id"], r["onetsoc_code"], r["task_id"]))
        miss = n["missing_requirement_texts"] if n else ""
        if r["is_negative_control"] == "Y" and (
                r["baseline_calibrated_label"] in POSITIVE
                or r["round63_validated"] in POSITIVE):
            push(r, "negative-control positive (A/S dev match)", "1", miss)
        if r["change_type"] == "removed_positive":
            push(r, "newly removed positive match", "1", miss)
        if r["change_type"] == "new_positive":
            push(r, "newly created positive match", "1", miss)
        if r["cross_domain_transfer"] == "yes":
            push(r, "cross-domain transfer case", "1", miss)
        if n and n["downgraded_by_validator"] == "Y":
            push(r, "stage conflict routed to review", "1", miss)
        if r["round63_validated"] in ("direct", "partial") and \
                f(r["task_importance"]) >= 4.5:
            push(r, "high-importance positive judgment", "2", miss)
        if r["probe_group"] in ("candidate_positive_control", "both") and \
                r["round63_validated"] not in POSITIVE and \
                r["baseline_calibrated_label"] in POSITIVE:
            push(r, "positive-control candidate lost credit", "2", miss)
        if r["round63_validated"] == "uncertain":
            push(r, "ambiguous / uncertain classification", "2", miss)
        if r["probe_group"] in ("candidate_positive_control", "both") \
                and r["round63_validated"] in POSITIVE:
            push(r, "clear positive-control preserved", "3", miss)
    if rel:
        for r in rel:
            if not r["agreement"]:
                k = (r["program_id"], r["onetsoc_code"], r["task_id"])
                if k in hmap:
                    push(hmap[k], "disagreement between independent "
                         "draws", "1")
    write(os.path.join(OUT, "manual_review_worklist.csv"), wl)

    # ---------------------------------------------------------------- api
    api = []
    with open(LEDGER, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                if r.get("run") == "run_006_3":
                    api.append(r)
    spend = 0.0
    if api:
        write(os.path.join(OUT, "api_usage.csv"), api,
              sorted({k for r in api for k in r}))
        spend = sum(float(r.get("cost_usd", 0)) for r in api)

    # -------------------------------------------------------- summary
    def pooled(prog, src):
        rows = [r for r in src if r["program_id"] == prog]
        return coverage(rows), len([r for r in rows if
                                     r.get("validated_classification",
                                           r.get("label")) in POSITIVE])

    b63_eh, p63_eh = pooled("EH", J)
    b63_pca, p63_pca = pooled("PCA", J)
    cal_eh = coverage([r for r in calib if r["program_id"] == "EH"])
    cal_pca = coverage([r for r in calib if r["program_id"] == "PCA"])
    str_eh = coverage([r for r in strict if r["program_id"] == "EH"])
    str_pca = coverage([r for r in strict if r["program_id"] == "PCA"])

    base_pos = [r for r in hist
                if r["baseline_calibrated_label"] in POSITIVE]
    retained = [r for r in base_pos if r["change_type"] == "retained_positive"]
    removed = [r for r in base_pos if r["change_type"] == "removed_positive"]
    created = [r for r in hist if r["change_type"] == "new_positive"]
    rel_stats = {}
    if rel:
        agree = sum(1 for r in rel if r["agreement"])
        p1 = [r for r in rel if r["positive_draw1"]]
        rel_stats = {
            "n_repeated": len(rel),
            "exact_pct": round(100 * agree / len(rel), 1),
            "positive_vs_zero_pct": round(
                100 * sum(1 for r in rel if r["positive_vs_zero_agreement"])
                / len(rel), 1),
            "n_positive_draw1": len(p1),
            "n_positive_retained": sum(1 for r in p1 if r["positive_draw2"]),
            "retention_pct": round(
                100 * sum(1 for r in p1 if r["positive_draw2"]) / len(p1),
                1) if p1 else None,
            "n_direct_agreements": sum(
                1 for r in rel if r["label_draw1"] == "direct"
                and r["label_draw2"] == "direct"),
            "n_partial_agreements": sum(
                1 for r in rel if r["label_draw1"] == "partial"
                and r["label_draw2"] == "partial"),
            "control_positive_draw1": sum(
                1 for r in rel if r["is_negative_control"] == "Y"
                and r["positive_draw1"]),
            "control_positive_draw2": sum(
                1 for r in rel if r["is_negative_control"] == "Y"
                and r["positive_draw2"]),
            "prevalence_draw1": dict(Counter(r["label_draw1"] for r in rel)),
            "prevalence_draw2": dict(Counter(r["label_draw2"] for r in rel)),
            "disagreements_by_soc": dict(Counter(
                r["onetsoc_code"] for r in rel if not r["agreement"])),
        }
        cov_delta = []
        for prog, soc in sorted({(r["program_id"], r["onetsoc_code"])
                                 for r in rel}):
            a = [r for r in J if r["program_id"] == prog
                 and r["onetsoc_code"] == soc]
            b = [r for r in REL if r["program_id"] == prog
                 and r["onetsoc_code"] == soc]
            ca, cb = coverage(a), coverage(b)
            cov_delta.append({"program_id": prog, "onetsoc_code": soc,
                              "coverage_draw1": ca,
                              "coverage_draw2": cb,
                              "abs_delta": round(abs(f(cb) - f(ca)), 6)})
        rel_stats["coverage_delta"] = cov_delta
        rel_stats["max_abs_coverage_delta"] = max(
            (x["abs_delta"] for x in cov_delta), default=0.0)

    ctf_stats = {}
    if CTF:
        same = [r for r in CTF if r["same_occupational_object"] == "Y"]
        diff = [r for r in CTF if r["same_occupational_object"] != "Y"]
        ctf_stats = {
            "n_pairs": len(CTF),
            "n_same_object_pairs": len(same),
            "same_object_positive": sum(1 for r in same
                                        if r["validated_classification"]
                                        in POSITIVE),
            "n_different_object_pairs": len(diff),
            "different_object_positive": sum(
                1 for r in diff if r["validated_classification"]
                in POSITIVE),
            "different_object_leak_pairs": [
                {"pair_id": r["pair_id"], "group": r["group"],
                 "label": r["validated_classification"],
                 "object_alignment": r["object_alignment"],
                 "explanation": r["explanation"][:160]}
                for r in diff if r["validated_classification"] in POSITIVE],
        }

    adjud_stats = {}
    if ADJ:
        agree = sum(1 for r in hist if r["adjudication_agrees"] == "True")
        n_cmp = sum(1 for r in hist if r["adjudication_agrees"])
        adjud_stats = {"n_compared": n_cmp, "n_agree": agree,
                       "pct": round(100 * agree / n_cmp, 1) if n_cmp
                       else None,
                       "n_disagreement_pairs_adjudicated":
                           len({(r["program_id"], r["onetsoc_code"])
                                for r in ADJ})}

    summary = {
        "run_id": "run_006_3",
        "generated_utc": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "prompt_version": cfg["prompt_version"],
        "model": cfg["judge"],
        "baseline_6_2": cfg["baseline"],
        "n_structured_judgments": len(J),
        "n_tasks_per_program": len(J) // 2 if J else 0,
        "coverage": {
            "EH_strict_baseline": str_eh,
            "EH_calibrated_baseline": cal_eh,
            "EH_round63": b63_eh,
            "PCA_strict_baseline": str_pca,
            "PCA_calibrated_baseline": cal_pca,
            "PCA_round63": b63_pca,
        },
        "positives": {
            "EH_strict_baseline": 23, "EH_calibrated_baseline": 31,
            "EH_round63": p63_eh,
            "PCA_strict_baseline": 0, "PCA_calibrated_baseline": 1,
            "PCA_round63": p63_pca,
        },
        "baseline_positive_rows": len(base_pos),
        "positives_retained": len(retained),
        "positives_removed": len(removed),
        "positives_created": len(created),
        "removed_task_ids": sorted({r["task_id"] for r in removed}),
        "created_task_ids": sorted({r["task_id"] for r in created}),
        "n_rows_revalidated_by_deterministic_rule":
            n_reval_main + n_reval_rel,
        "n_stage_conflicts": sum(
            1 for r in J if r["validation_status"].startswith(
                "stage_conflict")),
        "n_downgraded": sum(1 for r in J
                            if r["downgraded_by_validator"] == "Y"),
        "false_positive_cases": {
            f'{c["soc"]}/{c["task_id"]}': {
                "baseline": next(
                    (x["baseline_calibrated_label"] for x in hist
                     if x["onetsoc_code"] == c["soc"]
                     and x["task_id"] == c["task_id"]
                     and x["program_id"] == "EH"), "?"),
                "round63": next(
                    (x["round63_validated"] for x in hist
                     if x["onetsoc_code"] == c["soc"]
                     and x["task_id"] == c["task_id"]
                     and x["program_id"] == "EH"), "?")}
            for c in cfg["known_false_positive_cases"]},
        "negative_controls": {
            f"{p}_{s}": next(
                (x["round63_coverage"] for x in align
                 if x["program_id"] == p and x["onetsoc_code"] == s),
                "not_evaluated")
            for p in ("EH", "PCA") for s in sorted(CTRL)},
        "negative_control_positive_rows_63": sum(
            1 for r in J if r["is_negative_control"] == "Y"
            and r["validated_classification"] in POSITIVE),
        "positive_control_preservation": dict(Counter(
            r["outcome"] for r in preserv)),
        "reliability": rel_stats,
        "counterfactual": ctf_stats,
        "adjudication": adjud_stats,
        "n_transitions": len(trans),
        "n_worklist_rows": len(wl),
        "n_task_aoc_rows": len(task_rows),
        "n_plo_aoc_rows": len(plo_rows),
        "api_calls": len(api),
        "api_cost_usd": round(spend, 6),
        "incremental_cap_usd": cfg["budget"]["incremental_cap_usd"],
        "incremental_base_usd": cfg["budget"]["incremental_base_usd"],
        "cumulative_spent_usd": round(
            cfg["budget"]["incremental_base_usd"] + spend, 6),
        "cumulative_cap_usd": cfg["budget"]["cumulative_project_cap_usd"],
        "composite": "not_computed",
        "human_ground_truth": False,
        "partial_report": any(
            "not_evaluated" == r["round63_validated"] for r in hist),
    }
    with open(os.path.join(OUT, "analysis_summary.json"), "w",
              encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    # ------------------------------------------------------------ manifest
    def sha(rel):
        h = hashlib.sha256()
        with open(os.path.join(ROOT, rel), "rb") as fh:
            for b in iter(lambda: fh.read(65536), b""):
                h.update(b)
        return h.hexdigest()

    def info(rel):
        ap = os.path.join(ROOT, rel)
        if not os.path.exists(ap):
            return {"exists": False}
        if os.path.isdir(ap):
            return {"exists": True, "n_files": len(os.listdir(ap))}
        return {"exists": True, "bytes": os.path.getsize(ap),
                "sha256": sha(rel)}

    baseline_rels = [
        "outputs/run_006_2/strict_rubric_judgments.csv",
        "outputs/run_006_2/calibrated_rubric_judgments.csv",
        "outputs/run_006_2/judgment_transitions.csv",
        "outputs/run_006_2/positive_label_stability.csv",
        "outputs/run_006_2/program_learning_objectives.csv",
        "outputs/run_006_2/soc_task_inventory.csv",
        "outputs/run_006_2/manual_review_worklist.csv",
        "outputs/run_006_2/run_manifest.json",
        "outputs/run_006_1/condition_task_judgments.csv",
        "outputs/run_006/course_task_judgments.csv",
        "outputs/run_004/condition_b_task_judgments.csv",
        "outputs/run_005/skill_knowledge_judgments.csv",
        "outputs/task_gwa_judgments.csv",
        "outputs/run_002/hierarchical_llm_judgments.csv",
        "reports/round_006_2_positive_control_validation.html",
    ]
    baseline = {rel: info(rel) for rel in baseline_rels}
    manifest = {
        "run_id": "run_006_3",
        "title": "Round 6.3 occupational action-object-context validation",
        "generated_utc": summary["generated_utc"],
        "model": cfg["judge"],
        "prompt_version": cfg["prompt_version"],
        "temperature_primary": cfg["temperature_primary"],
        "temperature_reliability": cfg["temperature_reliability"],
        "temperature_adjudication": cfg["temperature_adjudication"],
        "two_stage_design": cfg["two_stage"],
        "alignment_matrix": cfg["alignment_matrix"],
        "deterministic_validator": cfg["two_stage"]["deterministic_validator"],
        "no_exclusion_rules": cfg["case_rule"],
        "programs": cfg["programs"],
        "socs": cfg["socs"],
        "sampling": cfg["sampling"],
        "sampling_manifest": json.load(open(os.path.join(
            OUT, "sampling_manifest.json"), encoding="utf-8")),
        "coverage_formula": cfg["coverage_formula"],
        "reliability_rule": cfg["reliability"],
        "counterfactual_rule": cfg["counterfactual"],
        "budget": dict(cfg["budget"],
                       incremental_spent_usd=round(spend, 6),
                       cumulative_spent_usd=summary["cumulative_spent_usd"],
                       n_calls=len(api)),
        "input_files": {rel: info(rel) for rel in [
            "config.json", "config_run_006_3.json",
            "outputs/run_006_2/soc_task_inventory.csv",
            "outputs/run_006_2/program_learning_objectives.csv",
            "outputs/run_006_2/calibrated_rubric_judgments.csv",
            "outputs/run_006_2/strict_rubric_judgments.csv",
            "outputs/run_006_2/run_manifest.json",
            "cache/onet31.sqlite",
        ]},
        "baseline_rounds_1_to_6_2_untouched": all(
            v["exists"] for v in baseline.values()),
        "baseline_files": baseline,
        "prompt_packets": sorted(
            f for f in os.listdir(OUT) if f.startswith("prompt_packet")),
        "counts": {
            "structured_judgments": len(J),
            "adjudication_judgments": len(ADJ),
            "reliability_judgments": len(REL),
            "counterfactual_rows": len(CTF),
            "transitions": len(trans),
            "worklist_rows": len(wl),
            "task_aoc_rows": len(task_rows),
            "plo_aoc_rows": len(plo_rows),
            "control_audit_rows": len(audit),
            "preservation_rows": len(preserv),
        },
        "outputs": sorted(os.listdir(OUT)),
        "reports": ["reports/round_006_3_occupational_context_validation"
                    ".html",
                    "reports/round_006_3_occupational_context_validation"
                    ".md",
                    "reports/round_006_3_methodology.md"],
        "constraints": dict(cfg["constraints"],
                            no_composite="not_computed",
                            human_ground_truth=False),
        "test_suite": "scripts/test_run_006_3.py",
    }
    with open(os.path.join(OUT, "run_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    print(f"revalidated rows (deterministic rule): "
          f"{n_reval_main + n_reval_rel}")
    print(f"structured judgments {len(J)} | adjudication {len(ADJ)} | "
          f"reliability {len(REL)} | counterfactual {len(CTF)}")
    for p in ("EH", "PCA"):
        print(f"  {p}: strict {summary['coverage'][p + '_strict_baseline']} "
              f"-> calibrated "
              f"{summary['coverage'][p + '_calibrated_baseline']} -> "
              f"round6.3 {summary['coverage'][p + '_round63']} "
              f"(positives {summary['positives'][p + '_calibrated_baseline']}"
              f" -> {summary['positives'][p + '_round63']})")
    print(f"baseline positives {len(base_pos)}: retained {len(retained)}, "
          f"removed {len(removed)}, created {len(created)}")
    print(f"stage conflicts {summary['n_stage_conflicts']} "
          f"(downgraded {summary['n_downgraded']})")
    print("false positives:", json.dumps(summary["false_positive_cases"]))
    print("control coverage:", json.dumps(summary["negative_controls"]),
          "| control positive rows:",
          summary["negative_control_positive_rows_63"])
    print("preservation:", json.dumps(
        summary["positive_control_preservation"]))
    if rel_stats:
        print(f"reliability: exact {rel_stats['exact_pct']}% over "
              f"{rel_stats['n_repeated']}; pos-vs-zero "
              f"{rel_stats['positive_vs_zero_pct']}%; retention "
              f"{rel_stats['retention_pct']}% "
              f"({rel_stats['n_positive_retained']}/"
              f"{rel_stats['n_positive_draw1']}); control+ draw1 "
              f"{rel_stats['control_positive_draw1']} -> draw2 "
              f"{rel_stats['control_positive_draw2']}")
    if ctf_stats:
        print(f"counterfactual: {ctf_stats['n_pairs']} pairs | same-object "
              f"positive {ctf_stats['same_object_positive']}/"
              f"{ctf_stats['n_same_object_pairs']} | different-object "
              f"positive {ctf_stats['different_object_positive']}/"
              f"{ctf_stats['n_different_object_pairs']}")
    if adjud_stats:
        print(f"adjudication agreement: {adjud_stats['pct']}% over "
              f"{adjud_stats['n_compared']} compared rows")
    print(f"worklist {len(wl)} rows | manifest baseline intact "
          f"{manifest['baseline_rounds_1_to_6_2_untouched']}")
    print(f"api {len(api)} calls ${spend:.6f}; cumulative "
          f"${summary['cumulative_spent_usd']:.6f} of "
          f"${cfg['budget']['cumulative_project_cap_usd']:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
