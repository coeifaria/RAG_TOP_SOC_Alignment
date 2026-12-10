#!/usr/bin/env python
"""Offline verification of the completed Round 7 result set.

Run after scripts/76_run_007_judging.py --execute and
scripts/78_round7_reliability.py. Checks structural completeness, the
separation of the two measures, evidence integrity, negative controls,
reliability pairing, and that the protected historical files still hash
identically. Exits non-zero on any failure.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "run_007"
FAIL: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        FAIL.append(msg)
    print(f"  [{'ok' if cond else 'FAIL'}] {msg}")


def read(name: str) -> list[dict]:
    path = OUT / name
    if not path.is_file():
        FAIL.append(f"missing file: {name}")
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    print("== completeness ==")
    rows = read("task_judgments_by_condition.csv")
    check(len(rows) == 1629, f"1,629 task judgments (got {len(rows)})")
    per_cond = Counter(r["condition"] for r in rows)
    check(all(per_cond[c] == 543 for c in "ABC"),
          f"543 rows per condition (got {dict(per_cond)})")

    groups = Counter((r["program_id"], r["onetsoc_code"], r["condition"]) for r in rows)
    check(len(groups) == 96, f"96 program/SOC/condition groups (got {len(groups)})")
    check(all(n > 0 for n in groups.values()), "every group has rows")

    cov = read("task_coverage_by_condition.csv")
    check(len(cov) == 96, f"96 coverage rows (got {len(cov)})")
    bad = [r for r in cov if not (0.0 <= float(r["weighted_task_coverage"]) <= 1.0)]
    check(not bad, "weighted coverage within [0,1] for all 96 rows")
    check(all(r.get("source_status") == "complete_fixed_denominator" for r in cov),
          "every coverage row is a complete fixed denominator")
    cond_cmp = read("condition_comparison.csv")
    check(len(cond_cmp) == 9, f"9 condition-comparison rows (got {len(cond_cmp)})")
    check(all(r.get("composite") == "not_computed" for r in cond_cmp),
          "composite is reported as not_computed for every program/condition")

    rel = read("occupation_relevance_judgments.csv")
    check(len(rel) == 33, f"33 relevance judgments (got {len(rel)})")
    check(all(r.get("relevance_classification") for r in rel), "all relevance rows classified")

    print("== measure separation ==")
    rc = read("relevance_comparison.csv")
    check(len(rc) == 32, f"32 relevance/coverage comparison rows (got {len(rc)})")
    # no program/SOC may be marked both a negative control and relevance>low
    ctrl = [r for r in rc if r.get("is_negative_control") == "Y"]
    check(len(ctrl) == 6, f"6 negative-control rows across three programs (got {len(ctrl)})")
    promoted = [r for r in ctrl if r["relevance_classification"] in
                ("high_relevance", "moderate_relevance")]
    check(not promoted,
          "no negative control is promoted to high/moderate relevance "
          f"({Counter(r['relevance_classification'] for r in ctrl)})")
    check(all(r["relevance_classification"] == "high_relevance"
              for r in rc if r["onetsoc_code"] == "11-9111.00" and r["program_id"] == "CLOVIS_37286"),
          "Clovis 11-9111.00 retained as high_relevance")

    print("== negative controls: no task credit ==")
    CTRL = {"13-2011.00", "15-1252.00"}
    ctrl_rows = [r for r in rows if r["onetsoc_code"] in CTRL]
    check(len(ctrl_rows) == 369, f"369 control judgments (got {len(ctrl_rows)})")
    check(not [r for r in ctrl_rows if r["validated_classification"] in ("direct", "partial")],
          "no control judgment earns credit")

    print("== evidence integrity ==")
    pos = [r for r in rows if r["validated_classification"] in ("direct", "partial")]
    check(len(pos) == 29, f"29 positive judgments (got {len(pos)})")
    check(all(r["evidence_quote"].strip() for r in pos), "every positive carries a quote")
    check(all(r["supporting_plo_ids"].strip() or r["evidence_source"] == "required_course"
              for r in pos), "every positive cites PLO ids or a course")
    check(all(r["evidence_source"] == "plo" for r in pos if r["condition"] in ("A", "B")),
          "A/B positives are PLO-tier only")
    check(all(r["condition"] == "C" for r in pos if r["evidence_source"] == "required_course"),
          "course-tier positives appear only in condition C")
    # program-description tier is never used for task credit anywhere
    check(not [r for r in rows if r["evidence_source"] == "program_description"],
          "no task row credits the program description")

    print("== condition C policy ==")
    madera_c = [r for r in rows if r["program_id"] == "MADERA_43705" and r["condition"] == "C"]
    check(all("alias_of_B" in (r.get("c_evidence_status") or "") for r in madera_c),
          "Madera condition C rows are the documented B alias")
    check(all(r["evidence_source"] != "required_course" for r in madera_c),
          "Madera C credits no course evidence (none is verified required)")

    print("== reuse ==")
    reuse = [r for r in rows if r.get("reuse_source")]
    historical = [r for r in reuse if "alias_of_B" not in (r.get("reuse_source") or "")]
    check(len(historical) == 270, f"270 historically reused rows (got {len(historical)})")
    check(not [r for r in historical if r["condition"] != "A"],
          "historical reuse is condition A only")

    print("== reliability ==")
    rel2 = read("reliability_task_judgments.csv")
    check(len(rel2) > 0, f"draw-2 judgments written (got {len(rel2)})")
    check(all(str(r.get("draw")) == "2" for r in rel2), "every draw-2 row tagged draw=2")
    check(not set((r["program_id"], r["onetsoc_code"], r["condition"]) for r in rel2) - set(groups),
          "draw-2 groups are all drawn from the main panel")
    stats = read("reliability_results.csv")
    if stats and "n_paired_tasks" in stats[0]:
        pairs = read("reliability_pairs.csv")
        check(len(pairs) > 0, f"reliability pairs written (got {len(pairs)})")
        agree = sum(int(p["exact_agreement"] == "Y") for p in pairs)
        pz = sum(int(p["positive_vs_zero_agreement"] == "Y") for p in pairs)
        print(f"         exact label agreement {agree}/{len(pairs)} "
              f"({100*agree/max(1,len(pairs)):.1f}%) | positive-vs-zero {pz}/{len(pairs)} "
              f"({100*pz/max(1,len(pairs)):.1f}%)")
        check(agree > 0, "draw-2 agreement is non-degenerate")
    else:
        print("  [FAIL] reliability_results.csv has no paired-draw statistics")
        FAIL.append("reliability results missing")

    print("== spend (informational) ==")
    ledger = [json.loads(x) for x in (ROOT / "cache" / "api_usage.jsonl")
              .read_text(encoding="utf-8").splitlines() if x.strip()]
    total = sum(float(r.get("cost_usd") or 0) for r in ledger)
    r7 = sum(float(r.get("cost_usd") or 0) for r in ledger
             if str(r.get("run", "")).startswith("run_007"))
    print(f"         project {len(ledger)} rows ${total:.6f} | round 7 ${r7:.6f}")

    print("== protected historical files ==")
    man = json.loads((OUT / "run_manifest.json").read_text(encoding="utf-8"))
    prot = (man.get("preparation") or {}).get("protected_historical_files_before") or []
    mismatch, missing = [], []
    for e in prot:
        p = ROOT / e["path"]
        if not p.is_file():
            missing.append(e["path"])
        elif hashlib.sha256(p.read_bytes()).hexdigest() != e["sha256"]:
            mismatch.append(e["path"])
    check(len(prot) == 160, f"160 protected files recorded (got {len(prot)})")
    check(not missing, f"no protected file missing ({len(missing)} missing)")
    check(not mismatch, f"no protected file changed ({len(mismatch)} modified)")

    print()
    if FAIL:
        print(f"FAILED: {len(FAIL)} problem(s)")
        for f in FAIL:
            print("  -", f)
        return 1
    print("ALL ROUND 7 RESULT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
