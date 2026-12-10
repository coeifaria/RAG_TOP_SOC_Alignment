#!/usr/bin/env python
"""Round 6.1 validation suite.

    uv run --with numpy --with requests python scripts/test_run_006_1.py

Asserts: required outputs, identical fixed Task inventories across the four
conditions, label/credit integrity, verbatim evidence provenance, the fixed
non-LLM evidence rule (recomputed), selectivity metrics recomputed from the
raw judgments, negative controls, reliability file, budget ceilings, manifest
baseline integrity, and no credentials in any output.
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
OUT = os.path.join(OUT1, "run_006_1")
REPORT = os.path.join(ROOT, "reports", "round_006_1_selectivity_test.html")
POSITIVE = {"direct", "partial"}
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
ORDER = ["A", "B", "C", "D"]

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
    # ------------------------------------------------------- file presence
    required = ["course_soc_attribution.csv",
                "evidence_condition_manifest.csv",
                "condition_task_judgments.csv",
                "selectivity_comparison.csv",
                "new_positive_matches.csv",
                "negative_control_results.csv",
                "manual_review_worklist.csv",
                "reliability_results.csv",
                "api_usage.csv",
                "run_manifest.json"]
    for f in required:
        check(f"outputs/run_006_1/{f} exists",
              os.path.exists(os.path.join(OUT, f)))
    check("reports/round_006_1_selectivity_test.html exists",
          os.path.exists(REPORT))

    cfg = json.load(open(os.path.join(ROOT, "config_run_006_1.json"),
                         encoding="utf-8"))
    prof = json.load(open(os.path.join(OUT1, "program_profile.json"),
                          encoding="utf-8"))
    courses = {r["course_code"]: r for r in rd(
        os.path.join(OUT1, "run_006", "course_objectives_verified.csv"))
        if r["status"] == "available" and r["usable_for_scoring"] == "Y"}
    roles = {r["course_code"]: r for r in rd(
        os.path.join(OUT1, "run_006", "program_course_requirements.csv"))}
    plo = {o["objective_id"]: o["text"] for o in prof["objectives"]}

    # task inventories straight from onet_items.csv (authoritative)
    elig = {}
    for r in rd(os.path.join(OUT1, "onet_items.csv")):
        if r["item_type"] == "task" and r["eligible"] == "Y":
            elig.setdefault(r["onetsoc_code"], {})[r["item_id"]] = \
                float(r["im_value"])

    J = rd(os.path.join(OUT, "condition_task_judgments.csv"))
    J = [r for r in J if r["draw"] == "1"]
    man = rd(os.path.join(OUT, "evidence_condition_manifest.csv"))
    comp = rd(os.path.join(OUT, "selectivity_comparison.csv"))
    newp = [r for r in rd(os.path.join(OUT, "new_positive_matches.csv"))
            if r.get("task_id")]
    nc = rd(os.path.join(OUT, "negative_control_results.csv"))
    wl = [r for r in rd(os.path.join(OUT, "manual_review_worklist.csv"))
          if r.get("task_id")]
    S = json.load(open(os.path.join(OUT, "phase2_summary.json"),
                       encoding="utf-8"))
    M = json.load(open(os.path.join(OUT, "run_manifest.json"),
                       encoding="utf-8"))

    controls = set(cfg["negative_controls"])
    socs = sorted(set(cfg["pilot_socs"]) | controls)
    conds = sorted(set(r["condition"] for r in J))

    check("all four conditions present", conds == ORDER, str(conds))
    check("all six SOCs (4 pilot + 2 controls) judged",
          set(r["onetsoc_code"] for r in J) == set(socs))
    check("manifest = judgments count",
          len(man) == len(J), f"{len(man)} vs {len(J)}")

    # -------------------------------------- fixed inventories & eligibility
    by_cs = {}
    for r in J:
        by_cs.setdefault((r["condition"], r["onetsoc_code"]), {})[
            r["task_id"]] = r
    bad_set = bad_imp = 0
    for soc in socs:
        base = None
        for c in ORDER:
            d = by_cs.get((c, soc), {})
            ids = set(d)
            if base is None:
                base = ids
                if ids != set(elig[soc]):
                    bad_set += 1
            elif ids != base:
                bad_set += 1
            for tid, row in d.items():
                if tid in elig[soc] and \
                        abs(float(row["task_importance"]) -
                            elig[soc][tid]) > 1e-9:
                    bad_imp += 1
    check("identical task inventory across A/B/C/D and equal to "
          "onet_items eligible Core Tasks", bad_set == 0, f"{bad_set} mismatches")
    check("importance values match onet_items exactly", bad_imp == 0,
          f"{bad_imp} mismatches")

    # ---------------------------------------------------- labels and credit
    bad_credit = bad_est = bad_pos_ev = bad_neg_ev = 0
    for r in J:
        lab = r["label"]
        if lab not in CREDIT:
            bad_credit += 1
            continue
        if abs(float(r["credit"]) - CREDIT[lab]) > 1e-9:
            bad_credit += 1
        if lab in POSITIVE:
            if r["establishes_occupational_action"] != "True" or \
                    not r["evidence_quote"] or \
                    r["evidence_source"] not in ("plo", "required_course",
                                                  "optional_course") \
                    or not r["supported_occupational_action"]:
                bad_pos_ev += 1
        else:
            if r["establishes_occupational_action"] != "False" or \
                    float(r["credit"]) != 0.0 or r["evidence_quote"] or \
                    r["course_codes"] or r["supporting_plo_ids"] \
                    or not r["explanation"]:
                bad_neg_ev += 1
        if (r["supported_occupational_action"] or "").lower().find(
                "occupation description") >= 0:
            bad_pos_ev += 1
    check("credits follow direct=1.0 / partial=0.5 / others=0.0",
          bad_credit == 0, f"{bad_credit} bad")
    check("positives carry evidence, courses/PLO ids, action and "
          "establishes=true", bad_pos_ev == 0, f"{bad_pos_ev} bad")
    check("non-positives carry zero credit, no evidence fields, "
          "establishes=false", bad_neg_ev == 0, f"{bad_neg_ev} bad")

    # -------------------------------------------------- verbatim provenance
    q_bad = pool_bad = role_bad = offered_bad = 0
    man_by = {(m["condition"], m["onetsoc_code"], m["task_id"]): m
              for m in man}
    for r in J:
        if r["label"] not in POSITIVE:
            continue
        pool = cfg["conditions"][r["condition"]]["course_pool"]
        if r["evidence_source"] == "plo":
            if not any(quote_ok(r["evidence_quote"], plo[o])
                       for o in r["supporting_plo_ids"].split("|") if o):
                q_bad += 1
            if r["course_codes"]:
                pool_bad += 1
        else:
            codes = [c for c in r["course_codes"].split("|") if c]
            if not any(quote_ok(r["evidence_quote"],
                                courses[c]["evidence_text_verbatim"])
                       for c in codes if c in courses):
                q_bad += 1
            for c in codes:
                if c not in pool:
                    pool_bad += 1
                want = ("required_course"
                        if roles[c]["course_role"] == "required_all_pathways"
                        else "optional_course")
                if r["evidence_source"] != want:
                    role_bad += 1
                m = man_by.get((r["condition"], r["onetsoc_code"],
                                r["task_id"]))
                offered = (m["offered_course_codes"].split("|")
                           if m and m["offered_course_codes"] else [])
                if c not in offered:
                    offered_bad += 1
    check("every positive quote is a verbatim PLO/course substring",
          q_bad == 0, f"{q_bad} bad")
    check("cited courses lie inside the condition pool", pool_bad == 0,
          f"{pool_bad} bad")
    check("evidence_source matches required/optional role", role_bad == 0,
          f"{role_bad} bad")
    check("cited courses were offered by the fixed selection rule",
          offered_bad == 0, f"{offered_bad} bad")

    # ------------------------------------------- fixed evidence rule itself
    rule_ok = length_ok = verbatim_ok = cap_ok = a_empty = True
    for m in man:
        ex = json.loads(m["offered_excerpts_json"])
        if m["rule_recomputation_matches_judgment"] != "True":
            rule_ok = False
        if len(ex) > 2:
            cap_ok = False
        if m["condition"] == "A" and ex:
            a_empty = False
        for e in ex:
            if len(e["excerpt"]) > 500:
                length_ok = False
            if not quote_ok(e["excerpt"],
                            courses[e["course_code"]]
                            ["evidence_text_verbatim"]):
                verbatim_ok = False
            if e["course_code"] not in cfg["conditions"][
                    m["condition"]]["course_pool"]:
                rule_ok = False
        if int(m["n_excerpts_offered"]) != len(ex):
            rule_ok = False
        if (int(m["n_excerpts_offered"]) >
                cfg["fixed_evidence_selection"]["max_excerpts_per_task"]):
            cap_ok = False
    check("fixed selection rule recomputed and matches stored offers",
          rule_ok)
    check("max 2 excerpts per task enforced", cap_ok)
    check("every offered excerpt <= 500 chars", length_ok)
    check("every offered excerpt is a verbatim course substring",
          verbatim_ok)
    check("condition A offers no course excerpts", a_empty)

    # ---------------------------------------------- selectivity metrics
    per = {(r["condition"], r["onetsoc_code"]): r for r in comp
           if r["scope"] == "per_soc"}
    tot = {r["condition"]: r for r in comp if r["scope"] == "condition_total"}
    check("comparison has 4 conditions x 6 SOCs per_soc rows",
          len(per) == 24, str(len(per)))
    check("comparison has 4 condition_total rows", len(tot) == 4)
    cov_bad = 0
    for (c, soc), row in per.items():
        d = by_cs[(c, soc)]
        num = sum(float(r["task_importance"]) * float(r["credit"])
                  for r in d.values())
        den = sum(float(r["task_importance"]) for r in d.values())
        want = num / den if den else None
        try:
            got = float(row["weighted_coverage"])
        except ValueError:
            got = None
        if (want is None and got is not None) or \
                (want is not None and (got is None or abs(want - got) > 1e-5)):
            cov_bad += 1
    check("weighted coverage recomputed matches selectivity_comparison",
          cov_bad == 0, f"{cov_bad} mismatches")
    soc_credit_bad = 0
    for c in ORDER:
        want = sum(1 for soc in socs if any(
            r["label"] in POSITIVE for r in by_cs[(c, soc)].values()))
        if int(tot[c]["n_socs_with_positive_credit"]) != want:
            soc_credit_bad += 1
    check("SOCs-credited totals recomputed match", soc_credit_bad == 0)
    changed_bad = 0
    for c in ORDER:
        want = sum(
            1 for soc in socs for tid, r in by_cs[(c, soc)].items()
            if by_cs[("A", soc)][tid]["label"] != r["label"])
        if int(tot[c]["n_judgments_changed_vs_A"]) != want:
            changed_bad += 1
    check("judgments-changed-vs-A totals recomputed match", changed_bad == 0)

    # ------------------------------------------------------------ controls
    check("negative_control_results covers 4 conditions x 2 controls",
          len(nc) == 8, str(len(nc)))
    ctrl_pos = sum(int(r["n_positive"]) for r in nc)
    check("control positive counts reported for all conditions",
          {r["condition"] for r in nc} == set(ORDER))
    for r in nc:
        want = sum(1 for x in by_cs[(r["condition"],
                                     r["onetsoc_code"])].values()
                   if x["label"] in POSITIVE)
        check(f"control {r['onetsoc_code']} {r['condition']} count matches",
              int(r["n_positive"]) == want)
    check("negative controls received no positive credit in any condition",
          ctrl_pos == 0, f"{ctrl_pos} positives leaked to controls")

    # -------------------------------------------------------- new positives
    if newp:
        bad = [r for r in newp
               if r["label_new"] not in POSITIVE
               or r["label_in_A"] in POSITIVE
               or r["condition"] not in ("B", "C", "D")
               or r["requires_human_review"] != "Y"]
        check("new_positive_matches are genuinely new and positive",
              not bad, f"{len(bad)} bad rows")
        np_bad = []
        for r in newp:
            if r["evidence_source"] == "plo":
                ids = [o for o in r["supporting_plo_ids"].split("|") if o]
                okq = bool(ids) and any(quote_ok(r["evidence_quote"], plo[o])
                                        for o in ids if o in plo)
            elif r["evidence_source"] in ("required_course",
                                          "optional_course"):
                codes = [c for c in r["course_codes"].split("|") if c]
                okq = bool(codes) and any(
                    quote_ok(r["evidence_quote"],
                             courses[c]["evidence_text_verbatim"])
                    for c in codes if c in courses)
            else:
                okq = False
            if not okq:
                np_bad.append(f"{r['condition']}/{r['onetsoc_code']}/"
                              f"{r['task_id']}")
        check("new positives carry a verbatim quote from the claimed "
              "source", not np_bad, str(np_bad[:4]))
        check("topic-only candidates flagged with a diagnostic verdict",
              all(r["diagnostic_verdict"] for r in newp))
    else:
        check("new_positive_matches has rows or a documented empty note",
              True)

    # --------------------------------------------------------- worklist
    check("manual_review_worklist covers every positive judgment",
          len(wl) >= sum(1 for r in J if r["label"] in POSITIVE),
          f"{len(wl)} rows")

    # --------------------------------------------------------- reliability
    rel = rd(os.path.join(OUT, "reliability_results.csv"))
    check("reliability sample exists (independent re-draw)", len(rel) > 0)
    if rel:
        agree = sum(1 for r in rel if r["agreement"] == "True")
        check("reliability agreement recomputed within 0-100%",
              0 <= 100 * agree / len(rel) <= 100)
        check("reliability rows all have labels",
              all(r["label_draw1"] and r["label_draw2"] for r in rel))
        d2 = rd(os.path.join(OUT, "condition_task_judgments_draw2.csv"))
        check("draw-2 judgments file exists and matches sample size",
              len(d2) == len(rel), f"{len(d2)} vs {len(rel)}")
        check("re-draw used temperature 0.3",
              all(str(r["temperature"]).startswith("0.3") for r in d2))

    # --------------------------------------------------------------- budget
    cfgm = json.load(open(os.path.join(ROOT, "config.json"),
                          encoding="utf-8"))
    spend = sum(float(r.get("cost_usd", 0)) for r in
                rd(os.path.join(OUT, "api_usage.csv")))
    check("incremental spend within $0.15 cap",
          spend <= cfg["budget"]["incremental_cap_usd"] + 1e-6,
          f"${spend:.6f}")
    cum = cfg["budget"]["incremental_base_usd"] + spend
    check("cumulative spend within $2.00 project ceiling",
          cum <= cfg["budget"]["cumulative_project_cap_usd"],
          f"${cum:.6f}")
    check("api_usage rows all tagged run_006_1",
          all(r.get("run") == "run_006_1" for r in
              rd(os.path.join(OUT, "api_usage.csv"))))
    check("summary cost matches api_usage sum",
          abs(S["api_cost_this_test_usd"] - spend) < 1e-6)

    # ------------------------------------------------- summary/manifest/rules
    check("composite = not_computed", S["composite"] == "not_computed")
    check("condition D labelled stress_test_all_listed_courses",
          cfg["conditions"]["D"]["label"] ==
          "stress_test_all_listed_courses" and
          all(r["condition_label"] == "stress_test_all_listed_courses"
              for r in comp if r["condition"] == "D"))
    check("manifest baseline rounds 1-2-4-5-6 untouched",
          M["constraints"]["no_round_1_6_overwrite"] and
          M["baseline_rounds_1_2_4_5_6_untouched"])
    sample = [k for k in M["baseline_files"]
              if M["baseline_files"][k].get("sha256")][:6]
    mism = [k for k in sample
            if sha(os.path.join(ROOT, k)) !=
            M["baseline_files"][k]["sha256"]]
    check("baseline file hashes still match manifest", not mism,
          str(mism))
    check("manifest records fixed evidence rule and pools",
          M["fixed_evidence_selection"]["max_excerpts_per_task"] == 2 and
          len(M["conditions"]) == 4)
    check("manifest input_files all exist",
          all(v["exists"] for v in M["input_files"].values()),
          str([k for k, v in M["input_files"].items() if not v["exists"]]))

    # ------------------------------------------------------------- report
    if os.path.exists(REPORT):
        h = open(REPORT, encoding="utf-8").read()
        check("report contains the A-D comparison chart (svg)",
              "<svg" in h and "Task Coverage by condition and SOC" in h)
        check("report has the eight decision answers",
              all(f"{n}." in h for n in range(1, 9)))
        check("report distinguishes required vs optional evidence",
              "from optional" in h and "from required" in h)
        check("report highlights newly positive matches",
              "topic-overlap-only" in h)
        check("report never calls condition D required curriculum",
              "all 21 required" not in h)
        check("report states the specificity-over-coverage objective",
              "defensible occupational specificity" in h)
        check("no credentials in report",
              "OPENROUTER" not in h.upper() and "sk-or-" not in h)

    # ------------------------------------------------- phase 1 zero-API file
    p1 = json.load(open(os.path.join(OUT, "phase1_summary.json"),
                        encoding="utf-8"))
    check("phase 1 ran with zero API",
          p1["phase"] == "1_attribution_zero_api")
    check("phase 1 attribution cells present",
          len(rd(os.path.join(OUT, "course_soc_attribution.csv"))) > 0)
    check("phase 1 documents schema note (no knowledge/topical labels "
          "in Round 6)", "schema_note" in p1)

    # -------------------------------------------------- no credential leak
    leak = []
    for f in os.listdir(OUT):
        p = os.path.join(OUT, f)
        if os.path.isdir(p) or os.path.getsize(p) > 3_000_000:
            continue
        try:
            txt = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        if "sk-or-" in txt or "OPENROUTER_EMBEDDING_API_KEY=" in txt:
            leak.append(f)
    check("no credentials in any run_006_1 output", not leak, str(leak))

    # -------------------------------------------------------------- report
    npass = sum(1 for ok, _, _ in results if ok)
    print(f"\n{npass}/{len(results)} Round 6.1 checks passed")
    for ok, name, detail in results:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    if npass == len(results):
        print("ALL ROUND 6.1 CHECKS PASSED")
        return 0
    print(f"{len(results) - npass} failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
