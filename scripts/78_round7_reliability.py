#!/usr/bin/env python
"""Round 7 independent reliability re-draws (draw 2).

Re-issues the *same* condition packets with an independent cache salt, a
distinct draw label and temperature 0.30 (the project's established
reliability convention), then compares draw 2 against the completed draw 1.

Selection covers, without exception:
  * every group containing a positive (direct/partial) or uncertain Task,
  * the Clovis Health Care Administration management occupation,
  * every shared-panel SOC x condition where Madera and Reedley disagree,
  * every negative-control SOC for every program.

Results go to their own files so the draw 1 denominators and coverage are
never contaminated: reliability_task_judgments.csv, reliability_pairs.csv and
reliability_results.csv.

Usage:
  uv run --with numpy --with requests python scripts/78_round7_reliability.py --dry-run
  uv run --with numpy --with requests python scripts/78_round7_reliability.py
  uv run --with numpy --with requests python scripts/78_round7_reliability.py --limit 10
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "run_007"
RUN = "run_007_reliability"
RELIABILITY_TEMPERATURE = 0.30
DRAW = "draw2"
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
NEGATIVE_CONTROLS = {"13-2011.00", "15-1252.00"}
# The HCA panel's management occupation that the protocol asks to re-draw.
HCA_MANAGEMENT_SOCS = {"11-9111.00"}


def load_runner():
    spec = importlib.util.spec_from_file_location("r7_for_reliability",
                                                   ROOT / "scripts" / "76_run_007_judging.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_draw1() -> list[dict]:
    rows = [r for r in read_csv(OUT / "task_judgments_by_condition.csv")
            if str(r.get("draw") or "1") == "1"]
    return rows


def select_groups(draw1: list[dict], panels: dict) -> list[tuple[str, str, str, str]]:
    """Return (pid, soc, condition, reason) tuples worth an independent re-draw."""
    groups: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for r in draw1:
        groups[(r["program_id"], r["onetsoc_code"], r["condition"])].add(
            r["validated_classification"])

    chosen: dict[tuple[str, str, str], set[str]] = defaultdict(set)

    # 1. every positive or uncertain judgment, in every condition it appears
    for key, labels in groups.items():
        if labels & {"direct", "partial", "uncertain"}:
            chosen[key].add("positive_or_uncertain_judgment")

    # 2. the HCA management occupation, in every program/condition it is judged
    for (pid, soc, cond) in groups:
        if soc in HCA_MANAGEMENT_SOCS and pid == "CLOVIS_37286":
            chosen[(pid, soc, cond)].add("hca_management_occupation")

    # 3. Madera vs Reedley disagreements on the shared panel
    by_task: dict[tuple[str, str, str], str] = {}
    for r in draw1:
        if r["program_id"] in {"MADERA_43705", "REEDLEY_19456"}:
            by_task[(r["program_id"], r["onetsoc_code"], r["condition"],
                     r["task_id"])] = r["validated_classification"]
    differing: set[tuple[str, str]] = set()
    keys = {(p, s, c, t) for (p, s, c, t) in by_task}
    for (p1, s, c, t) in keys:
        if p1 != "MADERA_43705":
            continue
        k2 = ("REEDLEY_19456", s, c, t)
        if k2 in by_task and by_task[(p1, s, c, t)] != by_task[k2]:
            differing.add((s, c))
    for (s, c) in differing:
        for pid in ("MADERA_43705", "REEDLEY_19456"):
            if (pid, s, c) in groups:
                chosen[(pid, s, c)].add("madera_reedley_label_difference")

    # 4. every negative-control SOC
    for (pid, soc, cond) in groups:
        if soc in NEGATIVE_CONTROLS:
            chosen[(pid, soc, cond)].add("negative_control_soc")

    # Never re-draw a Madera Condition C alias: it is byte-identical to B, so a
    # repeat would only re-measure B under another name.
    return sorted((p, s, c, "+".join(sorted(reasons)))
                  for (p, s, c), reasons in chosen.items()
                  if not (p == "MADERA_43705" and c == "C"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="list the groups that would be re-drawn; no requests")
    ap.add_argument("--limit", type=int, default=0,
                    help="stop after N groups (0 = all); for checkpointed batches")
    args = ap.parse_args()

    r7 = load_runner()
    data = r7.load_inputs(OUT)
    aoc = r7.load_aoc()
    packets, _ = r7._task_packet_build(data, aoc, OUT)
    draw1 = load_draw1()
    if not draw1:
        raise SystemExit("no completed draw-1 judgments yet; run the runner first")

    groups = select_groups(draw1, data["panels"])
    print(f"reliability selection: {len(groups)} groups "
          f"({len(draw1)} draw-1 rows available)")
    reasons = Counter(g[3] for g in groups)
    for reason, n in sorted(reasons.items(), key=lambda x: -x[1]):
        print(f"   {n:>3}  {reason}")

    if args.dry_run:
        for pid, soc, cond, why in groups:
            print(f"   {pid:<14} {soc:<11} {cond}  {why}")
        return 0

    existing = read_csv(OUT / "reliability_task_judgments.csv")
    done = {(r["program_id"], r["onetsoc_code"], r["condition"], str(r["task_id"]))
            for r in existing}

    client = r7.load_module("openrouter_client_run7", ROOT / "scripts" / "openrouter_client.py")
    sys.modules["openrouter_client"] = client
    client.init_credentials(str(ROOT))
    budget = client.Budget(str(r7.LEDGER), float("inf"))

    failures: list[dict] = []
    run_rows = list(existing)
    issued = 0
    for pid, soc, cond, why in groups:
        if args.limit and issued >= args.limit:
            break
        tasks = data["tasks"][pid][soc]
        need = [t for t in tasks
                if (pid, soc, cond, str(t["task_id"])) not in done]
        if not need:
            continue
        packet = packets[(pid, soc, cond)]
        excerpts = packet["excerpts"]
        plos = data["plos"][pid]
        validator = lambda parsed, _pid=pid, _soc=soc, _tasks=tasks, \
            _plos=plos, _exc=excerpts, _cond=cond: r7.validate_task(
                aoc, parsed, _pid, _soc, _tasks, _plos, _exc, _cond)
        try:
            result, parsed = r7.call_one(
                client, budget, OUT, packet["messages"], validator,
                pid=pid, soc=soc, condition=cond, request_kind="task",
                max_tokens=r7.GENERATION["max_tokens"],
                packet_sha=packet["packet_sha256"],
                expected_ids=[str(t["task_id"]) for t in tasks],
                draw=DRAW, temperature=RELIABILITY_TEMPERATURE)
        except Exception as exc:
            failures.append({"program_id": pid, "onetsoc_code": soc,
                             "condition": cond, "reason": why,
                             "error": f"{type(exc).__name__}: {exc}"})
            r7.atomic_json(OUT / "reliability_failures.json", failures)
            print(f"   FAIL {pid}/{soc}/{cond}: {type(exc).__name__}")
            continue
        by_item = {str(x["item_id"]): x for x in parsed["items"]}
        for task in tasks:
            row = r7.task_row(by_item[str(task["task_id"])], task, pid, soc, cond,
                              data["profiles"][pid], result,
                              packet["packet_sha256"],
                              packet["excerpts"].get(str(task["task_id"]), []))
            row["draw"] = 2
            row["temperature"] = RELIABILITY_TEMPERATURE
            row["response_id"] = result.get("response_id", "")
            row["reliability_reason"] = why
            row["reliability_run"] = RUN
            if str(row["task_id"]) in {str(t["task_id"]) for t in need}:
                run_rows.append(row)
                done.add((pid, soc, cond, str(row["task_id"])))
        issued += 1
        r7.atomic_csv(OUT / "reliability_task_judgments.csv", run_rows)
        print(f"   ok  {pid}/{soc}/{cond}  ({len(tasks)} tasks, reason={why})")

    # ---- compare draw 2 against draw 1 -------------------------------------
    d1 = {(r["program_id"], r["onetsoc_code"], r["condition"], str(r["task_id"])):
          r for r in draw1}
    pairs, per_group = [], []
    grouped: dict[tuple[str, str, str], list[tuple[dict, dict]]] = defaultdict(list)
    for r in run_rows:
        key = (r["program_id"], r["onetsoc_code"], r["condition"], str(r["task_id"]))
        if key in d1:
            grouped[key[:3]].append((d1[key], r))
    for (pid, soc, cond), items in sorted(grouped.items()):
        exact = pos_zero = 0
        credit_delta = 0.0
        for a, b in items:
            la, lb = a["validated_classification"], b["validated_classification"]
            ca, cb = float(a["credit"]), float(b["credit"])
            exact += int(la == lb)
            pos_zero += int((ca > 0) == (cb > 0))
            credit_delta += cb - ca
            pairs.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                          "condition": cond, "task_id": a["task_id"],
                          "importance": a["task_importance"],
                          "draw1_classification": la, "draw2_classification": lb,
                          "draw1_credit": ca, "draw2_credit": cb,
                          "draw1_evidence_source": a.get("evidence_source", ""),
                          "draw2_evidence_source": b.get("evidence_source", ""),
                          "exact_agreement": "Y" if la == lb else "N",
                          "positive_vs_zero_agreement": "Y" if (ca > 0) == (cb > 0) else "N"})
        n = len(items)
        per_group.append({"run_id": "run_007", "program_id": pid,
                          "onetsoc_code": soc, "condition": cond,
                          "draw1_temperature": 0.0, "draw2_temperature": RELIABILITY_TEMPERATURE,
                          "n_paired_tasks": n, "n_exact_agreement": exact,
                          "exact_label_agreement": round(exact / n, 4),
                          "n_positive_vs_zero_agreement": pos_zero,
                          "positive_vs_zero_agreement": round(pos_zero / n, 4),
                          "sum_credit_draw1": round(sum(float(a["credit"]) for a, _ in items), 4),
                          "sum_credit_draw2": round(sum(float(b["credit"]) for _, b in items), 4),
                          "net_credit_delta": round(credit_delta, 4),
                          "reliability_reason": next(
                              (r.get("reliability_reason", "") for _, r in items), "")})
    r7.atomic_csv(OUT / "reliability_pairs.csv", pairs)
    r7.atomic_csv(OUT / "reliability_results.csv", per_group)
    r7.atomic_json(OUT / "reliability_run_manifest.json", {
        "run_id": "run_007", "run": RUN,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "draw": 2, "temperature": RELIABILITY_TEMPERATURE,
        "cache_salt": "run_007|task|<pid>|<soc>|<cond>|draw2",
        "selection_rules": [
            "every group containing a direct/partial/uncertain Task judgment",
            "CLOVIS_37286 management occupation 11-9111.00 in every condition",
            "shared-panel SOC x condition where Madera and Reedley labels differ",
            "every negative-control SOC (13-2011.00, 15-1252.00) in every program"],
        "excluded": "MADERA_43705 Condition C (byte-identical alias of B)",
        "groups_selected": len(groups), "groups_completed": len(per_group),
        "paired_task_rows": len(pairs), "failed_groups": failures,
        "note": "Reliability measures reproducibility only; it is not human ground truth."})

    if per_group:
        n_all = sum(g["n_paired_tasks"] for g in per_group)
        print(f"\npaired tasks={n_all}  "
              f"exact={sum(g['n_exact_agreement'] for g in per_group)/n_all:.1%}  "
              f"positive-vs-zero="
              f"{sum(g['n_positive_vs_zero_agreement'] for g in per_group)/n_all:.1%}")
        print(f"groups completed={len(per_group)}/{len(groups)}  failures={len(failures)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())