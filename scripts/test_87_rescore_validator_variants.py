#!/usr/bin/env python
"""Tests for scripts/87_rescore_validator_variants.py."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import importlib.util

spec = importlib.util.spec_from_file_location(
    "rescore87", SCRIPTS / "87_rescore_validator_variants.py"
)
rescore87 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rescore87)


class TestRescoreValidatorVariants(unittest.TestCase):
    def test_01_rescore_real_runs_and_outputs(self):
        out_dir = ROOT / "outputs" / "validator_rescore"
        manifest = rescore87.rescore_all(ROOT / "outputs", out_dir)
        self.assertEqual(manifest["counts"]["total_runs"], 3)
        self.assertEqual(manifest["counts"]["total_rows"], 868)
        self.assertEqual(manifest["counts"]["changed_rows"], 48)
        self.assertEqual(manifest["counts"]["coverage_soc_rows"], 51)

        all_df = pd.read_csv(out_dir / "rescored_all_rows.csv", dtype=str, keep_default_na=False)
        chg_df = pd.read_csv(out_dir / "rescored_changed_rows.csv", dtype=str, keep_default_na=False)
        cov_df = pd.read_csv(out_dir / "coverage_by_variant.csv", dtype=str, keep_default_na=False)
        man_json = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))

        self.assertEqual(len(all_df), 868)
        self.assertEqual(len(chg_df), 48)
        self.assertEqual(len(cov_df), 51)
        self.assertIn("knowledge_verb_regex", man_json)
        self.assertIn("0956_50", man_json["inputs"])
        self.assertIn("0708_10", man_json["inputs"])
        self.assertIn("0113_00", man_json["inputs"])

        # Check weighted coverage matches known benchmarks
        row_4122 = cov_df[(cov_df["run"] == "0956_50") & (cov_df["onetsoc_code"] == "51-4122.00")].iloc[0]
        self.assertAlmostEqual(float(row_4122["weighted_coverage_V1V2"]) * 100.0, 38.2, places=1)
        self.assertEqual(int(row_4122["n_positive_V1V2"]), 12)

    def test_02_hard_fail_on_saved_credit_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            run_dir = tmp_root / "run_top_fake"
            run_dir.mkdir(parents=True)
            df = pd.read_csv(
                ROOT / "outputs" / "run_top_0956_50" / "structured_alignment_judgments.csv",
                dtype=str,
                keep_default_na=False,
            ).head(2).copy()
            # Corrupt saved credit so v1_saved cannot match
            df.loc[0, "credit"] = "9.9"
            df.to_csv(run_dir / "structured_alignment_judgments.csv", index=False)
            with self.assertRaises(AssertionError):
                rescore87.rescore_all(tmp_root, tmp_root / "validator_rescore")


if __name__ == "__main__":
    unittest.main(verbosity=2)
