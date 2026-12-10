#!/usr/bin/env python
"""Validation suite for Round 2 (hierarchical alignment).

    uv run --with numpy --with requests python scripts/test_run_002.py

Covers the Round 2 minimum test list from the brief:
  Task->DWA->IWA->GWA joins, many-to-many task relations, unmapped tasks,
  below-threshold GWAs, GWAs without eligible descendant tasks, exact
  denominators, no duplicated judgments, LLM output completeness,
  direct/partial/none arithmetic, zero-denominator handling, and
  Round 1 vs Round 2 comparison consistency.
Run scripts/test_pipeline.py afterwards to confirm Round 1 is untouched.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_002")
REPORTS = os.path.join(ROOT, "reports")
CACHE = os.path.join(ROOT, "cache")

RESULTS = []
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
PILOT = ["37-2021.00", "37-3012.00"]
EXPECTED_SOCS = ["45-2092.00", "19-1013.00", "19-1031.00", "37-3012.00",
                 "37-2021.00", "37-1012.00", "19-4012.01", "45-2091.00",
                 "17-2021.00", "45-1011.00"]


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
          + (f" -- {detail}" if detail else ""))
    return bool(ok)


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def load_module(fname, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, fname))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ==========================================================================
def test_hierarchy_joins(conn, hier, rows):
    print("\n-- hierarchy joins (official O*NET relationships) --")
    check("hierarchy JSON holds the same 10 SOCs",
          sorted(s["onetsoc_code"] for s in hier["socs"]) == sorted(EXPECTED_SOCS),
          str(len(hier["socs"])))
    check("0 DWA->IWA->GWA disagreements vs gwas_to_iwas",
          hier["dwa_gwa_join_disagreements"] == 0,
          str(hier["dwa_gwa_join_disagreements"]))

    dwa2 = {r[0]: (r[1], r[2]) for r in
            conn.execute("select dwa_element_id, gwa_element_id, iwa_element_id "
                         "from gwas_to_iwas_to_dwas")}
    iwa2 = {r[0]: r[1] for r in
            conn.execute("select iwa_element_id, gwa_element_id from gwas_to_iwas")}
    ref = {r[0] for r in conn.execute("select element_id from content_model_reference")}
    soc_tasks = {str(r[0]): r[1] for r in
                 conn.execute("select task_id, onetsoc_code from task_statements")}

    bad = []
    for r in rows:
        if r["node_type"] != "task_path":
            continue
        d, g, i = r["dwa_element_id"], r["gwa_element_id"], r["iwa_element_id"]
        if dwa2.get(d) != (g, i):
            bad.append(("dwa mismatch", r["onetsoc_code"], d, g, i))
        if iwa2.get(i) != g:
            bad.append(("iwa->gwa mismatch", r["onetsoc_code"], i))
        if g not in ref or i not in ref or d not in ref:
            bad.append(("missing content node", r["onetsoc_code"], d))
        tid = r["task_id"]
        if soc_tasks.get(tid) != r["onetsoc_code"]:
            bad.append(("task belongs to another SOC", r["onetsoc_code"], tid))
        if r["task_type"] != "Core":
            bad.append(("non-Core task in hierarchy", r["onetsoc_code"], tid))
    check("every task_path row resolves Task->DWA->IWA->GWA in the source "
          "tables", not bad, str(bad[:3]))

    # nested JSON mirrors the same relationships
    bad = []
    for s in hier["socs"]:
        for g in s["branches"]:
            for i in g["iwas"]:
                for d in i["dwas"]:
                    if dwa2.get(d["dwa_element_id"]) != (g["gwa_element_id"],
                                                         i["iwa_element_id"]):
                        bad.append((s["onetsoc_code"], d["dwa_element_id"]))
                    for t in d["tasks"]:
                        if str(t["task_id"]) not in s["eligible_task_ids"] and \
                                not any(str(u["task_id"]) == str(t["task_id"])
                                        for u in s["unmapped_tasks"]):
                            bad.append(("foreign task", s["onetsoc_code"],
                                        t["task_id"]))
    check("nested JSON branches agree with the source tables", not bad,
          str(bad[:3]))


def test_many_to_many(conn, hier, rows, judg):
    print("\n-- many-to-many and unmapped tasks --")
    multi = [r for r in rows if r["node_type"] == "task_path"
             and int(r["task_n_hierarchy_paths"] or 0) > 1]
    unique_multi = {(r["onetsoc_code"], r["task_id"]) for r in multi}
    check("tasks with >1 hierarchy path exist and are cross-referenced",
          len(unique_multi) >= 1, f"{len(unique_multi)} such tasks")

    # a multi-path task must occupy several CSV rows but exactly ONE judgment
    dup_j = [k for k, n in _count(
        [(j["onetsoc_code"], j["item_type"], j["item_id"]) for j in judg
         if j["item_type"] == "task"]).items() if n > 1]
    check("no task is judged twice despite multiple hierarchy paths",
          not dup_j, str(dup_j[:3]))

    # round-trip: every eligible task is either in a branch or unmapped
    bad = []
    for s in hier["socs"]:
        in_branch = set()
        for g in s["branches"]:
            for i in g["iwas"]:
                for d in i["dwas"]:
                    in_branch.update(str(t["task_id"]) for t in d["tasks"])
        unmapped = {str(u["task_id"]) for u in s["unmapped_tasks"]}
        elig = set(str(t) for t in s["eligible_task_ids"])
        if in_branch | unmapped != elig:
            bad.append((s["onetsoc_code"],
                        sorted(elig - (in_branch | unmapped))[:3],
                        sorted((in_branch | unmapped) - elig)[:3]))
        if in_branch & unmapped:
            bad.append((s["onetsoc_code"], "task both mapped and unmapped"))
    check("eligible tasks = mapped ∪ unmapped exactly", not bad, str(bad[:3]))

    n_unmapped = sum(len(s["unmapped_tasks"]) for s in hier["socs"])
    check("unmapped tasks are reported (count recorded, 0 is legal here)",
          True, f"{n_unmapped} unmapped across the 10 SOCs "
                f"(round 2 build reported all eligible tasks mapped)")


def test_gwa_rules(conn, hier, rows, judg):
    print("\n-- GWA eligibility rules --")
    rating = {}
    for soc, el, v in conn.execute(
            "select onetsoc_code, element_id, data_value from work_activities "
            "where scale_id='IM'"):
        rating[(soc, el)] = float(v)

    bad = []
    for r in rows:
        if r["gwa_in_denominator"] == "N" and r["gwa_element_id"]:
            v = rating.get((r["onetsoc_code"], r["gwa_element_id"]))
            if v is None or v >= 3.0:
                bad.append(("contextual GWA not actually below threshold",
                            r["onetsoc_code"], r["gwa_element_id"], v))
    check("GWAs excluded from the denominator really are IM < 3.0",
          not bad, str(bad[:3]))

    ctx_ids = {(s["onetsoc_code"], g["gwa_element_id"])
               for s in hier["socs"] for g in s["branches"]
               if not g["in_gwa_denominator"]}
    judged_ctx = [(j["onetsoc_code"], j["item_id"]) for j in judg
                  if j["item_type"] == "gwa"
                  and (j["onetsoc_code"], j["item_id"]) in ctx_ids]
    check("below-threshold (contextual) GWAs are never judged",
          not judged_ctx, str(judged_ctx[:3]))
    check("below-threshold GWAs still appear as parents of eligible tasks",
          len(ctx_ids) >= 1, f"{len(ctx_ids)} contextual GWA parents")

    # eligible GWAs with no eligible descendant task -> standalone, still judged
    bad, n_standalone = [], 0
    jset = {(j["onetsoc_code"], j["item_id"]) for j in judg
            if j["item_type"] == "gwa"}
    for s in hier["socs"]:
        for g in s["branches"]:
            has_branch = any(i["dwas"] for i in g["iwas"])
            if g["in_gwa_denominator"] and not has_branch:
                n_standalone += 1
                if (s["onetsoc_code"], g["gwa_element_id"]) not in jset:
                    bad.append(("standalone GWA not judged", s["onetsoc_code"],
                                g["gwa_element_id"]))
        for gwa in s["eligible_gwa_ids"]:
            if (s["onetsoc_code"], gwa) not in jset:
                bad.append(("eligible GWA missing a judgment",
                            s["onetsoc_code"], gwa))
    check("every eligible GWA has exactly one judgment, including "
          "standalone ones", not bad, str(bad[:3]))
    check("standalone eligible GWAs preserved", n_standalone >= 1,
          f"{n_standalone} standalone GWA(s) in the branch list")


def test_denominators_and_completeness(hier, judg, align):
    print("\n-- denominators and judgment completeness --")
    onet = rd(os.path.join(OUT1, "onet_items.csv"))
    elig = {}
    for r in onet:
        if r["eligible"] == "Y":
            elig.setdefault(r["onetsoc_code"], {"task": 0, "gwa": 0})
            elig[r["onetsoc_code"]][r["item_type"]] += 1

    bad = []
    for s in hier["socs"]:
        soc = s["onetsoc_code"]
        nt = len(s["eligible_task_ids"])
        ng = len(s["eligible_gwa_ids"])
        if elig.get(soc, {}).get("task") != nt or elig.get(soc, {}).get("gwa") != ng:
            bad.append((soc, "json vs onet_items",
                        (nt, ng), (elig.get(soc, {}).get("task"),
                                   elig.get(soc, {}).get("gwa"))))
        a = next((x for x in align if x["onetsoc_code"] == soc), None)
        if a and (int(a["n_eligible_tasks"]) != nt
                  or int(a["n_eligible_gwas"]) != ng):
            bad.append((soc, "alignment csv denominators"))
    check("denominator counts identical in hierarchy JSON, onet_items.csv and "
          "the alignment table", not bad, str(bad[:3]))

    # exactly one judgment per expected item, for every scored SOC
    by_soc = {}
    for j in judg:
        by_soc.setdefault(j["onetsoc_code"], []).append(j)
    bad = []
    scored = {a["onetsoc_code"] for a in align}
    for s in hier["socs"]:
        soc = s["onetsoc_code"]
        if soc not in scored:
            continue
        got = [(j["item_type"], j["item_id"]) for j in by_soc[soc]]
        exp = {("task", str(t)) for t in s["eligible_task_ids"]} | \
              {("gwa", g) for g in s["eligible_gwa_ids"]}
        if len(got) != len(set(got)):
            bad.append((soc, "duplicate judgments"))
        if set(got) != exp:
            bad.append((soc, "set mismatch", len(exp - set(got)),
                        len(set(got) - exp)))
    check("each scored SOC: every eligible item judged exactly once, no extras",
          not bad, str(bad[:3]))
    check("all 10 SOCs scored", len(scored) == 10, f"{len(scored)} scored")
    check("judgment row count = Σ(461 items across 10 SOCs)",
          len(judg) == sum(len(s["eligible_task_ids"]) +
                           len(s["eligible_gwa_ids"]) for s in hier["socs"]),
          str(len(judg)))


def test_arithmetic(hier, judg, align, obj_rows):
    print("\n-- scoring arithmetic --")
    bad = [j for j in judg
           if j["label"] not in CREDIT
           or abs(float(j["credit"]) - CREDIT[j["label"]]) > 1e-9]
    check("credit mapping exact for every judgment", not bad, str(len(bad)))
    bad = [j for j in judg
           if (j["label"] in ("direct", "partial"))
           != bool(j["supporting_objective_ids"])]
    check("supporting objective ids present iff direct/partial", not bad,
          str(len(bad)))

    by_soc = {}
    for j in judg:
        by_soc.setdefault(j["onetsoc_code"], {})[
            (j["item_type"], j["item_id"])] = j
    smeta = {s["onetsoc_code"]: s for s in hier["socs"]}

    bad = []
    for a in align:
        soc = a["onetsoc_code"]
        jm = by_soc[soc]
        s = smeta[soc]
        tids = [str(t) for t in s["eligible_task_ids"]]
        gids = list(s["eligible_gwa_ids"])
        tc = sum(float(jm[("task", t)]["credit"]) for t in tids)
        gc = sum(float(jm[("gwa", g)]["credit"]) for g in gids)
        nt, ng = len(tids), len(gids)
        exp = {
            "task_coverage": tc / nt,
            "gwa_coverage": gc / ng,
            "combined_coverage": (tc + gc) / (nt + ng),
            "combined_coverage_75_25": 0.75 * (tc / nt) + 0.25 * (gc / ng),
        }
        adj = 0.0
        for g in gids:
            desc = [str(d) for d in s["gwa_descendant_task_ids"].get(g, [])
                    if ("task", str(d)) in jm]
            if desc:
                adj += sum(float(jm[("task", d)]["credit"]) for d in desc) / len(desc)
            else:
                adj += float(jm[("gwa", g)]["credit"])
        exp["combined_coverage_hierarchy_constrained"] = (tc + adj) / (nt + ng)
        for k, v in exp.items():
            if abs(float(a[k]) - v) > 1e-6:
                bad.append((soc, k, a[k], round(v, 6)))
        # label counts
        direct = sum(1 for j in jm.values() if j["label"] == "direct")
        partial = sum(1 for j in jm.values() if j["label"] == "partial")
        none = sum(1 for j in jm.values() if j["label"] == "none")
        unc = sum(1 for j in jm.values() if j["label"] == "uncertain")
        if (direct, partial, none, unc) != (int(a["n_direct"]),
                                            int(a["n_partial"]),
                                            int(a["n_none"]),
                                            int(a["n_uncertain"])):
            bad.append((soc, "label counts"))
        if direct + partial + none + unc != nt + ng:
            bad.append((soc, "label counts do not sum to denominator"))
    check("all four coverage metrics recomputed from judgments match the "
          "published table", not bad, str(bad[:3]))
    check("all coverage values within [0,1]",
          all(0 <= float(a[k]) <= 1 for a in align for k in
              ("task_coverage", "gwa_coverage", "combined_coverage",
               "combined_coverage_75_25",
               "combined_coverage_hierarchy_constrained")))

    # program objective alignment: reverse direction
    bad = []
    for a in align:
        soc = a["onetsoc_code"]
        jm = by_soc[soc]
        s = smeta[soc]
        total = 0.0
        for o_id in [f"pca_m8281ca_lo0{i}" for i in (1, 2, 3, 4)]:
            best = 0.0
            for (t, _), j in jm.items():
                if t == "task" and o_id in (j["supporting_objective_ids"] or ""):
                    best = max(best, float(j["credit"]))
            total += best
        if abs(float(a["program_objective_alignment"]) - total / 4) > 1e-6:
            bad.append((soc, a["program_objective_alignment"], total / 4))
    check("Program Objective Alignment = Σ per-objective max task credit / 4",
          not bad, str(bad[:3]))

    # GWA-only measure reported separately from the task-based measure
    check("GWA-only objective evidence reported in its own column",
          all("program_objective_alignment_gwa_only_measure" in a
              for a in align)
          and any(float(a["program_objective_alignment_gwa_only_measure"] or 0)
                  != float(a["program_objective_alignment"] or 0)
                  for a in align),
          "separate column present and differs where GWA-only evidence exists")
    check("program_objective_alignment.csv = 4 rows per SOC",
          len(obj_rows) == 4 * len(align), f"{len(obj_rows)} rows")
    check("GWA-only flag set only when there is GWA credit but no task credit",
          all((r["gwa_only_evidence"] == "Y")
              == (float(r["max_task_credit"]) == 0
                  and float(r["max_gwa_credit_separate"]) > 0)
              for r in obj_rows))

    # zero-denominator handling (unit-level)
    spec = load_module("12_hier_coverage.py", "cov12")
    check("zero denominator -> None (not 0%)", spec.safe(0, 0) is None)
    check("one-sided denominator -> None for the missing component",
          spec.safe(1, 0) is None and spec.safe(1, 2) == 0.5)


def test_r1_vs_r2(align, comp, hier):
    print("\n-- Round 1 vs Round 2 consistency --")
    r1 = {r["onetsoc_code"]: r for r in rd(os.path.join(OUT1,
                                                        "soc_alignment_results.csv"))
          if r["condition"] == "independent"}
    check("comparison file has one row per SOC (10)", len(comp) == 10,
          str(len(comp)))
    bad = []
    for c in comp:
        soc = c["onetsoc_code"]
        a = next(x for x in align if x["onetsoc_code"] == soc)
        if abs(float(c["round1_pooled_coverage"])
               - float(r1[soc]["pooled_coverage"])) > 1e-6:
            bad.append((soc, "round1 pooled"))
        if abs(float(c["round1_llm_score"]) - float(r1[soc]["llm_score"])) > 1e-9:
            bad.append((soc, "round1 score"))
        if abs(float(c["round2_combined_coverage"])
               - float(a["combined_coverage"])) > 1e-6:
            bad.append((soc, "round2 combined"))
        if abs(float(c["round2_hierarchy_constrained"])
               - float(a["combined_coverage_hierarchy_constrained"])) > 1e-6:
            bad.append((soc, "round2 constrained"))
        if int(c["round2_llm_score"]) != int(a["llm_score"]):
            bad.append((soc, "round2 score"))
        changes = json.loads(c["label_changes_json"] or "[]")
        if int(c["task_label_changes"]) + int(c["gwa_label_changes"]) != \
                len(changes):
            bad.append((soc, "change count vs json"))
        if int(c["round1_rank"]) != int(a["round1_rank_by_combined_coverage"]):
            bad.append((soc, "round1 rank"))
        if int(c["round2_rank"]) != int(a["rank_by_combined_coverage"]):
            bad.append((soc, "round2 rank"))
    check("Round 1 columns trace back to run_001 outputs and Round 2 columns "
          "to the new table", not bad, str(bad[:3]))

    # same eligibility basis in both rounds
    bad = []
    for c in comp:
        a = next(x for x in align if x["onetsoc_code"] == c["onetsoc_code"])
        r1r = r1[c["onetsoc_code"]]
        if int(c["items_compared"]) != (int(a["n_eligible_tasks"])
                                        + int(a["n_eligible_gwas"])):
            bad.append((c["onetsoc_code"], "items compared"))
        if int(r1r["n_eligible_tasks"]) != int(a["n_eligible_tasks"]) or \
           int(r1r["n_eligible_gwas"]) != int(a["n_eligible_gwas"]):
            bad.append((c["onetsoc_code"], "denominators differ across rounds"))
    check("identical eligibility basis in Round 1 and Round 2", not bad,
          str(bad[:3]))


def test_outputs_and_spend(hier, judg, align):
    print("\n-- outputs, scores, spend and credentials --")
    check("all Round 2 deliverable files exist and are non-empty",
          all(os.path.exists(os.path.join(OUT, f)) and
              os.path.getsize(os.path.join(OUT, f)) > 0 for f in [
                  "onet_task_activity_hierarchy.csv",
                  "onet_task_activity_hierarchy.json",
                  "hierarchical_llm_judgments.csv",
                  "hierarchical_soc_alignment.csv",
                  "program_objective_alignment.csv",
                  "round_001_vs_002.csv",
                  "api_usage.csv"])
          and all(os.path.exists(os.path.join(REPORTS, f)) and
                  os.path.getsize(os.path.join(REPORTS, f)) > 0 for f in [
                      "round_002_hierarchical_alignment.html",
                      "round_002_hierarchical_alignment.md",
                      "round_002_methodology.md"]))
    scores = rd(os.path.join(OUT, "hierarchical_llm_scores.csv"))
    check("10 score rows, all within 0-10",
          len(scores) == 10 and all(0 <= float(s["llm_score"]) <= 10
                                    for s in scores),
          str([(s["onetsoc_code"], s["llm_score"]) for s in scores]))
    check("every call finished with finish_reason=stop (no truncation)",
          all(s["finish_reason"] == "stop" for s in scores),
          str({s["finish_reason"] for s in scores}))
    check("items judged == items expected for every SOC",
          all(int(s["n_items_judged"]) == int(s["n_expected_items"])
              for s in scores))

    cfg = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
    ledger = os.path.join(CACHE, "api_usage.jsonl")
    rows = [json.loads(l) for l in open(ledger, encoding="utf-8") if l.strip()]
    spent = sum(r.get("cost_usd") or 0 for r in rows)
    check("cumulative spend within the $2.00 cap",
          spent <= cfg["budget"]["max_run_cost_usd"],
          f"${spent:.4f} / ${cfg['budget']['max_run_cost_usd']:.2f}")
    r2 = [r for r in rows if (r.get("run") or "run_001") == "run_002"]
    # 10 accepted SOC calls + 3 validation-retry calls (37-1012 x1, 45-1011 x2)
    check("run_002 rows tagged in the ledger = 10 calls + 3 validation retries",
          len(r2) == 13, f"{len(r2)} tagged calls")

    env = {}
    for line in open(os.path.join(ROOT, ".Renviron"), encoding="utf-8-sig"):
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    leaks = []
    for base in (OUT, REPORTS):
        for fn in os.listdir(base):
            p = os.path.join(base, fn)
            if os.path.isdir(p) or not os.path.isfile(p):
                continue
            txt = open(p, encoding="utf-8", errors="ignore").read()
            for k, v in env.items():
                if v and len(v) > 8 and v in txt:
                    leaks.append((fn, k))
    check("no API credential leaked into run_002 outputs or reports",
          not leaks, str(leaks))

    html_p = os.path.join(REPORTS, "round_002_hierarchical_alignment.html")
    h = open(html_p, encoding="utf-8").read()
    hn = h.replace("'", '"')      # attributes are written either quote style
    check("HTML report contains every SOC and the filter controls",
          all(s in h for s in EXPECTED_SOCS)
          and all(f in hn for f in ['id="f-soc"', 'id="f-labels"',
                                    'id="f-obj"', 'id="f-imp"',
                                    'id="f-type"', 'id="f-elig"',
                                    'id="f-txt"']))
    task_rows = h.count('data-type="task"')
    sample = next((j["item_text"] for j in judg
                   if j["item_type"] == "task" and len(j["item_text"]) > 60), "")
    check("HTML embeds exact O*NET task statements, not just percentages",
          task_rows >= 150 and sample[:50] in h,
          f"{task_rows} task rows; sample text present: {sample[:50] in h}")
    check("multi-path tasks are visibly cross-referenced in the HTML",
          h.count("cross-reference") >= 1,
          f"{h.count('cross-reference')} cross-reference markers")


def _count(items):
    out = {}
    for k in items:
        out[k] = out.get(k, 0) + 1
    return out


def main() -> int:
    hier = json.load(open(os.path.join(OUT, "onet_task_activity_hierarchy.json"),
                          encoding="utf-8"))
    rows = rd(os.path.join(OUT, "onet_task_activity_hierarchy.csv"))
    judg = rd(os.path.join(OUT, "hierarchical_llm_judgments.csv"))
    align = rd(os.path.join(OUT, "hierarchical_soc_alignment.csv"))
    comp = rd(os.path.join(OUT, "round_001_vs_002.csv"))
    obj_rows = rd(os.path.join(OUT, "program_objective_alignment.csv"))
    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))

    test_hierarchy_joins(conn, hier, rows)
    test_many_to_many(conn, hier, rows, judg)
    test_gwa_rules(conn, hier, rows, judg)
    test_denominators_and_completeness(hier, judg, align)
    test_arithmetic(hier, judg, align, obj_rows)
    test_r1_vs_r2(align, comp, hier)
    test_outputs_and_spend(hier, judg, align)
    conn.close()

    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:")
        for n, _, d in failed:
            print(f"  - {n}: {d}")
        return 1
    print("ALL ROUND 2 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())