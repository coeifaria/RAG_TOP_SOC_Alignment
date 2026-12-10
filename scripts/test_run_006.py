#!/usr/bin/env python
"""Validation suite for Round 6 (DWA + course-level curriculum evidence).

    uv run --with numpy --with requests python scripts/test_run_006.py

Covers the Round 6 test list from agents.md/brief: official Task<->DWA
mappings, unique occupation-DWA evaluation rows, many-to-many handling with
no duplicated credit, no fabricated DWA importance, no DWA->Task credit
transfer, verbatim evidence, college/course control-number matching with no
cross-college contamination, required/elective pathway handling, source
provenance, explicit missing-data statuses, deterministic scoring arithmetic,
condition independence, preservation of Rounds 1/2/4/5, API accounting, no
credential exposure, and CSV/report agreement.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT2 = os.path.join(OUT1, "run_002")
OUT4 = os.path.join(OUT1, "run_004")
OUT5 = os.path.join(OUT1, "run_005")
OUT6 = os.path.join(OUT1, "run_006")
REPORTS = os.path.join(ROOT, "reports")
CACHE = os.path.join(ROOT, "cache")
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
VALID = set(CREDIT)
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
          + (f" -- {detail}" if detail else ""))
    return bool(ok)


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_006.json"),
              encoding="utf-8") as fh:
        r6 = json.load(fh)

    inv = rd(os.path.join(OUT6, "onet_soc_dwa_inventory.csv"))
    links = rd(os.path.join(OUT6, "onet_task_dwa_links.csv"))
    JA = rd(os.path.join(OUT6, "plo_dwa_judgments.csv"))
    JB = rd(os.path.join(OUT6, "course_dwa_judgments.csv"))
    JC = rd(os.path.join(OUT6, "course_task_judgments.csv"))
    align = rd(os.path.join(OUT6, "plo_dwa_alignment.csv"))
    comp = rd(os.path.join(OUT6, "round_006_soc_comparison.csv"))
    meth = rd(os.path.join(OUT6, "method_comparison.csv"))
    cons = rd(os.path.join(OUT6, "dwa_task_consistency.csv"))
    rel = rd(os.path.join(OUT6, "reliability_results.csv"))
    ident = rd(os.path.join(OUT6, "coci_program_identity_review.csv"))
    preq = rd(os.path.join(OUT6, "program_course_requirements.csv"))
    srcinv = rd(os.path.join(OUT6, "course_source_inventory.csv"))
    ev = rd(os.path.join(OUT6, "course_objectives_verified.csv"))
    pathw = rd(os.path.join(OUT6, "curriculum_pathway_evidence.csv"))
    worklist = rd(os.path.join(OUT6, "manual_review_worklist.csv"))
    manifest = json.load(open(os.path.join(OUT6, "run_manifest.json"),
                              encoding="utf-8"))
    J4 = rd(os.path.join(OUT4, "condition_b_task_judgments.csv"))
    align4 = rd(os.path.join(OUT4, "round_004_soc_alignment.csv"))

    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    conn.row_factory = sqlite3.Row
    q = conn.execute
    core = {(r["onetsoc_code"], str(r["task_id"])) for r in q(
        "select onetsoc_code, task_id from task_statements "
        "where task_type='Core'")}
    official = {(r["onetsoc_code"], str(r["task_id"]),
                 r["dwa_element_id"]) for r in q(
        "select onetsoc_code, task_id, dwa_element_id from tasks_to_dwas")}

    # ---------------------------------------------------------------- 1
    print("\n-- official Task <-> DWA mappings --")
    bad = []
    for r in links:
        if not r["dwa_element_id"]:
            continue
        key = (r["onetsoc_code"], r["task_id"], r["dwa_element_id"])
        if key not in official:
            bad.append(key)
        if (r["onetsoc_code"], r["task_id"]) not in core:
            bad.append(("not a Core task",) + key)
    check("every exported link is an official O*NET task->DWA row of an "
          "eligible Core Task", not bad, str(bad[:3]))
    check("all 174 eligible Core Tasks appear in the link export",
          len({(r["onetsoc_code"], r["task_id"]) for r in links}) == 174,
          str(len({(r["onetsoc_code"], r["task_id"]) for r in links})))
    db_counts = {r[0]: r[1] for r in q(
        "select onetsoc_code, count(distinct task_id) from task_statements "
        "where task_type='Core' group by 1")}
    exp_soc = {r["onetsoc_code"] for r in comp}
    check("per-SOC link coverage matches the database",
          all(len({r["task_id"] for r in links if r["onetsoc_code"] == s})
              == sum(1 for (a, t) in core if a == s) for s in exp_soc),
          str(sorted(exp_soc)[:3]))
    multi = {r["task_id"] for r in links if r["dwa_element_id"]
             and int(r["n_dwas_for_this_task"] or 0) > 1}
    check("multi-DWA Core Tasks preserved as several links (22 expected)",
          len(multi) == 22, str(len(multi)))

    # ---------------------------------------------------------------- 2
    print("\n-- unique occupation-DWA evaluation units --")
    keys = [(r["onetsoc_code"], r["dwa_element_id"]) for r in inv]
    check("inventory holds exactly one row per (SOC, DWA)",
          len(keys) == len(set(keys)) == 150,
          f"{len(keys)} rows / {len(set(keys))} unique")
    jkeys = ([(r["onetsoc_code"], r["dwa_element_id"]) for r in JA
              if r["draw"] == "1"]
             + [(r["onetsoc_code"], r["dwa_element_id"]) for r in JB
                if r["draw"] == "1"])
    check("conditions A and B judge each unit exactly once",
          len([k for k in jkeys[:150]]) == 150
          and len(set(jkeys[:150])) == 150
          and len(set(jkeys[150:])) == 150
          and set(jkeys[:150]) == set(jkeys[150:]) == set(keys),
          f"A={len(jkeys[:150])} B={len(jkeys[150:])}")
    # many-to-many: a DWA reached by 3 tasks still yields ONE scored row
    per_dwa_links = Counter((r["onetsoc_code"], r["dwa_element_id"])
                            for r in links if r["dwa_element_id"])
    repeated = [k for k, n in per_dwa_links.items() if n > 1]
    scored = Counter((r["onetsoc_code"], r["dwa_element_id"])
                     for r in JA if r["draw"] == "1")
    check("DWAs with several task links are NOT scored more than once",
          all(scored[k] == 1 for k in repeated) and len(scored) == 150,
          f"{len(repeated)} multi-linked units, scores {set(scored.values())}")
    cross = len(inv) - len({r["dwa_element_id"] for r in inv})
    check("DWA ids shared across SOCs stay separate evaluation units",
          cross == 26, str(cross))

    # ---------------------------------------------------------------- 3
    print("\n-- DWA weights: no fabricated importance --")
    check("inventory declares that O*NET publishes no native DWA importance",
          all(r["native_dwa_importance"] == "none_published_by_onet"
              for r in inv)
          and all("sensitivity" in r["derived_weight_status"]
                  for r in inv))
    suspicious = [k for k in inv[0]
                  if "importance" in k.lower()
                  and k not in ("native_dwa_importance",
                                "linked_core_task_importances",
                                "sum_linked_task_importance")]
    check("no column claims a native DWA importance rating",
          not suspicious, str(suspicious))
    # derived weights must sum to the linked task importance total per SOC
    bad = []
    for soc in exp_soc:
        want = sum(float(r["task_importance"] or 0)
                   for r in links if r["onetsoc_code"] == soc
                   and r["dwa_element_id"]) / 1.0
        # each task counted once: sum over unique tasks
        seen, want = set(), 0.0
        for r in links:
            if r["onetsoc_code"] != soc or not r["dwa_element_id"]:
                continue
            if r["task_id"] in seen:
                continue
            seen.add(r["task_id"])
            want += float(r["task_importance"] or 0)
        got = next((float(r["sum_derived_weight"]) for r in align
                    if r["onetsoc_code"] == soc and r["condition"] == "A"),
                   None)
        if got is None or abs(got - want) > 1e-3:
            bad.append((soc, got, round(want, 4)))
    check("derived DWA weights sum exactly to the linked Core Task "
          "importance (no double counting)", not bad, str(bad[:3]))

    # ---------------------------------------------------------------- 4
    print("\n-- no DWA -> Task credit transfer --")
    dwa_pos = [r for r in cons if r["row_type"] == "dwa_positive"]
    check("consistency rows are diagnostic only",
          all(r["credit_transferred_to_task"]
              in ("N (diagnostic only)",
                  "n/a (task judged directly)") for r in cons),
          str(Counter(r["credit_transferred_to_task"] for r in cons)))
    a4 = {r["onetsoc_code"]: r for r in align4}
    bad = [r["onetsoc_code"] for r in comp
           if r["R4_plo_task_weighted_coverage"]
           != a4[r["onetsoc_code"]]["task_coverage_weighted_condition_b"]
           or r["R4_n_core_tasks"]
           != a4[r["onetsoc_code"]]["n_eligible_core_tasks"]
           or r["R4_llm_score"]
           != a4[r["onetsoc_code"]]["llm_score_condition_b"]]
    check("Round 4 task columns are byte-identical to the baseline",
          not bad, str(bad[:3]))
    check("consistency classes come from the allowed set",
          {r["consistency_class"] for r in cons} <=
          set(r6["dwa_task_consistency_classes"])
          | {"task_positive_dwa_negative"},
          str(sorted({r["consistency_class"] for r in cons})))
    check("no composite score anywhere",
          all(r["composite"] == "not_computed" for r in comp)
          and manifest["composite_score"] == "not_computed"
          and not any("composite" in k for k in comp[0]
                      if comp[0][k] not in ("not_computed", "")),
          str([k for k in comp[0] if "composite" in k]))

    # ---------------------------------------------------------------- 5
    print("\n-- verbatim evidence --")
    profile = json.load(open(os.path.join(OUT1, "program_profile.json"),
                             encoding="utf-8"))
    plo = {o["objective_id"]: o["text"] for o in profile["objectives"]}
    desc_by_code = {r["course_control_number"]: r for r in ev
                    if r["status"] == "available"}
    bad = []
    for rows, kind in ((JA, "A"), (JB, "B"), (JC, "C")):
        for r in rows:
            if r["draw"] != "1" or r["label"] not in ("direct", "partial"):
                continue
            q = norm(r["evidence_quote"])
            if kind == "A":
                ids = [x for x in r["supporting_plo_ids"].split("|") if x]
                if not ids:
                    bad.append((kind, r["dwa_element_id"], "no plo id"))
                elif not any(q in norm(plo.get(o, "")) for o in ids):
                    bad.append((kind, r["dwa_element_id"], "quote not verbatim"))
                if r.get("evidence_type", "") not in ("", None):
                    bad.append((kind, "unexpected evidence_type"))
            else:
                cn = r["course_control_number"]
                if cn not in desc_by_code:
                    bad.append((kind, cn, "unknown control number"))
                elif not q in norm(desc_by_code[cn]["evidence_text_verbatim"]):
                    bad.append((kind, cn, "quote not verbatim"))
                if r["evidence_type"] != "catalog_description":
                    bad.append((kind, cn, "wrong tier"))
    check("every positive judgment carries a verbatim quote from its own "
          "source (PLO for A, course description for B/C)", not bad,
          str(bad[:4]))
    bad = []
    for rows, kind in ((JA, "A"), (JB, "B"), (JC, "C")):
        for r in rows:
            if r["draw"] != "1" or r["label"] in ("direct", "partial"):
                continue
            if r["evidence_quote"].strip() or (
                    kind != "A" and r["course_control_number"].strip()):
                bad.append((kind, r.get("dwa_element_id") or r.get("task_id")))
    check("negative/uncertain rows carry no evidence fields", not bad,
          str(bad[:4]))
    bad = [r.get("dwa_element_id") or r.get("task_id") for rows in (JA, JB, JC)
           for r in rows
           if r["label"] in ("direct", "partial")
           and not r["explanation"].strip()]
    check("every judgment carries an explanation", not bad, str(bad[:3]))
    bad = [(r["onetsoc_code"], r.get("task_id") or r["dwa_element_id"])
           for rows in (JA, JB, JC) for r in rows
           if "occupation description" in r["explanation"].lower()]
    check("no judgment cites the occupation description as evidence",
          not bad, str(bad[:3]))
    bad = [r["label"] for rows in (JA, JB, JC) for r in rows
           if r["label"] not in VALID
           or abs(float(r["credit"]) - CREDIT[r["label"]]) > 1e-9]
    check("labels and credits consistent in all three conditions",
          not bad, str(bad[:3]))

    # ---------------------------------------------------------------- 6
    print("\n-- college / course identity --")
    check("identity review selects exactly one candidate: Madera 43705",
          [r["verdict"] for r in ident].count("selected") == 1
          and next(r for r in ident if r["verdict"] == "selected")
          ["coci_control_number"] == "43705",
          str([(r["coci_college"], r["verdict"]) for r in ident]))
    check("both excluded candidates carry a documented reason",
          all(r["verdict_reason"].strip() for r in ident
              if r["verdict"] != "selected"))
    check("course set matched 21/21 for the selected college and fewer for "
          "the excluded ones",
          next(r for r in ident if r["verdict"] == "selected")
          ["program_courses_matched_dept_number_title"] == "21"
          and all(int(r["program_courses_matched_dept_number_title"]) < 21
                  for r in ident if r["verdict"] != "selected"),
          str([(r["coci_college"],
                r["program_courses_matched_dept_number_title"])
               for r in ident]))
    bad = [r for r in preq + srcinv + ev
           if r["college"] != "Madera Community College"
           or r["coci_control_number"] != "43705"]
    check("no cross-college curriculum contamination (every course row is "
          "Madera / control 43705)", not bad, str(len(bad)))
    # control numbers must resolve to the same course title at that college
    coci = {}
    with open(os.path.join(os.path.dirname(ROOT), "PerkinsVDashboard",
                           "data", "COCI-Course-Export-2026-07-24.csv"),
              encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["COLLEGE"] == "Madera":
                coci[r["CONTROL NUMBER (CB00)"]] = (
                    norm(r["TITLE (CB02)"]).upper(),
                    f"{r['DEPARTMENT NAME (CB01A)'].strip()} "
                    f"{r['DEPARTMENT NUMBER (CB01B)'].strip()}")
    bad = []
    for r in preq:
        cn = r["coci_course_control_number"]
        if not cn or cn not in coci:
            bad.append((r["course_code"], "missing control number"))
            continue
        title, code = coci[cn]
        if code.upper() != r["course_code"].upper():
            bad.append((r["course_code"], "control number maps to " + code))
        if title != norm(r["course_title_from_screenshot"]).upper():
            bad.append((r["course_code"], "title mismatch", title))
    check("every program course's control number resolves to the same course "
          "in the official COCI registry", not bad, str(bad[:3]))
    neg = [r["onetsoc_code"] for rows in (JB, JC) for r in rows
           if r["draw"] == "1" and r["course_control_number"]
           and r["course_control_number"] not in coci]
    check("no judgment cites a course control number outside the program",
          not neg, str(neg[:3]))

    # ---------------------------------------------------------------- 7
    print("\n-- required / elective pathway handling --")
    role_by_code = {r["course_code"]: r["course_role"] for r in preq}
    bad = []
    for rows in (JB, JC):
        for r in rows:
            if r["draw"] != "1" or r["label"] not in ("direct", "partial"):
                continue
            want = role_by_code.get(r["course_code"])
            if r["required_elective_status"] != want:
                bad.append((r["course_code"],
                            r["required_elective_status"], want))
            want_path = ("guaranteed" if want == "required_all_pathways"
                         else "conditional")
            if r["pathway_applicability"] != want_path:
                bad.append((r["course_code"], r["pathway_applicability"],
                            want_path))
    check("positive course judgments carry the correct required/elective "
          "status and pathway applicability", not bad, str(bad[:3]))
    g05 = next(p for p in pathw if p["requirement_group_id"] == "G05")
    check("the 12-unit group is reported as conditional with an unresolved "
          "selection rule (never as guaranteed)",
          g05["exposure_class"] == "conditional_pathway_only"
          and g05["pathway_rule_stated_in_source"] == "N"
          and "unresolved" in g05["coverage_bound_status"],
          g05["coverage_bound_status"][:70])
    req_groups = [p for p in pathw
                  if int(p["n_required_courses"]) > 0]
    check("required groups are derived from published units equal to the "
          "listed total (10 courses across 4 groups)",
          sum(int(p["n_required_courses"]) for p in req_groups) == 10
          and all(p["group_units_published"] == p["sum_listed_course_units"]
                  for p in req_groups),
          str([(p["requirement_group_id"], p["group_units_published"],
                p["sum_listed_course_units"]) for p in req_groups]))
    check("units are never used as competency weights",
          all(r["units_used_as_competency_weight"] == "N" for r in pathw))

    # ---------------------------------------------------------------- 8
    print("\n-- source provenance and missing-data statuses --")
    check("every course source row records a path and publication date",
          all(r["source_url_or_path"] and r["source_publication_date"]
              for r in srcinv), f"{len(srcinv)} rows")
    check("COCI registry is documented as providing no course objectives",
          all(r["registry_provides_objectives"] == "N" for r in srcinv))
    avail = [r for r in ev if r["status"] == "available"]
    unavail = [r for r in ev if r["status"] != "available"]
    check("evidence tiers are explicit: 21 available tier-4 rows, 63 "
          "recorded as unavailable",
          len(avail) == 21 and len(unavail) == 63
          and {r["evidence_tier_rank"] for r in avail} == {"4"}
          and {r["evidence_tier_rank"] for r in unavail} == {"1", "2", "3"},
          f"{len(avail)} avail / {len(unavail)} missing")
    check("unavailable rows are excluded from scoring and carry no text",
          all(r["usable_for_scoring"] == "N"
              and r["evidence_text_verbatim"] == ""
              and r["verification_status"] == "missing_recorded_not_scored"
              for r in unavail))
    def _cor(v):
        return "not_retrieved" in v or "not retrieved" in v
    check("Course Outline of Record status recorded as not retrieved "
          "(never invented)",
          all(_cor(r["course_outline_of_record"]) for r in srcinv)
          and _cor(manifest["missing_evidence"]["course_outlines_of_record"]))
    check("web-access limitation recorded in the manifest",
          "no web access" in manifest["missing_evidence"]["web_access"]
          or "unavailable" in manifest["missing_evidence"]["web_access"],
          manifest["missing_evidence"]["web_access"][:60])
    check("four PLOs independently re-verified from catalog page 182 "
          "(p.182 anchor recorded)",
          "p.182" in json.dumps(ident)
          and "M.8281.CA" in json.dumps(ident))

    # ---------------------------------------------------------------- 9
    print("\n-- deterministic scoring arithmetic --")
    JA1 = {(r["onetsoc_code"], r["dwa_element_id"]): r for r in JA
           if r["draw"] == "1"}
    JB1 = {(r["onetsoc_code"], r["dwa_element_id"]): r for r in JB
           if r["draw"] == "1"}
    JC1 = {(r["onetsoc_code"], r["task_id"]): r for r in JC
           if r["draw"] == "1"}
    inv_by = defaultdict(list)
    for r in inv:
        inv_by[r["onetsoc_code"]].append(r)
    bad = []
    for r in align:
        J = JA1 if r["condition"] == "A" else JB1
        n = len(inv_by[r["onetsoc_code"]])
        pos = sum(float(J[(r["onetsoc_code"], x["dwa_element_id"])]["credit"])
                  for x in inv_by[r["onetsoc_code"]]
                  if (r["onetsoc_code"], x["dwa_element_id"]) in J)
        if int(r["n_unique_dwas"]) != n:
            bad.append((r["onetsoc_code"], r["condition"], "n"))
        if r["dwa_alignment_unweighted"] and \
                abs(float(r["dwa_alignment_unweighted"]) - pos / n) > 1e-6:
            bad.append((r["onetsoc_code"], r["condition"], "alignment"))
    check("DWA alignment recomputed from judgments matches the published CSV",
          not bad, str(bad[:3]))
    check("all alignment and coverage values lie in [0,1]",
          all(0 <= float(r[k]) <= 1 for r in align for k in
              ("dwa_alignment_unweighted", "derived_weighted_sensitivity")
              if r[k])
          and all(0 <= float(r[k]) <= 1 for r in comp for k in
                  ("A_plo_dwa_unweighted", "B_course_dwa_unweighted",
                   "C_course_task_weighted_coverage",
                   "R4_plo_task_weighted_coverage") if r[k]))
    bad = []
    for r in comp:
        rows = [x for x in JC1 if x[0] == r["onetsoc_code"]]
        w = sum(float(JC1[k]["item_importance"]) * float(JC1[k]["credit"])
                for k in rows)
        s = sum(float(JC1[k]["item_importance"]) for k in rows)
        if r["C_course_task_weighted_coverage"] and \
                abs(float(r["C_course_task_weighted_coverage"]) - w / s) > 1e-6:
            bad.append((r["onetsoc_code"], "C weighted"))
        u = sum(float(JC1[k]["credit"]) for k in rows) / len(rows)
        if abs(float(r["C_course_task_unweighted_coverage"]) - u) > 1e-6:
            bad.append((r["onetsoc_code"], "C unweighted"))
    check("Condition C task coverage recomputed from judgments matches",
          not bad, str(bad[:3]))
    check("every eligible Core Task judged once in Condition C",
          len(JC1) == 174
          and len({k for k in JC1}) == 174,
          str(len(JC1)))

    # ---------------------------------------------------------------- 10
    print("\n-- condition independence --")
    pa = open(os.path.join(OUT6, "prompt_packet_round6_condition_a.txt"),
              encoding="utf-8").read()
    pb = open(os.path.join(OUT6, "prompt_packet_round6_condition_b.txt"),
              encoding="utf-8").read()
    pcc = open(os.path.join(OUT6, "prompt_packet_round6_condition_c.txt"),
               encoding="utf-8").read()
    check("the three prompt packets are materially different",
          len({hash(pa), hash(pb), hash(pcc)}) == 3)
    check("condition A carries the four PLOs and no course descriptions",
          all(o["text"][:40] in pa for o in profile["objectives"])
          and "VERIFIED COURSE-LEVEL CURRICULUM EVIDENCE" not in pa)
    check("conditions B and C carry course evidence and no PLO texts",
          "VERIFIED COURSE-LEVEL CURRICULUM EVIDENCE" in pb
          and "VERIFIED COURSE-LEVEL CURRICULUM EVIDENCE" in pcc
          and not any(o["text"][:40] in pb for o in profile["objectives"])
          and not any(o["text"][:40] in pcc
                      for o in profile["objectives"]))
    check("B targets DWAs, C targets Core Tasks (different item sets)",
          "DETAILED WORK ACTIVITIES" in pb and "CORE TASKS" in pcc
          and "DETAILED WORK ACTIVITIES" not in pcc)
    check("no condition shows the judge another condition's judgments",
          all(s not in pb + pcc for s in ("Round 4", "task_coverage",
                                          "llm_score")))
    check("Round 4/5 judgments are never re-used as Round 6 rows",
          not any(r["run_id"] != "run_006" for rows in (JA, JB, JC)
                  for r in rows)
          and all(r["condition"] in ("A", "B", "C")
                  for rows in (JA, JB, JC) for r in rows))

    # ---------------------------------------------------------------- 11
    print("\n-- prior rounds preserved --")
    j1 = rd(os.path.join(OUT1, "task_gwa_judgments.csv"))
    j2 = rd(os.path.join(OUT2, "hierarchical_llm_judgments.csv"))
    j5 = rd(os.path.join(OUT5, "skill_knowledge_judgments.csv"))
    check("Round 1 judgment count unchanged (1,383)", len(j1) == 1383,
          str(len(j1)))
    check("Round 2 judgment count unchanged (461)", len(j2) == 461,
          str(len(j2)))
    check("Round 5 judgment count unchanged (679 draw-1 rows)",
          sum(1 for r in j5 if r["draw"] == "1") == 679,
          str(sum(1 for r in j5 if r["draw"] == "1")))
    check("Round 4 judgments unchanged (174 draw-1 rows, 44 positive)",
          sum(1 for r in J4 if r["draw"] == "1") == 174
          and sum(1 for r in J4 if r["draw"] == "1"
                  and r["label"] in ("direct", "partial")) == 44)
    check("Round 4/5 files predate the Round 6 outputs (not rewritten)",
          os.path.getmtime(os.path.join(OUT4,
                                        "condition_b_task_judgments.csv"))
          <= os.path.getmtime(os.path.join(OUT6,
                                           "plo_dwa_judgments.csv"))
          and os.path.getmtime(os.path.join(OUT5,
                                            "skill_knowledge_judgments.csv"))
          <= os.path.getmtime(os.path.join(OUT6,
                                           "plo_dwa_judgments.csv")))
    check("Round 3 still documented as never executed",
          "not_available" in manifest["round3"])
    check("crosswalk still pending", manifest["crosswalk"] == "crosswalk_pending")

    # ---------------------------------------------------------------- 12
    print("\n-- API accounting and credentials --")
    ledger = os.path.join(CACHE, "api_usage.jsonl")
    rows = [json.loads(l) for l in open(ledger, encoding="utf-8")
            if l.strip()]
    r6rows = [r for r in rows if (r.get("run") or "run_001") == "run_006"]
    summ = json.load(open(os.path.join(OUT6, "api_usage_summary.json"),
                          encoding="utf-8"))
    csv_rows = rd(os.path.join(OUT6, "api_usage.csv"))
    check("api_usage.csv rows == run_006 ledger rows == summary calls",
          len(csv_rows) == len(r6rows) == summ["calls"],
          f"{len(csv_rows)} csv / {len(r6rows)} ledger / {summ['calls']} summary")
    led = round(sum(r.get("cost_usd") or 0 for r in r6rows), 6)
    check("summary cost == sum of ledger costs",
          abs(led - summ["cost_usd"]) < 1e-6,
          f"${summ['cost_usd']} vs ${led}")
    check("summary tokens == sum of ledger tokens",
          summ["prompt_tokens"] == sum(r.get("prompt_tokens") or 0
                                       for r in r6rows)
          and summ["completion_tokens"] == sum(r.get("completion_tokens") or 0
                                               for r in r6rows))
    total = sum(r.get("cost_usd") or 0 for r in rows)
    check("cumulative spend within the $2.00 cap",
          total <= cfg["budget"]["max_run_cost_usd"],
          f"${total:.4f} / ${cfg['budget']['max_run_cost_usd']:.2f}")
    check("reasoning tokens recorded where reported",
          all("reasoning_tokens" in r for r in r6rows),
          f"{sum(r.get('reasoning_tokens') or 0 for r in r6rows):,}")
    check("judge and prompt version recorded on every judgment row",
          all(r["model"] == cfg["models"]["judge"]
              and r["prompt_version"] == r6["prompt_version"]
              for rows2 in (JA, JB, JC) for r in rows2))
    keys = {}
    with open(os.path.join(ROOT, ".Renviron"), encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                keys[k.strip()] = v.strip().strip('"').strip("'")
    blobs = []
    for root, _, files in os.walk(OUT6):
        for f in files:
            blobs.append(open(os.path.join(root, f), encoding="utf-8",
                              errors="ignore").read())
    for f in ("round_006_dwa_course_alignment.html",
              "round_006_dwa_course_alignment.md",
              "round_006_methodology.md"):
        p = os.path.join(REPORTS, f)
        if os.path.exists(p):
            blobs.append(open(p, encoding="utf-8", errors="ignore").read())
    leaked = [k for k, v in keys.items() if "KEY" in k and v
              and any(v in b for b in blobs)]
    check("no credential value in any Round 6 output or report",
          not leaked, str(leaked))
    check("no validation-failure artifacts remain",
          not any(f.endswith("_validation_failures.json")
                  for f in os.listdir(OUT6)), str(os.listdir(OUT6)[:6]))

    # ---------------------------------------------------------------- 13
    print("\n-- reports agree with the CSVs --")
    md = open(os.path.join(REPORTS, "round_006_dwa_course_alignment.md"),
              encoding="utf-8").read()
    htm = open(os.path.join(REPORTS, "round_006_dwa_course_alignment.html"),
               encoding="utf-8").read()
    bad = []
    for r in comp:
        for key, val in (("R4", r["R4_plo_task_weighted_coverage"]),
                         ("A", r["A_plo_dwa_unweighted"]),
                         ("B", r["B_course_dwa_unweighted"]),
                         ("C", r["C_course_task_weighted_coverage"])):
            p = pc(val)
            if p == "n/a":
                continue
            if p not in md:
                bad.append((r["onetsoc_code"], key, "md"))
            if p not in htm:
                bad.append((r["onetsoc_code"], key, "html"))
    check("markdown and HTML show the same four-condition percentages",
          not bad, str(bad[:4]))
    flat = htm.replace("'", '"')
    check("HTML has sections A-G with filters",
          all(f"Section {s} " in htm for s in "ABCDEFG")
          and all(f'id="{f}"' in flat
                  for f in ("f-soc", "f-tgt", "f-ev", "f-label",
                            "f-course", "f-q")))
    n_rows = len(re.findall(r"data-row", htm))
    check("HTML renders the detailed DWA evidence (150 unique units)",
          n_rows >= 150, f"{n_rows} data-row attributes")
    check("HTML separates required from conditional courses visually",
          "b-required_all_pathways" in htm
          and "b-conditional_selection_rule_unpublished" in htm)
    check("reports state that no credit transfers between DWAs and tasks",
          "no credit" in md.lower() or "never transferred" in md.lower()
          or "no credit is transferred" in htm.lower())
    check("reports never call a higher positive count better",
          "not improvements" in md.lower()
          or "not treated as better" in md.lower())
    mtext = open(os.path.join(REPORTS, "round_006_methodology.md"),
                 encoding="utf-8").read().lower()
    check("methodology documents the derived weight formula and the "
          "evidence hierarchy",
          "derived_weighted_sensitivity" in mtext
          and "evidence hierarchy" in mtext
          and "no occupation-specific dwa importance" in mtext
          and "splits each linked core task's im rating equally" in mtext)
    # numbers in the method table must match method_comparison.csv
    for m in meth:
        if f"**{m['n_positive']}**" not in md:
            bad.append((m["condition"], "positive count missing from md"))
    check("method comparison positives appear in the markdown", not bad,
          str(bad[:3]))

    # ---------------------------------------------------------------- 14
    print("\n-- reliability and manual review --")
    check("reliability rows exist for conditions A, B and C",
          {r["condition"] for r in rel} == {"A", "B", "C"}
          and all(0 <= float(r["label_agreement"]) <= 1
                  and int(r["items_compared"]) > 0
                  and 0 <= float(r["positive_negative_agreement"]) <= 1
                  for r in rel),
          str([(r["condition"], r["label_agreement"]) for r in rel]))
    check("manual review worklist has at least 80 rows",
          len(worklist) >= 80, f"{len(worklist)} rows")
    check("worklist spans all ten occupations",
          len({r["onetsoc_code"] for r in worklist}) == 10,
          str(len({r["onetsoc_code"] for r in worklist})))
    need = {"partial_dwa_match", "dwa_positive_task_negative",
            "task_positive_dwa_negative",
            "course_evidence_changes_classification",
            "activity_shared_across_socs", "required_course_evidence",
            "high_importance_positive_task", "round4_questionable_partial",
            "unsupported_dwa"}
    # reasons that only exist if the underlying evidence exists
    n_direct = sum(1 for rows in (JA, JB) for r in rows
                   if r["draw"] == "1" and r["label"] == "direct")
    n_cond_pos = sum(1 for r in JC if r["draw"] == "1"
                     and r["label"] in ("direct", "partial")
                     and r["required_elective_status"] !=
                     "required_all_pathways")
    if n_direct:
        need.add("direct_dwa_match")
    if n_cond_pos:
        need.add("conditional_course_evidence")
    have = {r["priority_reason"] for r in worklist}
    check("worklist covers every required stratification reason for which "
          "evidence exists", need <= have, f"missing: {sorted(need - have)}")
    check("absent stratification reasons are absent because the evidence is "
          "(direct DWA matches: 0, conditional-course positives: 0)",
          (("direct_dwa_match" not in have) == (n_direct == 0))
          and (("conditional_course_evidence" not in have)
               == (n_cond_pos == 0)),
          f"direct={n_direct} conditional_positive={n_cond_pos}")
    check("human-review fields are blank",
          all(r["human_reviewer"] == "" and r["human_label"] == ""
              and r["human_notes"] == "" and r["reviewed_date"] == ""
              for r in worklist))
    check("LLM judgments are not treated as ground truth (worklist carries "
          "no human labels pre-filled)",
          all(r["human_label"] == "" for r in worklist))
    check("manifest records output counts that match the files",
          manifest["output_counts"]["dwa_inventory_rows"] == len(inv)
          and manifest["output_counts"]["plo_dwa_judgments"] == len(JA)
          and manifest["output_counts"]["course_dwa_judgments"] == len(JB)
          and manifest["output_counts"]["course_task_judgments"] == len(JC)
          and manifest["output_counts"]["consistency_rows"] == len(cons)
          and manifest["output_counts"]["worklist_rows"] == len(worklist),
          str(manifest["output_counts"]))

    conn.close()
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:")
        for n, _, d in failed:
            print(f"  - {n}: {d}")
        return 1
    print("ALL ROUND 6 CHECKS PASSED")
    return 0


def pc(v, nd=1):
    return "n/a" if v in ("", None) else f"{100 * float(v):.{nd}f}%"


if __name__ == "__main__":
    raise SystemExit(main())
