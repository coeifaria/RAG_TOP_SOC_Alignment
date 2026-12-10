#!/usr/bin/env python
"""Candidate-SOC retrieval for an arbitrary program (Round 1 formula).

    uv run --with numpy --with requests python scripts/72_program_retrieve.py \
        --profile outputs/program_37286/program_profile.json

Identical method to scripts/03_embed_retrieve.py, generalised from exactly
four objectives to N:
  primary_score   = mean over objectives of max core-task cosine per SOC
  breadth         = objectives with a core-task match >= 0.50
  top3_mean       = mean over objectives of the mean of the top-3 sims
  title_only      = max core-task sim for the title-only query
  gwa_score       = supplementary only, never ranks
Ties: primary desc, breadth desc, title desc, SOC code asc.
Shares the Voyage cache (only new query texts are embedded).

Writes into the program's own directory (never overwrites Round 1 files):
  embedding_retrieval_matches.csv
  candidate_soc_rankings.csv
  soc_task_inventory.csv   (eligible Core Tasks for the judged SOCs)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import openrouter_client as orc  # noqa: E402

OUT1 = os.path.join(ROOT, "outputs")
CACHE_DIR = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE_DIR, "api_usage.jsonl")
BREADTH_THRESHOLD = 0.50


def norm(a):
    n = np.linalg.norm(a, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return a / n


def write_csv(p, rows, fields=None):
    f = fields or list(rows[0].keys())
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=f)
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--controls", default="13-2011.00,15-1252.00",
                    help="protocol negative-control SOCs always judged")
    args = ap.parse_args()

    prof_path = os.path.abspath(args.profile)
    outdir = os.path.dirname(prof_path)
    cfg = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
    profile = json.load(open(prof_path, encoding="utf-8"))

    orc.init_credentials(ROOT)
    orc.RUN_LABEL = "program_run"
    rc = cfg["retrieval"]
    model = cfg["models"]["embedding"]
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    print(f"program         : {profile['program_title']} "
          f"({profile.get('college')} {profile.get('coci_control_number')})")
    print(f"objectives      : {len(profile['objectives'])}")
    print(f"embedding model : {model}")
    print(f"budget          : spent ${budget.spent:.4f} / "
          f"cap ${budget.cap:.2f}")

    # ------------------------------------------------ eligible items
    tasks, gwas = [], []
    with open(os.path.join(OUT1, "onet_items.csv"), encoding="utf-8",
              newline="") as fh:
        for row in csv.DictReader(fh):
            if row["eligible"] != "Y":
                continue
            rec = {"item_id": row["item_id"], "soc": row["onetsoc_code"],
                   "text": row["text"], "label": row["label"]}
            (tasks if row["item_type"] == "task" else gwas).append(rec)
    print(f"eligible core tasks : {len(tasks):,} across "
          f"{len({t['soc'] for t in tasks})} SOCs")
    print(f"eligible gwa rows   : {len(gwas):,}")

    # ------------------------------------------------------- queries
    tmpl = rc["objective_query_template"]
    queries = []
    for o in profile["objectives"]:
        queries.append({
            "query_id": o["objective_id"],
            "query_type": "objective",
            "text": tmpl.format(program_title=profile["program_title"],
                                objective_number=o["objective_number"],
                                objective_text=o["text"]),
        })
    queries.append({
        "query_id": "title_only", "query_type": "title_baseline",
        "text": rc["title_query_template"].format(
            program_title=profile["program_title"]),
    })
    n_obj = len(profile["objectives"])
    obj_idx = [i for i, q in enumerate(queries)
               if q["query_type"] == "objective"]
    title_idx = next(i for i, q in enumerate(queries)
                     if q["query_type"] == "title_baseline")

    def gwa_text(g):
        return f"{g['label']}: {g['text']}" if g["label"] else g["text"]

    task_texts = {orc.text_key(model, t["text"]): t["text"] for t in tasks}
    gwa_texts = {orc.text_key(model, gwa_text(g)): gwa_text(g) for g in gwas}
    query_texts = {orc.text_key(model, q["text"]): q["text"] for q in queries}

    cache = orc.EmbeddingCache(CACHE_DIR, model)
    before = len(cache.keys)
    print(f"cache rows before: {before:,}")
    if args.dry_run:
        cache.embed_missing({**task_texts, **gwa_texts, **query_texts},
                            budget, batch_size=rc["embedding_batch_size"],
                            concurrency=rc["embedding_concurrency"],
                            dry_run=True)
        return 0
    all_texts = {**task_texts, **gwa_texts, **query_texts}
    cache.embed_missing(all_texts, budget,
                        batch_size=rc["embedding_batch_size"],
                        concurrency=rc["embedding_concurrency"])
    print(f"cache rows after : {len(cache.keys):,}  (+{len(cache.keys) - before} "
          f"embedded) | spent ${budget.spent:.4f}")

    t_keys = [orc.text_key(model, t["text"]) for t in tasks]
    g_keys = [orc.text_key(model, gwa_text(g)) for g in gwas]
    q_keys = [orc.text_key(model, q["text"]) for q in queries]
    key_row = {k: i for i, k in enumerate(cache.keys)}
    for label, ks in (("task", t_keys), ("gwa", g_keys), ("query", q_keys)):
        absent = [k for k in ks if k not in key_row]
        if absent:
            raise RuntimeError(f"{len(absent)} {label} vectors missing "
                               f"after embedding")
    D_task = norm(cache.vectors[[key_row[k] for k in t_keys]])
    D_gwa = norm(cache.vectors[[key_row[k] for k in g_keys]])
    Q = norm(cache.vectors[[key_row[k] for k in q_keys]])
    S_task = Q @ D_task.T
    S_gwa = Q @ D_gwa.T
    print(f"similarity: tasks {S_task.shape}, gwas {S_gwa.shape}")

    # -------------------------------------------------- match table
    containing = {}
    for t in tasks:
        containing.setdefault(("task", t["item_id"]), set()).add(t["soc"])
    for g in gwas:
        containing.setdefault(("gwa", g["item_id"]), set()).add(g["soc"])
    match_rows = []
    for qi, q in enumerate(queries):
        for item_type, recs, S, k in (
                ("task", tasks, S_task[qi], rc["top_k_per_objective_task"]),
                ("gwa", gwas, S_gwa[qi], rc["top_k_per_objective_gwa"])):
            if item_type == "gwa":
                best = {}
                for j, sc in enumerate(S):
                    eid = recs[j]["item_id"]
                    if eid not in best or sc > best[eid][0]:
                        best[eid] = (sc, j)
                order = [j for _, j in sorted(best.values(),
                                              key=lambda x: -x[0])[:k]]
            else:
                order = list(np.argsort(-S)[:k])
            for rank, j in enumerate(order, start=1):
                rec = recs[j]
                match_rows.append({
                    "program_key": profile["program_key"],
                    "query_id": q["query_id"], "query_type": q["query_type"],
                    "query_text": q["text"], "item_type": item_type,
                    "item_id": rec["item_id"], "onetsoc_code": rec["soc"],
                    "soc6": rec["soc"][:7],
                    "gwa_label": rec.get("label", ""),
                    "similarity": round(float(S[j]), 6), "rank": rank,
                    "item_text": rec["text"],
                    "n_socs_containing_item": len(
                        containing.get((item_type, rec["item_id"]),
                                       {rec["soc"]})),
                    "embedding_model": model,
                })
    write_csv(os.path.join(outdir, "embedding_retrieval_matches.csv"),
              match_rows)

    # ----------------------------------------------- aggregate to SOC
    socs = sorted({t["soc"] for t in tasks})
    task_soc_idx = {s: [] for s in socs}
    for i, t in enumerate(tasks):
        task_soc_idx[t["soc"]].append(i)
    gwa_soc_idx = {}
    for i, g in enumerate(gwas):
        gwa_soc_idx.setdefault(g["soc"], []).append(i)
    elig = {}
    with open(os.path.join(OUT1, "onet_items.csv"), encoding="utf-8",
              newline="") as fh:
        for row in csv.DictReader(fh):
            if row["eligible"] != "Y":
                continue
            c = elig.setdefault(row["onetsoc_code"], {"task": 0, "gwa": 0})
            c[row["item_type"]] += 1
    conn = sqlite3.connect(os.path.join(CACHE_DIR, "onet31.sqlite"))
    titles = dict(conn.execute("select onetsoc_code, title "
                               "from occupation_data"))
    conn.close()

    agg = []
    for s in socs:
        idx = task_soc_idx[s]
        maxes = [float(S_task[i, idx].max()) for i in obj_idx]
        top3 = [float(np.sort(S_task[i, idx])[-3:].mean()) for i in obj_idx]
        gidx = gwa_soc_idx.get(s, [])
        row = {
            "onetsoc_code": s, "soc6": s[:7], "title": titles.get(s, ""),
            "primary_score": round(float(np.mean(maxes)), 6),
            "objective_breadth_ge_0_50": sum(1 for m in maxes
                                             if m >= BREADTH_THRESHOLD),
            "top3_mean_score": round(float(np.mean(top3)), 6),
            "title_only_score": round(float(S_task[title_idx, idx].max()), 6),
            "gwa_score_supplementary": (
                "" if not gidx else
                round(float(np.mean([S_gwa[i, gidx].max()
                                     for i in obj_idx])), 6)),
            "n_core_tasks": len(idx),
            "eligible_gwa_count": elig.get(s, {}).get("gwa", 0),
        }
        for i, m in enumerate(maxes, start=1):
            row[f"objective_max_{i:02d}"] = round(m, 6)
        agg.append(row)
    agg.sort(key=lambda r: (-r["primary_score"],
                            -r["objective_breadth_ge_0_50"],
                            -r["title_only_score"], r["onetsoc_code"]))
    by_title = sorted(agg, key=lambda r: (-r["title_only_score"],
                                          -r["primary_score"],
                                          r["onetsoc_code"]))
    t_rank = {r["onetsoc_code"]: i + 1 for i, r in enumerate(by_title)}
    top_n, judge_n = rc["candidate_socs"], rc["judge_top_n"]
    for i, r in enumerate(agg, start=1):
        r["retrieval_rank"] = i
        r["title_only_rank"] = t_rank[r["onetsoc_code"]]
        r["in_top30"] = "Y" if i <= top_n else "N"
        r["judged_top10"] = "Y" if i <= judge_n else "N"
        r["retrieval_reason"] = (
            f"mean-of-objective-max core-task similarity over {n_obj} "
            f"objectives; {r['objective_breadth_ge_0_50']}/{n_obj} with a "
            f"core-task match >= {BREADTH_THRESHOLD}")
    fields = ["onetsoc_code", "soc6", "title", "primary_score",
              "objective_breadth_ge_0_50", "top3_mean_score",
              "title_only_score", "gwa_score_supplementary", "n_core_tasks",
              "eligible_gwa_count"] + \
        [f"objective_max_{i:02d}" for i in range(1, n_obj + 1)] + \
        ["retrieval_rank", "title_only_rank", "in_top30", "judged_top10",
         "retrieval_reason"]
    write_csv(os.path.join(outdir, "candidate_soc_rankings.csv"), agg, fields)

    # ------------ inventory for judged SOCs (retrieved top-10 + controls)
    top = [r["onetsoc_code"] for r in agg[:judge_n]]
    controls = [c.strip() for c in args.controls.split(",") if c.strip()]
    judged = top + [c for c in controls if c not in top]
    inv = []
    with open(os.path.join(OUT1, "onet_items.csv"), encoding="utf-8",
              newline="") as fh:
        for row in csv.DictReader(fh):
            if row["item_type"] == "task" and row["eligible"] == "Y" \
                    and row["onetsoc_code"] in judged:
                inv.append({
                    "run_id": "program_run",
                    "onetsoc_code": row["onetsoc_code"],
                    "soc6": row["onetsoc_code"][:7],
                    "occupation_title": titles.get(row["onetsoc_code"], ""),
                    "soc_group": ("retrieved_top10" if
                                  row["onetsoc_code"] in top else
                                  "distant_negative_control"),
                    "task_id": row["item_id"], "task_text": row["text"],
                    "task_importance": row["im_value"], "task_type": "Core",
                    "eligible": "Y", "in_denominator": "Y",
                    "in_both_programs": "n/a",
                    "occupation_description": "",
                })
    write_csv(os.path.join(outdir, "soc_task_inventory.csv"), inv)

    print(f"\nTop {top_n} (judge {judge_n}) for "
          f"{profile['program_title']}:")
    print(f"{'rk':>3} {'SOC':<11} {'primary':>8} {'brd':>3} {'t3':>7} "
          f"{'title':>7} {'#T':>3}  title")
    for r in agg[:top_n]:
        print(f"{r['retrieval_rank']:>3} {r['onetsoc_code']:<11} "
              f"{r['primary_score']:>8.4f} "
              f"{r['objective_breadth_ge_0_50']:>3} "
              f"{r['top3_mean_score']:>7.4f} {r['title_only_score']:>7.4f} "
              f"{r['n_core_tasks']:>3}  {r['title']}")
    overlap = len({r["onetsoc_code"] for r in agg[:top_n]}
                  & {r["onetsoc_code"] for r in by_title[:top_n]})
    print(f"\ntitle-only baseline overlap with primary top-30: "
          f"{overlap}/{top_n}")
    print(f"judged SOCs: {len(judged)} ({len(top)} retrieved + "
          f"{len([c for c in controls if c not in top])} controls)")
    print(f"inventory rows for judged SOCs: {len(inv)}")
    print(f"spent: ${budget.spent:.4f} / cap ${budget.cap:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
