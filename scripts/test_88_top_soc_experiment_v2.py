#!/usr/bin/env python
"""Tests for scripts/88_top_soc_experiment_v2.py (Items 3, 4, 5)."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import openrouter_client as orc  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "m88", SCRIPTS / "88_top_soc_experiment_v2.py"
)
m88 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m88)


class TestTopSocExperimentV2(unittest.TestCase):
    def test_01_budget_has_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = orc.Budget(str(Path(tmp) / "usage.jsonl"), 1.0)
            self.assertTrue(hasattr(b, "_lock"))

    def test_02_no_top_leak_in_judge_prompt_or_raw_queries(self):
        td = m88.extract_top_programs_and_plos("0956.50")
        pid, plos = m88.build_plos_for_aoc_blind(td)
        tasks = [
            {"task_id": "10270", "task_text": "Operate manual or semi-automatic welding equipment.", "importance": 4.5},
        ]
        msgs = m88.build_blind_messages(pid, "51-4121.00", "Welders, Cutters, Solderers, and Brazers", "Desc", tasks, plos)
        m88.assert_no_top_leak_in_messages(msgs, "0956.50", td["top_title"])
        full = "\n".join(m["content"] for m in msgs)
        self.assertNotIn("<EH|PCA>", full)
        self.assertIn(f'"program_id": "{pid}"', full)
        self.assertIn("major withheld", full)

        raw_q = m88.build_queries(td, "raw")
        self.assertEqual(len(raw_q), len(td["unique_plos"]))
        self.assertTrue(all(q["query_type"] == "objective" for q in raw_q))
        self.assertFalse(any("Program:" in q["text"] for q in raw_q))

    def test_03_control_replacement_for_0708_10(self):
        lma = m88.load_lma_benchmark("0708.10")
        fake_rankings = []
        for i in range(1, 911):
            code = f"99-{i:04d}.00"
            if i == 100:
                code = "13-2011.00"
            elif i == 200:
                code = "15-1252.00"
            fake_rankings.append({
                "onetsoc_code": code,
                "soc6": code[:7],
                "n_core_tasks": 15,
                "rank_mean_plo_max": i,
                "rank_task_best_im": i,
            })
        controls, log = m88.resolve_controls(fake_rankings, lma)
        self.assertEqual(controls[0], "13-2011.00")
        self.assertNotEqual(controls[1], "15-1252.00")
        self.assertEqual(log[1]["status"], "replaced")
        self.assertGreater(
            next(r["rank_task_best_im"] for r in fake_rankings if r["onetsoc_code"] == controls[1]),
            600,
        )

    def test_04_hub_penalized_all_hub_fallback_and_rrf(self):
        tasks = [
            {"item_id": "t1", "soc": "11-1111.00", "text": "A", "importance": 4.0},
            {"item_id": "t2", "soc": "11-1111.00", "text": "B", "importance": 2.0},
            {"item_id": "t3", "soc": "22-2222.00", "text": "C", "importance": 3.0},
        ]
        hub_rows = [
            {"soc": "11-1111.00", "task_id": "t1", "other_soc_count": 6, "hub_task": "Y"},
            {"soc": "11-1111.00", "task_id": "t2", "other_soc_count": 1, "hub_task": "N"},
            {"soc": "22-2222.00", "task_id": "t3", "other_soc_count": 7, "hub_task": "Y"},
        ]
        # 1 query matching t1=0.8, t2=0.5, t3=0.9
        Q = np.array([[1.0, 0.0]], dtype=np.float32)
        D = np.array([[0.8, 0.6], [0.5, 0.866], [0.9, 0.435]], dtype=np.float32)
        queries = [{"query_id": "P1", "query_type": "objective", "objective_number": 1, "text": "Q1", "raw_plo": "Q1"}]
        titles = {"11-1111.00": "Occ1", "22-2222.00": "Occ2"}
        rk, _, _ = m88.compute_retrieval_rankings(Q, D, tasks, queries, hub_rows, titles)
        by_s = {r["onetsoc_code"]: r for r in rk}
        self.assertAlmostEqual(by_s["11-1111.00"]["task_best_im"], (4.0 * 0.8 + 2.0 * 0.5) / 6.0, places=5)
        self.assertAlmostEqual(by_s["11-1111.00"]["task_best_im_nohub"], 0.5, places=5)
        self.assertEqual(by_s["11-1111.00"]["all_hub"], "N")
        self.assertEqual(by_s["22-2222.00"]["all_hub"], "Y")
        self.assertEqual(by_s["22-2222.00"]["task_best_im_nohub"], by_s["22-2222.00"]["task_best_im"])

    def test_05_suggested_socs_and_stable_positives(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            td = {
                "top_code": "0956.50",
                "top_title": "Welding Technology",
                "programs": [{"program_key": "p1", "college": "Reedley"}, {"program_key": "p2", "college": "Merced"}],
                "unique_plos": [
                    {"objective_id": "TOP_0956_50_PLO_001", "text": "Weld pipe", "colleges": "Reedley; Merced", "shared_text_plo": "Y"},
                ],
                "plo_provenance": [
                    {"objective_id": "TOP_0956_50_PLO_001", "program_key": "p1", "college": "Reedley"},
                    {"objective_id": "TOP_0956_50_PLO_001", "program_key": "p2", "college": "Merced"},
                ],
            }
            panel = [
                {"onetsoc_code": "51-9999.00", "title": "Non-LMA Suggestion", "is_negative_control": "N",
                 "selection_source": "retrieval_task_best_im", "rank_task_best_im": 1, "rank_rrf": 2, "rank_mean_plo_max": 3},
                {"onetsoc_code": "51-8888.00", "title": "Failed SOC", "is_negative_control": "N",
                 "selection_source": "retrieval_rrf", "rank_task_best_im": 4, "rank_rrf": 1, "rank_mean_plo_max": 5},
                {"onetsoc_code": "13-2011.00", "title": "Accountants", "is_negative_control": "Y",
                 "selection_source": "control", "rank_task_best_im": 800, "rank_rrf": 800, "rank_mean_plo_max": 800},
            ]
            soc_rankings = [
                {**p, "soc6": p["onetsoc_code"][:7], "task_best_im": 0.5, "task_best_im_nohub": 0.5, "rrf_score": 0.1, "n_core_tasks": 1}
                for p in panel
            ] + [
                {"onetsoc_code": "51-7777.00", "soc6": "51-7777", "title": "Unjudged Top25",
                 "rank_task_best_im": 2, "rank_rrf": 3, "rank_mean_plo_max": 4,
                 "task_best_im": 0.49, "task_best_im_nohub": 0.49, "rrf_score": 0.09, "n_core_tasks": 5},
            ]
            judgments = [
                {
                    "onetsoc_code": "51-9999.00", "task_id": "101", "task_importance": "4.0",
                    "task_text": "Weld joints", "validated_classification": "direct", "credit": "1.0",
                    "supporting_plo_ids": "TOP_0956_50_PLO_001", "evidence_quote": "Weld pipe",
                    "explanation": "Direct match",
                },
                {
                    "onetsoc_code": "13-2011.00", "task_id": "201", "task_importance": "4.0",
                    "task_text": "Audit books", "validated_classification": "supporting_knowledge", "credit": "0.0",
                    "supporting_plo_ids": "", "evidence_quote": "", "explanation": "No",
                },
            ]
            hub_rows = [
                {"soc": "51-9999.00", "task_id": "101", "other_soc_count": 0, "hub_task": "N"},
                {"soc": "13-2011.00", "task_id": "201", "other_soc_count": 0, "hub_task": "N"},
            ]
            res = m88.build_coverage_and_suggestions(
                td, soc_rankings, panel, judgments, hub_rows, {"cvml_2026": [], "statewide": []},
                out, reliability_by_soc={"51-9999.00": {"stable_positives": 1}},
            )
            self.assertEqual(len(res["not_evaluable"]), 1)
            self.assertEqual(res["not_evaluable"][0]["coverage"], "not_evaluable")
            sug = m88.rd_csv(out / "suggested_socs.csv")
            self.assertEqual(len(sug), 1)
            self.assertEqual(sug[0]["onetsoc_code"], "51-9999.00")
            self.assertEqual(sug[0]["stable_positives"], "1")
            self.assertEqual(sug[0]["source_run"], "v2_title_blind")
            self.assertEqual(sug[0]["rank_suppressed"], "Y")
            ret_u = m88.rd_csv(out / "suggested_socs_retrieval_only.csv")
            self.assertEqual(len(ret_u), 1)
            self.assertEqual(ret_u[0]["status"], "unjudged")
            self.assertEqual(ret_u[0]["source_run"], "v2_title_blind")


if __name__ == "__main__":
    unittest.main(verbosity=2)
