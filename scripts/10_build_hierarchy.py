#!/usr/bin/env python
"""Round 2, step 1: build the official O*NET hierarchy for the 10 shortlisted SOCs.

    SOC -> GWA -> IWA -> DWA -> task     (relationships from O*NET tables only)

Relationships used (never embedding-inferred):
    tasks_to_dwas            (onetsoc_code, task_id, dwa_element_id)   many-to-many
    gwas_to_iwas_to_dwas     (gwa_element_id, iwa_element_id, dwa_element_id)
                             dwa_element_id is the PRIMARY KEY -> one (GWA,IWA) per DWA
    gwas_to_iwas             (gwa_element_id, iwa_element_id)          IWA -> one GWA
    work_activities          (onetsoc_code, element_id, IM)            GWA importance
    task_statements/task_ratings                                   task text / IM / RT

Outputs (run_002):
    outputs/run_002/onet_task_activity_hierarchy.csv    one row per task path,
                                                        plus standalone GWAs and
                                                        unmapped tasks
    outputs/run_002/onet_task_activity_hierarchy.json   nested, drives the LLM packet
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DB = os.path.join(ROOT, "cache", "onet31.sqlite")
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_002")

# the exact 10 SOCs judged in Round 1 (retrieval order)
PILOT_FIRST = ["37-2021.00", "37-3012.00"]


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def load_soc_list() -> list:
    rows = read_csv(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    top = [r for r in rows if r["judged_top10"] == "Y"]
    top.sort(key=lambda r: int(r["retrieval_rank"]))
    return [(r["onetsoc_code"], r["title"], int(r["retrieval_rank"])) for r in top]


def build():
    socs = load_soc_list()
    print(f"shortlist: {len(socs)} SOCs (same 10 as Round 1)")

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    q = conn.execute

    # ---- reference lookups ------------------------------------------------
    ref = {r["element_id"]: dict(r) for r in
           q("select element_id, element_name, description from content_model_reference")}
    dwa2gi = {r["dwa_element_id"]: (r["gwa_element_id"], r["iwa_element_id"],
                                    r["dwa_element_name"])
              for r in q("select gwa_element_id, iwa_element_id, dwa_element_id, "
                         "dwa_element_name from gwas_to_iwas_to_dwas")}
    iwa2gwa = {r["iwa_element_id"]: (r["gwa_element_id"], r["iwa_element_name"])
               for r in q("select gwa_element_id, iwa_element_id, iwa_element_name "
                          "from gwas_to_iwas")}
    print(f"reference: {len(ref):,} content nodes, {len(dwa2gi):,} DWA->(GWA,IWA), "
          f"{len(iwa2gwa):,} IWA->GWA")

    # consistency: every (gwa,iwa) pair in gwas_to_iwas_to_dwas must agree with
    # the IWA -> GWA relation in gwas_to_iwas
    disagree = [(d, g, i) for d, (g, i, _) in dwa2gi.items()
                if iwa2gwa.get(i, (None,))[0] != g]
    print(f"join check 1: DWA->IWA->GWA disagrees with gwas_to_iwas for "
          f"{len(disagree)} DWAs")

    # ---- eligibility (identical criteria to Round 1) ----------------------
    elig_task, elig_gwa = {}, {}
    for r in read_csv(os.path.join(OUT1, "onet_items.csv")):
        if r["eligible"] != "Y":
            continue
        (elig_task if r["item_type"] == "task" else elig_gwa)[
            (r["onetsoc_code"], r["item_id"])] = r

    out_rows, out_json, stats = [], [], {}

    for soc, title, rank in socs:
        # tasks of this SOC
        tasks = {str(r["task_id"]): dict(r) for r in q(
            "select t.task_id, t.task, t.task_type, "
            "im.data_value im, rt.data_value rt "
            "from task_statements t "
            "left join task_ratings im on im.task_id=t.task_id and im.scale_id='IM' "
            "left join task_ratings rt on rt.task_id=t.task_id and rt.scale_id='RT' "
            "where t.onetsoc_code=? ", (soc,))}
        # GWA ratings of this SOC (all of them, so below-threshold can be shown)
        gwa_rating = {r["element_id"]: (r["data_value"], r["recommend_suppress"],
                                        r["not_relevant"])
                      for r in q("select element_id, data_value, recommend_suppress, "
                                 "not_relevant from work_activities "
                                 "where onetsoc_code=? and scale_id='IM'", (soc,))}
        # task -> DWA (many-to-many)
        paths = defaultdict(list)          # task_id -> [dwa_element_id]
        for r in q("select task_id, dwa_element_id from tasks_to_dwas "
                   "where onetsoc_code=?", (soc,)):
            paths[str(r["task_id"])].append(r["dwa_element_id"])

        el_tasks = sorted(t for t in tasks
                          if (soc, t) in elig_task)
        el_gwas = sorted(g for g in gwa_rating
                         if (soc, g) in elig_gwa)

        # ---- resolve every eligible task to its GWA branches --------------
        branches = {}        # gwa -> {iwa -> {dwa -> [task_ids]}}
        branch_meta = {}     # gwa -> {eligible, im, reason}
        unmapped, multi = [], 0
        for tid in el_tasks:
            dwas = [d for d in paths.get(tid, []) if d in dwa2gi]
            complete = [(dwa2gi[d][0], dwa2gi[d][1], d) for d in dwas]
            if not complete:
                unmapped.append({
                    "task_id": tid, "task_text": tasks[tid]["task"],
                    "im": tasks[tid]["im"], "rt": tasks[tid]["rt"],
                    "reason": ("no tasks_to_dwas row for this SOC"
                               if not paths.get(tid) else
                               "task->DWA rows exist but no DWA resolves to an IWA/GWA"),
                    "dwas": paths.get(tid, []),
                })
                continue
            if len({(g, i) for g, i, _ in complete}) > 1 or len(complete) > 1:
                multi += 1
            for gwa, iwa, dwa in complete:
                branches.setdefault(gwa, {}).setdefault(iwa, {}).setdefault(
                    dwa, []).append(tid)
                if gwa not in branch_meta:
                    v, sup, nrel = gwa_rating.get(gwa, (None, None, None))
                    if v is None:
                        reason, elig = "no_importance_rating_for_this_soc", False
                    elif v >= 3.0 and sup != "Y" and nrel != "Y":
                        reason, elig = "eligible_importance_ge_3", True
                    else:
                        reason, elig = f"contextual_importance_{v}_below_3", False
                    branch_meta[gwa] = {"im": v, "eligible": elig, "reason": reason}

        # eligible GWAs with no task branch at all -> preserved as standalone
        for gwa in el_gwas:
            if gwa not in branch_meta:
                v, sup, nrel = gwa_rating[gwa]
                branches.setdefault(gwa, {})
                branch_meta[gwa] = {"im": v, "eligible": True,
                                    "reason": "eligible_importance_ge_3"}

        # ---- emit CSV rows ------------------------------------------------
        for gwa in sorted(branches, key=lambda g: (not branch_meta[g]["eligible"],
                                                   branch_meta[g]["im"] or 0,
                                                   g)):
            meta = branch_meta[gwa]
            gref = ref.get(gwa, {})
            for iwa in sorted(branches[gwa]):
                iref = ref.get(iwa, {})
                for dwa in sorted(branches[gwa][iwa]):
                    dname = dwa2gi[dwa][2] or ""
                    dref = ref.get(dwa, {})
                    tids = sorted(set(branches[gwa][iwa][dwa]))
                    for tid in tids:
                        t = tasks[tid]
                        out_rows.append({
                            "run_id": "run_002",
                            "onetsoc_code": soc, "soc6": soc[:7],
                            "occupation_title": title,
                            "retrieval_rank": rank,
                            "node_type": "task_path",
                            "gwa_element_id": gwa,
                            "gwa_name": gref.get("element_name", ""),
                            "gwa_description": gref.get("description") or "",
                            "gwa_importance": meta["im"] if meta["im"] is not None else "",
                            "gwa_in_denominator": "Y" if meta["eligible"] else "N",
                            "gwa_status": meta["reason"],
                            "iwa_element_id": iwa,
                            "iwa_name": (iref.get("element_name")
                                         or iwa2gwa.get(iwa, ("", ""))[1]),
                            "iwa_description": iref.get("description") or "",
                            "dwa_element_id": dwa,
                            "dwa_name": dname,
                            "dwa_description": dref.get("description") or "",
                            "task_id": tid,
                            "task_text": t["task"],
                            "task_importance": t["im"] if t["im"] is not None else "",
                            "task_relevance": t["rt"] if t["rt"] is not None else "",
                            "task_type": t["task_type"],
                            "task_in_denominator": "Y",
                            "task_n_hierarchy_paths": len(paths.get(tid, [])),
                            "task_paths_resolved": len(complete_for(tasks, tid, paths,
                                                                    dwa2gi)),
                            "notes": "",
                        })
            if not branches[gwa]:
                out_rows.append({
                    "run_id": "run_002", "onetsoc_code": soc, "soc6": soc[:7],
                    "occupation_title": title, "retrieval_rank": rank,
                    "node_type": "gwa_standalone",
                    "gwa_element_id": gwa,
                    "gwa_name": gref.get("element_name", ""),
                    "gwa_description": gref.get("description") or "",
                    "gwa_importance": meta["im"] if meta["im"] is not None else "",
                    "gwa_in_denominator": "Y" if meta["eligible"] else "N",
                    "gwa_status": meta["reason"],
                    "iwa_element_id": "", "iwa_name": "", "iwa_description": "",
                    "dwa_element_id": "", "dwa_name": "", "dwa_description": "",
                    "task_id": "", "task_text": "", "task_importance": "",
                    "task_relevance": "", "task_type": "",
                    "task_in_denominator": "N", "task_n_hierarchy_paths": 0,
                    "task_paths_resolved": 0,
                    "notes": "eligible GWA with no eligible descendant Core task "
                             "(standalone: keeps its own LLM judgment)",
                })
        for u in unmapped:
            out_rows.append({
                "run_id": "run_002", "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title, "retrieval_rank": rank,
                "node_type": "unmapped_task",
                "gwa_element_id": "", "gwa_name": "", "gwa_description": "",
                "gwa_importance": "", "gwa_in_denominator": "N",
                "gwa_status": "",
                "iwa_element_id": "", "iwa_name": "", "iwa_description": "",
                "dwa_element_id": "", "dwa_name": "", "dwa_description": "",
                "task_id": u["task_id"], "task_text": u["task_text"],
                "task_importance": u["im"] if u["im"] is not None else "",
                "task_relevance": u["rt"] if u["rt"] is not None else "",
                "task_type": tasks[u["task_id"]]["task_type"],
                "task_in_denominator": "Y", "task_n_hierarchy_paths": 0,
                "task_paths_resolved": 0,
                "notes": u["reason"] + (f"; DWAs={u['dwas']}" if u["dwas"] else ""),
            })

        # ---- nested JSON (drives the LLM packet) -------------------------
        nested = []
        for gwa in sorted(branches, key=lambda g: (not branch_meta[g]["eligible"],
                                                   branch_meta[g]["im"] or 0, g)):
            meta = branch_meta[gwa]
            gref = ref.get(gwa, {})
            gnode = {
                "gwa_element_id": gwa,
                "gwa_name": gref.get("element_name", ""),
                "gwa_description": gref.get("description") or "",
                "gwa_importance": meta["im"],
                "in_gwa_denominator": meta["eligible"],
                "status": meta["reason"],
                "iwas": [],
            }
            for iwa in sorted(branches[gwa]):
                iref = ref.get(iwa, {})
                inode = {
                    "iwa_element_id": iwa,
                    "iwa_name": (iref.get("element_name")
                                 or iwa2gwa.get(iwa, ("", ""))[1]),
                    "iwa_description": iref.get("description") or "",
                    "dwas": [],
                }
                for dwa in sorted(branches[gwa][iwa]):
                    dref = ref.get(dwa, {})
                    tids = sorted(set(branches[gwa][iwa][dwa]))
                    inode["dwas"].append({
                        "dwa_element_id": dwa,
                        "dwa_name": dwa2gi[dwa][2] or "",
                        "dwa_description": dref.get("description") or "",
                        "tasks": [{
                            "task_id": t,
                            "task_text": tasks[t]["task"],
                            "task_importance": tasks[t]["im"],
                            "task_relevance": tasks[t]["rt"],
                            "task_type": tasks[t]["task_type"],
                            "task_in_denominator": (soc, t) in elig_task,
                            "n_hierarchy_paths": len(paths.get(t, [])),
                        } for t in tids],
                    })
                gnode["iwas"].append(inode)
            nested.append(gnode)

        # descendant eligible-task sets per GWA (drives the sensitivity cap)
        desc = {}
        for g in branches:
            ids = set()
            for iwa in branches[g].values():
                for tids in iwa.values():
                    ids.update(tids)
            desc[g] = sorted(ids)

        soc_obj = {
            "onetsoc_code": soc, "occupation_title": title,
            "retrieval_rank": rank,
            "eligible_task_ids": el_tasks,
            "eligible_gwa_ids": el_gwas,
            "branches": nested,
            "unmapped_tasks": unmapped,
            "gwa_descendant_task_ids": desc,
            "contextual_gwas": [g for g, m in branch_meta.items()
                                if not m["eligible"]],
        }
        out_json.append(soc_obj)

        # ---- stats --------------------------------------------------------
        resolved = [t for t in el_tasks
                    if any(d in dwa2gi for d in paths.get(t, []))]
        stats[soc] = {
            "eligible_tasks": len(el_tasks),
            "tasks_with_dwa_rows": sum(1 for t in el_tasks if paths.get(t)),
            "tasks_with_complete_hierarchy": len(resolved),
            "unmapped_tasks": len(unmapped),
            "tasks_with_multiple_paths": multi,
            "eligible_gwas": len(el_gwas),
            "gwas_with_descendant_eligible_task": sum(
                1 for g in el_gwas if desc.get(g)),
            "gwas_standalone": sum(1 for g in el_gwas if not desc.get(g)),
            "contextual_below_threshold_gwas": len(soc_obj["contextual_gwas"]),
            "hierarchy_rows": sum(1 for r in out_rows
                                  if r["onetsoc_code"] == soc),
        }

    conn.close()

    os.makedirs(OUT, exist_ok=True)
    fields = list(out_rows[0].keys())
    with open(os.path.join(OUT, "onet_task_activity_hierarchy.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(out_rows)
    with open(os.path.join(OUT, "onet_task_activity_hierarchy.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"run_id": "run_002",
                   "onet_release": "31.0 (August 2026)",
                   "relationship_sources": {
                       "task_to_dwa": "tasks_to_dwas (official, many-to-many)",
                       "dwa_to_iwa_gwa": "gwas_to_iwas_to_dwas (dwa_element_id is PK)",
                       "iwa_to_gwa": "gwas_to_iwas",
                       "gwa_importance": "work_activities scale_id='IM'",
                   },
                   "dwa_gwa_join_disagreements": len(disagree),
                   "socs": out_json}, fh, indent=2, ensure_ascii=False)

    # ---- summary ----------------------------------------------------------
    tot_t = sum(s["eligible_tasks"] for s in stats.values())
    tot_r = sum(s["tasks_with_complete_hierarchy"] for s in stats.values())
    tot_u = sum(s["unmapped_tasks"] for s in stats.values())
    tot_m = sum(s["tasks_with_multiple_paths"] for s in stats.values())
    tot_g = sum(s["eligible_gwas"] for s in stats.values())
    tot_gd = sum(s["gwas_with_descendant_eligible_task"] for s in stats.values())
    print("\nper SOC:")
    hdr = ("soc", "tasks", "mapped", "unmapped", "multi-path", "gwas",
           "gwa>task", "standalone", "contextual")
    print("  " + "  ".join(f"{h:>10}" for h in hdr))
    for soc, s in stats.items():
        print("  " + "  ".join(f"{v:>10}" for v in
                               (soc, s["eligible_tasks"],
                                s["tasks_with_complete_hierarchy"],
                                s["unmapped_tasks"], s["tasks_with_multiple_paths"],
                                s["eligible_gwas"],
                                s["gwas_with_descendant_eligible_task"],
                                s["gwas_standalone"],
                                s["contextual_below_threshold_gwas"])))
    print(f"\nTOTAL eligible tasks {tot_t}: {tot_r} with a complete "
          f"GWA/IWA/DWA chain ({100*tot_r/tot_t:.1f}%), {tot_u} unmapped, "
          f"{tot_m} with >1 hierarchy path")
    print(f"TOTAL eligible GWA rows {tot_g}: {tot_gd} with >=1 eligible "
          f"descendant task, {tot_g - tot_gd} standalone")
    print(f"CSV rows: {len(out_rows)}   JSON SOCs: {len(out_json)}")
    print(f"DWA->IWA->GWA disagreements with gwas_to_iwas: {len(disagree)}")
    with open(os.path.join(OUT, "hierarchy_stats.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"stats": stats, "totals": {
            "eligible_tasks": tot_t, "tasks_mapped": tot_r,
            "unmapped_tasks": tot_u, "multi_path_tasks": tot_m,
            "eligible_gwas": tot_g, "gwas_with_descendants": tot_gd,
            "dwa_gwa_join_disagreements": len(disagree)}}, fh, indent=2)
    return 0


def complete_for(tasks, tid, paths, dwa2gi):
    return [d for d in paths.get(tid, []) if d in dwa2gi]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.parse_args()
    raise SystemExit(build())