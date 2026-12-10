#!/usr/bin/env python
"""Tests for scripts/aoc_validation_v2.py against saved TOP run CSVs and edge cases."""
from __future__ import annotations

import csv
import importlib.util
import sys
import unittest
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import aoc_validation_v2 as v2  # noqa: E402

RUNS = {
    "0956_50": ROOT / "outputs" / "run_top_0956_50" / "structured_alignment_judgments.csv",
    "0708_10": ROOT / "outputs" / "run_top_0708_10" / "structured_alignment_judgments.csv",
    "0113_00": ROOT / "outputs" / "run_top_0113_00" / "structured_alignment_judgments.csv",
}


def load_rows_pd(path: Path) -> list[dict]:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return df.to_dict(orient="records")


def weighted_pct(rows: list[dict], soc: str, variant: str) -> float:
    sub = [r for r in rows if r["onetsoc_code"] == soc]
    den = sum(float(r["task_importance"]) for r in sub)
    num = 0.0
    for r in sub:
        prop, s1, s2 = v2.rebuild_s1_s2_from_row(r)
        _, cred, _ = v2.apply_validation_v2(prop, s1, s2, variant)
        num += float(r["task_importance"]) * cred
    return round(num / den * 100.0, 1)


class TestAOCValidationV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = {slug: load_rows_pd(p) for slug, p in RUNS.items()}

    def test_01_row_counts_and_v1_saved_reproduces_exactly(self):
        self.assertEqual(len(self.data["0956_50"]), 281)
        self.assertEqual(len(self.data["0708_10"]), 306)
        self.assertEqual(len(self.data["0113_00"]), 281)
        total = sum(len(v) for v in self.data.values())
        self.assertEqual(total, 868)

        expected_pos = {"0956_50": (70, 46), "0708_10": (86, 76), "0113_00": (4, 3)}
        for slug, rows in self.data.items():
            prop_pos = sum(1 for r in rows if r["proposed_classification"] in v2.POSITIVE)
            val_pos = sum(1 for r in rows if r["validated_classification"] in v2.POSITIVE)
            self.assertEqual((prop_pos, val_pos), expected_pos[slug], slug)
            for r in rows:
                prop, s1, s2 = v2.rebuild_s1_s2_from_row(r)
                val, cred, status = v2.apply_validation_v2(prop, s1, s2, "v1_saved")
                self.assertEqual(cred, float(r["credit"]), (slug, r["onetsoc_code"], r["task_id"]))
                self.assertEqual(val, r["validated_classification"], (slug, r["onetsoc_code"], r["task_id"]))
                self.assertEqual(status, r["validation_status"], (slug, r["onetsoc_code"], r["task_id"]))

    def test_02_v1_restores_exact_25_rows(self):
        restored = {}
        for slug, rows in self.data.items():
            restored[slug] = set()
            for r in rows:
                prop, s1, s2 = v2.rebuild_s1_s2_from_row(r)
                val, cred, status = v2.apply_validation_v2(prop, s1, s2, "V1")
                if cred != float(r["credit"]):
                    self.assertEqual(cred, 0.5)
                    self.assertEqual(val, "partial")
                    self.assertEqual(status, "auto_validated:v1_subcomponent_transfer_restored")
                    restored[slug].add((r["onetsoc_code"], r["task_id"]))

        self.assertEqual(sum(len(s) for s in restored.values()), 25)
        self.assertEqual(len(restored["0956_50"]), 23)
        self.assertEqual(restored["0708_10"], {("15-1232.00", "1285")})
        self.assertEqual(restored["0113_00"], {("19-4021.00", "3741")})

        expected_0956 = {
            ("47-2011.00", tid) for tid in ("11438", "11439", "11440", "11443", "11448", "11449")
        } | {
            ("47-2152.00", "23466")
        } | {
            ("47-2211.00", tid) for tid in ("5173", "5174", "5175", "5177", "20638", "20639")
        } | {
            ("47-4031.00", "13630"),
            ("49-9098.00", "3082"),
        } | {
            ("51-4061.00", tid) for tid in ("12024", "12025", "12026", "12028", "12031")
        } | {
            ("51-4111.00", tid) for tid in ("8490", "8499", "8500")
        }
        self.assertEqual(restored["0956_50"], expected_0956)

    def test_03_10037_stays_zero_under_v1_and_v1v2(self):
        r10037 = next(
            r for r in self.data["0956_50"]
            if r["onetsoc_code"] == "51-2041.00" and r["task_id"] == "10037"
        )
        prop, s1, s2 = v2.rebuild_s1_s2_from_row(r10037)
        for var in ("V1", "V1V2"):
            val, cred, _ = v2.apply_validation_v2(prop, s1, s2, var)
            self.assertEqual(cred, 0.0, var)
            self.assertEqual(val, "uncertain", var)

    def test_04_v2_tightening_cases_and_rule_counts(self):
        # 0708.10 13-2011.00/21530 -> 0.0
        r21530 = next(
            r for r in self.data["0708_10"]
            if r["onetsoc_code"] == "13-2011.00" and r["task_id"] == "21530"
        )
        prop, s1, s2 = v2.rebuild_s1_s2_from_row(r21530)
        val, cred, st = v2.apply_validation_v2(prop, s1, s2, "V2")
        self.assertEqual((val, cred), ("uncertain", 0.0))
        self.assertIn("no_mandatory_action_supported", st)

        # 0113.00 19-4021.00/3740 -> 0.0
        r3740 = next(
            r for r in self.data["0113_00"]
            if r["onetsoc_code"] == "19-4021.00" and r["task_id"] == "3740"
        )
        prop, s1, s2 = v2.rebuild_s1_s2_from_row(r3740)
        val, cred, st = v2.apply_validation_v2(prop, s1, s2, "V2")
        self.assertEqual((val, cred), ("uncertain", 0.0))
        self.assertIn("knowledge_verb_plo_action", st)

        # 0956.50 51-4122.00 tasks 10274, 10270, 10284 capped at 0.5
        for tid in ("10274", "10270", "10284"):
            row = next(
                r for r in self.data["0956_50"]
                if r["onetsoc_code"] == "51-4122.00" and r["task_id"] == tid
            )
            prop, s1, s2 = v2.rebuild_s1_s2_from_row(row)
            val, cred, st = v2.apply_validation_v2(prop, s1, s2, "V2")
            self.assertEqual((val, cred), ("partial", 0.5), tid)
            self.assertIn("direct_capped_to_partial:missing_mandatory", st, tid)

        # V2 rule hit counts under V1V2
        expected_hits = {
            "0956_50": {"no_mandatory_action_supported": 7, "direct_missing_mandatory": 3},
            "0708_10": {"no_mandatory_action_supported": 15},
            "0113_00": {"knowledge_verb_plo_action": 1},
        }
        for slug, exp in expected_hits.items():
            cnt = Counter()
            for r in self.data[slug]:
                prop, s1, s2 = v2.rebuild_s1_s2_from_row(r)
                res = v2.apply_validation_v2_detailed(prop, s1, s2, "V1V2")
                for rn in res["rules_fired"]:
                    if rn != "v1_subcomponent_transfer_restored":
                        cnt[rn] += 1
            self.assertEqual(dict(cnt), exp, slug)

    def test_05_importance_weighted_coverages_and_48_changed_rows(self):
        v1v2_expected = {
            ("0956_50", "51-4122.00"): 38.2,
            ("0956_50", "51-4121.00"): 31.6,
            ("0956_50", "51-2041.00"): 26.8,
            ("0956_50", "47-2211.00"): 23.1,
            ("0956_50", "51-4061.00"): 19.4,
            ("0956_50", "47-2011.00"): 18.8,
            ("0956_50", "51-4111.00"): 10.1,
            ("0956_50", "47-2152.00"): 2.2,
            ("0708_10", "15-1299.05"): 20.1,
            ("0708_10", "15-1231.00"): 31.6,
            ("0708_10", "13-2011.00"): 0.0,
            ("0113_00", "19-4021.00"): 4.2,
        }
        for (slug, soc), exp in v1v2_expected.items():
            self.assertEqual(weighted_pct(self.data[slug], soc, "V1V2"), exp, (slug, soc))

        v1_expected = {
            ("0956_50", "47-2211.00"): 23.1,
            ("0956_50", "47-2011.00"): 25.4,
            ("0956_50", "51-4061.00"): 23.2,
            ("0708_10", "15-1232.00"): 20.9,
            ("0113_00", "19-4021.00"): 11.9,
        }
        for (slug, soc), exp in v1_expected.items():
            self.assertEqual(weighted_pct(self.data[slug], soc, "V1"), exp, (slug, soc))

        diff_count = 0
        for slug, rows in self.data.items():
            for r in rows:
                prop, s1, s2 = v2.rebuild_s1_s2_from_row(r)
                saved = float(r["credit"])
                creds = {
                    v2.apply_validation_v2(prop, s1, s2, var)[1]
                    for var in ("V1", "V2", "V1V2")
                }
                if any(c != saved for c in creds):
                    diff_count += 1
        self.assertEqual(diff_count, 48)

    def test_06_unknown_requirement_kind_logged_and_non_mandatory(self):
        s1 = {
            "evidence_specificity": "explicit_action",
            "essential_requirements": [
                {"id": "R1", "text": "Act", "kind": "mandatory_action"},
                {"id": "R2", "text": "Extra", "kind": "custom_weird_kind"},
            ],
            "plo_action": "Perform task",
            "plo_object": "metal plate",
        }
        s2 = {
            "principal_action_alignment": "exact",
            "object_alignment": "exact",
            "context_alignment": "compatible",
            "cross_domain_transfer": "no",
            "essential_requirements_supported": ["R1"],
            "essential_requirements_missing": ["R2"],
        }
        val, cred, status = v2.apply_validation_v2("direct", s1, s2, "V1V2")
        self.assertEqual((val, cred), ("direct", 1.0))
        self.assertIn("kind_unknown:custom_weird_kind", status)


if __name__ == "__main__":
    unittest.main(verbosity=2)
