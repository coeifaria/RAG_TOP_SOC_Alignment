#!/usr/bin/env python
"""Round 6, step 1: official occupation -> DWA inventory for the ten SOCs.

    uv run python scripts/40_build_dwa_inventory.py

Reads the official O*NET 31.0 hierarchy (task_statements, task_ratings,
tasks_to_dwas, gwas_to_iwas_to_dwas, content_model_reference) and the
unchanged Round 1/4 eligible-Core-Task denominator (outputs/onet_items.csv).

Outputs (outputs/run_006/):
    onet_soc_dwa_inventory.csv   one row per UNIQUE (SOC, DWA) pair
    onet_task_dwa_links.csv      every official task<->DWA link, incl. tasks
                                 with no official DWA mapping

Many-to-many is preserved in the link file and deduplicated in the inventory:
a DWA reached through several tasks or hierarchy paths is ONE evaluation unit.
No DWA importance is invented here -- O*NET publishes no occupation-specific
DWA importance rating.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_006")
DB = os.path.join(ROOT, "cache", "onet31.sqlite")
ONET_RELEASE = "31.0 (August 2026)"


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
    with open(os.path.join(ROOT, "config_run_006.json"), encoding="utf-8") as fh:
        r6 = json.load(fh)

    ranks = rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    top = sorted([r for r in ranks if r["judged_top10"] == "Y"],
                 key=lambda r: int(r["retrieval_rank"]))
    SOCS = [(r["onetsoc_code"], r["title"], int(r["retrieval_rank"]))
            for r in top]
    soc_codes = [s[0] for s in SOCS]

    # unchanged denominator: eligible Core Tasks (Round 1/4 definition)
    elig = {}
    for r in rd(os.path.join(OUT1, "onet_items.csv")):
        if r["item_type"] == "task" and r["eligible"] == "Y":
            elig.setdefault(r["onetsoc_code"], {})[r["item_id"]] = r

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    q = conn.execute

    tasks = {}
    for soc in soc_codes:
        for r in q("""select t.task_id, t.task, t.task_type,
                             im.data_value im, rt.data_value rt
                      from task_statements t
                      left join task_ratings im on im.task_id=t.task_id
                           and im.scale_id='IM'
                      left join task_ratings rt on rt.task_id=t.task_id
                           and rt.scale_id='RT'
                      where t.onetsoc_code=?""", (soc,)):
            tasks[(soc, str(r["task_id"]))] = dict(r)

    links = {}   # (soc, task_id) -> [dwa rows]
    for r in q("select onetsoc_code, task_id, dwa_element_id, date_updated, "
               "domain_source from tasks_to_dwas "
               "where onetsoc_code in (%s)" % ",".join("?" * len(soc_codes)),
               soc_codes):
        links.setdefault((r["onetsoc_code"], str(r["task_id"])), []).append(
            dict(r))

    dwa_parent = {r["dwa_element_id"]: dict(r) for r in q(
        "select dwa_element_id, dwa_element_name, iwa_element_id, "
        "gwa_element_id from gwas_to_iwas_to_dwas")}
    ref = {r["element_id"]: dict(r) for r in q(
        "select element_id, element_name, description from "
        "content_model_reference")}
    occ = {r["onetsoc_code"]: dict(r) for r in q(
        "select onetsoc_code, title, description from occupation_data")}

    # ---------------------------------------------------------- link file
    link_rows = []
    for soc, title, rank in SOCS:
        core = elig.get(soc, {})
        for (s, tid), lks in sorted(links.items()):
            if s != soc or tid not in core:
                continue
            t = tasks[(soc, tid)]
            dwas = sorted({l["dwa_element_id"] for l in lks})
            if not dwas:
                continue
            for d in dwas:
                p = dwa_parent.get(d, {})
                link_rows.append({
                    "run_id": "run_006", "onetsoc_code": soc, "soc6": soc[:7],
                    "occupation_title": title, "retrieval_rank": rank,
                    "task_id": tid, "task_text": t["task"],
                    "task_type": t["task_type"],
                    "task_importance": t["im"],
                    "task_relevance": t["rt"],
                    "in_denominator": "Y",
                    "dwa_element_id": d,
                    "dwa_text": (ref.get(d, {}).get("element_name")
                                 or p.get("dwa_element_name") or ""),
                    "dwa_text_from": ("content_model_reference"
                                      if ref.get(d, {}).get("element_name")
                                      else "gwas_to_iwas_to_dwas"),
                    "iwa_element_id": p.get("iwa_element_id", ""),
                    "iwa_name": ref.get(p.get("iwa_element_id"), {}).get(
                        "element_name", ""),
                    "gwa_element_id": p.get("gwa_element_id", ""),
                    "gwa_name": ref.get(p.get("gwa_element_id"), {}).get(
                        "element_name", ""),
                    "n_dwas_for_this_task": len(dwas),
                    "link_date_updated": lks[0]["date_updated"],
                    "link_domain_source": lks[0]["domain_source"],
                    "onet_release": ONET_RELEASE,
                    "source_tables": ("tasks_to_dwas+gwas_to_iwas_to_dwas"
                                      "+content_model_reference"),
                    "is_evaluation_unit": "N (link only; the unique "
                                          "(SOC,DWA) pair is judged once)",
                })
        # eligible Core Tasks with NO official DWA mapping: recorded, not dropped
        for tid in sorted(core):
            if (soc, tid) in links:
                continue
            t = tasks[(soc, tid)]
            link_rows.append({
                "run_id": "run_006", "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title, "retrieval_rank": rank,
                "task_id": tid, "task_text": t["task"],
                "task_type": t["task_type"], "task_importance": t["im"],
                "task_relevance": t["rt"], "in_denominator": "Y",
                "dwa_element_id": "",
                "dwa_text": "", "dwa_text_from": "",
                "iwa_element_id": "", "iwa_name": "",
                "gwa_element_id": "", "gwa_name": "",
                "n_dwas_for_this_task": 0,
                "link_date_updated": "", "link_domain_source": "",
                "onet_release": ONET_RELEASE,
                "source_tables": "tasks_to_dwas",
                "is_evaluation_unit": "N (no official DWA mapping exists "
                                      "for this Core Task)",
            })
    write(os.path.join(OUT, "onet_task_dwa_links.csv"), link_rows)

    # ---------------------------------------------------- unique DWA file
    inv = []
    for soc, title, rank in SOCS:
        core = elig.get(soc, {})
        by_dwa = {}
        for (s, tid), lks in links.items():
            if s != soc or tid not in core:
                continue
            for l in lks:
                by_dwa.setdefault(l["dwa_element_id"], set()).add(tid)
        for d in sorted(by_dwa):
            tids = sorted(by_dwa[d], key=lambda t: -float(
                tasks[(soc, t)]["im"] or 0))
            p = dwa_parent.get(d, {})
            text = ref.get(d, {}).get("element_name") or p.get(
                "dwa_element_name") or ""
            other = p.get("dwa_element_name") or ""
            inv.append({
                "run_id": "run_006", "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title, "retrieval_rank": rank,
                "dwa_element_id": d,
                "dwa_text": text,
                "dwa_text_from": ("content_model_reference"
                                  if ref.get(d, {}).get("element_name")
                                  else "gwas_to_iwas_to_dwas"),
                "dwa_text_second_source": other,
                "dwa_text_sources_agree": "Y" if (not other or text == other)
                                          else "N",
                "iwa_element_id": p.get("iwa_element_id", ""),
                "iwa_name": ref.get(p.get("iwa_element_id"), {}).get(
                    "element_name", ""),
                "gwa_element_id": p.get("gwa_element_id", ""),
                "gwa_name": ref.get(p.get("gwa_element_id"), {}).get(
                    "element_name", ""),
                "n_linked_core_tasks": len(tids),
                "linked_core_task_ids": "|".join(tids),
                "linked_core_task_texts": " || ".join(
                    tasks[(soc, t)]["task"] for t in tids),
                "linked_core_task_importances": "|".join(
                    str(tasks[(soc, t)]["im"]) for t in tids),
                "sum_linked_task_importance": round(
                    sum(float(tasks[(soc, t)]["im"] or 0) for t in tids), 4),
                "n_dwas_for_each_linked_task": "|".join(
                    f"{t}:{len({l['dwa_element_id'] for l in links[(soc, t)]})}"
                    for t in tids),
                "n_distinct_dwas_in_this_soc": 0,
                "native_dwa_importance": "none_published_by_onet",
                "derived_weight_status": ("available_from_linked_tasks; "
                                          "reported only as a separately "
                                          "labelled sensitivity measure"),
                "soc_description": occ.get(soc, {}).get("description", ""),
                "onet_release": ONET_RELEASE,
                "source_tables": ("tasks_to_dwas+gwas_to_iwas_to_dwas"
                                  "+content_model_reference"),
                "provenance": "official O*NET relationship, never an "
                              "inferred semantic similarity",
            })
    for soc in {r["onetsoc_code"] for r in inv}:
        n = sum(1 for r in inv if r["onetsoc_code"] == soc)
        for r in inv:
            if r["onetsoc_code"] == soc:
                r["n_distinct_dwas_in_this_soc"] = n
    write(os.path.join(OUT, "onet_soc_dwa_inventory.csv"), inv)
    conn.close()

    # ------------------------------------------------------------- print
    print(f"unique (SOC, DWA) evaluation units : {len(inv)}")
    print(f"official task<->DWA link rows       : "
          f"{sum(1 for r in link_rows if r['dwa_element_id'])}")
    print(f"eligible Core Tasks with no DWA     : "
          f"{sum(1 for r in link_rows if not r['dwa_element_id'])}")
    multi = {r["onetsoc_code"] + "|" + r["task_id"] for r in link_rows
             if r["dwa_element_id"] and int(r["n_dwas_for_this_task"] or 0) > 1}
    print(f"multi-DWA Core Tasks                : {len(multi)}")
    disagree = [r for r in inv if r["dwa_text_sources_agree"] == "N"]
    print(f"DWA text source disagreements       : {len(disagree)}")
    print(f"DWA ids linked to >1 of these SOCs  : "
          f"{len(inv) - len({r['dwa_element_id'] for r in inv})}")
    print("\nper SOC: core tasks / unique DWAs / link rows / multi-DWA tasks")
    for soc, title, rank in SOCS:
        n_t = len(elig.get(soc, {}))
        n_d = sum(1 for r in inv if r["onetsoc_code"] == soc)
        n_l = sum(1 for r in link_rows if r["onetsoc_code"] == soc
                  and r["dwa_element_id"])
        n_m = len({r["task_id"] for r in link_rows
                   if r["onetsoc_code"] == soc and r["dwa_element_id"]
                   and int(r["n_dwas_for_this_task"] or 0) > 1})
        n_none = sum(1 for r in link_rows if r["onetsoc_code"] == soc
                     and not r["dwa_element_id"])
        print(f"  {soc}  tasks={n_t:>3}  dwas={n_d:>3}  links={n_l:>3}  "
              f"multi_dwa_tasks={n_m:>2}  tasks_without_dwa={n_none}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
