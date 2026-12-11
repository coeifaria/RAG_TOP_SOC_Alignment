#!/usr/bin/env python
"""Item 3 + 4 + 5: Protocol-fixed TOP-level Program-to-SOC Alignment Pipeline (v2).

Differences from 86_top_soc_experiment.py (which stays untouched):
  - 3.1 TOP code/title hold-out in judge prompt and primary raw-PLO query embeddings
        (titled query template kept behind `--query-template titled` as sensitivity).
  - 3.2 Panel provenance (`selection_source` in {retrieval_plo_max, retrieval_task_best_im,
        retrieval_rrf, lma_only, control}; `--no-lma-in-panel`).
  - 3.3 TOP-specific negative control replacement using statewide LMA SOCs.
  - 3.4 Failed SOCs marked `coverage = "not_evaluable"`, excluded from rank tables.
  - 3.5 `--workers` CLI arg (default 4); records `attempt` (0/1/2) & `retried` (Y/N).
  - 3.6 Validates with `aoc_validation_v2(variant="V1V2")` AND stores `credit_v1_saved`.
  - 3.7 Extended coverage metrics (no composite score), shared-text PLOs, sk_share,
        min_positive_gate (`rank_suppressed`), `coverage_excl_hub_tasks`.
  - 3.8 Deterministic hub-task flagging (`cos >= 0.90`, `other_soc_count >= 5`) -> `hub_tasks.csv`.
  - 3.9 6-digit SOC LMA audit table (`supported`, `not_evaluable`, `unsupported`, `onet_detail_only`).
  - 3.10 Suggestion tables (`suggested_socs.csv` & `suggested_socs_retrieval_only.csv`).
  - 4.  Primary retrieval `task_best_im`, diagnostic `task_best_im_nohub`, per-PLO RRF (`1/(60+rank)`).
  - 5.  `--reliability` mode executing draw 2 (temperature=0.3) against saved Item-1..4 panels
        with byte-identical rebuilt 86 packets + pre-flight draw-1 cache check.

Usage:
  uv run --with numpy --with requests --with pandas python scripts/88_top_soc_experiment_v2.py --top 0956.50 --dry-run
  uv run --with numpy --with requests --with pandas python scripts/88_top_soc_experiment_v2.py --top 0956.50 --embed-only
  uv run --with numpy --with requests --with pandas python scripts/88_top_soc_experiment_v2.py --reliability --execute
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import html
import importlib.util
import json
import os
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import aoc_validation_v2 as v2  # noqa: E402
import openrouter_client as orc  # noqa: E402

COCI_CSV = ROOT / "COCI-Program-Export-2026-10-21.csv"
ONET_ITEMS_CSV = ROOT / "outputs" / "onet_items.csv"
ONET_SQLITE = ROOT / "cache" / "onet31.sqlite"
LEDGER = ROOT / "cache" / "api_usage.jsonl"
LMA_JSON = ROOT.parent / "LMA_DB" / "output" / "coe_code_alignments.json"
CROSSWALK_TOP_SOC_CSV = ROOT / "data" / "crosswalk" / "crosswalk_top_soc.csv"
SOC2018_TO_ONET_CSV = ROOT / "data" / "crosswalk" / "soc2018_to_onet.csv"
PLACEHOLDER_SOCS = {"55-9999", "99-9999"}

CATALOG_ROOTS = [
    ("PerkinsVDashboard", ROOT.parent / "PerkinsVDashboard" / "out"),
    ("eLumenCatalogBuild", ROOT.parent / "eLumenCatalogBuild" / "out"),
    ("PdfCatalogBuild", ROOT.parent / "PdfCatalogBuild" / "out"),
    ("TaftCatalogBuild", ROOT.parent / "TaftCatalogBuild" / "out"),
]

EMBEDDING_MODEL = "voyageai/voyage-4-large"
JUDGE_MODEL = "openai/gpt-6-luna"
BREADTH_THRESHOLD = 0.50
DEFAULT_CONTROLS = ["13-2011.00", "15-1252.00"]
CREDIT = dict(v2.CREDIT)
POSITIVE = set(v2.POSITIVE)
PROMPT_VERSION = "pca_aoc_v1.0_top_pool_val2"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def rd_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def wr_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        if fields:
            with path.open("w", encoding="utf-8", newline="") as fh:
                csv.DictWriter(fh, fieldnames=fields).writeheader()
        else:
            path.write_text("", encoding="utf-8")
        return
    cols = fields or list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def l2_norm(mat: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(mat, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return mat / n


def load_embedding_cache_ro(model: str):
    r75 = load_module("r75_cache", SCRIPTS / "75_prepare_run_007.py")
    return r75.load_embedding_cache(model)


def get_top_title(coci_rows: list[dict], top_code: str) -> str:
    titles = []
    for r in coci_rows:
        tc = (r.get("TOP CODE") or "").strip()
        if tc.startswith(top_code):
            cleaned = re.sub(r"^\d{4}\.\d{2}\*?\s*", "", tc).strip()
            if cleaned:
                titles.append(cleaned)
    if titles:
        return collections.Counter(titles).most_common(1)[0][0]
    return f"TOP {top_code}"


def extract_top_programs_and_plos(top_code: str) -> dict:
    coci_all = rd_csv(COCI_CSV)
    coci_top_all = [r for r in coci_all if (r.get("TOP CODE") or "").strip().startswith(top_code)]
    coci_active = {(r["COLLEGE"], r["CONTROL NUMBER"]): r for r in coci_top_all if r.get("STATUS") == "Active"}
    top_title = get_top_title(coci_top_all, top_code)

    seen_pks = set()
    programs = []
    raw_plos = []
    matched_coci_keys = set()

    for src_name, base in CATALOG_ROOTS:
        if not base.is_dir():
            continue
        for col_dir in sorted(os.listdir(base)):
            cp = base / col_dir
            if not cp.is_dir():
                continue
            pp = cp / "programs.csv"
            op = cp / "outcomes.csv"
            if not (pp.is_file() and op.is_file()):
                continue
            progs = rd_csv(pp)
            outs = rd_csv(op)
            by_pk = collections.defaultdict(list)
            for o in outs:
                txt = norm_ws(o.get("text", ""))
                if txt:
                    by_pk[o["program_key"]].append(txt)
            for p in progs:
                col_name = p.get("coci_college_name", "")
                raw_cns = (p.get("coci_control_number") or "").strip()
                cns = [x.strip() for x in raw_cns.split(";") if x.strip()]
                matched = [cn for cn in cns if (col_name, cn) in coci_active]
                if not matched:
                    continue
                pk = p["program_key"]
                if (col_dir, pk) in seen_pks:
                    continue
                seen_pks.add((col_dir, pk))
                for cn in matched:
                    matched_coci_keys.add((col_name, cn))
                plos = by_pk.get(pk, [])
                if not plos:
                    continue
                programs.append({
                    "source_build": src_name,
                    "college_dir": col_dir,
                    "college": col_name,
                    "coci_control_numbers": ";".join(matched),
                    "program_key": pk,
                    "catalog_title": p.get("catalog_title", ""),
                    "award": p.get("award", ""),
                    "n_plos": len(plos),
                })
                for idx, txt in enumerate(plos, 1):
                    raw_plos.append({
                        "college": col_name,
                        "coci_control_numbers": ";".join(matched),
                        "program_key": pk,
                        "program_title": p.get("catalog_title", ""),
                        "award": p.get("award", ""),
                        "plo_seq_in_program": idx,
                        "text": txt,
                    })

    ci_groups: collections.OrderedDict = collections.OrderedDict()
    for r in raw_plos:
        k = r["text"].lower()
        if k not in ci_groups:
            ci_groups[k] = {"text": r["text"], "sources": []}
        ci_groups[k]["sources"].append(r)

    unique_plos = []
    plo_provenance = []
    for idx, (k, info) in enumerate(ci_groups.items(), 1):
        pid = f"TOP_{top_code.replace('.', '_')}_PLO_{idx:03d}"
        colleges = sorted({s["college"] for s in info["sources"]})
        progs = sorted({f"{s['college']}: {s['program_title']}" for s in info["sources"]})
        unique_plos.append({
            "objective_id": pid,
            "objective_number": idx,
            "text": info["text"],
            "n_occurrences": len(info["sources"]),
            "n_colleges": len(colleges),
            "shared_text_plo": "Y" if len(colleges) >= 2 else "N",
            "colleges": "; ".join(colleges),
            "programs": " | ".join(progs),
        })
        for s in info["sources"]:
            plo_provenance.append({
                "objective_id": pid,
                "canonical_text": info["text"],
                "verbatim_text": s["text"],
                "college": s["college"],
                "coci_control_numbers": s["coci_control_numbers"],
                "program_key": s["program_key"],
                "program_title": s["program_title"],
                "award": s["award"],
                "plo_seq_in_program": s["plo_seq_in_program"],
            })

    missing_coci = [
        {"college": k[0], "control_number": k[1], "title": v.get("TITLE", ""), "award": v.get("AWARD", "")}
        for k, v in sorted(coci_active.items())
        if k not in matched_coci_keys
    ]
    return {
        "top_code": top_code,
        "top_title": top_title,
        "coci_active_count": len(coci_active),
        "matched_coci_count": len(matched_coci_keys),
        "missing_coci": missing_coci,
        "programs": programs,
        "raw_plos": raw_plos,
        "unique_plos": unique_plos,
        "plo_provenance": plo_provenance,
    }


def load_lma_benchmark(top_code: str) -> dict:
    """Post-hoc benchmark only — NEVER passed into embedding or LLM prompts."""
    if not LMA_JSON.is_file():
        return {"cvml_2026": [], "cvml_all": [], "statewide": []}
    data = json.loads(LMA_JSON.read_text(encoding="utf-8"))

    def is_primary_or_listed(r):
        fn = os.path.basename(r.get("pdf_url", ""))
        m = re.match(r"(\d{4}\.\d{2})", fn)
        prim = r.get("top_primary") or (m.group(1) if m else (r.get("top_codes")[0] if r.get("top_codes") else ""))
        return prim == top_code or top_code in (r.get("top_codes") or [])

    cvml_all = [r for r in data["regions"].get("central-california", []) if is_primary_or_listed(r)]
    cvml_2026 = [r for r in cvml_all if str(r.get("post_date", "")).startswith("2026")]
    statewide = []
    for reg, recs in data["regions"].items():
        for r in recs:
            if is_primary_or_listed(r):
                statewide.append({**r, "region": reg})
    return {"cvml_2026": cvml_2026, "cvml_all": cvml_all, "statewide": statewide}


def load_eligible_tasks() -> list[dict]:
    tasks = []
    for row in rd_csv(ONET_ITEMS_CSV):
        if row["eligible"] == "Y" and row["item_type"] == "task":
            tasks.append({
                "item_id": row["item_id"],
                "soc": row["onetsoc_code"],
                "text": row["text"],
                "importance": float(row["im_value"]),
            })
    return tasks


def compute_hub_tasks(
    tasks: list[dict],
    D_task: np.ndarray,
    cos_threshold: float = 0.90,
    min_other_socs: int = 5,
) -> list[dict]:
    """Deterministic hub-task flag using cached task embeddings."""
    S_tt = D_task @ D_task.T
    socs = np.array([t["soc"] for t in tasks])
    hub_rows = []
    for i, t in enumerate(tasks):
        other_socs = set(socs[(S_tt[i] >= cos_threshold) & (socs != t["soc"])])
        cnt = len(other_socs)
        hub_rows.append({
            "task_id": t["item_id"],
            "soc": t["soc"],
            "other_soc_count": cnt,
            "hub_task": "Y" if cnt >= min_other_socs else "N",
        })
    return hub_rows


def build_queries(top_data: dict, query_template: str) -> list[dict]:
    unique_plos = top_data["unique_plos"]
    top_title = top_data["top_title"]
    queries = []
    for u in unique_plos:
        if query_template == "raw":
            qtxt = u["text"]
        elif query_template == "titled":
            qtxt = f"Program: {top_title} | Learning objective {u['objective_number']}: {u['text']}"
        else:
            raise ValueError(f"Unknown query_template: {query_template}")
        queries.append({
            "query_id": u["objective_id"],
            "query_type": "objective",
            "objective_number": u["objective_number"],
            "text": qtxt,
            "raw_plo": u["text"],
        })
    if query_template == "titled":
        queries.append({
            "query_id": "title_only",
            "query_type": "title_baseline",
            "objective_number": 0,
            "text": f"Program: {top_title}",
            "raw_plo": top_title,
        })
    return queries


def ensure_query_vectors(
    queries: list[dict],
    top_code: str,
    outdir: Path,
    budget: orc.Budget,
    execute: bool,
) -> tuple[np.ndarray | None, np.ndarray, list[dict], list[str], dict]:
    """Load task vectors from shared cache; embed missing queries if execute=True."""
    tasks = load_eligible_tasks()
    keys, vecs, rec = load_embedding_cache_ro(EMBEDDING_MODEL)
    key_row = {k: i for i, k in enumerate(keys)}
    t_keys = [orc.text_key(EMBEDDING_MODEL, t["text"]) for t in tasks]
    q_keys = [orc.text_key(EMBEDDING_MODEL, q["text"]) for q in queries]

    missing_t = [k for k in t_keys if k not in key_row]
    if missing_t:
        raise RuntimeError(f"{len(missing_t)} O*NET task embeddings missing from cache")

    qcache_path = outdir / "query_embeddings_cache.json"
    local_q = json.loads(qcache_path.read_text(encoding="utf-8")) if qcache_path.is_file() else {}
    # Also check legacy run_top_<slug>/query_embeddings_cache.json as read-only fallback
    legacy_qcache = ROOT / "outputs" / f"run_top_{top_code.replace('.', '_')}" / "query_embeddings_cache.json"
    if legacy_qcache.is_file():
        legacy_q = json.loads(legacy_qcache.read_text(encoding="utf-8"))
        for k, v in legacy_q.items():
            local_q.setdefault(k, v)

    missing_q = {
        k: q["text"]
        for k, q in zip(q_keys, queries)
        if k not in key_row and k not in local_q
    }
    est_tok = sum(orc._estimate_tokens(v) for v in missing_q.values())
    est_cost = est_tok / 1e6 * orc.price_for(EMBEDDING_MODEL, "input")
    print(
        f"Retrieval cache status: {len(keys):,} shared + {len(local_q)} local query vecs "
        f"(recovery={rec}); {len(missing_q)} new query embeddings needed "
        f"(~{est_tok:,} tok, est ${est_cost:.5f})"
    )

    D_task = l2_norm(np.asarray(vecs[[key_row[k] for k in t_keys]], dtype=np.float32))
    if missing_q and not execute:
        return None, D_task, tasks, q_keys, {"missing_queries": len(missing_q), "est_cost": est_cost}

    if missing_q:
        api_key = orc._API_KEYS["embedding"]
        todo_keys = list(missing_q.keys())
        batch_size = 96
        for i in range(0, len(todo_keys), batch_size):
            batch = todo_keys[i:i + batch_size]
            payload = {"model": EMBEDDING_MODEL, "input": [missing_q[k] for k in batch]}
            t0 = time.time()
            body = orc._post(orc.EMBEDDINGS_URL, api_key, payload, timeout=300)
            usage = body.get("usage") or {}
            cost = usage.get("cost")
            if cost is None:
                cost = usage.get("prompt_tokens", 0) / 1e6 * orc.price_for(EMBEDDING_MODEL, "input")
            budget.record(
                ts=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                run=f"top_{top_code.replace('.', '_')}_v2",
                endpoint="embeddings",
                model=body.get("model", EMBEDDING_MODEL),
                provider=body.get("provider"),
                response_id=body.get("id"),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=0,
                cost_usd=float(cost),
                latency_s=round(time.time() - t0, 3),
                n_inputs=len(batch),
                cache_hit=False,
            )
            vecs_b = [None] * len(batch)
            for row in body["data"]:
                idx = row.get("index")
                if idx is not None and 0 <= idx < len(batch):
                    vecs_b[idx] = row["embedding"]
            for k, v in zip(batch, vecs_b):
                local_q[k] = v
        outdir.mkdir(parents=True, exist_ok=True)
        qcache_path.write_text(json.dumps(local_q), encoding="utf-8")

    q_mats = []
    for k in q_keys:
        if k in key_row:
            q_mats.append(np.asarray(vecs[key_row[k]], dtype=np.float32))
        else:
            q_mats.append(np.asarray(local_q[k], dtype=np.float32))
    Q = l2_norm(np.stack(q_mats))
    return Q, D_task, tasks, q_keys, {"missing_queries": len(missing_q), "est_cost": est_cost}


def compute_retrieval_rankings(
    Q: np.ndarray,
    D_task: np.ndarray,
    tasks: list[dict],
    queries: list[dict],
    hub_rows: list[dict],
    titles: dict[str, str],
) -> tuple[list[dict], list[dict], list[dict]]:
    """Compute Item-4 retrieval rankings (task_best_im, task_best_im_nohub, RRF, mean_plo_max)."""
    S_task = Q @ D_task.T
    obj_indices = [i for i, q in enumerate(queries) if q["query_type"] == "objective"]
    title_indices = [i for i, q in enumerate(queries) if q["query_type"] == "title_baseline"]
    title_idx = title_indices[0] if title_indices else None

    hub_by_tid = {(h["soc"], h["task_id"]): (h["hub_task"] == "Y") for h in hub_rows}

    socs = sorted({t["soc"] for t in tasks})
    soc_task_idx = collections.defaultdict(list)
    for i, t in enumerate(tasks):
        soc_task_idx[t["soc"]].append(i)

    # Per-PLO RRF across all SOCs: each PLO ranks all SOCs by its max task similarity in that SOC
    n_socs = len(socs)
    n_plos = len(obj_indices)
    plo_soc_max = np.zeros((n_plos, n_socs), dtype=np.float32)
    for si, s in enumerate(socs):
        idx = soc_task_idx[s]
        plo_soc_max[:, si] = S_task[np.ix_(obj_indices, idx)].max(axis=1)

    rrf_scores = np.zeros(n_socs, dtype=np.float64)
    for pi in range(n_plos):
        # Deterministic descending tie-break by onetsoc_code ascending
        order = sorted(range(n_socs), key=lambda si: (-float(plo_soc_max[pi, si]), socs[si]))
        for rank, si in enumerate(order, 1):
            rrf_scores[si] += 1.0 / (60.0 + rank)

    soc_rankings = []
    for si, s in enumerate(socs):
        idx = soc_task_idx[s]
        sub = S_task[np.ix_(obj_indices, idx)]
        plo_maxes = sub.max(axis=1)
        task_maxes = sub.max(axis=0)
        imps = np.array([tasks[ti]["importance"] for ti in idx], dtype=np.float64)
        nonhub_mask = np.array([not hub_by_tid[(s, tasks[ti]["item_id"])] for ti in idx], dtype=bool)

        im_sum = float(imps.sum())
        tb_im = float((imps * task_maxes).sum() / im_sum) if im_sum > 0 else 0.0
        if nonhub_mask.any() and float(imps[nonhub_mask].sum()) > 0:
            tb_im_nohub = float((imps[nonhub_mask] * task_maxes[nonhub_mask]).sum() / imps[nonhub_mask].sum())
            all_hub = "N"
        else:
            tb_im_nohub = tb_im
            all_hub = "Y"

        top5_plo = float(np.sort(plo_maxes)[-min(5, len(plo_maxes)):].mean())
        title_max = float(S_task[title_idx, idx].max()) if title_idx is not None else 0.0
        soc_rankings.append({
            "onetsoc_code": s,
            "soc6": s[:7],
            "title": titles.get(s, ""),
            "n_core_tasks": len(idx),
            "n_nonhub_tasks": int(nonhub_mask.sum()),
            "all_hub": all_hub,
            "task_best_im": round(tb_im, 6),
            "task_best_im_nohub": round(tb_im_nohub, 6),
            "rrf_score": round(float(rrf_scores[si]), 8),
            "mean_plo_max_sim": round(float(plo_maxes.mean()), 6),
            "mean_task_best_sim": round(float(task_maxes.mean()), 6),
            "top5_plo_mean_sim": round(top5_plo, 6),
            "max_any_pair_sim": round(float(sub.max()), 6),
            "plo_breadth_ge_050": int((plo_maxes >= BREADTH_THRESHOLD).sum()),
            "tasks_matched_ge_050": int((task_maxes >= 0.50).sum()),
            "pct_tasks_ge_050": round(float((task_maxes >= 0.50).mean()), 4),
            "title_only_max_sim": round(title_max, 6),
        })

    # Assign all ranks deterministically
    for col, rank_col, sec_keys in [
        ("task_best_im", "rank_task_best_im", ("mean_task_best_sim",)),
        ("task_best_im_nohub", "rank_task_best_im_nohub", ("task_best_im",)),
        ("rrf_score", "rank_rrf", ("task_best_im",)),
        ("mean_plo_max_sim", "rank_mean_plo_max", ("plo_breadth_ge_050",)),
        ("mean_task_best_sim", "rank_mean_task_best", ("pct_tasks_ge_050",)),
    ]:
        ordered = sorted(
            soc_rankings,
            key=lambda r: tuple([-r[col]] + [-r[sk] for sk in sec_keys] + [r["onetsoc_code"]]),
        )
        for i, r in enumerate(ordered, 1):
            r[rank_col] = i

    if title_idx is not None:
        by_title = sorted(soc_rankings, key=lambda r: (-r["title_only_max_sim"], -r["task_best_im"], r["onetsoc_code"]))
        for i, r in enumerate(by_title, 1):
            r["rank_title_only"] = i
    else:
        for r in soc_rankings:
            r["rank_title_only"] = ""

    # Sort primary table by task_best_im rank
    soc_rankings.sort(key=lambda r: r["rank_task_best_im"])

    plo_matches = []
    for qi in range(len(queries)):
        q = queries[qi]
        sims = S_task[qi]
        order = np.argsort(-sims)[:8]
        for rank, ti in enumerate(order, 1):
            t = tasks[ti]
            plo_matches.append({
                "query_id": q["query_id"],
                "query_type": q["query_type"],
                "raw_plo": q["raw_plo"],
                "rank": rank,
                "similarity": round(float(sims[ti]), 6),
                "task_id": t["item_id"],
                "onetsoc_code": t["soc"],
                "soc6": t["soc"][:7],
                "occupation_title": titles.get(t["soc"], ""),
                "task_importance": t["importance"],
                "task_text": t["text"],
            })

    best_task_matches = []
    for s in socs:
        idx = soc_task_idx[s]
        sub = S_task[np.ix_(obj_indices, idx)]
        for col_j, ti in enumerate(idx):
            t = tasks[ti]
            col_sims = sub[:, col_j]
            best_qi_pos = int(np.argmax(col_sims))
            best_q = queries[obj_indices[best_qi_pos]]
            best_task_matches.append({
                "onetsoc_code": s,
                "task_id": t["item_id"],
                "task_importance": t["importance"],
                "task_text": t["text"],
                "best_plo_id": best_q["query_id"],
                "best_plo_sim": round(float(col_sims[best_qi_pos]), 6),
                "best_plo_text": best_q["raw_plo"],
            })

    return soc_rankings, plo_matches, best_task_matches


def resolve_controls(soc_rankings: list[dict], lma_bench: dict) -> tuple[list[str], list[dict]]:
    """Item 3.3: Keep default controls unless soc6 appears in statewide LMA SOCs; replace deterministically."""
    statewide_soc6 = {
        s
        for rec in lma_bench["statewide"]
        for s in (rec.get("soc_codes") or [])
    }
    rank_map = {r["onetsoc_code"]: r for r in soc_rankings}
    used = set()
    final_controls = []
    control_log = []

    for ctrl in DEFAULT_CONTROLS:
        if ctrl[:7] not in statewide_soc6:
            final_controls.append(ctrl)
            used.add(ctrl)
            control_log.append({
                "default_control": ctrl,
                "status": "kept",
                "replacement": "",
                "reason": f"{ctrl[:7]} not in statewide LMA SOCs",
            })
        else:
            # Disqualified: choose replacement among SOCs whose soc6 is in no LMA for that TOP,
            # >= 10 eligible Core Tasks, both retrieval ranks (rank_mean_plo_max and rank_mean_task_best
            # / rank_task_best_im) > 600, largest min(rank_plo_max, rank_task_best), ties by onetsoc_code.
            cands = [
                r for r in soc_rankings
                if r["onetsoc_code"] not in used
                and r["onetsoc_code"] not in DEFAULT_CONTROLS
                and r["soc6"] not in statewide_soc6
                and r["n_core_tasks"] >= 10
                and r["rank_mean_plo_max"] > 600
                and r["rank_task_best_im"] > 600
            ]
            if not cands:
                raise RuntimeError(f"No eligible replacement negative control found for {ctrl}")
            cands.sort(
                key=lambda r: (
                    -min(r["rank_mean_plo_max"], r["rank_task_best_im"]),
                    r["onetsoc_code"],
                )
            )
            rep = cands[0]["onetsoc_code"]
            final_controls.append(rep)
            used.add(rep)
            control_log.append({
                "default_control": ctrl,
                "status": "replaced",
                "replacement": rep,
                "reason": (
                    f"{ctrl[:7]} appeared in statewide LMA SOCs; replaced with {rep} "
                    f"(n_tasks={cands[0]['n_core_tasks']}, rk_plo_max={cands[0]['rank_mean_plo_max']}, "
                    f"rk_task_best_im={cands[0]['rank_task_best_im']})"
                ),
            })
    return final_controls, control_log


def load_crosswalk_soc6(top_code: str, crosswalk_path: Path | None = None) -> tuple[list[str], dict[str, dict]]:
    """Read crosswalk_top_soc.csv for top_code. Raises FileNotFoundError if missing."""
    cw_path = crosswalk_path or CROSSWALK_TOP_SOC_CSV
    if not cw_path.is_file():
        raise FileNotFoundError(
            f"Missing crosswalk file {cw_path}. Run `Rscript app/prepare_crosswalk.R` first."
        )
    rows = rd_csv(cw_path)
    cw_by_soc6: dict[str, dict] = {}
    for r in rows:
        if (r.get("top") or "").strip() == top_code:
            s6 = (r.get("soc6") or "").strip()
            if s6:
                cw_by_soc6[s6] = r
    return sorted(cw_by_soc6.keys()), cw_by_soc6


def load_soc2018_to_onet(soc2onet_path: Path | None = None) -> dict[str, list[str]]:
    """Load data/crosswalk/soc2018_to_onet.csv mapping crosswalk_soc -> list of O*NET-SOC 2019 codes."""
    p = soc2onet_path or SOC2018_TO_ONET_CSV
    if not p.is_file():
        raise FileNotFoundError(
            f"Missing {p}. Run `Rscript app/prepare_crosswalk.R` first."
        )
    by_s6: dict[str, list[str]] = collections.defaultdict(list)
    seen: dict[str, set[str]] = collections.defaultdict(set)
    for r in rd_csv(p):
        cs = (r.get("crosswalk_soc") or "").strip()
        o8 = (r.get("onetsoc_code") or "").strip()
        if cs and o8 and o8 not in seen[cs]:
            seen[cs].add(o8)
            by_s6[cs].append(o8)
    return dict(by_s6)


def map_crosswalk_to_onet_panel(
    cw_soc6_list: list[str],
    soc_rankings: list[dict],
    max_per_soc6: int = 6,
    soc2onet_map: dict[str, list[str]] | None = None,
) -> tuple[list[str], list[dict]]:
    """Map each crosswalk soc6 to detailed O*NET-SOC codes using soc2018_to_onet.csv
    (max 6 per soc6, chosen by best task_best_im rank then code order).
    A soc6 with no mapped detailed code that has eligible Core Tasks stays no_onet_tasks."""
    if soc2onet_map is None:
        soc2onet_map = load_soc2018_to_onet()
    rank_by_code = {r["onetsoc_code"]: r for r in soc_rankings}

    selected_codes: list[str] = []
    no_onet_tasks: list[dict] = []
    for s6 in sorted(set(cw_soc6_list)):
        if s6 in PLACEHOLDER_SOCS:
            # Placeholders 55-9999 / 99-9999 are never mapped or judged; handled as no_soc_in_crosswalk
            continue
        mapped_o8 = soc2onet_map.get(s6, [])
        cands = [rank_by_code[o8] for o8 in mapped_o8 if o8 in rank_by_code]
        cands.sort(key=lambda r: (int(r["rank_task_best_im"]), r["onetsoc_code"]))
        if not cands:
            no_onet_tasks.append({
                "onetsoc_code": s6,
                "soc6": s6,
                "occupation_title": "(crosswalk soc6; no mapped O*NET detailed code with eligible Core Tasks)",
                "selection_source": "crosswalk",
                "coverage": "no_onet_tasks",
                "reason": "no_onet_tasks" if mapped_o8 else "unmapped_and_no_onet_tasks",
            })
            continue
        for r in cands[:max_per_soc6]:
            selected_codes.append(r["onetsoc_code"])
    return selected_codes, no_onet_tasks


def select_judged_panel_v2(
    soc_rankings: list[dict],
    top_k_judge: int,
    lma_benchmark: dict,
    controls: list[str],
    include_lma_in_panel: bool = True,
    extra_socs: list[str] | None = None,
    crosswalk_soc6: list[str] | None = None,
    max_cw_per_soc6: int = 6,
    soc2onet_map: dict[str, list[str]] | None = None,
) -> list[dict]:
    """Union of retrieval top-K, crosswalk detailed codes (max 6/soc6 via soc2018_to_onet), LMA SOCs, and controls."""
    tb_top = [r["onetsoc_code"] for r in sorted(soc_rankings, key=lambda r: r["rank_task_best_im"])[:top_k_judge]]
    rrf_top = [r["onetsoc_code"] for r in sorted(soc_rankings, key=lambda r: r["rank_rrf"])[:top_k_judge]]
    plo_top = [r["onetsoc_code"] for r in sorted(soc_rankings, key=lambda r: r["rank_mean_plo_max"])[:top_k_judge]]

    cw_socs: list[str] = []
    if crosswalk_soc6:
        cw_socs, _ = map_crosswalk_to_onet_panel(
            crosswalk_soc6, soc_rankings, max_per_soc6=max_cw_per_soc6, soc2onet_map=soc2onet_map
        )

    lma_socs: list[str] = []
    if include_lma_in_panel:
        cv26 = {s for rec in lma_benchmark["cvml_2026"] for s in (rec.get("soc_codes") or [])}
        lma_socs = sorted({r["onetsoc_code"] for r in soc_rankings if r["soc6"] in cv26})
    extra = sorted({
        r["onetsoc_code"]
        for r in soc_rankings
        if r["soc6"] in (extra_socs or []) or r["onetsoc_code"] in (extra_socs or [])
    }) if include_lma_in_panel else []

    panel_codes = []
    seen = set()
    for code in tb_top + rrf_top + cw_socs + lma_socs + extra + controls:
        if code not in seen:
            seen.add(code)
            panel_codes.append(code)

    rank_map = {r["onetsoc_code"]: r for r in soc_rankings}
    panel = []
    for code in panel_codes:
        r = rank_map[code]
        sources = []
        reasons = []
        if code in controls:
            sources.append("control")
            reasons.append("negative_control")
        if code in tb_top:
            sources.append("retrieval_task_best_im")
            reasons.append(f"task_best_im_top{top_k_judge}(#{r['rank_task_best_im']})")
        if code in rrf_top:
            sources.append("retrieval_rrf")
            reasons.append(f"rrf_top{top_k_judge}(#{r['rank_rrf']})")
        if code in plo_top:
            sources.append("retrieval_plo_max")
            reasons.append(f"plo_max_top{top_k_judge}(#{r['rank_mean_plo_max']})")
        if code in cw_socs and code not in tb_top and code not in rrf_top:
            sources.append("crosswalk")
            reasons.append(f"crosswalk(#{r['rank_task_best_im']})")
        if (code in lma_socs or code in extra) and code not in tb_top and code not in rrf_top and code not in cw_socs:
            sources.append("lma_only")
            reasons.append(f"lma_only(#{r['rank_task_best_im']})")

        # Primary provenance label in {retrieval_plo_max, retrieval_task_best_im, retrieval_rrf, crosswalk, lma_only, control}
        if "control" in sources:
            primary_src = "control"
        elif "retrieval_task_best_im" in sources:
            primary_src = "retrieval_task_best_im"
        elif "retrieval_rrf" in sources:
            primary_src = "retrieval_rrf"
        elif "retrieval_plo_max" in sources:
            primary_src = "retrieval_plo_max"
        elif "crosswalk" in sources:
            primary_src = "crosswalk"
        else:
            primary_src = "lma_only"

        panel.append({
            **r,
            "selection_source": primary_src,
            "selection_sources_all": ";".join(sources),
            "selection_reason": "; ".join(reasons),
            "is_negative_control": "Y" if code in controls else "N",
        })
    return panel


def build_blind_program_header(program_id: str, plos_for_aoc: list[dict]) -> str:
    """Item 3.1: Build program header without TOP code or TOP title."""
    first = plos_for_aoc[0]
    L = [
        f"PROGRAM {program_id} -- {first['program_title']} "
        f"({first['award']}, major {first['major_code']}, COCI {first['coci_control_number']})",
        "  Learning objectives (the only evidence available):",
    ]
    for r in sorted(plos_for_aoc, key=lambda x: int(x["objective_number"])):
        L.append(f"    {r['objective_id']} (objective {r['objective_number']}): {r['text']}")
    L.append("")
    return "\n".join(L)


def build_blind_messages(program_id: str, soc: str, title: str, desc: str, task_rows: list[dict], plos_for_aoc: list[dict]) -> list[dict]:
    """Item 3.1: Same AOC_RUBRIC text, but blind program header + rendered program_id in schema."""
    aoc = load_module("aoc63", SCRIPTS / "65_round63_evaluate.py")
    schema_rendered = aoc.SCHEMA.replace('"<EH|PCA>"', f'"{program_id}"')
    L = [
        build_blind_program_header(program_id, plos_for_aoc),
        f"OCCUPATION  {soc} -- {title}",
        "  OFFICIAL OCCUPATION DESCRIPTION (context only; NEVER evidence):",
        f"    {desc}",
        "",
        "CONDITION Round 6.3 -- action-object-context two-stage rubric | evidence: program learning objectives only",
        "",
    ]
    for t in task_rows:
        L.append(f'  task {t["task_id"]}  [importance {t["importance"]:.2f}]')
        L.append(f'      "{t["task_text"]}"')
    L += ["", aoc.AOC_RUBRIC, schema_rendered]
    sys_msg = (
        "You are an expert reviewer of community-college career-technical curriculum "
        "against O*NET occupational tasks. You use only the evidence presented and "
        "never fabricate course records, occupational items, learning outcomes, or quotations."
    )
    return [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n".join(x for x in L if x)},
    ]


def build_plos_for_aoc_blind(top_data: dict) -> tuple[str, list[dict]]:
    # Note: program_id must NOT encode the TOP code digits (Item 3.1 hold-out test).
    pid = "POOLED_PROGRAM"
    n_col = len({p["college"] for p in top_data["programs"]})
    n_prog = len(top_data["programs"])
    plos_for_aoc = []
    for u in top_data["unique_plos"]:
        # Also use blind objective_id "PLO_001" etc. inside the prompt packet if needed?
        # Keep unique_plos mapping consistent: use blind PLO_NNN inside prompt, or map back?
        # Wait: let's map PLO_001..PLO_N back to TOP_<slug>_PLO_NNN if needed, or just use PLO_001 as objective_id!
        plos_for_aoc.append({
            "program_id": pid,
            "program_title": f"Pooled program learning outcomes ({n_prog} programs, {n_col} colleges)",
            "award": "Pooled Active COCI Programs",
            "major_code": "withheld",
            "coci_control_number": f"{n_prog}_programs",
            "objective_id": f"PLO_{u['objective_number']:03d}",
            "canonical_objective_id": u["objective_id"],
            "objective_number": str(u["objective_number"]),
            "text": u["text"],
        })
    return pid, plos_for_aoc


def assert_no_top_leak_in_messages(msgs: list[dict], top_code: str, top_title: str, raw_plo_texts: list[str] | None = None) -> None:
    """Assert TOP code and TOP title are absent from the judge prompt header/schema/packet."""
    txt = "\n".join(m["content"] for m in msgs)
    # Check full prompt for TOP code (never appears even in IDs now that pid=POOLED_PROGRAM and PLO_NNN)
    if top_code in txt or top_code.replace(".", "_") in txt:
        raise AssertionError(f"TOP code {top_code!r} leaked into judge prompt!")
    # Check the program header line and schema section for TOP title; and check body excluding verbatim PLO text
    header_line = txt.splitlines()[0] if txt else ""
    if top_title and top_title.lower() in header_line.lower():
        raise AssertionError(f"TOP title {top_title!r} leaked into program header!")
    # Check all lines that are NOT verbatim PLO lines (lines starting with '    PLO_')
    non_plo_lines = "\n".join(ln for ln in txt.splitlines() if not re.match(r"^\s*PLO_\d+\s+\(objective\s+\d+\):", ln))
    if top_title and top_title.lower() in non_plo_lines.lower():
        raise AssertionError(f"TOP title {top_title!r} leaked into non-PLO prompt text!")


def build_retry_salts(outdir: Path) -> dict[str, str]:
    """Check prior validation_failures.json and pipeline_status.json to determine retry salt suffix
    '|retry<N>' (N increments per rerun) for SOCs that previously failed."""
    retry_counts: dict[str, int] = collections.defaultdict(int)
    st_path = outdir / "pipeline_status.json"
    if st_path.is_file():
        try:
            st = json.loads(st_path.read_text(encoding="utf-8"))
            for k, v in (st.get("retry_counts_by_soc") or {}).items():
                retry_counts[k] = max(retry_counts[k], int(v))
            for f in (st.get("failed_socs") or []):
                s = f.get("soc")
                if s and retry_counts[s] == 0:
                    retry_counts[s] = 1
        except Exception:
            pass
    vf_path = outdir / "validation_failures.json"
    prev_failed = set()
    if vf_path.is_file():
        try:
            for f in json.loads(vf_path.read_text(encoding="utf-8")):
                s = f.get("soc")
                if s:
                    prev_failed.add(s)
        except Exception:
            pass
    if st_path.is_file():
        try:
            st = json.loads(st_path.read_text(encoding="utf-8"))
            for f in (st.get("failed_socs") or []):
                if f.get("soc"):
                    prev_failed.add(f["soc"])
        except Exception:
            pass

    salts: dict[str, str] = {}
    for s in sorted(prev_failed):
        n = retry_counts[s] + 1 if retry_counts[s] > 0 else 1
        salts[s] = f"|retry{n}"
    return salts


def run_judging_v2(
    top_data: dict,
    panel: list[dict],
    tasks: list[dict],
    controls: list[str],
    outdir: Path,
    budget: orc.Budget,
    execute: bool,
    workers: int = 4,
    hub_lookup: dict[tuple[str, str], str] | None = None,
    retry_salts_by_soc: dict[str, str] | None = None,
):
    aoc = load_module("aoc63", SCRIPTS / "65_round63_evaluate.py")
    top_code = top_data["top_code"]
    top_title = top_data["top_title"]
    pid, plos_for_aoc = build_plos_for_aoc_blind(top_data)

    conn = sqlite3.connect(ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    descs = dict(conn.execute("SELECT onetsoc_code, description FROM occupation_data"))
    conn.close()

    tasks_by_soc = collections.defaultdict(list)
    for t in tasks:
        tasks_by_soc[t["soc"]].append({
            "task_id": t["item_id"],
            "task_text": t["text"],
            "importance": t["importance"],
        })
    for s in tasks_by_soc:
        tasks_by_soc[s].sort(key=lambda x: (-x["importance"], x["task_id"]))

    total_prompt_tok = 0
    total_tasks = 0
    for idx, p in enumerate(panel, 1):
        soc = p["onetsoc_code"]
        msgs = build_blind_messages(pid, soc, titles[soc], descs[soc], tasks_by_soc[soc], plos_for_aoc)
        assert_no_top_leak_in_messages(msgs, top_code, top_title)
        if idx == 1:
            outdir.mkdir(parents=True, exist_ok=True)
            (outdir / "sample_prompt.txt").write_text("\n\n".join(m["content"] for m in msgs), encoding="utf-8")
        tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
        n_t = len(tasks_by_soc[soc])
        total_prompt_tok += tok
        total_tasks += n_t
        if not execute:
            print(f"  [dry-run] {soc} ({n_t:2d} tasks, {p['selection_source']}): ~{tok:,} tok | {titles[soc]}")

    est_in = total_prompt_tok / 1e6 * orc.price_for(JUDGE_MODEL, "input")
    est_out = (total_tasks * 220 + len(panel) * 300) / 1e6 * orc.price_for(JUDGE_MODEL, "output")
    print(f"Judge plan (v2): {len(panel)} SOCs, {total_tasks} Core Tasks, ~{total_prompt_tok:,} prompt tokens, est ${est_in + est_out:.4f}")
    if not execute:
        return None, None

    orc.RUN_LABEL = f"top_{top_code.replace('.', '_')}_v2"
    cache_dir = str(ROOT / "cache" / "llm_responses_top_exp_v2")
    j_path = outdir / "structured_alignment_judgments.csv"
    s_path = outdir / "structured_alignment_scores.csv"
    J = rd_csv(j_path) if j_path.is_file() else []
    SC = rd_csv(s_path) if s_path.is_file() else []
    done = {r["onetsoc_code"] for r in SC}

    cfg_stub = {
        "run_id": f"run_top_{top_code.replace('.', '_')}_v2",
        "judge": JUDGE_MODEL,
        "prompt_version": PROMPT_VERSION,
        "programs": {pid: {"program_key": f"top_{top_code.replace('.', '_')}"}},
        "socs": {"distant_negative_controls": controls},
    }

    failures = []
    todo_panel = [(idx, p) for idx, p in enumerate(panel, 1) if p["onetsoc_code"] not in done]
    print(f"  {len(done)} SOCs already judged; {len(todo_panel)} remaining (running up to {workers} concurrent)")

    def judge_one(item):
        idx, p = item
        soc = p["onetsoc_code"]
        tr = tasks_by_soc[soc]
        msgs = build_blind_messages(pid, soc, titles[soc], descs[soc], tr, plos_for_aoc)

        def validator(parsed, soc=soc, tr=tr):
            return aoc.validate(parsed, pid, soc, tr, plos_for_aoc)

        cur_msgs = list(msgs)
        parsed = None
        res = None
        last_attempt = 0
        retry_suffix = (retry_salts_by_soc or {}).get(soc, "")
        for attempt in range(3):
            last_attempt = attempt
            res = orc.chat(
                JUDGE_MODEL,
                cur_msgs,
                budget,
                temperature=0.0,
                max_tokens=24000,
                response_format="json_object",
                cache_dir=cache_dir,
                cache_salt=f"top_{top_code}_v2|{soc}|a{attempt}{retry_suffix}",
                record_extra={"top_code": top_code, "soc": soc, "attempt": attempt, "v": 2, "retry_suffix": retry_suffix},
            )
            try:
                cand = aoc.parse_json(res["content"])
                errs = validator(cand)
            except Exception as exc:
                cand = None
                errs = [f"parse_error: {exc}"]
            if not errs:
                parsed = cand
                break
            if attempt < 2:
                err_txt = "; ".join(errs[:12])
                cur_msgs = cur_msgs + [
                    {"role": "assistant", "content": res["content"] or "{}"},
                    {"role": "user", "content": (
                        f"Your JSON failed validation ({len(errs)} error(s)): {err_txt}. "
                        "Return the COMPLETE corrected JSON object for ALL tasks, using only exact "
                        "verbatim substrings from the cited objective_id for positive items, exact "
                        "task_id values, and matching program_id/soc."
                    )},
                ]
            else:
                return idx, p, tr, res, None, errs, last_attempt
        return idx, p, tr, res, parsed, [], last_attempt

    plo_id_map = {p["objective_id"]: p["canonical_objective_id"] for p in plos_for_aoc}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for idx, p, tr, res, parsed, errs, used_attempt in ex.map(judge_one, todo_panel):
            soc = p["onetsoc_code"]
            if not parsed:
                failures.append({"soc": soc, "errors": errs, "attempt": used_attempt, "response_id": res.get("response_id") if res else ""})
                print(f"  [{idx}/{len(panel)}] {soc} FAILED: {errs[:3]}")
                continue
            u = res.get("usage") or {}
            meta = {"condition": "TOP_pooled_PLOs_AOC_v2", "mode": "main", "draw": 1, "temperature": 0.0, "response_id": res.get("response_id", "")}
            by_id = {str(it["item_id"]): it for it in parsed["items"]}
            rows = []
            for t in tr:
                it = by_id[t["task_id"]]
                row = aoc.build_row(pid, soc, titles[soc], t, it, cfg_stub, meta)
                # Map blind PLO_NNN back to canonical TOP_<slug>_PLO_NNN for downstream provenance joins
                mapped_pids = [plo_id_map.get(x, x) for x in (row.get("supporting_plo_ids") or "").split("|") if x]
                row["supporting_plo_ids"] = "|".join(mapped_pids)
                # Preserve v1_saved alongside V1V2
                row["validated_classification_v1_saved"] = row["validated_classification"]
                row["credit_v1_saved"] = row["credit"]
                row["validation_status_v1_saved"] = row["validation_status"]

                val2, cred2, st2 = v2.apply_validation_v2(
                    row["proposed_classification"], it["stage1"], it["stage2"], "V1V2"
                )
                row["validated_classification"] = val2
                row["credit"] = cred2
                row["validation_status"] = st2
                row["downgraded_by_validator"] = "Y" if val2 != row["proposed_classification"] else "N"
                row["attempt"] = used_attempt
                row["retried"] = "Y" if used_attempt > 0 else "N"
                row["hub_task"] = (hub_lookup or {}).get((soc, t["task_id"]), "N")
                rows.append(row)

            lab = collections.Counter(r["validated_classification"] for r in rows)
            down = sum(1 for r in rows if r["downgraded_by_validator"] == "Y")
            SC.append({
                "run_id": cfg_stub["run_id"],
                "top_code": top_code,
                "onetsoc_code": soc,
                "occupation_title": titles[soc],
                "is_negative_control": "Y" if soc in controls else "N",
                "selection_source": p["selection_source"],
                "selection_reason": p["selection_reason"],
                "n_tasks": len(tr),
                "n_items_judged": len(parsed["items"]),
                "n_validated_positive": lab["direct"] + lab["partial"],
                "n_proposed_positive": sum(1 for r in rows if r["proposed_classification"] in POSITIVE),
                "n_downgraded_by_validator": down,
                "n_direct": lab["direct"],
                "n_partial": lab["partial"],
                "n_supporting_knowledge": lab["supporting_knowledge"],
                "n_topical_similarity": lab["topical_similarity"],
                "n_none": lab["none"],
                "n_uncertain": lab["uncertain"],
                "attempt": used_attempt,
                "retried": "Y" if used_attempt > 0 else "N",
                "model": JUDGE_MODEL,
                "prompt_version": PROMPT_VERSION,
                "response_id": res.get("response_id", ""),
                "prompt_tokens": u.get("prompt_tokens", ""),
                "completion_tokens": u.get("completion_tokens", ""),
                "cost_usd": res.get("cost_usd", ""),
                "cache_hit": res.get("cache_hit", False),
                "notes": parsed.get("notes", ""),
            })
            J.extend(rows)
            wr_csv(j_path, J)
            wr_csv(s_path, SC)
            print(f"  [{idx}/{len(panel)}] {soc} {titles[soc][:38]:38} | pos={lab['direct']+lab['partial']:2d}/{len(tr):2d} | ${float(res.get('cost_usd') or 0):.5f}")

    if failures:
        (outdir / "validation_failures.json").write_text(json.dumps(failures, indent=2), encoding="utf-8")
    else:
        vf = outdir / "validation_failures.json"
        if vf.is_file():
            vf.unlink()
    return J, SC, failures


def build_coverage_and_suggestions(
    top_data: dict,
    soc_rankings: list[dict],
    panel: list[dict],
    judgments: list[dict],
    hub_rows: list[dict],
    lma_bench: dict,
    outdir: Path,
    min_positive_gate: int = 2,
    lma_min_pos: int = 2,
    lma_min_cov: float = 0.10,
    lma_min_unique_plos: int = 20,
    lma_max_knowledge_frac: float = 0.50,
    reliability_by_soc: dict[str, dict] | None = None,
    crosswalk_soc6: list[str] | None = None,
    no_onet_tasks: list[dict] | None = None,
    validation_failures: list[dict] | None = None,
) -> dict:
    """Items 3.4, 3.7, 3.8, 3.9, 3.10 deterministic tables + judged_soc_summary.csv."""
    hub_map = {(h["soc"], h["task_id"]): (h["hub_task"] == "Y") for h in hub_rows}
    plo_meta = {u["objective_id"]: u for u in top_data["unique_plos"]}
    pid_to_programs = collections.defaultdict(set)
    for prov in top_data["plo_provenance"]:
        pid_to_programs[prov["objective_id"]].add(prov["program_key"])

    cvml_2026_soc6 = sorted({s for r in lma_bench["cvml_2026"] for s in (r.get("soc_codes") or [])})
    by_soc = collections.defaultdict(list)
    for j in judgments:
        by_soc[j["onetsoc_code"]].append(j)
    fail_err_by_soc = {
        f["soc"]: "; ".join(f.get("errors") or [])[:300]
        for f in (validation_failures or [])
        if f.get("soc")
    }

    evaluated_cov = []
    not_evaluable_rows = list(no_onet_tasks or [])
    matched_evidence = []

    # First pass to collect control sk_share values
    ctrl_sk_shares = []
    for p in panel:
        soc = p["onetsoc_code"]
        rows = by_soc[soc]
        if not rows:
            continue
        if p["is_negative_control"] == "Y":
            n_sk = sum(1 for r in rows if r["validated_classification"] == "supporting_knowledge")
            ctrl_sk_shares.append(n_sk / len(rows))
    ctrl_sk_mean = float(np.mean(ctrl_sk_shares)) if ctrl_sk_shares else 0.0

    for p in panel:
        soc = p["onetsoc_code"]
        rows = by_soc[soc]
        if not rows:
            is_failed = soc in fail_err_by_soc
            not_evaluable_rows.append({
                "onetsoc_code": soc,
                "soc6": soc[:7],
                "occupation_title": p["title"],
                "selection_source": p["selection_source"],
                "coverage": "failed" if is_failed else "not_evaluable",
                "reason": f"validation_failed: {fail_err_by_soc[soc]}" if is_failed else "no_judgment_rows",
            })
            continue

        imps = [float(r["task_importance"]) for r in rows]
        creds = [float(r["credit"]) for r in rows]
        creds_v1s = [float(r.get("credit_v1_saved", r["credit"])) for r in rows]
        den = sum(imps)
        w_cov = sum(im * c for im, c in zip(imps, creds)) / den if den > 0 else 0.0
        w_cov_v1s = sum(im * c for im, c in zip(imps, creds_v1s)) / den if den > 0 else 0.0
        u_cov = sum(creds) / len(rows)

        nonhub_pairs = [
            (im, c)
            for r, im, c in zip(rows, imps, creds)
            if not hub_map.get((soc, r["task_id"]), False)
        ]
        nh_den = sum(im for im, _ in nonhub_pairs)
        w_cov_nohub = (sum(im * c for im, c in nonhub_pairs) / nh_den) if nh_den > 0 else "not_evaluable"

        pos_rows = [r for r in rows if r["validated_classification"] in POSITIVE]
        n_dir = sum(1 for r in rows if r["validated_classification"] == "direct")
        n_par = sum(1 for r in rows if r["validated_classification"] == "partial")
        n_pos = len(pos_rows)
        n_sk = sum(1 for r in rows if r["validated_classification"] == "supporting_knowledge")
        sk_share = n_sk / len(rows)

        plo_credit_share: dict[str, float] = collections.defaultdict(float)
        citing_programs = set()
        citing_colleges = set()
        n_pos_shared_only = 0
        n_pos_hub_only = 0
        total_pos_credit = 0.0

        for r in pos_rows:
            c = float(r["credit"])
            total_pos_credit += c
            pids = [x for x in (r.get("supporting_plo_ids") or "").split("|") if x]
            if pids:
                share = c / len(pids)
                for pid in pids:
                    plo_credit_share[pid] += share
                    citing_programs.update(pid_to_programs.get(pid, set()))
                    if pid in plo_meta:
                        for col in plo_meta[pid]["colleges"].split("; "):
                            if col:
                                citing_colleges.add(col)
                if all(plo_meta.get(pid, {}).get("shared_text_plo") == "Y" for pid in pids):
                    n_pos_shared_only += 1
            if hub_map.get((soc, r["task_id"]), False):
                n_pos_hub_only += 1
            matched_evidence.append({
                "onetsoc_code": soc,
                "soc6": soc[:7],
                "occupation_title": p["title"],
                "in_cvml_2026_lma": "Y" if soc[:7] in cvml_2026_soc6 else "N",
                "task_id": r["task_id"],
                "task_importance": r["task_importance"],
                "task_text": r["task_text"],
                "hub_task": "Y" if hub_map.get((soc, r["task_id"]), False) else "N",
                "validated_classification": r["validated_classification"],
                "credit": r["credit"],
                "supporting_plo_ids": r["supporting_plo_ids"],
                "supporting_colleges": "; ".join(sorted({
                    col
                    for pid in pids
                    if pid in plo_meta
                    for col in plo_meta[pid]["colleges"].split("; ")
                    if col
                })),
                "evidence_quote": r["evidence_quote"],
                "explanation": r["explanation"],
            })

        max_plo_share = (max(plo_credit_share.values()) / total_pos_credit) if total_pos_credit > 0 else 0.0
        cov_row = {
            "onetsoc_code": soc,
            "soc6": soc[:7],
            "occupation_title": p["title"],
            "is_negative_control": p["is_negative_control"],
            "selection_source": p["selection_source"],
            "in_cvml_2026_lma": "Y" if soc[:7] in cvml_2026_soc6 else "N",
            "rank_task_best_im": p["rank_task_best_im"],
            "rank_rrf": p["rank_rrf"],
            "rank_mean_plo_max": p["rank_mean_plo_max"],
            "n_tasks": len(rows),
            "n_direct": n_dir,
            "n_partial": n_par,
            "n_positive": n_pos,
            "n_supporting_knowledge": n_sk,
            "weighted_task_coverage_V1V2": round(w_cov, 6),
            "weighted_task_coverage_v1_saved": round(w_cov_v1s, 6),
            "unweighted_task_coverage_V1V2": round(u_cov, 6),
            "coverage_excl_hub_tasks": round(w_cov_nohub, 6) if isinstance(w_cov_nohub, float) else w_cov_nohub,
            "n_distinct_programs_supporting": len(citing_programs),
            "n_distinct_colleges_supporting": len(citing_colleges),
            "max_single_plo_credit_share": round(max_plo_share, 4),
            "n_positive_from_shared_text_only": n_pos_shared_only,
            "n_positive_hub_only": n_pos_hub_only,
            "sk_share": round(sk_share, 4),
            "sk_share_minus_control_mean": round(sk_share - ctrl_sk_mean, 4),
            "rank_suppressed": "Y" if n_pos < min_positive_gate else "N",
        }
        evaluated_cov.append(cov_row)

    evaluated_cov.sort(key=lambda r: (-r["weighted_task_coverage_V1V2"], -r["n_positive"], r["rank_task_best_im"]))
    wr_csv(outdir / "soc_task_coverage_results.csv", evaluated_cov)
    wr_csv(outdir / "not_evaluated_socs.csv", not_evaluable_rows)
    wr_csv(outdir / "matched_evidence.csv", matched_evidence)

    # Item 3.9: 6-digit SOC LMA audit table
    n_unique_plos = len(top_data["unique_plos"])
    n_kv_plos = sum(1 for u in top_data["unique_plos"] if v2.KNOWLEDGE_VERB_RE.match(u["text"] or ""))
    kv_frac = (n_kv_plos / n_unique_plos) if n_unique_plos > 0 else 0.0
    pool_not_evaluable = (n_unique_plos < lma_min_unique_plos) or (kv_frac > lma_max_knowledge_frac)

    lma_6_rows = []
    for s6 in cvml_2026_soc6:
        detailed_cov = [r for r in evaluated_cov if r["soc6"] == s6]
        detailed_all = [r for r in soc_rankings if r["soc6"] == s6]
        onet_detail_only = "Y" if any(not r["onetsoc_code"].endswith(".00") for r in detailed_all) else "N"
        if detailed_cov:
            best_r = max(detailed_cov, key=lambda r: (r["weighted_task_coverage_V1V2"], r["n_positive"]))
            max_cov = best_r["weighted_task_coverage_V1V2"]
            best_code = best_r["onetsoc_code"]
            best_pos = best_r["n_positive"]
        else:
            max_cov = None
            best_code = ""
            best_pos = 0

        if pool_not_evaluable:
            audit_state = "not_evaluable"
        elif any(r["n_positive"] >= lma_min_pos and r["weighted_task_coverage_V1V2"] >= lma_min_cov for r in detailed_cov):
            audit_state = "supported"
        else:
            audit_state = "unsupported"

        lma_6_rows.append({
            "soc6": s6,
            "best_onetsoc_code": best_code,
            "n_detailed_onet_codes": len(detailed_all),
            "onet_detail_only": onet_detail_only,
            "max_weighted_coverage_V1V2": max_cov if max_cov is not None else "not_evaluable",
            "best_n_positive": best_pos,
            "audit_state": audit_state,
            "pool_unique_plos": n_unique_plos,
            "pool_knowledge_verb_frac": round(kv_frac, 4),
        })
    wr_csv(outdir / "lma_soc6_audit.csv", lma_6_rows)

    # Item 3.10: judged_soc_summary.csv, suggested_socs.csv & suggested_socs_retrieval_only.csv
    ev_by_soc = collections.defaultdict(list)
    for e in matched_evidence:
        ev_by_soc[e["onetsoc_code"]].append(e)

    judged_summary = []
    suggested = []
    for r in evaluated_cov:
        if r["is_negative_control"] == "Y":
            continue
        soc = r["onetsoc_code"]
        top3 = sorted(
            ev_by_soc[soc],
            key=lambda x: (-float(x["credit"]), -float(x["task_importance"]), x["task_id"]),
        )[:3]
        top3_str = " || ".join(
            f"{e['task_id']}: {e['task_text']} [{e['validated_classification']}] "
            f"quote=\"{e['evidence_quote']}\" colleges=({e['supporting_colleges']})"
            for e in top3
        )
        rel_info = (reliability_by_soc or {}).get(soc, {})
        base_row = {
            "onetsoc_code": soc,
            "soc6": r["soc6"],
            "title": r["occupation_title"],
            "weighted_coverage_V1V2": r["weighted_task_coverage_V1V2"],
            "n_positive": r["n_positive"],
            "n_direct": r["n_direct"],
            "n_distinct_programs_supporting": r["n_distinct_programs_supporting"],
            "max_single_plo_credit_share": r["max_single_plo_credit_share"],
            "n_positive_hub_only": r["n_positive_hub_only"],
            "sk_share": r["sk_share"],
            "rank_task_best_im": r["rank_task_best_im"],
            "rank_rrf": r["rank_rrf"],
            "rank_mean_plo_max": r["rank_mean_plo_max"],
            "selection_source": r["selection_source"],
            "rank_suppressed": r["rank_suppressed"],
            "stable_positives": rel_info.get("stable_positives", ""),
            "source_run": "v2_title_blind",
            "top_3_evidence": top3_str,
        }
        judged_summary.append({
            **base_row,
            "in_cvml_2026_lma": r["in_cvml_2026_lma"],
        })
        if r["soc6"] in cvml_2026_soc6:
            continue
        if r["n_positive"] < 1:
            continue
        suggested.append(base_row)

    judged_summary.sort(key=lambda r: (-r["weighted_coverage_V1V2"], -r["n_positive"], r["onetsoc_code"]))
    summary_fields = [
        "onetsoc_code", "soc6", "title", "weighted_coverage_V1V2", "n_positive", "n_direct",
        "n_distinct_programs_supporting", "max_single_plo_credit_share", "n_positive_hub_only",
        "sk_share", "rank_task_best_im", "rank_rrf", "rank_mean_plo_max",
        "selection_source", "rank_suppressed", "stable_positives", "source_run", "top_3_evidence",
        "in_cvml_2026_lma",
    ]
    wr_csv(outdir / "judged_soc_summary.csv", judged_summary, fields=summary_fields)

    suggested.sort(key=lambda r: (-r["weighted_coverage_V1V2"], -r["n_positive"], r["onetsoc_code"]))
    sug_fields = [
        "onetsoc_code", "soc6", "title", "weighted_coverage_V1V2", "n_positive", "n_direct",
        "n_distinct_programs_supporting", "max_single_plo_credit_share", "n_positive_hub_only",
        "sk_share", "rank_task_best_im", "rank_rrf", "rank_mean_plo_max",
        "selection_source", "rank_suppressed", "stable_positives", "source_run", "top_3_evidence",
    ]
    wr_csv(outdir / "suggested_socs.csv", suggested, fields=sug_fields)

    judged_set = {p["onetsoc_code"] for p in panel}
    ret_only = []
    for r in soc_rankings:
        if r["onetsoc_code"] in judged_set:
            continue
        if r["rank_task_best_im"] <= 25 or r["rank_rrf"] <= 25:
            ret_only.append({
                "onetsoc_code": r["onetsoc_code"],
                "soc6": r["soc6"],
                "title": r["title"],
                "status": "unjudged",
                "source_run": "v2_title_blind",
                "rank_task_best_im": r["rank_task_best_im"],
                "rank_rrf": r["rank_rrf"],
                "rank_mean_plo_max": r["rank_mean_plo_max"],
                "task_best_im": r["task_best_im"],
                "task_best_im_nohub": r["task_best_im_nohub"],
                "rrf_score": r["rrf_score"],
            })
    ret_only.sort(key=lambda r: min(r["rank_task_best_im"], r["rank_rrf"]))
    wr_csv(outdir / "suggested_socs_retrieval_only.csv", ret_only)

    return {
        "evaluated_cov": evaluated_cov,
        "not_evaluable": not_evaluable_rows,
        "lma_soc6_audit": lma_6_rows,
        "judged_soc_summary": judged_summary,
        "suggested": suggested,
        "retrieval_only_unjudged": ret_only,
    }


def run_reliability_draw2(
    slugs: list[str],
    execute: bool,
    workers: int,
    budget: orc.Budget,
) -> dict:
    """Item 5: Execute reliability draw 2 against saved Item 1..4 TOP panels with byte-identical 86 packets."""
    m86 = load_module("m86_orig", SCRIPTS / "86_top_soc_experiment.py")
    aoc = load_module("aoc63", SCRIPTS / "65_round63_evaluate.py")
    tasks = load_eligible_tasks()

    conn = sqlite3.connect(ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    descs = dict(conn.execute("SELECT onetsoc_code, description FROM occupation_data"))
    conn.close()

    tasks_by_soc = collections.defaultdict(list)
    for t in tasks:
        tasks_by_soc[t["soc"]].append({
            "task_id": t["item_id"],
            "task_text": t["text"],
            "importance": t["importance"],
        })
    for s in tasks_by_soc:
        tasks_by_soc[s].sort(key=lambda x: (-x["importance"], x["task_id"]))

    orig_cache_dir = ROOT / "cache" / "llm_responses_top_exp"
    draw2_cache_dir = str(ROOT / "cache" / "llm_responses_top_exp_draw2")

    # Pre-flight across all requested slugs before making ANY API call
    preflight_plans = {}
    total_est_cost = 0.0
    for slug in slugs:
        top_code = slug.replace("_", ".")
        in_dir = ROOT / "outputs" / f"run_top_{slug}"
        panel = rd_csv(in_dir / "judged_soc_panel.csv")
        draw1_df = pd.read_csv(in_dir / "structured_alignment_judgments.csv", dtype=str, keep_default_na=False)
        draw1_rows = draw1_df.to_dict(orient="records")

        td = m86.extract_top_programs_and_plos(top_code)
        pid = f"TOP_{slug}"
        n_col = len({p["college"] for p in td["programs"]})
        n_prg = len(td["programs"])
        plos_for_aoc = [{
            "program_id": pid,
            "program_title": f"TOP {top_code} — {td['top_title']} (pooled across {n_col} colleges, {n_prg} programs)",
            "award": "Pooled Active COCI Programs",
            "major_code": top_code,
            "coci_control_number": f"{n_prg}_programs",
            "objective_id": u["objective_id"],
            "objective_number": str(u["objective_number"]),
            "text": u["text"],
        } for u in td["unique_plos"]]

        soc_plans = []
        for p in panel:
            soc = p["onetsoc_code"]
            msgs = aoc.build_messages(pid, soc, titles[soc], descs[soc], tasks_by_soc[soc], plos_for_aoc)
            payload0 = {
                "model": JUDGE_MODEL,
                "messages": msgs,
                "temperature": 0.0,
                "max_tokens": 24000,
                "response_format": {"type": "json_object"},
            }
            ck0 = hashlib.sha256((json.dumps(payload0, sort_keys=True) + "\x00" + f"top_{top_code}|{soc}|a0").encode("utf-8")).hexdigest()
            if not (orig_cache_dir / f"{ck0}.json").is_file():
                raise RuntimeError(f"PRE-FLIGHT ABORT: missing draw-1 first-attempt cache file for {top_code} {soc}: {ck0}.json")
            # Check if draw-1 used a1/a2
            d1_attempt = 0
            for att in (1, 2):
                cka = hashlib.sha256((json.dumps(payload0, sort_keys=True) + "\x00" + f"top_{top_code}|{soc}|a{att}").encode("utf-8")).hexdigest()
                if (orig_cache_dir / f"{cka}.json").is_file():
                    d1_attempt = att
            tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
            est_in = tok / 1e6 * orc.price_for(JUDGE_MODEL, "input")
            est_out = (len(tasks_by_soc[soc]) * 220 + 300) / 1e6 * orc.price_for(JUDGE_MODEL, "output")
            total_est_cost += est_in + est_out
            soc_plans.append({
                "soc": soc,
                "title": titles[soc],
                "msgs": msgs,
                "tasks": tasks_by_soc[soc],
                "d1_a0_key": ck0,
                "d1_retry_attempt": d1_attempt,
            })
        preflight_plans[slug] = {
            "top_code": top_code,
            "pid": pid,
            "plos_for_aoc": plos_for_aoc,
            "draw1_rows": draw1_rows,
            "soc_plans": soc_plans,
        }
        print(f"[reliability pre-flight OK] {slug}: {len(soc_plans)} SOCs verified in cache/llm_responses_top_exp/")

    print(f"[reliability] Total estimated Draw-2 cost across {slugs}: ~${total_est_cost:.4f}")
    if not execute:
        return {"preflight": "ok", "estimated_cost_usd": round(total_est_cost, 4)}

    all_summaries = {}
    for slug, plan in preflight_plans.items():
        top_code = plan["top_code"]
        pid = plan["pid"]
        plos_for_aoc = plan["plos_for_aoc"]
        outdir = ROOT / "outputs" / f"run_top_{slug}_v2"
        outdir.mkdir(parents=True, exist_ok=True)
        orc.RUN_LABEL = f"top_{slug}_rel_draw2"

        cfg_stub = {
            "run_id": f"run_top_{slug}_v2",
            "judge": JUDGE_MODEL,
            "prompt_version": "pca_aoc_v1.0_top_pool",
            "programs": {pid: {"program_key": f"top_{slug}"}},
            "socs": {"distant_negative_controls": DEFAULT_CONTROLS},
        }

        draw2_rows = []
        failures = []

        def run_one(sp):
            soc = sp["soc"]
            tr = sp["tasks"]
            cur_msgs = list(sp["msgs"])
            parsed = None
            res = None
            used_att = 0
            for attempt in range(3):
                used_att = attempt
                salt = f"draw2|top_{top_code}|{soc}" if attempt == 0 else f"draw2|top_{top_code}|{soc}|a{attempt}"
                res = orc.chat(
                    JUDGE_MODEL,
                    cur_msgs,
                    budget,
                    temperature=0.3,
                    max_tokens=24000,
                    response_format="json_object",
                    cache_dir=draw2_cache_dir,
                    cache_salt=salt,
                    record_extra={"top_code": top_code, "soc": soc, "draw": 2, "attempt": attempt},
                )
                try:
                    cand = aoc.parse_json(res["content"])
                    errs = aoc.validate(cand, pid, soc, tr, plos_for_aoc)
                except Exception as exc:
                    cand = None
                    errs = [f"parse_error: {exc}"]
                if not errs:
                    parsed = cand
                    break
                if attempt < 2:
                    err_txt = "; ".join(errs[:12])
                    cur_msgs = cur_msgs + [
                        {"role": "assistant", "content": res["content"] or "{}"},
                        {"role": "user", "content": (
                            f"Your JSON failed validation ({len(errs)} error(s)): {err_txt}. "
                            "Return the COMPLETE corrected JSON object for ALL tasks, using only exact "
                            "verbatim substrings from the cited objective_id for positive items, exact "
                            "task_id values, and matching program_id/soc."
                        )},
                    ]
                else:
                    return sp, res, None, errs, used_att
            return sp, res, parsed, [], used_att

        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for sp, res, parsed, errs, used_att in ex.map(run_one, plan["soc_plans"]):
                soc = sp["soc"]
                if not parsed:
                    failures.append({"soc": soc, "errors": errs})
                    print(f"  [draw2 {slug}] {soc} FAILED: {errs[:3]}")
                    continue
                meta = {"condition": "TOP_pooled_PLOs_AOC_rel", "mode": "reliability", "draw": 2, "temperature": 0.3, "response_id": res.get("response_id", "")}
                by_id = {str(it["item_id"]): it for it in parsed["items"]}
                for t in sp["tasks"]:
                    it = by_id[t["task_id"]]
                    row = aoc.build_row(pid, soc, sp["title"], t, it, cfg_stub, meta)
                    val_v1s, cred_v1s, st_v1s = row["validated_classification"], float(row["credit"]), row["validation_status"]
                    val_v1v2, cred_v1v2, st_v1v2 = v2.apply_validation_v2(
                        row["proposed_classification"], it["stage1"], it["stage2"], "V1V2"
                    )
                    row["validated_v1_saved"] = val_v1s
                    row["credit_v1_saved"] = cred_v1s
                    row["validated_V1V2"] = val_v1v2
                    row["credit_V1V2"] = cred_v1v2
                    row["status_V1V2"] = st_v1v2
                    row["attempt"] = used_att
                    row["retried"] = "Y" if used_att > 0 else "N"
                    row["draw1_retry_attempt"] = sp["d1_retry_attempt"]
                    draw2_rows.append(row)
                print(f"  [draw2 {slug}] {soc} {sp['title'][:36]:36} | ${float(res.get('cost_usd') or 0):.5f}")

        if failures:
            (outdir / "reliability_failures.json").write_text(json.dumps(failures, indent=2), encoding="utf-8")

        wr_csv(outdir / "reliability_task_judgments.csv", draw2_rows)

        # Build draw-1 vs draw-2 comparison under both v1_saved and V1V2
        d1_idx = {(r["onetsoc_code"], r["task_id"]): r for r in plan["draw1_rows"]}
        d2_idx = {(r["onetsoc_code"], r["task_id"]): r for r in draw2_rows}

        summary_rows = []
        rel_by_soc = {}
        for sp in plan["soc_plans"]:
            soc = sp["soc"]
            keys = [(soc, t["task_id"]) for t in sp["tasks"] if (soc, t["task_id"]) in d1_idx and (soc, t["task_id"]) in d2_idx]
            n = len(keys)
            if n == 0:
                continue

            d1_v1s, d2_v1s = [], []
            d1_v1v2, d2_v1v2 = [], []
            for k in keys:
                r1, r2 = d1_idx[k], d2_idx[k]
                p1, s1_1, s2_1 = v2.rebuild_s1_s2_from_row(r1)
                v1_1, _, _ = v2.apply_validation_v2(p1, s1_1, s2_1, "v1_saved")
                vv2_1, _, _ = v2.apply_validation_v2(p1, s1_1, s2_1, "V1V2")
                d1_v1s.append(v1_1)
                d1_v1v2.append(vv2_1)
                d2_v1s.append(r2["validated_v1_saved"])
                d2_v1v2.append(r2["validated_V1V2"])

            def metrics(a, b):
                exact = sum(1 for x, y in zip(a, b) if x == y)
                pos_a = [x in POSITIVE for x in a]
                pos_b = [y in POSITIVE for y in b]
                pz_agree = sum(1 for x, y in zip(pos_a, pos_b) if x == y)
                n_pos_a = sum(pos_a)
                both_pos = sum(1 for x, y in zip(pos_a, pos_b) if x and y)
                ret = (both_pos / n_pos_a) if n_pos_a > 0 else None
                sk_a = sum(1 for x in a if x == "supporting_knowledge") / n
                sk_b = sum(1 for y in b if y == "supporting_knowledge") / n
                return exact, pz_agree, n_pos_a, sum(pos_b), both_pos, ret, sk_a, sk_b

            ex_s, pz_s, pa_s, pb_s, bp_s, ret_s, ska_s, skb_s = metrics(d1_v1s, d2_v1s)
            ex_2, pz_2, pa_2, pb_2, bp_2, ret_2, ska_2, skb_2 = metrics(d1_v1v2, d2_v1v2)

            summary_rows.append({
                "run": slug,
                "onetsoc_code": soc,
                "title": sp["title"],
                "n_tasks": n,
                "draw1_retry_attempt": sp["d1_retry_attempt"],
                "exact_agreement_v1_saved": round(ex_s / n, 4),
                "pos_vs_zero_agreement_v1_saved": round(pz_s / n, 4),
                "draw1_pos_v1_saved": pa_s,
                "draw2_pos_v1_saved": pb_s,
                "both_pos_v1_saved": bp_s,
                "positive_retention_v1_saved": round(ret_s, 4) if ret_s is not None else "",
                "sk_share_draw1_v1_saved": round(ska_s, 4),
                "sk_share_draw2_v1_saved": round(skb_s, 4),
                "exact_agreement_V1V2": round(ex_2 / n, 4),
                "pos_vs_zero_agreement_V1V2": round(pz_2 / n, 4),
                "draw1_pos_V1V2": pa_2,
                "draw2_pos_V1V2": pb_2,
                "both_pos_V1V2": bp_2,
                "positive_retention_V1V2": round(ret_2, 4) if ret_2 is not None else "",
                "sk_share_draw1_V1V2": round(ska_2, 4),
                "sk_share_draw2_V1V2": round(skb_2, 4),
            })
            rel_by_soc[soc] = {"stable_positives": bp_2}

        wr_csv(outdir / "reliability_summary.csv", summary_rows)

        # Update suggested_socs.csv stable_positives if suggested_socs.csv already exists
        sug_path = outdir / "suggested_socs.csv"
        if sug_path.is_file():
            sug_rows = rd_csv(sug_path)
            for sr in sug_rows:
                soc = sr["onetsoc_code"]
                if soc in rel_by_soc:
                    sr["stable_positives"] = str(rel_by_soc[soc]["stable_positives"])
            if sug_rows:
                wr_csv(sug_path, sug_rows, fields=list(sug_rows[0].keys()))

        all_summaries[slug] = summary_rows
    return all_summaries


def run_reliability_v2_draw2(
    slugs: list[str],
    execute: bool,
    workers: int,
    budget: orc.Budget,
) -> dict:
    """Execute Draw 2 (temperature=0.3) on the v2 blind packets and v2 panels."""
    aoc = load_module("aoc63", SCRIPTS / "65_round63_evaluate.py")
    tasks = load_eligible_tasks()

    conn = sqlite3.connect(ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    descs = dict(conn.execute("SELECT onetsoc_code, description FROM occupation_data"))
    conn.close()

    tasks_by_soc = collections.defaultdict(list)
    for t in tasks:
        tasks_by_soc[t["soc"]].append({
            "task_id": t["item_id"],
            "task_text": t["text"],
            "importance": t["importance"],
        })
    for s in tasks_by_soc:
        tasks_by_soc[s].sort(key=lambda x: (-x["importance"], x["task_id"]))

    v2_draw2_cache_dir = str(ROOT / "cache" / "llm_responses_top_exp_v2_draw2")

    plans = {}
    total_est_cost = 0.0
    for slug in slugs:
        top_code = slug.replace("_", ".")
        outdir = ROOT / "outputs" / f"run_top_{slug}_v2"
        panel = rd_csv(outdir / "judged_soc_panel.csv")
        draw1_df = pd.read_csv(outdir / "structured_alignment_judgments.csv", dtype=str, keep_default_na=False)
        draw1_rows = draw1_df.to_dict(orient="records")

        td = extract_top_programs_and_plos(top_code)
        pid, plos_for_aoc = build_plos_for_aoc_blind(td)
        plo_id_map = {p["objective_id"]: p["canonical_objective_id"] for p in plos_for_aoc}

        soc_plans = []
        for p in panel:
            soc = p["onetsoc_code"]
            msgs = build_blind_messages(pid, soc, titles[soc], descs[soc], tasks_by_soc[soc], plos_for_aoc)
            assert_no_top_leak_in_messages(msgs, top_code, td["top_title"])
            tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
            est_in = tok / 1e6 * orc.price_for(JUDGE_MODEL, "input")
            est_out = (len(tasks_by_soc[soc]) * 220 + 300) / 1e6 * orc.price_for(JUDGE_MODEL, "output")
            total_est_cost += est_in + est_out
            soc_plans.append({
                "soc": soc,
                "title": titles[soc],
                "msgs": msgs,
                "tasks": tasks_by_soc[soc],
                "is_negative_control": p.get("is_negative_control", "N"),
            })
        plans[slug] = {
            "top_code": top_code,
            "td": td,
            "pid": pid,
            "plos_for_aoc": plos_for_aoc,
            "plo_id_map": plo_id_map,
            "panel": panel,
            "draw1_rows": draw1_rows,
            "soc_plans": soc_plans,
        }
        print(f"[reliability-v2 plan] {slug}: {len(soc_plans)} SOCs")

    print(f"[reliability-v2] Total estimated Draw-2 cost across {slugs}: ~${total_est_cost:.4f}")
    if not execute:
        return {"plan": "ok", "estimated_cost_usd": round(total_est_cost, 4)}

    all_summaries = {}
    for slug, plan in plans.items():
        top_code = plan["top_code"]
        pid = plan["pid"]
        plos_for_aoc = plan["plos_for_aoc"]
        plo_id_map = plan["plo_id_map"]
        outdir = ROOT / "outputs" / f"run_top_{slug}_v2"
        orc.RUN_LABEL = f"top_{slug}_v2_rel_draw2"

        controls = [p["onetsoc_code"] for p in plan["panel"] if p.get("is_negative_control") == "Y"]
        cfg_stub = {
            "run_id": f"run_top_{slug}_v2",
            "judge": JUDGE_MODEL,
            "prompt_version": PROMPT_VERSION,
            "programs": {pid: {"program_key": f"top_{slug}"}},
            "socs": {"distant_negative_controls": controls},
        }

        draw2_rows = []
        failures = []

        def run_one(sp):
            soc = sp["soc"]
            tr = sp["tasks"]
            cur_msgs = list(sp["msgs"])
            parsed = None
            res = None
            used_att = 0
            for attempt in range(3):
                used_att = attempt
                salt = f"draw2v2|top_{top_code}|{soc}" if attempt == 0 else f"draw2v2|top_{top_code}|{soc}|a{attempt}"
                res = orc.chat(
                    JUDGE_MODEL,
                    cur_msgs,
                    budget,
                    temperature=0.3,
                    max_tokens=24000,
                    response_format="json_object",
                    cache_dir=v2_draw2_cache_dir,
                    cache_salt=salt,
                    record_extra={"top_code": top_code, "soc": soc, "draw": 2, "v": 2, "attempt": attempt},
                )
                try:
                    cand = aoc.parse_json(res["content"])
                    errs = aoc.validate(cand, pid, soc, tr, plos_for_aoc)
                except Exception as exc:
                    cand = None
                    errs = [f"parse_error: {exc}"]
                if not errs:
                    parsed = cand
                    break
                if attempt < 2:
                    err_txt = "; ".join(errs[:12])
                    cur_msgs = cur_msgs + [
                        {"role": "assistant", "content": res["content"] or "{}"},
                        {"role": "user", "content": (
                            f"Your JSON failed validation ({len(errs)} error(s)): {err_txt}. "
                            "Return the COMPLETE corrected JSON object for ALL tasks, using only exact "
                            "verbatim substrings from the cited objective_id for positive items, exact "
                            "task_id values, and matching program_id/soc."
                        )},
                    ]
                else:
                    return sp, res, None, errs, used_att
            return sp, res, parsed, [], used_att

        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for sp, res, parsed, errs, used_att in ex.map(run_one, plan["soc_plans"]):
                soc = sp["soc"]
                if not parsed:
                    failures.append({"soc": soc, "errors": errs, "attempt": used_att, "response_id": res.get("response_id") if res else ""})
                    print(f"  [draw2v2 {slug}] {soc} FAILED: {errs[:3]}")
                    continue
                meta = {"condition": "TOP_pooled_PLOs_AOC_v2_rel", "mode": "reliability", "draw": 2, "temperature": 0.3, "response_id": res.get("response_id", "")}
                by_id = {str(it["item_id"]): it for it in parsed["items"]}
                for t in sp["tasks"]:
                    it = by_id[t["task_id"]]
                    row = aoc.build_row(pid, soc, sp["title"], t, it, cfg_stub, meta)
                    mapped_pids = [plo_id_map.get(x, x) for x in (row.get("supporting_plo_ids") or "").split("|") if x]
                    row["supporting_plo_ids"] = "|".join(mapped_pids)
                    val_v1s, cred_v1s, _ = row["validated_classification"], float(row["credit"]), row["validation_status"]
                    val_v1v2, cred_v1v2, st_v1v2 = v2.apply_validation_v2(
                        row["proposed_classification"], it["stage1"], it["stage2"], "V1V2"
                    )
                    row["validated_v1_saved"] = val_v1s
                    row["credit_v1_saved"] = cred_v1s
                    row["validated_V1V2"] = val_v1v2
                    row["credit_V1V2"] = cred_v1v2
                    row["status_V1V2"] = st_v1v2
                    row["attempt"] = used_att
                    row["retried"] = "Y" if used_att > 0 else "N"
                    draw2_rows.append(row)
                print(f"  [draw2v2 {slug}] {soc} {sp['title'][:36]:36} | ${float(res.get('cost_usd') or 0):.5f}")

        if failures:
            (outdir / "reliability_v2_failures.json").write_text(json.dumps(failures, indent=2), encoding="utf-8")

        wr_csv(outdir / "reliability_v2_task_judgments.csv", draw2_rows)

        d1_idx = {(r["onetsoc_code"], r["task_id"]): r for r in plan["draw1_rows"]}
        d2_idx = {(r["onetsoc_code"], r["task_id"]): r for r in draw2_rows}

        summary_rows = []
        rel_by_soc = {}
        for sp in plan["soc_plans"]:
            soc = sp["soc"]
            keys = [(soc, t["task_id"]) for t in sp["tasks"] if (soc, t["task_id"]) in d1_idx and (soc, t["task_id"]) in d2_idx]
            n = len(keys)
            if n == 0:
                continue

            d1_v1s, d2_v1s = [], []
            d1_v1v2, d2_v1v2 = [], []
            for k in keys:
                r1, r2 = d1_idx[k], d2_idx[k]
                d1_v1s.append(r1.get("validated_classification_v1_saved", r1["validated_classification"]))
                d1_v1v2.append(r1["validated_classification"])
                d2_v1s.append(r2["validated_v1_saved"])
                d2_v1v2.append(r2["validated_V1V2"])

            def metrics(a, b):
                exact = sum(1 for x, y in zip(a, b) if x == y)
                pos_a = [x in POSITIVE for x in a]
                pos_b = [y in POSITIVE for y in b]
                pz_agree = sum(1 for x, y in zip(pos_a, pos_b) if x == y)
                n_pos_a = sum(pos_a)
                both_pos = sum(1 for x, y in zip(pos_a, pos_b) if x and y)
                ret = (both_pos / n_pos_a) if n_pos_a > 0 else None
                sk_a = sum(1 for x in a if x == "supporting_knowledge") / n
                sk_b = sum(1 for y in b if y == "supporting_knowledge") / n
                return exact, pz_agree, n_pos_a, sum(pos_b), both_pos, ret, sk_a, sk_b

            ex_s, pz_s, pa_s, pb_s, bp_s, ret_s, ska_s, skb_s = metrics(d1_v1s, d2_v1s)
            ex_2, pz_2, pa_2, pb_2, bp_2, ret_2, ska_2, skb_2 = metrics(d1_v1v2, d2_v1v2)

            summary_rows.append({
                "run": slug,
                "onetsoc_code": soc,
                "title": sp["title"],
                "n_tasks": n,
                "exact_agreement_v1_saved": round(ex_s / n, 4),
                "pos_vs_zero_agreement_v1_saved": round(pz_s / n, 4),
                "draw1_pos_v1_saved": pa_s,
                "draw2_pos_v1_saved": pb_s,
                "both_pos_v1_saved": bp_s,
                "positive_retention_v1_saved": round(ret_s, 4) if ret_s is not None else "",
                "sk_share_draw1_v1_saved": round(ska_s, 4),
                "sk_share_draw2_v1_saved": round(skb_s, 4),
                "exact_agreement_V1V2": round(ex_2 / n, 4),
                "pos_vs_zero_agreement_V1V2": round(pz_2 / n, 4),
                "draw1_pos_V1V2": pa_2,
                "draw2_pos_V1V2": pb_2,
                "both_pos_V1V2": bp_2,
                "positive_retention_V1V2": round(ret_2, 4) if ret_2 is not None else "",
                "sk_share_draw1_V1V2": round(ska_2, 4),
                "sk_share_draw2_V1V2": round(skb_2, 4),
            })
            rel_by_soc[soc] = {"stable_positives": bp_2}

        wr_csv(outdir / "reliability_v2_summary.csv", summary_rows)

        # Regenerate coverage and suggestion tables using v2 judgments + v2 draw-2 stable_positives
        rk = rd_csv(outdir / "candidate_soc_rankings.csv")
        for r in rk:
            r["rank_task_best_im"] = int(r["rank_task_best_im"])
            r["rank_rrf"] = int(r["rank_rrf"])
            r["rank_mean_plo_max"] = int(r["rank_mean_plo_max"])
            r["task_best_im"] = float(r["task_best_im"])
            r["task_best_im_nohub"] = float(r["task_best_im_nohub"])
            r["rrf_score"] = float(r["rrf_score"])
        panel_typed = []
        rk_map = {r["onetsoc_code"]: r for r in rk}
        for p in plan["panel"]:
            r = rk_map[p["onetsoc_code"]]
            panel_typed.append({
                **r,
                "selection_source": p["selection_source"],
                "is_negative_control": p["is_negative_control"],
            })
        hub_rows = rd_csv(outdir / "hub_tasks.csv")
        lma_bench = load_lma_benchmark(top_code)
        cw_soc6_list = []
        no_onet_tasks = []
        if CROSSWALK_TOP_SOC_CSV.is_file():
            cw_soc6_list, _ = load_crosswalk_soc6(top_code)
            _, no_onet_tasks = map_crosswalk_to_onet_panel(cw_soc6_list, rk, max_per_soc6=6)
        vf_path = outdir / "validation_failures.json"
        val_failures = json.loads(vf_path.read_text(encoding="utf-8")) if vf_path.is_file() else []
        build_coverage_and_suggestions(
            plan["td"],
            rk,
            panel_typed,
            plan["draw1_rows"],
            hub_rows,
            lma_bench,
            outdir,
            reliability_by_soc=rel_by_soc,
            crosswalk_soc6=cw_soc6_list,
            no_onet_tasks=no_onet_tasks,
            validation_failures=val_failures,
        )
        all_summaries[slug] = summary_rows
    return all_summaries


def main() -> int:
    ap = argparse.ArgumentParser(description="TOP-level Program-to-SOC Alignment Pipeline v2.")
    ap.add_argument("--top", default="", help="4+2 TOP code, e.g. 0956.50")
    ap.add_argument("--top-k-judge", type=int, default=8, help="top K per retrieval metric to judge")
    ap.add_argument("--query-template", choices=["raw", "titled"], default="raw")
    ap.add_argument("--no-lma-in-panel", action="store_true")
    ap.add_argument("--extra-socs", default="")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--hub-cos-threshold", type=float, default=0.90)
    ap.add_argument("--hub-min-other-socs", type=int, default=5)
    ap.add_argument("--min-positive-gate", type=int, default=2)
    ap.add_argument("--lma-min-pos", type=int, default=2)
    ap.add_argument("--lma-min-cov", type=float, default=0.10)
    ap.add_argument("--lma-min-unique-plos", type=int, default=20)
    ap.add_argument("--lma-max-knowledge-frac", type=float, default=0.50)
    ap.add_argument("--embed-only", action="store_true", help="Execute query embeddings + retrieval + dry-run panel, no LLM judging")
    ap.add_argument("--reliability", action="store_true", help="Item 5: execute Draw 2 reliability check on saved Item 1-4 TOP runs")
    ap.add_argument("--reliability-v2", action="store_true", help="Execute Draw 2 reliability check on v2 title-blind runs + regenerate v2 suggestions")
    ap.add_argument("--reliability-slugs", default="0956_50,0708_10,0113_00")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()

    execute = bool(args.execute) and not bool(args.dry_run)
    orc.init_credentials(str(ROOT))
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    budget = orc.Budget(str(LEDGER), cfg["budget"]["max_run_cost_usd"])

    if args.reliability:
        slugs = [s.strip() for s in args.reliability_slugs.split(",") if s.strip()]
        run_reliability_draw2(slugs, execute=execute, workers=args.workers, budget=budget)
        return 0

    if args.reliability_v2:
        slugs = [s.strip() for s in args.reliability_slugs.split(",") if s.strip()]
        run_reliability_v2_draw2(slugs, execute=execute, workers=args.workers, budget=budget)
        return 0

    if not args.top:
        ap.error("--top is required unless --reliability is set")

    slug = args.top.replace(".", "_")
    outdir = ROOT / "outputs" / f"run_top_{slug}_v2"
    outdir.mkdir(parents=True, exist_ok=True)

    top_data = extract_top_programs_and_plos(args.top)
    wr_csv(outdir / "top_programs.csv", top_data["programs"])
    wr_csv(outdir / "top_unique_plos.csv", top_data["unique_plos"])
    wr_csv(outdir / "top_plo_provenance.csv", top_data["plo_provenance"])
    wr_csv(outdir / "top_missing_coci_programs.csv", top_data["missing_coci"])

    print(
        f"TOP {args.top} ({top_data['top_title']}): {len(top_data['programs'])} programs across "
        f"{len({p['college'] for p in top_data['programs']})} colleges | "
        f"{len(top_data['raw_plos'])} raw PLOs -> {len(top_data['unique_plos'])} unique PLOs"
    )

    lma_bench = load_lma_benchmark(args.top)
    queries = build_queries(top_data, args.query_template)
    Q, D_task, tasks, _, _ = ensure_query_vectors(
        queries, args.top, outdir, budget, execute=(execute or args.embed_only)
    )
    if Q is None:
        print("[dry-run] Embedding queries not yet cached; run --embed-only to embed queries and write panel.")
        return 0

    hub_rows = compute_hub_tasks(tasks, D_task, args.hub_cos_threshold, args.hub_min_other_socs)
    wr_csv(outdir / "hub_tasks.csv", hub_rows)
    hub_lookup = {(h["soc"], h["task_id"]): h["hub_task"] for h in hub_rows}

    conn = sqlite3.connect(ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    conn.close()

    soc_rankings, plo_matches, _ = compute_retrieval_rankings(Q, D_task, tasks, queries, hub_rows, titles)
    wr_csv(outdir / "plo_task_embedding_matches.csv", plo_matches)
    wr_csv(outdir / "candidate_soc_rankings.csv", soc_rankings)

    controls, control_log = resolve_controls(soc_rankings, lma_bench)
    extra = [x.strip() for x in args.extra_socs.split(",") if x.strip()]
    if not args.no_lma_in_panel or True:
        pass
    cw_soc6_list = []
    no_onet_tasks = []
    if CROSSWALK_TOP_SOC_CSV.is_file():
        cw_soc6_list, _ = load_crosswalk_soc6(args.top)
        _, no_onet_tasks = map_crosswalk_to_onet_panel(cw_soc6_list, soc_rankings, max_per_soc6=6)
    panel = select_judged_panel_v2(
        soc_rankings,
        args.top_k_judge,
        lma_bench,
        controls=controls,
        include_lma_in_panel=(not args.no_lma_in_panel),
        extra_socs=extra,
        crosswalk_soc6=cw_soc6_list,
    )
    wr_csv(outdir / "judged_soc_panel.csv", panel)
    print(f"Panel written to {outdir / 'judged_soc_panel.csv'} ({len(panel)} SOCs); controls={controls}")

    judge_exec = execute and (not args.embed_only)
    retry_salts = build_retry_salts(outdir) if judge_exec else {}
    judgments, scores, val_failures = run_judging_v2(
        top_data,
        panel,
        tasks,
        controls,
        outdir,
        budget,
        execute=judge_exec,
        workers=args.workers,
        hub_lookup=hub_lookup,
        retry_salts_by_soc=retry_salts,
    )

    manifest = {
        "run_id": f"run_top_{slug}_v2",
        "top_code": args.top,
        "top_title": top_data["top_title"],
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "models": {"embedding": EMBEDDING_MODEL, "judge": JUDGE_MODEL},
        "prompt_version": PROMPT_VERSION,
        "top_code_in_judge_prompt": False,
        "top_title_in_queries": (args.query_template == "titled"),
        "query_template": args.query_template,
        "include_lma_in_panel": (not args.no_lma_in_panel),
        "controls": controls,
        "control_resolution_log": control_log,
        "prototype_thresholds": {
            "hub_cos_threshold": args.hub_cos_threshold,
            "hub_min_other_socs": args.hub_min_other_socs,
            "min_positive_gate": args.min_positive_gate,
            "lma_min_pos": args.lma_min_pos,
            "lma_min_cov": args.lma_min_cov,
            "lma_min_unique_plos": args.lma_min_unique_plos,
            "lma_max_knowledge_frac": args.lma_max_knowledge_frac,
            "crosswalk_low_sim_rank_threshold": 100,
            "crosswalk_max_detail_per_soc6": 6,
        },
        "judged_executed": judge_exec,
    }
    if judgments is not None:
        build_coverage_and_suggestions(
            top_data,
            soc_rankings,
            panel,
            judgments,
            hub_rows,
            lma_bench,
            outdir,
            min_positive_gate=args.min_positive_gate,
            lma_min_pos=args.lma_min_pos,
            lma_min_cov=args.lma_min_cov,
            lma_min_unique_plos=args.lma_min_unique_plos,
            lma_max_knowledge_frac=args.lma_max_knowledge_frac,
            crosswalk_soc6=cw_soc6_list,
            no_onet_tasks=no_onet_tasks,
            validation_failures=val_failures,
        )
    (outdir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
