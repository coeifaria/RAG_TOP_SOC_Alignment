#!/usr/bin/env python
"""TOP-level Program-to-SOC Alignment Pipeline (Extract -> Embed Retrieve -> AOC Judge -> Report).

Pools all Active COCI programs for a target TOP code across all 15-college
structured catalog builds (PerkinsVDashboard, eLumenCatalogBuild,
PdfCatalogBuild, TaftCatalogBuild), keeps all unique PLOs combined with full
program/college provenance, retrieves candidate O*NET-SOCs via Voyage
embeddings, judges all eligible Core Tasks per shortlisted SOC using
openai/gpt-6-luna under the validated Round 6.3 AOC rubric (pca_aoc_v1.0),
and compares selected SOCs against CVML 2026 LMA benchmarks (held out of all
retrieval and judging prompts).

Usage:
  uv run --with numpy --with requests python scripts/86_top_soc_experiment.py --top 0956.50 --dry-run
  uv run --with numpy --with requests python scripts/86_top_soc_experiment.py --top 0956.50 --execute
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
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import openrouter_client as orc  # noqa: E402

COCI_CSV = ROOT / "COCI-Program-Export-2026-10-21.csv"
ONET_ITEMS_CSV = ROOT / "outputs" / "onet_items.csv"
ONET_SQLITE = ROOT / "cache" / "onet31.sqlite"
LEDGER = ROOT / "cache" / "api_usage.jsonl"
LMA_JSON = ROOT.parent / "LMA_DB" / "output" / "coe_code_alignments.json"

CATALOG_ROOTS = [
    ("PerkinsVDashboard", ROOT.parent / "PerkinsVDashboard" / "out"),
    ("eLumenCatalogBuild", ROOT.parent / "eLumenCatalogBuild" / "out"),
    ("PdfCatalogBuild", ROOT.parent / "PdfCatalogBuild" / "out"),
    ("TaftCatalogBuild", ROOT.parent / "TaftCatalogBuild" / "out"),
]

EMBEDDING_MODEL = "voyageai/voyage-4-large"
JUDGE_MODEL = "openai/gpt-6-luna"
BREADTH_THRESHOLD = 0.50
CONTROLS = ["13-2011.00", "15-1252.00"]
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
POSITIVE = {"direct", "partial"}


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
    """Read canonical cache, reconciling Windows staged .tmp checkpoint if present."""
    r75 = load_module("r75_cache", SCRIPTS / "75_prepare_run_007.py")
    return r75.load_embedding_cache(model)


def get_top_title(coci_rows: list[dict], top_code: str) -> str:
    titles = []
    for r in coci_rows:
        tc = (r.get("TOP CODE") or "").strip()
        if tc.startswith(top_code):
            # e.g. "0956.50* Welding Technology"
            cleaned = re.sub(r"^\d{4}\.\d{2}\*?\s*", "", tc).strip()
            if cleaned:
                titles.append(cleaned)
    if titles:
        return collections.Counter(titles).most_common(1)[0][0]
    return f"TOP {top_code}"


def extract_top_programs_and_plos(top_code: str):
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

    # Deduplicate verbatim PLOs (case-insensitive normalization key -> canonical verbatim text)
    # Keep deterministic order of appearance
    ci_groups = collections.OrderedDict()
    for r in raw_plos:
        k = r["text"].lower()
        if k not in ci_groups:
            ci_groups[k] = {
                "text": r["text"],
                "sources": [],
                "variants": set(),
            }
        ci_groups[k]["variants"].add(r["text"])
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


def load_lma_benchmark(top_code: str):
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


def run_retrieval(top_data: dict, outdir: Path, budget: orc.Budget, execute: bool, top_k_judge: int):
    top_code = top_data["top_code"]
    top_title = top_data["top_title"]
    unique_plos = top_data["unique_plos"]

    # Load eligible Core Tasks from outputs/onet_items.csv
    tasks = []
    for row in rd_csv(ONET_ITEMS_CSV):
        if row["eligible"] == "Y" and row["item_type"] == "task":
            tasks.append({
                "item_id": row["item_id"],
                "soc": row["onetsoc_code"],
                "text": row["text"],
                "importance": float(row["im_value"]),
            })

    # Queries: one per unique PLO (with TOP title context, matching Round 1/72 template) + TOP title-only
    queries = []
    for u in unique_plos:
        queries.append({
            "query_id": u["objective_id"],
            "query_type": "objective",
            "objective_number": u["objective_number"],
            "text": f"Program: {top_title} | Learning objective {u['objective_number']}: {u['text']}",
            "raw_plo": u["text"],
        })
    queries.append({
        "query_id": "title_only",
        "query_type": "title_baseline",
        "objective_number": 0,
        "text": f"Program: {top_title}",
        "raw_plo": top_title,
    })

    # Check embedding cache (recover staged Windows checkpoint safely if needed)
    keys, vecs, rec = load_embedding_cache_ro(EMBEDDING_MODEL)
    key_row = {k: i for i, k in enumerate(keys)}
    t_keys = [orc.text_key(EMBEDDING_MODEL, t["text"]) for t in tasks]
    q_keys = [orc.text_key(EMBEDDING_MODEL, q["text"]) for q in queries]

    missing_t = [k for k in t_keys if k not in key_row]
    if missing_t:
        raise RuntimeError(f"{len(missing_t)} O*NET task embeddings missing from cache")

    missing_q = {k: q["text"] for k, q in zip(q_keys, queries) if k not in key_row}
    print(f"Retrieval cache status: {len(keys):,} vectors loaded (recovery={rec}), {len(missing_q)} new query embeddings needed")

    if not execute:
        est_tok = sum(orc._estimate_tokens(v) for v in missing_q.values())
        est_cost = est_tok / 1e6 * orc.price_for(EMBEDDING_MODEL, "input")
        print(f"  [dry-run] embed {len(missing_q)} queries (~{est_tok:,} tokens, est ${est_cost:.5f})")
        return None, None, None

    if missing_q:
        # Embed missing queries directly and save into a TOP-local query vector cache
        # (never risking the Windows mmap lock on the shared 13k vectors.npy!)
        qcache_path = outdir / "query_embeddings_cache.json"
        local_q = json.loads(qcache_path.read_text(encoding="utf-8")) if qcache_path.is_file() else {}
        still_missing = {k: v for k, v in missing_q.items() if k not in local_q}
        if still_missing:
            api_key = orc._API_KEYS["embedding"]
            todo_keys = list(still_missing.keys())
            batch_size = 96
            for i in range(0, len(todo_keys), batch_size):
                batch = todo_keys[i:i + batch_size]
                payload = {"model": EMBEDDING_MODEL, "input": [still_missing[k] for k in batch]}
                t0 = time.time()
                body = orc._post(orc.EMBEDDINGS_URL, api_key, payload, timeout=300)
                usage = body.get("usage") or {}
                cost = usage.get("cost")
                if cost is None:
                    cost = usage.get("prompt_tokens", 0) / 1e6 * orc.price_for(EMBEDDING_MODEL, "input")
                budget.record(
                    ts=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    run=f"top_{top_code.replace('.', '_')}",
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
                data = body["data"]
                vecs_b = [None] * len(batch)
                for row in data:
                    idx = row.get("index")
                    if idx is not None and 0 <= idx < len(batch):
                        vecs_b[idx] = row["embedding"]
                for k, v in zip(batch, vecs_b):
                    local_q[k] = v
            qcache_path.write_text(json.dumps(local_q), encoding="utf-8")
        # Build Q matrix from shared cache + local_q
        q_mats = []
        for k in q_keys:
            if k in key_row:
                q_mats.append(np.asarray(vecs[key_row[k]], dtype=np.float32))
            else:
                q_mats.append(np.asarray(local_q[k], dtype=np.float32))
        Q = l2_norm(np.stack(q_mats))
    else:
        Q = l2_norm(np.asarray(vecs[[key_row[k] for k in q_keys]], dtype=np.float32))

    D_task = l2_norm(np.asarray(vecs[[key_row[k] for k in t_keys]], dtype=np.float32))
    S_task = Q @ D_task.T  # shape: (n_queries, n_tasks)

    # Per-PLO top task matches (top 5 per PLO)
    obj_indices = [i for i, q in enumerate(queries) if q["query_type"] == "objective"]
    title_idx = next(i for i, q in enumerate(queries) if q["query_type"] == "title_baseline")

    conn = sqlite3.connect(ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    descs = dict(conn.execute("SELECT onetsoc_code, description FROM occupation_data"))
    conn.close()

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
    wr_csv(outdir / "plo_task_embedding_matches.csv", plo_matches)

    # Aggregate to O*NET-SOC
    socs = sorted({t["soc"] for t in tasks})
    soc_task_idx = collections.defaultdict(list)
    for i, t in enumerate(tasks):
        soc_task_idx[t["soc"]].append(i)

    # For each SOC, compute:
    # 1) mean_max_sim (Round 1 / 72 formula): mean over all unique PLOs of max cosine to any task of SOC
    # 2) breadth_050: # PLOs with max cosine >= 0.50 in SOC
    # 3) max_plo_sim: highest single PLO->task cosine in SOC
    # 4) task_hit_rate_055: fraction of SOC's Core Tasks that have at least one PLO with sim >= 0.55
    # 5) mean_task_best_sim: for each Core Task in SOC, its max sim across all pooled PLOs, averaged over the SOC's Core Tasks
    #    (dual perspective: "how well do the pooled PLOs cover this SOC's task set?")
    # 6) top5_plo_mean: mean of the top-5 PLO max similarities in this SOC (captures specialist sub-clusters like pipe welding!)
    soc_rankings = []
    for s in socs:
        idx = soc_task_idx[s]
        sub = S_task[np.ix_(obj_indices, idx)]  # (n_plos, n_tasks_in_soc)
        plo_maxes = sub.max(axis=1)             # max task sim for each PLO
        task_maxes = sub.max(axis=0)            # max PLO sim for each Task in SOC
        top5_plo = np.sort(plo_maxes)[-min(5, len(plo_maxes)):].mean()
        title_max = float(S_task[title_idx, idx].max())
        soc_rankings.append({
            "onetsoc_code": s,
            "soc6": s[:7],
            "title": titles.get(s, ""),
            "n_core_tasks": len(idx),
            "mean_plo_max_sim": round(float(plo_maxes.mean()), 6),
            "mean_task_best_sim": round(float(task_maxes.mean()), 6),
            "top5_plo_mean_sim": round(float(top5_plo), 6),
            "max_any_pair_sim": round(float(sub.max()), 6),
            "plo_breadth_ge_050": int((plo_maxes >= BREADTH_THRESHOLD).sum()),
            "plo_breadth_ge_055": int((plo_maxes >= 0.55).sum()),
            "tasks_matched_ge_050": int((task_maxes >= 0.50).sum()),
            "tasks_matched_ge_055": int((task_maxes >= 0.55).sum()),
            "pct_tasks_ge_050": round(float((task_maxes >= 0.50).mean()), 4),
            "title_only_max_sim": round(title_max, 6),
        })

    # Rank under primary (mean_plo_max_sim, same as Round 1/72) and also record dual rank (mean_task_best_sim)
    soc_rankings.sort(key=lambda r: (-r["mean_plo_max_sim"], -r["plo_breadth_ge_050"], -r["title_only_max_sim"], r["onetsoc_code"]))
    for i, r in enumerate(soc_rankings, 1):
        r["rank_mean_plo_max"] = i

    by_task_cov = sorted(soc_rankings, key=lambda r: (-r["mean_task_best_sim"], -r["pct_tasks_ge_050"], r["onetsoc_code"]))
    for i, r in enumerate(by_task_cov, 1):
        r["rank_mean_task_best"] = i

    by_top5 = sorted(soc_rankings, key=lambda r: (-r["top5_plo_mean_sim"], -r["max_any_pair_sim"], r["onetsoc_code"]))
    for i, r in enumerate(by_top5, 1):
        r["rank_top5_plo"] = i

    by_title = sorted(soc_rankings, key=lambda r: (-r["title_only_max_sim"], -r["mean_plo_max_sim"], r["onetsoc_code"]))
    for i, r in enumerate(by_title, 1):
        r["rank_title_only"] = i

    # Re-sort back to rank_mean_plo_max
    soc_rankings.sort(key=lambda r: r["rank_mean_plo_max"])
    wr_csv(outdir / "candidate_soc_rankings.csv", soc_rankings)

    # Also save per-(SOC, Task) best embedding PLO match for diagnostic inspection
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

    return soc_rankings, tasks, best_task_matches


def select_judged_panel(soc_rankings: list[dict], top_k_judge: int, lma_benchmark: dict, extra_socs: list[str] | None = None) -> list[dict]:
    """Select top_k_judge by primary retrieval + top union candidates from dual rank + benchmark checks + negative controls."""
    primary_top = [r["onetsoc_code"] for r in soc_rankings[:top_k_judge]]
    by_task_best = sorted(soc_rankings, key=lambda r: r["rank_mean_task_best"])
    dual_top = [r["onetsoc_code"] for r in by_task_best[:top_k_judge]]
    lma_socs = sorted({r["onetsoc_code"] for r in soc_rankings if r["soc6"] in {s for rec in lma_benchmark["cvml_2026"] for s in (rec.get("soc_codes") or [])}})
    extra = sorted({r["onetsoc_code"] for r in soc_rankings if r["soc6"] in (extra_socs or []) or r["onetsoc_code"] in (extra_socs or [])})
    panel_codes = []
    seen = set()
    for code in primary_top + dual_top + lma_socs + extra + CONTROLS:
        if code not in seen:
            seen.add(code)
            panel_codes.append(code)

    rank_map = {r["onetsoc_code"]: r for r in soc_rankings}
    panel = []
    for code in panel_codes:
        r = rank_map[code]
        reasons = []
        if code in primary_top:
            reasons.append(f"primary_top{top_k_judge}(#{r['rank_mean_plo_max']})")
        if code in dual_top:
            reasons.append(f"task_cov_top{top_k_judge}(#{r['rank_mean_task_best']})")
        if (code in lma_socs or code in extra) and code not in primary_top and code not in dual_top:
            reasons.append(f"lma_benchmark_check(#{r['rank_mean_plo_max']})")
        if code in CONTROLS:
            reasons.append("negative_control")
        panel.append({
            **r,
            "selection_reason": "; ".join(reasons),
            "is_negative_control": "Y" if code in CONTROLS else "N",
        })
    return panel


def run_judging(top_data: dict, panel: list[dict], tasks: list[dict], outdir: Path, budget: orc.Budget, execute: bool):
    aoc = load_module("aoc63", SCRIPTS / "65_round63_evaluate.py")
    top_code = top_data["top_code"]
    top_title = top_data["top_title"]
    unique_plos = top_data["unique_plos"]

    conn = sqlite3.connect(ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    descs = dict(conn.execute("SELECT onetsoc_code, description FROM occupation_data"))
    conn.close()

    tasks_by_soc = collections.defaultdict(list)
    for t in tasks:
        tasks_by_soc[t["soc"]].append({"task_id": t["item_id"], "task_text": t["text"], "importance": t["importance"]})
    for s in tasks_by_soc:
        tasks_by_soc[s].sort(key=lambda x: (-x["importance"], x["task_id"]))

    # Adapt to aoc.validate schema: program_id = TOP_<code_slug>
    pid = f"TOP_{top_code.replace('.', '_')}"
    plos_for_aoc = []
    for u in unique_plos:
        plos_for_aoc.append({
            "program_id": pid,
            "program_title": f"TOP {top_code} — {top_title} (pooled across {len({p['college'] for p in top_data['programs']})} colleges, {len(top_data['programs'])} programs)",
            "award": "Pooled Active COCI Programs",
            "major_code": top_code,
            "coci_control_number": f"{len(top_data['programs'])}_programs",
            "objective_id": u["objective_id"],
            "objective_number": str(u["objective_number"]),
            "text": u["text"],
        })

    # Build exact AOC prompt per SOC
    def build_top_messages(soc: str):
        return aoc.build_messages(pid, soc, titles[soc], descs[soc], tasks_by_soc[soc], plos_for_aoc)

    # Dry-run / cost estimate
    total_prompt_tok = 0
    total_tasks = 0
    for p in panel:
        soc = p["onetsoc_code"]
        msgs = build_top_messages(soc)
        tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
        n_t = len(tasks_by_soc[soc])
        total_prompt_tok += tok
        total_tasks += n_t
        if not execute:
            print(f"  [dry-run] {soc} ({n_t:2d} tasks, {p['selection_reason']}): ~{tok:,} prompt tokens | {titles[soc]}")

    est_in = total_prompt_tok / 1e6 * orc.price_for(JUDGE_MODEL, "input")
    est_out = (total_tasks * 220 + len(panel) * 300) / 1e6 * orc.price_for(JUDGE_MODEL, "output")
    print(f"Judge plan: {len(panel)} SOCs, {total_tasks} Core Tasks, ~{total_prompt_tok:,} prompt tokens, est ${est_in + est_out:.4f}")
    if not execute:
        return None, None

    orc.RUN_LABEL = f"top_{top_code.replace('.', '_')}"
    cache_dir = str(ROOT / "cache" / "llm_responses_top_exp")
    j_path = outdir / "structured_alignment_judgments.csv"
    s_path = outdir / "structured_alignment_scores.csv"
    J = rd_csv(j_path) if j_path.is_file() else []
    SC = rd_csv(s_path) if s_path.is_file() else []
    done = {r["onetsoc_code"] for r in SC}

    # Config-like dict for aoc.build_row
    cfg_stub = {
        "run_id": f"run_top_{top_code.replace('.', '_')}",
        "judge": JUDGE_MODEL,
        "prompt_version": "pca_aoc_v1.0_top_pool",
        "programs": {pid: {"program_key": f"top_{top_code.replace('.', '_')}"}},
        "socs": {"distant_negative_controls": CONTROLS},
    }

    failures = []
    from concurrent.futures import ThreadPoolExecutor

    todo_panel = [(idx, p) for idx, p in enumerate(panel, 1) if p["onetsoc_code"] not in done]
    print(f"  {len(done)} SOCs already judged; {len(todo_panel)} remaining (running up to 4 concurrent)")

    def judge_one(item):
        idx, p = item
        soc = p["onetsoc_code"]
        tr = tasks_by_soc[soc]
        msgs = build_top_messages(soc)

        sp = outdir / "sample_prompt.txt"
        if idx == 1 and not sp.is_file():
            sp.write_text("\n\n".join(m["content"] for m in msgs), encoding="utf-8")

        def validator(parsed, soc=soc, tr=tr):
            return aoc.validate(parsed, pid, soc, tr, plos_for_aoc)

        llm_cfg = {"max_tokens_independent": 24000, "response_format": "json_object"}
        cur_msgs = list(msgs)
        parsed = None
        res = None
        for attempt in range(3):
            res = orc.chat(
                JUDGE_MODEL,
                cur_msgs,
                budget,
                temperature=0.0,
                max_tokens=llm_cfg["max_tokens_independent"],
                response_format="json_object",
                cache_dir=cache_dir,
                cache_salt=f"top_{top_code}|{soc}|a{attempt}",
                record_extra={"top_code": top_code, "soc": soc, "attempt": attempt},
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
                return idx, p, tr, res, None, errs
        return idx, p, tr, res, parsed, []

    with ThreadPoolExecutor(max_workers=8) as ex:
        for idx, p, tr, res, parsed, errs in ex.map(judge_one, todo_panel):
            soc = p["onetsoc_code"]
            if not parsed:
                failures.append({"soc": soc, "errors": errs, "response_id": res.get("response_id") if res else ""})
                print(f"  [{idx}/{len(panel)}] {soc} FAILED: {errs[:3]}")
                continue
            u = res.get("usage") or {}
            meta = {"condition": "TOP_pooled_PLOs_AOC", "mode": "main", "draw": 1, "temperature": 0.0, "response_id": res.get("response_id", "")}
            by_id = {str(it["item_id"]): it for it in parsed["items"]}
            rows = [aoc.build_row(pid, soc, titles[soc], t, by_id[t["task_id"]], cfg_stub, meta) for t in tr]
            lab = collections.Counter(r["validated_classification"] for r in rows)
            down = sum(1 for r in rows if r["downgraded_by_validator"] == "Y")
            SC.append({
                "run_id": cfg_stub["run_id"],
                "top_code": top_code,
                "onetsoc_code": soc,
                "occupation_title": titles[soc],
                "is_negative_control": "Y" if soc in CONTROLS else "N",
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
                "model": JUDGE_MODEL,
                "prompt_version": cfg_stub["prompt_version"],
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
            print(f"  [{idx}/{len(panel)}] {soc} {titles[soc][:38]:38} | pos={lab['direct']+lab['partial']:2d}/{len(tr):2d} (D={lab['direct']}, P={lab['partial']}, down={down}) | ${float(res.get('cost_usd') or 0):.5f}")

    if failures:
        (outdir / "validation_failures.json").write_text(json.dumps(failures, indent=2), encoding="utf-8")
    return J, SC


def build_analysis_and_report(top_data: dict, soc_rankings: list[dict], panel: list[dict],
                              judgments: list[dict], scores: list[dict], best_emb_matches: list[dict],
                              lma_bench: dict, outdir: Path, report_path: Path):
    top_code = top_data["top_code"]
    top_title = top_data["top_title"]
    plo_meta = {u["objective_id"]: u for u in top_data["unique_plos"]}
    rank_map = {r["onetsoc_code"]: r for r in soc_rankings}

    # LMA SOC sets (post-hoc benchmark)
    cvml_2026_soc6 = sorted({s for r in lma_bench["cvml_2026"] for s in (r.get("soc_codes") or [])})
    cvml_all_soc6 = sorted({s for r in lma_bench["cvml_all"] for s in (r.get("soc_codes") or [])})

    # Compute deterministic coverage per judged SOC
    by_soc = collections.defaultdict(list)
    for j in judgments:
        by_soc[j["onetsoc_code"]].append(j)

    panel_map = {p["onetsoc_code"]: p for p in panel}
    cov_rows = []
    matched_evidence = []
    for p in panel:
        soc = p["onetsoc_code"]
        rows = by_soc[soc]
        den = sum(float(r["task_importance"]) for r in rows)
        num = sum(float(r["task_importance"]) * float(r["credit"]) for r in rows)
        w_cov = num / den if den else 0.0
        u_cov = sum(float(r["credit"]) for r in rows) / len(rows) if rows else 0.0
        direct_only = sum(float(r["task_importance"]) * (1.0 if r["validated_classification"] == "direct" else 0.0) for r in rows) / den if den else 0.0
        n_dir = sum(1 for r in rows if r["validated_classification"] == "direct")
        n_par = sum(1 for r in rows if r["validated_classification"] == "partial")
        n_sk = sum(1 for r in rows if r["validated_classification"] == "supporting_knowledge")
        n_top = sum(1 for r in rows if r["validated_classification"] == "topical_similarity")
        n_unc = sum(1 for r in rows if r["validated_classification"] == "uncertain")
        n_non = sum(1 for r in rows if r["validated_classification"] == "none")

        citing_plos = set()
        citing_colleges = set()
        for r in rows:
            if r["validated_classification"] in POSITIVE:
                pids = [x for x in (r.get("supporting_plo_ids") or "").split("|") if x]
                for pid in pids:
                    citing_plos.add(pid)
                    if pid in plo_meta:
                        for c in plo_meta[pid]["colleges"].split("; "):
                            if c:
                                citing_colleges.add(c)
                matched_evidence.append({
                    "onetsoc_code": soc,
                    "soc6": soc[:7],
                    "occupation_title": r["occupation_title"],
                    "in_cvml_2026_lma": "Y" if soc[:7] in cvml_2026_soc6 else "N",
                    "task_id": r["task_id"],
                    "task_importance": r["task_importance"],
                    "task_text": r["task_text"],
                    "validated_classification": r["validated_classification"],
                    "credit": r["credit"],
                    "supporting_plo_ids": r["supporting_plo_ids"],
                    "n_supporting_colleges": len({c for pid in pids if pid in plo_meta for c in plo_meta[pid]["colleges"].split("; ") if c}),
                    "supporting_colleges": "; ".join(sorted({c for pid in pids if pid in plo_meta for c in plo_meta[pid]["colleges"].split("; ") if c})),
                    "evidence_quote": r["evidence_quote"],
                    "explanation": r["explanation"],
                })

        cov_rows.append({
            "onetsoc_code": soc,
            "soc6": soc[:7],
            "occupation_title": p["title"],
            "is_negative_control": p["is_negative_control"],
            "in_cvml_2026_lma": "Y" if soc[:7] in cvml_2026_soc6 else "N",
            "in_cvml_any_lma": "Y" if soc[:7] in cvml_all_soc6 else "N",
            "selection_reason": p["selection_reason"],
            "retrieval_rank_plo_max": p["rank_mean_plo_max"],
            "retrieval_rank_task_best": p["rank_mean_task_best"],
            "mean_plo_max_sim": p["mean_plo_max_sim"],
            "mean_task_best_sim": p["mean_task_best_sim"],
            "top5_plo_mean_sim": p["top5_plo_mean_sim"],
            "n_tasks": len(rows),
            "n_direct": n_dir,
            "n_partial": n_par,
            "n_positive": n_dir + n_par,
            "n_supporting_knowledge": n_sk,
            "n_topical_similarity": n_top,
            "n_none": n_non,
            "n_uncertain": n_unc,
            "weighted_task_coverage": round(w_cov, 6),
            "unweighted_task_coverage": round(u_cov, 6),
            "direct_only_weighted_coverage": round(direct_only, 6),
            "n_distinct_plos_matched": len(citing_plos),
            "n_distinct_colleges_matched": len(citing_colleges),
            "pct_unique_plos_supporting": round(len(citing_plos) / len(top_data["unique_plos"]), 4),
        })

    cov_rows.sort(key=lambda r: (-r["weighted_task_coverage"], -r["n_positive"], r["retrieval_rank_plo_max"]))
    wr_csv(outdir / "soc_task_coverage_results.csv", cov_rows)
    wr_csv(outdir / "matched_evidence.csv", matched_evidence)

    # Program-by-program support breakdown (which colleges/programs match which SOCs via their PLOs)
    prog_soc_rows = []
    # Map objective_id -> list of positive (soc, task_id, credit)
    plo_pos = collections.defaultdict(list)
    for me in matched_evidence:
        for pid in me["supporting_plo_ids"].split("|"):
            if pid:
                plo_pos[pid].append((me["onetsoc_code"], me["task_id"], float(me["credit"])))

    # Map (college, program_key) -> set of objective_ids
    prog_to_pids = collections.defaultdict(set)
    for prov in top_data["plo_provenance"]:
        prog_to_pids[(prov["college"], prov["program_key"])].add(prov["objective_id"])

    for pr in top_data["programs"]:
        pids = prog_to_pids[(pr["college"], pr["program_key"])]
        soc_hits = collections.defaultdict(set)
        for pid in pids:
            for soc, tid, cred in plo_pos.get(pid, []):
                soc_hits[soc].add(tid)
        top_socs_str = "; ".join(f"{s}({len(tids)})" for s, tids in sorted(soc_hits.items(), key=lambda x: (-len(x[1]), x[0]))[:5])
        prog_soc_rows.append({
            "college": pr["college"],
            "coci_control_numbers": pr["coci_control_numbers"],
            "program_title": pr["catalog_title"],
            "award": pr["award"],
            "n_plos": pr["n_plos"],
            "n_plos_matching_any_task": sum(1 for pid in pids if pid in plo_pos),
            "top_supported_socs": top_socs_str,
        })
    wr_csv(outdir / "program_support_summary.csv", prog_soc_rows)

    # LMA benchmark comparison table (across ALL 6-digit SOCs in 2026 CVML LMAs + top judged SOCs)
    lma_comp = []
    cov_by_soc6 = collections.defaultdict(list)
    for r in cov_rows:
        cov_by_soc6[r["soc6"]].append(r)

    # Check where every 2026 CVML LMA SOC landed in retrieval and judging
    for s6 in cvml_2026_soc6:
        # find all 8-digit O*NET variants in rank_map
        variants = sorted([r for r in soc_rankings if r["soc6"] == s6], key=lambda x: x["rank_mean_plo_max"])
        for v in variants:
            cov_r = next((x for x in cov_rows if x["onetsoc_code"] == v["onetsoc_code"]), None)
            lma_comp.append({
                "soc6": s6,
                "onetsoc_code": v["onetsoc_code"],
                "title": v["title"],
                "in_cvml_2026_lma": "Y",
                "rank_mean_plo_max": v["rank_mean_plo_max"],
                "rank_mean_task_best": v["rank_mean_task_best"],
                "rank_top5_plo": v["rank_top5_plo"],
                "rank_title_only": v["rank_title_only"],
                "judged_in_panel": "Y" if cov_r else "N",
                "weighted_task_coverage": cov_r["weighted_task_coverage"] if cov_r else "not_judged",
                "n_positive_tasks": cov_r["n_positive"] if cov_r else "not_judged",
                "n_tasks": v["n_core_tasks"],
            })
    wr_csv(outdir / "lma_benchmark_comparison.csv", lma_comp)

    # Summarize spend for this run
    run_id_tag = f"top_{top_code.replace('.', '_')}"
    run_spend = 0.0
    total_spend = 0.0
    if LEDGER.is_file():
        for ln in LEDGER.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            d = json.loads(ln)
            c = float(d.get("cost_usd") or 0.0)
            total_spend += c
            if d.get("run") == run_id_tag:
                run_spend += c

    # Write manifest
    manifest = {
        "run_id": f"run_top_{top_code.replace('.', '_')}",
        "top_code": top_code,
        "top_title": top_title,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "models": {"embedding": EMBEDDING_MODEL, "judge": JUDGE_MODEL},
        "rubric": "pca_aoc_v1.0",
        "catalog_summary": {
            "coci_active_programs": top_data["coci_active_count"],
            "matched_coci_programs": top_data["matched_coci_count"],
            "distinct_catalog_programs_with_plos": len(top_data["programs"]),
            "colleges_represented": len({p["college"] for p in top_data["programs"]}),
            "raw_plo_rows": len(top_data["raw_plos"]),
            "unique_plos_pooled": len(top_data["unique_plos"]),
        },
        "retrieval_summary": {
            "total_onet_socs_ranked": len(soc_rankings),
            "top_5_by_mean_plo_max": [
                {"rank": r["rank_mean_plo_max"], "soc": r["onetsoc_code"], "title": r["title"], "score": r["mean_plo_max_sim"]}
                for r in soc_rankings[:5]
            ],
            "top_5_by_mean_task_best": [
                {"rank": r["rank_mean_task_best"], "soc": r["onetsoc_code"], "title": r["title"], "score": r["mean_task_best_sim"]}
                for r in sorted(soc_rankings, key=lambda x: x["rank_mean_task_best"])[:5]
            ],
        },
        "judged_panel_count": len(panel),
        "lma_benchmark_cvml_2026_soc6": cvml_2026_soc6,
        "lma_benchmark_held_out_from_prompts": True,
        "api_spend_this_run_usd": round(run_spend, 6),
        "api_spend_project_cumulative_usd": round(total_spend, 6),
    }
    (outdir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Build Markdown report
    md = [
        f"# TOP-Level Program-to-SOC Alignment Experiment — TOP {top_code} ({top_title})",
        "",
        f"- **Embedding model:** `{EMBEDDING_MODEL}` · **LLM judge:** `{JUDGE_MODEL}` (`pca_aoc_v1.0`, temperature `0.0`)",
        f"- **Catalog footprint:** **{len(top_data['programs'])}** Active COCI programs across **{len({p['college'] for p in top_data['programs']})} of 15** colleges ({top_data['matched_coci_count']}/{top_data['coci_active_count']} COCI Active control numbers matched; **{len(top_data['raw_plos'])}** PLO rows → **{len(top_data['unique_plos'])}** unique PLOs pooled)",
        f"- **2026 CVML LMA benchmark (held out of all prompts):** `{cvml_2026_soc6}` across {len(lma_bench['cvml_2026'])} regional LMA reports",
        f"- **Run API spend:** `${run_spend:.6f}` (cumulative project ledger: `${total_spend:.6f}`)",
        "",
        "## 1. Embedding Retrieval Rankings (All ~910 O*NET-SOCs, LMA Held Out)",
        "",
        "| Rank (PLO-max) | Rank (Task-best) | Rank (Top-5 PLO) | Rank (Title-only) | O*NET-SOC | Occupation | In 2026 CVML LMA | Mean PLO Max | Mean Task Best | Top-5 PLO Mean |",
        "|---:|---:|---:|---:|---|---|---|---:|---:|---:|",
    ]
    shown = sorted({r["onetsoc_code"] for r in soc_rankings[:12]} | {r["onetsoc_code"] for r in panel if r["is_negative_control"] == "N"} | {r["onetsoc_code"] for r in soc_rankings if r["soc6"] in cvml_2026_soc6})
    for r in sorted([rank_map[s] for s in shown], key=lambda x: min(x["rank_mean_plo_max"], x["rank_mean_task_best"])):
        in_lma = "YES" if r["soc6"] in cvml_2026_soc6 else "no"
        md.append(f"| {r['rank_mean_plo_max']} | {r['rank_mean_task_best']} | {r['rank_top5_plo']} | {r['rank_title_only']} | {r['onetsoc_code']} | {r['title']} | {in_lma} | {r['mean_plo_max_sim']:.4f} | {r['mean_task_best_sim']:.4f} | {r['top5_plo_mean_sim']:.4f} |")

    md += [
        "",
        "## 2. LLM AOC Task Coverage Results (Judged Panel, Sorted by Weighted Task Coverage)",
        "",
        "| Coverage Rank | O*NET-SOC | Occupation | 2026 CVML LMA | Control | Retr. Rank (PLO / Task) | Tasks | Direct | Partial | Positives | Weighted Coverage | Unweighted Coverage | Direct-Only | Supporting PLOs | Colleges |",
        "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for idx, r in enumerate(cov_rows, 1):
        md.append(
            f"| {idx} | {r['onetsoc_code']} | {r['occupation_title']} | {r['in_cvml_2026_lma']} | {r['is_negative_control']} | "
            f"#{r['retrieval_rank_plo_max']} / #{r['retrieval_rank_task_best']} | {r['n_tasks']} | {r['n_direct']} | {r['n_partial']} | "
            f"{r['n_positive']} | {r['weighted_task_coverage']*100:.1f}% | {r['unweighted_task_coverage']*100:.1f}% | "
            f"{r['direct_only_weighted_coverage']*100:.1f}% | {r['n_distinct_plos_matched']}/{len(top_data['unique_plos'])} | {r['n_distinct_colleges_matched']} |"
        )

    md += [
        "",
        "## 3. Sample Matched Tasks & Verbatim PLO Evidence",
        "",
    ]
    for r in cov_rows:
        if r["n_positive"] == 0:
            continue
        soc = r["onetsoc_code"]
        md.append(f"### {soc} — {r['occupation_title']} ({r['weighted_task_coverage']*100:.1f}% weighted, {r['n_positive']}/{r['n_tasks']} positive)")
        soc_ev = [e for e in matched_evidence if e["onetsoc_code"] == soc]
        for e in sorted(soc_ev, key=lambda x: (-float(x["credit"]), -float(x["task_importance"])))[:8]:
            md.append(f"- **[{e['validated_classification']}] Task {e['task_id']}** (IM={e['task_importance']}): *{e['task_text']}*")
            md.append(f"  - Supporting `{e['supporting_plo_ids']}` ({e['n_supporting_colleges']} colleges: {e['supporting_colleges']}): `\"{e['evidence_quote']}\"`")
        md.append("")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(md), encoding="utf-8")

    # Simple clean HTML report too
    html_path = report_path.with_suffix(".html")
    rows_html = "\n".join(
        f"<tr><td>{i}</td><td><code>{html.escape(r['onetsoc_code'])}</code></td><td>{html.escape(r['occupation_title'])}</td>"
        f"<td>{'<b>YES</b>' if r['in_cvml_2026_lma']=='Y' else 'no'}</td>"
        f"<td>{r['retrieval_rank_plo_max']} / {r['retrieval_rank_task_best']}</td>"
        f"<td>{r['n_tasks']}</td><td>{r['n_direct']}</td><td>{r['n_partial']}</td><td><b>{r['n_positive']}</b></td>"
        f"<td><b>{r['weighted_task_coverage']*100:.1f}%</b></td><td>{r['n_distinct_plos_matched']}</td><td>{r['n_distinct_colleges_matched']}</td></tr>"
        for i, r in enumerate(cov_rows, 1)
    )
    html_doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>TOP {html.escape(top_code)} ({html.escape(top_title)}) — Program-to-SOC Alignment</title>
<style>body{{font:14px/1.5 system-ui,sans-serif;max-width:1200px;margin:24px auto;color:#1c2430}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin:14px 0}}
th,td{{border:1px solid #d7dbe0;padding:6px 8px;text-align:left}}th{{background:#eef2f7}}</style>
</head><body>
<h1>TOP {html.escape(top_code)} — {html.escape(top_title)}</h1>
<p>Pooled <b>{len(top_data['unique_plos'])}</b> unique PLOs from <b>{len(top_data['programs'])}</b> Active COCI programs across <b>{len({p['college'] for p in top_data['programs']})}</b> colleges.
Models: <code>{EMBEDDING_MODEL}</code> + <code>{JUDGE_MODEL}</code> (<code>pca_aoc_v1.0</code>). 2026 CVML LMA SOCs (held out): <code>{html.escape(', '.join(cvml_2026_soc6))}</code>.</p>
<table><thead><tr><th>#</th><th>SOC</th><th>Occupation</th><th>2026 LMA</th><th>Retr Rank (PLO/Task)</th><th>Tasks</th><th>Direct</th><th>Partial</th><th>Pos</th><th>Weighted Cov</th><th>PLOs</th><th>Colleges</th></tr></thead>
<tbody>{rows_html}</tbody></table>
</body></html>"""
    html_path.write_text(html_doc, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", required=True, help="4+2 TOP code, e.g. 0956.50")
    ap.add_argument("--top-k-judge", type=int, default=8, help="top K per retrieval metric to judge")
    ap.add_argument("--extra-socs", default="", help="comma-separated extra 6-digit or 8-digit SOCs for post-hoc benchmark check")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()

    execute = bool(args.execute) and not bool(args.dry_run)
    slug = args.top.replace(".", "_")
    outdir = ROOT / "outputs" / f"run_top_{slug}"
    outdir.mkdir(parents=True, exist_ok=True)
    report_path = ROOT / "reports" / f"top_{slug}_alignment_report.md"

    orc.init_credentials(str(ROOT))
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    budget = orc.Budget(str(LEDGER), cfg["budget"]["max_run_cost_usd"])

    top_data = extract_top_programs_and_plos(args.top)
    wr_csv(outdir / "top_programs.csv", top_data["programs"])
    wr_csv(outdir / "top_unique_plos.csv", top_data["unique_plos"])
    wr_csv(outdir / "top_plo_provenance.csv", top_data["plo_provenance"])
    wr_csv(outdir / "top_missing_coci_programs.csv", top_data["missing_coci"])

    print(f"TOP {args.top} ({top_data['top_title']}): {len(top_data['programs'])} programs across "
          f"{len({p['college'] for p in top_data['programs']})} colleges | "
          f"{len(top_data['raw_plos'])} raw PLOs -> {len(top_data['unique_plos'])} unique PLOs")

    lma_bench = load_lma_benchmark(args.top)
    soc_rankings, tasks, best_emb_matches = run_retrieval(top_data, outdir, budget, execute, args.top_k_judge)
    if not execute:
        # Estimate judge cost on placeholder ~12 SOCs * 20 tasks
        est_j_in = (12 * 6000) / 1e6 * orc.price_for(JUDGE_MODEL, "input")
        est_j_out = (12 * 20 * 220) / 1e6 * orc.price_for(JUDGE_MODEL, "output")
        print(f"  [dry-run] estimated judge cost after retrieval (~12 SOCs): ~${est_j_in + est_j_out:.4f}")
        return 0

    extra = [x.strip() for x in args.extra_socs.split(",") if x.strip()]
    panel = select_judged_panel(soc_rankings, args.top_k_judge, lma_bench, extra_socs=extra)
    wr_csv(outdir / "judged_soc_panel.csv", panel)
    print(f"\nJudged panel ({len(panel)} SOCs):")
    for p in panel:
        print(f"  {p['onetsoc_code']} | rk_plo=#{p['rank_mean_plo_max']:3d} rk_task=#{p['rank_mean_task_best']:3d} | {p['selection_reason']:38} | {p['title']}")

    judgments, scores = run_judging(top_data, panel, tasks, outdir, budget, execute)
    build_analysis_and_report(top_data, soc_rankings, panel, judgments, scores, best_emb_matches, lma_bench, outdir, report_path)
    print(f"\nDone. Report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
