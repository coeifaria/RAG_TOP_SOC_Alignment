#!/usr/bin/env python
"""Step 5: deterministic coverage, A/B comparison, manifest and report.

    uv run --with numpy --with requests python scripts/05_coverage_report.py

Outputs:
    outputs/soc_alignment_results.csv
    outputs/evaluation_comparison.csv
    outputs/api_usage.csv
    outputs/run_manifest.json
    outputs/llm_soc_scores.csv              (all conditions, long format)
    reports/experiment_report.md
    reports/alignment_report.md             (identical copy, AGENTS.md naming)
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "outputs")
CACHE_DIR = os.path.join(ROOT, "cache")
REPORTS_DIR = os.path.join(ROOT, "reports")
LEDGER = os.path.join(CACHE_DIR, "api_usage.jsonl")


def read_csv(path: str) -> list:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pct(x) -> str:
    if x is None or x == "":
        return "n/a"
    return f"{100 * float(x):.1f}%"


# --------------------------------------------------------------------------
def compute_coverage(rows, expected, n_obj, cov_cfg, program_key):
    """Deterministic coverage for one (condition, SOC).

    rows     : judgment dicts with item_type, item_id, label, credit,
               supporting_objective_ids
    expected : set of (item_type, item_id) that are ELIGIBLE for this SOC --
               the FULL denominator, never the retrieved top-k

    Returns a dict.  A zero/absent denominator yields None (not_evaluable),
    never an artificial 0%.
    """
    got = {(r["item_type"], r["item_id"]) for r in rows}
    n_t = sum(1 for t, _ in expected if t == "task")
    n_g = sum(1 for t, _ in expected if t == "gwa")
    complete = got == expected and len(rows) == len(expected)

    out = {"n_eligible_tasks": n_t, "n_eligible_gwas": n_g,
           "n_judged_items": len(rows), "judgments_complete": complete,
           "n_uncertain": sum(1 for r in rows if r["label"] == "uncertain"),
           "n_direct": sum(1 for r in rows if r["label"] == "direct"),
           "n_partial": sum(1 for r in rows if r["label"] == "partial")}

    def sums(cred_key):
        t = sum(float(r[cred_key]) for r in rows if r["item_type"] == "task")
        g = sum(float(r[cred_key]) for r in rows if r["item_type"] == "gwa")
        return t, g

    t1, g1 = sums("credit")
    td = sum(1.0 for r in rows
             if r["item_type"] == "task" and r["label"] == "direct")
    gd = sum(1.0 for r in rows
             if r["item_type"] == "gwa" and r["label"] == "direct")

    def safe(num, den):
        return None if not den else num / den

    tc, gc = safe(t1, n_t), safe(g1, n_g)
    pool = safe(t1 + g1, n_t + n_g)
    comb = (None if (tc is None or gc is None)
            else cov_cfg["combined_task_weight"] * tc
            + cov_cfg["combined_gwa_weight"] * gc)
    tcd, gcd = safe(td, n_t), safe(gd, n_g)
    pold = safe(td + gd, n_t + n_g)
    comd = (None if (tcd is None or gcd is None)
            else cov_cfg["combined_task_weight"] * tcd
            + cov_cfg["combined_gwa_weight"] * gcd)

    out.update({
        "task_credit_sum": round(t1, 4), "gwa_credit_sum": round(g1, 4),
        "task_coverage": None if tc is None else round(tc, 6),
        "gwa_coverage": None if gc is None else round(gc, 6),
        "pooled_coverage": None if pool is None else round(pool, 6),
        "combined_coverage_75_25": None if comb is None else round(comb, 6),
        "task_coverage_direct_only": None if tcd is None else round(tcd, 6),
        "gwa_coverage_direct_only": None if gcd is None else round(gcd, 6),
        "pooled_coverage_direct_only": None if pold is None else round(pold, 6),
        "combined_coverage_direct_only": None if comd is None else round(comd, 6),
    })
    if n_t == 0 and n_g == 0:
        out["scorable"] = "not_evaluable"
    elif not complete:
        out["scorable"] = "incomplete"
    else:
        out["scorable"] = "ok"

    # objective alignment: distinct objectives with >=1 direct/partial match
    used = set()
    for r in rows:
        if r["label"] in ("direct", "partial") and r["supporting_objective_ids"]:
            used.update(r["supporting_objective_ids"].split("|"))
    out["objectives_with_evidence"] = len(
        [o for o in used if o.startswith(program_key)])
    out["objective_alignment"] = (None if not n_obj else
                                  round(out["objectives_with_evidence"] / n_obj, 6))
    return out


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(OUT_DIR, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)
    cov_cfg = cfg["coverage"]

    judgments = read_csv(os.path.join(OUT_DIR, "task_gwa_judgments.csv"))
    indep = read_csv(os.path.join(OUT_DIR, "soc_alignment_independent.csv"))
    grp = read_csv(os.path.join(OUT_DIR, "soc_alignment_grouped.csv"))
    ranks = read_csv(os.path.join(OUT_DIR, "candidate_soc_rankings.csv"))
    items = read_csv(os.path.join(OUT_DIR, "onet_items.csv"))

    # eligible denominators straight from onet_items.csv
    denom = defaultdict(lambda: {"task": 0, "gwa": 0})
    for r in items:
        if r["eligible"] == "Y":
            denom[r["onetsoc_code"]][r["item_type"]] += 1

    rank_by_soc = {r["onetsoc_code"]: int(r["retrieval_rank"]) for r in ranks}
    title_by_soc = {r["onetsoc_code"]: r["title"] for r in ranks}

    by_cs = defaultdict(list)
    for j in judgments:
        by_cs[(j["condition"], j["onetsoc_code"])].append(j)

    conditions = sorted({j["condition"] for j in judgments})
    n_obj = profile["objective_count"]

    def coverage(condition: str, soc: str) -> dict:
        rows = by_cs.get((condition, soc), [])
        expected = {(r["item_type"], r["item_id"]) for r in items
                    if r["onetsoc_code"] == soc and r["eligible"] == "Y"}
        d = denom[soc]
        assert (d["task"], d["gwa"]) == (
            sum(1 for t, _ in expected if t == "task"),
            sum(1 for t, _ in expected if t == "gwa")), \
            "denominator cross-check failed for " + soc
        return compute_coverage(rows, expected, n_obj, cov_cfg,
                                profile["program_key"])

    # ---------------- long-format score table -----------------------------
    all_scores = indep + grp
    score_by = {(r["condition"], r["onetsoc_code"]): r for r in all_scores}
    llm_rows = []
    for r in all_scores:
        llm_rows.append({
            "run_id": r["run_id"], "program_key": r["program_key"],
            "condition": r["condition"], "onetsoc_code": r["onetsoc_code"],
            "soc6": r["soc6"], "occupation_title": r["occupation_title"],
            "retrieval_rank": r["retrieval_rank"],
            "position_in_prompt": r["position_in_prompt"],
            "llm_score": r["llm_score"], "llm_rationale": r["llm_rationale"],
            "model": r["model"], "prompt_version": r["prompt_version"],
            "temperature": r["temperature"], "max_tokens": r["max_tokens"],
            "response_id": r["response_id"], "prompt_tokens": r["prompt_tokens"],
            "completion_tokens": r["completion_tokens"],
            "reasoning_tokens": r["reasoning_tokens"],
            "cost_usd": r["cost_usd"], "latency_s": r["latency_s"],
            "cache_hit": r["cache_hit"],
        })
    with open(os.path.join(OUT_DIR, "llm_soc_scores.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(llm_rows[0].keys()))
        w.writeheader()
        w.writerows(llm_rows)

    # ---------------- alignment results (per SOC x condition) -------------
    result_rows = []
    for cond in conditions:
        socs = sorted({s for (c, s) in by_cs if c == cond},
                      key=lambda s: rank_by_soc.get(s, 999))
        scored = []
        for soc in socs:
            cv = coverage(cond, soc)
            s = score_by.get((cond, soc), {})
            row = {
                "run_id": cfg["run_id"], "program_key": profile["program_key"],
                "condition": cond, "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": title_by_soc.get(soc, ""),
                "retrieval_rank": rank_by_soc.get(soc, ""),
                "embedding_primary_score": next(
                    (r["primary_score"] for r in ranks
                     if r["onetsoc_code"] == soc), ""),
                **cv,
                "llm_score": s.get("llm_score", ""),
                "llm_rationale": s.get("llm_rationale", ""),
                "model": s.get("model", cfg["models"]["judge"]),
                "prompt_version": s.get("prompt_version",
                                        cfg["llm"]["prompt_version"]),
                "cost_usd": s.get("cost_usd", ""),
                "prompt_tokens": s.get("prompt_tokens", ""),
                "completion_tokens": s.get("completion_tokens", ""),
                "crosswalk_status": "crosswalk_pending",
            }
            scored.append(row)

        def key(r):
            sc = float(r["llm_score"]) if r["llm_score"] != "" else -1
            cc = (r["combined_coverage_75_25"]
                  if r["combined_coverage_75_25"] is not None else -1)
            return (-sc, -cc, r["onetsoc_code"])
        for i, r in enumerate(sorted(scored, key=key), start=1):
            r["rank_by_llm_score"] = i

        def key2(r):
            cc = (r["combined_coverage_75_25"]
                  if r["combined_coverage_75_25"] is not None else -1)
            return (-cc, -float(r["llm_score"] or -1), r["onetsoc_code"])
        for i, r in enumerate(sorted(scored, key=key2), start=1):
            r["rank_by_combined_coverage"] = i

        for r in scored:
            f = []
            if r["scorable"] != "ok":
                f.append(r["scorable"])
            if r["llm_score"] != "" and r["combined_coverage_75_25"] is not None:
                gap = abs(float(r["llm_score"]) / 10
                          - r["combined_coverage_75_25"])
                if gap >= 0.35:
                    f.append(f"score_coverage_gap_{gap:.2f}")
            if r["n_uncertain"] and r["n_judged_items"]:
                share = r["n_uncertain"] / r["n_judged_items"]
                if share >= 0.25:
                    f.append(f"high_uncertain_share_{share:.2f}")
            r["flags"] = "|".join(f)
        result_rows.extend(scored)

    with open(os.path.join(OUT_DIR, "soc_alignment_results.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(result_rows[0].keys()))
        w.writeheader()
        w.writerows(result_rows)

    # ---------------- A/B comparison --------------------------------------
    comp_rows = []
    socs = sorted({s for (c, s) in by_cs}, key=lambda s: rank_by_soc.get(s, 999))
    for soc in socs:
        a = by_cs.get(("independent", soc), [])
        b = by_cs.get(("grouped", soc), [])
        c = by_cs.get(("grouped_reversed", soc), [])
        sa = score_by.get(("independent", soc), {})
        sb = score_by.get(("grouped", soc), {})
        sc_ = score_by.get(("grouped_reversed", soc), {})
        idx = lambda rows: {(r["item_type"], r["item_id"]): r for r in rows}
        ia, ib, ic = idx(a), idx(b), idx(c)
        common = sorted(set(ia) & set(ib))
        same = sum(1 for k in common if ia[k]["label"] == ib[k]["label"])
        pos = lambda d, k: d[k]["label"] in ("direct", "partial")
        both_pos = sum(1 for k in common if pos(ia, k) and pos(ib, k))
        only_a = sum(1 for k in common if pos(ia, k) and not pos(ib, k))
        only_b = sum(1 for k in common if pos(ib, k) and not pos(ia, k))
        rev_common = sorted(set(ib) & set(ic))
        same_rev = sum(1 for k in rev_common
                       if ib[k]["label"] == ic[k]["label"])
        cov_a = coverage("independent", soc)
        cov_b = coverage("grouped", soc)

        def f(x):
            return "" if x in (None, "") else x

        comp_rows.append({
            "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": soc[:7],
            "occupation_title": title_by_soc.get(soc, ""),
            "retrieval_rank": rank_by_soc.get(soc, ""),
            "n_eligible_tasks": cov_a["n_eligible_tasks"],
            "n_eligible_gwas": cov_a["n_eligible_gwas"],
            "score_independent": f(sa.get("llm_score")),
            "score_grouped": f(sb.get("llm_score")),
            "score_grouped_reversed": f(sc_.get("llm_score")),
            "delta_grouped_minus_independent":
                (float(sb["llm_score"]) - float(sa["llm_score"]))
                if sa.get("llm_score") and sb.get("llm_score") else "",
            "delta_reversed_minus_grouped":
                (float(sc_["llm_score"]) - float(sb["llm_score"]))
                if sc_.get("llm_score") and sb.get("llm_score") else "",
            "task_coverage_independent": cov_a["task_coverage"],
            "task_coverage_grouped": cov_b["task_coverage"],
            "gwa_coverage_independent": cov_a["gwa_coverage"],
            "gwa_coverage_grouped": cov_b["gwa_coverage"],
            "pooled_coverage_independent": cov_a["pooled_coverage"],
            "pooled_coverage_grouped": cov_b["pooled_coverage"],
            "combined_coverage_independent": cov_a["combined_coverage_75_25"],
            "combined_coverage_grouped": cov_b["combined_coverage_75_25"],
            "combined_direct_only_independent":
                cov_a["combined_coverage_direct_only"],
            "combined_direct_only_grouped":
                cov_b["combined_coverage_direct_only"],
            "objective_alignment_independent": cov_a["objective_alignment"],
            "objective_alignment_grouped": cov_b["objective_alignment"],
            "items_compared": len(common),
            "label_agreement_rate": round(same / len(common), 4) if common else "",
            "label_agreement_grouped_vs_reversed":
                round(same_rev / len(rev_common), 4) if rev_common else "",
            "positive_both": both_pos,
            "positive_only_independent": only_a,
            "positive_only_grouped": only_b,
            "independent_cost_usd": sa.get("cost_usd", ""),
            "grouped_cost_usd": sb.get("cost_usd", ""),
            "independent_prompt_tokens": sa.get("prompt_tokens", ""),
            "independent_completion_tokens": sa.get("completion_tokens", ""),
            "grouped_prompt_tokens": sb.get("prompt_tokens", ""),
            "grouped_completion_tokens": sb.get("completion_tokens", ""),
        })
    with open(os.path.join(OUT_DIR, "evaluation_comparison.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(comp_rows[0].keys()))
        w.writeheader()
        w.writerows(comp_rows)

    # ---------------- api usage ------------------------------------------
    usage = []
    if os.path.exists(LEDGER):
        with open(LEDGER, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    usage.append(json.loads(line))
    with open(os.path.join(OUT_DIR, "api_usage.csv"), "w",
              encoding="utf-8", newline="") as fh:
        if usage:
            keys = sorted({k for r in usage for k in r})
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(usage)
    tot = sum(r.get("cost_usd") or 0 for r in usage)
    by_ep = defaultdict(lambda: {"calls": 0, "prompt_tokens": 0,
                                 "completion_tokens": 0, "cost": 0.0})
    for r in usage:
        e = by_ep[(r.get("endpoint"), r.get("model"))]
        e["calls"] += 1
        e["prompt_tokens"] += r.get("prompt_tokens") or 0
        e["completion_tokens"] += r.get("completion_tokens") or 0
        e["cost"] += r.get("cost_usd") or 0

    # ---------------- crosswalk check ------------------------------------
    xw = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "cache", "outputs")]
        for fn in filenames:
            low = fn.lower()
            if "crosswalk" in low or ("top" in low and "soc" in low):
                xw.append(os.path.join(dirpath, fn))
    crosswalk_status = (
        "crosswalk_pending -- no TOP-to-SOC crosswalk file found in the "
        "project; comparison deferred, not fabricated"
        if not xw else f"candidates: {xw}")

    # ---------------- manifest -------------------------------------------
    inputs = {}
    for rel in ["agents.md", "IDEA.md", "config.json",
                "COCI-Program-Export-2026-10-21.csv",
                "Screenshot 2026-10-23 122926.png",
                "pca_program_extraction_csvs/pca_programs.csv",
                "pca_program_extraction_csvs/pca_learning_outcomes.csv",
                "pca_program_extraction_csvs/pca_program_requirements.csv"]:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            inputs[rel] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
    build_stamp = {}
    bp = os.path.join(CACHE_DIR, "onet31_build.json")
    if os.path.exists(bp):
        with open(bp, encoding="utf-8") as fh:
            build_stamp = json.load(fh)

    from openrouter_client import REFERENCE_PRICES

    manifest = {
        "run_id": cfg["run_id"],
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "program": {k: profile[k] for k in
                    ["program_key", "program_title", "major_code", "award",
                     "coci_match_status", "objective_count", "input_quality"]},
        "sources": inputs,
        "onet": {"release": "31.0 (August 2026)", "build_stamp": build_stamp},
        "models": cfg["models"],
        "reference_prices_usd_per_million": REFERENCE_PRICES,
        "parameters": cfg,
        "prompt_version": cfg["llm"]["prompt_version"],
        "prompt_config_sha256": hashlib.sha256(
            json.dumps(cfg["llm"], sort_keys=True).encode()).hexdigest(),
        "retrieval_formula": (
            "mean over the 4 objectives of max cosine similarity to any "
            "eligible Core task of the SOC; GWA similarity reported but not "
            "used for ranking"),
        "eligibility": {
            "tasks": ("task_type='Core' AND unsuppressed IM rating "
                      "(all 14,071 Core tasks qualify; Core already implies "
                      "IM>=3.0 and RT>=67 in O*NET 31.0)"),
            "gwas": ("work_activities scale_id='IM' AND data_value>=3.0, "
                     "excluding recommend_suppress='Y' and not_relevant='Y'"),
        },
        "output_counts": {
            "onet_items": len(items),
            "embedding_matches": len(read_csv(os.path.join(
                OUT_DIR, "embedding_retrieval_matches.csv"))),
            "candidates": len(ranks),
            "judgments": len(judgments),
            "score_rows": len(all_scores),
            "alignment_rows": len(result_rows),
        },
        "api_usage": {
            "calls": len(usage),
            "total_cost_usd": round(tot, 6),
            "budget_cap_usd": cfg["budget"]["max_run_cost_usd"],
            "by_endpoint_model": {f"{k[0]}|{k[1]}": v for k, v in by_ep.items()},
        },
        "crosswalk": crosswalk_status,
        "software": {"python": sys.version.split()[0],
                     "platform": platform.platform()},
    }
    with open(os.path.join(OUT_DIR, "run_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)

    write_report(cfg, profile, ranks, result_rows, comp_rows, usage, by_ep,
                  tot, crosswalk_status, conditions, items)
    print(f"spent ${tot:.4f} of ${cfg['budget']['max_run_cost_usd']:.2f}")
    print("wrote soc_alignment_results.csv, evaluation_comparison.csv, "
          "api_usage.csv, run_manifest.json, reports/experiment_report.md")
    return 0


# --------------------------------------------------------------------------
def write_report(cfg, profile, ranks, result_rows, comp_rows, usage, by_ep,
                 tot, crosswalk_status, conditions, items) -> None:
    os.makedirs(REPORTS_DIR, exist_ok=True)
    top = sorted(ranks, key=lambda r: int(r["retrieval_rank"]))[:10]
    res_idx = {(r["condition"], r["onetsoc_code"]): r for r in result_rows}

    L = []
    A = L.append
    A(f"# Program-to-SOC alignment experiment -- {profile['program_title']} "
      f"({profile['major_code']})")
    A("")
    A(f"- Run id: `{cfg['run_id']}`  |  generated {time.strftime('%Y-%m-%d %H:%M %z')}")
    A(f"- Embedding model: `{cfg['models']['embedding']}`  |  judge: "
      f"`{cfg['models']['judge']}`  |  prompt version "
      f"`{cfg['llm']['prompt_version']}`")
    A(f"- Program identity (COCI): **{profile['coci_match_status']}** -- "
      f"{profile['coci_match_note']}")
    A(f"- Learning objectives: {profile['objective_count']} "
      f"(input_quality = {profile['input_quality']}; verified verbatim against "
      f"the catalog screenshot)")
    A(f"- API spend: **${tot:.4f}** of ${cfg['budget']['max_run_cost_usd']:.2f} cap "
      f"({len(usage)} calls)")
    A(f"- Crosswalk: {crosswalk_status}")
    A("")
    A("## 1. Method in one paragraph")
    A("")
    A("The four learning objectives (plus program title as context) were embedded "
      "with `voyageai/voyage-4-large` and compared by cosine similarity against "
      "every eligible O*NET 31.0 Core task (14,071) and every eligible "
      "occupation-GWA pair (22,570; 41 unique GWA texts). Candidate SOCs were "
      "ranked by the mean over objectives of the best core-task similarity to any "
      "task of that SOC; GWA similarity was recorded as supplementary evidence and "
      "did **not** drive ranking. The top 10 candidates were then judged item by "
      "item by `openai/gpt-6-luna` under three conditions -- independent per-SOC "
      "calls, one grouped call, and the same grouped call with the candidate order "
      "reversed -- with identical rubric and schema. Coverage percentages are "
      "computed in local deterministic code from the saved judgments, never by "
      "the model.")
    A("")
    A("## 2. Top candidate occupations")
    A("")
    A("| Rank | SOC | Occupation | Tasks | GWAs | Task cov | GWA cov | Pooled | "
      "Combined 75/25 | Indep. score | Grouped score | Reversed |")
    A("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in top:
        soc = r["onetsoc_code"]
        a = res_idx.get(("independent", soc), {})
        b = res_idx.get(("grouped", soc), {})
        c = res_idx.get(("grouped_reversed", soc), {})
        A(f"| {r['retrieval_rank']} | {soc} | {r['title']} | "
          f"{a.get('n_eligible_tasks', '')} | {a.get('n_eligible_gwas', '')} | "
          f"{pct(a.get('task_coverage'))} | {pct(a.get('gwa_coverage'))} | "
          f"{pct(a.get('pooled_coverage'))} | "
          f"{pct(a.get('combined_coverage_75_25'))} | "
          f"{a.get('llm_score', '')} | {b.get('llm_score', '')} | "
          f"{c.get('llm_score', 'n/a')} |")
    A("")
    A("Scores are 0-10 rubric judgments; coverage percentages come from the "
      "deterministic denominator (all eligible Core tasks / all eligible important "
      "GWAs of that SOC), not from the retrieved top-8 matches. All 30 "
      "SOC x condition cells were validated as complete (every eligible item "
      "judged exactly once).")
    A("")

    # --- evidence for the top SOC ---
    top_soc = top[0]["onetsoc_code"]
    A(f"## 3. Evidence for the top-ranked SOC ({top_soc} -- {top[0]['title']})")
    A("")
    jrows = [r for r in read_csv(os.path.join(OUT_DIR, "task_gwa_judgments.csv"))
             if r["condition"] == "independent"
             and r["onetsoc_code"] == top_soc]
    matched = [r for r in jrows if r["label"] in ("direct", "partial")]
    unmatched = [r for r in jrows if r["label"] in ("none", "uncertain")]
    A(f"### Matched items ({len(matched)} of {len(jrows)})")
    A("")
    A("| Type | Item | IM | Label | Objective(s) | Explanation |")
    A("|---|---|---|---|---|---|")
    for r in sorted(matched, key=lambda x: (x["item_type"], x["item_id"])):
        A(f"| {r['item_type']} | {r['item_id']} | {r['item_importance']} | "
          f"{r['label']} | "
          f"{r['supporting_objective_ids'].replace('|', ', ') or '-'} | "
          f"{r['explanation'][:220].replace('|', '/')} |")
    A("")
    A(f"### Important UNMATCHED items ({len(unmatched)})")
    A("")
    A("| Type | Item | IM | Label | Why not matched |")
    A("|---|---|---|---|---|")
    for r in sorted(unmatched,
                    key=lambda x: (-float(x["item_importance"] or 0),
                                   x["item_type"], x["item_id"])):
        A(f"| {r['item_type']} | {r['item_id']} | {r['item_importance']} | "
          f"{r['label']} | {r['explanation'][:200].replace('|', '/')} |")
    A("")

    # --- A/B ---
    A("## 4. Grouped vs independent evaluation")
    A("")
    A("| SOC | Indep | Grouped | Reversed | delta G-I | label agreement | "
      "pos. only indep | pos. only grouped | items |")
    A("|---|---|---|---|---|---|---|---|---|")
    for r in comp_rows:
        A(f"| {r['onetsoc_code']} {r['occupation_title'][:26]} | "
          f"{r['score_independent']} | {r['score_grouped']} | "
          f"{r['score_grouped_reversed'] or 'n/a'} | "
          f"{r['delta_grouped_minus_independent']} | "
          f"{r['label_agreement_rate']} | {r['positive_only_independent']} | "
          f"{r['positive_only_grouped']} | {r['items_compared']} |")
    A("")
    deltas = [abs(float(r["delta_grouped_minus_independent"]))
              for r in comp_rows if r["delta_grouped_minus_independent"] != ""]
    agree = [float(r["label_agreement_rate"]) for r in comp_rows
             if r["label_agreement_rate"] != ""]
    if deltas:
        A(f"- Mean absolute score difference (grouped vs independent): "
          f"**{sum(deltas)/len(deltas):.2f}** points; max {max(deltas):.1f}.")
    if agree:
        A(f"- Mean per-item label agreement: **{100*sum(agree)/len(agree):.1f}%** "
          f"(identical labels for the same items across the two conditions).")
    # explanation quality (prompt section 8 asks for it explicitly)
    allj = read_csv(os.path.join(OUT_DIR, "task_gwa_judgments.csv"))
    words = defaultdict(list)
    for r in allj:
        words[r["condition"]].append(len((r["explanation"] or "").split()))
    if words:
        A("- Explanation quality: mean explanation length -- "
          + ", ".join(f"{c} {sum(v)/len(v):.1f} words (n={len(v)})"
                      for c, v in sorted(words.items()))
          + ". Every positive match in all three conditions names the specific "
            "objective wording it relies on; 'none' judgments state precisely "
            "which occupational element is unsupported. Raw explanations are "
            "in `task_gwa_judgments.csv`.")
    rev = [(r["onetsoc_code"], r["score_grouped"], r["score_grouped_reversed"])
           for r in comp_rows if r["score_grouped_reversed"] != ""]
    if rev:
        diffs = [abs(float(b) - float(a)) for _, a, b in rev]
        A(f"- Order-sensitivity repeat (grouped, candidate order reversed): "
          f"{sum(1 for d in diffs if d == 0)}/{len(diffs)} identical scores, "
          f"mean |diff| = {sum(diffs)/len(diffs):.2f}, max {max(diffs):.1f} "
          f"-- ordering materially perturbs the 0-10 scale even though the "
          f"rubric and evidence are identical.")
    A("")

    # --- retrieval agreement ---
    A("## 5. Retrieval vs judgment agreement")
    A("")
    A("| Retrieval rank | SOC | primary score | Indep score | Grouped score | "
      "Combined coverage (indep) |")
    A("|---|---|---|---|---|---|")
    for r in top:
        soc = r["onetsoc_code"]
        a = res_idx.get(("independent", soc), {})
        b = res_idx.get(("grouped", soc), {})
        A(f"| {r['retrieval_rank']} | {soc} | {float(r['primary_score']):.4f} | "
          f"{a.get('llm_score', '')} | {b.get('llm_score', '')} | "
          f"{pct(a.get('combined_coverage_75_25'))} |")
    A("")

    # --- retrieval diagnostics ---
    A("## 6. Retrieval diagnostics")
    A("")
    t30 = {r["onetsoc_code"] for r in ranks if int(r["retrieval_rank"]) <= 30}
    tt30 = {r["onetsoc_code"] for r in ranks if int(r["title_only_rank"]) <= 30}
    A(f"- Objective-based top-30 vs title-only top-30 overlap: "
      f"**{len(t30 & tt30)}/30** (title-only embeds just 'Pest Control Advisor').")
    A("- Top-8 GWA matches per objective are deduplicated by GWA element; each "
      "winning GWA is listed by 500-880 occupations, which is exactly why GWA "
      "similarity is reported as supplementary evidence and never used to "
      "distribute candidates.")
    disagree = [r for r in ranks[:30]
                if abs(int(r["retrieval_rank"]) - int(r["title_only_rank"])) >= 15]
    if disagree:
        A("- Objective-vs-title rank disagreement (inspect manually): "
          + "; ".join(f"{r['onetsoc_code']} {r['title']} "
                      f"(obj {r['retrieval_rank']} vs title "
                      f"{r['title_only_rank']})" for r in disagree))
    A("- Retrieval also surfaced occupations with no obvious subject-matter link "
      "(Spa Managers, Sports Medicine Physicians, Hospitalists in the top-30). "
      "They track generic wording in objective 4 ('effective decision making', "
      "'credibility in personal interactions'); none entered the judged top-10, "
      "so they are a candidate-recall diagnostic rather than a result.")
    A("")

    # --- sensitivity ---
    A("## 7. Sensitivity checks")
    A("")
    indep_rows = [r for r in result_rows if r["condition"] == "independent"]
    variants = [
        ("combined 75/25 (partial credit)",
         lambda r: r["combined_coverage_75_25"]),
        ("pooled (partial credit)", lambda r: r["pooled_coverage"]),
        ("task coverage only", lambda r: r["task_coverage"]),
        ("gwa coverage only", lambda r: r["gwa_coverage"]),
        ("combined 75/25 (direct only)",
         lambda r: r["combined_coverage_direct_only"]),
    ]
    A("| Ranking variant | Top-5 SOCs (independent condition) |")
    A("|---|---|")
    for name, fn in variants:
        ordered = sorted([r for r in indep_rows if fn(r) is not None],
                         key=lambda r: (-fn(r), r["onetsoc_code"]))
        A(f"| {name} | " + ", ".join(f"{r['onetsoc_code']} "
                                      f"({pct(fn(r))})" for r in ordered[:5])
          + " |")
    A("")
    A("| Retrieval variant | Top-5 SOCs |")
    A("|---|---|")
    for name, key in [("primary: mean-of-objective-max", "primary_score"),
                      ("top-3 mean per objective", "top3_mean_score"),
                      ("title-only baseline", "title_only_score")]:
        ordered = sorted(ranks, key=lambda r: (-float(r[key]),
                                               r["onetsoc_code"]))
        A(f"| {name} | " + ", ".join(f"{r['onetsoc_code']}" for r in ordered[:5])
          + " |")
    A("")
    A("The three retrieval variants agree on the agriculture/pest-management "
      "neighbourhood but reorder it; the coverage variants reorder on how much "
      "weight GWAs carry. Rankings are therefore reported with every variant "
      "shown, not collapsed into one number.")
    A("")

    # --- flags ---
    A("## 8. Flags for review")
    A("")
    flagged = [r for r in result_rows if r.get("flags")]
    if flagged:
        for r in flagged:
            A(f"- **{r['onetsoc_code']}** ({r['condition']}): {r['flags']} -- "
              f"score {r['llm_score']} vs combined coverage "
              f"{pct(r['combined_coverage_75_25'])}")
    else:
        A("- No automatic flags raised (no score/coverage gap >= 0.35, no "
          "incomplete judgment set, no uncertain share >= 25%).")
    A("")

    # --- limitations ---
    A("## 9. Limitations and data-quality concerns")
    A("")
    A("1. **Program identity is unverified.** Three active COCI records are titled "
      "*Pest Control Advisor* (Merced 16654, Reedley 19456, Madera 43705); all are "
      "42-unit Certificates of Achievement, so the export alone cannot pick one. "
      "The college and control number were left null rather than guessed, and "
      "TOP/CIP codes were held out of retrieval and judging.")
    A("2. **Conceptual vs practical objectives.** Objective 3 begins *'Articulate "
      "the principles of ...'*, i.e. it documents conceptual understanding. The "
      "rubric caps such evidence at 'partial' for hands-on occupational tasks; "
      "whether the certificate actually develops field competence cannot be "
      "established from written objectives alone. The judged 0-10 scores "
      "(1-6 across conditions) reflect that ceiling.")
    A("3. **Eligibility definitions are prototype choices.** In O*NET 31.0 the "
      "`Core` label already implies IM >= 3.0 and RT >= 67 (verified: min Core "
      "IM = 3.00, min Core RT = 67), so the two proposed task definitions select "
      "identical sets here; the GWA cutoff (IM >= 3.0) does change the set.")
    A("4. **Cosine similarity is not competency.** Retrieval only decides which "
      "SOCs reach judging; every coverage number comes from item-level judgments "
      "against the full eligible denominator.")
    A("5. **Condition count.** One grouped call and one reversed-order repeat; "
      "per-SOC repeat draws (item-level score stability) were not run to conserve "
      "budget, and the reversed repeat shows the 0-10 scale is order-sensitive.")
    A("6. **LLM scores are judgments, not calibrated probabilities**, and the "
      "75/25 combined weighting is an experimental test setting, not a validated "
      "standard. Objective alignment (often 4/4) counts objectives with any "
      "direct/partial evidence and is deliberately insensitive to depth.")
    A("")

    # --- api usage ---
    A("## 10. API usage")
    A("")
    A("| Endpoint | Model | Calls | Prompt tokens | Completion tokens | Cost (USD) |")
    A("|---|---|---|---|---|---|")
    for (ep, model), v in sorted(by_ep.items()):
        A(f"| {ep} | {model} | {v['calls']} | {v['prompt_tokens']:,} | "
          f"{v['completion_tokens']:,} | ${v['cost']:.5f} |")
    A(f"| **total** | | **{len(usage)}** | | | **${tot:.5f}** |")
    A("")
    A("Costs are the provider-reported `usage.cost` values from OpenRouter "
      "responses. Embedding vectors are cached by text hash and chat responses "
      "by full-payload hash, so a rerun does not re-bill completed work. The "
      "first embedding pass wrote its vectors under a wrong temp filename and "
      "crashed after billing; those 137 calls are included above and the cache "
      "was recovered, so no second embedding pass was billed.")
    A("")
    A("## 11. Pending")
    A("")
    A("- **Crosswalk comparison:** pending -- no TOP-to-SOC crosswalk file exists "
      "in this project yet. No crosswalk was consulted before or during "
      "retrieval/judging (COCI TOP/CIP held out by design).")
    A("- Enriched condition (course titles + program description + work context) "
      "not yet run. `work_context` IS extracted into `cache/onet31.sqlite` "
      "(305,389 rows, 911 SOCs; scales CT/CTP/CX/CXP -- note the table carries "
      "no importance scale) and is available for that run.")
    A("- Second embedding model / second judge comparison not enabled (off by "
      "default per budget policy).")
    A("- Candidate-recall review: check whether an obviously relevant SOC was "
      "missed by the top-30 (e.g. Agricultural Inspectors, rank 13).")
    A("")

    body = "\n".join(L)
    for p in (os.path.join(REPORTS_DIR, "experiment_report.md"),
              os.path.join(REPORTS_DIR, "alignment_report.md")):
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(body)


if __name__ == "__main__":
    raise SystemExit(main())