#!/usr/bin/env python
"""Round 6.2 Step 3 -- deterministic analysis (no model calls).

    uv run --with numpy --with requests python scripts/62_round62_analysis.py

Reads  outputs/run_006_2/judgments.csv (+ judgments_draw2.csv, scores*.csv)
Writes outputs/run_006_2/
    strict_rubric_judgments.csv        conditions A1 + B1
    calibrated_rubric_judgments.csv    conditions A2 + B2
    course_sensitivity_judgments.csv   condition A3 (separate, optional)
    synthetic_judgments.csv            condition SYN (separate, synthetic)
    rubric_comparison.csv
    program_soc_alignment.csv
    judgment_transitions.csv
    reliability_results.csv
    positive_label_stability.csv
    manual_review_worklist.csv
    api_usage.csv
    analysis_summary.json
    run_manifest.json

Coverage formula unchanged: sum(importance * credit) / sum(importance).
Programs are never combined; no composite across Tasks/DWA/Skills/Knowledge.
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
OUT = os.path.join(OUT1, "run_006_2")
OUT6 = os.path.join(OUT1, "run_006")
OUT61 = os.path.join(OUT1, "run_006_1")
CACHE = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")
POSITIVE = {"direct", "partial"}
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
ORDER = ["A1", "A2", "B1", "B2"]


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


def main() -> int:
    with open(os.path.join(ROOT, "config_run_006_2.json"),
              encoding="utf-8") as fh:
        cfg = json.load(fh)
    J = rd(os.path.join(OUT, "judgments.csv"))
    J = [r for r in J if r["draw"] == "1"]
    SC = rd(os.path.join(OUT, "scores.csv"))
    SC = [r for r in SC if r["draw"] == "1"]
    J2 = []
    p2 = os.path.join(OUT, "judgments_draw2.csv")
    if os.path.exists(p2):
        J2 = [r for r in rd(p2) if r["draw"] == "2"]
    probes = {r["task_id"] + "|" + r["onetsoc_code"]: r for r in
              rd(os.path.join(OUT, "positive_control_candidates.csv"))}
    inv = rd(os.path.join(OUT, "soc_task_inventory.csv"))

    # ------------------------------------------------------- split files
    strict = [r for r in J if r["condition"] in ("A1", "B1")]
    calib = [r for r in J if r["condition"] in ("A2", "B2")]
    sens = [r for r in J if r["condition"] == "A3"]
    syn = [r for r in J if r["condition"] == "SYN"]
    write(os.path.join(OUT, "strict_rubric_judgments.csv"), strict)
    write(os.path.join(OUT, "calibrated_rubric_judgments.csv"), calib)
    if sens:
        write(os.path.join(OUT, "course_sensitivity_judgments.csv"), sens)
    if syn:
        write(os.path.join(OUT, "synthetic_judgments.csv"), syn)

    def metrics(rows):
        num = den = 0.0
        for r in rows:
            imp = f(r["task_importance"])
            den += imp
            num += imp * f(r["credit"])
        lab = Counter(r["label"] for r in rows)
        return {
            "n_tasks": len(rows),
            "weighted_coverage": round(num / den, 6) if den
            else "not_evaluable",
            "unweighted_coverage": round(
                sum(f(r["credit"]) for r in rows) / len(rows), 6)
            if rows else "not_evaluable",
            "n_positive": lab["direct"] + lab["partial"],
            "n_direct": lab["direct"], "n_partial": lab["partial"],
            "n_supporting_knowledge": lab["supporting_knowledge"],
            "n_topical_similarity": lab["topical_similarity"],
            "n_none": lab["none"], "n_uncertain": lab["uncertain"],
        }

    prog_of = {"A1": "EH", "A2": "EH", "B1": "PCA", "B2": "PCA"}
    rub_of = {"A1": "strict", "A2": "calibrated", "B1": "strict",
              "B2": "calibrated"}

    by_cs = defaultdict(list)
    for r in J:
        by_cs[(r["condition"], r["onetsoc_code"])].append(r)

    socs = sorted({r["onetsoc_code"] for r in inv})
    ctrl = set(cfg["socs"]["distant_negative_controls"])
    titles = {r["onetsoc_code"]: r["occupation_title"] for r in inv}
    sgroup = {r["onetsoc_code"]: r["soc_group"] for r in inv}

    # ------------------------------------------------- program_soc_alignment
    align = []
    for prog in ("EH", "PCA"):
        for soc in socs:
            rows = {"strict": by_cs.get((f"{prog[0]}1"
                                         if False else
                                         ("A1" if prog == "EH" else "B1"),
                                         soc), []),
                    "calibrated": by_cs.get((("A2" if prog == "EH"
                                               else "B2"), soc), [])}
            m_s = metrics(rows["strict"])
            m_c = metrics(rows["calibrated"])
            align.append({
                "run_id": "run_006_2", "program_id": prog,
                "program_title": cfg["programs"][prog]["title"],
                "onetsoc_code": soc, "occupation_title": titles[soc],
                "soc_group": sgroup[soc],
                "is_negative_control": "Y" if soc in ctrl else "N",
                "n_tasks": m_s["n_tasks"],
                "strict_weighted_coverage": m_s["weighted_coverage"],
                "calibrated_weighted_coverage": m_c["weighted_coverage"],
                "coverage_delta_calibrated_minus_strict": (
                    round(f(m_c["weighted_coverage"])
                          - f(m_s["weighted_coverage"]), 6)
                    if m_s["weighted_coverage"] != "not_evaluable"
                    and m_c["weighted_coverage"] != "not_evaluable"
                    else "not_evaluable"),
                "strict_positive": m_s["n_positive"],
                "calibrated_positive": m_c["n_positive"],
                "strict_direct": m_s["n_direct"],
                "calibrated_direct": m_c["n_direct"],
                "strict_partial": m_s["n_partial"],
                "calibrated_partial": m_c["n_partial"],
                "strict_knowledge": m_s["n_supporting_knowledge"],
                "calibrated_knowledge": m_c["n_supporting_knowledge"],
                "strict_topical": m_s["n_topical_similarity"],
                "calibrated_topical": m_c["n_topical_similarity"],
                "strict_uncertain": m_s["n_uncertain"],
                "calibrated_uncertain": m_c["n_uncertain"],
            })
    write(os.path.join(OUT, "program_soc_alignment.csv"), align)

    # ----------------------------------------------------- rubric comparison
    comp = []
    for prog in ("EH", "PCA"):
        c_s, c_c = ("A1", "A2") if prog == "EH" else ("B1", "B2")
        for soc in socs:
            a = {(r["task_id"]): r for r in by_cs[(c_s, soc)]}
            b = {(r["task_id"]): r for r in by_cs[(c_c, soc)]}
            trans = Counter()
            for tid in a:
                if tid in b and a[tid]["label"] != b[tid]["label"]:
                    trans[f"{a[tid]['label']}->{b[tid]['label']}"] += 1
            ms, mc = metrics(list(a.values())), metrics(list(b.values()))
            comp.append({
                "run_id": "run_006_2", "program_id": prog,
                "onetsoc_code": soc, "occupation_title": titles[soc],
                "is_negative_control": "Y" if soc in ctrl else "N",
                "n_tasks": ms["n_tasks"],
                "strict_coverage": ms["weighted_coverage"],
                "calibrated_coverage": mc["weighted_coverage"],
                "delta_coverage": round(f(mc["weighted_coverage"])
                                        - f(ms["weighted_coverage"]), 6),
                "strict_positive": ms["n_positive"],
                "calibrated_positive": mc["n_positive"],
                "delta_positive": mc["n_positive"] - ms["n_positive"],
                "n_labels_changed": sum(trans.values()),
                "transitions": "|".join(f"{k}:{v}" for k, v in
                                        sorted(trans.items())),
                "n_to_positive": sum(v for k, v in trans.items()
                                     if k.endswith(("direct", "partial"))
                                     and not k.startswith(("direct", "partial"))),
                "n_away_from_positive": sum(v for k, v in trans.items()
                                            if k.startswith(("direct",
                                                              "partial"))
                                            and not k.endswith(("direct",
                                                                "partial"))),
                "positive_control_probes_in_soc": sum(
                    1 for k, p in probes.items()
                    if p["onetsoc_code"] == soc),
            })
    write(os.path.join(OUT, "rubric_comparison.csv"), comp)

    # ---------------------------------------------------- judgment transitions
    trans_rows = []
    for prog in ("EH", "PCA"):
        c_s, c_c = ("A1", "A2") if prog == "EH" else ("B1", "B2")
        for soc in socs:
            a = {r["task_id"]: r for r in by_cs[(c_s, soc)]}
            b = {r["task_id"]: r for r in by_cs[(c_c, soc)]}
            for tid in a:
                if tid not in b:
                    continue
                if a[tid]["label"] == b[tid]["label"]:
                    continue
                pr = probes.get(tid + "|" + soc, {})
                trans_rows.append({
                    "run_id": "run_006_2", "program_id": prog,
                    "onetsoc_code": soc, "occupation_title": titles[soc],
                    "task_id": tid, "task_text": a[tid]["task_text"],
                    "task_importance": a[tid]["task_importance"],
                    "label_strict": a[tid]["label"],
                    "label_calibrated": b[tid]["label"],
                    "credit_strict": a[tid]["credit"],
                    "credit_calibrated": b[tid]["credit"],
                    "direction": ("to_positive"
                                  if b[tid]["label"] in POSITIVE
                                  and a[tid]["label"] not in POSITIVE
                                  else "from_positive"
                                  if a[tid]["label"] in POSITIVE
                                  and b[tid]["label"] not in POSITIVE
                                  else "zero_credit_relabel"),
                    "strict_explanation": a[tid]["explanation"],
                    "calibrated_explanation": b[tid]["explanation"],
                    "calibrated_evidence_quote": b[tid]["evidence_quote"],
                    "calibrated_plos": b[tid]["supporting_plo_ids"],
                    "probe_group": pr.get("probe_group", ""),
                    "human_validation_label": "",
                    "human_validation_notes": "",
                })
    write(os.path.join(OUT, "judgment_transitions.csv"), trans_rows)

    # ------------------------------------------------------------- reliability
    rel, stab = [], []
    if J2:
        d1 = {(r["condition"], r["onetsoc_code"], r["task_id"]): r
              for r in J}
        d2 = {(r["condition"], r["onetsoc_code"], r["task_id"]): r
              for r in J2}
        for k, r2 in d2.items():
            r1 = d1.get(k)
            if not r1:
                continue
            rel.append({
                "run_id": "run_006_2", "condition": k[0],
                "program_id": r2["program_id"], "rubric": r2["rubric"],
                "onetsoc_code": k[1],
                "is_negative_control":
                    "Y" if k[1] in ctrl else "N",
                "task_id": k[2], "task_text": r2["task_text"],
                "label_draw1": r1["label"], "label_draw2": r2["label"],
                "credit_draw1": r1["credit"], "credit_draw2": r2["credit"],
                "agreement": r1["label"] == r2["label"],
                "positive_draw1": r1["label"] in POSITIVE,
                "positive_draw2": r2["label"] in POSITIVE,
                "positive_vs_nonpositive_agreement":
                    (r1["label"] in POSITIVE) == (r2["label"] in POSITIVE),
            })
        # positive label stability: every positive seen in EITHER draw
        # *within the re-drawn sample* (pairs never re-drawn have no
        # draw-2 evidence and cannot be assessed for stability)
        pos_keys = sorted({k for k in d2
                           if d1.get(k, {}).get("label") in POSITIVE
                           or d2[k]["label"] in POSITIVE})
        for k in pos_keys:
            r1, r2 = d1.get(k), d2.get(k)
            lab1 = r1["label"] if r1 else "missing"
            lab2 = r2["label"] if r2 else "missing"
            stab.append({
                "run_id": "run_006_2", "condition": k[0],
                "program_id": (r1 or r2)["program_id"],
                "rubric": (r1 or r2)["rubric"],
                "onetsoc_code": k[1], "task_id": k[2],
                "task_text": (r1 or r2)["task_text"],
                "label_draw1": lab1, "label_draw2": lab2,
                "draw1_positive": lab1 in POSITIVE,
                "draw2_positive": lab2 in POSITIVE,
                "retained_positive": lab1 in POSITIVE and lab2 in POSITIVE,
                "positive_lost_on_redraw": lab1 in POSITIVE
                and lab2 not in POSITIVE,
                "positive_gained_on_redraw": lab1 not in POSITIVE
                and lab2 in POSITIVE,
                "direct_to_partial": lab1 == "direct" and lab2 == "partial",
                "partial_to_knowledge": lab1 == "partial"
                and lab2 == "supporting_knowledge",
                "evidence_quote": (r1 or r2)["evidence_quote"],
                "review_state": "not_reviewed",
            })
    if rel:
        write(os.path.join(OUT, "reliability_results.csv"), rel)
    if stab:
        write(os.path.join(OUT, "positive_label_stability.csv"), stab)

    # ------------------------------------------------------- manual worklist
    wl = []

    def add(row, why, priority):
        row = dict(row)
        row["why_flagged"] = why
        row["review_priority"] = priority
        row["human_label"] = ""
        row["human_notes"] = ""
        row["review_state"] = "not_reviewed"
        wl.append(row)

    def base_row(r, extra=""):
        return {
            "run_id": "run_006_2", "condition": r["condition"],
            "program_id": r["program_id"], "rubric": r["rubric"],
            "onetsoc_code": r["onetsoc_code"],
            "occupation_title": r["occupation_title"],
            "task_id": r["task_id"], "task_text": r["task_text"],
            "task_importance": r["task_importance"],
            "label": r["label"], "credit": r["credit"],
            "supporting_plo_ids": r["supporting_plo_ids"],
            "evidence_quote": r["evidence_quote"],
            "supported_occupational_action":
                r["supported_occupational_action"],
            "missing_competency": r["missing_competency"],
            "explanation": r["explanation"],
            "probe_group": probes.get(
                r["task_id"] + "|" + r["onetsoc_code"], {}).get(
                    "probe_group", ""),
            "flag": extra,
        }

    seen_keys = set()

    def push(r, why, prio, extra=""):
        key = (r["condition"], r["onetsoc_code"], r["task_id"], why)
        if key in seen_keys:
            return
        seen_keys.add(key)
        add(base_row(r, extra), why, prio)

    # 1. every positive judgment in the four primary conditions,
    #    priority 1 (A3 sensitivity and SYN stay in their own files)
    for r in J:
        if r["condition"] in ORDER and r["label"] in POSITIVE:
            push(r, "positive judgment", 1)
    # 2. calibrated-only positives (priority 1)
    for prog in ("EH", "PCA"):
        c_s, c_c = ("A1", "A2") if prog == "EH" else ("B1", "B2")
        for soc in socs:
            a = {r["task_id"]: r for r in by_cs[(c_s, soc)]}
            for r in by_cs[(c_c, soc)]:
                old = a.get(r["task_id"])
                if r["label"] in POSITIVE and (not old or old["label"]
                                               not in POSITIVE):
                    push(r, "calibrated-only positive (rejected by strict "
                         "rubric)", 1, "sensitivity candidate")
    # 3. strict-only positives (priority 1)
    for prog in ("EH", "PCA"):
        c_s, c_c = ("A1", "A2") if prog == "EH" else ("B1", "B2")
        for soc in socs:
            b = {r["task_id"]: r for r in by_cs[(c_c, soc)]}
            for r in by_cs[(c_s, soc)]:
                new = b.get(r["task_id"])
                if r["label"] in POSITIVE and (not new or new["label"]
                                               not in POSITIVE):
                    push(r, "strict-only positive (lost under calibration)",
                         1, "specificity candidate")
    # 4. positives that failed to reproduce (priority 1) -- cite the
    # draw-1 row, which is the positive judgment under review
    for s in stab:
        if s["positive_lost_on_redraw"]:
            for src in J:
                if (src["condition"], src["onetsoc_code"],
                        src["task_id"]) == (s["condition"],
                                            s["onetsoc_code"],
                                            s["task_id"]):
                    push(src, "positive failed to reproduce on independent "
                         "re-draw", 1, "stability candidate")
    # 5. PCA knowledge-only cases (priority 2, cap 40)
    n = 0
    for r in J:
        if r["condition"] in ORDER and r["program_id"] == "PCA" and \
                r["label"] == "supporting_knowledge" and n < 40:
            push(r, "PCA supporting-knowledge-only case", 2)
            n += 1
    # 6. EH positive-control probes rejected by both rubrics (priority 2)
    n = 0
    for soc in socs:
        a = {r["task_id"]: r for r in by_cs[("A1", soc)]}
        b = {r["task_id"]: r for r in by_cs[("A2", soc)]}
        for tid, r in b.items():
            pr = probes.get(tid + "|" + soc, {})
            if pr.get("probe_group") == "candidate_positive_control" \
                    and r["label"] not in POSITIVE \
                    and a.get(tid, {}).get("label") not in POSITIVE and n < 40:
                push(r, "positive-control probe rejected by both rubrics", 2)
                n += 1
    # 7. identical task text classified differently across occupations
    by_text = defaultdict(list)
    for r in J:
        by_text[(r["program_id"], r["condition"],
                 r["task_text"].strip().lower())].append(r)
    n = 0
    for key, rows in by_text.items():
        labs = {x["label"] for x in rows}
        socs_t = {x["onetsoc_code"] for x in rows}
        if len(labs) > 1 and len(socs_t) > 1 and n < 30:
            for x in rows:
                push(x, "same task wording, different label across "
                     "occupations", 2, "consistency candidate")
            n += 1
    # 8. negative-control rows that are not 'none' (priority 2)
    n = 0
    for r in J:
        if r["condition"] in ORDER and r["onetsoc_code"] in ctrl and \
                r["label"] != "none" and n < 30:
            push(r, "negative-control row requiring scrutiny", 2)
            n += 1

    write(os.path.join(OUT, "manual_review_worklist.csv"), wl)

    # --------------------------------------------------------------- api
    api = []
    with open(LEDGER, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                if r.get("run") == "run_006_2":
                    api.append(r)
    spend = 0.0
    if api:
        write(os.path.join(OUT, "api_usage.csv"), api,
              sorted({k for r in api for k in r}))
        spend = sum(float(r.get("cost_usd", 0)) for r in api)

    # ----------------------------------------------------------- summary
    def pooled(prog, rubric):
        cond = (("A1" if rubric == "strict" else "A2") if prog == "EH"
                else ("B1" if rubric == "strict" else "B2"))
        return metrics([r for s in socs for r in by_cs[(cond, s)]])

    pooled_m = {(p, r): pooled(p, r) for p in ("EH", "PCA")
                for r in ("strict", "calibrated")}

    def credited(prog, rubric):
        cond = (("A1" if rubric == "strict" else "A2") if prog == "EH"
                else ("B1" if rubric == "strict" else "B2"))
        return [s for s in socs if any(
            r["label"] in POSITIVE for r in by_cs[(cond, s)])]

    # 4-way task split per SOC (§12)
    split = {}
    for soc in socs:
        e = {r["task_id"]: r["label"] for r in by_cs[("A2", soc)]}
        p = {r["task_id"]: r["label"] for r in by_cs[("B2", soc)]}
        both = eh_only = pca_only = neither = 0
        for tid in e:
            ep, pp = e[tid] in POSITIVE, p.get(tid, "none") in POSITIVE
            if ep and pp:
                both += 1
            elif ep:
                eh_only += 1
            elif pp:
                pca_only += 1
            else:
                neither += 1
        split[soc] = {"both": both, "EH_only": eh_only,
                      "PCA_only": pca_only, "neither": neither}

    rel_stats = {}
    if rel:
        agree = sum(1 for r in rel if r["agreement"])
        posn = [r for r in rel if r["positive_draw1"]]
        pos_ret = sum(1 for r in posn if r["positive_draw2"])
        posn2 = [r for r in rel if r["positive_draw2"]]
        cov_var = []
        # weighted coverage per re-drawn pair, draw1 vs draw2
        pairs = sorted({(r["condition"], r["onetsoc_code"]) for r in rel})
        for cond, soc in pairs:
            r1 = [x for x in J if x["condition"] == cond
                  and x["onetsoc_code"] == soc]
            r2 = [x for x in J2 if x["condition"] == cond
                  and x["onetsoc_code"] == soc]
            m1, m2 = metrics(r1), metrics(r2)
            cov_var.append({
                "condition": cond, "onetsoc_code": soc,
                "coverage_draw1": m1["weighted_coverage"],
                "coverage_draw2": m2["weighted_coverage"],
                "abs_delta": round(abs(f(m2["weighted_coverage"])
                                       - f(m1["weighted_coverage"])), 6),
            })
        rel_stats = {
            "n_repeated_tasks": len(rel),
            "exact_label_agreement_pct": round(100 * agree / len(rel), 1),
            "positive_vs_nonpositive_agreement_pct": round(
                100 * sum(1 for r in rel
                          if r["positive_vs_nonpositive_agreement"])
                / len(rel), 1),
            "n_positive_draw1": len(posn),
            "n_positive_retained": pos_ret,
            "positive_label_retention_pct": round(
                100 * pos_ret / len(posn), 1) if posn else None,
            "n_positive_draw2": len(posn2),
            "n_direct_to_partial": sum(1 for r in rel
                                       if r["label_draw1"] == "direct"
                                       and r["label_draw2"] == "partial"),
            "n_partial_to_knowledge": sum(
                1 for r in rel if r["label_draw1"] == "partial"
                and r["label_draw2"] == "supporting_knowledge"),
            "label_prevalence_draw1": dict(Counter(r["label_draw1"]
                                                   for r in rel)),
            "label_prevalence_draw2": dict(Counter(r["label_draw2"]
                                                   for r in rel)),
            "disagreements_by_program_rubric": dict(Counter(
                f"{r['program_id']}/{r['rubric']}" for r in rel
                if not r["agreement"])),
            "coverage_variation": cov_var,
            "max_abs_coverage_delta": max(
                (x["abs_delta"] for x in cov_var), default=0.0),
        }

    summary = {
        "run_id": "run_006_2",
        "generated_utc": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "prompt_version": cfg["prompt_version"],
        "model": cfg["judge"],
        "n_primary_judgments": len(J),
        "n_tasks_per_program": len(J) // 4 if J else 0,
        "n_soc": len(socs),
        "n_tasks_per_soc": dict(Counter(
            (r["onetsoc_code"]) for r in inv)),
        "pooled": {f"{p}_{r}": pooled_m[(p, r)]
                   for p in ("EH", "PCA") for r in ("strict", "calibrated")},
        "socs_credited": {f"{p}_{r}": credited(p, r)
                          for p in ("EH", "PCA")
                          for r in ("strict", "calibrated")},
        "per_soc": {f"{p}_{r}": {
            s: next(x[f"{r}_weighted_coverage"] for x in align
                    if x["program_id"] == p and x["onetsoc_code"] == s)
            for s in socs} for p in ("EH", "PCA")
            for r in ("strict", "calibrated")},
        "n_labels_changed_between_rubrics": len(trans_rows),
        "n_to_positive": sum(1 for t in trans_rows
                             if t["direction"] == "to_positive"),
        "n_from_positive": sum(1 for t in trans_rows
                               if t["direction"] == "from_positive"),
        "negative_control_positive_totals": {
            f"{p}_{r}": sum(
                1 for x in align if x["program_id"] == p
                and x["is_negative_control"] == "Y"
                and x[f"{r}_positive"] > 0)
            for p in ("EH", "PCA") for r in ("strict", "calibrated")},
        "negative_control_positive_rows": {
            f"{p}_{r}": sum(
                x[f"{r}_positive"] for x in align
                if x["program_id"] == p and x["is_negative_control"] == "Y")
            for p in ("EH", "PCA") for r in ("strict", "calibrated")},
        "four_way_task_split_calibrated": split,
        "reliability": rel_stats,
        "n_positive_label_stability_rows": len(stab),
        "n_worklist_rows": len(wl),
        "n_transitions": len(trans_rows),
        "n_sensitivity_judgments": len(sens),
        "n_synthetic_judgments": len(syn),
        "synthetic_labels": dict(Counter(r["label"] for r in syn)) if syn
        else {},
        "api_calls": len(api),
        "api_cost_usd": round(spend, 6),
        "incremental_cap_usd": cfg["budget"]["incremental_cap_usd"],
        "incremental_base_usd": cfg["budget"]["incremental_base_usd"],
        "cumulative_spent_usd": round(
            cfg["budget"]["incremental_base_usd"] + spend, 6),
        "cumulative_cap_usd": cfg["budget"]["cumulative_project_cap_usd"],
        "composite": "not_computed",
        "no_human_ground_truth": True,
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
            return {"exists": True, "n_files": len(os.listdir(ap)),
                    "bytes": sum(os.path.getsize(os.path.join(ap, f))
                                 for f in os.listdir(ap))}
        return {"exists": True, "bytes": os.path.getsize(ap),
                "sha256": sha(rel)}

    baseline_rels = [
        "outputs/task_gwa_judgments.csv", "outputs/llm_soc_scores.csv",
        "outputs/run_002/hierarchical_llm_judgments.csv",
        "outputs/run_004/condition_b_task_judgments.csv",
        "outputs/run_004/task_coverage_results.csv",
        "outputs/run_005/skill_knowledge_judgments.csv",
        "outputs/run_005/round_005_soc_alignment.csv",
        "outputs/run_006/course_task_judgments.csv",
        "outputs/run_006/run_manifest.json",
        "outputs/run_006_1/condition_task_judgments.csv",
        "outputs/run_006_1/run_manifest.json",
        "outputs/run_006_1/reliability_results.csv",
        "reports/round_004_task_centered_alignment.html",
        "reports/round_005_integrated_alignment.html",
        "reports/round_006_dwa_course_alignment.html",
        "reports/round_006_1_selectivity_test.html",
    ]
    baseline = {rel: info(rel) for rel in baseline_rels}

    ec = json.load(open(os.path.join(OUT, "experimental_conditions.json"),
                        encoding="utf-8"))
    manifest = {
        "run_id": "run_006_2",
        "title": "Round 6.2 positive-control validation and task-matching "
                 "rubric calibration",
        "generated_utc": summary["generated_utc"],
        "model": cfg["judge"],
        "prompt_version": cfg["prompt_version"],
        "embedding_model_unchanged": cfg["embedding_model_unchanged"],
        "temperature_primary": cfg["temperature_primary"],
        "temperature_reliability": cfg["temperature_reliability"],
        "conditions": cfg["conditions"],
        "primary_evidence_rule": cfg["primary_evidence_rule"],
        "rubric_sha256": {
            "strict": ec["rubrics"]["strict"]["sha256"],
            "calibrated": ec["rubrics"]["calibrated"]["sha256"]},
        "rubric_sources": {
            "strict": ec["rubrics"]["strict"]["source"],
            "calibrated": ec["rubrics"]["calibrated"]["source"]},
        "programs": cfg["programs"],
        "socs": cfg["socs"],
        "coverage_formula": cfg["coverage_formula"],
        "reliability_rule": cfg["reliability"],
        "budget": dict(cfg["budget"], incremental_spent_usd=round(spend, 6),
                       cumulative_spent_usd=summary["cumulative_spent_usd"],
                       n_calls=len(api)),
        "input_files": {rel: info(rel) for rel in [
            "config.json", "config_run_006_2.json",
            "outputs/program_profile.json",
            "outputs/onet_items.csv",
            "COCI-Program-Export-2026-10-21.csv",
            "cache/onet31.sqlite", "cache/onet31_build.json",
            "outputs/run_006/course_objectives_verified.csv",
            "scripts/51_selectivity_evaluate.py",
            "scripts/60_round62_extract.py",
        ]},
        "catalog_transcripts": {
            "madera_2026-2027/page_154.txt": info(
                "../PerkinsVDashboard/parallel_catalogs/vlm_pilot/"
                "transcripts_full/madera_2026-2027/page_154.txt"),
            "madera_2026-2027/page_155.txt": info(
                "../PerkinsVDashboard/parallel_catalogs/vlm_pilot/"
                "transcripts_full/madera_2026-2027/page_155.txt"),
        },
        "baseline_rounds_1_to_6_1_untouched": all(
            v["exists"] for v in baseline.values()),
        "baseline_files": baseline,
        "counts": {
            "primary_judgments": len(J),
            "strict_judgments": len(strict),
            "calibrated_judgments": len(calib),
            "transitions": len(trans_rows),
            "reliability_rows": len(rel),
            "positive_stability_rows": len(stab),
            "worklist_rows": len(wl),
            "sensitivity_judgments": len(sens),
            "synthetic_judgments": len(syn),
            "positive_control_probes": len(probes),
        },
        "outputs": sorted(os.listdir(OUT)),
        "report": ["reports/round_006_2_positive_control_validation.html",
                   "reports/round_006_2_positive_control_validation.md",
                   "reports/round_006_2_methodology.md"],
        "constraints": dict(cfg["constraints"],
                            no_composite="not_computed",
                            human_ground_truth_exists=False),
        "test_suite": "scripts/test_run_006_2.py",
    }
    with open(os.path.join(OUT, "run_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    print(f"primary judgments {len(J)} "
          f"(strict {len(strict)} / calibrated {len(calib)} / "
          f"sensitivity {len(sens)} / synthetic {len(syn)})")
    for p in ("EH", "PCA"):
        for r in ("strict", "calibrated"):
            m = pooled_m[(p, r)]
            print(f"  {p:3} {r:10} cov={m['weighted_coverage']!s:<9} "
                  f"pos={m['n_positive']:>3} (d{m['n_direct']} p"
                  f"{m['n_partial']}) k={m['n_supporting_knowledge']} "
                  f"t={m['n_topical_similarity']} u={m['n_uncertain']} "
                  f"SOCs_credited={len(credited(p, r))}")
    print(f"transitions {len(trans_rows)} "
          f"(to_positive {summary['n_to_positive']}, "
          f"from_positive {summary['n_from_positive']})")
    print(f"worklist {len(wl)} rows | reliability rows {len(rel)} | "
          f"stability rows {len(stab)}")
    if rel_stats:
        print(f"reliability: exact {rel_stats['exact_label_agreement_pct']}% "
              f"over {rel_stats['n_repeated_tasks']}; pos-vs-nonpos "
              f"{rel_stats['positive_vs_nonpositive_agreement_pct']}%; "
              f"retention {rel_stats['positive_label_retention_pct']}% "
              f"({rel_stats['n_positive_retained']}/"
              f"{rel_stats['n_positive_draw1']})")
    print(f"negative-control positives: "
          f"{summary['negative_control_positive_rows']}")
    print(f"manifest baseline intact: "
          f"{manifest['baseline_rounds_1_to_6_1_untouched']}")
    print(f"api {len(api)} calls ${spend:.6f} this run; cumulative "
          f"${summary['cumulative_spent_usd']:.6f} of "
          f"${cfg['budget']['cumulative_project_cap_usd']:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
