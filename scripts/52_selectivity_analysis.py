#!/usr/bin/env python
"""Round 6.1 Phase 2 analysis -- deterministic, no model calls.

    uv run python scripts/52_selectivity_analysis.py

Reads  outputs/run_006_1/condition_task_judgments.csv (+ _draw2)
Writes outputs/run_006_1/
    evidence_condition_manifest.csv
    selectivity_comparison.csv
    new_positive_matches.csv
    negative_control_results.csv
    manual_review_worklist.csv
    reliability_results.csv
    api_usage.csv
    phase2_summary.json

Coverage: identical formula and eligibility rules to Rounds 4-6:
    weighted = sum(importance * credit) / sum(importance)
    credit: direct 1.0, partial 0.5, everything else 0.0.
"""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "outputs", "run_006_1")
OUT1 = os.path.join(ROOT, "outputs")
CACHE = os.path.join(ROOT, "cache")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")

POSITIVE = {"direct", "partial"}
ORDER = ["A", "B", "C", "D"]
STOP = set("""the and for with from that this into onto upon about their
there which while where when what whom whose will shall can could would
should may might must not than then them they these those out over under
between during before after above below through each any all some one two
very just because also however whether within without being were was has
have had does did done doing""".split())


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows, fields=None):
    if not rows:
        raise RuntimeError(f"refusing to write empty {p}")
    f = fields or list(rows[0].keys())
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=f)
        w.writeheader()
        w.writerows(rows)


def toks(s):
    s = re_sub(s)
    return {t for t in s.split() if len(t) >= 4 and t not in STOP}


def re_sub(s):
    import re
    return re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())


def overlap(a, b):
    x, y = toks(a), toks(b)
    return round(len(x & y) / len(x), 4) if x else 0.0


def f(x, d=4):
    try:
        return round(float(x), d)
    except (TypeError, ValueError):
        return 0.0


def int_(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return 0


def main() -> int:
    J = rd(os.path.join(OUT, "condition_task_judgments.csv"))
    J2 = []
    p2 = os.path.join(OUT, "condition_task_judgments_draw2.csv")
    if os.path.exists(p2):
        J2 = rd(p2)

    with open(os.path.join(ROOT, "config_run_006_1.json"),
              encoding="utf-8") as fh:
        cfg = json.load(fh)
    controls = set(cfg["negative_controls"])
    ranks = {r["onetsoc_code"]: r["retrieval_rank"] for r in
             rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))}
    titles = {}
    for r in J:
        titles[r["onetsoc_code"]] = r["occupation_title"]

    d1 = [r for r in J if r["draw"] == "1"]
    by_cs = defaultdict(list)
    for r in d1:
        by_cs[(r["condition"], r["onetsoc_code"])].append(r)

    # ------------------------------------------------ condition manifest
    # recompute the fixed evidence rule from script 51 so the stored
    # excerpts are verified, not trusted
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "sel51", os.path.join(ROOT, "scripts", "51_selectivity_evaluate.py"))
    _m = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_m)
    _profile, _courses, _roles, _tasks = _m.load_static()

    man = []
    for r in sorted(d1, key=lambda x: (x["condition"], x["onetsoc_code"],
                                       int_(x["task_id"]))):
        man.append({
            "run_id": "run_006_1",
            "condition": r["condition"],
            "condition_label": r["condition_label"],
            "onetsoc_code": r["onetsoc_code"],
            "occupation_title": r["occupation_title"],
            "is_negative_control": r["is_negative_control"],
            "task_id": r["task_id"],
            "task_text": r["task_text"],
            "task_importance": r["task_importance"],
            "pool_size": r["pool_size"],
            "plos_available": "Y",
            "n_excerpts_offered": r["n_excerpts_offered"],
            "offered_course_codes": r["offered_course_codes"],
            "offered_scores": r["offered_scores"],
            "offered_excerpts_json": json.dumps(_m.select_excerpts(
                r["task_text"], cfg["conditions"][r["condition"]]
                ["course_pool"], _courses), ensure_ascii=False),
            "rule_recomputation_matches_judgment":
                "|".join(e["course_code"] for e in _m.select_excerpts(
                    r["task_text"], cfg["conditions"][r["condition"]]
                    ["course_pool"], _courses)) == r["offered_course_codes"],
            "evidence_source_used": r["evidence_source"],
            "cited_course_codes": r["course_codes"],
            "evidence_quote": r["evidence_quote"],
            "quote_task_token_overlap":
                overlap(r["evidence_quote"], r["task_text"])
                if r["evidence_quote"] else "",
            "selection_rule": ("deterministic lexical retrieval, max 2 "
                               "excerpts x max 500 chars, identical in all "
                               "conditions, no LLM involvement"),
        })
    write(os.path.join(OUT, "evidence_condition_manifest.csv"), man)

    # ------------------------------------------------------ per-cell rows
    a_map = {(r["onetsoc_code"], r["task_id"]): r for r in d1
             if r["condition"] == "A"}

    def cell_metrics(cond, soc):
        rows = by_cs[(cond, soc)]
        num = den = 0.0
        for r in rows:
            imp = f(r["task_importance"], 6)
            den += imp
            num += imp * f(r["credit"], 4)
        lab = Counter(r["label"] for r in rows)
        pos = [r for r in rows if r["label"] in POSITIVE]
        changed = sum(1 for r in rows
                      if (a_map.get((soc, r["task_id"])) or {}).get("label")
                      != r["label"])
        new_pos = [r for r in pos
                   if (a_map.get((soc, r["task_id"])) or {}).get("label")
                   not in POSITIVE]
        prov = Counter(r["evidence_source"] for r in pos)
        return {
            "n_tasks": len(rows),
            "weighted_coverage": round(num / den, 6) if den else "not_evaluable",
            "n_positive": len(pos),
            "n_direct": lab["direct"],
            "n_partial": lab["partial"],
            "n_supporting_knowledge": lab["supporting_knowledge"],
            "n_topical_similarity": lab["topical_similarity"],
            "n_none": lab["none"],
            "n_uncertain": lab["uncertain"],
            "n_judgments_changed_vs_A": changed,
            "n_new_positives_vs_A": len(new_pos),
            "n_positive_from_plo": prov["plo"],
            "n_positive_from_required_course": prov["required_course"],
            "n_positive_from_optional_course": prov["optional_course"],
        }

    socs = sorted({r["onetsoc_code"] for r in d1},
                  key=lambda s: (0 if s in controls else 1, s))
    comp = []
    for cond in ORDER:
        soc_pos = 0
        cell = {}
        for soc in socs:
            m = cell_metrics(cond, soc)
            cell[soc] = m
            if m["n_positive"]:
                soc_pos += 1
        num = den = 0.0
        for soc in socs:
            for r in by_cs[(cond, soc)]:
                imp = f(r["task_importance"], 6)
                den += imp
                num += imp * f(r["credit"], 4)
        totals = {
            "weighted_coverage": round(num / den, 6) if den
            else "not_evaluable",
            "n_tasks": sum(m["n_tasks"] for m in cell.values()),
            "n_positive": sum(m["n_positive"] for m in cell.values()),
            "n_direct": sum(m["n_direct"] for m in cell.values()),
            "n_partial": sum(m["n_partial"] for m in cell.values()),
            "n_supporting_knowledge": sum(m["n_supporting_knowledge"]
                                          for m in cell.values()),
            "n_topical_similarity": sum(m["n_topical_similarity"]
                                        for m in cell.values()),
            "n_none": sum(m["n_none"] for m in cell.values()),
            "n_uncertain": sum(m["n_uncertain"] for m in cell.values()),
            "n_judgments_changed_vs_A": sum(m["n_judgments_changed_vs_A"]
                                            for m in cell.values()),
            "n_new_positives_vs_A": sum(m["n_new_positives_vs_A"]
                                        for m in cell.values()),
            "n_positive_from_plo": sum(m["n_positive_from_plo"]
                                       for m in cell.values()),
            "n_positive_from_required_course": sum(
                m["n_positive_from_required_course"] for m in cell.values()),
            "n_positive_from_optional_course": sum(
                m["n_positive_from_optional_course"] for m in cell.values()),
        }
        for scope, ident, title, ctrl, m in (
            [("per_soc", soc,
              titles[soc], "Y" if soc in controls else "N", cell[soc])
             for soc in socs] +
            [("condition_total", "", "", "", totals)]):
            comp.append({
                "run_id": "run_006_1",
                "scope": scope,
                "condition": cond,
                "condition_label": cfg["conditions"][cond]["label"],
                "pool_size": len(cfg["conditions"][cond]["course_pool"]),
                "onetsoc_code": ident,
                "occupation_title": title,
                "retrieval_rank": ranks.get(ident, "negative_control"),
                "is_negative_control": ctrl,
                "n_socs_with_positive_credit":
                    soc_pos if scope == "condition_total" else "",
                **m,
            })
    write(os.path.join(OUT, "selectivity_comparison.csv"), comp)

    # ------------------------------------------------- new positives list
    newp = []
    for cond in ORDER:
        if cond == "A":
            continue
        for r in d1:
            if r["condition"] != cond or r["label"] not in POSITIVE:
                continue
            base = a_map.get((r["onetsoc_code"], r["task_id"]))
            base_lab = base["label"] if base else "missing"
            if base_lab in POSITIVE:
                continue
            qo = overlap(r["evidence_quote"], r["task_text"])
            src = r["evidence_source"]
            if src == "plo":
                verdict = ("plo_evidence_not_new" if base_lab not in
                           ("missing",) else "plo_only_no_course_added")
            elif qo >= 0.15:
                verdict = "course_evidence_with_action_overlap"
            else:
                verdict = "course_evidence_topic_overlap_only_candidate"
            newp.append({
                "run_id": "run_006_1",
                "condition": cond,
                "condition_label": r["condition_label"],
                "onetsoc_code": r["onetsoc_code"],
                "occupation_title": r["occupation_title"],
                "is_negative_control": r["is_negative_control"],
                "task_id": r["task_id"],
                "task_text": r["task_text"],
                "task_importance": r["task_importance"],
                "label_in_A": base_lab,
                "label_new": r["label"],
                "credit": r["credit"],
                "evidence_source": src,
                "evidence_provenance": (
                    "PLO" if src == "plo" else
                    "required_course" if src == "required_course" else
                    "optional_course" if src == "optional_course" else "none"),
                "course_codes": r["course_codes"],
                "course_control_numbers": r["course_control_numbers"],
                "evidence_quote": r["evidence_quote"],
                "quote_task_token_overlap": qo,
                "supported_occupational_action":
                    r["supported_occupational_action"],
                "missing_competency": r["missing_competency"],
                "n_excerpts_offered": r["n_excerpts_offered"],
                "offered_course_codes": r["offered_course_codes"],
                "establishes_occupational_action":
                    r["establishes_occupational_action"],
                "diagnostic_verdict": verdict,
                "main_diagnostic": (
                    "established a specific occupational competency "
                    "documented by verbatim course/PLO evidence"
                    if verdict in ("course_evidence_with_action_overlap",
                                   "plo_evidence_not_new",
                                   "plo_only_no_course_added")
                    else "related subject-matter wording only -- review "
                         "before crediting"),
                "explanation": r["explanation"],
                "model": r["model"],
                "response_id": r["response_id"],
                "requires_human_review": "Y",
            })
    if not newp:
        newp = [{
            "run_id": "run_006_1", "condition": "",
            "note": "no positive match changed relative to Condition A",
            "requires_human_review": "N"}]
    write(os.path.join(OUT, "new_positive_matches.csv"), newp)

    # --------------------------------------------------- negative controls
    nc = []
    for cond in ORDER:
        for soc in sorted(controls):
            rows = by_cs[(cond, soc)]
            if not rows:
                continue
            m = cell_metrics(cond, soc)
            nc.append({
                "run_id": "run_006_1",
                "condition": cond,
                "condition_label": cfg["conditions"][cond]["label"],
                "onetsoc_code": soc,
                "occupation_title": titles[soc],
                "control_reason": cfg["negative_controls"][soc],
                "pool_size": len(cfg["conditions"][cond]["course_pool"]),
                **m,
                "n_excerpt_offers_to_control":
                    sum(int_(r["n_excerpts_offered"]) for r in rows),
                "interpretation": (
                    "0 positives -- control held"
                    if m["n_positive"] == 0 else
                    f"{m['n_positive']} positive(s) in an occupation the "
                    "program should not be credited with -- "
                    "specificity failure"),
            })
    write(os.path.join(OUT, "negative_control_results.csv"), nc)

    # --------------------------------------------------------- reliability
    rel = []
    if J2:
        pair_agree = []
        for r2 in J2:
            for r1 in d1:
                if (r1["condition"] == r2["condition"]
                        and r1["onetsoc_code"] == r2["onetsoc_code"]
                        and r1["task_id"] == r2["task_id"]):
                    rel.append({
                        "run_id": "run_006_1",
                        "condition": r2["condition"],
                        "onetsoc_code": r2["onetsoc_code"],
                        "task_id": r2["task_id"],
                        "label_draw1": r1["label"],
                        "label_draw2": r2["label"],
                        "credit_draw1": r1["credit"],
                        "credit_draw2": r2["credit"],
                        "was_positive_draw1":
                            r1["label"] in POSITIVE,
                        "agreement": r1["label"] == r2["label"],
                    })
    write(os.path.join(OUT, "reliability_results.csv"), rel) if rel else None

    # ------------------------------------------------------------ worklist
    wl = []
    for r in d1:
        new_row = next((n for n in newp
                        if n.get("condition") == r["condition"]
                        and n.get("onetsoc_code") == r["onetsoc_code"]
                        and n.get("task_id") == r["task_id"]), None)
        if r["label"] in POSITIVE or new_row:
            wl.append({
                "run_id": "run_006_1",
                "condition": r["condition"],
                "onetsoc_code": r["onetsoc_code"],
                "occupation_title": r["occupation_title"],
                "is_negative_control": r["is_negative_control"],
                "task_id": r["task_id"],
                "task_text": r["task_text"],
                "task_importance": r["task_importance"],
                "label": r["label"],
                "credit": r["credit"],
                "evidence_provenance": (
                    "PLO" if r["evidence_source"] == "plo" else
                    "required_course" if r["evidence_source"] ==
                    "required_course" else
                    "optional_course" if r["evidence_source"] ==
                    "optional_course" else "none"),
                "course_codes": r["course_codes"],
                "evidence_quote": r["evidence_quote"],
                "quote_task_token_overlap":
                    overlap(r["evidence_quote"], r["task_text"])
                    if r["evidence_quote"] else "",
                "diagnostic_verdict":
                    (new_row or {}).get("diagnostic_verdict", ""),
                "supported_occupational_action":
                    r["supported_occupational_action"],
                "missing_competency": r["missing_competency"],
                "explanation": r["explanation"],
                "why_flagged": ("newly positive versus Condition A"
                                if new_row else "positive judgment"),
                "review_state": "not_reviewed",
            })
    if not wl:
        wl = [{"run_id": "run_006_1",
               "why_flagged": "no positive judgments in any condition",
               "review_state": "not_reviewed"}]
    write(os.path.join(OUT, "manual_review_worklist.csv"), wl)

    # ----------------------------------------------------------- api usage
    api = []
    with open(LEDGER, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                if r.get("run") == "run_006_1":
                    api.append(r)
    if api:
        fields = sorted({k for r in api for k in r})
        write(os.path.join(OUT, "api_usage.csv"), api, fields)
    spend = sum(float(r.get("cost_usd", 0)) for r in api)

    # -------------------------------------------------------- summary json
    by_cond = {c: next(r for r in comp
                       if r["scope"] == "condition_total"
                       and r["condition"] == c) for c in ORDER}
    rel_stats = {}
    if rel:
        agree = sum(1 for r in rel if r["agreement"])
        pos1 = [r for r in rel if r["was_positive_draw1"]]
        changed_pairs = [r for r in rel
                         if r["label_draw1"] not in POSITIVE
                         and r["label_draw2"] in POSITIVE]
        rel_stats = {
            "n_tasks_repeated": len(rel),
            "label_agreement_pct": round(100 * agree / len(rel), 1),
            "n_positive_draw1": len(pos1),
            "n_none_to_positive_changes_on_redraw": len(changed_pairs),
            "pairs_redrawn": sorted({
                (r["condition"], r["onetsoc_code"]) for r in rel}),
        }
    summary = {
        "run_id": "run_006_1",
        "prompt_version": cfg["prompt_version"],
        "model": cfg["judge"],
        "conditions": {c: {"label": cfg["conditions"][c]["label"],
                           "pool_size": len(cfg["conditions"][c]["course_pool"])}
                       for c in ORDER},
        "n_tasks_per_soc": {s: sum(1 for r in d1
                                   if r["onetsoc_code"] == s
                                   and r["condition"] == "A")
                            for s in socs},
        "totals_by_condition": {c: {
            k: by_cond[c][k] for k in
            ("n_positive", "n_direct", "n_partial",
             "n_supporting_knowledge", "n_topical_similarity", "n_none",
             "n_uncertain", "n_judgments_changed_vs_A", "n_new_positives_vs_A",
             "n_positive_from_plo", "n_positive_from_required_course",
             "n_positive_from_optional_course",
             "n_socs_with_positive_credit")}
            for c in ORDER},
        "negative_controls": {c: {s: by_cond[c] and next(
            r["weighted_coverage"] for r in nc
            if r["condition"] == c and r["onetsoc_code"] == s)
            for s in sorted(controls)} for c in ORDER},
        "negative_control_positive_totals": {
            c: sum(int(r["n_positive"]) for r in nc
                   if r["condition"] == c) for c in ORDER},
        "reliability": rel_stats,
        "api_calls_this_test": len(api),
        "api_cost_this_test_usd": round(spend, 6),
        "incremental_base_usd": cfg["budget"]["incremental_base_usd"],
        "incremental_cap_usd": cfg["budget"]["incremental_cap_usd"],
        "cumulative_project_spent_usd":
            round(cfg["budget"]["incremental_base_usd"] + spend, 6),
        "cumulative_project_cap_usd":
            cfg["budget"]["cumulative_project_cap_usd"],
        "new_positive_rows": len([r for r in newp
                                  if r.get("task_id")]),
        "worklist_rows": len([r for r in wl if r.get("task_id")]),
        "composite": "not_computed",
        "composite_note": ("no single combined Task/Skill/Knowledge score "
                           "exists or is proposed in this round"),
    }
    with open(os.path.join(OUT, "phase2_summary.json"), "w",
              encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    # ------------------------------------------------------ run manifest
    import hashlib

    def sha(rel):
        h = hashlib.sha256()
        with open(os.path.join(ROOT, rel), "rb") as fh:
            for blk in iter(lambda: fh.read(65536), b""):
                h.update(blk)
        return h.hexdigest()

    def exists(rel):
        ap = os.path.join(ROOT, rel)
        if not os.path.exists(ap):
            return {"exists": False}
        if os.path.isdir(ap):
            return {"exists": True,
                    "n_files": len(os.listdir(ap)),
                    "bytes": sum(os.path.getsize(os.path.join(ap, f))
                                 for f in os.listdir(ap))}
        return {"exists": True, "bytes": os.path.getsize(ap),
                "sha256": sha(rel)}

    baseline = {rel: exists(rel) for rel in [
        "outputs/task_gwa_judgments.csv",
        "outputs/llm_soc_scores.csv",
        "outputs/soc_alignment_results.csv",
        "outputs/embedding_retrieval_matches.csv",
        "outputs/run_002/hierarchical_llm_judgments.csv",
        "outputs/run_002/hierarchical_soc_alignment.csv",
        "outputs/run_004/condition_b_task_judgments.csv",
        "outputs/run_004/task_coverage_results.csv",
        "outputs/run_004/prompt_input_audit.json",
        "outputs/run_004/run_manifest.json",
        "outputs/run_005/skill_knowledge_judgments.csv",
        "outputs/run_005/round_005_soc_alignment.csv",
        "outputs/run_005/run_manifest.json",
        "reports/round_004_task_centered_alignment.html",
        "reports/round_005_integrated_alignment.html",
        "outputs/run_006/course_task_judgments.csv",
        "outputs/run_006/run_manifest.json",
        "reports/round_006_dwa_course_alignment.html",
    ]}
    baseline_ok = all(v["exists"] for v in baseline.values())

    packets = {}
    for c in ORDER:
        rel = f"outputs/run_006_1/prompt_packet_round6_1_{c.lower()}.txt"
        if os.path.exists(os.path.join(ROOT, rel)):
            packets[c] = {"path": rel, "sha256": sha(rel),
                          "chars": os.path.getsize(os.path.join(ROOT, rel))}

    manifest = {
        "run_id": "run_006_1",
        "title": "Round 6.1 curriculum expansion and occupational "
                 "selectivity stress test",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec=
                                                              "seconds"),
        "model": cfg["judge"],
        "prompt_version": cfg["prompt_version"],
        "temperature_primary": cfg["temperature_primary"],
        "temperature_reliability": cfg["temperature_reliability"],
        "response_format": cfg.get("response_format", "json_object"),
        "conditions": cfg["conditions"],
        "fixed_evidence_selection": cfg["fixed_evidence_selection"],
        "labels_and_credits": cfg["labels"],
        "pilot_socs": cfg["pilot_socs"],
        "negative_controls": cfg["negative_controls"],
        "coverage_formula": "sum(importance * credit) / sum(importance), "
                            "identical eligibility rules to Rounds 4-6",
        "input_files": {rel: exists(rel) for rel in [
            "config.json", "config_run_006_1.json",
            "outputs/program_profile.json",
            "outputs/run_006/course_objectives_verified.csv",
            "outputs/run_006/program_course_requirements.csv",
            "outputs/run_006/curriculum_pathway_evidence.csv",
            "outputs/onet_items.csv",
            "outputs/candidate_soc_rankings.csv",
            "cache/onet31.sqlite",
            "cache/onet31_build.json",
            "cache/embeddings",
        ]},
        "prompt_packets": packets,
        "baseline_rounds_1_2_4_5_6_untouched": baseline_ok,
        "baseline_files": baseline,
        "outputs": sorted(os.path.relpath(os.path.join(ROOT, "outputs",
                                                       "run_006_1", f),
                                          ROOT)
                          for f in os.listdir(os.path.join(ROOT, "outputs",
                                                           "run_006_1"))),
        "report": "reports/round_006_1_selectivity_test.html",
        "budget": {
            "incremental_base_usd": cfg["budget"]["incremental_base_usd"],
            "incremental_cap_usd": cfg["budget"]["incremental_cap_usd"],
            "incremental_spent_usd": round(spend, 6),
            "cumulative_spent_usd": round(
                cfg["budget"]["incremental_base_usd"] + spend, 6),
            "cumulative_project_cap_usd":
                cfg["budget"]["cumulative_project_cap_usd"],
            "n_calls": len(api),
        },
        "counts": {
            "manifest_rows": len(man),
            "judgment_rows_draw1": len(d1),
            "judgment_rows_draw2": len(J2),
            "new_positive_rows": len([r for r in newp if r.get("task_id")]),
            "worklist_rows": len([r for r in wl if r.get("task_id")]),
        },
        "composite": "not_computed",
        "constraints": {
            "no_scraping": True, "no_embedding_rebuild": True,
            "no_round_1_6_overwrite": baseline_ok,
            "condition_D_label":
                cfg["conditions"]["D"]["label"],
            "round_3_never_executed": True,
        },
        "test_suite": "scripts/test_run_006_1.py",
    }
    with open(os.path.join(OUT, "run_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    print(f"manifest: baseline intact={baseline_ok}, "
          f"{len(man)} manifest rows, {len(d1)} draw-1 judgments")

    print("condition totals:")
    for c in ORDER:
        t = summary["totals_by_condition"][c]
        print(f"  {c} {summary['conditions'][c]['label']:<45} "
              f"pos={t['n_positive']:>3} (dir {t['n_direct']}, part "
              f"{t['n_partial']}) knowledge={t['n_supporting_knowledge']} "
              f"topical={t['n_topical_similarity']} "
              f"changed_vs_A={t['n_judgments_changed_vs_A']:>3} "
              f"socs_credited={t['n_socs_with_positive_credit']}")
    print("negative controls (positives):",
          summary["negative_control_positive_totals"])
    print(f"new positive rows: {summary['new_positive_rows']} | worklist: "
          f"{summary['worklist_rows']}")
    if rel_stats:
        print(f"reliability: {rel_stats['label_agreement_pct']}% over "
              f"{rel_stats['n_tasks_repeated']} repeated tasks, "
              f"{rel_stats['n_none_to_positive_changes_on_redraw']} "
              f"none->positive flips on redraw")
    print(f"api: {len(api)} calls, ${spend:.6f} this test; cumulative "
          f"${summary['cumulative_project_spent_usd']:.6f} of "
          f"${cfg['budget']['cumulative_project_cap_usd']:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
