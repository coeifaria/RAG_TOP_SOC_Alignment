#!/usr/bin/env python
"""Phase 7 - recalculate the Round 7 API budget from actual recorded usage.

Offline: reads cache/api_usage.jsonl, outputs/run_007/api_call_plan.csv and the
historical Round 6.3 artifacts, then writes reports/round_007/api_budget_
recalculation.{md,json}. It never calls a model and never writes credentials.

Usage:
  uv run --with numpy --with requests python scripts/77_round7_budget.py
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "run_007"
REPORTS = ROOT / "reports" / "round_007"
LEDGER = ROOT / "cache" / "api_usage.jsonl"
RATES = {"chat_input": 0.10, "chat_output": 0.50}


def read_csv(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def ledger_rows():
    if not LEDGER.is_file():
        return []
    return [json.loads(x) for x in LEDGER.read_text(encoding="utf-8").splitlines() if x.strip()]


def cost(row) -> float:
    return float(row.get("cost_usd") or 0.0)


def toks(row, key) -> int:
    usage = row.get("usage") or {}
    return int(row.get(key) or usage.get(key) or 0)


def main() -> int:
    rows = ledger_rows()
    by_run = defaultdict(lambda: {"calls": 0, "cost_usd": 0.0, "prompt_tokens": 0, "completion_tokens": 0})
    for r in rows:
        label = str(r.get("run") or "unlabeled")
        b = by_run[label]
        b["calls"] += 1
        b["cost_usd"] += cost(r)
        b["prompt_tokens"] += toks(r, "prompt_tokens")
        b["completion_tokens"] += toks(r, "completion_tokens")
    project_total = sum(cost(r) for r in rows)
    r7_rows = [r for r in rows if str(r.get("run") or "").startswith("run_007")]
    r7_spend = sum(cost(r) for r in r7_rows)

    # ---- like-for-like historical unit costs ---------------------------------
    r63 = [r for r in rows if r.get("run") == "run_006_3"]
    r63_ledger_cost = sum(cost(r) for r in r63)
    r63_ledger_in = sum(toks(r, "prompt_tokens") for r in r63)
    r63_ledger_out = sum(toks(r, "completion_tokens") for r in r63)
    r63_scores = read_csv(ROOT / "outputs" / "run_006_3" / "structured_alignment_scores.csv")
    r63_first = [r for r in r63_scores if r.get("draw") == "1" and r.get("mode", "main") == "main"]
    r63_first_items = sum(int(r.get("n_items_judged") or 0) for r in r63_first)
    r63_first_cost = sum(float(r.get("cost_usd") or 0) for r in r63_first)
    r63_judgments = read_csv(ROOT / "outputs" / "run_006_3" / "structured_alignment_judgments.csv")
    r63_main_items = sum(1 for r in r63_judgments
                         if r.get("draw") == "1" and r.get("mode", "main") == "main")

    relevance_hist = [r for r in rows if r.get("run") == "program_run_37286_rel"]
    rel_cost_actual = sum(cost(r) for r in relevance_hist) if relevance_hist else 0.0
    rel_calls_actual = len(relevance_hist)
    rel_cost_per_call = (rel_cost_actual / rel_calls_actual) if rel_calls_actual else 0.0

    # ---- the HCA score-file / ledger reconciliation --------------------------
    hca_scores = read_csv(ROOT / "outputs" / "program_37286" / "structured_alignment_scores.csv")
    hca_score_cost = sum(float(r.get("cost_usd") or 0) for r in hca_scores)
    hca_score_in = sum(int(r.get("prompt_tokens") or 0) for r in hca_scores)
    hca_score_out = sum(int(r.get("completion_tokens") or 0) for r in hca_scores)
    hca_ledger = [r for r in rows if r.get("run") == "program_run_37286_rel"]
    hca_ledger_cost = sum(cost(r) for r in hca_ledger)
    hca_ledger_in = sum(toks(r, "prompt_tokens") for r in hca_ledger)
    hca_ledger_out = sum(toks(r, "completion_tokens") for r in hca_ledger)

    # ---- the current Round 7 call plan --------------------------------------
    plan = read_csv(OUT / "api_call_plan.csv")
    planned = [p for p in plan if p.get("planned_api_call") == "Y"]
    plan_task = [p for p in planned if p["request_kind"] == "task"]
    plan_rel = [p for p in planned if p["request_kind"] == "relevance"]
    plan_items = sum(int(p["n_tasks"]) for p in plan_task)
    plan_cost = sum(float(p["estimated_cost_usd"]) for p in planned)
    plan_in = sum(int(p["estimated_prompt_tokens"] or 0) for p in planned)
    plan_out = sum(int(p["estimated_completion_tokens"] or 0) for p in planned)
    reused_rows = sum(1 for p in plan if p["planned_api_call"] == "N" and p["request_kind"] == "task")
    alias_rows = sum(1 for p in plan if p["condition"] == "C"
                     and p["status"].startswith("alias_of_B"))

    unit_item_first = (r63_first_cost / r63_first_items) if r63_first_items else 0.0
    unit_item_all = (r63_ledger_cost / r63_main_items) if r63_main_items else 0.0
    prep_estimate = {}
    if (OUT / "dryrun_estimate.json").is_file():
        prep_estimate = json.loads((OUT / "dryrun_estimate.json").read_text(encoding="utf-8"))
    prep_calls = prep_estimate.get("planned_task_call_count", "n/a")
    prep_items = prep_estimate.get("planned_task_items_on_pending_calls", "n/a")
    prep_estimate = prep_estimate.get("realistic_all_in_estimate_usd", 0.0)

    scenarios = {
        "A_plan_rate_card": plan_cost,
        "B_actual_unit_costs": unit_item_first * plan_items + rel_cost_per_call * len(plan_rel),
        "C_full_ledger_unit_cost": unit_item_all * plan_items + rel_cost_per_call * len(plan_rel),
        "D_max_tokens_ceiling": (RATES["chat_output"] * 24000 / 1e6) * len(plan_task)
                                + (RATES["chat_input"] * plan_in / 1e6)
                                + rel_cost_per_call * len(plan_rel),
    }

    payload = {
        "run_id": "run_007",
        "generated_by": "scripts/77_round7_budget.py",
        "budget_policy": "uncapped_by_user_instruction_2026-11-05",
        "caps": {"incremental_cap_usd": None, "project_cap_usd": None},
        "ledger": {
            "rows": len(rows),
            "project_total_usd": round(project_total, 8),
            "round_007_rows": len(r7_rows),
            "round_007_spend_usd": round(r7_spend, 8),
            "by_run": {k: {kk: (round(vv, 8) if isinstance(vv, float) else vv)
                           for kk, vv in v.items()} for k, v in sorted(by_run.items())},
        },
        "historical_unit_costs": {
            "round_006_3_ledger_calls": len(r63),
            "round_006_3_ledger_cost_usd": round(r63_ledger_cost, 8),
            "round_006_3_ledger_prompt_tokens": r63_ledger_in,
            "round_006_3_ledger_completion_tokens": r63_ledger_out,
            "round_006_3_first_draw_main_items": r63_main_items,
            "round_006_3_first_draw_score_rows": len(r63_first),
            "round_006_3_first_draw_items": r63_first_items,
            "round_006_3_first_draw_scored_cost_usd": round(r63_first_cost, 8),
            "usd_per_item_first_draw": round(unit_item_first, 8),
            "usd_per_item_all_ledger_calls": round(unit_item_all, 8),
            "relevance_calls": rel_calls_actual,
            "relevance_cost_usd": round(rel_cost_actual, 8),
            "usd_per_relevance_call": round(rel_cost_per_call, 8),
        },
        "hca_score_file_vs_ledger": {
            "score_file_calls": len(hca_scores),
            "score_file_cost_usd": round(hca_score_cost, 9),
            "score_file_prompt_tokens": hca_score_in,
            "score_file_completion_tokens": hca_score_out,
            "ledger_calls": len(hca_ledger),
            "ledger_cost_usd": round(hca_ledger_cost, 9),
            "ledger_prompt_tokens": hca_ledger_in,
            "ledger_completion_tokens": hca_ledger_out,
            "cost_delta_usd": round(hca_score_cost - hca_ledger_cost, 9),
            "prompt_token_delta": hca_score_in - hca_ledger_in,
            "completion_token_delta": hca_score_out - hca_ledger_out,
            "spend_of_record": "cache/api_usage.jsonl (provider-reported usage)",
            "status": "unresolved_reconciliation_open",
        },
        "round_007_plan": {
            "planned_calls": len(planned),
            "planned_task_calls": len(plan_task),
            "planned_relevance_calls": len(plan_rel),
            "planned_task_items": plan_items,
            "task_condition_calls_not_planned": reused_rows,
            "condition_c_alias_calls_not_planned": alias_rows,
            "estimated_prompt_tokens": plan_in,
            "estimated_completion_tokens": plan_out,
            "estimated_cost_usd": round(plan_cost, 6),
        },
        "scenarios_usd": {k: round(v, 6) for k, v in scenarios.items()},
        "notes": [
            "Scenario A uses the runner's rate-card estimate over the saved call plan.",
            "Scenario B applies Round 6.3 first-draw scored cost per Task item and the actual relevance cost per call.",
            "Scenario C applies the whole Round 6.3 ledger (including repeat/condition calls) per Task item; it is a conservative ceiling on observed practice.",
            "Scenario D is an arithmetic max_tokens ceiling, not an expected bill.",
            "Every paid call still writes cache/api_usage.jsonl before and after use; re-run this script after execution to replace estimates with actuals.",
        ],
    }

    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "api_budget_recalculation.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        "# Round 7 API budget recalculation (Phase 7)",
        "",
        "Offline recalculation from `cache/api_usage.jsonl`, the saved Round 7 call plan and the",
        "historical Round 6.3 artifacts. No model was called.",
        "",
        "## Budget policy",
        "",
        "- **Uncapped** by user instruction (2026-11-05): `incremental_cap_usd = null`, `project_cap_usd = null`.",
        "- The earlier $0.35 incremental / $2.00 project caps are retained only as historical references in older reports.",
        "- Spend is still recorded for every paid call (provider-reported usage and cost).",
        "",
        "## Recorded spend",
        "",
        f"- Ledger rows: **{len(rows)}**; project total **${project_total:.8f}**.",
        f"- Round 7 rows so far: **{len(r7_rows)}** (one retrieval embedding), **${r7_spend:.8f}**.",
        "- No Round 7 task or relevance judgment has been paid.",
        "",
        "| run | calls | cost (USD) | prompt tok | completion tok |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, v in sorted(by_run.items()):
        lines.append(f"| {label} | {v['calls']} | {v['cost_usd']:.8f} | "
                     f"{v['prompt_tokens']} | {v['completion_tokens']} |")
    lines += [
        "",
        "## Historical unit costs actually observed",
        "",
        f"- Round 6.3 ledger: {len(r63)} calls, ${r63_ledger_cost:.8f}, "
        f"{r63_ledger_in} prompt / {r63_ledger_out} completion tokens.",
        f"- Round 6.3 first-draw main judgments: {r63_main_items} Task items; "
        f"score file reports {r63_first_items} items on {len(r63_first)} rows costing ${r63_first_cost:.8f}.",
        f"- **Like-for-like cost per Task item: ${unit_item_first:.8f}** (first-draw scored basis).",
        f"- Whole-ledger cost per Task item (includes repeats): ${unit_item_all:.8f}.",
        f"- Relevance: {rel_calls_actual} calls, ${rel_cost_actual:.8f}, "
        f"**${rel_cost_per_call:.8f} per call**.",
        "",
        "## HCA score-file vs ledger discrepancy (still open)",
        "",
        "| source | calls | cost | prompt tok | completion tok |",
        "|---|---:|---:|---:|---:|",
        f"| `outputs/program_37286/structured_alignment_scores.csv` | {len(hca_scores)} | "
        f"${hca_score_cost:.9f} | {hca_score_in} | {hca_score_out} |",
        f"| `cache/api_usage.jsonl` (`program_run_37286_rel`) | {len(hca_ledger)} | "
        f"${hca_ledger_cost:.9f} | {hca_ledger_in} | {hca_ledger_out} |",
        f"| delta | 0 | ${hca_score_cost - hca_ledger_cost:+.9f} | "
        f"{hca_score_in - hca_ledger_in:+d} | {hca_score_out - hca_ledger_out:+d} |",
        "",
        "Both files agree on 12 calls. The spend of record is the ledger (provider-reported usage);",
        "the score file's input-token basis differs and the +$0.0045 delta is unresolved. Cumulative",
        "project spend in every report uses the ledger figure.",
        "",
        "## Round 7 plan",
        "",
        f"- Planned calls: **{len(planned)}** "
        f"({len(plan_task)} task, {len(plan_rel)} relevance).",
        f"- Planned Task items: **{plan_items}**.",
        f"- Task calls not planned: {reused_rows} (verified historical Condition A) "
        f"and {alias_rows} (Condition C alias of B, no verified course evidence).",
        f"- Plan estimate: {plan_in} prompt / {plan_out} completion tokens "
        f"= **${plan_cost:.6f}**.",
        "",
        "## Recalculated scenarios (planning information, not a cap)",
        "",
        "| scenario | basis | estimate (USD) |",
        "|---|---|---:|",
        f"| A - plan rate card | runner `_estimate()` over the saved call plan | ${scenarios['A_plan_rate_card']:.4f} |",
        f"| B - actual unit costs | ${unit_item_first:.6f}/item + ${rel_cost_per_call:.6f}/relevance call | "
        f"${scenarios['B_actual_unit_costs']:.4f} |",
        f"| C - full-ledger unit cost | ${unit_item_all:.6f}/item + ${rel_cost_per_call:.6f}/relevance call | "
        f"${scenarios['C_full_ledger_unit_cost']:.4f} |",
        f"| D - max_tokens ceiling | 24,000 output tokens per task call at the list rate | "
        f"${scenarios['D_max_tokens_ceiling']:.4f} |",
        "",
        "Scenario B is the best available like-for-like projection because it reuses the same model,",
        "prompt, rubric and JSON-output settings as Round 7 Condition A. Scenario C prices every",
        "ledger call - including repeated and non-first-draw calls - into one item and therefore",
        "overstates a single-pass plan; it is published as the conservative upper bound of observed",
        "practice rather than as an expected bill. Scenario D is arithmetic only.",
        "",
        "## What this changes",
        "",
        f"- Scenario A (${plan_cost:.4f}) is a rate-card figure, not a measurement; it prices the 33",
        "  relevance calls at about half their observed unit cost.",
        f"- `outputs/run_007/dryrun_estimate.json` ({prep_estimate:.4f}) uses this same observed-unit-cost",
        f"  method but on a pre-runner superset of {prep_calls} task calls / {prep_items} items: this script",
        "  cannot reconstruct the Clovis response-cache payloads the runner verifies for reuse, so 9 Clovis",
        "  Condition-A SOCs remain pending there, and it adds a 1.2x safety factor plus a reliability reserve.",
        "  Scenario B is the same method applied to the runner's verified pending set — the two agree in kind.",
        "- Correcting the Condition C alias and the Madera A reuse removed "
        f"{alias_rows + reused_rows} planned task calls from the earlier plan.",
        "- After execution, re-run `scripts/77_round7_budget.py` to replace every estimate with",
        "  provider-reported actuals before writing the Round 7 report.",
        "",
    ]
    (REPORTS / "api_budget_recalculation.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"budget: ledger {len(rows)} rows ${project_total:.8f}; round7 ${r7_spend:.8f}")
    print(f"plan: {len(planned)} calls / {plan_items} task items / ${plan_cost:.6f}")
    print("scenarios: " + ", ".join(f"{k}=${v:.4f}" for k, v in scenarios.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
