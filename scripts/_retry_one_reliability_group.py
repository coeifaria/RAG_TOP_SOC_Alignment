"""One-shot retry for a reliability group the validator rejected twice.

Uses a fresh cache salt (draw2_retry1) at the same temperature as draw 2, so a
previously rejected (and therefore cached) response is not reused. Appends the
resulting rows to reliability_task_judgments.csv tagged draw=2.
"""
from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "run_007"
PID, SOC, COND = "REEDLEY_19456", "11-9013.00", "A"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    r7 = load("r7_mod", ROOT / "scripts" / "76_run_007_judging.py")
    data = r7.load_inputs(OUT)
    aoc = r7.load_aoc()
    packets, _ = r7._task_packet_build(data, aoc, OUT)

    tasks = data["tasks"][PID][SOC]
    packet = packets[(PID, SOC, COND)]
    client = r7.load_module("openrouter_client_run7", ROOT / "scripts" / "openrouter_client.py")
    sys.modules["openrouter_client"] = client
    client.init_credentials(str(ROOT))
    budget = client.Budget(str(r7.LEDGER), float("inf"))
    validator = lambda parsed: r7.validate_task(
        aoc, parsed, PID, SOC, tasks, data["plos"][PID], packet["excerpts"], COND)

    print(f"fresh-salt retry: {PID} {SOC} {COND} ({len(tasks)} tasks)")
    result, parsed = r7.call_one(
        client, budget, OUT, packet["messages"], validator,
        pid=PID, soc=SOC, condition=COND, request_kind="task",
        max_tokens=r7.GENERATION["max_tokens"], packet_sha=packet["packet_sha256"],
        expected_ids=[str(t["task_id"]) for t in tasks],
        draw="draw2_retry1", temperature=0.30)

    by = {str(x["item_id"]): x for x in parsed["items"]}
    path = OUT / "reliability_task_judgments.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline="")))
    have = {(r["program_id"], r["onetsoc_code"], r["condition"], str(r["task_id"]))
            for r in rows}
    added = 0
    for t in tasks:
        key = (PID, SOC, COND, str(t["task_id"]))
        if key in have:
            continue
        row = r7.task_row(by[str(t["task_id"])], t, PID, SOC, COND,
                          data["profiles"][PID], result, packet["packet_sha256"],
                          packet["excerpts"].get(str(t["task_id"]), []))
        row["draw"] = "2"
        row["temperature"] = 0.30
        row["response_id"] = result.get("response_id", "")
        row["reliability_reason"] = "retry_after_validator_rejection"
        row["reliability_run"] = "run_007_reliability"
        rows.append(row)
        added += 1
    r7.atomic_csv(path, rows)
    groups = {(r["program_id"], r["onetsoc_code"], r["condition"]) for r in rows}
    print(f"appended {added} rows | groups {len(groups)}/58 | rows {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())