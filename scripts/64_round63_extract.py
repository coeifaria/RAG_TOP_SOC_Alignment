#!/usr/bin/env python
"""Round 6.3 Step 1 -- baseline inventory and focused sampling (no API).

    uv run python scripts/64_round63_extract.py

Reads (read-only): outputs/run_006_2/* judgments, transitions, stability,
worklist, program PLOs, task inventory, positive-control probes.
Writes outputs/run_006_3/:
  baseline_judgment_inventory.csv   every Round 6.2 primary judgment + flags
  focused_evaluation_sample.csv     deduplicated sample with reasons
and prints the focused (program, SOC) pair list for the paid run.
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT2 = os.path.join(ROOT, "outputs", "run_006_2")
OUT = os.path.join(ROOT, "outputs", "run_006_3")
POSITIVE = {"direct", "partial"}
CTRL = {"13-2011.00", "15-1252.00"}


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


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    cfg = json.load(open(os.path.join(ROOT, "config_run_006_3.json"),
                         encoding="utf-8"))
    strict = rd(os.path.join(OUT2, "strict_rubric_judgments.csv"))
    calib = rd(os.path.join(OUT2, "calibrated_rubric_judgments.csv"))
    trans = rd(os.path.join(OUT2, "judgment_transitions.csv"))
    stab = rd(os.path.join(OUT2, "positive_label_stability.csv"))
    plos = rd(os.path.join(OUT2, "program_learning_objectives.csv"))
    inv = rd(os.path.join(OUT2, "soc_task_inventory.csv"))
    probes = {f"{p['task_id']}|{p['onetsoc_code']}": p for p in
              rd(os.path.join(OUT2, "positive_control_candidates.csv"))}

    checks = []

    def chk(name, ok, detail=""):
        checks.append((bool(ok), name, detail))

    # -------------------------------------------------- baseline identity
    chk("Round 6.2 baseline: 314 strict + 314 calibrated rows",
        len(strict) == 314 and len(calib) == 314,
        f"{len(strict)}/{len(calib)}")
    sp = sum(1 for r in strict if r["label"] in POSITIVE)
    cp = sum(1 for r in calib if r["label"] in POSITIVE)
    chk("baseline positives match the published figures "
        "(strict 23, calibrated 32)", sp == 23 and cp == 32,
        f"{sp}/{cp}")
    eh_cp = sum(1 for r in calib if r["label"] in POSITIVE
                and r["program_id"] == "EH")
    pca_cp = sum(1 for r in calib if r["label"] in POSITIVE
                 and r["program_id"] == "PCA")
    chk("baseline positives by program (EH 31, PCA 1)",
        eh_cp == 31 and pca_cp == 1, f"{eh_cp}/{pca_cp}")
    ctrl_rows = sum(1 for r in calib if r["label"] in POSITIVE
                    and r["onetsoc_code"] in CTRL)
    ctrl_rows_s = sum(1 for r in strict if r["label"] in POSITIVE
                      and r["onetsoc_code"] in CTRL)
    chk("five control positive rows across primary conditions "
        "(3 calibrated + 2 strict)", ctrl_rows == 3 and ctrl_rows_s == 2,
        f"{ctrl_rows}/{ctrl_rows_s}")
    chk("task inventory unchanged (157 rows)", len(inv) == 157,
        str(len(inv)))
    chk("program PLOs unchanged (7 EH + 4 PCA)",
        sum(1 for r in plos if r["program_id"] == "EH") == 7
        and sum(1 for r in plos if r["program_id"] == "PCA") == 4)
    chk("no degree propagation PLO present",
        not any("propagation" in r["text"].lower() for r in plos
                if r["program_id"] == "EH"))

    # ------------------------------------------------- baseline inventory
    cal_map = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
               for r in calib}
    str_map = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
               for r in strict}
    lost_pos = {(s["program_id"], s["onetsoc_code"], s["task_id"])
                for s in stab if s["positive_lost_on_redraw"] == "True"}
    strict_only = {k for k, r in str_map.items()
                   if r["label"] in POSITIVE
                   and cal_map.get(k, {}).get("label") not in POSITIVE}

    # deterministic stratified zero-credit picks
    zero_pool = defaultdict(list)
    for r in calib:
        if r["label"] not in POSITIVE:
            grp = ("distant_negative_controls"
                   if r["onetsoc_code"] in CTRL
                   else next(g for g, cs in cfg["socs"].items()
                             if r["onetsoc_code"] in cs))
            zero_pool[grp].append(r)
    zero_pick = set()
    for grp, rows in zero_pool.items():
        rows.sort(key=lambda r: (-float(r["task_importance"]),
                                 r["program_id"], r["task_id"]))
        for r in rows[:10]:
            zero_pick.add((r["program_id"], r["onetsoc_code"],
                           r["task_id"]))
    # clear action-oriented EH candidates currently zero-credit
    probe_pos = set()
    for k, r in cal_map.items():
        p = probes.get(f"{r['task_id']}|{r['onetsoc_code']}")
        if (p and p["probe_group"] in ("candidate_positive_control", "both")
                and r["program_id"] == "EH"
                and r["label"] not in POSITIVE):
            probe_pos.add(k)
    probe_pos = set(sorted(probe_pos,
                           key=lambda k: -float(cal_map[k]
                                                ["task_importance"]))[:15])
    # ambiguous partials: zero-credit rows whose 6.2 explanation describes
    # a component of the task
    amb = set()
    for k, r in cal_map.items():
        if r["label"] not in POSITIVE and (
                "component" in r["explanation"].lower()
                or "one component" in r["explanation"].lower()):
            amb.add(k)
    amb = set(sorted(amb, key=lambda k: -float(cal_map[k]
                                               ["task_importance"]))[:12])
    # high-importance rows not otherwise included
    high = set()
    for r in sorted(calib, key=lambda r: -float(r["task_importance"])):
        if len(high) >= 8:
            break
        k = (r["program_id"], r["onetsoc_code"], r["task_id"])
        high.add(k)

    reasons = defaultdict(list)
    for k, r in cal_map.items():
        if r["label"] in POSITIVE:
            reasons[k].append("positive_calibrated_6_2")
    for k in strict_only:
        reasons[k].append("strict_only_positive_rejected_by_calibration")
    for r in list(calib) + list(strict):
        if r["onetsoc_code"] in CTRL and r["label"] in POSITIVE:
            kk = (r["program_id"], r["onetsoc_code"], r["task_id"])
            if "positive_on_negative_control" not in reasons[kk]:
                reasons[kk].append("positive_on_negative_control")
    for k in zero_pick:
        reasons[k].append("stratified_zero_credit")
    for k in probe_pos:
        reasons[k].append("clear_action_oriented_positive_control")
    for k in amb:
        reasons[k].append("ambiguous_partial")
    for k in high:
        reasons[k].append("high_task_importance")
    for k in lost_pos:
        reasons[k].append("positive_failed_to_reproduce")

    inv_rows = []
    for k, r in sorted(cal_map.items()):
        s = str_map[k]
        p = probes.get(f"{r['task_id']}|{r['onetsoc_code']}", {})
        rs = reasons.get(k, [])
        inv_rows.append({
            "run_id": "run_006_3",
            "program_id": r["program_id"], "onetsoc_code": r["onetsoc_code"],
            "occupation_title": r["occupation_title"],
            "is_negative_control": "Y" if r["onetsoc_code"] in CTRL
            else "N",
            "task_id": r["task_id"], "task_text": r["task_text"],
            "task_importance": r["task_importance"],
            "baseline_strict_label": s["label"],
            "baseline_strict_credit": s["credit"],
            "baseline_calibrated_label": r["label"],
            "baseline_calibrated_credit": r["credit"],
            "baseline_positive_calibrated":
                "Y" if r["label"] in POSITIVE else "N",
            "baseline_positive_strict":
                "Y" if s["label"] in POSITIVE else "N",
            "probe_group": p.get("probe_group", ""),
            "in_focused_sample": "Y" if rs else "N",
            "inclusion_reasons": "|".join(rs),
        })
    write(os.path.join(OUT, "baseline_judgment_inventory.csv"), inv_rows)

    sample = [r for r in inv_rows if r["in_focused_sample"] == "Y"]
    pairs = sorted({(r["program_id"], r["onetsoc_code"]) for r in sample})
    for r in sample:
        r["sampling_method"] = ("deterministic rule set in "
                                "config_run_006_3.json::sampling; "
                                "deduplicated by (program, soc, task); "
                                "previous labels neither trusted nor "
                                "assumed correct")
        r["human_label"] = ""
        r["human_notes"] = ""
    write(os.path.join(OUT, "focused_evaluation_sample.csv"), sample)

    manifest = {
        "run_id": "run_006_3",
        "baseline_rows": len(inv_rows),
        "sample_rows": len(sample),
        "sample_pairs": [f"{p}/{s}" for p, s in pairs],
        "reason_counts": dict(Counter(x for r in sample
                                      for x in r["inclusion_reasons"]
                                      .split("|"))),
        "checks_passed": sum(1 for ok, _, _ in checks if ok),
        "checks_total": len(checks),
    }
    with open(os.path.join(OUT, "sampling_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    npass = sum(1 for ok, _, _ in checks if ok)
    print(f"{npass}/{len(checks)} baseline checks passed")
    for ok, name, detail in checks:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    print(f"\nbaseline inventory rows: {len(inv_rows)}")
    print(f"focused sample rows: {len(sample)} across {len(pairs)} "
          f"(program, SOC) pairs")
    print("reasons:", json.dumps(manifest["reason_counts"], indent=2))
    print("focused pairs:", ", ".join(f"{p}/{s}" for p, s in pairs))
    print("API cost this step: $0.00")
    return 0 if npass == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
