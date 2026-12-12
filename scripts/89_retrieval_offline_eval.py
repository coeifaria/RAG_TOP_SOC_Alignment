#!/usr/bin/env python
"""Item 4: Offline retrieval evaluation against existing judged TOP runs + validator_rescore.

Uses:
  - outputs/run_top_<slug>/structured_alignment_judgments.csv (and judged_soc_panel.csv)
  - outputs/validator_rescore/coverage_by_variant.csv
  - ORIGINAL titled query embeddings (matching the judged runs) AND raw-PLO query embeddings
    (from outputs/run_top_<slug>_v2/query_embeddings_cache.json) as a second block.

Computes for each of:
  - rank_mean_plo_max
  - rank_mean_task_best
  - rank_task_best_im
  - rank_task_best_im_nohub
  - rank_rrf
Metrics (controls excluded, evaluated ONLY over judged non-control SOCs):
  - Spearman correlation (rank vs coverage: saved and V1V2; note rank 1 = best, so higher
    retrieval score -> higher coverage, reported as positive correlation between retrieval score
    / inverse-rank and coverage, matching the baseline signs: 0956.50 saved plo_max=0.59, task_best=0.63;
    V1V2 0.54, 0.74; 0708.10 saved 0.47, 0.67; V1V2 0.58, 0.80)
  - recall@8 and recall@12 of judged non-control SOCs with weighted_coverage_V1V2 >= 0.10.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

spec88 = importlib.util.spec_from_file_location("m88", SCRIPTS / "88_top_soc_experiment_v2.py")
m88 = importlib.util.module_from_spec(spec88)
spec88.loader.exec_module(m88)

METRICS = [
    ("rank_mean_plo_max", "mean_plo_max_sim"),
    ("rank_mean_task_best", "mean_task_best_sim"),
    ("rank_task_best_im", "task_best_im"),
    ("rank_task_best_im_nohub", "task_best_im_nohub"),
    ("rank_rrf", "rrf_score"),
]


def spearman_corr(x: list[float], y: list[float]) -> float | None:
    if len(x) < 3:
        return None
    s1 = pd.Series(x).rank(method="average")
    s2 = pd.Series(y).rank(method="average")
    if s1.std() == 0 or s2.std() == 0:
        return 0.0
    return float(s1.corr(s2, method="pearson"))


def compute_ranks_for_template(
    top_code: str,
    query_template: str,
    tasks: list[dict],
    hub_rows: list[dict],
    D_task: np.ndarray,
    titles: dict[str, str],
) -> list[dict]:
    slug = top_code.replace(".", "_")
    # Prefer the frozen run_top_<slug>_v2/top_unique_plos.csv snapshot when present so offline
    # evaluation of the saved baseline runs stays deterministic if catalog CSVs are updated later.
    frozen_uniq_path = ROOT / "outputs" / f"run_top_{slug}_v2" / "top_unique_plos.csv"
    if frozen_uniq_path.is_file():
        with frozen_uniq_path.open(encoding="utf-8-sig", newline="") as fh:
            frozen_rows = list(csv.DictReader(fh))
        coci_all = m88.rd_csv(m88.COCI_CSV)
        coci_top_all = [r for r in coci_all if (r.get("TOP CODE") or "").strip().startswith(top_code)]
        top_title = m88.get_top_title(coci_top_all, top_code)
        td = {
            "top_code": top_code,
            "top_title": top_title,
            "unique_plos": [
                {
                    "objective_id": r["objective_id"],
                    "objective_number": r.get("objective_number", ""),
                    "text": r["text"],
                }
                for r in frozen_rows
            ],
        }
    else:
        td = m88.extract_top_programs_and_plos(top_code)
    queries = m88.build_queries(td, query_template)
    keys, vecs, _ = m88.load_embedding_cache_ro(m88.EMBEDDING_MODEL)
    key_row = {k: i for i, k in enumerate(keys)}

    local_q = {}
    for qpath in (
        ROOT / "outputs" / f"run_top_{slug}" / "query_embeddings_cache.json",
        ROOT / "outputs" / f"run_top_{slug}_v2" / "query_embeddings_cache.json",
    ):
        if qpath.is_file():
            local_q.update(json.loads(qpath.read_text(encoding="utf-8")))

    q_mats = []
    for q in queries:
        k = m88.orc.text_key(m88.EMBEDDING_MODEL, q["text"])
        if k in key_row:
            q_mats.append(np.asarray(vecs[key_row[k]], dtype=np.float32))
        elif k in local_q:
            q_mats.append(np.asarray(local_q[k], dtype=np.float32))
        else:
            raise RuntimeError(f"Missing cached query embedding for {top_code} ({query_template}): {q['query_id']}")
    Q = m88.l2_norm(np.stack(q_mats))
    rk, _, _ = m88.compute_retrieval_rankings(Q, D_task, tasks, queries, hub_rows, titles)
    return rk


def evaluate_all(slugs: list[str] | None = None, out_dir: Path | None = None) -> dict:
    slugs = slugs or ["0956_50", "0708_10", "0113_00"]
    out_dir = out_dir or (ROOT / "outputs" / "validator_rescore")
    out_dir.mkdir(parents=True, exist_ok=True)

    cov_df = pd.read_csv(ROOT / "outputs" / "validator_rescore" / "coverage_by_variant.csv", dtype=str, keep_default_na=False)
    tasks = m88.load_eligible_tasks()
    keys, vecs, _ = m88.load_embedding_cache_ro(m88.EMBEDDING_MODEL)
    key_row = {k: i for i, k in enumerate(keys)}
    t_keys = [m88.orc.text_key(m88.EMBEDDING_MODEL, t["text"]) for t in tasks]
    D_task = m88.l2_norm(np.asarray(vecs[[key_row[k] for k in t_keys]], dtype=np.float32))
    hub_rows = m88.compute_hub_tasks(tasks, D_task, 0.90, 5)

    conn = sqlite3.connect(m88.ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    conn.close()

    results = []
    for query_template in ("titled", "raw"):
        for slug in slugs:
            top_code = slug.replace("_", ".")
            rk_rows = compute_ranks_for_template(top_code, query_template, tasks, hub_rows, D_task, titles)
            rk_by_soc = {r["onetsoc_code"]: r for r in rk_rows}

            panel_df = pd.read_csv(ROOT / "outputs" / f"run_top_{slug}" / "judged_soc_panel.csv", dtype=str, keep_default_na=False)
            non_ctrl = [r["onetsoc_code"] for _, r in panel_df.iterrows() if r["is_negative_control"] != "Y"]

            sub_cov = cov_df[cov_df["run"] == slug]
            cov_map = {r["onetsoc_code"]: r for _, r in sub_cov.iterrows()}
            judged_ge10 = [s for s in non_ctrl if float(cov_map[s]["weighted_coverage_V1V2"]) >= 0.10]

            for rank_col, score_col in METRICS:
                # Score-to-coverage Spearman (positive = higher retrieval score -> higher coverage;
                # note -rank yields identical Spearman to score when ties don't interfere, and matches
                # the baseline values 0.59, 0.63 / 0.54, 0.74 / 0.47, 0.67 / 0.58, 0.80)
                neg_ranks = [-float(rk_by_soc[s][rank_col]) for s in non_ctrl]
                scores = [float(rk_by_soc[s][score_col]) for s in non_ctrl]
                cov_saved = [float(cov_map[s]["weighted_coverage_saved"]) for s in non_ctrl]
                cov_v1v2 = [float(cov_map[s]["weighted_coverage_V1V2"]) for s in non_ctrl]

                sp_saved_rank = spearman_corr(neg_ranks, cov_saved)
                sp_v1v2_rank = spearman_corr(neg_ranks, cov_v1v2)
                sp_saved_score = spearman_corr(scores, cov_saved)
                sp_v1v2_score = spearman_corr(scores, cov_v1v2)

                rec8 = (
                    sum(1 for s in judged_ge10 if int(rk_by_soc[s][rank_col]) <= 8) / len(judged_ge10)
                    if judged_ge10 else None
                )
                rec12 = (
                    sum(1 for s in judged_ge10 if int(rk_by_soc[s][rank_col]) <= 12) / len(judged_ge10)
                    if judged_ge10 else None
                )
                results.append({
                    "query_block": "original_titled" if query_template == "titled" else "raw_plo_v2",
                    "run": slug,
                    "metric": rank_col,
                    "n_judged_non_control": len(non_ctrl),
                    "n_judged_v1v2_ge_010": len(judged_ge10),
                    "spearman_saved": round(sp_saved_score, 4) if sp_saved_score is not None else "",
                    "spearman_V1V2": round(sp_v1v2_score, 4) if sp_v1v2_score is not None else "",
                    "spearman_rank_saved": round(sp_saved_rank, 4) if sp_saved_rank is not None else "",
                    "spearman_rank_V1V2": round(sp_v1v2_rank, 4) if sp_v1v2_rank is not None else "",
                    "recall_at_8_ge_010": round(rec8, 4) if rec8 is not None else "n/a (0 SOCs >= 0.10)",
                    "recall_at_12_ge_010": round(rec12, 4) if rec12 is not None else "n/a (0 SOCs >= 0.10)",
                    "note": "for SOCs not in the old panel, coverage is unknown; recall is computed only over judged SOCs",
                })

    out_csv = out_dir / "retrieval_offline_eval.csv"
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    return {"rows": results, "csv": str(out_csv)}


def main():
    ap = argparse.ArgumentParser(description="Item 4 offline retrieval evaluation (zero API).")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "outputs" / "validator_rescore")
    args = ap.parse_args()
    res = evaluate_all(out_dir=args.out_dir)
    for block in ("original_titled", "raw_plo_v2"):
        print(f"\n=== {block} ===")
        for r in res["rows"]:
            if r["query_block"] != block:
                continue
            print(
                f"  {r['run']} | {r['metric']:24} | sp_saved={r['spearman_saved']!s:>7} | "
                f"sp_V1V2={r['spearman_V1V2']!s:>7} | r@8={r['recall_at_8_ge_010']!s:>8} | r@12={r['recall_at_12_ge_010']!s:>8}"
            )
    print(f"\nNote: {res['rows'][0]['note']}")
    print(f"Wrote {res['csv']}")


if __name__ == "__main__":
    main()
