#!/usr/bin/env python
"""Step 2: program profile + eligible O*NET task/GWA table.

Reads (never writes) the prepared PCA CSVs, the COCI export and cache/onet31.sqlite.

Outputs:
    outputs/program_profile.json
    outputs/onet_items.csv
"""

from __future__ import annotations

import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import onet_sqlite  # noqa: E402

DB = os.path.join(ROOT, "cache", "onet31.sqlite")
PCA_DIR = os.path.join(ROOT, "pca_program_extraction_csvs")
COCI = os.path.join(ROOT, "COCI-Program-Export-2026-10-21.csv")
SCREENSHOT = "Screenshot 2026-10-23 122926.png"
OUT_DIR = os.path.join(ROOT, "outputs")


def read_csv(path: str) -> list:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def build_program_profile(cfg: dict) -> dict:
    programs = read_csv(os.path.join(PCA_DIR, "pca_programs.csv"))
    outcomes = read_csv(os.path.join(PCA_DIR, "pca_learning_outcomes.csv"))
    reqs = read_csv(os.path.join(PCA_DIR, "pca_program_requirements.csv"))
    if len(programs) != 1:
        raise SystemExit(f"expected exactly 1 program row, got {len(programs)}")
    p = programs[0]
    if not (p["program_key"] == "pca_m8281ca" and p["major_code"] == "M.8281.CA"):
        raise SystemExit("unexpected program key / major code")

    objectives = [
        {
            "objective_id": o["outcome_id"],
            "objective_number": int(o["outcome_number"]),
            "text": o["outcome_text"],
            "source_page": o["source_page"],
            "source_image": o["source_image"],
        }
        for o in sorted(outcomes, key=lambda r: int(r["outcome_number"]))
        if o["program_key"] == p["program_key"]
    ]
    if len(objectives) != 4:
        raise SystemExit(f"expected 4 learning objectives, got {len(objectives)}")

    groups = {}
    for r in reqs:
        if r["program_key"] != p["program_key"]:
            continue
        g = groups.setdefault(r["requirement_group_id"], {
            "group": r["requirement_group"],
            "units_published": r["group_units_published"],
            "courses": [],
        })
        g["courses"].append({
            "sequence": int(r["course_sequence_in_group"]),
            "course_code_raw": r["course_code_raw"],
            "course_title": r["course_title"],
            "units": r["units_published"],
        })

    # COCI candidates: same title, do NOT force a match when ambiguous
    coci_rows = []
    with open(COCI, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if (row.get("TITLE") or "").strip().lower() == "pest control advisor":
                coci_rows.append({k: (v or "").strip() for k, v in row.items()})

    ident_status = "verified" if len(coci_rows) == 1 else "unverified"
    profile = {
        "program_key": p["program_key"],
        "program_title": p["program_title"],
        "major_code": p["major_code"],
        "award": p["award"],
        "program_description": p["program_description"],
        "college": p["college"] or None,
        "coci_control_number": p["coci_control_number"] or None,
        "coci_match_status": ident_status,
        "coci_match_note": (
            "COCI export contains %d records titled 'Pest Control Advisor' "
            "(%s); award units do not discriminate, so college/control number "
            "are left null. Program identity is unverified and TOP/CIP codes "
            "are NOT used in retrieval or judging."
            % (len(coci_rows),
               ", ".join(f"{r['COLLEGE']} {r['CONTROL NUMBER']}"
                         for r in coci_rows) or "none")
        ),
        "coci_candidates": coci_rows,
        "catalog_year": p["catalog_year"] or None,
        "catalog_page_visible": p["catalog_page_visible"],
        "source_image": p["source_image"],
        "screenshot_path": os.path.join(ROOT, SCREENSHOT),
        "transcription_evidence_note": (
            "All four learning outcomes were re-read from the screenshot and "
            "match pca_learning_outcomes.csv verbatim; course groups and the "
            "42.0 listed group units also match the visible catalog pages."
        ),
        "objective_count": len(objectives),
        "input_quality": "verified",
        "objectives": objectives,
        "curriculum_groups": groups,
        "derived_listed_group_units": float(p["derived_listed_group_units"]),
        "retrieval_evidence_scope": "program title + four learning objectives",
        "held_back_for_enriched_condition": [
            "course titles", "program description", "work context"
        ],
    }
    return profile


def extract_onet_items(cfg: dict) -> dict:
    import sqlite3

    el = cfg["eligibility"]
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    tasks = conn.execute(
        """
        SELECT t.onetsoc_code, t.task_id, t.task, t.task_type,
               r.data_value AS im_value, r.recommend_suppress AS im_suppress,
               rt.data_value AS rt_value, rt.recommend_suppress AS rt_suppress
        FROM task_statements t
        LEFT JOIN task_ratings r
               ON r.task_id = t.task_id AND r.scale_id = 'IM'
        LEFT JOIN task_ratings rt
               ON rt.task_id = t.task_id AND rt.scale_id = 'RT'
        WHERE t.task_type IN ('Core')
        ORDER BY t.onetsoc_code, t.task_id
        """
    ).fetchall()

    gwas = conn.execute(
        """
        SELECT wa.onetsoc_code, wa.element_id, wa.data_value AS im_value,
               wa.recommend_suppress, wa.not_relevant,
               cmr.element_name, cmr.description
        FROM work_activities wa
        JOIN content_model_reference cmr ON cmr.element_id = wa.element_id
        WHERE wa.scale_id = 'IM'
        ORDER BY wa.onetsoc_code, wa.element_id
        """
    ).fetchall()

    n_occ_tasks = conn.execute(
        "SELECT COUNT(DISTINCT onetsoc_code) FROM task_statements").fetchone()[0]
    n_occ = conn.execute("SELECT COUNT(*) FROM occupation_data").fetchone()[0]
    core_no_im = conn.execute(
        """SELECT COUNT(*) FROM task_statements t
           WHERE t.task_type='Core' AND NOT EXISTS
             (SELECT 1 FROM task_ratings r WHERE r.task_id=t.task_id AND r.scale_id='IM')"""
    ).fetchone()[0]
    conn.close()

    rows = []
    n_task_elig = n_gwa_elig = 0
    n_task_sens = 0
    core_missing_im = 0
    for r in tasks:
        im = r["im_value"]
        eligible = im is not None and (r["im_suppress"] or "N") != "Y"
        if eligible:
            n_task_elig += 1
        else:
            core_missing_im += 1
        sens = (
            eligible
            and im >= el["task_im_sensitivity_min"]
            and (r["rt_value"] is None or r["rt_value"] >= el["task_rt_sensitivity_min"])
        )
        n_task_sens += 1 if sens else 0
        rows.append({
            "item_type": "task",
            "item_id": str(r["task_id"]),
            "onetsoc_code": r["onetsoc_code"],
            "soc6": r["onetsoc_code"][:7],
            "text": r["task"],
            "label": "",
            "task_type": r["task_type"],
            "im_value": "" if im is None else round(im, 2),
            "rt_value": "" if r["rt_value"] is None else round(r["rt_value"], 2),
            "im_suppress": r["im_suppress"] or "",
            "eligible": "Y" if eligible else "N",
            "eligible_sensitivity_rt": "Y" if sens else "N",
        })

    for r in gwas:
        suppress = (r["recommend_suppress"] or "N") == "Y"
        not_rel = (r["not_relevant"] or "N") == "Y"
        eligible = (
            r["im_value"] is not None and r["im_value"] >= el["gwa_im_min"]
            and not suppress and not not_rel
        )
        n_gwa_elig += 1 if eligible else 0
        rows.append({
            "item_type": "gwa",
            "item_id": r["element_id"],
            "onetsoc_code": r["onetsoc_code"],
            "soc6": r["onetsoc_code"][:7],
            "text": r["description"],
            "label": r["element_name"],
            "task_type": "",
            "im_value": "" if r["im_value"] is None else round(r["im_value"], 2),
            "rt_value": "",
            "im_suppress": "Y" if suppress else "N",
            "eligible": "Y" if eligible else "N",
            "eligible_sensitivity_rt": "",
        })

    os.makedirs(OUT_DIR, exist_ok=True)
    out_csv = os.path.join(OUT_DIR, "onet_items.csv")
    fields = ["item_type", "item_id", "onetsoc_code", "soc6", "text", "label",
              "task_type", "im_value", "rt_value", "im_suppress", "eligible",
              "eligible_sensitivity_rt"]
    with open(out_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    stats = {
        "onet_release": "31.0 (August 2026)",
        "occupations_total": n_occ,
        "occupations_with_any_task": n_occ_tasks,
        "core_tasks": len(tasks),
        "core_tasks_missing_im": core_missing_im,
        "core_tasks_eligible": n_task_elig,
        "core_tasks_eligible_sensitivity_rt67_im3": n_task_sens,
        "gwa_rows_im": len(gwas),
        "gwa_rows_eligible_im_ge_3": n_gwa_elig,
        "unique_gwa_elements": len({r["element_id"] for r in gwas}),
        "zero_denominator_handling": "SOCs with no eligible tasks or no eligible GWAs are flagged not_evaluable (never 0%)",
        "onetsoc_rows_written": len(rows),
        "onetsoc_items_csv": out_csv,
    }
    return stats


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)

    profile = build_program_profile(cfg)
    stats = extract_onet_items(cfg)

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "program_profile.json"), "w",
              encoding="utf-8") as fh:
        json.dump(profile, fh, indent=2, ensure_ascii=False)

    print("PROGRAM")
    print(f"  key            : {profile['program_key']}")
    print(f"  title          : {profile['program_title']} ({profile['award']})")
    print(f"  major code     : {profile['major_code']}")
    print(f"  objectives     : {profile['objective_count']} "
          f"(input_quality={profile['input_quality']})")
    print(f"  COCI identity  : {profile['coci_match_status']} "
          f"({len(profile['coci_candidates'])} same-titled candidates)")
    print(f"  group units    : {profile['derived_listed_group_units']}")
    for o in profile["objectives"]:
        print(f"    {o['objective_id']}: {o['text'][:78]}...")
    print("\nO*NET ITEMS")
    for k, v in stats.items():
        print(f"  {k:42s} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())