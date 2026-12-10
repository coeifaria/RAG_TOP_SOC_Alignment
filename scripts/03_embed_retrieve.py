#!/usr/bin/env python
"""Step 3: embed program queries + O*NET items, retrieve candidate SOCs.

    uv run --with numpy --with requests python scripts/03_embed_retrieve.py
    (add --dry-run to print the budget estimate and make no API calls)

Outputs:
    outputs/embedding_retrieval_matches.csv   (top-k task and GWA matches)
    outputs/candidate_soc_rankings.csv        (top-30 SOC candidates)

Retrieval score (documented, configurable -- see config.json):

    primary(s) = mean over the 4 objectives of  max_{t in CoreTasks(s)} cos(o, t)

    breadth(s) = number of objectives whose best core-task similarity >= 0.50
    tiebreaks  : breadth desc, title-only baseline desc, SOC code asc

    GWA similarity is reported as supplementary evidence and is NOT used to
    rank candidates (a generic GWA hit would otherwise be distributed to
    every occupation that lists it).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import openrouter_client as orc  # noqa: E402

OUT_DIR = os.path.join(ROOT, "outputs")
CACHE_DIR = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE_DIR, "api_usage.jsonl")
BREADTH_THRESHOLD = 0.50


def norm(a: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(a, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return a / n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(OUT_DIR, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)

    creds = orc.init_credentials(ROOT)
    if not all(creds.values()):
        print(f"ERROR: missing credentials: {creds}", file=sys.stderr)
        return 1

    dry = args.dry_run or cfg.get("dry_run", False)
    rc = cfg["retrieval"]
    model = cfg["models"]["embedding"]
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    print(f"embedding model : {model}")
    print(f"budget          : spent ${budget.spent:.4f} / cap ${budget.cap:.2f}")
    if dry:
        print("DRY RUN -- no API calls will be made")

    # ---------------- load eligible items ----------------
    tasks, gwas = [], []
    with open(os.path.join(OUT_DIR, "onet_items.csv"), encoding="utf-8",
              newline="") as fh:
        for row in csv.DictReader(fh):
            if row["eligible"] != "Y":
                continue
            rec = {"item_id": row["item_id"], "soc": row["onetsoc_code"],
                   "text": row["text"], "label": row["label"]}
            (tasks if row["item_type"] == "task" else gwas).append(rec)
    print(f"eligible core tasks : {len(tasks):,}")
    print(f"eligible (soc,gwa)  : {len(gwas):,}  "
          f"({len({g['item_id'] for g in gwas})} unique GWA texts)")

    # ---------------- queries ----------------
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
        "query_id": "title_only",
        "query_type": "title_baseline",
        "text": rc["title_query_template"].format(
            program_title=profile["program_title"]),
    })

    # ---------------- item + query texts ----------------
    def gwa_text(g):
        return f"{g['label']}: {g['text']}" if g["label"] else g["text"]

    task_texts = {orc.text_key(model, t["text"]): t["text"] for t in tasks}
    gwa_texts = {orc.text_key(model, gwa_text(g)): gwa_text(g) for g in gwas}
    query_texts = {orc.text_key(model, q["text"]): q["text"] for q in queries}

    cache = orc.EmbeddingCache(CACHE_DIR, model)
    print(f"embedding cache rows before : {len(cache.keys):,}")
    if args.dry_run:
        cache.embed_missing({**task_texts, **gwa_texts, **query_texts}, budget,
                            batch_size=rc["embedding_batch_size"],
                            concurrency=rc["embedding_concurrency"], dry_run=True)
        est_queries = sum(orc._estimate_tokens(t) for t in query_texts.values())
        print(f"  chat calls planned: 10 independent + 1 grouped = 11 "
              f"(see 04_llm_evaluate.py --dry-run for the chat estimate)")
        print(f"  budget spent so far: ${budget.spent:.4f} / ${budget.cap:.2f}")
        return 0

    all_texts = {**task_texts, **gwa_texts, **query_texts}
    cache.embed_missing(all_texts, budget, batch_size=rc["embedding_batch_size"],
                        concurrency=rc["embedding_concurrency"])
    print(f"embedding cache rows after  : {len(cache.keys):,}  "
          f"(spent ${budget.spent:.4f} / ${budget.cap:.2f})")

    # ---------------- similarity ----------------
    t_keys = [orc.text_key(model, t["text"]) for t in tasks]
    g_keys = [orc.text_key(model, gwa_text(g)) for g in gwas]
    q_keys = [orc.text_key(model, q["text"]) for q in queries]

    key_row = {k: i for i, k in enumerate(cache.keys)}
    for label, ks in (("task", t_keys), ("gwa", g_keys), ("query", q_keys)):
        absent = [k for k in ks if k not in key_row]
        if absent:
            raise RuntimeError(
                f"{len(absent)} {label} vectors missing from cache after "
                f"embedding (first: {absent[0][:16]}...)"
            )
    D_task = norm(cache.vectors[[key_row[k] for k in t_keys]])
    D_gwa = norm(cache.vectors[[key_row[k] for k in g_keys]])
    Q = norm(cache.vectors[[key_row[k] for k in q_keys]])

    S_task = Q @ D_task.T          # n_queries x n_tasks
    S_gwa = Q @ D_gwa.T            # n_queries x n_gwa_rows
    print(f"similarity matrix: tasks {S_task.shape}, gwas {S_gwa.shape}")

    obj_idx = [i for i, q in enumerate(queries) if q["query_type"] == "objective"]
    title_idx = next(i for i, q in enumerate(queries)
                     if q["query_type"] == "title_baseline")

    # ---------------- top-k match table ----------------
    # a GWA text is identical for every occupation that lists it, so GWA
    # matches are deduplicated by element_id (otherwise "top 8 GWAs" returns
    # eight copies of one generic activity from different SOCs)
    containing = {}
    for t in tasks:
        containing.setdefault(("task", t["item_id"]), set()).add(t["soc"])
    for g in gwas:
        containing.setdefault(("gwa", g["item_id"]), set()).add(g["soc"])

    match_rows = []
    for qi, q in enumerate(queries):
        for item_type, recs, S, k in (
            ("task", tasks, S_task[qi], rc["top_k_per_objective_task"]),
            ("gwa", gwas, S_gwa[qi], rc["top_k_per_objective_gwa"]),
        ):
            if item_type == "gwa":
                best = {}
                for j, sc in enumerate(S):
                    eid = recs[j]["item_id"]
                    if eid not in best or sc > best[eid][0]:
                        best[eid] = (sc, j)
                order = [j for _, j in
                         sorted(best.values(), key=lambda x: -x[0])[:k]]
            else:
                order = list(np.argsort(-S)[:k])
            for rank, j in enumerate(order, start=1):
                rec = recs[j]
                match_rows.append({
                    "program_key": profile["program_key"],
                    "run_id": cfg["run_id"],
                    "query_id": q["query_id"],
                    "query_type": q["query_type"],
                    "query_text": q["text"],
                    "item_type": item_type,
                    "item_id": rec["item_id"],
                    "onetsoc_code": rec["soc"],
                    "soc6": rec["soc"][:7],
                    "gwa_label": rec.get("label", ""),
                    "similarity": round(float(S[j]), 6),
                    "rank": rank,
                    "item_text": rec["text"],
                    "n_socs_containing_item": len(
                        containing.get((item_type, rec["item_id"]), {rec["soc"]})),
                    "embedding_model": model,
                })
    matches_path = os.path.join(OUT_DIR, "embedding_retrieval_matches.csv")
    with open(matches_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(match_rows[0].keys()))
        w.writeheader()
        w.writerows(match_rows)

    # ---------------- aggregate to SOC ----------------
    socs = sorted({t["soc"] for t in tasks})
    task_soc_idx = {s: [] for s in socs}
    for i, t in enumerate(tasks):
        task_soc_idx[t["soc"]].append(i)
    gwa_soc_idx = {}
    for i, g in enumerate(gwas):
        gwa_soc_idx.setdefault(g["soc"], []).append(i)

    with open(os.path.join(OUT_DIR, "onet_items.csv"), encoding="utf-8",
              newline="") as fh:
        elig_counts = {}
        for row in csv.DictReader(fh):
            if row["eligible"] != "Y":
                continue
            c = elig_counts.setdefault(row["onetsoc_code"], {"task": 0, "gwa": 0})
            c[row["item_type"]] += 1

    # titles for reporting
    import sqlite3
    conn = sqlite3.connect(os.path.join(CACHE_DIR, "onet31.sqlite"))
    titles = dict(conn.execute("select onetsoc_code, title from occupation_data"))
    conn.close()

    agg = []
    for s in socs:
        idx = task_soc_idx[s]
        maxes = [float(S_task[i, idx].max()) for i in obj_idx]
        top3 = [float(np.sort(S_task[i, idx])[-3:].mean()) for i in obj_idx]
        primary = float(np.mean(maxes))
        breadth = sum(1 for m in maxes if m >= BREADTH_THRESHOLD)
        title_score = float(S_task[title_idx, idx].max())
        gidx = gwa_soc_idx.get(s, [])
        gwa_score = (float(np.mean([S_gwa[i, gidx].max() for i in obj_idx]))
                     if gidx else None)
        agg.append({
            "onetsoc_code": s,
            "soc6": s[:7],
            "title": titles.get(s, ""),
            "primary_score": round(primary, 6),
            "objective_breadth_ge_0_50": breadth,
            "objective_max_lo01": round(maxes[0], 6),
            "objective_max_lo02": round(maxes[1], 6),
            "objective_max_lo03": round(maxes[2], 6),
            "objective_max_lo04": round(maxes[3], 6),
            "top3_mean_score": round(float(np.mean(top3)), 6),
            "title_only_score": round(title_score, 6),
            "gwa_score_supplementary": ("" if gwa_score is None
                                        else round(gwa_score, 6)),
            "n_core_tasks": len(idx),
            "eligible_gwa_count": elig_counts.get(s, {}).get("gwa", 0),
        })

    agg.sort(key=lambda r: (-r["primary_score"],
                            -r["objective_breadth_ge_0_50"],
                            -r["title_only_score"], r["onetsoc_code"]))
    # title-only baseline ranking (recall comparison)
    by_title = sorted(agg, key=lambda r: (-r["title_only_score"],
                                          -r["primary_score"], r["onetsoc_code"]))
    title_rank = {r["onetsoc_code"]: i + 1 for i, r in enumerate(by_title)}
    top_n, judge_n = rc["candidate_socs"], rc["judge_top_n"]
    for i, r in enumerate(agg, start=1):
        r["retrieval_rank"] = i
        r["title_only_rank"] = title_rank[r["onetsoc_code"]]
        r["in_top30"] = "Y" if i <= top_n else "N"
        r["judged_top10"] = "Y" if i <= judge_n else "N"
        r["retrieval_reason"] = (
            "mean-of-objective-max core-task similarity"
            + (f"; {r['objective_breadth_ge_0_50']}/4 objectives with a "
               f"core-task match >= {BREADTH_THRESHOLD}")
        )

    cand_path = os.path.join(OUT_DIR, "candidate_soc_rankings.csv")
    with open(cand_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(agg[0].keys()))
        w.writeheader()
        w.writerows(agg)

    # ---------------- report ----------------
    print(f"\nmatches written : {matches_path} ({len(match_rows)} rows)")
    print(f"candidates      : {cand_path} ({len(agg)} SOCs)")
    print(f"\nTop {top_n} candidates (judged = top {judge_n}):")
    print(f"{'rk':>3} {'SOC':<11} {'primary':>8} {'brd':>3} {'t3':>7} "
          f"{'title':>7} {'#T':>3} {'#G':>3}  title")
    for r in agg[:top_n]:
        print(f"{r['retrieval_rank']:>3} {r['onetsoc_code']:<11} "
              f"{r['primary_score']:>8.4f} {r['objective_breadth_ge_0_50']:>3} "
              f"{r['top3_mean_score']:>7.4f} {r['title_only_score']:>7.4f} "
              f"{r['n_core_tasks']:>3} {r['eligible_gwa_count']:>3}  "
              f"{r['title']}")

    # title-only baseline recall overlap with top-30
    top30 = {r["onetsoc_code"] for r in agg[:top_n]}
    t30 = {r["onetsoc_code"] for r in by_title[:top_n]}
    print(f"\ntitle-only baseline overlap with primary top-30: "
          f"{len(top30 & t30)}/30")
    print(f"spent after embeddings: ${budget.spent:.4f} / ${budget.cap:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())