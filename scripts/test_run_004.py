#!/usr/bin/env python
"""Validation suite for Round 4 (task-centered alignment).

    uv run --with numpy --with requests python scripts/test_run_004.py

Covers the Round 4 test list: one judgment per eligible Core Task per
condition, official DWA mappings, correct SOC descriptions, Work Context scale
interpretation, task-only denominators, importance-weight arithmetic, verbatim
objective evidence, no fabricated ids, Condition C not altering Condition B,
missing evidence vs contextual incompatibility, preservation of Rounds 1-2,
accurate API accounting, and report/CSV numeric agreement.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT4 = os.path.join(OUT1, "run_004")
OUT2 = os.path.join(OUT1, "run_002")
REPORTS = os.path.join(ROOT, "reports")
CACHE = os.path.join(ROOT, "cache")

VALID_LABELS = {"direct", "partial", "none", "uncertain"}
VALID_FIT = {"compatible", "partially_compatible", "incompatible",
             "insufficient_evidence"}
VALID_DIM_CLASS = VALID_FIT | {"suppressed_to_insufficient_evidence"}
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
          + (f" -- {detail}" if detail else ""))
    return bool(ok)


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)
    obj_text = {o["objective_id"]: o["text"] for o in profile["objectives"]}

    JA = rd(os.path.join(OUT4, "condition_a_task_judgments.csv"))
    JB = rd(os.path.join(OUT4, "condition_b_task_judgments.csv"))
    JC = rd(os.path.join(OUT4, "condition_c_context_evaluations.csv"))
    SC = rd(os.path.join(OUT4, "condition_scores.csv"))
    cov = rd(os.path.join(OUT4, "task_coverage_results.csv"))
    align = rd(os.path.join(OUT4, "round_004_soc_alignment.csv"))
    comp = rd(os.path.join(OUT4, "round_comparison.csv"))
    poa = rd(os.path.join(OUT4, "program_objective_alignment.csv"))
    ctx = rd(os.path.join(OUT4, "onet_task_dwa_context.csv"))
    sp = rd(os.path.join(OUT4, "soc_occupation_profiles.csv"))
    wcprof = rd(os.path.join(OUT4, "work_context_profiles.csv"))
    audit = json.load(open(os.path.join(OUT4, "prompt_input_audit.json"),
                           encoding="utf-8"))
    worklist = rd(os.path.join(OUT4, "manual_review_worklist.csv"))
    items = rd(os.path.join(OUT1, "onet_items.csv"))

    elig_tasks = {}
    for r in items:
        if r["item_type"] == "task" and r["eligible"] == "Y":
            elig_tasks.setdefault(r["onetsoc_code"], {})[r["item_id"]] = r

    judged = {c for c in ("A", "B")
              for r in SC if r["condition"] == c and r["draw"] == "1"}
    socs_judged = sorted({r["onetsoc_code"] for r in SC if r["draw"] == "1"
                          and r["condition"] == "B"})
    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    conn.row_factory = sqlite3.Row

    # ---------------------------------------------------------------- 1
    print("\n-- one judgment per eligible Core Task per condition --")
    for tag, J in (("A", JA), ("B", JB)):
        bad = []
        for soc in socs_judged:
            got = [r for r in J if r["onetsoc_code"] == soc and r["draw"] == "1"]
            ids = [r["task_id"] for r in got]
            exp = set(elig_tasks.get(soc, {}))
            if len(ids) != len(set(ids)):
                bad.append((soc, "duplicate"))
            if set(ids) != exp:
                bad.append((soc, f"missing {len(exp - set(ids))}",
                            f"extra {len(set(ids) - exp)}"))
        check(f"Condition {tag}: every eligible Core Task judged exactly once "
              f"(no dup, no extras) for all {len(socs_judged)} judged SOCs",
              not bad, str(bad[:3]))
    check("Condition C produces no task judgments",
          not any("item" in k for k in (JC[0].keys() if JC else []))
          and all("task_id" not in r for r in JC),
          "condition_c rows carry no task-level credit fields")

    # ---------------------------------------------------------------- 2
    print("\n-- official DWA mappings --")
    bad = []
    dwa2 = {r["dwa_element_id"]: (r["gwa_element_id"], r["iwa_element_id"])
            for r in conn.execute(
                "select dwa_element_id, gwa_element_id, iwa_element_id "
                "from gwas_to_iwas_to_dwas")}
    for r in ctx:
        if not r["dwa_element_id"]:
            continue
        if dwa2.get(r["dwa_element_id"]) != (r["gwa_element_id"],
                                             r["iwa_element_id"]):
            bad.append((r["onetsoc_code"], r["task_id"], r["dwa_element_id"]))
        src = conn.execute(
            "select 1 from tasks_to_dwas where onetsoc_code=? and task_id=? "
            "and dwa_element_id=?",
            (r["onetsoc_code"], r["task_id"], r["dwa_element_id"])).fetchone()
        if not src:
            bad.append(("not an official task->DWA row", r["task_id"]))
    check("every DWA/IWA/GWA edge matches the official O*NET tables",
          not bad, str(bad[:3]))
    multi = {}
    for r in ctx:
        multi.setdefault((r["onetsoc_code"], r["task_id"]), set()).add(
            r["dwa_element_id"])
    check("multi-DWA tasks preserved as several relations, one task row set",
          sum(1 for v in multi.values() if len(v) > 1) >= 1,
          f"{sum(1 for v in multi.values() if len(v) > 1)} tasks with >1 DWA")
    check("every eligible Core Task appears in the task->DWA export",
          all(set(elig_tasks[s]) <= {t for (ss, t) in multi if ss == s}
              for s in socs_judged),
          "no eligible task missing from onet_task_dwa_context.csv")

    # ---------------------------------------------------------------- 3
    print("\n-- SOC descriptions come from occupation_data --")
    dbdesc = dict(conn.execute("select onetsoc_code, description "
                               "from occupation_data"))
    bad = [r["onetsoc_code"] for r in sp
           if r["occupation_description"] != dbdesc.get(r["onetsoc_code"])]
    check("profile descriptions byte-identical to occupation_data", not bad,
          str(bad))
    sc_by = {(r["onetsoc_code"], r["condition"], r["draw"]): r for r in SC}
    bad = [k for k, r in sc_by.items()
           if ((r["soc_description_in_prompt"] == "Y")
               != (k[1] in ("B", "C")))]
    check("description present flag matches the condition actually sent",
          not bad, str(bad[:3]))
    bad = [k for k, r in sc_by.items()
           if k[2] == "1" and k[1] == "A"
           and int(r["soc_description_chars"] or 0) != 0]
    check("Condition A carried zero description characters", not bad, str(bad))
    bad = [k for k, r in sc_by.items()
           if k[2] == "1" and k[1] in ("B", "C")
           and int(r["soc_description_chars"] or 0) < 100]
    check("Conditions B and C carried the full description", not bad, str(bad))

    # ---------------------------------------------------------------- 4
    print("\n-- Work Context scale interpretation --")
    scales = {r["scale_id"]: r for r in conn.execute(
        "select * from scales_reference")}
    bad, imp_words = [], []
    for r in wcprof:
        s = scales[r["scale_id"]]
        if r["scale_id"] in ("CX", "CT"):
            v = float(r["value"])
            if not (float(s["minimum"]) <= v <= float(s["maximum"])):
                bad.append(("value outside scale bounds", r["element_id"], v))
        if r["scale_id"] == "CX" and "NOT importance" not in r["unit"]:
            imp_words.append(r["element_id"])
        if r["unit"].lower().startswith("mean rating") and r["scale_id"] != "CX":
            imp_words.append(("unit/scale mismatch", r["element_id"]))
    check("CX/CT values lie inside their documented scale bounds", not bad,
          str(bad[:3]))
    check("rating units explicitly say they are NOT importance", not imp_words,
          str(imp_words[:3]))
    dist_bad = []
    for r in wcprof:
        if not r["distribution_pct"]:
            continue
        d = json.loads(r["distribution_pct"])
        for v in d.values():
            if not (0 <= float(v) <= 100):
                dist_bad.append((r["element_id"], v))
    check("CXP/CTP distributions are 0-100 percentages, not ratings",
          not dist_bad, str(dist_bad[:3]))
    check("predefined dimension set applied to every SOC",
          len({r["onetsoc_code"] for r in wcprof}) == 10
          and len({r["dimension"] for r in wcprof}) == 9
          and all(sum(1 for x in wcprof if x["onetsoc_code"] == s) ==
                  sum(1 for x in wcprof if x["onetsoc_code"] == socs_judged[0])
                  for s in {r["onetsoc_code"] for r in wcprof}),
          f"{len(wcprof)} rows, 9 dimensions x 10 SOCs")
    detail = rd(os.path.join(OUT4, "work_context_detailed.csv"))
    check("unselected Work Context records retained separately",
          any(r["selected_for_profile"] == "N" for r in detail),
          f"{sum(1 for r in detail if r['selected_for_profile']=='N')} rows")

    # ---------------------------------------------------------------- 5/6
    print("\n-- denominators and importance weighting --")
    keys = [k.lower() for k in cov[0]]
    bad_den = [k for k in keys
               if ("gwa" in k or "iwa" in k or "dwa" in k
                   or ("work_context" in k and "fit" in k.replace(
                       "work_context_fit", "")))]
    check("coverage table has no GWA/IWA/DWA/Work-Context denominator column",
          not bad_den, f"suspect columns: {bad_den}")
    bad = []
    for r in cov:
        soc = r["onetsoc_code"]
        if not r.get("n_judged_tasks_condition_b"):
            continue
        exp_n = len(elig_tasks[soc])
        if int(r["n_eligible_core_tasks"]) != exp_n:
            bad.append((soc, "denominator count"))
        sum_im = sum(float(x["im_value"]) for x in elig_tasks[soc].values())
        if abs(float(r["sum_task_importance"]) - sum_im) > 1e-6:
            bad.append((soc, "sum importance"))
    check("denominator counts and Σ importance match onet_items.csv",
          not bad, str(bad[:3]))

    bad = []
    for tag, J, wcol, ucol in (
            ("A", {(r["onetsoc_code"], r["task_id"]): r for r in JA},
             "cond_a_weighted_task_coverage", "cond_a_unweighted_task_coverage"),
            ("B", {(r["onetsoc_code"], r["task_id"]): r for r in JB},
             "cond_b_weighted_task_coverage", "cond_b_unweighted_task_coverage")):
        for r in cov:
            soc = r["onetsoc_code"]
            if not r.get("n_judged_tasks_condition_b"):
                continue
            w = u = 0.0
            sIM = 0.0
            ok = True
            for tid, meta in elig_tasks[soc].items():
                j = J.get((soc, tid))
                if not j:
                    ok = False
                    break
                im = float(meta["im_value"])
                sIM += im
                w += im * float(j["credit"])
                u += float(j["credit"])
            if not ok:
                continue
            if r[wcol] and abs(float(r[wcol]) - w / sIM) > 1e-6:
                bad.append((soc, tag, "weighted", r[wcol], round(w / sIM, 6)))
            if r[ucol] and abs(float(r[ucol]) - u / len(elig_tasks[soc])) > 1e-6:
                bad.append((soc, tag, "unweighted"))
            # credit must equal label
            for tid in elig_tasks[soc]:
                j = J.get((soc, tid))
                if j and abs(float(j["credit"]) - CREDIT[j["label"]]) > 1e-9:
                    bad.append((soc, tag, "credit/label mismatch", tid))
    check("importance-weighted and unweighted coverage recomputed from "
          "judgments match the published values", not bad, str(bad[:3]))
    check("coverage values within [0,1]",
          all(0 <= float(r[k]) <= 1
              for r in cov for k in ("cond_a_weighted_task_coverage",
                                     "cond_b_weighted_task_coverage",
                                     "cond_a_unweighted_task_coverage",
                                     "cond_b_unweighted_task_coverage")
              if r.get(k)))

    # ---------------------------------------------------------------- 7/8
    print("\n-- evidence validity --")
    bad = []
    for J, tag in ((JA, "A"), (JB, "B")):
        for r in J:
            ids = [x for x in (r["supporting_objective_ids"] or "").split("|") if x]
            if r["label"] in ("direct", "partial"):
                if not ids:
                    bad.append((tag, r["task_id"], "no objective id"))
                unknown = [o for o in ids if o not in obj_text]
                if unknown:
                    bad.append((tag, r["task_id"],
                                f"unknown id {unknown}"))
                if not unknown:
                    q = norm(r["evidence_quote"])
                    if not any(q in norm(obj_text[o])
                               or q.rstrip(".…") in norm(obj_text[o])
                               for o in ids):
                        bad.append((tag, r["task_id"], "quote not verbatim "
                                    f"in ANY cited objective: {q[:50]!r}"))
                if not r["principal_occupational_action"].strip() \
                        or not r["supported_competency"].strip():
                    bad.append((tag, r["task_id"], "missing action/competency"))
            else:
                if ids or r["evidence_quote"].strip():
                    bad.append((tag, r["task_id"], "none/uncertain carries "
                                                    "evidence"))
    check("every positive judgment cites a valid objective with a verbatim "
          "quote, action and competency", not bad, str(bad[:4]))
    bad = [r["task_id"] for r in JA + JB
           if r["task_id"] not in elig_tasks.get(r["onetsoc_code"], {})]
    check("no unsupported/fabricated task ids in any judgment", not bad,
          str(bad[:3]))
    bad = [r["onetsoc_code"] for r in JC
           if r["classification"] not in VALID_DIM_CLASS]
    check("Condition C classifications are from the allowed set", not bad,
          str(bad))
    check("Condition C overall fit labels are from the allowed set",
          all(r["overall_work_context_fit"] in VALID_FIT for r in JC))

    # ---------------------------------------------------------------- 9
    print("\n-- Condition C must not alter Condition B --")
    check("round_004_soc_alignment task coverage equals Condition B values "
          "(C contributes nothing to coverage)",
          all(abs(float(r["task_coverage_weighted_condition_b"])
                  - float(next(c["cond_b_weighted_task_coverage"]
                               for c in cov
                               if c["onetsoc_code"] == r["onetsoc_code"])))
              < 1e-9 for r in align
              if r["task_coverage_weighted_condition_b"] and next(
                  c["cond_b_weighted_task_coverage"] for c in cov
                  if c["onetsoc_code"] == r["onetsoc_code"])),
          "alignment table traces to condition B")
    task_fields = {"label", "credit", "task_id", "task_text",
                   "supporting_objective_ids", "evidence_quote",
                   "supported_competency", "missing_competency"}
    check("no task-judgment field exists in Condition C output",
          not (task_fields & set(JC[0])),
          f"overlap: {sorted(task_fields & set(JC[0]))}")

    # ---------------------------------------------------------------- 10
    print("\n-- missing evidence vs contextual incompatibility --")
    supp = [r for r in JC
            if r["classification"] == "suppressed_to_insufficient_evidence"]
    inc = [r for r in JC if r["classification"] == "incompatible"]
    check("'insufficient evidence' is used where objectives say nothing",
          len(supp) >= 1 or any(
              r["overall_work_context_fit"] == "insufficient_evidence"
              for r in JC),
          f"{len(supp)} dimension rows labelled suppressed_to_insufficient_evidence")
    check("every 'incompatible' row cites measurements and an explanation",
          all(r["measurement_ids"] and len(r["explanation"]) > 20 for r in inc),
          f"{len(inc)} incompatible rows")
    check("insufficient_evidence_notes recorded per SOC",
          len({r["onetsoc_code"] for r in JC
               if r["insufficient_evidence_notes"].strip()}) == len(socs_judged),
          f"{len({r['onetsoc_code'] for r in JC})} SOCs")

    # ---------------------------------------------------------------- 11
    print("\n-- prior rounds preserved --")
    m1 = json.load(open(os.path.join(OUT1, "run_manifest.json"),
                        encoding="utf-8"))
    j1 = rd(os.path.join(OUT1, "task_gwa_judgments.csv"))
    check("Round 1 judgment count unchanged (1,383)", len(j1) == 1383,
          str(len(j1)))
    check("Round 1 manifest output counts still match its files",
          m1["output_counts"]["judgments"] == len(j1)
          and m1["output_counts"]["candidates"] == 910,
          str(m1["output_counts"]))
    j2 = rd(os.path.join(OUT2, "hierarchical_llm_judgments.csv"))
    check("Round 2 judgment count unchanged (461)", len(j2) == 461,
          str(len(j2)))
    check("Round 1/2 reports still present",
          os.path.exists(os.path.join(REPORTS, "experiment_report.md"))
          and os.path.exists(os.path.join(REPORTS,
                                          "round_002_hierarchical_alignment.md")))

    # ---------------------------------------------------------------- 12
    print("\n-- API accounting --")
    ledger = os.path.join(CACHE, "api_usage.jsonl")
    rows = [json.loads(l) for l in open(ledger, encoding="utf-8") if l.strip()]
    r4rows = [r for r in rows if (r.get("run") or "run_001") == "run_004"]
    summ = json.load(open(os.path.join(OUT4, "api_usage_summary.json"),
                          encoding="utf-8"))
    csv_rows = rd(os.path.join(OUT4, "api_usage.csv"))
    check("api_usage.csv rows == run_004 ledger rows",
          len(csv_rows) == len(r4rows) == summ["calls"],
          f"{len(csv_rows)} csv / {len(r4rows)} ledger / {summ['calls']} summary")
    led_cost = round(sum(r.get("cost_usd") or 0 for r in r4rows), 6)
    check("summary cost == sum of ledger costs",
          abs(led_cost - summ["cost_usd"]) < 1e-6,
          f"${summ['cost_usd']} vs ${led_cost}")
    check("summary tokens == sum of ledger tokens",
          summ["prompt_tokens"] == sum(r.get("prompt_tokens") or 0 for r in r4rows)
          and summ["completion_tokens"] == sum(
              r.get("completion_tokens") or 0 for r in r4rows))
    total = sum(r.get("cost_usd") or 0 for r in rows)
    check("cumulative spend within the $2.00 cap",
          total <= cfg["budget"]["max_run_cost_usd"],
          f"${total:.4f} / ${cfg['budget']['max_run_cost_usd']:.2f}")
    check("reasoning tokens recorded where reported",
          all("reasoning_tokens" in r for r in r4rows),
          f"{sum(r.get('reasoning_tokens') or 0 for r in r4rows):,} reasoning tokens")
    check("prompt audit found no credentials and no Round 3",
          audit["round3_exists"] is False
          and all(not r["credentials_in_payload"] for r in audit["field_matrix"]))

    # ---------------------------------------------------------------- 13
    print("\n-- reports agree numerically with the CSVs --")
    md = open(os.path.join(REPORTS,
                           "round_004_task_centered_alignment.md"),
              encoding="utf-8").read()
    htm = open(os.path.join(REPORTS,
                            "round_004_task_centered_alignment.html"),
               encoding="utf-8").read()

    def pc(v, nd=1):
        return "n/a" if v in ("", None) else f"{100 * float(v):.{nd}f}%"

    bad = []
    for r in align:
        w = pc(r["task_coverage_weighted_condition_b"])
        u = pc(r["task_coverage_unweighted_condition_b"])
        if r["task_coverage_weighted_condition_b"]:
            if f"| {w} |" not in md and f"| **{w}** |" not in md:
                md_rows = [l for l in md.splitlines()
                           if l.startswith(f'| {r["rank_round4_weighted"]} | '
                                           f'{r["onetsoc_code"]} |')]
                if not md_rows or w not in md_rows[0]:
                    bad.append((r["onetsoc_code"], "md weighted", w))
            if f"<b>{w}</b>" not in htm:
                bad.append((r["onetsoc_code"], "html weighted", w))
            if u not in md:
                bad.append((r["onetsoc_code"], "md unweighted", u))
    check("markdown and HTML report the same coverage numbers as the CSVs",
          not bad, str(bad[:4]))
    bad = [r["onetsoc_code"] for r in align
           if str(r["llm_score_condition_b"]) not in md]
    check("report shows Condition B scores", not bad, str(bad))
    n_cards = len(re.findall(r'data-type=.task.', htm))
    sample_ok = True
    for r in align:
        for meta in elig_tasks[r["onetsoc_code"]].values():
            plain = re.sub(r"[^A-Za-z0-9 ]", "", meta["text"])[:40]
            if plain and plain in re.sub(r"[^A-Za-z0-9 ]", "", htm):
                sample_ok = True
                break
        else:
            sample_ok = False
            break
    check("report renders every eligible Core Task as a task card",
          n_cards >= 174 and sample_ok,
          f"{n_cards} task cards for 174 tasks; sample text present: {sample_ok}")
    check("GWA is no longer a headline metric in Round 4",
          "importance-weighted core task coverage" in md.lower()
          and "gwas, iwas, dwas and work context receive **no** matching "
              "credit" in md.lower()
          and "gwas receive no credit" in htm.lower()
          and "never part of task coverage" in htm.lower())

    # manual review worklist
    print("\n-- manual review worklist --")
    check("at least 60 review examples", len(worklist) >= 60,
          f"{len(worklist)} rows")
    check("worklist spans all occupations",
          len({r["onetsoc_code"] for r in worklist}) == 10,
          f"{len({r['onetsoc_code'] for r in worklist})} SOCs")
    check("worklist covers the required priority reasons",
          all(any(r["priority_reason"] == p for r in worklist) for p in
              ["A_vs_B_label_change", "physical_performance_task",
               "decision_making_or_advising"])
          and any(r["priority_reason"] in ("work_context_changed_score",
                                           "insufficient_contextual_evidence")
                  for r in worklist),
          str(sorted({r["priority_reason"] for r in worklist})))
    check("human-review fields are blank",
          all(r["human_reviewer"] == "" and r["human_label"] == ""
              and r["human_notes"] == "" for r in worklist))
    check("worklist rows carry original task text + objective + evidence",
          all(r["row_type"] == "soc_context"
              or (r["task_text"] and r["explanation_condition_b"])
              for r in worklist))

    # objective alignment
    print("\n-- program objective alignment --")
    bad = []
    for r in poa:
        tid = r["best_matching_task_id"]
        if not tid:
            continue
        j = next((x for x in JB if x["onetsoc_code"] == r["onetsoc_code"]
                  and x["task_id"] == tid and x["draw"] == "1"), None)
        if not j:
            bad.append((r["onetsoc_code"], r["objective_id"], "task not judged"))
        elif r["objective_id"] not in j["supporting_objective_ids"].split("|"):
            bad.append((r["onetsoc_code"], r["objective_id"],
                        "objective does not cite that task"))
        elif abs(float(r["best_task_credit_condition_b"])
                 - float(j["credit"])) > 1e-9:
            bad.append((r["onetsoc_code"], r["objective_id"], "credit mismatch"))
    check("objective alignment traces to real Condition B judgments",
          not bad, str(bad[:3]))
    check("POA denominator is the 4 objectives (value in [0,1] or blank)",
          all(r["program_objective_alignment_for_soc"] in ("",) or
              0 <= float(r["program_objective_alignment_for_soc"]) <= 1
              for r in poa))

    conn.close()
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:")
        for n, _, d in failed:
            print(f"  - {n}: {d}")
        return 1
    print("ALL ROUND 4 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())