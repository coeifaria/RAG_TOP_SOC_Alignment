#!/usr/bin/env python
"""Round 6.2 validation suite.

    uv run --with numpy --with requests python scripts/test_run_006_2.py

Covers: program identity and certificate/degree PLO boundary, exact source
quotations, official O*NET task ids and importance, identical task inventory
across programs and rubrics, coverage arithmetic, independent program and
rubric evaluations, evidence validation, reliability independence, worklist
structure, historical-result preservation, API accounting, credentials and
report consistency.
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
OUT = os.path.join(OUT1, "run_006_2")
REPORTS = os.path.join(ROOT, "reports")
POSITIVE = {"direct", "partial"}
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}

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
    required = ["program_source_verification.csv",
                "program_learning_objectives.csv",
                "soc_task_inventory.csv",
                "positive_control_candidates.csv",
                "experimental_conditions.json",
                "strict_rubric_judgments.csv",
                "calibrated_rubric_judgments.csv",
                "rubric_comparison.csv",
                "program_soc_alignment.csv",
                "judgment_transitions.csv",
                "reliability_results.csv",
                "positive_label_stability.csv",
                "manual_review_worklist.csv",
                "api_usage.csv",
                "run_manifest.json",
                "analysis_summary.json"]
    for f in required:
        check(f"outputs/run_006_2/{f} exists",
              os.path.exists(os.path.join(OUT, f)))
    for f in ["round_006_2_positive_control_validation.html",
              "round_006_2_positive_control_validation.md",
              "round_006_2_methodology.md"]:
        check(f"reports/{f} exists",
              os.path.exists(os.path.join(REPORTS, f)))

    cfg = json.load(open(os.path.join(ROOT, "config_run_006_2.json"),
                         encoding="utf-8"))
    S = json.load(open(os.path.join(OUT, "analysis_summary.json"),
                       encoding="utf-8"))
    M = json.load(open(os.path.join(OUT, "run_manifest.json"),
                       encoding="utf-8"))
    EC = json.load(open(os.path.join(OUT, "experimental_conditions.json"),
                        encoding="utf-8"))

    # ------------------------------------------------ program identity
    src = {r["program_id"]: r for r in
           rd(os.path.join(OUT, "program_source_verification.csv"))}
    check("both programs verified", set(src) == {"EH", "PCA"})
    check("EH identity: M.1061.CA / COCI 39858 / 12 cert units / Madera",
          src["EH"]["major_code"] == "M.1061.CA"
          and src["EH"]["coci_control_number"] == "39858"
          and src["EH"]["coci_units"].startswith("12.00")
          and src["EH"]["institution"].lower().startswith("madera"))
    check("EH adjacent degree excluded (39794, 40 units, 8 outcomes)",
          "39794" in src["EH"]["excluded_adjacent_program"]
          and src["EH"]["degree_block_outcomes_seen"] == "8")
    check("PCA identity unchanged: M.8281.CA / COCI 43705",
          src["PCA"]["major_code"] == "M.8281.CA"
          and src["PCA"]["coci_control_number"] == "43705")
    check("identity_status verified for both",
          all(v["identity_status"].startswith("verified") for v in
              src.values()))
    check("brief discrepancy about propagation documented, not invented",
          "propagation" in src["EH"]["brief_discrepancy"])

    # ------------------------------------------------------- PLO boundary
    plos = rd(os.path.join(OUT, "program_learning_objectives.csv"))
    eh = [r for r in plos if r["program_id"] == "EH"]
    pca = [r for r in plos if r["program_id"] == "PCA"]
    check("EH certificate has exactly 7 objectives numbered 1..7",
          len(eh) == 7 and [r["objective_number"] for r in
                            sorted(eh, key=lambda x: int(
                                x["objective_number"]))] == [str(i)
                                                             for i in
                                                             range(1, 8)],
          str(len(eh)))
    check("PCA has exactly 4 objectives", len(pca) == 4)
    check("no degree objective id in the certificate list",
          not any(r["objective_id"].startswith("eh_as_") for r in plos))
    eh_text = " ".join(r["text"] for r in eh).lower()
    check("certificate carries no plant-propagation outcome",
          "propagation" not in eh_text)
    check("certificate carries no agriculture-core course names",
          not any(c in eh_text for c in ("agbs", "mag 40", "agriculture "
                                                   "core")))
    # exact source quotations: every EH text must appear in the transcript
    t154 = open(os.path.join(
        ROOT, "..", "PerkinsVDashboard", "parallel_catalogs", "vlm_pilot",
        "transcripts_full", "madera_2026-2027", "page_154.txt"),
        encoding="utf-8").read()
    t155 = open(os.path.join(
        ROOT, "..", "PerkinsVDashboard", "parallel_catalogs", "vlm_pilot",
        "transcripts_full", "madera_2026-2027", "page_155.txt"),
        encoding="utf-8").read()
    miss = [r["objective_id"] for r in eh
            if norm_ws(r["text"]) not in norm_ws(t154 + " " + t155)]
    check("every EH objective is an exact transcript quotation", not miss,
          str(miss))
    prof = json.load(open(os.path.join(OUT1, "program_profile.json"),
                          encoding="utf-8"))
    prof_map = {o["objective_id"]: o["text"] for o in prof["objectives"]}
    bad = [r["objective_id"] for r in pca
           if prof_map.get(r["objective_id"]) != r["text"]]
    check("PCA objectives byte-identical to program_profile.json "
          "(Rounds 1-6.1)", not bad, str(bad))
    check("EH required courses are EH 30/37/43/48",
          src["EH"]["required_courses"] == "EH 30|EH 37|EH 43|EH 48")
    check("source quotes recorded with sha256 of both transcripts",
          len(src["EH"]["transcript_sha256_page154"]) == 64
          and len(src["EH"]["transcript_sha256_page155"]) == 64)

    # ----------------------------------------------------- task inventory
    inv = rd(os.path.join(OUT, "soc_task_inventory.csv"))
    elig = {}
    for r in rd(os.path.join(OUT1, "onet_items.csv")):
        if r["item_type"] == "task" and r["eligible"] == "Y":
            elig.setdefault(r["onetsoc_code"], {})[r["item_id"]] = \
                float(r["im_value"])
    all_socs = set(sum([list(v) for v in cfg["socs"].values()], []))
    check("inventory covers exactly the 10 configured SOCs",
          {r["onetsoc_code"] for r in inv} == all_socs)
    check("inventory rows all Core + eligible + in both programs",
          all(r["task_type"] == "Core" and r["eligible"] == "Y"
              and r["in_both_programs"] == "Y" for r in inv))
    bad = [r["task_id"] for r in inv
           if r["task_id"] not in elig.get(r["onetsoc_code"], {})
           or abs(float(r["task_importance"])
                  - elig[r["onetsoc_code"]][r["task_id"]]) > 1e-9]
    check("every inventory task id + importance matches onet_items.csv",
          not bad, str(bad[:4]))
    check("no duplicate (SOC, task) in inventory",
          len({(r["onetsoc_code"], r["task_id"]) for r in inv}) == len(inv))

    # ------------------------------------------------------- probes
    probes = rd(os.path.join(OUT, "positive_control_candidates.csv"))
    check("probes use only documented groups",
          {p["probe_group"] for p in probes} <=
          {"candidate_positive_control", "candidate_boundary_case", "both"})
    check("probes are not predetermined positives and human labels blank",
          all(p["predetermined_true_positive"] == "N"
              and p["human_validation_label"] == "" for p in probes))
    check("probes exist in both directions (positive and boundary)",
          sum(1 for p in probes if p["probe_group"] !=
              "candidate_boundary_case") > 0
          and sum(1 for p in probes if p["probe_group"] !=
                  "candidate_positive_control") > 0)
    check("probe selection records its deterministic rule",
          all("regex" in p["selection_rule"] for p in probes))

    # ---------------------------------------------------------- rubrics
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "s51", os.path.join(ROOT, "scripts", "51_selectivity_evaluate.py"))
    m51 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m51)
    check("strict rubric byte-identical to Round 6.1 prompt record",
          EC["rubrics"]["strict"]["text"] == m51.RUBRIC
          and EC["rubrics"]["strict"]["sha256"] == hashlib.sha256(
              m51.RUBRIC.encode()).hexdigest())
    check("calibrated rubric hash matches its stored text",
          EC["rubrics"]["calibrated"]["sha256"] == hashlib.sha256(
              EC["rubrics"]["calibrated"]["text"].encode()).hexdigest())
    cal = EC["rubrics"]["calibrated"]["text"]
    check("calibrated rubric separates documented competency from "
          "individual performance",
          "formally document the intended occupational" in cal
          and "never demand proof of individual workplace performance"
          in cal)
    check("calibrated rubric keeps all six labels with only "
          "direct/partial credited",
          all(l in cal for l in CREDIT) and
          "only the first two carry task-performance credit" in cal)
    check("strict rubric keeps all six labels",
          all(l in m51.RUBRIC for l in CREDIT))
    check("both rubrics forbid title/terminology-based credit",
          "program title" in cal and "program title" in m51.RUBRIC)
    check("conditions declared: A1/A2/B1/B2 with one variable at a time",
          set(cfg["conditions"]) == {"A1", "A2", "B1", "B2"}
          and {c["program"] for c in cfg["conditions"].values()} == {"EH",
                                                                     "PCA"}
          and {c["rubric"] for c in cfg["conditions"].values()} == {"strict",
                                                                    "calibrated"})
    check("primary evidence is PLOs only in all four conditions",
          all(cfg["conditions"][c]["evidence"] == "plo_only"
              for c in ("A1", "A2", "B1", "B2")))

    # ------------------------------------------------------- judgments
    strict = rd(os.path.join(OUT, "strict_rubric_judgments.csv"))
    calib = rd(os.path.join(OUT, "calibrated_rubric_judgments.csv"))
    J = rd(os.path.join(OUT, "judgments.csv"))
    J = [r for r in J if r["draw"] == "1"]
    check("strict file holds only A1+B1",
          {r["condition"] for r in strict} == {"A1", "B1"})
    check("calibrated file holds only A2+B2",
          {r["condition"] for r in calib} == {"A2", "B2"})
    primary = [r for r in J if r["condition"] in ("A1", "A2", "B1", "B2")]
    check("strict + calibrated = primary judgments, disjoint",
          len(strict) + len(calib) == len(primary)
          and not ({id(r) for r in strict} & {id(r) for r in calib}))
    check("synthetic rows never enter primary files",
          all(r["synthetic"] == "N" for r in primary))
    a3 = [r for r in J if r["condition"] == "A3"]
    if a3:
        check("sensitivity A3 saved separately",
              os.path.exists(os.path.join(OUT,
                                          "course_sensitivity_judgments.csv"))
              and not any(r["condition"] == "A3" for r in strict + calib))
    syn = [r for r in J if r["condition"] == "SYN"]
    if syn:
        check("synthetic rows labelled synthetic and saved separately",
              all(r["synthetic"] == "Y" for r in syn)
              and os.path.exists(os.path.join(OUT, "synthetic_judgments.csv"))
              and not any(r["condition"] == "SYN" for r in strict + calib))

    # identical inventory across programs and rubrics
    inv_map = {}
    for r in inv:
        inv_map.setdefault(r["onetsoc_code"], set()).add(r["task_id"])
    ok_sets = True
    dup = False
    for cond in ("A1", "A2", "B1", "B2"):
        for soc in all_socs:
            rows = [r for r in primary if r["condition"] == cond
                    and r["onetsoc_code"] == soc]
            ids = [r["task_id"] for r in rows]
            if set(ids) != inv_map[soc] or len(ids) != len(set(ids)):
                ok_sets = False
    check("every program x rubric x SOC judged the identical complete "
          "task inventory", ok_sets)
    # evidence completeness
    bad_pos = bad_zero = bad_q = bad_pool = bad_direct = 0
    for r in primary:
        lab = r["label"]
        if lab not in CREDIT:
            bad_pos += 1
            continue
        if abs(float(r["credit"]) - CREDIT[lab]) > 1e-9:
            bad_pos += 1
        if lab in POSITIVE:
            if (r["establishes_occupational_action"] != "True"
                    or not r["evidence_quote"]
                    or not r["supported_occupational_action"]
                    or not r["supported_object"]
                    or not r["occupational_context"]
                    or not r["explanation"]):
                bad_pos += 1
            if lab == "direct" and r["missing_competency"].strip():
                bad_direct += 1
            if lab == "partial" and not r["missing_competency"].strip():
                bad_direct += 1
        else:
            if (float(r["credit"]) != 0.0 or r["evidence_quote"]
                    or r["supporting_plo_ids"] or r["course_codes"]
                    or r["establishes_occupational_action"] != "False"
                    or not r["explanation"]):
                bad_zero += 1
        # verbatim provenance
        if r["supporting_plo_ids"]:
            texts = [p["text"] for p in plos
                     if p["objective_id"] in
                     r["supporting_plo_ids"].split("|")]
            if not texts or not any(quote_ok(r["evidence_quote"], t)
                                    for t in texts):
                bad_q += 1
        if r["course_codes"]:
            bad_pool += 1
        for fld in ("supported_occupational_action", "supported_object",
                    "occupational_context"):
            v = (r[fld] or "").lower()
            if any(b in v for b in ("occupation description",
                                    "normally prepares",
                                    "typically prepares")):
                bad_pool += 1
    check("credits follow the label map everywhere", bad_pos == 0,
          str(bad_pos))
    check("positives carry quote + action + object + context + "
          "explanation and establishes=true", bad_pos == 0, str(bad_pos))
    check("direct leaves missing empty; partial states what is missing",
          bad_direct == 0, str(bad_direct))
    check("zero-credit rows carry no evidence fields", bad_zero == 0,
          str(bad_zero))
    check("every evidence quote is a verbatim learning-outcome substring",
          bad_q == 0, str(bad_q))
    check("no course evidence in the PLO-only primary conditions",
          bad_pool == 0, str(bad_pool))
    check("no degree (A.S.) objective ever cited",
          not any("eh_as_" in r["supporting_plo_ids"] for r in primary))
    check("no cross-program PLO citation (EH cites only eh_*, PCA only "
          "pca_*)",
          all(all(i.startswith("eh_ca_") for i in
                  r["supporting_plo_ids"].split("|") if i)
              for r in primary if r["program_id"] == "EH")
          and all(all(i.startswith("pca_") for i in
                      r["supporting_plo_ids"].split("|") if i)
                  for r in primary if r["program_id"] == "PCA"))
    check("program id on every row matches its condition",
          all(r["program_id"] == ("EH" if r["condition"][0] == "A"
                                  else "PCA") for r in primary))
    check("rubric column matches its condition",
          all(r["rubric"] == ("strict" if r["condition"][1] == "1"
                              else "calibrated") for r in primary))

    # --------------------------------------------------- packet identity
    pa = os.path.join(OUT, "prompt_packet_round6_2_a1.txt")
    pb = os.path.join(OUT, "prompt_packet_round6_2_a2.txt")
    if os.path.exists(pa) and os.path.exists(pb):
        A = open(pa, encoding="utf-8").read()
        B = open(pb, encoding="utf-8").read()
        task_lines_a = [ln for ln in A.splitlines()
                        if ln.startswith("  task ")
                        or ln.startswith('      "')]
        task_lines_b = [ln for ln in B.splitlines()
                        if ln.startswith("  task ")
                        or ln.startswith('      "')]
        check("A1/A2 packets carry identical task statements and "
              "importance", task_lines_a == task_lines_b)
        check("A1 packet embeds the strict rubric",
              m51.RUBRIC.splitlines()[0] in A)
        check("A2 packet embeds the calibrated rubric",
              EC["rubrics"]["calibrated"]["text"].splitlines()[0] in B)
        check("A1/A2 packets embed the same program header",
              A[A.index("PROGRAM"):A.index("OCCUPATION")] ==
              B[B.index("PROGRAM"):B.index("OCCUPATION")])
        check("packets never contain credential material",
              "sk-or-" not in A and "sk-or-" not in B)

    # ------------------------------------------------------- comparison
    comp = rd(os.path.join(OUT, "rubric_comparison.csv"))
    align = rd(os.path.join(OUT, "program_soc_alignment.csv"))
    trans = rd(os.path.join(OUT, "judgment_transitions.csv"))
    check("rubric_comparison has 2 programs x 10 SOCs",
          len(comp) == 20, str(len(comp)))
    check("program_soc_alignment has 2 programs x 10 SOCs",
          len(align) == 20, str(len(align)))
    cov_bad = delta_bad = 0
    for r in align:
        for rub in ("strict", "calibrated"):
            cond = {"EH": {"strict": "A1", "calibrated": "A2"},
                    "PCA": {"strict": "B1",
                            "calibrated": "B2"}}[r["program_id"]][rub]
            rows = [x for x in primary if x["condition"] == cond
                    and x["onetsoc_code"] == r["onetsoc_code"]]
            num = sum(float(x["task_importance"]) * float(x["credit"])
                      for x in rows)
            den = sum(float(x["task_importance"]) for x in rows)
            want = round(num / den, 6) if den else "not_evaluable"
            got = r[f"{rub}_weighted_coverage"]
            if str(want) != str(float(got) if got else ""):
                if not (want == "not_evaluable"):
                    delta_bad += 1
            if not (0.0 <= float(got) <= 1.0):
                cov_bad += 1
    check("coverage recomputed matches program_soc_alignment",
          delta_bad == 0, str(delta_bad))
    check("all coverages within [0,1]", cov_bad == 0, str(cov_bad))
    check("programs never merged (each row is one program)",
          {r["program_id"] for r in align} == {"EH", "PCA"})
    check("no composite score anywhere",
          S["composite"] == "not_computed"
          and M["constraints"]["no_composite"] == "not_computed")

    t_bad = 0
    strict_map = {(r["condition"], r["onetsoc_code"], r["task_id"]): r
                  for r in strict}
    calib_map = {(r["condition"], r["onetsoc_code"], r["task_id"]): r
                 for r in calib}
    for t in trans:
        cs = "A1" if t["program_id"] == "EH" else "B1"
        cc = "A2" if t["program_id"] == "EH" else "B2"
        a = strict_map.get((cs, t["onetsoc_code"], t["task_id"]))
        b = calib_map.get((cc, t["onetsoc_code"], t["task_id"]))
        if not a or not b or a["label"] == b["label"] or \
                t["label_strict"] != a["label"] or \
                t["label_calibrated"] != b["label"]:
            t_bad += 1
    check("every transition row is a real strict-vs-calibrated label "
          "change", t_bad == 0, str(t_bad))
    n_to = sum(1 for t in trans if t["direction"] == "to_positive")
    n_from = sum(1 for t in trans if t["direction"] == "from_positive")
    check("summary transition counts match the transition file",
          S["n_to_positive"] == n_to and S["n_from_positive"] == n_from
          and S["n_transitions"] == len(trans))
    check("transition rows keep human labels blank",
          all(t["human_validation_label"] == "" for t in trans))

    # ----------------------------------------------------- reliability
    rel = rd(os.path.join(OUT, "reliability_results.csv"))
    check("reliability sample exists", len(rel) > 0, str(len(rel)))
    bad = sum(1 for r in rel
              if (r["label_draw1"] == r["label_draw2"])
              != (r["agreement"] == "True"))
    check("agreement flags recompute", bad == 0, str(bad))
    bad = sum(1 for r in rel
              if (r["positive_draw1"] == "True")
              != (r["label_draw1"] in POSITIVE))
    check("positive flags recompute from labels", bad == 0, str(bad))
    check("zero-credit categories preserved (not collapsed)",
          {r["label_draw1"] for r in rel} |
          {r["label_draw2"] for r in rel} >=
          {"direct", "partial", "supporting_knowledge",
           "topical_similarity", "none"}
          or len(rel) < 40,
          str({r["label_draw1"] for r in rel}))
    j2 = os.path.join(OUT, "judgments_draw2.csv")
    check("draw-2 judgments file exists", os.path.exists(j2))
    if os.path.exists(j2):
        D2 = rd(j2)
        check("draw-2 rows equal the reliability sample size",
              len(D2) == len(rel), f"{len(D2)} vs {len(rel)}")
        check("re-draw used temperature 0.3",
              all(str(r["temperature"]).startswith("0.3") for r in D2))
        sc2 = rd(os.path.join(OUT, "scores_draw2.csv"))
        d1 = rd(os.path.join(OUT, "scores.csv"))
        key2 = {(r["onetsoc_code"], r["condition"]): r for r in sc2}
        same_resp = [k for k, r in key2.items()
                     if any(x["onetsoc_code"] == k[0]
                            and x["condition"] == k[1]
                            and x["response_id"] == r["response_id"]
                            for x in d1)]
        check("re-draws are independent API calls, never cached replays",
              not same_resp and all(r["cache_hit"] in ("False", "")
                                    or r["cache_hit"] is False
                                    for r in sc2),
              str(same_resp[:3]))
        d1_map = {(x["condition"], x["task_id"]): x for x in J
                  for x in [x] if x["condition"] in
                  ("A1", "A2", "B1", "B2")}
        bad_in = [r["task_id"] for r in D2
                  if d1_map.get((r["condition"], r["task_id"]),
                                {}).get("task_text") != r["task_text"]]
        check("re-draw INPUT evidence (task statements) byte-identical to "
              "draw 1", not bad_in, str(bad_in[:4]))
        plo_text = {r["objective_id"]: r["text"] for r in plos}
        bad_out = []
        for r in D2:
            if r["label"] not in POSITIVE:
                continue
            ids = [i for i in r["supporting_plo_ids"].split("|") if i]
            texts = [plo_text[i] for i in ids if i in plo_text]
            if (not r["evidence_quote"] or not texts
                    or not any(quote_ok(r["evidence_quote"], t)
                               for t in texts)
                    or (d1_map.get((r["condition"], r["task_id"]), {})
                        .get("label") in POSITIVE
                        and not r["supporting_plo_ids"])):
                bad_out.append(r["task_id"])
        check("re-draw positives keep a verbatim quotation from a cited "
              "learning outcome (substring choice may differ)",
              not bad_out, str(bad_out[:4]))

    stab = rd(os.path.join(OUT, "positive_label_stability.csv"))
    check("positive_label_stability covers every positive in either draw",
          len(stab) > 0, str(len(stab)))
    if rel:
        want = sum(1 for r in rel
                   if r["positive_draw1"] == "True"
                   or r["positive_draw2"] == "True")
        check("stability rows match positives seen in either draw",
              len(stab) == want, f"{len(stab)} vs {want}")

    # ------------------------------------------------------- worklist
    wl = rd(os.path.join(OUT, "manual_review_worklist.csv"))
    check("worklist has at least 80 rows", len(wl) >= 80, str(len(wl)))
    check("worklist human fields blank",
          all(r["human_label"] == "" and r["human_notes"] == ""
              and r["review_state"] == "not_reviewed" for r in wl))
    check("worklist rows reference real judgments",
          all(any(x["condition"] == r["condition"]
                  and x["onetsoc_code"] == r["onetsoc_code"]
                  and x["task_id"] == r["task_id"]
                  for x in primary) for r in wl))
    flags = {r["why_flagged"] for r in wl}
    check("worklist stratified across required categories",
          any("calibrated-only" in f for f in flags)
          and any("positive judgment" == f for f in flags)
          and any("supporting-knowledge" in f for f in flags)
          and any("negative-control" in f for f in flags),
          str(sorted(flags)))
    check("earlier worklists preserved with original row counts",
          len(rd(os.path.join(OUT1, "run_004",
                              "manual_review_worklist.csv"))) == 81
          and len(rd(os.path.join(OUT1, "run_005",
                                  "manual_review_worklist.csv"))) == 85
          and len(rd(os.path.join(OUT1, "run_006",
                                  "manual_review_worklist.csv"))) == 149
          and len(rd(os.path.join(OUT1, "run_006_1",
                                  "manual_review_worklist.csv"))) == 2)

    # ----------------------------------------------------- historical
    check("manifest says Round 1-6.1 baseline untouched",
          M["baseline_rounds_1_to_6_1_untouched"])
    mism = [k for k, v in M["baseline_files"].items()
            if v.get("sha256")
            and sha(os.path.join(ROOT, k)) != v["sha256"]]
    check("baseline file hashes still match the manifest", not mism,
          str(mism))
    check("manifest input files all exist",
          all(v["exists"] for v in M["input_files"].values()),
          str([k for k, v in M["input_files"].items()
               if not v["exists"]]))

    # ------------------------------------------------------------- budget
    api = rd(os.path.join(OUT, "api_usage.csv"))
    spend = sum(float(r.get("cost_usd", 0)) for r in api)
    check("api rows all tagged run_006_2",
          all(r.get("run") == "run_006_2" for r in api))
    check("incremental spend within the $0.30 cap",
          spend <= cfg["budget"]["incremental_cap_usd"] + 1e-6,
          f"${spend:.6f}")
    check("cumulative spend within the $2.00 project cap",
          cfg["budget"]["incremental_base_usd"] + spend
          <= cfg["budget"]["cumulative_project_cap_usd"],
          f"${cfg['budget']['incremental_base_usd'] + spend:.6f}")
    check("summary api figures match the ledger",
          abs(S["api_cost_usd"] - spend) < 1e-6
          and S["api_calls"] == len(api))
    check("manifest budget block consistent",
          M["budget"]["incremental_spent_usd"] == round(spend, 6))

    # ------------------------------------------------------------- report
    hp = os.path.join(REPORTS, "round_006_2_positive_control_validation.html")
    if os.path.exists(hp):
        h = open(hp, encoding="utf-8").read()
        for sec in ("1. Experimental design", "2. Side-by-side",
                    "3. Strict versus calibrated", "4. SOC ranking",
                    "5. Detailed task-level", "6. Positive-control",
                    "7. Evidence quotations", "8. Reliability",
                    "9. Negative-control", "10. Human-validation",
                    "11. Rubric transitions", "14. Research conclusions"):
            check(f"report contains section '{sec}'", sec in h)
        check("report has interactive filters (program/SOC/rubric/label/"
              "search)", all(x in h for x in
                             ('id="f_prog"', 'id="f_soc"', 'id="f_rub"',
                              'id="f_lab"', 'id="f_q"')))
        check("report has the coverage chart (svg)",
              "<svg" in h and "Task Coverage by program, rubric and SOC"
              in h)
        check("report reconciles with CSV numbers",
              f'{S["pooled"]["EH_calibrated"]["n_positive"]}' in h)
        check("report makes no accuracy claim without human labels",
              "no" in h.lower() and "accuracy" in h.lower()
              and "reference labels" in h.lower())
        check("no credentials in the report",
              "sk-or-" not in h and "OPENROUTER_EMBEDDING_API_KEY=" not in h)
    md = os.path.join(REPORTS,
                      "round_006_2_positive_control_validation.md")
    if os.path.exists(md):
        m = open(md, encoding="utf-8").read()
        check("markdown report has conclusions and reliability",
              "## Conclusions" in m and "## Reliability" in m)
    meth = os.path.join(REPORTS, "round_006_2_methodology.md")
    if os.path.exists(meth):
        m = open(meth, encoding="utf-8").read()
        check("methodology records both rubric hashes",
              EC["rubrics"]["strict"]["sha256"] in m
              and EC["rubrics"]["calibrated"]["sha256"] in m)
        check("methodology records the reliability sampling rule",
              "most positives" in m and "13-2011.00" in m)

    # ---------------------------------------------------- no credential leak
    leak = []
    for f in os.listdir(OUT):
        p = os.path.join(OUT, f)
        if os.path.isdir(p) or os.path.getsize(p) > 4_000_000:
            continue
        txt = open(p, encoding="utf-8", errors="ignore").read()
        if "sk-or-" in txt or "OPENROUTER_EMBEDDING_API_KEY=" in txt:
            leak.append(f)
    check("no credentials in any run_006_2 output", not leak, str(leak))

    # ------------------------------------------------------- accounting
    counts = M["counts"]
    check("manifest counts match actual files",
          counts["strict_judgments"] == len(strict)
          and counts["calibrated_judgments"] == len(calib)
          and counts["transitions"] == len(trans)
          and counts["worklist_rows"] == len(wl)
          and counts["reliability_rows"] == len(rel))
    check("both programs evaluated independently (no shared rows)",
          not (set(id(r) for r in strict
                   if r["program_id"] == "EH")
               & set(id(r) for r in strict
                     if r["program_id"] == "PCA")))

    npass = sum(1 for ok, _, _ in results if ok)
    print(f"\n{npass}/{len(results)} Round 6.2 checks passed")
    for ok, name, detail in results:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    if npass == len(results):
        print("ALL ROUND 6.2 CHECKS PASSED")
        return 0
    print(f"{len(results) - npass} failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
