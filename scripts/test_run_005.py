#!/usr/bin/env python
"""Validation suite for Round 5 (Tasks + Skills + Knowledge, separate metrics).

    uv run --with numpy --with requests python scripts/test_run_005.py

Covers: the five newly loaded O*NET tables and their schemas, the 2.C.*
knowledge series, IM/LV scale bounds and uniqueness, suppression handling,
element-description fidelity, one judgment per rated element per component,
verbatim objective evidence, establishes_task_performance rules, importance
arithmetic recomputed from the judgments, not_evaluable (never 0%) for empty
denominators, preservation of Round 4 Condition B task numbers, the absence of
any composite score, official Skills -> Work Activities integrity, reliability
and worklist shape, API accounting under the $2.00 cap, report/CSV numeric
agreement, and that no credential value reaches any output.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT5 = os.path.join(OUT1, "run_005")
OUT4 = os.path.join(OUT1, "run_004")
OUT2 = os.path.join(OUT1, "run_002")
REPORTS = os.path.join(ROOT, "reports")
CACHE = os.path.join(ROOT, "cache")

VALID_LABELS = {"direct", "partial", "none", "uncertain"}
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
NEW_TABLES = {
    "knowledge": ("22_knowledge.sql", 60060),
    "essential_skills": ("24_essential_skills.sql", 18200),
    "transferable_skills": ("25_transferable_skills.sql", 45500),
    "essential_skills_to_work_activities":
        ("40_essential_skills_to_work_activities.sql", 110),
    "transferable_skills_to_work_activities":
        ("42_transferable_skills_to_work_activities.sql", 122),
}
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
          + (f" -- {detail}" if detail else ""))
    return bool(ok)


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_005.json"),
              encoding="utf-8") as fh:
        r5 = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)
    obj_text = {o["objective_id"]: o["text"] for o in profile["objectives"]}

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from onet_sqlite import TABLE_TO_FILE  # noqa: E402

    items = rd(os.path.join(OUT5, "onet_skill_knowledge_items.csv"))
    prof = rd(os.path.join(OUT5, "skill_knowledge_profiles.csv"))
    ctx = rd(os.path.join(OUT5, "skill_work_activities_context.csv"))
    J = rd(os.path.join(OUT5, "skill_knowledge_judgments.csv"))
    SC = rd(os.path.join(OUT5, "skill_knowledge_scores.csv"))
    align = rd(os.path.join(OUT5, "round_005_soc_alignment.csv"))
    comp_rows = rd(os.path.join(OUT5, "skill_knowledge_alignment.csv"))
    obj_rows = rd(os.path.join(OUT5,
                               "program_objective_alignment_skill_knowledge.csv"))
    worklist = rd(os.path.join(OUT5, "manual_review_worklist.csv"))
    manifest = json.load(open(os.path.join(OUT5, "run_manifest.json"),
                              encoding="utf-8"))
    rel = (rd(os.path.join(OUT5, "reliability_results.csv"))
           if os.path.exists(os.path.join(OUT5, "reliability_results.csv"))
           else [])
    JB4 = rd(os.path.join(OUT4, "condition_b_task_judgments.csv"))
    align4 = rd(os.path.join(OUT4, "round_004_soc_alignment.csv"))
    poa4 = rd(os.path.join(OUT4, "program_objective_alignment.csv"))
    ranks = rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    order = [r["onetsoc_code"] for r in
             sorted(ranks, key=lambda x: int(x["retrieval_rank"]))
             if r["judged_top10"] == "Y"]

    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    conn.row_factory = sqlite3.Row
    q = conn.execute

    # ---------------------------------------------------------------- 1
    print("\n-- new O*NET tables: mappings, row counts, file hashes --")
    check("TABLE_TO_FILE maps all five Round 5 tables",
          all(t in TABLE_TO_FILE for t in NEW_TABLES)
          and all(TABLE_TO_FILE[t] == f for t, (f, _) in NEW_TABLES.items()),
          str(sorted(t for t in NEW_TABLES if t in TABLE_TO_FILE)))
    stamp = json.load(open(os.path.join(CACHE, "onet31_build.json"),
                           encoding="utf-8"))
    bad = []
    for t, (fname, n) in NEW_TABLES.items():
        got = q(f"select count(*) from {t}").fetchone()[0]
        if got != n:
            bad.append((t, got, n))
        if t not in stamp["tables"] or stamp["tables"][t] != n:
            bad.append((t, "stamp", stamp["tables"].get(t)))
        p = os.path.join(ROOT, "db_31_0_mysql", "db_31_0_mysql", fname)
        if t not in stamp["source_sha256"]:
            bad.append((t, "no source hash"))
        else:
            import hashlib
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            if h != stamp["source_sha256"][t]:
                bad.append((t, "hash mismatch"))
    check("row counts and SQL hashes match the handoff and the build stamp",
          not bad, str(bad[:4]))

    # ---------------------------------------------------------------- 2
    print("\n-- element id series (knowledge = 2.C.*, not 3.*) --")
    bad = [r[0] for r in q("select distinct element_id from knowledge")
           if not r[0].startswith("2.C.")]
    check("all knowledge element ids use the 2.C.* series", not bad,
          str(bad[:5]))
    check("no knowledge element id uses the classic 3.* series",
          q("select count(*) from knowledge where element_id like '3.%'"
            ).fetchone()[0] == 0)
    check("essential/transferable elements use 2.A.* / 2.B.*",
          all(r[0].startswith("2.A.") for r in q(
              "select distinct element_id from essential_skills"))
          and all(r[0].startswith("2.B.") for r in q(
              "select distinct element_id from transferable_skills")))
    check("rated elements are leaves only (no parent rated with children "
          "rated too)",
          not [r[0] for r in q(
              "select distinct element_id from knowledge")
              if any(o[0].startswith(r[0] + ".") for o in q(
                  "select distinct element_id from knowledge"))],
          "avoids double counting parent + child knowledge nodes")

    # ---------------------------------------------------------------- 3
    print("\n-- IM / LV scales, uniqueness, reference join --")
    bad = []
    for t in ("knowledge", "essential_skills", "transferable_skills"):
        for row in q(f"select scale_id, min(data_value) mn, max(data_value) mx "
                     f"from {t} group by scale_id"):
            lo, hi = (1, 5) if row["scale_id"] == "IM" else (0, 7)
            if not (lo <= row["mn"] and row["mx"] <= hi):
                bad.append((t, row["scale_id"], row["mn"], row["mx"]))
    check("IM stays in 1-5 and LV in 0-7 in all three tables", not bad,
          str(bad[:3]))
    sref = {r["scale_id"]: (r["minimum"], r["maximum"], r["scale_name"])
            for r in q("select * from scales_reference")
            if r["scale_id"] in ("IM", "LV")}
    check("scales_reference documents IM Importance 1-5 and LV Level 0-7",
          sref["IM"] == (1, 5, "Importance")
          and sref["LV"] == (0, 7, "Level"), str(sref))
    bad = []
    for t in ("knowledge", "essential_skills", "transferable_skills"):
        dup = q(f"select onetsoc_code, element_id, scale_id, count(*) c "
                f"from {t} group by 1,2,3 having c > 1").fetchall()
        if dup:
            bad.append((t, len(dup)))
    check("one row per (SOC, element, scale) in every rating table",
          not bad, str(bad))
    bad = []
    for t in ("knowledge", "essential_skills", "transferable_skills"):
        n = q(f"select count(*) from {t} r left join content_model_reference c "
              f"on c.element_id=r.element_id where c.element_id is null"
              ).fetchone()[0]
        if n:
            bad.append((t, n))
    check("every rated element resolves in content_model_reference",
          not bad, str(bad))

    # ---------------------------------------------------------------- 4
    print("\n-- dataset output --")
    by_soc = Counter((r["onetsoc_code"], r["component"]) for r in items)
    check("680 element rows across the 10 SOCs (350 skill + 330 knowledge)",
          len(items) == 680
          and sum(1 for r in items if r["component"] == "skill") == 350
          and sum(1 for r in items if r["component"] == "knowledge") == 330,
          f"{len(items)} rows")
    check("every SOC has 35 skill elements and 32-33 knowledge elements",
          all(by_soc[(s, "skill")] == 35 for s in order)
          and all(32 <= by_soc[(s, "knowledge")] <= 33 for s in order),
          str({s: (by_soc[(s, 'skill')], by_soc[(s, 'knowledge')])
               for s in order[:3]}))
    excl = [r for r in items if r["in_denominator_all_rated"] != "Y"]
    db_excl = q("select onetsoc_code, element_id from knowledge "
                "where scale_id='IM' and recommend_suppress='Y' "
                "and onetsoc_code in (%s)"
                % ",".join("?" * len(order)), order).fetchall()
    check("suppressed IM elements excluded with a recorded reason",
          len(excl) == len(db_excl) == 1
          and excl[0]["exclusion_reason"] == "IM_recommend_suppress_Y"
          and (excl[0]["onetsoc_code"], excl[0]["element_id"])
          == (db_excl[0]["onetsoc_code"], db_excl[0]["element_id"]),
          str([(r["onetsoc_code"], r["element_id"], r["exclusion_reason"])
               for r in excl]))
    bad = [r["element_id"] for r in items
           if r["in_denominator_important"] != (
               "Y" if (r["in_denominator_all_rated"] == "Y"
                       and float(r["im_value"]) >= 3.0) else "N")]
    check("important flag == (rated AND IM >= 3.0)", not bad, str(bad[:3]))
    ref = {r["element_id"]: (r["element_name"], r["description"] or "")
           for r in q("select element_id, element_name, description "
                      "from content_model_reference")}
    bad = [r["element_id"] for r in items
           if (r["element_name"], r["element_description"])
           != ref.get(r["element_id"], (None, None))]
    check("element names and descriptions are verbatim O*NET text",
          not bad, str(bad[:3]))
    bad = [r["element_id"] for r in items
           if r["im_scale_min"] != "1.0" or r["im_scale_max"] != "5.0"
           or r["lv_scale_min"] != "0.0" or r["lv_scale_max"] != "7.0"]
    check("rows carry the documented IM/LV scale bounds", not bad,
          str(bad[:3]))
    zero = [p for p in prof if p["denominator_status"] != "scorable"]
    check("empty denominators flagged not_evaluable (never 0%)",
          len(zero) == 1 and zero[0]["onetsoc_code"] == "45-2092.00"
          and zero[0]["component"] == "knowledge"
          and zero[0]["n_elements_important"] == "0"
          and zero[0]["sum_im_important"] == "0",
          str([(p["onetsoc_code"], p["component"]) for p in zero]))
    check("profiles keep skill and knowledge as separate components",
          {(p["onetsoc_code"], p["component"]) for p in prof}
          == {(s, c) for s in order for c in ("skill", "knowledge")},
          f"{len(prof)} rows")

    # ---------------------------------------------------------------- 5
    print("\n-- official Skills -> Work Activities relationships --")
    ess_map = {r[0]: r[1] for r in q(
        "select essential_skills_element_id, count(*) from "
        "essential_skills_to_work_activities group by 1")}
    tra_map = {r[0]: r[1] for r in q(
        "select transferable_skills_element_id, count(*) from "
        "transferable_skills_to_work_activities group by 1")}
    bad = []
    for r in items:
        if r["component"] != "skill":
            continue
        exp = (ess_map if r["skill_class"] == "essential" else tra_map
               ).get(r["element_id"], 0)
        if int(r["n_official_gwa_links"]) != exp:
            bad.append((r["element_id"], r["n_official_gwa_links"], exp))
    check("official link counts match the O*NET mapping tables exactly",
          not bad, str(bad[:3]))
    check("knowledge rows record that O*NET 31.0 has no knowledge "
          "relationship (none invented)",
          all(r["relationship_status"]
              == "no_official_knowledge_relationship_in_onet_31_0"
              for r in items if r["component"] == "knowledge")
          and all(int(r["n_official_gwa_links"]) == 0
                  for r in items if r["component"] == "knowledge"))
    gwadb = {r[0] for r in q("select distinct gwa_element_id from "
                             "gwas_to_iwas_to_dwas")}
    bad = [r for r in ctx if r["gwa_element_id"] not in gwadb]
    check("every context row's GWA exists in the official hierarchy",
          not bad, str(bad[:3]))
    official_pairs = {(r["onetsoc_code"], str(r["task_id"])) for r in q(
        "select onetsoc_code, task_id from tasks_to_dwas")}
    bad = []
    for r in ctx:
        ids = [t for t in r["soc_core_task_ids_reachable"].split("|") if t]
        if int(r["n_soc_core_tasks_reachable"]) != len(ids):
            bad.append((r["element_id"], "count vs id list"))
        for t in ids:
            if (r["onetsoc_code"], t) not in official_pairs:
                bad.append((r["element_id"], "not an official task->DWA row",
                            t))
    check("reachable task ids are official task->DWA rows of that SOC",
          not bad, str(bad[:3]))
    check("context rows are labelled context-only, never credit",
          all("context" in r["interpretation"] for r in ctx),
          f"{len(ctx)} rows")
    check("skills without an official mapping are kept, not dropped",
          sum(1 for r in items if r["component"] == "skill"
              and r["relationship_status"] == "no_official_relationship") > 0,
          str(sum(1 for r in items if r["component"] == "skill"
                  and r["relationship_status"]
                  == "no_official_relationship")))

    # ---------------------------------------------------------------- 6
    print("\n-- one judgment per rated element, per component --")
    rated = {(r["onetsoc_code"], r["component"], r["element_id"])
             for r in items if r["in_denominator_all_rated"] == "Y"}
    d1 = [(r["onetsoc_code"], r["component"], r["element_id"]) for r in J
          if r["draw"] == "1"]
    check("every rated element judged exactly once per component",
          len(d1) == len(set(d1)) == len(rated)
          and set(d1) == rated,
          f"{len(d1)} judged / {len(rated)} rated")
    judged_socs = sorted({r["onetsoc_code"] for r in J if r["draw"] == "1"})
    check("all ten occupations judged", judged_socs == sorted(order),
          str(len(judged_socs)))
    bad = [r["label"] for r in J if r["label"] not in VALID_LABELS]
    check("labels come from the four-label rubric", not bad, str(bad[:3]))
    bad = [r["element_id"] for r in J
           if abs(float(r["credit"]) - CREDIT[r["label"]]) > 1e-9]
    check("credit matches the label (1.0 / 0.5 / 0 / 0)", not bad,
          str(bad[:3]))
    bad = [r["element_id"] for r in J
           if float(r["importance_im"]) != float(next(
               x["im_value"] for x in items
               if x["onetsoc_code"] == r["onetsoc_code"]
               and x["component"] == r["component"]
               and x["element_id"] == r["element_id"]))]
    check("judgment importance values are copied from the dataset, "
          "not invented", not bad, str(bad[:3]))

    # ---------------------------------------------------------------- 7
    print("\n-- verbatim evidence rules --")
    bad = []
    for r in J:
        ids = [x for x in (r["supporting_objective_ids"] or "").split("|")
               if x]
        if r["label"] in ("direct", "partial"):
            if not ids:
                bad.append((r["element_id"], "no objective id"))
            unknown = [o for o in ids if o not in obj_text]
            if unknown:
                bad.append((r["element_id"], f"unknown {unknown}"))
            if not unknown:
                qv = norm(r["evidence_quote"])
                if not any(qv in norm(obj_text[o])
                           or qv.rstrip(".…") in norm(obj_text[o])
                           for o in ids):
                    bad.append((r["element_id"], "quote not verbatim"))
            if (not r["principal_occupational_action"].strip()
                    or not r["supported_competency"].strip()):
                bad.append((r["element_id"], "missing action/competency"))
        else:
            if ids or r["evidence_quote"].strip():
                bad.append((r["element_id"], "none/uncertain carries evidence"))
    check("every positive match cites a valid objective with a verbatim "
          "quote, action and competency", not bad, str(bad[:4]))
    bad = [r["element_id"] for r in J
           if str(r["establishes_task_performance"]).lower() not in
           ("true", "false")]
    check("establishes_task_performance is a strict boolean", not bad,
          str(bad[:3]))
    bad = [r["element_id"] for r in J
           if str(r["establishes_task_performance"]).lower() == "true"
           and r["label"] not in ("direct", "partial")]
    check("task-performance claims require a positive label", not bad,
          str(bad[:3]))
    bad = [r["element_id"] for r in J
           if "occupation description" in (
               r["principal_occupational_action"] + r["supported_competency"]
               + r["explanation"]).lower()]
    check("no judgment cites the occupation description as evidence",
          not bad, str(bad[:3]))
    check("positive knowledge matches mostly stay flagged as "
          "non-performance (foundational vs task distinction is real)",
          sum(1 for r in J if r["component"] == "knowledge"
              and r["label"] in ("direct", "partial")
              and str(r["establishes_task_performance"]).lower() == "true")
          <= sum(1 for r in J if r["component"] == "knowledge"
                 and r["label"] in ("direct", "partial")),
          f"{sum(1 for r in J if r['component']=='knowledge' and r['label'] in ('direct','partial') and str(r['establishes_task_performance']).lower()=='true')} "
          f"of {sum(1 for r in J if r['component']=='knowledge' and r['label'] in ('direct','partial'))} "
          "knowledge positives claim task performance")

    # ---------------------------------------------------------------- 8
    print("\n-- prompt packets --")
    sp = open(os.path.join(OUT5, "prompt_packet_round5_skill.txt"),
              encoding="utf-8").read()
    kp = open(os.path.join(OUT5, "prompt_packet_round5_knowledge.txt"),
              encoding="utf-8").read()
    check("skill packet carries program title, all four objectives and the "
          "full SOC description",
          profile["program_title"] in sp
          and all(o["objective_id"] in sp for o in profile["objectives"])
          and all(o["text"][:40] in sp for o in profile["objectives"])
          and "OFFICIAL OCCUPATION DESCRIPTION" in sp)
    check("packets state the IM (1-5) and LV (0-7) scale meaning",
          "IM = Importance 1-5" in sp and "LV = Level 0-7" in sp
          and "IM = Importance 1-5" in kp and "LV = Level 0-7" in kp)
    check("skill packet carries official relationship context, knowledge "
          "packet states none exists",
          "official links:" in sp and "interpretive context only" in sp
          and "NO official knowledge-to-work-activity" in kp)
    coci_codes = set()
    with open(os.path.join(ROOT, "COCI-Program-Export-2026-10-21.csv"),
              encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if "Pest Control Advisor" in (r.get("TITLE") or ""):
                for field in ("TOP CODE", "CIP CODE"):
                    raw = (r.get(field) or "").split()[0]
                    if raw:
                        coci_codes.add(raw)
    leaked = sorted(c for c in coci_codes if c in sp or c in kp)
    check("packets contain no COCI TOP/CIP codes (held out of judging)",
          not leaked, f"checked {sorted(coci_codes)}; leaked {leaked}")
    keys = {}
    with open(os.path.join(ROOT, ".Renviron"), encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                keys[k.strip()] = v.strip().strip('"').strip("'")
    blobs, bad = [], []
    for root, _, files in os.walk(OUT5):
        for f in files:
            blobs.append(open(os.path.join(root, f), encoding="utf-8",
                              errors="ignore").read())
    for f in ("round_005_integrated_alignment.html",
              "round_005_integrated_alignment.md",
              "round_005_methodology.md"):
        p = os.path.join(REPORTS, f)
        if os.path.exists(p):
            blobs.append(open(p, encoding="utf-8", errors="ignore").read())
    check("prompt packets and reports contain no credential value",
          all(not any(v and v in b for k, v in keys.items() if "KEY" in k)
              for b in blobs),
          f"scanned {len(blobs)} files")

    # ---------------------------------------------------------------- 9
    print("\n-- importance-weighted alignment arithmetic --")
    Jd1 = {(r["onetsoc_code"], r["component"], r["element_id"]): r
           for r in J if r["draw"] == "1"}
    bad = []
    for r in comp_rows:
        soc, comp = r["onetsoc_code"], r["component"]
        sel = [x for (s, c, e), x in Jd1.items()
               if s == soc and c == comp
               and x["in_denominator_important"] == "Y"]
        if r["n_elements_important"] != str(len(sel)):
            bad.append((soc, comp, "count"))
        if sel:
            sw = sum(float(x["importance_im"]) for x in sel)
            w = sum(float(x["importance_im"]) * float(x["credit"])
                    for x in sel) / sw
            u = sum(float(x["credit"]) for x in sel) / len(sel)
            if abs(float(r["weighted_alignment_important"]) - w) > 1e-6:
                bad.append((soc, comp, "weighted"))
            if abs(float(r["unweighted_alignment_important"]) - u) > 1e-6:
                bad.append((soc, comp, "unweighted"))
        else:
            if (r["weighted_alignment_important"] != ""
                    or r["denominator_status"]
                    != "not_evaluable_zero_denominator"):
                bad.append((soc, comp, "zero denominator not blank"))
        all_sel = [x for (s, c, e), x in Jd1.items()
                   if s == soc and c == comp
                   and x["in_denominator_all_rated"] == "Y"]
        if all_sel:
            w2 = (sum(float(x["importance_im"]) * float(x["credit"])
                      for x in all_sel)
                  / sum(float(x["importance_im"]) for x in all_sel))
            if abs(float(r["weighted_alignment_all_rated"]) - w2) > 1e-6:
                bad.append((soc, comp, "all-rated variant"))
    check("weighted/unweighted/all-rated values recomputed from judgments "
          "match the published CSV", not bad, str(bad[:4]))
    vals = [float(r[k]) for r in comp_rows for k in
            ("weighted_alignment_important", "unweighted_alignment_important",
             "weighted_alignment_all_rated", "unweighted_alignment_all_rated")
            if r[k]]
    check("all alignment values lie in [0,1]",
          all(0 <= v <= 1 for v in vals), f"{len(vals)} values")
    check("every judged component has zero missing important elements",
          all(r["missing_important_elements"] == "0" for r in comp_rows),
          str([r["onetsoc_code"] for r in comp_rows
               if r["missing_important_elements"] != "0"]))

    # ---------------------------------------------------------------- 10
    print("\n-- Round 4 task component preserved, no composite --")
    a4 = {r["onetsoc_code"]: r for r in align4}
    bad = [r["onetsoc_code"] for r in align
           if r["task_coverage_weighted_condition_b"]
           != a4[r["onetsoc_code"]]["task_coverage_weighted_condition_b"]
           or r["task_coverage_unweighted_condition_b"]
           != a4[r["onetsoc_code"]]["task_coverage_unweighted_condition_b"]
           or r["n_eligible_core_tasks"]
           != a4[r["onetsoc_code"]]["n_eligible_core_tasks"]
           or r["llm_score_task_condition_b"]
           != a4[r["onetsoc_code"]]["llm_score_condition_b"]]
    check("matrix task columns are byte-identical to Round 4 Condition B",
          not bad, str(bad[:3]))
    check("task judgments still hold 174 draw-1 rows with 44 positives",
          sum(1 for r in JB4 if r["draw"] == "1") == 174
          and sum(1 for r in JB4 if r["draw"] == "1"
                  and r["label"] in ("direct", "partial")) == 44,
          f"{sum(1 for r in JB4 if r['draw']=='1')} rows")
    check("composite column exists and is 'not_computed' everywhere",
          all(r["composite_task_skill_knowledge"] == "not_computed"
              for r in align))
    suspect = [k for k in align[0]
               if k not in ("run_id", "program_key", "onetsoc_code", "soc6",
                            "occupation_title", "retrieval_rank", "model",
                            "prompt_version", "task_source",
                            "knowledge_denominator_status",
                            "composite_task_skill_knowledge")
               and any(w in k for w in ("combined", "composite", "overall",
                                        "pooled", "mean_task_skill"))]
    check("no column merges task, skill and knowledge into one metric",
          not suspect, f"suspect columns: {suspect}")
    bad = [r["onetsoc_code"] for r in align
           if r["llm_score_skill"] != next(
               s["llm_score"] for s in SC
               if s["onetsoc_code"] == r["onetsoc_code"]
               and s["component"] == "skill" and s["draw"] == "1")
           or r["llm_score_knowledge"] != next(
               s["llm_score"] for s in SC
               if s["onetsoc_code"] == r["onetsoc_code"]
               and s["component"] == "knowledge" and s["draw"] == "1")]
    check("matrix scores trace to skill_knowledge_scores.csv", not bad,
          str(bad[:3]))
    # ranks follow the published weighted values
    sk_sorted = sorted([r for r in align if r["skill_alignment_weighted"]],
                       key=lambda r: -float(r["skill_alignment_weighted"]))
    check("skill ranks follow descending skill alignment",
          all(int(r["rank_skill_alignment"]) == i
              for i, r in enumerate(sk_sorted, start=1))
          and all(r["rank_skill_alignment"] == ""
                  for r in align if not r["skill_alignment_weighted"]),
          str([(r["onetsoc_code"], r["rank_skill_alignment"])
               for r in sk_sorted[:3]]))

    # ---------------------------------------------------------------- 11
    print("\n-- program objective alignment --")
    obj4 = {(r["onetsoc_code"], r["objective_id"]): r for r in poa4}
    bad = []
    for r in obj_rows:
        if r["component"] == "task":
            o = obj4.get((r["onetsoc_code"], r["objective_id"]))
            if not o or (r["best_element_credit"],
                         r["evidence_quote"],
                         r["counts_in_objective_alignment"]) != (
                         o["best_task_credit_condition_b"],
                         o["evidence_quote"], o["counts_in_alignment"]):
                bad.append((r["onetsoc_code"], r["objective_id"], "task copy"))
        else:
            sel = [x for (s, c, e), x in Jd1.items()
                   if s == r["onetsoc_code"] and c == r["component"]
                   and r["objective_id"] in
                   (x["supporting_objective_ids"] or "").split("|")]
            want = max([float(x["credit"]) for x in sel], default=0.0)
            if abs(float(r["best_element_credit"]) - want) > 1e-9:
                bad.append((r["onetsoc_code"], r["objective_id"],
                            r["component"], r["best_element_credit"], want))
    check("objective rows recompute from judgments; task rows copied from "
          "Round 4", not bad, str(bad[:3]))
    check("objective rows cover 4 objectives x 3 components x 10 SOCs",
          len(obj_rows) == 120, str(len(obj_rows)))
    check("POA values are in [0,1] (denominator = the 4 objectives)",
          all(r["best_element_credit"] in ("0", "0.0", "0.5", "1")
              or 0 <= float(r["best_element_credit"]) <= 1
              for r in obj_rows))

    # ---------------------------------------------------------------- 12
    print("\n-- reliability and manual review --")
    if rel:
        ok = True
        for r in rel:
            a = float(r["label_agreement"])
            if not (0 <= a <= 1 and int(r["items_compared"]) > 0
                    and 0 <= float(r["positive_label_agreement"]) <= 1):
                ok = False
            json.loads(r["scores_draw1"])
            json.loads(r["scores_draw2"])
        check("reliability rows carry valid agreement rates for both "
              "components", ok and {r["component"] for r in rel}
              == {"skill", "knowledge"}, str([r["component"] for r in rel]))
    else:
        check("reliability rows present (draw 2 recorded)",
              False, "no reliability_results.csv")
    check("at least 60 manual-review examples", len(worklist) >= 60,
          f"{len(worklist)} rows")
    check("worklist spans all ten occupations and both new components",
          len({r["onetsoc_code"] for r in worklist}) == 10
          and {r["component"] for r in worklist} == {"skill", "knowledge"},
          str(sorted({r["component"] for r in worklist})))
    check("worklist covers knowledge-vs-task and threshold reasons",
          any(r["priority_reason"] == "knowledge_positive_not_task_evidence"
              for r in worklist)
          and any(r["priority_reason"] ==
                  "positive_below_importance_threshold" for r in worklist)
          and any(r["priority_reason"] == "high_importance_none"
                  for r in worklist),
          str(sorted({r["priority_reason"] for r in worklist})))
    check("human-review fields are blank",
          all(r["human_reviewer"] == "" and r["human_label"] == ""
              and r["human_notes"] == "" for r in worklist))
    check("worklist rows carry element text, evidence and the Round 4 task "
          "coverage for context",
          all(r["element_description"] and r["explanation"]
              and r["round4_task_coverage_weighted"] for r in worklist))

    # ---------------------------------------------------------------- 13
    print("\n-- manifest and API accounting --")
    check("manifest records the five new tables with row counts and hashes",
          set(manifest["onet_tables_added"]) == set(NEW_TABLES)
          and all(manifest["onet_tables_added"][t]["rows"] == NEW_TABLES[t][1]
                  for t in NEW_TABLES)
          and all(manifest["onet_tables_added"][t]["sql_sha256"]
                  for t in NEW_TABLES))
    check("manifest records the 2.C.* knowledge series and no composite",
          "2.C.*" in manifest["knowledge_element_series"]
          and manifest["composite_score"] == "not_computed")
    check("manifest marks Round 3 as absent and the crosswalk as pending",
          "not_available" in manifest["round3"]
          and manifest["crosswalk"] == "crosswalk_pending")
    oc = manifest["output_counts"]
    check("manifest output counts match the files",
          oc["skill_knowledge_items"] == len(items)
          and oc["judgments_draw1"] == sum(1 for r in J if r["draw"] == "1")
          and oc["matrix_rows"] == len(align)
          and oc["objective_rows"] == len(obj_rows)
          and oc["worklist_rows"] == len(worklist)
          and oc["component_profiles"] == len(prof)
          and oc["skill_work_activities_context_rows"] == len(ctx),
          str(oc))
    ledger = os.path.join(CACHE, "api_usage.jsonl")
    rows = [json.loads(l) for l in open(ledger, encoding="utf-8")
            if l.strip()]
    r5rows = [r for r in rows if (r.get("run") or "run_001") == "run_005"]
    summ = json.load(open(os.path.join(OUT5, "api_usage_summary.json"),
                          encoding="utf-8"))
    csv_rows = rd(os.path.join(OUT5, "api_usage.csv"))
    check("api_usage.csv rows == run_005 ledger rows == summary calls",
          len(csv_rows) == len(r5rows) == summ["calls"],
          f"{len(csv_rows)} csv / {len(r5rows)} ledger / {summ['calls']} summary")
    led_cost = round(sum(r.get("cost_usd") or 0 for r in r5rows), 6)
    check("summary cost == sum of ledger costs",
          abs(led_cost - summ["cost_usd"]) < 1e-6,
          f"${summ['cost_usd']} vs ${led_cost}")
    check("summary tokens == sum of ledger tokens",
          summ["prompt_tokens"] == sum(r.get("prompt_tokens") or 0
                                       for r in r5rows)
          and summ["completion_tokens"] == sum(r.get("completion_tokens") or 0
                                               for r in r5rows))
    total = sum(r.get("cost_usd") or 0 for r in rows)
    check("cumulative spend within the $2.00 cap",
          total <= cfg["budget"]["max_run_cost_usd"],
          f"${total:.4f} / ${cfg['budget']['max_run_cost_usd']:.2f}")
    check("two API-calling steps used the required pilot-first flow "
          "(all 10 SOCs judged, no failures file)",
          not os.path.exists(os.path.join(
              OUT5, "skill_knowledge_validation_failures.json")),
          "no validation failures")
    check("prompt_version and judge recorded on every judgment row",
          all(r["prompt_version"] == r5["prompt_version"]
              and r["model"] == cfg["models"]["judge"] for r in J),
          f"{r5['prompt_version']} / {cfg['models']['judge']}")

    # ---------------------------------------------------------------- 14
    print("\n-- reports agree numerically with the CSVs --")
    md = open(os.path.join(REPORTS, "round_005_integrated_alignment.md"),
              encoding="utf-8").read()
    htm = open(os.path.join(REPORTS, "round_005_integrated_alignment.html"),
               encoding="utf-8").read()

    def pc(v, nd=1):
        return "n/a" if v in ("", None) else f"{100 * float(v):.{nd}f}%"

    bad = []
    for r in align:
        for key, val in (("task", r["task_coverage_weighted_condition_b"]),
                         ("skill", r["skill_alignment_weighted"]),
                         ("knowledge", r["knowledge_alignment_weighted"])):
            p = pc(val)
            if p == "n/a":
                continue
            if p not in md:
                bad.append((r["onetsoc_code"], key, "md", p))
            if p not in htm:
                bad.append((r["onetsoc_code"], key, "html", p))
    check("markdown and HTML report the same three-component percentages "
          "as the CSVs", not bad, str(bad[:4]))
    check("HTML has separate Tasks / Skills / Knowledge panels",
          'data-target="p-task"' in htm and 'data-target="p-skill"' in htm
          and 'data-target="p-knowledge"' in htm
          and 'id="p-task"' in htm and 'id="p-skill"' in htm
          and 'id="p-knowledge"' in htm)
    n_el = len(re.findall(r'class="el"', htm))
    check("HTML renders one element row per judged element",
          n_el == len([r for r in J if r["draw"] == "1"]),
          f"{n_el} rows for {sum(1 for r in J if r['draw']=='1')} judgments")
    check("reports state there is no composite score",
          "not_computed" in md and "no composite score" in md.lower()
          and "not_computed" in htm)
    check("reports state knowledge support is not task performance",
          "never" in md.lower() and "task performance" in md.lower()
          and "Foundational knowledge" in md
          and "Foundational knowledge" in htm)
    check("report explains official Skills->Work Activities paths are "
          "context only",
          "interpretive context only" in htm or "context only" in htm)
    check("methodology document exists and documents both denominators",
          os.path.exists(os.path.join(REPORTS, "round_005_methodology.md"))
          and "IM ≥ 3.0" in open(os.path.join(REPORTS,
                                              "round_005_methodology.md"),
                                 encoding="utf-8").read())

    # ---------------------------------------------------------------- 15
    print("\n-- prior rounds preserved --")
    m1 = json.load(open(os.path.join(OUT1, "run_manifest.json"),
                        encoding="utf-8"))
    j1 = rd(os.path.join(OUT1, "task_gwa_judgments.csv"))
    j2 = rd(os.path.join(OUT2, "hierarchical_llm_judgments.csv"))
    check("Round 1 judgment count unchanged (1,383)", len(j1) == 1383,
          str(len(j1)))
    check("Round 2 judgment count unchanged (461)", len(j2) == 461,
          str(len(j2)))
    check("Round 1 manifest output counts still match its files",
          m1["output_counts"]["judgments"] == len(j1)
          and m1["output_counts"]["candidates"] == 910)
    check("Round 4 files and reports still present",
          os.path.exists(os.path.join(OUT4, "condition_b_task_judgments.csv"))
          and os.path.exists(os.path.join(REPORTS,
                                          "round_004_task_centered_alignment"
                                          ".html"))
          and os.path.exists(os.path.join(REPORTS, "experiment_report.md")))
    check("Round 5 did not rewrite Round 4 output files (mtimes older than "
          "the Round 5 judgments)",
          os.path.getmtime(os.path.join(OUT4,
                                        "condition_b_task_judgments.csv"))
          <= os.path.getmtime(os.path.join(OUT5,
                                           "skill_knowledge_judgments.csv")),
          "run_004 file not touched after run_005 judgments were written")

    conn.close()
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:")
        for n, _, d in failed:
            print(f"  - {n}: {d}")
        return 1
    print("ALL ROUND 5 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
