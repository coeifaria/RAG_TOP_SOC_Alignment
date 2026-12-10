#!/usr/bin/env python
"""Tests for scripts/89_retrieval_offline_eval.py."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("eval89", SCRIPTS / "89_retrieval_offline_eval.py")
eval89 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eval89)


class TestRetrievalOfflineEval(unittest.TestCase):
    def test_01_reproduces_baseline_spearman_and_both_blocks(self):
        res = eval89.evaluate_all()
        rows = res["rows"]
        # 2 blocks * 3 runs * 5 metrics = 30 rows
        self.assertEqual(len(rows), 30)

        idx = {(r["query_block"], r["run"], r["metric"]): r for r in rows}

        # Baseline values to reproduce (controls excluded, original titled queries):
        # 0956.50 saved: plo_max 0.59, task_best 0.63; V1V2: 0.54, 0.74.
        # 0708.10 saved: 0.47, 0.67; V1V2: 0.58, 0.80.
        r_0956_plo = idx[("original_titled", "0956_50", "rank_mean_plo_max")]
        r_0956_tb = idx[("original_titled", "0956_50", "rank_mean_task_best")]
        self.assertAlmostEqual(float(r_0956_plo["spearman_saved"]), 0.59, places=2)
        self.assertAlmostEqual(float(r_0956_tb["spearman_saved"]), 0.63, places=2)
        self.assertAlmostEqual(float(r_0956_plo["spearman_V1V2"]), 0.54, places=2)
        self.assertAlmostEqual(float(r_0956_tb["spearman_V1V2"]), 0.74, places=2)

        r_0708_plo = idx[("original_titled", "0708_10", "rank_mean_plo_max")]
        r_0708_tb = idx[("original_titled", "0708_10", "rank_mean_task_best")]
        self.assertAlmostEqual(float(r_0708_plo["spearman_saved"]), 0.47, places=2)
        self.assertAlmostEqual(float(r_0708_tb["spearman_saved"]), 0.67, places=2)
        self.assertAlmostEqual(float(r_0708_plo["spearman_V1V2"]), 0.58, places=2)
        self.assertAlmostEqual(float(r_0708_tb["spearman_V1V2"]), 0.80, places=2)

        # Raw block exists too
        self.assertIn(("raw_plo_v2", "0956_50", "rank_task_best_im"), idx)
        self.assertIn(("raw_plo_v2", "0708_10", "rank_rrf"), idx)


if __name__ == "__main__":
    unittest.main(verbosity=2)
