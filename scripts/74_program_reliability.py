#!/usr/bin/env python
"""Reliability agreement for a program run (zero API; reads saved rows).

    uv run python scripts/74_program_reliability.py --dir outputs/program_37286

Compares the primary (temperature 0.0) judgments against the independent
temperature-0.3 repeat of the same byte-identical packets:

    exact classification agreement   - same label on the same task
    positive-vs-zero agreement       - does "has credit" agree?
    label transitions                - confusion pairs
    per-occupation agreement         - where instability concentrates

Agreement is a stability measure only: greater agreement does not
establish greater accuracy.

Writes `reliability_agreement.json` and `reliability_transitions.csv`
into the program directory.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "outputs",
                                                   "program_37286"))
    args = ap.parse_args()
    D = os.path.abspath(args.dir)
    D2 = D + "_reliability"

    prim = {(r["onetsoc_code"], r["task_id"]): r
            for r in rd(os.path.join(D, "structured_alignment_judgments.csv"))
            if r.get("draw", "1") in ("1", "", "None")}
    rel_p = os.path.join(D2, "structured_alignment_judgments.csv")
    if not os.path.exists(rel_p):
        print(f"no reliability judgments at {rel_p}")
        return 1
    rel = {(r["onetsoc_code"], r["task_id"]): r
           for r in rd(rel_p) if r.get("draw", "1") in ("1", "", "None")}

    keys = sorted(set(prim) & set(rel))
    missing = set(prim) ^ set(rel)
    n = len(keys)
    print(f"primary rows {len(prim)} | repeat rows {len(rel)} | "
          f"paired {n} | unpaired {len(missing)}")

    exact = same_credit = 0
    transitions = Counter()
    per_soc = defaultdict(lambda: [0, 0])       # soc -> [agree, total]
    trans_rows = []
    for k in keys:
        a, b = prim[k], rel[k]
        la, lb = a["validated_classification"], b["validated_classification"]
        ca, cb = float(a["credit"]), float(b["credit"])
        exact += la == lb
        same_credit += (ca > 0) == (cb > 0)
        transitions[(la, lb)] += 1
        per_soc[k[0]][1] += 1
        per_soc[k[0]][0] += la == lb
        if la != lb:
            trans_rows.append({
                "onetsoc_code": k[0], "task_id": k[1],
                "primary_label": la, "repeat_label": lb,
                "primary_credit": ca, "repeat_credit": cb,
                "task_text": a["task_text"][:300],
                "explanation_primary": a["explanation"][:300],
                "explanation_repeat": b["explanation"][:300],
            })

    summary = {
        "n_paired_tasks": n,
        "n_unpaired": len(missing),
        "primary_temperature": 0.0,
        "repeat_temperature": 0.3,
        "exact_classification_pct": round(100.0 * exact / n, 1) if n else None,
        "positive_vs_zero_agreement_pct": (
            round(100.0 * same_credit / n, 1) if n else None),
        "primary_positive_count": sum(
            1 for k in keys if float(prim[k]["credit"]) > 0),
        "repeat_positive_count": sum(
            1 for k in keys if float(rel[k]["credit"]) > 0),
        "primary_label_distribution": dict(
            Counter(prim[k]["validated_classification"] for k in keys)),
        "repeat_label_distribution": dict(
            Counter(rel[k]["validated_classification"] for k in keys)),
        "label_transitions": {f"{a} -> {b}": c for (a, b), c in
                              sorted(transitions.items()) if a != b},
        "agreement_by_occupation": {
            s: round(100.0 * v[0] / v[1], 1) for s, v in sorted(per_soc.items())},
        "caveat": ("agreement measures stability of the rubric on identical "
                   "inputs, not accuracy; no human ground truth is asserted"),
    }
    with open(os.path.join(D, "reliability_agreement.json"), "w",
              encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    if trans_rows:
        with open(os.path.join(D, "reliability_transitions.csv"), "w",
                  encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(trans_rows[0].keys()))
            w.writeheader()
            w.writerows(trans_rows)

    print(f"exact classification agreement : "
          f"{summary['exact_classification_pct']}%")
    print(f"positive-vs-zero agreement     : "
          f"{summary['positive_vs_zero_agreement_pct']}%")
    print(f"primary positives {summary['primary_positive_count']} vs "
          f"repeat positives {summary['repeat_positive_count']}")
    print("transitions:", summary["label_transitions"] or "{} (none)")
    print(f"wrote reliability_agreement.json"
          f"{' + reliability_transitions.csv' if trans_rows else ''} in {D}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
