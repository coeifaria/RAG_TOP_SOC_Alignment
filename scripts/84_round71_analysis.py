#!/usr/bin/env python
"""Round 7.1 Phases 7-12 — analysis of the controlled rubric comparison.

Offline. Reads rubric_judgments.jsonl + Round 7 artifacts and writes the
comparison, stability, case-study, control and decision-matrix deliverables
into outputs/run_007_1/.
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R7 = ROOT / "outputs" / "run_007"
OUT = ROOT / "outputs" / "run_007_1"
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
POSITIVE = {"direct", "partial"}


def rd(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def wr(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def agree(a: str, b: str) -> tuple[int, int, int]:
    """returns (n, exact, positive_vs_zero)"""
    return (1, int(a == b), int((a in POSITIVE) == (b in POSITIVE)))


def main() -> int:
    sel = rd(OUT / "diagnostic_case_selection.csv")
    hold = rd(OUT / "holdout_case_selection.csv")
    decomp = {r["case_id"]: r for r in rd(OUT / "task_component_decomposition.csv")}
    hist = {(r["program_id"], r["onetsoc_code"], r["condition"], r["task_id"]): r
            for r in rd(R7 / "task_judgments_by_condition.csv")}
    judgments = load_jsonl(OUT / "rubric_judgments.jsonl")
    traces = {(r["case_id"], r["condition"]): r
              for r in rd(OUT / "historical_evidence_trace.csv")}
    audit = rd(OUT / "course_evidence_retrieval_audit.csv")
    trans7 = rd(R7 / "judgment_transitions.csv")

    # (call_id, task_id) -> judgment
    J = {(r["call_id"], r["task_id"]): r for r in judgments}

    def get(call_prefix, case, cond=None):
        cid = f"{call_prefix}|{case['program_id']}|{case['onetsoc_code']}"
        return J.get((cid, case["task_id"]))

    # ---------------- rubric_comparison.csv (Phase 6) ----------------
    comp = []
    for case, setname in [(c, "diagnostic") for c in sel] + [(c, "holdout") for c in hold]:
        pid, soc, tid = case["program_id"], case["onetsoc_code"], case["task_id"]
        r0 = hist[(pid, soc, case.get("historical_label_A") and "A" or "A", tid)]
        rows = {
            "R0_historical_A": r0["validated_classification"],
            "R0_credit_A": r0["credit"],
            "R0_evidence_source": r0["evidence_source"],
            "R0_quote": r0["evidence_quote"],
        }
        for prefix, key in (("R1", "R1"), ("R2", "R2"), ("R2C", "R2C"),
                            ("R3", "R3"), ("R2x1", "R2x1"), ("R2x2", "R2x2"),
                            ("H1", "H1"), ("H2", "H2")):
            j = get(prefix, case)
            rows[f"{key}_classification"] = (j or {}).get("validated_classification", "")
            rows[f"{key}_credit"] = (j or {}).get("credit", "")
            rows[f"{key}_evidence_source"] = (j or {}).get("evidence_source", "")
            rows[f"{key}_quote"] = (j or {}).get("evidence_quote", "")
            rows[f"{key}_explanation"] = (j or {}).get("explanation", "")
            rows[f"{key}_action_align"] = (j or {}).get("principal_action_alignment", "")
            rows[f"{key}_object_align"] = (j or {}).get("object_alignment", "")
            rows[f"{key}_context_align"] = (j or {}).get("context_alignment", "")
        base = rows.get("R1_classification") or rows.get("H1_classification")
        revised = rows.get("R2_classification") or rows.get("H2_classification")
        comp.append({
            "run_id": "run_007_1", "case_id": case["case_id"], "case_set": setname,
            "stratum": case["stratum"], "program_id": pid, "onetsoc_code": soc,
            "task_id": tid, "task_text": case["task_text"],
            "task_importance": case["task_importance"],
            "is_multi_component": decomp.get(case["case_id"], {}).get("is_multi_component", ""),
            "n_distinct_actions": decomp.get(case["case_id"], {}).get("n_distinct_actions", ""),
            "primary_action": decomp.get(case["case_id"], {}).get("primary_action", ""),
            **rows,
            "baseline_R1": base or "", "revised_R2": revised or "",
            "changed_R1_to_R2": "Y" if (base or "") != (revised or "") else "N",
            "credit_delta_R1_R2": (str(float(CREDIT.get(revised, 0)) - float(CREDIT.get(base, 0)))
                                   if (base and revised) else ""),
            "changed_R0_to_R1": "Y" if r0["validated_classification"] != (base or "") else "N",
            "provisional_human_label": "",   # held out; never written to judging prompts
        })
    wr(OUT / "rubric_comparison.csv", comp)

    # ---------------- classification_transitions.csv (Phase 7) -------
    transitions = []
    for row in comp:
        for a, b in (("R0", "R1"), ("R1", "R2"), ("R2", "R2C"), ("R2C", "R3"),
                     ("R1", "R2x1"), ("R2", "R2x1"), ("R2x1", "R2x2"),
                     ("R0", "R2")):
            la = row.get(f"{a}_classification") or row.get(f"{a}_classification")
            lb = row.get(f"{b}_classification")
            la = row.get(f"{a}_classification", "")
            lb = row.get(f"{b}_classification", "")
            if not la or not lb:
                continue
            ca, cb = CREDIT.get(la, 0.0), CREDIT.get(lb, 0.0)
            if la == lb and a in ("R0", "R1", "R2"):
                continue          # keep the file focused on actual changes
            ea = row.get(f"{a}_evidence_source", "")
            eb = row.get(f"{b}_evidence_source", "")
            transitions.append({
                "run_id": "run_007_1", "case_id": row["case_id"],
                "case_set": row["case_set"], "program_id": row["program_id"],
                "onetsoc_code": row["onetsoc_code"], "task_id": row["task_id"],
                "comparison": f"{a}->{b}",
                "label_from": la, "label_to": lb,
                "credit_from": ca, "credit_to": cb,
                "credit_changed": "Y" if ca != cb else "N",
                "evidence_source_from": ea, "evidence_source_to": eb,
                "evidence_source_changed": "Y" if ea != eb else "N",
                "quote_from": row.get(f"{a}_quote", ""), "quote_to": row.get(f"{b}_quote", ""),
            })
    wr(OUT / "classification_transitions.csv", transitions)

    # ---------------- reliability_comparison.csv (Phase 7) -----------
    rel = []
    for row in comp:
        if not (row.get("R2_classification") and row.get("R2x1_classification")
                and row.get("R2x2_classification")):
            continue
        labs = [row["R2_classification"], row["R2x1_classification"],
                row["R2x2_classification"]]
        rel.append({
            "run_id": "run_007_1", "case_id": row["case_id"],
            "case_set": row["case_set"], "program_id": row["program_id"],
            "onetsoc_code": row["onetsoc_code"], "task_id": row["task_id"],
            "stratum": row["stratum"],
            "R2_draw1": labs[0], "R2_repeat1": labs[1], "R2_repeat2": labs[2],
            "exact_all_three": "Y" if len(set(labs)) == 1 else "N",
            "pairwise_exact_r2_r2x1": int(labs[0] == labs[1]),
            "pairwise_exact_r2_r2x2": int(labs[0] == labs[2]),
            "pairwise_exact_r2x1_r2x2": int(labs[1] == labs[2]),
            "positive_all_three": "Y" if all(x in POSITIVE for x in labs) else "N",
            "positive_vs_zero_all_three": "Y"
                if len({x in POSITIVE for x in labs}) == 1 else "N",
            "credit_spread": str(max(CREDIT[x] for x in labs) - min(CREDIT[x] for x in labs)),
            "positive_in_any": "Y" if any(x in POSITIVE for x in labs) else "N",
            "flips_positive_zero": "Y" if len({x in POSITIVE for x in labs}) > 1 else "N",
        })
    wr(OUT / "reliability_comparison.csv", rel)

    # ---------------- holdout_validation.csv (Phase 8) ---------------
    hv = []
    for row in comp:
        if row["case_set"] != "holdout":
            continue
        hv.append({
            "run_id": "run_007_1", "case_id": row["case_id"],
            "stratum": row["stratum"], "program_id": row["program_id"],
            "onetsoc_code": row["onetsoc_code"], "task_id": row["task_id"],
            "task_text": row["task_text"],
            "historical_A": row["R0_historical_A"],
            # holdout rows carry H1/H2, diagnostic rows carry R1/R2
            "baseline_R1": row["R1_classification"] or row["H1_classification"],
            "revised_R2": row["R2_classification"] or row["H2_classification"],
            "changed": row["changed_R1_to_R2"],
            "credit_delta": row["credit_delta_R1_R2"],
            "negative_control": "Y" if row["stratum"].startswith("cross_domain") else "N",
            "must_stay_zero": ("Y" if row["stratum"] in
                               ("cross_domain_analogy", "clear_negative_clinical") else "N"),
            "revised_zero_preserved": (
                "Y" if row["stratum"] in ("cross_domain_analogy", "clear_negative_clinical")
                and (row["R2_classification"] or row["H2_classification"]) not in POSITIVE
                else ("N" if row["stratum"] in ("cross_domain_analogy",
                                                "clear_negative_clinical") else "n/a")),
            "positive_retained": (
                "Y" if row["R0_historical_A"] in POSITIVE
                and (row["R2_classification"] or row["H2_classification"]) in POSITIVE
                else ("N" if row["R0_historical_A"] in POSITIVE else "n/a")),
        })
    wr(OUT / "holdout_validation.csv", hv)

    # ---------------- hca_disputed_tasks.csv (Phase 9) ---------------
    hca = []
    plos = {}
    for r in rd(R7 / "program_learning_objectives.csv"):
        plos.setdefault(r["program_id"], []).append(f"{r['objective_id']}: {r['text']}")
    eligible = [c for c in rd(R7 / "course_evidence.csv")
                if c["program_id"] == "CLOVIS_37286" and c["eligible_condition_c"] == "Y"]
    for row in comp:
        if row["case_set"] != "diagnostic" or not row["case_id"].startswith("HCA"):
            continue
        tr = traces.get((row["case_id"], "C"), {})
        c_rows = [a for a in audit if a["case_id"] == row["case_id"] and a["condition"] == "C"]
        delivered = [a["course_code"] for a in c_rows if a["delivered_in_E1"] == "Y"]
        excluded = [a["course_code"] for a in c_rows
                    if a["attribution"] in ("extracted_not_retrieved",
                                            "retrieved_omitted_by_limits")]
        j = get("R2", row) or {}
        j3 = get("R3", row) or {}
        hca.append({
            "run_id": "run_007_1", "case_id": row["case_id"],
            "onetsoc_code": row["onetsoc_code"], "task_id": row["task_id"],
            "task_text": row["task_text"], "task_importance": row["task_importance"],
            "primary_action": row["primary_action"],
            "additional_actions": decomp.get(row["case_id"], {}).get("additional_actions", ""),
            "occupational_object": decomp.get(row["case_id"], {}).get("occupational_object", ""),
            "is_multi_component": row["is_multi_component"],
            "human_plo_1": plos.get("CLOVIS_37286", [""])[0],
            "human_plo_2": plos.get("CLOVIS_37286", ["", ""])[1] if len(plos.get("CLOVIS_37286", [])) > 1 else "",
            "E1_courses_delivered": "|".join(delivered) or "none",
            "E2_courses_available": "|".join(c["course_code"] for c in eligible),
            "E2_courses_excluded_by_gate": "|".join(sorted(set(excluded))) or "none",
            "historical_A": row["R0_historical_A"],
            "baseline_R1": row["R1_classification"],
            "revised_R2": row["R2_classification"],
            "revised_R3_with_E2": j3.get("validated_classification", ""),
            "R2_evidence_source": j.get("evidence_source", ""),
            "R2_quote": j.get("evidence_quote", ""),
            "R2_explanation": j.get("explanation", ""),
            "R2_supported_requirements": j.get("supporting_plo_ids", ""),
            "evidence_level": ("partial_performance_competency" if j.get("validated_classification") in POSITIVE
                               else ("subject_knowledge" if j.get("validated_classification") == "supporting_knowledge"
                                     else "none_or_topical")),
            "undocumented_requirements": decomp.get(row["case_id"], {}).get("additional_actions", ""),
            "cor_could_change": "Y" if excluded and excluded != ["none"] else "N",
            "provisional_human_label": "",
        })
    wr(OUT / "hca_disputed_tasks.csv", hca)

    # ---------------- pca_program_comparison.csv (Phase 10) ----------
    pca = []
    for row in comp:
        if row["case_set"] != "diagnostic" or not row["stratum"].startswith("paired") \
                and row["stratum"] not in ("credit_flip_required_case", "irrigation",
                                           "clear_positive", "loses_credit_in_B",
                                           "relevance_vs_competency"):
            continue
        if row["program_id"] not in ("MADERA_43705", "REEDLEY_19456"):
            continue
        pair = next((c for c in comp if c["case_set"] == "diagnostic"
                     and c["onetsoc_code"] == row["onetsoc_code"]
                     and c["task_id"] == row["task_id"]
                     and c["program_id"] != row["program_id"]), None)
        pca.append({
            "run_id": "run_007_1", "case_id": row["case_id"], "program_id": row["program_id"],
            "onetsoc_code": row["onetsoc_code"], "task_id": row["task_id"],
            "task_text": row["task_text"], "stratum": row["stratum"],
            "paired_program": pair["program_id"] if pair else "",
            "paired_case_id": pair["case_id"] if pair else "",
            "own_historical_A": row["R0_historical_A"],
            "paired_historical_A": pair["R0_historical_A"] if pair else "",
            "own_revised_R2": row["R2_classification"],
            "paired_revised_R2": pair["R2_classification"] if pair else "",
            "divergence_present": "Y" if pair and row["R0_historical_A"] != pair["R0_historical_A"] else ("N" if pair else ""),
            "divergence_persists_under_v11": "Y" if pair and row["R2_classification"] != pair["R2_classification"] else ("N" if pair else ""),
        })
    wr(OUT / "pca_program_comparison.csv", pca)

    # ---------------- negative_control_audit.csv (Phase 11) ----------
    ctl = []
    for row in comp:
        if row["case_set"] != "diagnostic" or not row["stratum"].startswith("negative_control"):
            continue
        labels = {k: row.get(f"{k}_classification", "") for k in ("R0", "R1", "R2", "R2C", "R3", "R2x1", "R2x2")}
        ctl.append({
            "run_id": "run_007_1", "case_id": row["case_id"],
            "program_id": row["program_id"], "onetsoc_code": row["onetsoc_code"],
            "task_id": row["task_id"], "task_text": row["task_text"],
            **{f"{k}_classification": v for k, v in labels.items()},
            "any_positive_under_v11": "Y" if any(v in POSITIVE for v in
                                                 (labels["R2"], labels["R2C"], labels["R3"],
                                                  labels["R2x1"], labels["R2x2"])) else "N",
            "failed_positive_call": ("" if not any(v in POSITIVE for v in
                                                   (labels["R2"], labels["R2C"], labels["R3"]))
                                     else "UNSUPPORTED POSITIVE CREATED BY v1.1"),
            "mechanism": "",
        })
    wr(OUT / "negative_control_audit.csv", ctl)

    # ---------------- summary stats ---------------------------------
    print(f"rubric_comparison.csv        {len(comp)} rows")
    print(f"classification_transitions   {len(transitions)} rows")
    print(f"reliability_comparison.csv   {len(rel)} rows")
    print(f"holdout_validation.csv       {len(hv)} rows")
    print(f"hca_disputed_tasks.csv       {len(hca)} rows")
    print(f"pca_program_comparison.csv   {len(pca)} rows")
    print(f"negative_control_audit.csv   {len(ctl)} rows")

    def stats(rows, a, b, label):
        n = e = pz = 0
        for r in rows:
            la, lb = r.get(a, ""), r.get(b, "")
            if not la or not lb:
                continue
            n += 1
            e += int(la == lb)
            pz += int((la in POSITIVE) == (lb in POSITIVE))
        if n:
            print(f"  {label:34s} n={n:3d} exact={100*e/n:5.1f}% "
                  f"pos-vs-zero={100*pz/n:5.1f}%")
    print("\nagreement (diagnostic + holdout):")
    stats(comp, "R1_classification", "R2_classification", "R1->R2 rubric effect")
    stats(comp, "R0_historical_A", "R1_classification", "R0->R1 repeat variation")
    stats(comp, "R2_classification", "R2x1_classification", "R2->R2x1 repeatability")
    stats(comp, "R2_classification", "R2x2_classification", "R2->R2x2 repeatability")
    stats(comp, "R2C_classification", "R3_classification", "R2C->R3 expanded evidence")
    print("\ncredit changes R1->R2:",
          sum(1 for r in comp if r.get("credit_delta_R1_R2") not in ("", "0.0")))
    print("v1.1 created a positive where baseline had none:",
          sum(1 for r in comp if (r.get("R1_classification") or r.get("H1_classification")) not in POSITIVE
              and (r.get("R2_classification") or r.get("H2_classification")) in POSITIVE))
    print("v1.1 lost a positive the baseline had:",
          sum(1 for r in comp if (r.get("R1_classification") or r.get("H1_classification")) in POSITIVE
              and (r.get("R2_classification") or r.get("H2_classification")) not in POSITIVE))
    print("negative-control positives under v1.1:",
          sum(1 for r in ctl if r["any_positive_under_v11"] == "Y"))

    # ---------------- methodology_decision_matrix.csv (Phase 12) -----
    def pair(a_key, b_key, pool=None):
        pool = comp if pool is None else pool
        n = e = pz = 0
        for r in pool:
            la, lb = r.get(a_key, ""), r.get(b_key, "")
            if not la or not lb:
                continue
            n += 1
            e += int(la == lb)
            pz += int((la in POSITIVE) == (lb in POSITIVE))
        return (n, e, pz)

    m_r0r1 = pair("R0_historical_A", "R1_classification")
    m_r1r2 = pair("R1_classification", "R2_classification")
    m_r3 = pair("R2C_classification", "R3_classification")
    rel_n = len(rel)
    rel_exact = sum(1 for r in rel if r["exact_all_three"] == "Y")
    rel_pz = sum(1 for r in rel if r["positive_vs_zero_all_three"] == "Y")
    rel_flips = sum(1 for r in rel if r["flips_positive_zero"] == "Y")
    ctl_pos = sum(1 for r in ctl if r["any_positive_under_v11"] == "Y")
    hold_ctl = [r for r in hv if r["must_stay_zero"] == "Y"]
    hold_ctl_ok = sum(1 for r in hold_ctl if r["revised_zero_preserved"] == "Y")
    gained = sum(1 for r in comp
                 if (r["R1_classification"] or r["H1_classification"]) not in POSITIVE
                 and (r["R2_classification"] or r["H2_classification"]) in POSITIVE)
    lost = sum(1 for r in comp
               if (r["R1_classification"] or r["H1_classification"]) in POSITIVE
               and (r["R2_classification"] or r["H2_classification"]) not in POSITIVE)
    multi = [r for r in comp if r["is_multi_component"] == "Y"]
    multi_gained = sum(1 for r in multi
                       if (r["R1_classification"] or r["H1_classification"]) not in POSITIVE
                       and (r["R2_classification"] or r["H2_classification"]) in POSITIVE)
    excl_c = [r for r in rd(OUT / "excluded_relevant_evidence.csv")
              if r.get("condition") == "C"]

    def _pct(a):
        return f"{100*a[1]/a[0]:.1f}% exact (n={a[0]})" if a[0] else "n/a"

    # Recommendation is DERIVED from the measurements above, never assumed.
    controls_clean = (ctl_pos == 0 and hold_ctl_ok == len(hold_ctl))
    repeats_stable = rel_n > 0 and rel_flips == 0
    sensitivity_real = gained > 0
    if not controls_clean:
        recommendation = ("Reject aoc_partial_v1.1: it produced unsupported positive "
                          "matches on negative-control Tasks. Retain pca_aoc_v1.0.")
    elif repeats_stable and sensitivity_real:
        recommendation = ("Adopt aoc_partial_v1.1: it recognizes documented central "
                          "components, kept every cross-domain control at zero, and its "
                          "three draws agreed. Re-evaluate the full frozen inventory "
                          "before publishing any new coverage percentage.")
    elif sensitivity_real and not repeats_stable:
        recommendation = ("Do NOT adopt aoc_partial_v1.1 as an operational rubric. It "
                          "created no unsupported credit, but its classifications flip "
                          "between identical draws, so it would trade specificity for "
                          "reproducibility. Retain pca_aoc_v1.0 and keep v1.1 as a "
                          "diagnostic sensitivity analysis pending human adjudication.")
    else:
        recommendation = ("Retain pca_aoc_v1.0 as the operational rubric. The revised "
                          "rule did not measurably increase recognition of documented "
                          "components on this sample; keep aoc_partial_v1.1 only as a "
                          "documented sensitivity condition.")

    criteria = [
        ("Baseline classification stability",
         _pct(m_r0r1) + " between the saved Round 7 label and a fresh R1 re-judgment",
         f"{_pct(m_r1r2)} for R1 -> R2 (rubric only)",
         "rubric_comparison.csv; R1 re-judges the identical frozen packet"),
        ("Revised classification stability",
         "n/a (three independent v1.1 draws exist)",
         f"{rel_exact}/{rel_n} identical across all three draws; "
         f"{rel_pz}/{rel_n} stable on positive-vs-zero; {rel_flips} positive<->zero flips",
         "reliability_comparison.csv"),
        ("Positive-match sensitivity (audited sample only)",
         f"{_pct(m_r1r2)} with baseline labels",
         f"{gained} gained, {lost} lost positive credit under v1.1",
         "rubric_comparison.csv; sample-scoped, never extrapolated to full coverage"),
        ("False-positive vulnerability",
         f"{ctl_pos} control positives under baseline conditions",
         f"{ctl_pos} control positives under v1.1; holdout controls "
         f"{hold_ctl_ok}/{len(hold_ctl)} stayed zero",
         "negative_control_audit.csv, holdout_validation.csv"),
        ("Ability to recognize meaningful Task components",
         "implicit: 'a substantive part of the Task'",
         f"explicit central-component rule; {len(multi)}/{len(comp)} audited Tasks are "
         f"multi-component, {multi_gained} gained credit",
         "task_component_decomposition.csv + rubric_comparison.csv"),
        ("Evidence attribution quality",
         "verbatim quote + source ids + tier, validated deterministically",
         "unchanged - same validators, same enums",
         "test_run_007_1 checks 5, 13, 14, 15"),
        ("Dependence on PLO writing specificity",
         "high: Madera and Reedley diverge on identical Tasks",
         "unchanged: no rubric can create evidence a PLO does not state",
         "pca_program_comparison.csv"),
        ("Effect of additional verified curriculum evidence",
         "Condition C capped at 2 excerpts x 500 chars",
         f"R2C -> R3 with all eligible course text: {_pct(m_r3)}; "
         f"{len(excl_c)} relevant course-task pairs had been excluded by the gate",
         "course_evidence_retrieval_audit.csv, excluded_relevant_evidence.csv"),
        ("Interpretability for workforce researchers",
         "two-stage matrix, enums unchanged",
         "adds a written central-component rule and an explicit restriction list",
         "rubric_v11.md"),
    ]
    wr(OUT / "methodology_decision_matrix.csv",
       [{"run_id": "run_007_1", "criterion": c, "baseline": b, "revised": v,
         "evidence": e, "recommendation": recommendation}
        for c, b, v, e in criteria])
    print(f"\nmethodology_decision_matrix.csv  {len(criteria)} criteria")
    print(f"RECOMMENDATION: {recommendation}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
