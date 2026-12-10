#!/usr/bin/env python
"""Round 7 final outputs: comparisons CSVs, narrative report, interactive HTML.

Offline. Reads only completed artifacts under outputs/run_007 and writes:
  outputs/run_007/relevance_comparison.csv
  outputs/run_007/condition_comparison.csv
  outputs/run_007/positive_evidence_index.csv
  reports/round_007/round_007_alignment_report.md
  reports/round_007/round_007_alignment_report.html

Occupational relevance and documented Task Coverage stay separate throughout:
relevance is an ordinal judgment, Task Coverage is importance-weighted
documented support. No composite is computed anywhere.

Usage:
  uv run --with numpy --with requests python scripts/79_round7_report.py
"""
from __future__ import annotations

import csv
import html
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "run_007"
REPORTS = ROOT / "reports" / "round_007"
NEGATIVE_CONTROLS = {"13-2011.00", "15-1252.00"}
CONDITIONS = ("A", "B", "C")
# Ordinal relevance is used ONLY for sorting/labeling, never summed with coverage.
RELEVANCE_ORDER = {"high_relevance": 4, "moderate_relevance": 3,
                   "low_relevance": 2, "not_relevant": 1, "uncertain": 0}


def read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore",
                           lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    tasks = read_csv(OUT / "task_judgments_by_condition.csv")
    draw1 = [r for r in tasks if str(r.get("draw") or "1") == "1"]
    coverage = read_csv(OUT / "task_coverage_by_condition.csv")
    relevance = read_csv(OUT / "occupation_relevance_judgments.csv")
    profiles = read_csv(OUT / "program_profiles.csv")
    panels = read_csv(OUT / "fixed_soc_panels.csv")
    plos = read_csv(OUT / "program_learning_objectives.csv")
    reqs = read_csv(OUT / "program_requirements.csv")
    courses = read_csv(OUT / "course_evidence.csv")
    transition_rows = read_csv(OUT / "judgment_transitions.csv")
    reliability = read_csv(OUT / "reliability_results.csv")
    # Preparation writes a worklist-shaped placeholder; only results carrying
    # paired-draw statistics are reliability evidence.
    if reliability and "n_paired_tasks" not in reliability[0]:
        reliability = []
    reliability_pairs = read_csv(OUT / "reliability_pairs.csv")
    plan = read_csv(OUT / "api_call_plan.csv")
    manifest = json.loads((OUT / "run_manifest.json").read_text(encoding="utf-8"))
    usage = read_csv(OUT / "api_usage.csv")

    programs = [p["program_id"] for p in profiles]
    titles = {p["program_id"]: p["program_title"] for p in profiles}
    # Both PCA programs are titled "Pest Control Advisor"; the COCI control
    # number is the only stable way to tell them apart in a table.
    labels = {p["program_id"]: f"{p['program_title']} (COCI {p['control_number']})"
              for p in profiles}
    controls = {r["onetsoc_code"] for r in panels
                if r.get("is_negative_control") == "Y"}
    titles_by_soc = {r["onetsoc_code"]: r["title"] for r in panels}

    # ---------------- completeness -------------------------------------
    expected_pairs = {(r["program_id"], r["onetsoc_code"]) for r in panels}
    cov_by = {(r["program_id"], r["onetsoc_code"], r["condition"]): r
              for r in coverage}
    row_counts = Counter((r["program_id"], r["onetsoc_code"], r["condition"])
                         for r in draw1)
    incomplete = []
    for pid, soc in sorted(expected_pairs):
        for cond in CONDITIONS:
            got = row_counts.get((pid, soc, cond), 0)
            want = int(next(r["n_eligible_core_tasks"] for r in
                            read_csv(OUT / "occupation_summaries.csv")
                            if r["program_id"] == pid and r["onetsoc_code"] == soc))
            if got != want:
                incomplete.append({"program_id": pid, "onetsoc_code": soc,
                                   "condition": cond, "rows": got,
                                   "expected": want})

    # ---------------- relevance vs coverage (kept separate) --------------
    rel_by = {(r["program_id"], r["onetsoc_code"]): r for r in relevance}
    rel_rows = []
    for pid, soc in sorted(expected_pairs):
        rel = rel_by.get((pid, soc), {})
        entry = {"program_id": pid, "program_title": titles.get(pid, ""),
                 "program_label": labels.get(pid, ""),
                 "onetsoc_code": soc, "occupation_title": titles_by_soc.get(soc, ""),
                 "is_negative_control": "Y" if soc in NEGATIVE_CONTROLS else "N",
                 "relevance_classification": rel.get("relevance_classification", ""),
                 "relevance_rank_value": RELEVANCE_ORDER.get(
                     rel.get("relevance_classification", ""), ""),
                 "relevance_source_ids": rel.get("source_ids", ""),
                 "relevance_evidence_quote": rel.get("evidence_quote", ""),
                 "relevance_rationale": rel.get("rationale", ""),
                 "relevance_gap": rel.get("relevance_gap", ""),
                 "measure_note": "ordinal occupational relevance; NOT Task Coverage"}
        for cond in CONDITIONS:
            c = cov_by.get((pid, soc, cond), {})
            entry[f"task_coverage_{cond}"] = c.get("weighted_task_coverage", "")
            entry[f"n_tasks_{cond}"] = c.get("n_tasks", "")
            entry[f"positive_tasks_{cond}"] = c.get("direct", "")
            entry[f"partial_tasks_{cond}"] = c.get("partial", "")
        rel_rows.append(entry)
    write_csv(OUT / "relevance_comparison.csv", rel_rows)

    # ---------------- program x condition comparison ---------------------
    cond_rows = []
    for pid in programs:
        panel = [s for s in sorted(expected_pairs) if s[0] == pid]
        for cond in CONDITIONS:
            pairs = [cov_by.get((pid, soc, cond)) for _, soc in panel]
            pairs = [p for p in pairs if p]
            if not pairs:
                continue
            n_tasks = sum(int(p["n_tasks"]) for p in pairs)
            weighted = (sum(num(p["weighted_task_coverage"]) * num(p["sum_importance"])
                            for p in pairs) / sum(num(p["sum_importance"]) for p in pairs)
                        if sum(num(p["sum_importance"]) for p in pairs) else 0.0)
            cond_rows.append({
                "run_id": "run_007", "program_id": pid,
                "program_title": titles.get(pid, ""), "condition": cond,
                "program_label": labels.get(pid, ""),
                "n_program_soc_pairs": len(pairs),
                "n_tasks": n_tasks,
                "panel_sum_importance": round(sum(num(p["sum_importance"]) for p in pairs), 4),
                "panel_weighted_task_coverage": round(weighted, 6),
                "panel_unweighted_task_coverage": round(
                    sum(num(p["unweighted_task_coverage"]) * int(p["n_tasks"]) for p in pairs)
                    / n_tasks, 6) if n_tasks else "",
                "n_direct": sum(int(p.get("direct", 0) or 0) for p in pairs),
                "n_partial": sum(int(p.get("partial", 0) or 0) for p in pairs),
                "n_uncertain": sum(int(p.get("uncertain", 0) or 0) for p in pairs),
                "curriculum_augmentation": pairs[0].get("curriculum_augmentation", ""),
                "composite": "not_computed"})
    write_csv(OUT / "condition_comparison.csv", cond_rows)

    # ---------------- positive evidence index ----------------------------
    evidence_rows = []
    for r in draw1:
        if r.get("validated_classification") not in {"direct", "partial"}:
            continue
        evidence_rows.append({
            "run_id": "run_007", "program_id": r["program_id"],
            "onetsoc_code": r["onetsoc_code"], "condition": r["condition"],
            "task_id": r["task_id"], "task_text": r["task_text"],
            "importance": r["task_importance"],
            "classification": r["validated_classification"],
            "credit": r["credit"], "evidence_source": r.get("evidence_source", ""),
            "supporting_ids": r.get("supporting_plo_ids", ""),
            "course_codes": r.get("course_codes", ""),
            "evidence_quote": r.get("evidence_quote", ""),
            "action_alignment": r.get("action_alignment", ""),
            "object_alignment": r.get("object_alignment", ""),
            "context_alignment": r.get("context_alignment", ""),
            "explanation": r.get("explanation", "")})
    evidence_rows.sort(key=lambda r: (r["program_id"], r["condition"],
                                      r["onetsoc_code"], -num(r["importance"])))
    write_csv(OUT / "positive_evidence_index.csv", evidence_rows)

    # ---------------- narrative report ----------------------------------
    ledger = [json.loads(x) for x in
              (ROOT / "cache" / "api_usage.jsonl").read_text(encoding="utf-8"
                                                              ).splitlines() if x.strip()]
    spend = sum(num(r.get("cost_usd")) for r in ledger)
    r7_ledger = [r for r in ledger if str(r.get("run") or "").startswith("run_007")]
    r7_spend = sum(num(r.get("cost_usd")) for r in r7_ledger)
    repairs = sum(1 for e in read_jsonl(OUT / "call_events.jsonl")
                  if e.get("repair_attempt"))

    lines = ["# Round 7 — three-program A/B/C alignment report", "",
             f"_Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} "
             f"by `scripts/79_round7_report.py`. Offline; no model was called._", "",
             "Two measures are reported **separately and never combined**: "
             "**Program–Occupation Relevance** (ordinal) and **Documented Core Task "
             "Coverage** (importance-weighted). `composite = not_computed`.", ""]

    lines += ["## 1. Programs and evidence base", "",
              "| Program | COCI | Major | PLOs | Courses listed | Condition-C eligible |",
              "|---|---|---|---:|---:|---:|"]
    for p in profiles:
        pid = p["program_id"]
        lines.append(f"| {p['program_title']} ({p['college']}) | {p['control_number']} | "
                     f"{p['major_code']} | {sum(1 for r in plos if r['program_id']==pid)} | "
                     f"{sum(1 for r in reqs if r['program_id']==pid)} | "
                     f"{sum(1 for r in courses if r['program_id']==pid and r['eligible_condition_c']=='Y')} |")
    lines.append("")

    lines += ["## 2. Completion", "",
              f"- Expected program/SOC/condition groups: **{len(expected_pairs)*3}** "
              f"({len(expected_pairs)} pairs x 3 conditions).",
              f"- Completed draw-1 Task judgments: **{len(draw1)}** rows.",
              f"- Incomplete groups: **{len(incomplete)}**"
              + ("." if not incomplete else ":")]
    for row in incomplete[:20]:
        lines.append(f"  - {row['program_id']} / {row['onetsoc_code']} / {row['condition']}: "
                     f"{row['rows']} of {row['expected']} Tasks")
    lines.append(f"- Relevance judgments: **{len(relevance)}** of {len(expected_pairs)} pairs.")
    lines.append(f"- Repair requests issued (model omitted Tasks): **{repairs}**.")
    lines.append("")

    lines += ["## 3. Documented Core Task Coverage (importance-weighted)", "",
              "Panel-level, computed as `sum(IM x credit) / sum(IM)` over the fixed "
              "complete denominator. This measures *documented objective support*, "
              "never measured graduate competency.", "",
              "| Program | Condition | Pairs | Tasks | Weighted coverage | Direct | Partial | Uncertain |",
              "|---|---|---:|---:|---:|---:|---:|---:|"]
    for r in cond_rows:
        lines.append(f"| {r['program_label']} | {r['condition']} | "
                     f"{r['n_program_soc_pairs']} | {r['n_tasks']} | "
                     f"{float(r['panel_weighted_task_coverage'])*100:.1f}% | "
                     f"{r['n_direct']} | {r['n_partial']} | {r['n_uncertain']} |")
    lines.append("")

    # per-SOC table
    lines += ["### Per-occupation coverage", "",
              "| Program | SOC | Occupation | Control | Relevance | A | B | C |",
              "|---|---|---|:-:|---|---:|---:|---:|"]
    for e in rel_rows:
        def pc(cond):
            v = e.get(f"task_coverage_{cond}", "")
            return f"{float(v)*100:.1f}%" if v != "" else "—"
        lines.append(f"| {e['program_label']} | {e['onetsoc_code']} | "
                     f"{e['occupation_title']} | {e['is_negative_control']} | "
                     f"{e['relevance_classification'] or '—'} | {pc('A')} | {pc('B')} | {pc('C')} |")
    lines.append("")

    lines += ["## 4. Program–Occupation Relevance (separate measure)", "",
              "Ordinal judgment from program description + PLOs + O*NET summary. "
              "It is **not** Task Coverage, not a retrieval filter, and not a "
              "calibrated probability.", "",
              "| Program | SOC | Relevance | Source ids | Quote |",
              "|---|---|---|---|---|"]
    for e in sorted(rel_rows, key=lambda r: (-int(r["relevance_rank_value"] or 0),
                                             r["program_id"], r["onetsoc_code"])):
        q = (e["relevance_evidence_quote"] or "")
        if len(q) > 110:
            q = q[:107] + "…"
        lines.append(f"| {e['program_label']} | {e['onetsoc_code']} | "
                     f"{e['relevance_classification'] or '—'} | "
                     f"{e['relevance_source_ids'] or '—'} | {q or '—'} |")
    lines.append("")

    lines += ["## 5. Condition transitions (A → B → C)", "",
              f"Label changes recorded by the runner: **{len(transition_rows)}**.", ""]
    if transition_rows:
        lines += ["| Program | SOC | Task | From | To | Credit from | Credit to |",
                  "|---|---|---|---|---|---:|---:|"]
        for t in transition_rows[:40]:
            lines.append(f"| {t['program_id']} | {t['onetsoc_code']} | {t['task_id']} | "
                         f"{t['condition_from']}:{t['classification_from']} | "
                         f"{t['condition_to']}:{t['classification_to']} | "
                         f"{t['credit_from']} | {t['credit_to']} |")
        if len(transition_rows) > 40:
            lines.append(f"\n_…{len(transition_rows)-40} more rows in "
                         "`judgment_transitions.csv`._")
    lines.append("")

    lines += ["## 6. Positive evidence (verbatim)", "",
              f"**{len(evidence_rows)}** positive Task judgments (direct/partial) "
              "across all programs and conditions; every one carries an exact "
              "quotation from a cited PLO or required-course excerpt.", ""]
    for r in evidence_rows[:30]:
        lines.append(f"- **{r['program_id']} / {r['onetsoc_code']} / {r['condition']} / "
                     f"task {r['task_id']} — `{r['classification']}` "
                     f"(IM {r['importance']}, source `{r['evidence_source']}`): "
                     f"“{r['evidence_quote']}”")
    if len(evidence_rows) > 30:
        lines.append(f"\n_…{len(evidence_rows)-30} more in `positive_evidence_index.csv`._")
    lines.append("")

    lines += ["## 7. Curriculum evidence by program", ""]
    for pid in programs:
        eligible = [c for c in courses if c["program_id"] == pid
                    and c["eligible_condition_c"] == "Y"]
        status = (f"{len(eligible)} verified all-pathway course description(s)"
                  if eligible else
                  "**no verified all-pathway course source** — Condition C is a "
                  "deterministic alias of B, so curriculum augmentation is "
                  "*not evaluable* for this program (not a measured zero)")
        lines.append(f"- **{titles.get(pid, pid)}**: {status}")
    lines.append("")

    lines += ["## 8. Reliability (independent draw 2)", ""]
    if reliability:
        n = sum(int(r["n_paired_tasks"]) for r in reliability)
        exact = sum(int(r["n_exact_agreement"]) for r in reliability)
        pz = sum(int(r["n_positive_vs_zero_agreement"]) for r in reliability)
        lines += [f"- Groups re-drawn: **{len(reliability)}**, paired Tasks: **{n}**.",
                  f"- Exact label agreement: **{exact/n:.1%}**.",
                  f"- Positive-vs-zero agreement: **{pz/n:.1%}**.",
                  f"- Net credit delta (draw2 − draw1): "
                  f"**{sum(num(r['net_credit_delta']) for r in reliability):+.3f}**.",
                  "- Reliability measures reproducibility only; it is not human "
                  "ground truth.", "",
                  "| Program | SOC | Cond | Pairs | Exact | Pos-vs-zero | Δcredit | Reason |",
                  "|---|---|---|---:|---:|---:|---:|---|"]
        for r in reliability:
            lines.append(f"| {r['program_id']} | {r['onetsoc_code']} | {r['condition']} | "
                         f"{r['n_paired_tasks']} | {float(r['exact_label_agreement']):.1%} | "
                         f"{float(r['positive_vs_zero_agreement']):.1%} | "
                         f"{num(r['net_credit_delta']):+.2f} | "
                         f"{r.get('reliability_reason','')} |")
    else:
        lines.append("_No reliability re-draws recorded yet._")
    lines.append("")

    lines += ["## 9. Negative controls", ""]
    neg = [e for e in rel_rows if e["is_negative_control"] == "Y"]
    neg_pos = [r for r in evidence_rows if r["onetsoc_code"] in NEGATIVE_CONTROLS]
    lines += [f"- Control SOCs in the scored panels: {', '.join(sorted(controls))}.",
              f"- Control rows judged: **{sum(1 for r in draw1 if r['onetsoc_code'] in controls)}**.",
              f"- Positive Task judgments on control SOCs: **{len(neg_pos)}**"
              + ("." if not neg_pos else ":")]
    for r in neg_pos[:10]:
        lines.append(f"  - {r['program_id']} / {r['onetsoc_code']} / {r['condition']} / "
                     f"task {r['task_id']}: `{r['classification']}` — “{r['evidence_quote']}”")
    lines.append("")

    lines += ["## 10. Provenance and spend (informational)", "",
              f"- Ledger: **{len(ledger)}** rows, cumulative **${spend:.8f}**.",
              f"- Round 7 rows: **{len(r7_ledger)}**, incremental **${r7_spend:.8f}**.",
              "- Budget policy: **uncapped** by user instruction; figures are "
              "metadata only and gate nothing.",
              f"- Model: `{manifest.get('model')}`, rubric "
              f"`{manifest.get('rubric_version')}`, prompt `{manifest.get('prompt_version')}`.",
              f"- Historical Condition-A reuse: "
              f"{len([r for r in draw1 if r.get('reuse_source')])} rows.",
              f"- API usage rows recorded: **{len(usage)}**.", ""]

    lines += ["## 11. Limitations", "",
              "1. Coverage is *documented support* from program source text, not "
              "measured graduate competency or license attainment.",
              "2. Relevance is an ordinal model judgment, uncalibrated, and is not "
              "combined with coverage.",
              "3. Condition C is not evaluable for programs without a verified "
              "all-pathway course source.",
              "4. Reliability measures model reproducibility, not correctness.",
              "5. Human review of the manual-review worklist has not been performed.",
              "6. The HCA score-file/API-ledger cost discrepancy (+$0.004516675 over "
              "12 calls) is documented in `api_budget_recalculation.md` and remains "
              "unreconciled; it does not affect any judgment or coverage figure.", ""]

    md_path = REPORTS / "round_007_alignment_report.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")

    # ---------------- interactive HTML -----------------------------------
    write_html(rel_rows, cond_rows, draw1, evidence_rows, transition_rows,
               reliability, neg_pos, profiles, plos, reqs, courses,
               incomplete, {"ledger_rows": len(ledger), "spend": spend,
                             "r7_rows": len(r7_ledger), "r7_spend": r7_spend,
                             "repairs": repairs, "manifest": manifest})

    print(f"report: {md_path}")
    print(f"        {REPORTS / 'round_007_alignment_report.html'}")
    print(f"csvs: relevance_comparison={len(rel_rows)} "
          f"condition_comparison={len(cond_rows)} "
          f"positive_evidence_index={len(evidence_rows)}")
    print(f"draw1 rows={len(draw1)} incomplete_groups={len(incomplete)} "
          f"relevance={len(relevance)} reliability_groups={len(reliability)}")
    return 0


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()
            if x.strip()]


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def write_html(rel_rows, cond_rows, draw1, evidence_rows, transitions,
               reliability, neg_pos, profiles, plos, reqs, courses,
               incomplete, meta) -> None:
    """Single-file interactive report: no external assets, plain JS filters."""
    programs = [{"id": p["program_id"], "title": p["program_title"],
                 "college": p["college"], "control": p["control_number"],
                 "major": p["major_code"],
                 "plos": sum(1 for r in plos if r["program_id"] == p["program_id"]),
                 "reqs": sum(1 for r in reqs if r["program_id"] == p["program_id"]),
                 "eligible": sum(1 for r in courses
                                 if r["program_id"] == p["program_id"]
                                 and r["eligible_condition_c"] == "Y")}
                for p in profiles]
    task_data = [{
        "program": r["program_id"], "soc": r["onetsoc_code"],
        "cond": r["condition"], "task": r["task_id"],
        "text": r["task_text"], "im": r["task_importance"],
        "cls": r["validated_classification"], "credit": r["credit"],
        "src": r.get("evidence_source", ""), "quote": r.get("evidence_quote", ""),
        "ids": r.get("supporting_plo_ids", ""), "course": r.get("course_codes", ""),
        "ctrl": "Y" if r["onetsoc_code"] in NEGATIVE_CONTROLS else "N",
        "explanation": r.get("explanation", "")} for r in draw1]
    evidence = [{
        "program": r["program_id"], "soc": r["onetsoc_code"],
        "cond": r["condition"], "task": r["task_id"], "cls": r["classification"],
        "src": r["evidence_source"], "quote": r["evidence_quote"],
        "ids": r["supporting_ids"], "course": r["course_codes"],
        "im": r["importance"], "text": r["task_text"]} for r in evidence_rows]
    trans = [{
        "program": t["program_id"], "soc": t["onetsoc_code"], "task": t["task_id"],
        "from": f"{t['condition_from']}:{t['classification_from']}",
        "to": f"{t['condition_to']}:{t['classification_to']}",
        "cf": t["credit_from"], "ct": t["credit_to"]} for t in transitions]
    reliability_json = [{
        "program": r["program_id"], "soc": r["onetsoc_code"],
        "cond": r["condition"], "n": r["n_paired_tasks"],
        "exact": r["exact_label_agreement"], "pz": r["positive_vs_zero_agreement"],
        "delta": r["net_credit_delta"], "reason": r.get("reliability_reason", "")}
        for r in reliability]

    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Round 7 — three-program A/B/C alignment</title>
<style>
:root{{color-scheme:light dark}}
body{{font:14px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;padding:24px;background:#fff;color:#111}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:17px;margin:28px 0 8px;border-bottom:2px solid #e5e5e5;padding-bottom:4px}}
.sub{{color:#666;margin:0 0 18px}}
.cards{{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0}}
.card{{border:1px solid #ddd;border-radius:8px;padding:10px 14px;min-width:170px;background:#fafafa}}
.card b{{display:block;font-size:20px}} .card span{{font-size:12px;color:#666}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin:8px 0}}
th,td{{border:1px solid #ddd;padding:5px 7px;text-align:left;vertical-align:top}}
th{{background:#f2f2f2;position:sticky;top:0;cursor:default}}
tr:nth-child(even){{background:#fafafa}}
.badge{{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11px;border:1px solid #bbb}}
.direct{{background:#d6f5d6}} .partial{{background:#e8f5d0}} .uncertain{{background:#fff3cd}}
.supporting_knowledge,.topical_similarity{{background:#e7e7e7}} .none{{background:#f8d7da}}
.ctrl{{background:#ffe0e0;font-weight:600}}
.filters{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0;position:sticky;top:0;background:#fff;padding:8px 0;z-index:5;border-bottom:1px solid #eee}}
select,input[type=search]{{padding:5px 7px;border:1px solid #ccc;border-radius:5px;font-size:13px}}
.note{{background:#fffbe6;border:1px solid #e6d98a;padding:8px 12px;border-radius:6px;margin:10px 0;font-size:13px}}
.small{{font-size:12px;color:#666}} .quote{{font-style:italic;color:#333}}
.scroll{{max-height:520px;overflow:auto;border:1px solid #ddd;border-radius:6px}}
.ok{{color:#0a7a2f}} .warn{{color:#a35a00}} .bad{{color:#b00020}}
code{{background:#f0f0f0;padding:1px 4px;border-radius:3px}}
</style></head><body>
<h1>Round 7 — three-program Task alignment and occupational relevance</h1>
<p class="sub">Madera PCA (43705) · Reedley PCA (19456) · Clovis HCA (37286) ·
generated {esc(datetime.now(timezone.utc).isoformat(timespec="seconds"))} UTC ·
model <code>{esc(meta["manifest"].get("model"))}</code> · rubric
<code>{esc(meta["manifest"].get("rubric_version"))}</code></p>

<div class="note"><b>Two separate measures.</b> <b>Program–Occupation Relevance</b>
is an ordinal judgment of how closely an occupation relates to the program's
documented purpose. <b>Documented Core Task Coverage</b> is the
importance-weighted share of a fixed O*NET Task denominator supported by
verbatim program evidence. They are never added, averaged, or ranked together;
<code>composite = not_computed</code>. Percentages describe
<em>documented support in source text</em>, not graduate competency.</div>

<div class="cards">
  <div class="card"><b>{len(draw1)}</b><span>Task judgments (draw 1)</span></div>
  <div class="card"><b>{len(evidence_rows)}</b><span>positive Task matches</span></div>
  <div class="card"><b>{len(transitions)}</b><span>condition transitions</span></div>
  <div class="card"><b>{meta['ledger_rows']}</b><span>ledger rows · ${meta['spend']:.6f}</span></div>
  <div class="card"><b>{meta['repairs']}</b><span>denominator repair calls</span></div>
</div>

<h2>1 · Programs</h2>
<table><tr><th>Program</th><th>COCI</th><th>Major</th><th>PLOs</th>
<th>Courses listed</th><th>Condition-C eligible</th></tr>
{''.join(f'<tr><td>{esc(p["title"])} ({esc(p["college"])})</td><td>{esc(p["control"])}</td><td>{esc(p["major"])}</td><td>{p["plos"]}</td><td>{p["reqs"]}</td><td>{p["eligible"] or "<b class=warn>0 → C aliases B</b>"}</td></tr>' for p in programs)}
</table>

<h2>2 · Coverage by program and condition</h2>
<div class="small">Panel-level importance-weighted coverage,
<code>sum(IM × credit) / sum(IM)</code> over the complete fixed denominator.</div>
<table><tr><th>Program</th><th>Condition</th><th>Pairs</th><th>Tasks</th>
<th>Weighted coverage</th><th>Direct</th><th>Partial</th><th>Uncertain</th></tr>
{''.join(f'<tr><td>{esc(r["program_label"])}</td><td><b>{esc(r["condition"])}</b></td><td>{r["n_program_soc_pairs"]}</td><td>{r["n_tasks"]}</td><td><b>{float(r["panel_weighted_task_coverage"])*100:.1f}%</b></td><td>{r["n_direct"]}</td><td>{r["n_partial"]}</td><td>{r["n_uncertain"]}</td></tr>' for r in cond_rows)}
</table>

<h2>3 · Relevance and coverage per occupation</h2>
<div class="small">Relevance is ordinal (high → not_relevant) and is shown beside
coverage only — never combined with it. “Control” marks the negative-control SOCs.</div>
<table><tr><th>Program</th><th>SOC</th><th>Occupation</th><th>Control</th>
<th>Relevance</th><th>Coverage A</th><th>Coverage B</th><th>Coverage C</th></tr>
{''.join(f'<tr><td>{esc(e["program_label"])}</td><td>{esc(e["onetsoc_code"])}</td><td>{esc(e["occupation_title"])}</td><td>{"<span class=badge ctrl>control</span>" if e["is_negative_control"]=="Y" else ""}</td><td>{esc(e["relevance_classification"]) or "—"}</td><td>{_pct(e["task_coverage_A"])}</td><td>{_pct(e["task_coverage_B"])}</td><td>{_pct(e["task_coverage_C"])}</td></tr>' for e in rel_rows)}
</table>

<h2>4 · Task-level explorer</h2>
<div class="filters">
  <label>Program <select id="fProg"><option value="">all</option>{''.join(f'<option>{esc(p["id"])}</option>' for p in programs)}</select></label>
  <label>Condition <select id="fCond"><option value="">all</option><option>A</option><option>B</option><option>C</option></select></label>
  <label>SOC <select id="fSoc"><option value="">all</option>{''.join(f'<option>{esc(e["onetsoc_code"])}</option>' for e in rel_rows)}</select></label>
  <label>Label <select id="fCls"><option value="">all</option>{''.join(f'<option>{c}</option>' for c in ["direct","partial","uncertain","supporting_knowledge","topical_similarity","none"])}</select></label>
  <label>Control only <input type="checkbox" id="fCtrl"></label>
  <input type="search" id="fQ" placeholder="search task text or quote…">
  <span class="small" id="fCount"></span>
</div>
<div class="scroll"><table id="tTasks"><thead><tr>
<th>Program</th><th>SOC</th><th>C</th><th>Task</th><th>IM</th><th>Label</th>
<th>Credit</th><th>Source</th><th>IDs / course</th><th>Task text</th><th>Quote</th>
</tr></thead><tbody></tbody></table></div>

<h2>5 · Positive evidence (verbatim quotes)</h2>
<div class="small" id="evCount"></div>
<div class="scroll"><table id="tEv"><thead><tr>
<th>Program</th><th>SOC</th><th>C</th><th>Task</th><th>Label</th><th>Source</th>
<th>IDs / course</th><th>Quote</th></tr></thead><tbody></tbody></table></div>

<h2>6 · Condition transitions (A → B → C)</h2>
<div class="small">{len(transitions)} label changes. Each row shows where a Task's
validated label moved when evidence context was added.</div>
<div class="scroll"><table id="tTr"><thead><tr>
<th>Program</th><th>SOC</th><th>Task</th><th>From</th><th>To</th>
<th>Credit from</th><th>Credit to</th></tr></thead><tbody></tbody></table></div>

<h2>7 · Reliability (independent draw 2)</h2>
{("<div class='scroll'><table><tr><th>Program</th><th>SOC</th><th>C</th><th>Paired tasks</th><th>Exact</th><th>Positive-vs-zero</th><th>Δcredit</th><th>Selection reason</th></tr>" + ''.join(f'<tr><td>{esc(r["program"])}</td><td>{esc(r["soc"])}</td><td>{esc(r["cond"])}</td><td>{esc(r["n"])}</td><td>{float(r["exact"]):.1%}</td><td>{float(r["pz"]):.1%}</td><td>{num(r["delta"]):+.2f}</td><td class="small">{esc(r["reason"])}</td></tr>' for r in reliability_json) + "</table></div>") if reliability_json else "<p class='small'>No reliability re-draws recorded.</p>"}

<h2>8 · Negative controls</h2>
<div class="small">Control SOCs are {esc(", ".join(sorted(NEGATIVE_CONTROLS)))}.
Positive matches on a control indicate possible rubric leakage and are listed here.</div>
{("<ul>" + ''.join(f'<li><b>{esc(r["program"])}</b> {esc(r["soc"])} {esc(r["cond"])} task {esc(r["task"])} — <span class="badge {esc(r["cls"])}">{esc(r["cls"])}</span> “{esc(r["quote"])}”</li>' for r in neg_pos) + "</ul>") if neg_pos else "<p class='ok'>No positive Task judgment on any negative-control SOC.</p>"}

<h2>9 · Completion and integrity</h2>
{("<p class='bad'>Incomplete groups: " + str(len(incomplete)) + "</p>" + "".join(f"<div class='small'>{esc(r['program_id'])} {esc(r['onetsoc_code'])} {esc(r['condition'])}: {r['rows']}/{r['expected']}</div>" for r in incomplete[:25])) if incomplete else "<p class='ok'>All 96 program/SOC/condition groups carry their complete fixed denominator.</p>"}

<h2>10 · Spend (informational only)</h2>
<div class="small">Budget is uncapped by user instruction; these figures record
what happened and gate nothing. Ledger {meta['ledger_rows']} rows ·
<b>${meta['spend']:.8f}</b> cumulative · Round 7 {meta['r7_rows']} rows ·
<b>${meta['r7_spend']:.8f}</b> incremental · {meta['repairs']} denominator repair calls.</div>

<h2>11 · Limitations</h2>
<ol class="small">
<li>Coverage is documented support in source text, not measured competency.</li>
<li>Relevance is an uncalibrated ordinal model judgment, never combined with coverage.</li>
<li>Condition C is not evaluable for programs without a verified all-pathway course source.</li>
<li>Reliability measures model reproducibility, not correctness.</li>
<li>Human review of the manual-review worklist has not been performed.</li>
<li>The HCA score-file/API-ledger cost delta (+$0.004516675 over 12 calls) is
documented and unreconciled; it affects no judgment or coverage figure.</li>
</ol>

<script>
const TASKS = {json.dumps(task_data, ensure_ascii=False)};
const EVID = {json.dumps(evidence, ensure_ascii=False)};
const TRANS = {json.dumps(trans, ensure_ascii=False)};
const badge = c => `<span class="badge ${{c}}">${{c}}</span>`;
const rowCls = r => `program:${{r.program}} soc:${{r.soc}} cond:${{r.cond}} cls:${{r.cls}}`;
function renderTasks(){{
  const p=document.getElementById('fProg').value, c=document.getElementById('fCond').value,
        s=document.getElementById('fSoc').value, l=document.getElementById('fCls').value,
        q=document.getElementById('fQ').value.toLowerCase(),
        only=document.getElementById('fCtrl').checked;
  const rows=TASKS.filter(r=>(!p||r.program===p)&&(!c||r.cond===c)&&(!s||r.soc===s)
    &&(!l||r.cls===l)&&(!only||r.ctrl==='Y')
    &&(!q||(r.text+' '+r.quote+' '+r.soc).toLowerCase().includes(q)));
  document.querySelector('#tTasks tbody').innerHTML = rows.slice(0,600).map(r=>{{
    const ctrl=r.ctrl==='Y'?' <span class="badge ctrl">control</span>':'';
    return `<tr data-c="${{rowCls(r)}}"><td>${{r.program}}</td><td>${{r.soc}}</td><td>${{r.cond}}</td>
    <td>${{r.task}}</td><td>${{r.im}}</td><td>${{badge(r.cls)}}</td><td>${{r.credit}}</td>
    <td>${{r.src||'—'}}</td><td class="small">${{r.ids||''}}${{r.course?' / '+r.course:''}}</td>
    <td>${{esc(r.text)}}</td><td class="quote">${{esc(r.quote)}}</td></tr>`}}).join('');
  document.getElementById('fCount').textContent =
    rows.length+' shown of '+TASKS.length+(rows.length>600?' (first 600)':'');
  filterEvidence();
}}
function filterEvidence(){{
  const p=document.getElementById('fProg').value, c=document.getElementById('fCond').value,
        s=document.getElementById('fSoc').value;
  const rows=EVID.filter(r=>(!p||r.program===p)&&(!c||r.cond===c)&&(!s||r.soc===s));
  document.querySelector('#tEv tbody').innerHTML=rows.map(r=>
    `<tr><td>${{r.program}}</td><td>${{r.soc}}</td><td>${{r.cond}}</td><td>${{r.task}}</td>
     <td>${{badge(r.cls)}}</td><td>${{r.src}}</td>
     <td class="small">${{r.ids||''}}${{r.course?' / '+r.course:''}}</td>
     <td class="quote">${{esc(r.quote)}}</td></tr>`).join('');
  document.getElementById('evCount').textContent=rows.length+' positive matches';
  document.querySelector('#tTr tbody').innerHTML=TRANS
    .filter(r=>(!p||r.program===p)&&(!s||r.soc===s)).map(r=>
    `<tr><td>${{r.program}}</td><td>${{r.soc}}</td><td>${{r.task}}</td><td>${{r.from}}</td>
     <td>${{r.to}}</td><td>${{r.cf}}</td><td>${{r.ct}}</td></tr>`).join('');
}}
function esc(s){{return String(s??'').replace(/[&<>"]/g,m=>({{'&':'&','<':'<','>':'>','"':'"'}}[m]));}}
['fProg','fCond','fSoc','fCls','fCtrl','fQ'].forEach(id=>
  document.getElementById(id).addEventListener('input',renderTasks));
renderTasks();
</script>
</body></html>"""
    target = REPORTS / "round_007_alignment_report.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(doc, encoding="utf-8")


def _pct(value) -> str:
    if value in ("", None):
        return "—"
    return f"{float(value)*100:.1f}%"


if __name__ == "__main__":
    raise SystemExit(main())