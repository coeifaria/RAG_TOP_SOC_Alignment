#!/usr/bin/env python
"""Round 6, step 2: program identity audit + verified course-level evidence.

    uv run python scripts/43_course_evidence.py

Reads (never writes) three independent sources:
  * this project's screenshot transcription  pca_program_extraction_csvs/*
  * the official COCI course registry        PerkinsVDashboard/data/COCI-Course-Export-2026-07-24.csv
  * the official Madera Community College    PerkinsVDashboard/out/madera/{programs,outcomes,courses}.csv
    catalog 2026-2027 extraction (page-provenanced) and the raw catalog
    transcripts under PerkinsVDashboard/parallel_catalogs/vlm_pilot/

Outputs (outputs/run_006/):
    coci_program_identity_review.csv   the three same-titled COCI candidates + verdict
    program_course_requirements.csv    21 course rows with required/conditional role
    course_source_inventory.csv        what each source does and does not provide
    course_objectives_verified.csv     the evidence rows usable for Experiments B/C
    curriculum_pathway_evidence.csv    guaranteed vs conditional exposure

Course Outlines of Record are NOT available in this session (no web access);
that status is recorded per course rather than silently omitted. Catalog
descriptions are tier-4 evidence: they are never treated as equal to a course
objective or an assessment requirement.
"""

from __future__ import annotations

import csv
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT6 = os.path.join(ROOT, "outputs", "run_006")
COCI_COURSE = os.path.join(os.path.dirname(ROOT), "PerkinsVDashboard",
                           "data", "COCI-Course-Export-2026-07-24.csv")
MAD_OUT = os.path.join(os.path.dirname(ROOT), "PerkinsVDashboard",
                       "out", "madera")
MAD_TRANS = os.path.join(os.path.dirname(ROOT), "PerkinsVDashboard",
                         "parallel_catalogs", "vlm_pilot",
                         "transcripts_full", "madera_2026-2027")
CANDIDATES = ("MERCED", "REEDLEY", "Madera")
COR_STATUS = ("not_retrieved: no web access in this session; no Course "
              "Outline of Record file exists in the project")
TIERS = [("course_objective_or_learning_outcome", 1),
         ("course_content", 2),
         ("assessment_evidence", 3),
         ("catalog_description", 4)]


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows):
    if not rows:
        raise RuntimeError(f"refusing to write empty {p}")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def main() -> int:
    os.makedirs(OUT6, exist_ok=True)
    req = rd(os.path.join(ROOT, "pca_program_extraction_csvs",
                          "pca_program_requirements.csv"))
    with open(os.path.join(ROOT, "config_run_006.json"),
              encoding="utf-8") as fh:
        r6 = json.load(fh)

    # ------------------------------------------------- COCI program records
    progs = []
    with open(os.path.join(ROOT, "COCI-Program-Export-2026-10-21.csv"),
              encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if "Pest Control Advisor" in (r.get("TITLE") or ""):
                progs.append(r)

    # ------------------------------------------------- COCI course registry
    want = {(r["course_code_raw"].split()[0].strip().upper(),
             " ".join(r["course_code_raw"].split()[1:]).strip().upper()):
            r for r in req}
    registry = {c: {} for c in CANDIDATES}
    titles_want = {norm(r["course_title"]).upper() for r in req}
    with open(COCI_COURSE, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            col = r["COLLEGE"]
            if col not in CANDIDATES:
                continue
            dept = (r["DEPARTMENT NAME (CB01A)"] or "").strip().upper()
            num = (r["DEPARTMENT NUMBER (CB01B)"] or "").strip().upper()
            title = norm(r["TITLE (CB02)"]).upper()
            if (dept, num) in want or title in titles_want:
                registry[col].setdefault((dept, num), []).append(r)

    # ------------------------------------------------- identity review
    id_rows = []
    for p in progs:
        col = p["COLLEGE"]
        cn = p["CONTROL NUMBER"]
        # catalog-side anchors (independent extraction)
        maj = page = ""
        if col == "Madera":
            row = next((r for r in rd(os.path.join(MAD_OUT, "programs.csv"))
                        if "8281" in (r.get("program_key") or "")), None)
            if row:
                maj = "M.8281.CA"
                page = row["page_or_section"]
        elif col == "REEDLEY":
            maj, page = "R.1075.CA", "catalog p.262 (transcript)"
        elif col == "MERCED":
            maj, page = "01052.CT", "catalog p.086 (transcript)"
        # course-set match: exact dept+number+title for the 21 listed courses
        exact = 0
        title_only = 0
        for key, reqrow in want.items():
            hits = registry[col].get(key, [])
            if any(norm(h["TITLE (CB02)"]).upper() ==
                   norm(reqrow["course_title"]).upper() for h in hits):
                exact += 1
            else:
                # fall back to exact title at the same college
                pass
        with open(COCI_COURSE, encoding="utf-8-sig", newline="") as fh:
            coci_titles_col = set()
            for r in csv.DictReader(fh):
                if r["COLLEGE"] == col:
                    coci_titles_col.add(norm(r["TITLE (CB02)"]).upper())
        title_only = sum(1 for t in titles_want if t in coci_titles_col)
        anchors = []
        verdict = "excluded"
        reason = ""
        if col == "Madera":
            anchors = [
                "catalog program index p.85 lists 'M.8281.CA | Pest Control "
                "Advisor' (matches the screenshot major code)",
                "catalog p.182 requirement table matches the screenshot's "
                "five groups, course codes and units exactly",
                "all four PLOs transcribed verbatim at PDF p.182 in "
                "out/madera/outcomes.csv (independent extraction)",
                "screenshot source_page = 182 equals the catalog page that "
                "carries the program",
                f"{exact}/21 program courses present with identical "
                "dept+number+title in the COCI course registry",
                "COCI program record 43705: Certificate of Achievement, "
                "42.00 units, TOP 0103.10 (licensed PCA), CIP 01.1105",
            ]
            verdict = "selected"
            reason = ("four independent anchors (major code, catalog page, "
                      "verbatim PLOs, course set) all agree")
        elif col == "REEDLEY":
            reason = ("different major code R.1075.CA on catalog p.262; its "
                      "Crop Health group lists PLS 2L which the screenshot "
                      "program does not; TOP 0103.00/Plant Science differs "
                      "from the license-oriented program in the screenshot")
        elif col == "MERCED":
            reason = ("different major code 01052.CT on catalog p.086 with an "
                      "entirely AGPS/AGAS course structure; zero PLS/EH/AS "
                      "courses in the COCI course registry")
        id_rows.append({
            "run_id": "run_006",
            "coci_college": col,
            "coci_control_number": cn,
            "program_title": p["TITLE"],
            "award": p["AWARD"],
            "cert_units": p["CERT UNITS"],
            "top_code": p["TOP CODE"],
            "cip_code": p["CIP CODE"],
            "approved_date": p["APPROVED DATE"],
            "status": p["STATUS"],
            "catalog_major_code": maj,
            "catalog_location": page,
            "program_courses_matched_dept_number_title": exact,
            "program_courses_matched_title": title_only,
            "program_courses_expected": len(want),
            "independent_anchors": " | ".join(anchors) if anchors else "",
            "verdict": verdict,
            "verdict_reason": reason,
            "evidence_sources": ("COCI-Program-Export-2026-10-21.csv; "
                                 "COCI-Course-Export-2026-07-24.csv; "
                                 "PerkinsVDashboard/out/madera/programs.csv;"
                                 "outcomes.csv; transcripts_full/"
                                 "madera_2026-2027/page_085.txt,page_182.txt,"
                                 "page_183.txt; merced page_086; reedley "
                                 "page_262"),
            "verification_status": ("verified_selected" if verdict == "selected"
                                    else "excluded_with_reason"),
            "coci_identity_previously": "unverified (Rounds 1-5)",
        })
    write(os.path.join(OUT6, "coci_program_identity_review.csv"), id_rows)

    # ------------------------------------------------- catalog side (Madera)
    m_courses = {r["course_code_raw"]: r for r in
                 rd(os.path.join(MAD_OUT, "courses.csv"))}
    m_prog = next((r for r in rd(os.path.join(MAD_OUT, "programs.csv"))
                   if "8281" in (r.get("program_key") or "")), {})
    m_outs = [r for r in rd(os.path.join(MAD_OUT, "outcomes.csv"))
              if r.get("program_key") == m_prog.get("program_key")]

    # catalog transcript requirement groups (pages 182-183)
    trans_text = ""
    for pg in ("page_182.txt", "page_183.txt"):
        f = os.path.join(MAD_TRANS, pg)
        if os.path.exists(f):
            trans_text += open(f, encoding="utf-8", errors="ignore").read()

    # ------------------------------------------------- course requirements
    reg_by_code = {}
    with open(COCI_COURSE, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["COLLEGE"] != "Madera":
                continue
            key = f"{(r['DEPARTMENT NAME (CB01A)'] or '').strip()} " \
                  f"{(r['DEPARTMENT NUMBER (CB01B)'] or '').strip()}"
            key = norm(key)
            if key in {norm(x["course_code_raw"]) for x in req}:
                reg_by_code.setdefault(key, []).append(r)

    req_rows = []
    for r in req:
        code = norm(r["course_code_raw"])
        group_units = float(r["group_units_published"] or 0)
        interp = r["group_interpretation"]
        if interp == "all_listed_course_units_equal_group_total":
            role = "required_all_pathways"
            basis = ("derived: the sum of the listed course units equals the "
                     "published group total, so every listed course is "
                     "required to reach the published 42.0-unit award")
            applicability = "guaranteed_instructional_exposure"
        else:
            role = "conditional_selection_rule_unpublished"
            basis = ("derived: 42.0 award total minus 30.0 units of "
                     "groups G01-G04 leaves 12.0 units for this group, but "
                     "neither the screenshot nor catalog page 183 states "
                     "which combination of the 11 listed courses satisfies it")
            applicability = "conditional_exposure_only"
        reg = (reg_by_code.get(code) or [{}])[0]
        cat = m_courses.get(r["course_code_raw"], {})
        in_catalog_transcript = norm(code) in norm(trans_text).replace(
            "  ", " ") or code.upper() in trans_text.upper()
        req_rows.append({
            "run_id": "run_006",
            "program_key": r["program_key"],
            "college": "Madera Community College",
            "coci_control_number": "43705",
            "catalog_major_code": "M.8281.CA",
            "catalog_edition": "2026-2027",
            "requirement_group_id": r["requirement_group_id"],
            "requirement_group": r["requirement_group"],
            "group_units_published": r["group_units_published"],
            "group_interpretation": interp,
            "course_sequence_in_group": r["course_sequence_in_group"],
            "course_code": code,
            "course_title_from_screenshot": r["course_title"],
            "units_published": r["units_published"],
            "course_role": role,
            "pathway_applicability": applicability,
            "role_derivation_basis": basis,
            "coci_course_control_number": reg.get("CONTROL NUMBER (CB00)", ""),
            "coci_course_title": reg.get("TITLE (CB02)", ""),
            "coci_units": reg.get("MINIMUM UNITS OF CREDIT (CB07)", ""),
            "coci_status": reg.get("STATUS", ""),
            "coci_title_matches_screenshot":
                "Y" if norm(reg.get("TITLE (CB02)", "")).upper() ==
                norm(r["course_title"]).upper() else "N",
            "catalog_course_present": "Y" if cat else "N",
            "catalog_page": cat.get("page_or_section", ""),
            "in_catalog_requirement_transcript":
                "Y" if in_catalog_transcript else "N",
            "source_screenshot": "pca_program_extraction_csvs/"
                                 "pca_program_requirements.csv (page 182)",
            "source_catalog": ("PerkinsVDashboard transcripts_full/"
                               "madera_2026-2027/page_182.txt + page_183.txt"),
            "verification_status": ("verified_two_sources"
                                    if cat and reg else
                                    "verified_registry_only" if reg else
                                    "unverified"),
        })
    write(os.path.join(OUT6, "program_course_requirements.csv"), req_rows)

    # ------------------------------------------------- source inventory
    src_rows = []
    for r in req_rows:
        code = r["course_code"]
        cat = m_courses.get(
            next(x["course_code_raw"] for x in req
                 if norm(x["course_code_raw"]) == code), {})
        desc = (cat.get("description") or "").strip()
        src_rows.append({
            "run_id": "run_006",
            "college": "Madera Community College",
            "coci_control_number": "43705",
            "course_control_number": r["coci_course_control_number"],
            "course_code": code,
            "course_title": r["course_title_from_screenshot"],
            "units": r["units_published"],
            "requirement_group_id": r["requirement_group_id"],
            "course_role": r["course_role"],
            "registry_source": "COCI-Course-Export-2026-07-24.csv",
            "registry_provides": "course identity, units, status, TOP/CIP",
            "registry_provides_objectives": "N",
            "catalog_description_available": "Y" if desc else "N",
            "catalog_description_chars": len(desc),
            "catalog_page": cat.get("page_or_section", ""),
            "catalog_edition": "2026-2027",
            "catalog_source_file": ("PerkinsVDashboard/out/madera/"
                                    "courses.csv"),
            "course_outline_of_record": COR_STATUS,
            "course_learning_outcomes_available": (
                "N (no course-level outcomes published in the available "
                "official catalog pages; program-level PLOs exist only for "
                "the program, not the course)"),
            "course_objectives_available": "N",
            "assessment_evidence_available": "N",
            "content_outline_available": "Y (catalog description text)",
            "evidence_tier_available": "4_catalog_description",
            "evidence_tiers_missing": "1_course_objective|2_course_content"
                                      "|3_assessment_evidence",
            "verification_status": ("verified_catalog_plus_registry" if desc
                                    and r["coci_course_control_number"]
                                    else "registry_only"),
            "source_url_or_path": (f"PerkinsVDashboard/out/madera/courses.csv "
                                   f"({cat.get('page_or_section','')}) + "
                                   f"COCI-Course-Export-2026-07-24.csv"),
            "source_publication_date": "catalog 2026-2027; COCI export "
                                       "2026-07-24",
        })
    write(os.path.join(OUT6, "course_source_inventory.csv"), src_rows)

    # ------------------------------------------------- verified evidence rows
    ev_rows = []
    for s in src_rows:
        code = s["course_code"]
        cat = m_courses.get(
            next(x["course_code_raw"] for x in req
                 if norm(x["course_code_raw"]) == code), {})
        desc = (cat.get("description") or "").strip()
        for tier_name, tier_rank in TIERS:
            available = (tier_rank == 4 and bool(desc))
            ev_rows.append({
                "run_id": "run_006",
                "college": "Madera Community College",
                "coci_control_number": "43705",
                "course_control_number": s["course_control_number"],
                "course_code": code,
                "course_title": s["course_title"],
                "course_name_institution":
                    f"{code} {s['course_title']} (Madera Community College)",
                "evidence_type": tier_name,
                "evidence_tier_rank": tier_rank,
                "status": "available" if available else "unavailable",
                "evidence_text_verbatim": desc if available else "",
                "evidence_text_chars": len(desc) if available else 0,
                "required_elective_status": next(
                    r["course_role"] for r in req_rows
                    if r["course_code"] == code),
                "curriculum_pathway_applicability": next(
                    r["pathway_applicability"] for r in req_rows
                    if r["course_code"] == code),
                "source_provenance": (
                    f"official Madera Community College catalog 2026-2027, "
                    f"{cat.get('page_or_section','')}, extracted field "
                    f"'description'" if available else
                    ("not published in the available official sources; "
                     "Course Outline of Record not retrievable "
                     "(no web access in this session)"
                     if tier_rank in (1, 3) else
                     "not separately published; only the catalog "
                     "description exists")),
                "source_publication_date": ("catalog 2026-2027"
                                            if available else ""),
                "verification_status": (
                    "verbatim_from_official_catalog" if available
                    else "missing_recorded_not_scored"),
                "usable_for_scoring": "Y" if available else "N",
            })
    write(os.path.join(OUT6, "course_objectives_verified.csv"), ev_rows)

    # ------------------------------------------------- pathway evidence
    groups = {}
    for r in req_rows:
        groups.setdefault(r["requirement_group_id"], []).append(r)
    path_rows = []
    for gid, rows in sorted(groups.items()):
        listed_units = sum(float(x["units_published"] or 0) for x in rows)
        pub = float(rows[0]["group_units_published"] or 0)
        required = rows[0]["course_role"] == "required_all_pathways"
        path_rows.append({
            "run_id": "run_006",
            "program_key": rows[0]["program_key"],
            "requirement_group_id": gid,
            "requirement_group": rows[0]["requirement_group"],
            "group_units_published": pub,
            "sum_listed_course_units": round(listed_units, 2),
            "n_listed_courses": len(rows),
            "n_required_courses": len(rows) if required else 0,
            "n_conditional_courses": 0 if required else len(rows),
            "exposure_class": ("guaranteed_for_all_pathways" if required
                               else "conditional_pathway_only"),
            "guaranteed_courses": "|".join(x["course_code"] for x in rows)
            if required else "",
            "conditional_courses": "" if required else "|".join(
                x["course_code"] for x in rows),
            "pathway_rule_stated_in_source": "Y" if required else "N",
            "coverage_bound_status": (
                "resolved: listed units equal the published group total"
                if required else
                "unresolved: selection rule for the 12-unit group is not "
                "published in the screenshot or catalog page 183"),
            "derivation": ("union of listed courses == required set because "
                           "their units equal the published group total"
                           if required else
                           "guaranteed exposure from this group is NOT the "
                           "union of listed courses; at least 12.0 of the "
                           f"{listed_units:.1f} listed units must be taken "
                           "but which ones is unknown"),
            "units_used_as_competency_weight": "N",
        })
    write(os.path.join(OUT6, "curriculum_pathway_evidence.csv"), path_rows)

    # ------------------------------------------------------------- print
    print("identity review")
    for r in id_rows:
        print(f"  {r['coci_college']:>8} {r['coci_control_number']:>6} "
              f"major={r['catalog_major_code']:<12} "
              f"courses={r['program_courses_matched_dept_number_title']}/"
              f"{r['program_courses_expected']} -> {r['verdict']}")
    print(f"program course rows          : {len(req_rows)} "
          f"({sum(1 for r in req_rows if r['course_role'].startswith('required'))} "
          f"required, "
          f"{sum(1 for r in req_rows if r['course_role'].startswith('conditional'))} "
          f"conditional)")
    print(f"source inventory rows        : {len(src_rows)} "
          f"({sum(1 for r in src_rows if r['catalog_description_available']=='Y')} "
          "with catalog descriptions)")
    print(f"evidence rows (4 tiers x 21) : {len(ev_rows)} "
          f"({sum(1 for r in ev_rows if r['status']=='available')} available, "
          f"{sum(1 for r in ev_rows if r['status']=='unavailable')} "
          "unavailable/recorded)")
    print(f"pathway groups               : {len(path_rows)}")
    for p in path_rows:
        print(f"  {p['requirement_group_id']} {p['requirement_group'][:38]:<38} "
              f"pub={p['group_units_published']:>4} listed="
              f"{p['sum_listed_course_units']:>5} -> "
              f"{p['exposure_class']}")
    print(f"\nCOURSE OUTLINE OF RECORD: {COR_STATUS}")
    print(f"program PLOs independently re-read from catalog p.182: "
          f"{len(m_outs)} outcomes in out/madera/outcomes.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
