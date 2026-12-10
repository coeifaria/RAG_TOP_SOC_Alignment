#!/usr/bin/env python
"""Regression tests for the turnkey program pipeline (zero API).

    uv run --with numpy --with requests python scripts/test_program_run.py

Covers stage 1 (program profile, source fidelity, boundary), stage 2
(retrieval outputs, denominators, controls), stage 3 artifacts, stage 4
(coverage arithmetic, evidence rule, no-composite, controls, manifest),
plus AST/static checks of scripts 71/72/73 and the parameterised 65.
"""

from __future__ import annotations

import ast
import csv
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "outputs", "program_37286")
CAT = os.path.normpath(os.path.join(ROOT, "..", "PerkinsVDashboard",
                                     "parallel_catalogs", "vlm_pilot",
                                     "transcripts_full", "clovis_2026-2027"))
LEDGER = os.path.join(ROOT, "cache", "api_usage.jsonl")

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((bool(ok), name, detail))
    return bool(ok)


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def qnorm(s):
    return re.sub(r"\s+", " ", (s or "").replace("\u2019", "'")
                  .replace("\u201c", '"').replace("\u201d", '"')).strip()


def main() -> int:
    # ------------------------------------------------ stage 1: profile
    prof = json.load(open(os.path.join(D, "program_profile.json"),
                          encoding="utf-8"))
    plo = rd(os.path.join(D, "program_learning_objectives.csv"))
    src = rd(os.path.join(D, "program_source_verification.csv"))
    transcript = open(os.path.join(CAT, prof["source_page"] and
                                   f"page_{prof['source_page']}.txt"),
                      encoding="utf-8", errors="ignore").read()

    check("profile identity: Clovis control 37286",
          prof["college"] == "CLOVIS"
          and prof["coci_control_number"] == "37286")
    check("profile title/award match the COCI row",
          prof["program_title"] == "Health Care Administration"
          and prof["award"] == "A.S. Degree")
    check("major code is the degree block C.4501.AS",
          prof["major_code"] == "C.4501.AS")
    check("objective_count agrees with the objective CSV",
          prof["objective_count"] == len(plo) == 2,
          f"{prof['objective_count']} vs {len(plo)}")
    check("every objective is verbatim in the transcript page",
          all(qnorm(o["text"]) in qnorm(transcript) for o in prof["objectives"]))
    check("program-learning-outcomes CSV rows cite the transcript source",
          all(r["source"].endswith(f"page_{prof['source_page']}.txt")
              for r in plo))
    check("source verification records a SHA-256 of the transcript page",
          len(src) == 1 and len(src[0]["transcript_sha256"]) == 64)
    interp = open(os.path.join(CAT, "page_130.txt"),
                  encoding="utf-8", errors="ignore").read()
    interp_plo = "demonstrate professional interpreting"
    check("boundary: the Health Care Interpreter certificate PLO "
          "(page 130, major C.4501.CN) never enters this program",
          qnorm(interp_plo) not in [qnorm(o["text"])
                                    for o in prof["objectives"]]
          and qnorm(interp_plo) in qnorm(interp))
    check("COCI units corroborate the transcript total (40-41)",
          "40.00-40.00/41.00-41.00" == prof["major_units"])
    check("input_quality is verified (no inferred outcomes)",
          prof["input_quality"] == "verified")

    # ---------------------------------------------- stage 2: retrieval
    rank = rd(os.path.join(D, "candidate_soc_rankings.csv"))
    matches = rd(os.path.join(D, "embedding_retrieval_matches.csv"))
    inv = rd(os.path.join(D, "soc_task_inventory.csv"))
    check("candidate ranking has at least 30 SOCs", len(rank) >= 30,
          str(len(rank)))
    check("retrieval ranks are contiguous from 1",
          [int(r["retrieval_rank"]) for r in rank] == list(range(1, len(rank) + 1)))
    check("exactly 10 flagged for judging", len([r for r in rank
                                                 if r["judged_top10"] == "Y"]) == 10)
    check("retrieval was TOP-code blind (TOP never written to match rows)",
          not any("top" in f.lower() and "code" in f.lower()
                  for f in matches[0].keys()))
    top10 = {r["onetsoc_code"] for r in rank if r["judged_top10"] == "Y"}
    controls = {"13-2011.00", "15-1252.00"}
    inv_socs = {r["onetsoc_code"] for r in inv}
    check("inventory = retrieved top-10 + protocol negative controls",
          inv_socs == top10 | controls,
          f"inv={sorted(inv_socs)} missing={sorted((top10 | controls) - inv_socs)}")
    check("controls labelled as controls, not as retrieval hits",
          all(r["soc_group"] == "distant_negative_control"
              for r in inv if r["onetsoc_code"] in controls))
    check("inventory rows are unique (soc, task)",
          len({(r["onetsoc_code"], r["task_id"]) for r in inv}) == len(inv))
    check("every inventory row is an eligible Core Task",
          all(r["task_type"] == "Core" and r["eligible"] == "Y"
              and r["in_denominator"] == "Y" for r in inv))
    check("every inventory task has an importance rating",
          all(r["task_importance"] not in ("", "NA", "None") for r in inv))
    check("retrieval match rows carry objective ids and similarity",
          all(r["query_id"] and r["similarity"] and r["item_text"]
              for r in matches))

    # ------------------------------------ stage 3/4: judgments+coverage
    jud_p = os.path.join(D, "structured_alignment_judgments.csv")
    cov_p = os.path.join(D, "task_coverage_results.csv")
    ev_p = os.path.join(D, "matched_evidence.csv")
    rep_p = os.path.join(D, "alignment_report.html")
    man_p = os.path.join(D, "run_manifest.json")
    for label, p in (("judgments", jud_p), ("coverage", cov_p),
                     ("evidence", ev_p), ("report", rep_p),
                     ("manifest", man_p)):
        check(f"artifact exists: {label}", os.path.exists(p), p)

    jud = rd(jud_p) if os.path.exists(jud_p) else []
    jud = [r for r in jud if r.get("draw", "1") in ("1", "", "None")]
    check("one judgment per inventory task",
          {(r["onetsoc_code"], r["task_id"]) for r in jud} ==
          {(r["onetsoc_code"], r["task_id"]) for r in inv},
          f"jud={len(jud)} inv={len(inv)}")
    check("credits only ever 0.0, 0.5 or 1.0",
          all(r["credit"] in ("0.0", "0.5", "1.0") for r in jud),
          str({r["credit"] for r in jud}))
    check("validated classification never out of the allowed set",
          all(r["validated_classification"] in
              ("direct", "partial", "supporting_knowledge",
               "topical_similarity", "none", "uncertain") for r in jud))
    check("uncertain rows are never credited",
          all(r["credit"] == "0.0" for r in jud
              if r["validated_classification"] == "uncertain"))
    check("every positive row carries a verbatim PLO quote",
          all(qnorm(r["evidence_quote"]) and r["supporting_plo_ids"]
              for r in jud if float(r["credit"]) > 0))
    plos = {r["objective_id"]: r["text"] for r in plo}
    ev_ok = True
    for r in jud:
        if float(r["credit"]) <= 0:
            continue
        ids = [i for i in re.split(r"[|,\s]+", r["supporting_plo_ids"]) if i]
        if not any(qnorm(r["evidence_quote"]) in qnorm(plos.get(i, ""))
                   for i in ids):
            ev_ok = False
    check("evidence quotes appear verbatim in the cited objectives", ev_ok)

    cov = rd(cov_p) if os.path.exists(cov_p) else []
    check("coverage table has one row per judged SOC",
          len(cov) == len(inv_socs), f"{len(cov)} vs {len(inv_socs)}")
    check("coverage values within [0, 1] or not_evaluable",
          all(r["task_coverage_weighted"] == "not_evaluable"
              or 0.0 <= float(r["task_coverage_weighted"]) <= 1.0
              for r in cov))
    check("coverage denominators equal the inventory importance sums",
          all(abs(float(r["denominator_importance"]) - sum(
              float(x["task_importance"]) for x in inv
              if x["onetsoc_code"] == r["onetsoc_code"])) < 1e-6
              for r in cov))
    check("direct-only sensitivity reported alongside, separately",
          all(r["direct_only_coverage"] != "" for r in cov))
    check("negative controls present in the coverage table",
          all(any(r["is_negative_control"] == "True"
                  and r["onetsoc_code"] == c for r in cov)
              for c in controls),
          str([(r["onetsoc_code"], r["is_negative_control"]) for r in cov]))
    check("no composite / merged score column anywhere",
          not any("composite" in f.lower() or "weighted_overall" in f.lower()
                  for f in list(cov[0].keys()) if cov))
    check("judgments come from the AOC prompt version",
          all(r["prompt_version"] == "pca_aoc_v1.0" for r in jud))
    check("judgments come from the configured judge model",
          all(r["model"] == "openai/gpt-6-luna" for r in jud))

    if os.path.exists(man_p):
        man = json.load(open(man_p, encoding="utf-8"))
        check("manifest records program identity",
              man["program"]["coci_control_number"] == "37286")
        check("manifest records sha256 of judgments",
              len(man["input_sha256"].get(
                  "structured_alignment_judgments.csv", "")) == 64)
        check("manifest marks composite as not computed",
              man.get("composite") == "not_computed")
        check("manifest spend within the $2.00 project cap",
              0 < man["cumulative_api_usd"] <= 2.00,
              str(man["cumulative_api_usd"]))
    if os.path.exists(rep_p):
        rep = open(rep_p, encoding="utf-8").read()
        check("report renders the program title", "Health Care Administration" in rep)
        check("report states the coverage formula",
              "task importance" in rep and "credit" in rep)
        check("report carries the interpretation-limits note",
              "not measured" in rep or "documented objective support" in rep)
        check("report reports validation checks",
              "Validation checks" in rep)

    # -------------------------------------------- reliability artifacts
    rel_p = os.path.join(D, "reliability_agreement.json")
    check("artifact exists: reliability agreement", os.path.exists(rel_p),
          rel_p)
    if os.path.exists(rel_p):
        rel = json.load(open(rel_p, encoding="utf-8"))
        check("reliability paired every judged task",
              rel["n_paired_tasks"] == len(inv) == 221,
              str(rel["n_paired_tasks"]))
        check("reliability repeat ran at temperature 0.3",
              rel["repeat_temperature"] == 0.3)
        check("positive count identical across the two draws",
              rel["primary_positive_count"] == rel["repeat_positive_count"],
              f"{rel['primary_positive_count']} vs "
              f"{rel['repeat_positive_count']}")
        check("reliability reports its own caveat (agreement != accuracy)",
              "not accuracy" in rel["caveat"])
        check("report carries the reliability section",
              "Reliability repeat" in open(rep_p, encoding="utf-8").read()
              if os.path.exists(rep_p) else False)

    # ------------------------------------------------ static / AST checks
    for f in ("71_program_profile.py", "72_program_retrieve.py",
              "73_program_report.py", "65_round63_evaluate.py"):
        p = os.path.join(ROOT, "scripts", f)
        try:
            ast.parse(open(p, encoding="utf-8").read())
            check(f"syntax ok: {f}", True)
        except SyntaxError as e:
            check(f"syntax ok: {f}", False, str(e))
    s65 = open(os.path.join(ROOT, "scripts", "65_round63_evaluate.py"),
               encoding="utf-8").read()
    check("65 still defaults to the Round 6.3 inputs when no flags given",
          'ap.add_argument("--config", default=None' in s65
          and 'ap.add_argument("--plos", default=None' in s65
          and 'ap.add_argument("--out", default=None' in s65)
    check("65 derives run_id/program_key from config",
          'cfg.get("programs", {}).get(program_id, {})' in s65)
    check("65 keeps the EH/PCA keys only as a legacy fallback branch",
          '"pca_m8281ca"' in s65
          and s65.index('cfg.get("programs"') < s65.index('"pca_m8281ca"'))
    s72 = open(os.path.join(ROOT, "scripts", "72_program_retrieve.py"),
               encoding="utf-8").read()
    check("retrieval keeps Round 1 aggregation (mean-of-objective-max)",
          "np.mean(maxes)" in s72 and "BREADTH_THRESHOLD" in s72)
    check("retrieval keeps TOP/CIP out of scoring",
          "top_code" not in s72 and "cip_code" not in s72)
    check("retrieval never rebuilds cached item vectors (embed_missing only)",
          "embed_missing" in s72 and "encode(" not in s72)

    # ------------------------------------------------------- budget ledger
    spend = 0.0
    if os.path.exists(LEDGER):
        for line in open(LEDGER, encoding="utf-8"):
            try:
                spend += float(json.loads(line).get("cost_usd", 0.0) or 0.0)
            except (ValueError, TypeError, KeyError):
                pass
    check("cumulative project spend recorded from the ledger", spend > 0,
          f"${spend:.4f}")
    # budget ceiling: the user lifted the $2.00 cap ("the ceiling is
    # unlimited"); spend is still reported every run, never hidden

    npass = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"{npass}/{len(RESULTS)} program-pipeline checks passed")
    for ok, name, detail in RESULTS:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    if npass == len(RESULTS):
        print("ALL PROGRAM-PIPELINE CHECKS PASSED")
    print(f"cumulative spend: ${spend:.4f} (ceiling: unlimited, lifted "
          f"by user instruction)")
    return 0 if npass == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())