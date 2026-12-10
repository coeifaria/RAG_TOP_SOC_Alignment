#!/usr/bin/env python
"""Round 5, step 1: occupation-specific O*NET Skills + Knowledge dataset.

    uv run python scripts/30_build_skill_knowledge_dataset.py

Reads (never writes) the raw O*NET 31.0 tables that Round 5 adds to
cache/onet31.sqlite: knowledge (2.C.*), essential_skills (2.A.*),
transferable_skills (2.B.*) plus the official Skills -> Work Activities
relationship tables.  Element names/descriptions/scales come straight from
content_model_reference and scales_reference; nothing is reworded.

Outputs (outputs/run_005/):
    onet_skill_knowledge_items.csv     one row per (SOC, component, element)
    skill_work_activities_context.csv  official Skills -> GWA -> DWA -> task paths
    skill_knowledge_profiles.csv       per-SOC denominators and exclusions

Components are kept separate: skill = essential + transferable, knowledge =
knowledge.  Knowledge has NO official O*NET work-activity relationship in 31.0
(only abilities/skills/work styles have one) and is recorded as such rather
than being given an invented link.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_005")
DB = os.path.join(ROOT, "cache", "onet31.sqlite")

COMPONENTS = {
    # component -> (table, skill_class)
    "skill_essential": ("essential_skills", "essential"),
    "skill_transferable": ("transferable_skills", "transferable"),
    "knowledge": ("knowledge", ""),
}
MAP_TABLE = {
    "essential": "essential_skills_to_work_activities",
    "transferable": "transferable_skills_to_work_activities",
}


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows):
    if not rows:
        raise RuntimeError(f"refusing to write empty {p}")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(ROOT, "config_run_005.json"), encoding="utf-8") as fh:
        r5 = json.load(fh)
    elig_cfg = r5["eligibility"]
    im_min = float(elig_cfg["im_min"])

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    q = conn.execute

    # same 10 SOCs, same order as every earlier round -----------------------
    ranks = rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    top = sorted([r for r in ranks if r["judged_top10"] == "Y"],
                 key=lambda r: int(r["retrieval_rank"]))
    SOCS = [(r["onetsoc_code"], r["title"], int(r["retrieval_rank"]))
            for r in top]

    # eligible Core Tasks per SOC (Round 1/4 denominator, unchanged) --------
    core_tasks = {}
    for r in rd(os.path.join(OUT1, "onet_items.csv")):
        if r["item_type"] == "task" and r["eligible"] == "Y":
            core_tasks.setdefault(r["onetsoc_code"], set()).add(r["item_id"])

    ref = {r["element_id"]: dict(r) for r in q(
        "select element_id, element_name, description "
        "from content_model_reference")}
    scales = {r["scale_id"]: dict(r) for r in q("select * from scales_reference")}
    im_bounds = (float(scales["IM"]["minimum"]), float(scales["IM"]["maximum"]))
    lv_bounds = (float(scales["LV"]["minimum"]), float(scales["LV"]["maximum"]))

    # official skill -> GWA -> DWA -> task paths (context only) --------------
    gwa_links = {}          # (component_class, element) -> [gwa ids]
    for cls, tbl in MAP_TABLE.items():
        for r in q(f"select * from {tbl}"):
            key = r[f"{cls}_skills_element_id"]
            gwa_links.setdefault((cls, key), []).append(
                r["work_activities_element_id"])
    dwa_of_gwa = {}
    for r in q("select gwa_element_id, dwa_element_id from gwas_to_iwas_to_dwas"):
        dwa_of_gwa.setdefault(r["gwa_element_id"], set()).add(
            r["dwa_element_id"])
    tasks_of_dwa = {}
    for r in q("select onetsoc_code, dwa_element_id, task_id from tasks_to_dwas"):
        tasks_of_dwa.setdefault((r["onetsoc_code"], r["dwa_element_id"]),
                                set()).add(str(r["task_id"]))

    # ---------------------------------------------------------------- items
    items, ctx_rows = [], []
    exclusion_log = []
    for soc, title, rank in SOCS:
        for comp, (tbl, cls) in COMPONENTS.items():
            rows = q(f"""
                select r.element_id, r.scale_id, r.data_value,
                       r.recommend_suppress, r.not_relevant
                from {tbl} r where r.onetsoc_code=?""",
                     (soc,)).fetchall()
            by_el = {}
            for r in rows:
                by_el.setdefault(r["element_id"], {})[r["scale_id"]] = r

            def _im_sort(element_id):
                im_row = by_el[element_id].get("IM")
                val = float(im_row["data_value"]) if im_row is not None else -1.0
                return (-val, element_id)

            for el in sorted(by_el, key=_im_sort):
                im = by_el[el].get("IM")
                lv = by_el[el].get("LV")
                ref_row = ref.get(el, {})
                name = ref_row.get("element_name", "")
                desc = ref_row.get("description", "")

                # ---- exclusions (documented, never silent) ----
                reason = ""
                if im is None:
                    reason = "missing_IM_rating"
                elif elig_cfg["exclude_suppressed"] and \
                        (im["recommend_suppress"] or "") == "Y":
                    reason = "IM_recommend_suppress_Y"
                elif elig_cfg["exclude_not_relevant"] and \
                        (im["not_relevant"] or "") == "Y":
                    reason = "IM_not_relevant_Y"
                elif not ref_row:
                    reason = "no_content_model_reference_row"

                im_v = float(im["data_value"]) if im is not None else ""
                lv_v = float(lv["data_value"]) if lv is not None else ""
                in_all = reason == ""
                in_den = in_all and im_v != "" and float(im_v) >= im_min

                # ---- official relationships (context only) ----
                if cls:
                    gwas = sorted(set(gwa_links.get((cls, el), [])))
                    dwas = sorted({d for g in gwas
                                   for d in dwa_of_gwa.get(g, set())})
                    path_tasks = sorted({t for d in dwas
                                         for t in tasks_of_dwa.get((soc, d),
                                                                   set())
                                         if t in core_tasks.get(soc, set())})
                    rel_status = ("official_skill_to_work_activities"
                                  if gwas else "no_official_relationship")
                    gwa_names = [ref.get(g, {}).get("element_name", "") or g
                                 for g in gwas]
                else:
                    gwas, dwas, path_tasks, gwa_names = [], [], [], []
                    rel_status = "no_official_knowledge_relationship_in_onet_31_0"
                    # knowledge is occupation-level in 31.0: record that the
                    # official tables contain no knowledge->work-activity map
                    # instead of inventing one.

                items.append({
                    "run_id": "run_005",
                    "onetsoc_code": soc, "soc6": soc[:7],
                    "occupation_title": title, "retrieval_rank": rank,
                    "component": ("knowledge" if comp == "knowledge"
                                  else "skill"),
                    "skill_class": cls,
                    "element_id": el, "element_name": name,
                    "element_description": desc,
                    "im_scale_id": "IM", "im_value": im_v,
                    "im_scale_min": im_bounds[0], "im_scale_max": im_bounds[1],
                    "im_scale_name": scales["IM"]["scale_name"],
                    "lv_scale_id": "LV", "lv_value": lv_v,
                    "lv_scale_min": lv_bounds[0], "lv_scale_max": lv_bounds[1],
                    "lv_scale_name": scales["LV"]["scale_name"],
                    "im_recommend_suppress": (im["recommend_suppress"] or "")
                    if im is not None else "",
                    "im_not_relevant": (im["not_relevant"] or "")
                    if im is not None else "",
                    "lv_recommend_suppress": (lv["recommend_suppress"] or "")
                    if lv is not None else "",
                    "in_denominator_important": "Y" if in_den else "N",
                    "in_denominator_all_rated": "Y" if in_all else "N",
                    "exclusion_reason": reason,
                    "n_official_gwa_links": len(gwas),
                    "n_official_dwa_links": len(dwas),
                    "n_official_path_core_tasks": len(path_tasks),
                    "official_path_task_share": (
                        round(len(path_tasks)
                              / len(core_tasks.get(soc, set())), 4)
                        if core_tasks.get(soc) else ""),
                    "relationship_status": rel_status,
                    "official_gwa_names_example": " | ".join(gwa_names[:4]),
                })
                if reason:
                    exclusion_log.append((soc, comp, el, reason))

                if cls:
                    for g in gwas:
                        gd = dwa_of_gwa.get(g, set())
                        g_tasks = sorted({t for d in gd
                                          for t in tasks_of_dwa.get(
                                              (soc, d), set())
                                          if t in core_tasks.get(soc, set())})
                        ctx_rows.append({
                            "run_id": "run_005", "onetsoc_code": soc,
                            "soc6": soc[:7], "retrieval_rank": rank,
                            "skill_class": cls, "element_id": el,
                            "element_name": name,
                            "element_im_value": im_v,
                            "gwa_element_id": g,
                            "gwa_name": ref.get(g, {}).get("element_name", ""),
                            "n_dwa_under_gwa": len(gd),
                            "n_soc_core_tasks_reachable": len(g_tasks),
                            "soc_core_task_ids_reachable":
                                "|".join(sorted(g_tasks)),
                            "interpretation": ("official element-level "
                                               "relationship; path is context "
                                               "only, never a task requirement "
                                               "and never scoring credit"),
                        })

    write(os.path.join(OUT, "onet_skill_knowledge_items.csv"), items)
    if ctx_rows:
        write(os.path.join(OUT, "skill_work_activities_context.csv"), ctx_rows)

    # ------------------------------------------------------------- profiles
    prof = []
    for soc, title, rank in SOCS:
        for comp in ("skill", "knowledge"):
            rows = [r for r in items if r["onetsoc_code"] == soc
                    and r["component"] == comp]
            den = [r for r in rows
                   if r["in_denominator_important"] == "Y"]
            rated = [r for r in rows
                     if r["in_denominator_all_rated"] == "Y"]
            prof.append({
                "run_id": "run_005", "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title, "retrieval_rank": rank,
                "component": comp,
                "n_elements_rated": len(rows),
                "n_elements_excluded": len(rows) - len(rated),
                "n_elements_all_rated": len(rated),
                "n_elements_important": len(den),
                "sum_im_important": round(sum(float(r["im_value"])
                                              for r in den), 4),
                "sum_im_all_rated": round(sum(float(r["im_value"])
                                              for r in rated), 4),
                "im_min_threshold": im_min,
                "n_essential": sum(1 for r in rows
                                   if r["skill_class"] == "essential"),
                "n_transferable": sum(1 for r in rows
                                      if r["skill_class"] == "transferable"),
                "n_with_official_relationship": sum(
                    1 for r in rows
                    if r["relationship_status"]
                    == "official_skill_to_work_activities"),
                "n_without_official_relationship": sum(
                    1 for r in rows
                    if r["relationship_status"] == "no_official_relationship"),
                "official_relationship_note": (
                    "official Skills->Work Activities table exists for this "
                    "component (element-level, not SOC-specific, not "
                    "task-level)" if comp == "skill" else
                    "O*NET 31.0 provides no knowledge->work-activity "
                    "relationship; knowledge stays occupation-level"),
                "denominator_status": ("scorable" if den else
                                       "not_evaluable_zero_denominator"),
            })
    write(os.path.join(OUT, "skill_knowledge_profiles.csv"), prof)
    conn.close()

    # ---------------------------------------------------------------- print
    print(f"elements            : {len(items)} rows "
          f"({sum(1 for r in items if r['component']=='skill')} skill, "
          f"{sum(1 for r in items if r['component']=='knowledge')} knowledge) "
          f"across {len(SOCS)} SOCs")
    print(f"excluded rows       : {len(exclusion_log)} "
          f"({', '.join(f'{c}:{e}:{r}' for _, c, e, r in exclusion_log[:5])})")
    print(f"official paths      : {len(ctx_rows)} skill->GWA context rows")
    print(f"IM bounds {im_bounds} | LV bounds {lv_bounds} | "
          f"important threshold IM >= {im_min}")
    print("\nper SOC x component: rated / important (denominator) / status")
    for p in prof:
        print(f"  {p['onetsoc_code']} {p['component']:>9}: "
              f"rated={p['n_elements_all_rated']:>2} "
              f"important={p['n_elements_important']:>2} "
              f"sumIM={p['sum_im_important']:>6} "
              f"{p['denominator_status']}")
    zero = [p for p in prof if p["denominator_status"] != "scorable"]
    if zero:
        print("\nNOT SCORABLE at the important threshold (sensitivity variant "
              "still computable):")
        for p in zero:
            print(f"  {p['onetsoc_code']} {p['component']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
