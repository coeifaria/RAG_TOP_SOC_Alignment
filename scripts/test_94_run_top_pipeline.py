#!/usr/bin/env python
"""Tests for scripts/94_run_top_pipeline.py."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("run94", SCRIPTS / "94_run_top_pipeline.py")
run94 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run94)

REAL_LOCK = ROOT / "outputs" / ".run_top.lock"


class TestRunTopPipeline(unittest.TestCase):
    def setUp(self):
        self._real_lock_before = REAL_LOCK.read_bytes() if REAL_LOCK.is_file() else None
        self._tmpdir = Path(tempfile.mkdtemp(prefix="test_run94_lock_"))
        self._old_env = os.environ.get("RUN_TOP_LOCK_PATH")
        self.temp_lock = self._tmpdir / ".run_top.lock"
        os.environ["RUN_TOP_LOCK_PATH"] = str(self.temp_lock)

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("RUN_TOP_LOCK_PATH", None)
        else:
            os.environ["RUN_TOP_LOCK_PATH"] = self._old_env
        shutil.rmtree(self._tmpdir, ignore_errors=True)
        real_after = REAL_LOCK.read_bytes() if REAL_LOCK.is_file() else None
        self.assertEqual(real_after, self._real_lock_before, "Tests must never create or modify outputs/.run_top.lock")

    def test_01_already_complete_on_0956_50(self):
        rc = run94.run_pipeline("0956.50", dry_run=True)
        self.assertEqual(rc, 0)
        st = json.loads((ROOT / "outputs" / "run_top_0956_50_v2" / "pipeline_status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["state"], "done")
        self.assertIn(st["status"], ("done", "already_complete"))
        log_txt = (ROOT / "outputs" / "run_top_0956_50_v2" / "pipeline_log.txt").read_text(encoding="utf-8")
        self.assertIn("already_complete: TOP 0956.50", log_txt.splitlines()[-1])

    def test_02_dry_run_new_top_zero_paid_calls_and_writes_estimate(self):
        ledger = ROOT / "cache" / "api_usage.jsonl"
        before_lines = len(ledger.read_text(encoding="utf-8").splitlines()) if ledger.is_file() else 0

        outdir = ROOT / "outputs" / "run_top_0502_00_v2"
        had_dir = outdir.exists()
        rc = run94.run_pipeline("0502.00", dry_run=True, max_cost=1.00)
        self.assertEqual(rc, 0)

        after_lines = len(ledger.read_text(encoding="utf-8").splitlines()) if ledger.is_file() else 0
        self.assertEqual(after_lines, before_lines)

        st = json.loads((outdir / "pipeline_status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["state"], "dry_run_ok")
        self.assertIn("estimate", st)
        self.assertGreater(st["estimate"]["total_est_usd"], 0.0)
        self.assertLessEqual(st["estimate"]["total_est_usd"], 1.00)

        if not had_dir:
            shutil.rmtree(outdir, ignore_errors=True)

    def test_03_bad_schema_dead_pid_and_non_pipeline_pid_locks_cleared(self):
        lock = self.temp_lock
        # 1) bad_schema lock (missing started / invalid json) -> cleared, run proceeds
        lock.write_text('{"top_code":"0956.50","pid":12345}', encoding="utf-8")
        is_live, reason, _ = run94.validate_lock_file(lock)
        self.assertFalse(is_live)
        self.assertEqual(reason, "bad_schema")
        rc_bad = run94.run_pipeline("0956.50", dry_run=True, force_rerun=True)
        self.assertEqual(rc_bad, 0)
        self.assertFalse(lock.exists())

        # 2) dead_pid lock -> cleared, run proceeds
        lock.write_text(json.dumps({
            "top_code": "0956.50",
            "pid": 99999999,
            "started": "2020-01-01T00:00:00Z",
        }), encoding="utf-8")
        is_live, reason, _ = run94.validate_lock_file(lock)
        self.assertFalse(is_live)
        self.assertEqual(reason, "dead_pid")
        rc_dead = run94.run_pipeline("0956.50", dry_run=True, force_rerun=True)
        self.assertEqual(rc_dead, 0)
        self.assertFalse(lock.exists())

        # 3) live PID whose command line does NOT contain 94_run_top_pipeline.py -> cleared, run proceeds
        proc_non_pipe = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"])
        try:
            lock.write_text(json.dumps({
                "top_code": "0956.50",
                "pid": proc_non_pipe.pid,
                "started": run94.utc_now(),
            }), encoding="utf-8")
            is_live, reason, _ = run94.validate_lock_file(lock)
            self.assertFalse(is_live)
            self.assertEqual(reason, "pid_not_pipeline")
            rc_non = run94.run_pipeline("0956.50", dry_run=True, force_rerun=True)
            self.assertEqual(rc_non, 0)
            self.assertFalse(lock.exists())
        finally:
            proc_non_pipe.terminate()
            proc_non_pipe.wait(timeout=5)

    def test_04_live_pipeline_pid_blocks_with_exit_4_and_writes_full_lock_schema(self):
        lock = self.temp_lock
        # Spawn a live process whose command line contains 94_run_top_pipeline.py
        proc_pipe = subprocess.Popen([sys.executable, "-c", "# 94_run_top_pipeline.py\nimport time; time.sleep(15)"])
        try:
            started_ts = run94.utc_now()
            lock.write_text(json.dumps({
                "top_code": "0502.00",
                "pid": proc_pipe.pid,
                "started": started_ts,
                "host": "testhost",
            }), encoding="utf-8")
            is_live, reason, _ = run94.validate_lock_file(lock)
            self.assertTrue(is_live)
            self.assertEqual(reason, "live")

            # Use 0502.00 temp dir or 0956.50 with force_rerun=True -> must exit 4
            rc = run94.run_pipeline("0956.50", dry_run=True, force_rerun=True)
            self.assertEqual(rc, 4)
        finally:
            proc_pipe.terminate()
            proc_pipe.wait(timeout=5)
            lock.unlink(missing_ok=True)

        # Also verify acquire_lock writes top_code, pid, started, and host
        acquired, payload = run94.acquire_lock("0956.50")
        try:
            self.assertTrue(acquired)
            for k in ("top_code", "pid", "started", "host"):
                self.assertIn(k, payload)
                self.assertTrue(payload[k])
        finally:
            run94.release_lock()
        self.assertFalse(lock.exists())

    def test_05_zero_plos_exits_2(self):
        outdir = ROOT / "outputs" / "run_top_0614_20_v2"
        had_dir = outdir.exists()
        try:
            rc = run94.run_pipeline("0614.20", dry_run=True)
            self.assertEqual(rc, 2)
            st = json.loads((outdir / "pipeline_status.json").read_text(encoding="utf-8"))
            self.assertEqual(st["status"], "no_plos")
        finally:
            if not had_dir:
                shutil.rmtree(outdir, ignore_errors=True)

    def test_06_real_lock_file_guard(self):
        self.assertFalse(REAL_LOCK.exists(), f"Real lock file must remain absent: {REAL_LOCK}")

    def test_07_crosswalk_panel_no_onet_tasks_and_estimator(self):
        m88 = run94.get_m88()
        # 1) 1305.00 crosswalk now maps 25-9045 -> 25-9042, 25-9043, 25-9049 (with 25-9042.00 & 25-9043.00 eligible),
        # while only 21-1099 remains no_onet_tasks
        cw_socs, _ = m88.load_crosswalk_soc6("1305.00")
        rk = m88.rd_csv(ROOT / "outputs" / "run_top_1305_00_v2" / "candidate_soc_rankings.csv")
        for r in rk:
            r["rank_task_best_im"] = int(r["rank_task_best_im"])
            r["rank_rrf"] = int(r["rank_rrf"])
            r["rank_mean_plo_max"] = int(r["rank_mean_plo_max"])
            r["task_best_im"] = float(r["task_best_im"])
            r["task_best_im_nohub"] = float(r["task_best_im_nohub"])
            r["rrf_score"] = float(r["rrf_score"])
        sel, no_tasks = m88.map_crosswalk_to_onet_panel(cw_socs, rk, max_per_soc6=6)
        self.assertEqual({x["soc6"] for x in no_tasks}, {"21-1099"})
        self.assertIn("25-9042.00", sel)
        self.assertIn("25-9043.00", sel)
        self.assertTrue(all(x["coverage"] == "no_onet_tasks" for x in no_tasks))
        # Cap at 6 per soc6 on synthetic rankings with 8 detailed codes
        synth_map = {"99-9999": [f"99-9999.0{i}" for i in range(8)]}
        synth_rk = [
            {"onetsoc_code": f"99-9999.0{i}", "soc6": "99-9999", "rank_task_best_im": 100 - i}
            for i in range(8)
        ]
        sel_cap, no_cap = m88.map_crosswalk_to_onet_panel(["99-9999"], synth_rk, max_per_soc6=6, soc2onet_map=synth_map)
        self.assertEqual(len(sel_cap), 0)
        self.assertEqual(no_cap, [])
        # Synthetic non-placeholder soc6 with 8 detailed codes is capped at 6
        synth_map2 = {"88-8888": [f"88-8888.0{i}" for i in range(8)]}
        synth_rk2 = [
            {"onetsoc_code": f"88-8888.0{i}", "soc6": "88-8888", "rank_task_best_im": 100 - i}
            for i in range(8)
        ]
        sel_cap2, no_cap2 = m88.map_crosswalk_to_onet_panel(["88-8888", "55-9999", "99-9999"], synth_rk2, max_per_soc6=6, soc2onet_map=synth_map2)
        self.assertEqual(len(sel_cap2), 6)
        self.assertEqual(no_cap2, [])

        # 2) Estimator test excluding 0835.20 ledger rows: within +-30% of $0.157704
        import openrouter_client as orc
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        budget = orc.Budget(str(run94.LEDGER_PATH), cfg["budget"]["max_run_cost_usd"])
        td_0835 = m88.extract_top_programs_and_plos("0835.20")
        est = run94.estimate_top_cost(
            td_0835, "0835_20", ROOT / "outputs" / "run_top_0835_20_v2", m88, budget, exclude_slugs={"0835_20"}
        )
        self.assertIn("estimator_inputs", est)
        self.assertNotIn("0835_20", est["estimator_inputs"]["completed_slugs"])
        self.assertAlmostEqual(est["total_est_usd"], 0.157704, delta=0.157704 * 0.30)

        # 3) Failed SOC salt increment on --force-rerun + done_with_failures behavior
        tmp_out = self._tmpdir / "retry_test"
        tmp_out.mkdir(parents=True, exist_ok=True)
        (tmp_out / "validation_failures.json").write_text(json.dumps([{"soc": "29-1229.06", "errors": ["err"]}]), encoding="utf-8")
        salts1 = m88.build_retry_salts(tmp_out)
        self.assertEqual(salts1, {"29-1229.06": "|retry1"})
        (tmp_out / "pipeline_status.json").write_text(json.dumps({
            "failed_socs": [{"soc": "29-1229.06", "errors": ["err"]}],
            "retry_counts_by_soc": {"29-1229.06": 1},
        }), encoding="utf-8")
        salts2 = m88.build_retry_salts(tmp_out)
        self.assertEqual(salts2, {"29-1229.06": "|retry2"})
        # Successful SOCs get no salt suffix (cache hit)
        self.assertNotIn("29-9091.00", salts2)

        # 4) Verify 0835.20 after retry1 succeeded for 29-1229.06
        st_0835 = json.loads((ROOT / "outputs" / "run_top_0835_20_v2" / "pipeline_status.json").read_text(encoding="utf-8"))
        self.assertEqual(st_0835["state"], "done")
        self.assertEqual(st_0835["retry_counts_by_soc"].get("29-1229.06"), 1)
        self.assertEqual(st_0835.get("failed_socs"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
