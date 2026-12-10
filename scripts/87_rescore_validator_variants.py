#!/usr/bin/env python
"""Item 2: Zero-API rescoring of all saved TOP runs under v1_saved, V1, V2, V1V2.

Inputs:
  every outputs/run_top_*/structured_alignment_judgments.csv (excluding *_v2)
Outputs (under outputs/validator_rescore/):
  - rescored_all_rows.csv
  - rescored_changed_rows.csv
  - coverage_by_variant.csv
  - manifest.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import aoc_validation_v2 as v2  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def discover_saved_run_files(outputs_dir: Path) -> list[tuple[str, Path]]:
    found = []
    for sub in sorted(outputs_dir.glob("run_top_*")):
        if not sub.is_dir():
            continue
        if sub.name.endswith("_v2"):
            continue
        csv_path = sub / "structured_alignment_judgments.csv"
        if csv_path.exists():
            run_slug = sub.name[len("run_top_"):]
            found.append((run_slug, csv_path))
    return found


def rescore_all(
    outputs_dir: Path | None = None,
    out_dir: Path | None = None,
) -> dict:
    outputs_dir = outputs_dir or (ROOT / "outputs")
    out_dir = out_dir or (outputs_dir / "validator_rescore")
    out_dir.mkdir(parents=True, exist_ok=True)

    run_files = discover_saved_run_files(outputs_dir)
    if not run_files:
        raise FileNotFoundError(f"No outputs/run_top_*/structured_alignment_judgments.csv found in {outputs_dir}")

    all_rescored: list[dict] = []
    changed_rows: list[dict] = []
    coverage_rows: list[dict] = []
    input_hashes: dict[str, dict] = {}

    for run_slug, csv_path in run_files:
        df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
        rows = df.to_dict(orient="records")
        input_hashes[run_slug] = {
            "path": str(csv_path.relative_to(ROOT)) if csv_path.is_relative_to(ROOT) else str(csv_path),
            "sha256": sha256_file(csv_path),
            "row_count": len(rows),
        }

        by_soc: dict[str, list[dict]] = defaultdict(list)

        for r in rows:
            prop, s1, s2 = v2.rebuild_s1_s2_from_row(r)
            saved_cred = float(r["credit"])

            res_saved = v2.apply_validation_v2_detailed(prop, s1, s2, "v1_saved")
            if abs(res_saved["credit"] - saved_cred) > 1e-12 or res_saved["validated"] != r["validated_classification"]:
                raise AssertionError(
                    f"HARD FAIL: v1_saved mismatch on {run_slug} {r['onetsoc_code']}/{r['task_id']}: "
                    f"saved=({r['validated_classification']}, {saved_cred}) vs "
                    f"v1_saved=({res_saved['validated']}, {res_saved['credit']})"
                )

            res_v1 = v2.apply_validation_v2_detailed(prop, s1, s2, "V1")
            res_v2 = v2.apply_validation_v2_detailed(prop, s1, s2, "V2")
            res_v1v2 = v2.apply_validation_v2_detailed(prop, s1, s2, "V1V2")

            rules_combined = []
            for rn in res_v1["rules_fired"] + res_v2["rules_fired"] + res_v1v2["rules_fired"]:
                if rn not in rules_combined:
                    rules_combined.append(rn)

            out_row = dict(r)
            out_row["run"] = run_slug
            out_row["credit_saved"] = f"{saved_cred:.1f}"
            out_row["credit_V1"] = f"{res_v1['credit']:.1f}"
            out_row["credit_V2"] = f"{res_v2['credit']:.1f}"
            out_row["credit_V1V2"] = f"{res_v1v2['credit']:.1f}"
            out_row["validated_V1"] = res_v1["validated"]
            out_row["validated_V2"] = res_v2["validated"]
            out_row["validated_V1V2"] = res_v1v2["validated"]
            out_row["status_V1"] = res_v1["status"]
            out_row["status_V2"] = res_v2["status"]
            out_row["status_V1V2"] = res_v1v2["status"]
            out_row["rules_fired"] = "|".join(rules_combined)
            out_row["v1_reason_list"] = "|".join(res_saved["v1_reasons"])

            all_rescored.append(out_row)
            by_soc[r["onetsoc_code"]].append(out_row)

            if any(
                abs(c - saved_cred) > 1e-12
                for c in (res_v1["credit"], res_v2["credit"], res_v1v2["credit"])
            ):
                changed_rows.append(out_row)

        for soc, srows in sorted(by_soc.items()):
            n_tasks = len(srows)
            imps = [float(x["task_importance"]) for x in srows]
            im_sum = sum(imps)
            cov_row = {
                "run": run_slug,
                "onetsoc_code": soc,
                "soc_title": srows[0].get("soc_title", ""),
                "n_tasks": n_tasks,
                "im_sum": round(im_sum, 4),
            }
            for var, cred_key, val_key in (
                ("saved", "credit_saved", "validated_classification"),
                ("V1", "credit_V1", "validated_V1"),
                ("V2", "credit_V2", "validated_V2"),
                ("V1V2", "credit_V1V2", "validated_V1V2"),
            ):
                creds = [float(x[cred_key]) for x in srows]
                n_pos = sum(1 for x in srows if x[val_key] in v2.POSITIVE)
                w_cov = (sum(im * c for im, c in zip(imps, creds)) / im_sum) if im_sum > 0 else 0.0
                u_cov = (sum(creds) / n_tasks) if n_tasks > 0 else 0.0
                cov_row[f"n_positive_{var}"] = n_pos
                cov_row[f"weighted_coverage_{var}"] = round(w_cov, 6)
                cov_row[f"unweighted_coverage_{var}"] = round(u_cov, 6)
            coverage_rows.append(cov_row)

    # Write CSVs deterministically
    if all_rescored:
        fieldnames = list(all_rescored[0].keys())
        with (out_dir / "rescored_all_rows.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(all_rescored)

        with (out_dir / "rescored_changed_rows.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(changed_rows)

    cov_fields = list(coverage_rows[0].keys()) if coverage_rows else []
    with (out_dir / "coverage_by_variant.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cov_fields)
        w.writeheader()
        w.writerows(coverage_rows)

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "script": "scripts/87_rescore_validator_variants.py",
        "validator_module": "scripts/aoc_validation_v2.py",
        "inputs": input_hashes,
        "variant_definitions": {
            "v1_saved": "Exact wrapper around 65_round63_evaluate.apply_validation (verified byte/credit identical on all rows).",
            "V1": "For proposed=='partial', if v1 reason list is EXACTLY ['cross_domain_transfer_without_object_match'] and object_alignment=='meaningful_subcomponent', restore partial (0.5).",
            "V2": "Deterministic tightening on positive matches in order a->b->c: no_mandatory_action_supported -> uncertain (0.0); knowledge_verb_plo_action -> uncertain (0.0); direct_missing_mandatory -> partial (0.5).",
            "V1V2": "Apply V1 restoration first, then V2 tightening.",
        },
        "knowledge_verb_regex": v2.KNOWLEDGE_VERB_REGEX_STR,
        "counts": {
            "total_runs": len(run_files),
            "total_rows": len(all_rescored),
            "changed_rows": len(changed_rows),
            "coverage_soc_rows": len(coverage_rows),
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    ap = argparse.ArgumentParser(description="Rescore all saved TOP runs under v1_saved/V1/V2/V1V2 (zero API).")
    ap.add_argument("--outputs-dir", type=Path, default=ROOT / "outputs")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "outputs" / "validator_rescore")
    args = ap.parse_args()
    manifest = rescore_all(args.outputs_dir, args.out_dir)
    print(json.dumps(manifest["counts"], indent=2))
    print(f"Wrote outputs to {args.out_dir}")


if __name__ == "__main__":
    main()
