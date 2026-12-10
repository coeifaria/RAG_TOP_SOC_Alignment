#!/usr/bin/env python
"""Tests for scripts/94_run_top_pipeline.py."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("run94", SCRIPTS / "94_run_top_pipeline.py")
run94 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run94)


class TestRunTopPipeline(unittest.TestCase):
    def test_01_already_complete_on_0956_50(self):
        rc = run94.run_pipeline("0956.50", dry_run=True)
        self.assertEqual(rc, 0)
        st = json.loads((ROOT / "outputs" / "run_top_0956_50_v2" / "pipeline_status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["state"], "done")
        self.assertEqual(st["status"], "already_complete")

    def test_02_dry_run_new_top_zero_paid_calls_and_writes_estimate(self):
        ledger = ROOT / "cache" / "api_usage.jsonl"
        before_lines = len(ledger.read_text(encoding="utf-8").splitlines()) if ledger.is_file() else 0

        # Use 0502.00 (Accounting - not run yet, 92 unique PLOs) for dry-run check, clean up temp status if needed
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

        # Clean up test directory if we created it
        if not had_dir:
            import shutil
            shutil.rmtree(outdir, ignore_errors=True)

    def test_03_live_lock_blocks_and_stale_lock_clears(self):
        lock = run94.LOCK_PATH
        self.assertFalse(lock.exists())
        try:
            # Spawn a short-lived alive subprocess to hold a live PID
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"])
            try:
                lock.parent.mkdir(parents=True, exist_ok=True)
                lock.write_text(json.dumps({
                    "top_code": "0956.50",
                    "pid": proc.pid,
                    "started_at": run94.utc_now(),
                }), encoding="utf-8")
                # Force rerun bypasses already_complete check and must hit live lock -> exit 4
                rc = run94.run_pipeline("0956.50", dry_run=True, force_rerun=True)
                self.assertEqual(rc, 4)
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                lock.unlink(missing_ok=True)

            # Stale lock with dead PID -> cleared automatically, returns 0 on dry_run
            lock.write_text(json.dumps({
                "top_code": "0956.50",
                "pid": 99999999,
                "started_at": "2020-01-01T00:00:00Z",
            }), encoding="utf-8")
            rc2 = run94.run_pipeline("0956.50", dry_run=True, force_rerun=True)
            self.assertEqual(rc2, 0)
            self.assertFalse(lock.exists())
        finally:
            lock.unlink(missing_ok=True)

    def test_04_zero_plos_exits_2(self):
        # 0614.20 has 1 Active COCI program, 0 programs with PLOs
        outdir = ROOT / "outputs" / "run_top_0614_20_v2"
        had_dir = outdir.exists()
        try:
            rc = run94.run_pipeline("0614.20", dry_run=True)
            self.assertEqual(rc, 2)
            st = json.loads((outdir / "pipeline_status.json").read_text(encoding="utf-8"))
            self.assertEqual(st["status"], "no_plos")
        finally:
            if not had_dir:
                import shutil
                shutil.rmtree(outdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
