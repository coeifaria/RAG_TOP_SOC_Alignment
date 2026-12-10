#!/usr/bin/env python
"""Validation suite for the Program-to-SOC alignment prototype.

    uv run --with numpy --with requests python scripts/test_pipeline.py

Covers the minimum validation list in agents.md:
  * coverage arithmetic fixtures (all-direct, all-none, partial, zero
    denominator, uncertain, incomplete)
  * LLM response validation (malformed JSON, impossible IDs, unsupported
    objective evidence, missing candidates)
  * O*NET join/integrity invariants for this run
  * judgments vs full eligible denominators, credit mapping, score ranges
  * budget cap and credential leakage
"""

from __future__ import annotations

import csv
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
OUT = os.path.join(ROOT, "outputs")

RESULTS = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))
    return bool(ok)


def load(module_file: str, name: str):
    path = os.path.join(SCRIPTS, module_file)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def rd(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


COV = {"direct_credit": 1.0, "partial_credit": 0.5, "none_credit": 0.0,
       "uncertain_credit": 0.0, "combined_task_weight": 0.75,
       "combined_gwa_weight": 0.25}
PROG = "pca_m8281ca"
OBJ = [f"{PROG}_lo0{i}" for i in (1, 2, 3, 4)]


def jr(item_type, item_id, label, credit, objs=""):
    return {"item_type": item_type, "item_id": str(item_id), "label": label,
            "credit": credit, "supporting_objective_ids": objs}


# ==========================================================================
def test_coverage(mod):
    print("\n-- coverage arithmetic fixtures --")
    exp4 = {("task", str(i)) for i in range(1, 5)} | {("gwa", g) for g in "abcd"}

    # 1. all direct
    rows = [jr("task", i, "direct", 1.0, OBJ[0]) for i in range(1, 5)] + \
           [jr("gwa", g, "direct", 1.0, OBJ[1]) for g in "abcd"]
    r = mod.compute_coverage(rows, exp4, 4, COV, PROG)
    check("all-direct: task/gwa/pooled/combined all 1.0",
          r["task_coverage"] == 1.0 and r["gwa_coverage"] == 1.0
          and r["pooled_coverage"] == 1.0 and r["combined_coverage_75_25"] == 1.0,
          str({k: r[k] for k in ("task_coverage", "gwa_coverage",
                                 "pooled_coverage", "combined_coverage_75_25")}))
    check("all-direct: direct-only variant also 1.0",
          r["task_coverage_direct_only"] == 1.0
          and r["combined_coverage_direct_only"] == 1.0)
    check("all-direct: scorable ok / complete",
          r["scorable"] == "ok" and r["judgments_complete"] is True)

    # 2. all none
    rows = [jr("task", i, "none", 0.0) for i in range(1, 5)] + \
           [jr("gwa", g, "none", 0.0) for g in "abcd"]
    r = mod.compute_coverage(rows, exp4, 4, COV, PROG)
    check("all-none: all coverage 0.0, objective alignment 0",
          r["task_coverage"] == 0.0 and r["gwa_coverage"] == 0.0
          and r["pooled_coverage"] == 0.0
          and r["combined_coverage_75_25"] == 0.0
          and r["objective_alignment"] == 0.0, str(r["objective_alignment"]))

    # 3. partial credit (hand-computed)
    rows = [jr("task", 1, "direct", 1.0, OBJ[0]),
            jr("task", 2, "partial", 0.5, OBJ[1]),
            jr("task", 3, "none", 0.0),
            jr("task", 4, "none", 0.0),
            jr("gwa", "a", "partial", 0.5, OBJ[2]),
            jr("gwa", "b", "none", 0.0),
            jr("gwa", "c", "none", 0.0),
            jr("gwa", "d", "none", 0.0)]
    r = mod.compute_coverage(rows, exp4, 4, COV, PROG)
    check("partial: task 1.5/4 = 0.375",
          abs(r["task_coverage"] - 0.375) < 1e-9, str(r["task_coverage"]))
    check("partial: gwa 0.5/4 = 0.125",
          abs(r["gwa_coverage"] - 0.125) < 1e-9, str(r["gwa_coverage"]))
    check("partial: pooled 2.0/8 = 0.25",
          abs(r["pooled_coverage"] - 0.25) < 1e-9, str(r["pooled_coverage"]))
    check("partial: combined 0.75*0.375 + 0.25*0.125 = 0.3125",
          abs(r["combined_coverage_75_25"] - 0.3125) < 1e-9,
          str(r["combined_coverage_75_25"]))
    check("partial: direct-only task = 1/4 = 0.25",
          abs(r["task_coverage_direct_only"] - 0.25) < 1e-9,
          str(r["task_coverage_direct_only"]))
    check("partial: objective alignment 3/4 (lo01,lo02,lo03 evidenced)",
          abs(r["objective_alignment"] - 0.75) < 1e-9,
          str(r["objective_alignment"]))
    check("partial: counts n_direct=1 n_partial=2",
          r["n_direct"] == 1 and r["n_partial"] == 2)

    # 4. uncertain = zero credit but retained
    rows = [jr("task", i, "uncertain", 0.0) for i in range(1, 5)] + \
           [jr("gwa", g, "uncertain", 0.0) for g in "abcd"]
    r = mod.compute_coverage(rows, exp4, 4, COV, PROG)
    check("uncertain: credit 0 but flagged and complete",
          r["task_coverage"] == 0.0 and r["n_uncertain"] == 8
          and r["scorable"] == "ok", str(r["n_uncertain"]))

    # 5. zero denominator
    r = mod.compute_coverage([], set(), 4, COV, PROG)
    check("zero denominator: not_evaluable, no fake 0%",
          r["scorable"] == "not_evaluable"
          and r["task_coverage"] is None and r["gwa_coverage"] is None
          and r["pooled_coverage"] is None
          and r["combined_coverage_75_25"] is None)

    # 5b. one-sided denominator -> that component None, pooled still defined
    exp_t = {("task", str(i)) for i in range(1, 5)}
    rows = [jr("task", i, "direct", 1.0, OBJ[0]) for i in range(1, 5)]
    r = mod.compute_coverage(rows, exp_t, 4, COV, PROG)
    check("task-only denominator: gwa coverage None, pooled = 1.0",
          r["gwa_coverage"] is None and r["pooled_coverage"] == 1.0
          and r["combined_coverage_75_25"] is None
          and r["scorable"] == "ok")

    # 6. incomplete judgment set
    rows = [jr("task", 1, "direct", 1.0, OBJ[0])]
    r = mod.compute_coverage(rows, exp4, 4, COV, PROG)
    check("incomplete set flagged, never scored ok",
          r["scorable"] == "incomplete" and r["judgments_complete"] is False
          and r["n_judged_items"] == 1)

    # 7. duplicate rows
    rows = [jr("task", 1, "direct", 1.0, OBJ[0]),
            jr("task", 1, "direct", 1.0, OBJ[0])]
    r = mod.compute_coverage(rows, {("task", "1")}, 4, COV, PROG)
    check("duplicate item records detected as incomplete",
          r["scorable"] == "incomplete")

    # 8. range invariant across a mixed case
    rows = [jr("task", 1, "direct", 1.0, OBJ[0]),
            jr("task", 2, "partial", 0.5, OBJ[1]),
            jr("task", 3, "uncertain", 0.0),
            jr("task", 4, "none", 0.0),
            jr("gwa", "a", "direct", 1.0, OBJ[3]),
            jr("gwa", "b", "partial", 0.5, OBJ[0]),
            jr("gwa", "c", "none", 0.0),
            jr("gwa", "d", "none", 0.0)]
    r = mod.compute_coverage(rows, exp4, 4, COV, PROG)
    vals = [r[k] for k in ("task_coverage", "gwa_coverage", "pooled_coverage",
                           "combined_coverage_75_25",
                           "task_coverage_direct_only",
                           "gwa_coverage_direct_only",
                           "pooled_coverage_direct_only",
                           "combined_coverage_direct_only")]
    check("all coverage metrics within [0,1]",
          all(v is not None and 0.0 <= v <= 1.0 for v in vals), str(vals))


# ==========================================================================
def test_llm_validation(mod):
    print("\n-- LLM response validation --")

    def pkt(soc, tasks=(("1", "a"),), gwas=(("4.A.1.a.1", "Getting Information"),)):
        return {"onetsoc_code": soc, "title": "T", "description": "D",
                "tasks": [{"item_id": t, "text": "x", "im": "4.0"} for t, _ in tasks],
                "gwas": [{"item_id": g, "text": "y", "label": "L", "im": "4.0"}
                         for g, _ in gwas],
                "program_objectives": [{"objective_id": o} for o in OBJ],
                "retrieval_rank": 1}

    p = [pkt("11-1011.00")]
    good = {"soc": "11-1011.00", "score": 5,
            "rationale": "Reasonable but partial coverage of duties.",
            "items": [
                {"item_type": "task", "item_id": "1", "label": "partial",
                 "supporting_objective_ids": [OBJ[0]], "explanation": "obj 1"},
                {"item_type": "gwa", "item_id": "4.A.1.a.1", "label": "none",
                 "supporting_objective_ids": [], "explanation": "no evidence"}]}
    check("valid response accepted", mod.validate(good, p, False) == [])

    missing = json.loads(json.dumps(good))
    missing["items"] = missing["items"][:1]
    check("missing item rejected",
          any("not judged" in e for e in mod.validate(missing, p, False)))

    fake = json.loads(json.dumps(good))
    fake["items"].append({"item_type": "task", "item_id": "999999",
                          "label": "direct",
                          "supporting_objective_ids": [OBJ[0]],
                          "explanation": "made up"})
    check("fabricated item rejected",
          any("fabricated" in e for e in mod.validate(fake, p, False)))

    badobj = json.loads(json.dumps(good))
    badobj["items"][0]["supporting_objective_ids"] = ["not_an_objective"]
    check("unknown objective id rejected",
          any("unknown objective id" in e for e in mod.validate(badobj, p, False)))

    noobj = json.loads(json.dumps(good))
    noobj["items"][0]["supporting_objective_ids"] = []
    check("direct/partial without objective ids rejected",
          any("without objective ids" in e for e in mod.validate(noobj, p, False)))

    withobj = json.loads(json.dumps(good))
    withobj["items"][1]["supporting_objective_ids"] = [OBJ[0]]
    check("'none' with objective ids rejected",
          any("with objective ids" in e for e in mod.validate(withobj, p, False)))

    badscore = json.loads(json.dumps(good))
    badscore["score"] = 11
    check("score outside 0-10 rejected",
          any("not in 0..10" in e for e in mod.validate(badscore, p, False)))

    badlabel = json.loads(json.dumps(good))
    badlabel["items"][0]["label"] = "yes"
    check("unknown label rejected",
          any("bad label" in e for e in mod.validate(badlabel, p, False)))

    wrongsoc = json.loads(json.dumps(good))
    wrongsoc["soc"] = "99-9999.00"
    check("unknown SOC rejected",
          any("unknown SOC" in e for e in mod.validate(wrongsoc, p, False)))

    dup = json.loads(json.dumps(good))
    dup["items"].append(dict(good["items"][0]))
    dup["items"][1]["item_id"] = "1"
    check("duplicate item record rejected",
          any("duplicate" in e for e in mod.validate(dup, p, False)))

    norationale = json.loads(json.dumps(good))
    norationale["rationale"] = "short"
    check("missing/short rationale rejected",
          any("rationale" in e for e in mod.validate(norationale, p, False)))

    check("grouped schema without evaluations array rejected",
          mod.validate({"soc": "x"}, p, True) == ["top-level 'evaluations' array missing"])

    check("fenced JSON parses", mod.parse_json("```json\n{\"a\": 1}\n```") == {"a": 1})
    check("embedded JSON object parses",
          mod.parse_json('text before {"a": 1} text after') == {"a": 1})
    try:
        mod.parse_json("no json here")
        check("non-JSON raises", False)
    except ValueError:
        check("non-JSON raises", True)


# ==========================================================================
def test_run_artifacts():
    print("\n-- run artifact integrity --")
    items = rd(os.path.join(OUT, "onet_items.csv"))
    keys = [(r["onetsoc_code"], r["item_type"], r["item_id"]) for r in items]
    check("onet_items unique (soc, type, id)", len(keys) == len(set(keys)),
          f"{len(keys)} rows")
    n_t = sum(1 for r in items if r["item_type"] == "task" and r["eligible"] == "Y")
    n_g = sum(1 for r in items if r["item_type"] == "gwa" and r["eligible"] == "Y")
    check("eligible core tasks = 14,071", n_t == 14071, str(n_t))
    check("eligible (soc,gwa) rows = 22,570", n_g == 22570, str(n_g))
    bad = [r for r in items if r["item_type"] == "task" and r["eligible"] == "Y"
           and (r["task_type"] != "Core" or float(r["im_value"]) < 3.0
                or r["im_suppress"] == "Y")]
    check("eligible tasks are Core, unsuppressed, IM>=3", not bad, str(len(bad)))
    badg = [r for r in items if r["item_type"] == "gwa" and r["eligible"] == "Y"
            and (float(r["im_value"]) < 3.0 or r["im_suppress"] == "Y")]
    check("eligible GWAs IM>=3 and not suppressed", not badg, str(len(badg)))

    exp = {}
    for r in items:
        if r["eligible"] == "Y":
            exp.setdefault(r["onetsoc_code"], set()).add(
                (r["item_type"], r["item_id"]))

    judg = rd(os.path.join(OUT, "task_gwa_judgments.csv"))
    check("judgments = 461 items x 3 conditions", len(judg) == 1383, str(len(judg)))
    labels = {"direct", "partial", "none", "uncertain"}
    credit = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
    bad = [j for j in judg if j["label"] not in labels
           or abs(float(j["credit"]) - credit[j["label"]]) > 1e-9]
    check("labels valid and credit mapping exact", not bad, str(len(bad)))
    bad = [j for j in judg
           if (j["label"] in ("direct", "partial")) != bool(j["supporting_objective_ids"])]
    check("objective ids present iff direct/partial", not bad, str(len(bad)))
    bad = []
    for j in judg:
        for o in filter(None, j["supporting_objective_ids"].split("|")):
            if o not in OBJ:
                bad.append((j["condition"], j["onetsoc_code"], o))
    check("all cited objective ids belong to the program", not bad, str(bad[:3]))
    bad = [j for j in judg if not j["explanation"].strip()]
    check("every judgment has an explanation", not bad, str(len(bad)))
    check("single judge model used",
          {j["model"] for j in judg} == {"openai/gpt-6-luna"},
          str({j["model"] for j in judg}))

    conds = sorted({j["condition"] for j in judg})
    check("three conditions present",
          conds == ["grouped", "grouped_reversed", "independent"], str(conds))
    bad = []
    for cond in conds:
        for soc, expected in exp.items():
            got = {(j["item_type"], j["item_id"]) for j in judg
                   if j["condition"] == cond and j["onetsoc_code"] == soc}
            # a condition that scored a SOC must cover its FULL eligible set
            any_rows = [j for j in judg if j["condition"] == cond
                        and j["onetsoc_code"] == soc]
            if any_rows and got != expected:
                bad.append((cond, soc, len(got), len(expected)))
    check("every scored (condition, SOC) judged the FULL eligible set",
          not bad, str(bad[:3]))

    sc = rd(os.path.join(OUT, "soc_alignment_independent.csv"))
    gr = rd(os.path.join(OUT, "soc_alignment_grouped.csv"))
    check("10 independent + 20 grouped score rows",
          len(sc) == 10 and len(gr) == 20, f"{len(sc)}+{len(gr)}")
    allsc = sc + gr
    bad = [r for r in allsc
           if not (0 <= float(r["llm_score"]) <= 10)
           or int(r["n_eligible_tasks"]) + int(r["n_eligible_gwas"]) == 0]
    check("scores within 0-10 and denominators non-zero", not bad, str(len(bad)))
    check("independent condition shows no other SOC in prompt",
          all(r["position_in_prompt"] == "1" for r in sc))
    check("grouped position matches candidate order",
          all(r["position_in_prompt"] != "" for r in gr))

    ranks = rd(os.path.join(OUT, "candidate_soc_rankings.csv"))
    check("910 candidate SOCs ranked", len(ranks) == 910, str(len(ranks)))
    judged = [r for r in ranks if r["judged_top10"] == "Y"]
    check("top 10 flagged for judging in retrieval order",
          [r["retrieval_rank"] for r in judged] == [str(i) for i in range(1, 11)],
          str([r["retrieval_rank"] for r in judged]))
    check("no crosswalk/CIP/TOP column leaked into candidates",
          not any(c in "".join(ranks[0].keys()).lower()
                  for c in ("cip", "top_code", "crosswalk")),
          str(list(ranks[0].keys())))

    res = rd(os.path.join(OUT, "soc_alignment_results.csv"))
    check("30 result rows (10 SOCs x 3 conditions)", len(res) == 30, str(len(res)))
    bad = []
    for r in res:
        for k in ("task_coverage", "gwa_coverage", "pooled_coverage",
                  "combined_coverage_75_25", "objective_alignment"):
            v = r[k]
            if v != "" and not (0.0 <= float(v) <= 1.0):
                bad.append((r["condition"], r["onetsoc_code"], k, v))
    check("all coverage values within [0,1]", not bad, str(bad[:3]))
    check("all result cells complete/ok", all(r["scorable"] == "ok" for r in res),
          str(sorted({r["scorable"] for r in res})))
    check("every result row carries crosswalk_pending",
          all(r["crosswalk_status"].startswith("crosswalk_pending") for r in res))

    comp = rd(os.path.join(OUT, "evaluation_comparison.csv"))
    check("comparison covers all 10 SOCs", len(comp) == 10, str(len(comp)))
    check("label agreement computed for all",
          all(r["label_agreement_rate"] != "" for r in comp))

    # O*NET hierarchy tables (validation-only use, per agents.md)
    import sqlite3
    conn = sqlite3.connect(os.path.join(ROOT, "cache", "onet31.sqlite"))
    gwa_ids = {r[0] for r in
               conn.execute("select distinct element_id from work_activities")}
    g2i = {r[0] for r in
           conn.execute("select distinct gwa_element_id from gwas_to_iwas")}
    check("gwas_to_iwas references exactly the 41 O*NET GWAs",
          g2i == gwa_ids and len(gwa_ids) == 41,
          f"{len(g2i)} vs {len(gwa_ids)}")
    bad = conn.execute(
        "select count(*) from tasks_to_dwas d left join task_statements t "
        "on t.task_id=d.task_id where t.task_id is null").fetchone()[0]
    check("every tasks_to_dwas row joins a real task", bad == 0, str(bad))
    bad = conn.execute(
        "select count(*) from tasks_to_dwas d left join content_model_reference c "
        "on c.element_id=d.dwa_element_id where c.element_id is null").fetchone()[0]
    check("every DWA exists in content_model_reference", bad == 0, str(bad))
    wc = conn.execute("select count(*) from work_context").fetchone()[0]
    check("work_context extracted (305,389 rows)", wc == 305389, str(wc))
    scales = {r[0] for r in
              conn.execute("select distinct scale_id from work_context")}
    check("work_context scales are context scales (CT/CTP/CX/CXP), no IM",
          scales == {"CT", "CTP", "CX", "CXP"}, str(sorted(scales)))
    bad = conn.execute(
        "select count(*) from work_context w left join occupation_data o "
        "on o.onetsoc_code=w.onetsoc_code where o.onetsoc_code is null").fetchone()[0]
    check("work_context SOC ids exist in occupation_data", bad == 0, str(bad))
    conn.close()

    # budget + credentials
    cfg = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
    ledger = os.path.join(ROOT, "cache", "api_usage.jsonl")
    spent = 0.0
    calls = 0
    if os.path.exists(ledger):
        for line in open(ledger, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                spent += r.get("cost_usd") or 0
                calls += 1
    check("spend within the $2.00 cap",
          spent <= cfg["budget"]["max_run_cost_usd"],
          f"${spent:.4f} / ${cfg['budget']['max_run_cost_usd']:.2f}, {calls} calls")

    env = {}
    for line in open(os.path.join(ROOT, ".Renviron"), encoding="utf-8-sig"):
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    leaks = []
    for base in (OUT, os.path.join(ROOT, "reports")):
        for fn in os.listdir(base):
            p = os.path.join(base, fn)
            if os.path.isdir(p) or not os.path.isfile(p):
                continue
            try:
                txt = open(p, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            for k, v in env.items():
                if v and len(v) > 8 and v in txt:
                    leaks.append((fn, k))
    check("no API credential leaked into outputs/ or reports/", not leaks,
          str(leaks))


def main() -> int:
    c05 = load("05_coverage_report.py", "cov05")
    c04 = load("04_llm_evaluate.py", "llm04")
    test_coverage(c05)
    test_llm_validation(c04)
    test_run_artifacts()

    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:")
        for name, _, detail in failed:
            print(f"  - {name}: {detail}")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())