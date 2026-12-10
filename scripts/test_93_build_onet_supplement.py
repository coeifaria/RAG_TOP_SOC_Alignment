#!/usr/bin/env python
"""Tests for scripts/93_build_onet_supplement.py."""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ONET31_SQLITE = ROOT / "cache" / "onet31.sqlite"
SUPP_SQLITE = ROOT / "cache" / "onet31_supplement.sqlite"

EXPECTED_ONET31_SHA256 = "6e50f03df0f23a5d48afd651a71bab224e180db508c75f53ea6c61fa2408a38b"

spec = importlib.util.spec_from_file_location("supp93", SCRIPTS / "93_build_onet_supplement.py")
supp93 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(supp93)


def sha256_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestBuildOnetSupplement(unittest.TestCase):
    def test_01_build_and_validate_job_zones_and_onet31_unchanged(self):
        before_sha = sha256_bytes(ONET31_SQLITE)
        self.assertEqual(before_sha, EXPECTED_ONET31_SHA256)

        stamp = supp93.build_supplement_db()
        self.assertEqual(stamp["tables"]["job_zones"], 923)
        self.assertEqual(stamp["tables"]["job_zone_reference"], 4)

        after_sha = sha256_bytes(ONET31_SQLITE)
        self.assertEqual(after_sha, before_sha)

        conn = sqlite3.connect(str(SUPP_SQLITE))
        rows = conn.execute("SELECT onetsoc_code, job_zone FROM job_zones").fetchall()
        self.assertEqual(len(rows), 923)
        jz_by_soc = {}
        for soc, jz in rows:
            self.assertNotIn(soc, jz_by_soc, f"duplicate onetsoc_code {soc}")
            self.assertIsInstance(jz, int)
            self.assertIn(jz, (1, 2, 3, 4, 5))
            jz_by_soc[soc] = jz

        cols = [r[1] for r in conn.execute("PRAGMA table_info(job_zones)")]
        self.assertEqual(cols, ["onetsoc_code", "job_zone", "date_updated", "domain_source"])
        conn.close()

        for slug in ("0956_50", "0708_10", "0113_00"):
            p = ROOT / "outputs" / f"run_top_{slug}_v2" / "suggested_socs.csv"
            with p.open(encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    soc = r["onetsoc_code"]
                    self.assertIn(soc, jz_by_soc, f"{soc} missing from job_zones")
                    self.assertIn(jz_by_soc[soc], (1, 2, 3, 4, 5))


if __name__ == "__main__":
    unittest.main(verbosity=2)
