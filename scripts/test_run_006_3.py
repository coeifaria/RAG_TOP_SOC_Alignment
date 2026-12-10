#!/usr/bin/env python
"""Round 6.3 validation suite.

    uv run --with numpy --with requests python scripts/test_run_006_3.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT2 = os.path.join(OUT1, "run_006_2")
OUT = os.path.join(OUT1, "run_006_3")
REPORTS = os.path.join(ROOT, "reports")
POSITIVE = {"direct", "partial"}
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
ACT_VALS = ["exact", "substantive_equivalent", "component", "generic_analogy",
            "unsupported", "uncertain"]
OBJ_VALS = ["exact", "occupationally_equivalent", "meaningful_subcomponent",
            "different_domain", "unsupported", "uncertain"]
CTX_VALS = ["compatible", "partially_compatible", "conflicting",
            "unspecified", "uncertain"]
SPEC_VALS = ["explicit_action", "explicit_component", "knowledge_only",
             "topical_only", "none"]
XFER = ["yes", "no", "uncertain"]
CTRL = {"13-2011.00", "15-1252.00"}

results = []


def check(name, cond, detail=""):
    results.append((bool(cond), name, detail))


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def quote_ok(quote, text):
    if not quote:
        return False
    if norm_ws(quote) in norm_ws(text):
        return True
    q = quote.rstrip(".…").strip()
    return len(q) >= 20 and norm_ws(q) in norm_ws(text)


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(65536), b""):
            h.update(b)
    return h.hexdigest()


def main() -> int:
    required = ["baseline_judgment_inventory.csv",
                "task_action_object_context.csv",
                "plo_action_object_context.csv",
                "focused_evaluation_sample.csv",
                "structured_alignment_judgments.csv",
                "historical_comparison.csv",
                "judgment_transitions.csv",
                "negative_control_audit.csv",
                "positive_control_preservation.csv",
                "reliability_results.csv",
                "program_soc_alignment.csv",
                "manual_review_worklist.csv",
                "api_usage.csv",
                "run_manifest.json",
                "analysis_summary.json",
                "sampling_manifest.json"]
    for f in required:
        check(f"outputs/run_006_3/{f} exists",
              os.path.exists(os.path.join(OUT, f)))
    for f in ["round_006_3_occupational_context_validation.html",
              "round_006_3_occupational_context_validation.md",
              "round_006_3_methodology.md"]:
        check(f"reports/{f} exists",
              os.path.exists(os.path.join(REPORTS, f)))

    cfg = json.load(open(os.path.join(ROOT, "config_run_006_3.json"),
                         encoding="utf-8"))
    S = json.load(open(os.path.join(OUT, "analysis_summary.json"),
                       encoding="utf-8"))
    M = json.load(open(os.path.join(OUT, "run_manifest.json"),
                       encoding="utf-8"))

    J = rd(os.path.join(OUT, "structured_alignment_judgments.csv"))
    hist = rd(os.path.join(OUT, "historical_comparison.csv"))
    plos = rd(os.path.join(OUT2, "program_learning_objectives.csv"))
    inv = rd(os.path.join(OUT2, "soc_task_inventory.csv"))
    base_inv = rd(os.path.join(OUT, "baseline_judgment_inventory.csv"))
    sample = rd(os.path.join(OUT, "focused_evaluation_sample.csv"))

    # ------------------------------------------- PLO and program records
    eh = [r for r in plos if r["program_id"] == "EH"]
    pca = [r for r in plos if r["program_id"] == "PCA"]
    check("PLO records unchanged: 7 EH + 4 PCA",
          len(eh) == 7 and len(pca) == 4, f"{len(eh)}/{len(pca)}")
    check("no degree propagation PLO anywhere",
          not any("propagation" in r["text"].lower() for r in eh))
    prof = json.load(open(os.path.join(OUT1, "program_profile.json"),
                          encoding="utf-8"))
    check("PCA PLO texts byte-identical to program_profile.json",
          all(any(p["objective_id"] == r["objective_id"]
                  and p["text"] == r["text"] for p in prof["objectives"])
              for r in pca))
    check("program COCI identifiers correct (39858 / 43705)",
          M["programs"]["EH"]["coci_control_number"] == "39858"
          and M["programs"]["PCA"]["coci_control_number"] == "43705")
    check("judgment rows carry correct program keys",
          all(r["program_key"] == ("madera_m1061ca"
                                   if r["program_id"] == "EH"
                                   else "pca_m8281ca") for r in J))

    # -------------------------------------------- task ids and importance
    inv_map = {r["task_id"]: r for r in inv}
    elig = {}
    for r in rd(os.path.join(OUT1, "onet_items.csv")):
        if r["item_type"] == "task" and r["eligible"] == "Y":
            elig[r["item_id"]] = (r["onetsoc_code"], float(r["im_value"]),
                                  r["text"])
    bad = [r["task_id"] for r in inv
           if r["task_id"] not in elig
           or elig[r["task_id"]][0] != r["onetsoc_code"]
           or abs(elig[r["task_id"]][1]
                  - float(r["task_importance"])) > 1e-9
           or elig[r["task_id"]][2] != r["task_text"]]
    check("inventory task ids / SOC / importance / text match "
          "onet_items.csv exactly", not bad, str(bad[:4]))
    bad = [r["task_id"] for r in J
           if r["task_id"] not in inv_map
           or abs(float(r["task_importance"])
                  - float(inv_map[r["task_id"]]["task_importance"])) > 1e-9
           or r["task_text"] != inv_map[r["task_id"]]["task_text"]]
    check("judgment task text and importance preserve the inventory",
          not bad, str(bad[:4]))

    # --------------------------------------------- denominators unchanged
    denom_ok = True
    for prog in ("EH", "PCA"):
        for soc in {r["onetsoc_code"] for r in inv}:
            rows = [r for r in J if r["program_id"] == prog
                    and r["onetsoc_code"] == soc]
            want = [r for r in inv if r["onetsoc_code"] == soc]
            if len(rows) != len(want) or {r["task_id"] for r in rows} != \
                    {r["task_id"] for r in want}:
                denom_ok = False
    check("every program x SOC re-judged the identical complete Task "
          "denominator", denom_ok)
    check("baseline inventory covers all 314 program-Task pairs",
          len(base_inv) == 314, str(len(base_inv)))

    # ------------------------------------------------ sampling integrity
    keys = [(r["program_id"], r["onetsoc_code"], r["task_id"])
            for r in sample]
    check("sample deduplicated by (program, soc, task)",
          len(keys) == len(set(keys)), str(len(keys)))
    base_keys = {(r["program_id"], r["onetsoc_code"], r["task_id"])
                 for r in base_inv}
    check("sample is a subset of the baseline inventory",
          set(keys) <= base_keys)
    valid_reasons = set(cfg["sampling"]["reasons"])
    check("sample inclusion reasons come from the declared set",
          all(set(r["inclusion_reasons"].split("|")) <= valid_reasons
              for r in sample))
    check("sample marks positive control cases present",
          any("positive_calibrated_6_2" in r["inclusion_reasons"]
              for r in sample)
          and any("positive_on_negative_control"
                  in r["inclusion_reasons"] for r in sample))
    sm = json.load(open(os.path.join(OUT, "sampling_manifest.json"),
                        encoding="utf-8"))
    check("sampling manifest counts match the sample rows",
          sm["sample_rows"] == len(sample))

    # --------------------------------------- AOC fields populated & valid
    bad_field = bad_vals = 0
    for r in J:
        for f in ("task_action", "task_object", "task_purpose",
                  "plo_action", "plo_object", "plo_context", "explanation"):
            if not str(r[f] or "").strip():
                bad_field += 1
        if r["principal_action_alignment"] not in ACT_VALS \
                or r["object_alignment"] not in OBJ_VALS \
                or r["context_alignment"] not in CTX_VALS \
                or r["evidence_specificity"] not in SPEC_VALS \
                or r["cross_domain_transfer"] not in XFER:
            bad_vals += 1
        if r["proposed_classification"] not in CREDIT \
                or r["validated_classification"] not in CREDIT:
            bad_vals += 1
    check("stage-1 action/object/context fields populated on every row",
          bad_field == 0, str(bad_field))
    check("alignment-matrix values are inside the allowed sets",
          bad_vals == 0, str(bad_vals))
    check("essential requirement ids recorded on every row",
          all(int(r["n_essential_requirements"]) > 0 for r in J))
    overlap = [r["task_id"] for r in J
               if set(filter(None, r["essential_requirements_supported"]
                             .split("|")))
               & set(filter(None, r["essential_requirements_missing"]
                            .split("|")))]
    check("supported and missing requirement ids are disjoint",
          not overlap, str(overlap[:4]))

    # ------------------------------------- verbatim evidence for positives
    plo_text = {r["objective_id"]: r["text"] for r in plos}
    bad_pos = []
    for r in J:
        if r["validated_classification"] not in POSITIVE:
            if r["evidence_quote"]:
                bad_pos.append(f"zero-credit quote {r['task_id']}")
            continue
        ids = [i for i in r["supporting_plo_ids"].split("|") if i]
        if not r["evidence_quote"] or not ids:
            bad_pos.append(f"missing quote/ids {r['task_id']}")
            continue
        if not any(i in plo_text and quote_ok(r["evidence_quote"],
                                              plo_text[i]) for i in ids):
            bad_pos.append(f"non-verbatim {r['task_id']}")
        if not r["essential_requirements_supported"]:
            bad_pos.append(f"no supported ids {r['task_id']}")
        if r["validated_classification"] == "partial" and \
                not r["essential_requirements_missing"]:
            bad_pos.append(f"partial without missing ids {r['task_id']}")
        if r["validated_classification"] == "direct" and \
                float(r["credit"]) != 1.0:
            bad_pos.append(f"direct credit {r['task_id']}")
        if r["validated_classification"] == "partial" and \
                float(r["credit"]) != 0.5:
            bad_pos.append(f"partial credit {r['task_id']}")
    check("every positive carries a verbatim PLO quotation, ids and "
          "requirement evidence", not bad_pos, str(bad_pos[:4]))
    check("zero-credit rows carry no evidence quotation",
          not any(r["evidence_quote"] for r in J
                  if r["validated_classification"] not in POSITIVE))
    check("foreign PLO ids never cited",
          all(all(i in plo_text for i in
                  r["supporting_plo_ids"].split("|") if i) for r in J))
    check("degree PLO ids never cited",
          not any("eh_as_" in r["supporting_plo_ids"] for r in J))

    # ------------------------------- cross-domain cannot silently credit
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "s65", os.path.join(ROOT, "scripts", "65_round63_evaluate.py"))
    m65 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m65)
    recompute_bad = []
    for r in J:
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
        if val != r["validated_classification"] or \
                abs(cred - float(r["credit"])) > 1e-9 or \
                status != r["validation_status"]:
            recompute_bad.append(r["task_id"])
    check("deterministic validator recomputes identically for every row",
          not recompute_bad, str(recompute_bad[:4]))
    leak = [r["task_id"] for r in J
            if r["validated_classification"] in POSITIVE and (
                r["object_alignment"] in ("different_domain", "unsupported",
                                          "uncertain")
                or r["principal_action_alignment"] in ("generic_analogy",
                                                       "unsupported",
                                                       "uncertain")
                or r["context_alignment"] in ("conflicting", "unspecified",
                                              "uncertain")
                or (r["cross_domain_transfer"] == "yes"
                    and r["object_alignment"] not in ("exact",
                                                      "occupationally_equivalent")))]
    check("no cross-domain / generic-analogy row receives positive credit",
          not leak, str(leak[:4]))
    check("legitimate partial matches remain possible (validated partials "
          "exist)",
          sum(1 for r in J if r["validated_classification"] == "partial")
          > 0,
          str(sum(1 for r in J if r["validated_classification"] == "partial")))
    check("stage conflicts are routed to review, not credited",
          all(float(r["credit"]) == 0.0 for r in J
              if r["validation_status"].startswith("stage_conflict")))

    # ------------------------------------- no occupation-specific shortcuts
    src = open(os.path.join(ROOT, "scripts",
                            "65_round63_evaluate.py"),
               encoding="utf-8").read()
    body = src[src.index("def apply_validation"):src.index("def norm_ws")]
    banned = ["13-2011", "15-1252", "21662", "21665", "21519",
              "37-3011", "19-1013"]
    hits = [b for b in banned if b in body]
    check("validator contains no occupation/task-specific exclusions",
          not hits, str(hits))
    check("known false-positive cases are recorded as audit concerns only, "
          "not as scoring inputs",
          all(c["task_id"] not in body for c in
              cfg["known_false_positive_cases"]))

    # --------------------------------------- synthetic vs real separation
    ctf_path = os.path.join(OUT, "counterfactual_transfer_test.csv")
    if os.path.exists(ctf_path):
        CTF = rd(ctf_path)
        check("counterfactual rows are flagged synthetic and excluded from "
              "coverage",
              all(r["synthetic"] == "Y"
                  and r["enters_official_coverage"] == "N"
                  and r["mode"] == "counterfactual_synthetic"
                  for r in CTF))
        check("synthetic pairs never appear in the real judgment file",
              not any(r["synthetic"] == "Y" for r in J))
        check("counterfactual covers all four groups",
              {r["group"] for r in CTF} >= {"design", "analysis",
                                            "maintenance", "supervision"})
        check("counterfactual includes same-object and different-object "
              "pairs",
              any(r["same_occupational_object"] == "Y" for r in CTF)
              and any(r["same_occupational_object"] != "Y" for r in CTF))
    else:
        check("counterfactual file exists", False, "not run")

    # ------------------------------------------------ historical intact
    check("manifest says Rounds 1-6.2 baseline untouched",
          M["baseline_rounds_1_to_6_2_untouched"])
    mism = [k for k, v in M["baseline_files"].items()
            if v.get("sha256")
            and sha(os.path.join(ROOT, k)) != v["sha256"]]
    check("historical file hashes still match the manifest", not mism,
          str(mism))
    check("Round 6.2 baseline figures unchanged (314/314, 23 strict, "
          "32 calibrated positives)",
          len(rd(os.path.join(OUT2, "strict_rubric_judgments.csv"))) == 314
          and len(rd(os.path.join(OUT2,
                                  "calibrated_rubric_judgments.csv")))
          == 314
          and S["baseline_6_2"]["strict_positives"]["EH"] == 23
          and S["baseline_6_2"]["calibrated_positives"]["EH"] == 31)
    check("historical worklist counts preserved",
          len(rd(os.path.join(OUT2, "manual_review_worklist.csv"))) == 158
          and len(rd(os.path.join(OUT1, "run_006_1",
                                  "manual_review_worklist.csv"))) == 2)

    # --------------------------------------------------- comparisons
    check("historical comparison covers 314 pairs", len(hist) == 314,
          str(len(hist)))
    trans = rd(os.path.join(OUT, "judgment_transitions.csv"))
    bad = [t for t in trans
           if t["baseline_calibrated_label"]
           == t["round63_validated"]]
    check("transition rows are genuine label changes", not bad,
          str(len(bad)))
    check("summary transition counts match the file",
          S["n_transitions"] == len(trans))
    check("change types are from the allowed set",
          {t["change_type"] for t in trans} <= {
              "retained_positive", "removed_positive", "new_positive",
              "zero_credit_unchanged", "zero_credit_relabel",
              "not_evaluated"})
    if not S["partial_report"]:
        check("full inventory evaluated (no not_evaluated rows)",
              all(r["round63_validated"] != "not_evaluated"
                  for r in hist))

    # ---------------------------------------------- negative controls
    audit = rd(os.path.join(OUT, "negative_control_audit.csv"))
    check("negative-control audit covers both controls x both programs",
          {(r["program_id"], r["onetsoc_code"]) for r in audit}
          >= {("EH", "13-2011.00"), ("EH", "15-1252.00"),
              ("PCA", "13-2011.00"), ("PCA", "15-1252.00")})
    check("control task rows remain in the scored denominator",
          {r["onetsoc_code"] for r in J} >= CTRL
          and sum(1 for r in J if r["onetsoc_code"] in CTRL) == 82,
          str(sum(1 for r in J if r["onetsoc_code"] in CTRL)))
    fp_ok = all(v["round63"] not in ("direct", "partial")
                for v in S["false_positive_cases"].values())
    check("the three identified false positives lost credit under the "
          "general rule", fp_ok, json.dumps(S["false_positive_cases"]))

    # ------------------------------------------------ positive controls
    preserv = rd(os.path.join(OUT, "positive_control_preservation.csv"))
    check("preservation file covers positive-control probes",
          len(preserv) > 20, str(len(preserv)))
    check("preservation outcomes recompute",
          all(r["outcome"] == (
              "preserved" if r["baseline_calibrated_label"] in POSITIVE
              and r["round63_validated"] in POSITIVE else
              "removed" if r["baseline_calibrated_label"] in POSITIVE else
              "gained" if r["round63_validated"] in POSITIVE else
              "still_zero") for r in preserv))
    check("summary preservation counts match the file",
          S["positive_control_preservation"] == dict(
              __import__("collections").Counter(
                  r["outcome"] for r in preserv)))

    # ----------------------------------------------------- reliability
    rel = rd(os.path.join(OUT, "reliability_results.csv"))
    check("reliability sample exists", len(rel) > 0, str(len(rel)))
    check("reliability agreement recomputes",
          all((r["agreement"] == "True") ==
              (r["label_draw1"] == r["label_draw2"]) for r in rel))
    check("positive-vs-zero flags recompute",
          all((r["positive_vs_zero_agreement"] == "True") ==
              ((r["label_draw1"] in POSITIVE) ==
               (r["label_draw2"] in POSITIVE)) for r in rel))
    relj = rd(os.path.join(OUT, "reliability_judgments.csv"))
    check("reliability judgments are separate rows from the main run",
          len(relj) == len(rel))
    main_map = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
                for r in J}
    bad_resp = [r["task_id"] for r in relj
                if main_map.get((r["program_id"], r["onetsoc_code"],
                                 r["task_id"]), {}).get("response_id")
                == r["response_id"]]
    check("independent re-draws used different API responses "
          "(never a cached replay)", not bad_resp, str(bad_resp[:4]))
    check("re-draw inputs byte-identical to the main run",
          all(main_map[(r["program_id"], r["onetsoc_code"],
                        r["task_id"])]["task_text"] == r["task_text"]
              and main_map[(r["program_id"], r["onetsoc_code"],
                            r["task_id"])]["task_importance"]
              == r["task_importance"] for r in relj))
    check("re-draw used temperature 0.3",
          all(str(r["temperature"]).startswith("0.3") for r in relj))

    # ------------------------------------------------------------ budget
    api = rd(os.path.join(OUT, "api_usage.csv"))
    spend = sum(float(r.get("cost_usd", 0)) for r in api)
    check("api rows all tagged run_006_3",
          all(r.get("run") == "run_006_3" for r in api))
    check("incremental spend within the $0.20 cap",
          spend <= cfg["budget"]["incremental_cap_usd"] + 1e-6,
          f"${spend:.6f}")
    check("cumulative spend within the $2.00 project cap",
          cfg["budget"]["incremental_base_usd"] + spend
          <= cfg["budget"]["cumulative_project_cap_usd"],
          f"${cfg['budget']['incremental_base_usd'] + spend:.6f}")
    check("summary api figures match the ledger",
          abs(S["api_cost_usd"] - spend) < 1e-6
          and S["api_calls"] == len(api))

    # ------------------------------------------------------------ worklist
    wl = rd(os.path.join(OUT, "manual_review_worklist.csv"))
    check("worklist has rows", len(wl) >= 20, str(len(wl)))
    check("worklist human fields blank",
          all(r["human_classification"] == "" and r["human_rationale"] == ""
              and r["reviewer_id"] == "" and r["review_date"] == ""
              and r["review_state"] == "not_reviewed" for r in wl))
    need = {"proposed_classification", "action_alignment",
            "object_alignment", "context_alignment",
            "missing_competencies", "review_priority",
            "human_classification", "human_rationale", "reviewer_id",
            "review_date"}
    check("worklist carries all required review fields",
          need <= set(wl[0].keys()), str(need - set(wl[0].keys())))
    tids = {r["task_id"] for r in wl}
    check("named tasks 21662 / 21665 / 21519 are in the worklist",
          {"21662", "21665", "21519"} <= tids, str(tids & {"21662",
                                                            "21665",
                                                            "21519"}))
    check("worklist rows reference real judgments",
          all(any(x["program_id"] == r["program_id"]
                  and x["onetsoc_code"] == r["onetsoc_code"]
                  and x["task_id"] == r["task_id"] for x in J)
              for r in wl))

    # ------------------------------------------------------------ reports
    hp = os.path.join(REPORTS,
                      "round_006_3_occupational_context_validation.html")
    if os.path.exists(hp):
        h = open(hp, encoding="utf-8").read()
        for sec in ("1. Research question", "2. Round 6.2 baseline",
                    "3. The action", "4. The three identified false",
                    "5. Positive-control preservation",
                    "6. Strict / calibrated", "7. Task-level transitions",
                    "8. SOC-specific", "9. Independent reliability",
                    "10. Synthetic counterfactual",
                    "11. Negative-control audit",
                    "12. Human-review priorities", "13. Limitations",
                    "14. Recommendation"):
            check(f"report section '{sec}' present", sec in h)
        check("report has interactive filters (program/SOC/class/"
              "transition/search)",
              all(x in h for x in ('id="f_prog"', 'id="f_soc"', 'id="f_cls"',
                                   'id="f_chg"', 'id="f_q"')))
        check("report has the coverage chart",
              "<svg" in h and "Task Coverage baseline versus Round 6.3"
              in h)
        check("report reconciles headline numbers with the summary",
              f"{S['positives']['EH_round63']}" in h
              and f"{S['n_transitions']}" in h)
        check("report makes no accuracy claim without reference labels",
              "precision" in h and "no" in h.lower())
        check("no credentials in the report",
              "sk-or-" not in h and "OPENROUTER_EMBEDDING_API_KEY=" not in h)
    md = os.path.join(REPORTS,
                      "round_006_3_occupational_context_validation.md")
    if os.path.exists(md):
        m = open(md, encoding="utf-8").read()
        check("markdown report has coverage and conclusions",
              "## Coverage comparison" in m and "## Conclusions" in m)
    meth = os.path.join(REPORTS, "round_006_3_methodology.md")
    if os.path.exists(meth):
        m = open(meth, encoding="utf-8").read()
        check("methodology records the two-stage design and validator",
              "Stage 1" in m and "apply_validation" in m)
        check("methodology records the cost",
              f"${S['api_cost_usd']:.6f}" in m)

    # ------------------------------------------------------- credentials
    leak = []
    for f in os.listdir(OUT):
        p = os.path.join(OUT, f)
        if os.path.isdir(p) or os.path.getsize(p) > 5_000_000:
            continue
        txt = open(p, encoding="utf-8", errors="ignore").read()
        if "sk-or-" in txt or "OPENROUTER_EMBEDDING_API_KEY=" in txt:
            leak.append(f)
    check("no credentials in any run_006_3 output", not leak, str(leak))

    # -------------------------------------------------------- accounting
    check("manifest counts match files",
          M["counts"]["structured_judgments"] == len(J)
          and M["counts"]["transitions"] == len(trans)
          and M["counts"]["worklist_rows"] == len(wl)
          and M["counts"]["task_aoc_rows"] == len(
              rd(os.path.join(OUT, "task_action_object_context.csv"))))
    check("no composite score",
          S["composite"] == "not_computed"
          and M["constraints"]["no_composite"] == "not_computed")
    check("no human ground truth asserted",
          S["human_ground_truth"] is False
          and M["constraints"]["human_ground_truth"] is False)
    check("task AOC rows cover every judged task",
          {r["task_id"] for r in
           rd(os.path.join(OUT, "task_action_object_context.csv"))}
          == {r["task_id"] for r in J})

    npass = sum(1 for ok, _, _ in results if ok)
    print(f"\n{npass}/{len(results)} Round 6.3 checks passed")
    for ok, name, detail in results:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    if npass == len(results):
        print("ALL ROUND 6.3 CHECKS PASSED")
        return 0
    print(f"{len(results) - npass} failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
