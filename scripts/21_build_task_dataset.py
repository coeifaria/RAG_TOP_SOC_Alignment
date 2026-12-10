#!/usr/bin/env python
"""Round 4, step 2: task-centered occupational dataset + Work Context profiles.

    uv run python scripts/21_build_task_dataset.py

Outputs (outputs/run_004/):
    onet_task_dwa_context.csv    every official task->DWA->IWA->GWA relation
    soc_occupation_profiles.csv  occupation identity + defining tasks + WC summary
    work_context_profiles.csv    the PREDEFINED dimension set, all 10 SOCs
    work_context_detailed.csv    every retained Work Context record (unselected too)

DWAs/IWAs/GWAs are context only -- they never receive matching credit here.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_004")
DB = os.path.join(ROOT, "cache", "onet31.sqlite")

# ---- pre-defined Work Context dimensions (identical for all 10 SOCs) ------
WC_DIMENSIONS = [
    ("work_location", "Physical working environment / indoor-outdoor",
     ["4.C.2.a.1.a", "4.C.2.a.1.c", "4.C.2.a.1.d", "4.C.2.a.1.f"]),
    ("hazard_exposure", "Exposure to hazards or contaminants",
     ["4.C.2.b.1.d", "4.C.2.c.1.d", "4.C.2.e.1.d"]),
    ("people_interaction", "Interactions with people",
     ["4.C.1.a.4", "4.C.1.a.2.l", "4.C.1.b.1.f"]),
    ("decision_autonomy", "Decision-making autonomy",
     ["4.C.3.a.4", "4.C.3.b.8"]),
    ("decision_frequency_consequence",
     "Frequency and consequences of decisions",
     ["4.C.3.a.2.b", "4.C.3.a.1"]),
    ("accuracy_requirements", "Accuracy requirements",
     ["4.C.3.b.4"]),
    ("work_organization", "Work organization (pace, schedule, week)",
     ["4.C.3.d.1", "4.C.3.d.4", "4.C.3.d.8"]),
    ("physical_demands", "Work organization / physical demands",
     ["4.C.2.d.1.b", "4.C.2.d.1.d", "4.C.2.d.1.g"]),
    ("physical_proximity", "Physical proximity to others",
     ["4.C.2.a.3"]),
]
SELECTED = {e: (d, lbl) for d, lbl, els in WC_DIMENSIONS for e in els}


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows):
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    q = conn.execute

    # same 10 SOCs, same order as every earlier round
    ranks = rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    top = sorted([r for r in ranks if r["judged_top10"] == "Y"],
                 key=lambda r: int(r["retrieval_rank"]))
    SOCS = [(r["onetsoc_code"], r["title"], int(r["retrieval_rank"])) for r in top]

    elig = {"task": set(), "gwa": set()}
    for r in rd(os.path.join(OUT1, "onet_items.csv")):
        if r["eligible"] == "Y":
            elig[r["item_type"]].add((r["onetsoc_code"], r["item_id"]))

    dwa2 = {r["dwa_element_id"]: dict(r) for r in q(
        "select * from gwas_to_iwas_to_dwas")}
    ref = {r["element_id"]: dict(r) for r in q(
        "select element_id, element_name, description from content_model_reference")}

    # ---------------------------------------------------------------- tasks + DWAs
    rel_rows = []
    for soc, title, rank in SOCS:
        tasks = {str(r["task_id"]): dict(r) for r in q(
            """select t.task_id, t.task, t.task_type, im.data_value im,
                      rt.data_value rt, im.recommend_suppress sup
               from task_statements t
               left join task_ratings im
                      on im.task_id=t.task_id and im.scale_id='IM'
               left join task_ratings rt
                      on rt.task_id=t.task_id and rt.scale_id='RT'
               where t.onetsoc_code=?""", (soc,))}
        n_dwa = defaultdict(set)
        for r in q("select task_id, dwa_element_id from tasks_to_dwas "
                   "where onetsoc_code=?", (soc,)):
            n_dwa[str(r["task_id"])].add(r["dwa_element_id"])
        for tid in sorted(t for t in tasks if (soc, t) in elig["task"]):
            t = tasks[tid]
            dwas = sorted(d for d in n_dwa.get(tid, set()) if d in dwa2)
            if not dwas:
                rel_rows.append({
                    "run_id": "run_004", "onetsoc_code": soc, "soc6": soc[:7],
                    "occupation_title": title, "retrieval_rank": rank,
                    "task_id": tid, "task_text": t["task"],
                    "task_type": t["task_type"],
                    "task_importance": t["im"], "task_relevance": t["rt"],
                    "im_suppress": t["sup"] or "", "in_denominator": "Y",
                    "task_n_dwas": 0, "task_n_official_relations": 0,
                    "dwa_element_id": "", "dwa_name": "", "dwa_description": "",
                    "iwa_element_id": "", "iwa_name": "",
                    "gwa_element_id": "", "gwa_name": "",
                    "context_only": "Y", "notes": "no official DWA mapping",
                })
                continue
            for d in dwas:
                m = dwa2[d]
                rel_rows.append({
                    "run_id": "run_004", "onetsoc_code": soc, "soc6": soc[:7],
                    "occupation_title": title, "retrieval_rank": rank,
                    "task_id": tid, "task_text": t["task"],
                    "task_type": t["task_type"],
                    "task_importance": t["im"], "task_relevance": t["rt"],
                    "im_suppress": t["sup"] or "", "in_denominator": "Y",
                    "task_n_dwas": len(dwas),
                    "task_n_official_relations": len(dwas),
                    "dwa_element_id": d,
                    "dwa_name": ref.get(d, {}).get("element_name", "")
                                 or m["dwa_element_name"],
                    "dwa_description": ref.get(d, {}).get("description") or "",
                    "iwa_element_id": m["iwa_element_id"],
                    "iwa_name": ref.get(m["iwa_element_id"], {}).get("element_name", ""),
                    "gwa_element_id": m["gwa_element_id"],
                    "gwa_name": ref.get(m["gwa_element_id"], {}).get("element_name", ""),
                    "context_only": "Y",
                    "notes": "DWA/IWA/GWA are interpretive context only in "
                             "Round 4; no separate credit",
                })
    write(os.path.join(OUT, "onet_task_dwa_context.csv"), rel_rows)

    # ---------------------------------------------------------------- work context
    scales = {r["scale_id"]: dict(r) for r in q("select * from scales_reference")}
    cats = defaultdict(dict)
    for r in q("select * from work_context_categories"):
        cats[(r["element_id"], r["scale_id"])][r["category"]] = r["category_description"]

    wc_all = []
    for r in q(
            "select w.*, c.element_name, c.description element_description "
            "from work_context w join content_model_reference c "
            "on c.element_id=w.element_id "
            "where w.onetsoc_code in (%s) order by w.onetsoc_code, w.element_id, "
            "w.scale_id, w.category" % ",".join("?" * len(SOCS)),
            [s[0] for s in SOCS]):
        dist = None
        if r["scale_id"] == "CX":
            dist = cats.get((r["element_id"], "CXP"))
        elif r["scale_id"] == "CT":
            dist = cats.get((r["element_id"], "CTP"))
        wc_all.append({
            "run_id": "run_004", "onetsoc_code": r["onetsoc_code"],
            "element_id": r["element_id"], "element_name": r["element_name"],
            "element_description": r["element_description"] or "",
            "dimension": SELECTED.get(r["element_id"], ("unselected", ""))[0],
            "dimension_label": SELECTED.get(r["element_id"], ("", "not in the "
                                                     "predefined set"))[1],
            "scale_id": r["scale_id"],
            "scale_name": scales.get(r["scale_id"], {}).get("scale_name", ""),
            "scale_min": scales.get(r["scale_id"], {}).get("minimum", ""),
            "scale_max": scales.get(r["scale_id"], {}).get("maximum", ""),
            "category": r["category"] if r["category"] is not None else "",
            "category_description": (cats.get((r["element_id"], r["scale_id"]), {})
                                     .get(r["category"], "")
                                     if r["category"] is not None else ""),
            "data_value": r["data_value"],
            "unit": ("mean rating on a 1-5 context scale (NOT importance)"
                     if r["scale_id"] == "CX" else
                     "percentage of responses in a category (NOT importance)"
                     if r["scale_id"] == "CXP" else
                     "categorical code 1-3" if r["scale_id"] == "CT" else
                     "percentage of responses in a category (NOT importance)"),
            "recommend_suppress": r["recommend_suppress"] or "",
            "not_relevant": r["not_relevant"] or "",
            "selected_for_profile": "Y" if r["element_id"] in SELECTED else "N",
        })
    write(os.path.join(OUT, "work_context_detailed.csv"), wc_all)

    # tidy profile: one row per (soc, selected element) with CX/CT value + distribution
    prof = []
    for soc, title, rank in SOCS:
        for dimension, label, elements in WC_DIMENSIONS:
            for el in elements:
                cx = next((r for r in wc_all
                           if r["onetsoc_code"] == soc and r["element_id"] == el
                           and r["scale_id"] in ("CX", "CT")), None)
                if cx is None:
                    continue
                prefix = "CX" if cx["scale_id"] == "CX" else "CT"
                dist_rows = [r for r in wc_all
                             if r["onetsoc_code"] == soc
                             and r["element_id"] == el
                             and r["scale_id"] == (prefix + "P")]
                dist = {str(r["category"]): r["data_value"] for r in dist_rows}
                cat_desc = (cx["category_description"]
                            or (dist_rows[0]["category_description"]
                                if dist_rows else ""))
                # dominant response category from the distribution
                dominant = ""
                if dist:
                    dk = max(dist, key=lambda k: float(dist[k]))
                    dominant = (f"{dk}: {dist[dk]}% "
                                + (next((r["category_description"] for r in dist_rows
                                         if str(r["category"]) == dk), "")))
                prof.append({
                    "run_id": "run_004", "onetsoc_code": soc, "soc6": soc[:7],
                    "occupation_title": title, "retrieval_rank": rank,
                    "dimension": dimension, "dimension_label": label,
                    "element_id": el, "element_name": cx["element_name"],
                    "element_description": cx["element_description"],
                    "scale_id": cx["scale_id"], "scale_min": cx["scale_min"],
                    "scale_max": cx["scale_max"], "value": cx["data_value"],
                    "category": cx["category"],
                    "category_description": cat_desc,
                    "unit": cx["unit"],
                    "distribution_pct": json.dumps(dist, sort_keys=True),
                    "dominant_category": dominant,
                    "suppressed": cx["recommend_suppress"],
                })
    write(os.path.join(OUT, "work_context_profiles.csv"), prof)

    # ---------------------------------------------------------------- SOC profiles
    sp = []
    for soc, title, rank in SOCS:
        rt = [r for r in rel_rows if r["onetsoc_code"] == soc]
        seen, uniq = set(), []
        for r in rt:
            if r["task_id"] not in seen:
                seen.add(r["task_id"])
                uniq.append(r)
        uniq.sort(key=lambda r: -float(r["task_importance"] or 0))
        desc = q("select description from occupation_data where onetsoc_code=?",
                 (soc,)).fetchone()["description"]
        wc_soc = [r for r in prof if r["onetsoc_code"] == soc]
        outdoors = next((r for r in wc_soc if r["element_id"] == "4.C.2.a.1.c"), None)
        contaminants = next((r for r in wc_soc
                             if r["element_id"] == "4.C.2.b.1.d"), None)
        freedom = next((r for r in wc_soc if r["element_id"] == "4.C.3.a.4"), None)
        sp.append({
            "run_id": "run_004", "onetsoc_code": soc, "soc6": soc[:7],
            "occupation_title": title, "retrieval_rank": rank,
            "occupation_description": desc,
            "n_eligible_core_tasks": len(uniq),
            "sum_task_importance": round(sum(float(r["task_importance"])
                                             for r in uniq), 4),
            "mean_task_importance": round(sum(float(r["task_importance"])
                                              for r in uniq) / len(uniq), 4),
            "n_official_task_dwa_relations": len(rt),
            "tasks_without_dwa": sum(1 for r in uniq if not r["dwa_element_id"]),
            "defining_task_1": uniq[0]["task_text"] if uniq else "",
            "defining_task_1_id": uniq[0]["task_id"] if uniq else "",
            "defining_task_2": uniq[1]["task_text"] if len(uniq) > 1 else "",
            "defining_task_2_id": uniq[1]["task_id"] if len(uniq) > 1 else "",
            "defining_task_3": uniq[2]["task_text"] if len(uniq) > 2 else "",
            "defining_task_3_id": uniq[2]["task_id"] if len(uniq) > 2 else "",
            "wc_outdoors_all_weather_cx": outdoors["value"] if outdoors else "",
            "wc_exposed_to_contaminants_cx": contaminants["value"]
                                             if contaminants else "",
            "wc_freedom_decisions_cx": freedom["value"] if freedom else "",
            "wc_elements_selected": len(wc_soc),
        })
    write(os.path.join(OUT, "soc_occupation_profiles.csv"), sp)
    conn.close()

    print(f"task-DWA relations : {len(rel_rows)} rows "
          f"({len({r['task_id'] for r in rel_rows})} unique tasks, "
          f"{sum(1 for r in rel_rows if not r['dwa_element_id'])} without DWA)")
    print(f"SOC profiles       : {len(sp)} rows")
    print(f"WC profile         : {len(prof)} rows "
          f"({len({r['element_id'] for r in prof})} elements x {len(SOCS)} SOCs, "
          f"{len(WC_DIMENSIONS)} predefined dimensions)")
    print(f"WC detailed export : {len(wc_all)} rows "
          f"({sum(1 for r in wc_all if r['selected_for_profile']=='N')} "
          f"unselected retained)")
    print("\nper SOC: tasks / sum(IM) / relations")
    for s in sp:
        print(f"  {s['onetsoc_code']}  tasks={s['n_eligible_core_tasks']:>3}  "
              f"sumIM={s['sum_task_importance']:>7}  "
              f"rels={s['n_official_task_dwa_relations']:>3}  "
              f"outdoors={s['wc_outdoors_all_weather_cx']}  "
              f"contam={s['wc_exposed_to_contaminants_cx']}  "
              f"freedom={s['wc_freedom_decisions_cx']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())