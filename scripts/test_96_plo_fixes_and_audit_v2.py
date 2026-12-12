#!/usr/bin/env python3
"""Tests for PLO extraction fix rules (1-12), byte-for-byte parser reproducibility, and audit v2."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT.parent


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def by_pk(rows: list[dict], pk: str) -> list[str]:
    return [r["text"] for r in rows if r["program_key"] == pk]


class TestPloFixesAndAuditV2(unittest.TestCase):
    def test_rule1_sequoias_cut(self):
        pre = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/sequoias/outcomes.pre_fix_20261211.csv"), "sequoias:06740:AA")
        post = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/sequoias/outcomes.csv"), "sequoias:06740:AA")
        self.assertTrue(any("Transfer & Career Opportunities" in t for t in pre))
        self.assertFalse(any("Transfer & Career Opportunities" in t for t in post))
        self.assertTrue(any(t.startswith("Create a professional portfolio of individual artworks") and t.endswith("media.") for t in post))

    def test_rule2_coalinga_cut(self):
        pre = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/coalinga/outcomes.pre_fix_20261211.csv"), "coalinga:01629:AS")
        post = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/coalinga/outcomes.csv"), "coalinga:01629:AS")
        self.assertTrue(any("Students must fulfill the following requirements" in t for t in pre))
        self.assertFalse(any("Students must fulfill the following requirements" in t for t in post))
        self.assertIn("Students will apply business mathematics in order to analyze data and solve business problems.", post)

    def test_rule3_merced_remove_and_cut(self):
        pre = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/merced/outcomes.pre_fix_20261211.csv"), "merced:32211:AA-T")
        post = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/merced/outcomes.csv"), "merced:32211:AA-T")
        self.assertIn("60 semester CSU-transferable units.", pre)
        self.assertNotIn("60 semester CSU-transferable units.", post)
        self.assertFalse(any("For an Associate in Arts" in t for t in post))

    def test_rule4_porterville_cut_split_hyphen(self):
        pre = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/porterville/outcomes.pre_fix_20261211.csv"), "porterville:44926:CERT_8_LT16")
        post = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/porterville/outcomes.csv"), "porterville:44926:CERT_8_LT16")
        self.assertEqual(len(pre), 1)
        self.assertGreater(len(post), 1)
        self.assertFalse(any("de- gree" in t for t in post))
        self.assertFalse(any("ENROLLMENT ELIGIBILITY" in t for t in post))

    def test_rule5_cerro_coso_ligature_rejoin(self):
        pre = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/cerro_coso/outcomes.pre_fix_20261211.csv"), "cerro_coso:30766:AS-T")
        post = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/cerro_coso/outcomes.csv"), "cerro_coso:30766:AS-T")
        self.assertTrue(any("signifi cance" in t for t in pre))
        self.assertFalse(any("signifi cance" in t for t in post))
        self.assertTrue(any("significance" in t for t in post))

    def test_rule6_hyphen_rejoin(self):
        pre = by_pk(load_csv(WORKSPACE / "PerkinsVDashboard/out/fresno_city/outcomes.pre_fix_20261211.csv"), "fresno_city|8511")
        post = by_pk(load_csv(WORKSPACE / "PerkinsVDashboard/out/fresno_city/outcomes.csv"), "fresno_city|8511")
        self.assertTrue(any("industry- standard" in t for t in pre))
        self.assertFalse(any("industry- standard" in t for t in post))
        self.assertTrue(any("industrystandard" in t for t in post))

    def test_rule7_bakersfield_assessment_and_mojibake(self):
        pre_a = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/bakersfield/outcomes.pre_fix_20261211.csv"), "bakersfield|architecture-architectural-drafting-associate-of-science-summer-2019")
        post_a = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/bakersfield/outcomes.csv"), "bakersfield|architecture-architectural-drafting-associate-of-science-summer-2019")
        self.assertTrue(any("Assessment:" in t for t in pre_a))
        self.assertFalse(any("Assessment:" in t for t in post_a))

        pre_m = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/bakersfield/outcomes.pre_fix_20261211.csv"), "bakersfield|dietetic-services-supervisor-program-certificate-of-achievement-spring-2025")
        post_m = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/bakersfield/outcomes.csv"), "bakersfield|dietetic-services-supervisor-program-certificate-of-achievement-spring-2025")
        self.assertTrue(any("\x82" in t for t in pre_m))
        self.assertFalse(any("\x82" in t for t in post_m))
        self.assertTrue(any("; Employee staffing schedules" in t for t in post_m))

    def test_rule8_duplicates_removed(self):
        pre = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/modesto/outcomes.pre_fix_20261211.csv"), "modesto|logistics-and-supply-chain-management-mjc-fall-2025")
        post = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/modesto/outcomes.csv"), "modesto|logistics-and-supply-chain-management-mjc-fall-2025")
        self.assertEqual(len(pre), 12)
        self.assertEqual(len(post), 7)

    def test_rule9_prefix_stripped(self):
        pre = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/lemoore/outcomes.pre_fix_20261211.csv"), "lemoore|business-management-as-fall-2025")
        post = by_pk(load_csv(WORKSPACE / "eLumenCatalogBuild/out/lemoore/outcomes.csv"), "lemoore|business-management-as-fall-2025")
        self.assertTrue(any(t.startswith("PSLO 3:") for t in pre))
        self.assertFalse(any(re.match(r"^(?:PSLO|PLO|SLO)\s*\d+", t) for t in post))

    def test_rule10_t1_reextraction_and_req_removal(self):
        post_cl = by_pk(load_csv(WORKSPACE / "PerkinsVDashboard/out/clovis/outcomes.csv"), "clovis|C.6931.CA")
        self.assertIn("Work as an entry-level IT Support Technician or Help Desk", post_cl)
        post_3664 = by_pk(load_csv(WORKSPACE / "PerkinsVDashboard/out/clovis/outcomes.csv"), "clovis|C.3664.AS-T")
        self.assertFalse(any("To obtain this transfer degree" in t for t in post_3664))
        post_sjd = by_pk(load_csv(WORKSPACE / "PdfCatalogBuild/out/san_joaquin_delta/outcomes.csv"), "san_joaquin_delta:40070:CERT_16_LT30")
        self.assertTrue(any(t.startswith("Demonstrate the ability to successfully pass the") and len(t) > len("Demonstrate the ability to successfully pass the") for t in post_sjd))

    def test_rule11_fresno_4332_physics_removed(self):
        pre = by_pk(load_csv(WORKSPACE / "PerkinsVDashboard/out/fresno_city/outcomes.pre_fix_20261211.csv"), "fresno_city|4332")
        post = by_pk(load_csv(WORKSPACE / "PerkinsVDashboard/out/fresno_city/outcomes.csv"), "fresno_city|4332")
        self.assertTrue(any("Given a physical system, identify the core" in t for t in pre))
        self.assertFalse(any("Given a physical system" in t for t in post))
        self.assertFalse(any("In the laboratory setting" in t for t in post))
        self.assertEqual(len(post), 2)

    def test_rule12_taft_split(self):
        pre = by_pk(load_csv(WORKSPACE / "TaftCatalogBuild/out/taft/outcomes.pre_fix_20261211.csv"), "taft:43601:BS")
        post = by_pk(load_csv(WORKSPACE / "TaftCatalogBuild/out/taft/outcomes.csv"), "taft:43601:BS")
        self.assertEqual(len(pre), 2)
        self.assertEqual(len(post), 5)

    def test_audit_v2_outputs_and_ma_known_case(self):
        man_path = ROOT / "outputs/plo_quality_audit_v2/manifest.json"
        self.assertTrue(man_path.is_file())
        man = json.loads(man_path.read_text(encoding="utf-8"))
        self.assertFalse(man["dry_run"])
        self.assertGreaterEqual(man["pre_fix_summary"]["fc4332_ma_hits"], 1)
        ma_pre = load_csv(ROOT / "outputs/plo_quality_audit_v2/pre_fix/ma_misattribution.csv")
        fc_ma = [r for r in ma_pre if r["program_key"] == "fresno_city|4332"]
        self.assertTrue(any("Given a physical system" in r["text"] for r in fc_ma))
        post_by_reason = {r["reason_code"]: int(r["overall_count"]) for r in load_csv(ROOT / "outputs/plo_quality_audit_v2/post_fix/plo_quality_by_reason.csv")}
        self.assertEqual(post_by_reason["T1"], 0)
        self.assertEqual(post_by_reason["D1"], 0)

    def test_byte_reproducibility_all_modified_builds(self):
        if os.environ.get("SKIP_FULL_REBUILD_TEST") == "1":
            self.skipTest("SKIP_FULL_REBUILD_TEST=1")
        targets = [
            (WORKSPACE / "TaftCatalogBuild", "parsers/smartcatalog/taft.py", WORKSPACE / "TaftCatalogBuild/out/taft/outcomes.csv"),
            (WORKSPACE / "eLumenCatalogBuild", "parsers/elumen/bakersfield.py", WORKSPACE / "eLumenCatalogBuild/out/bakersfield/outcomes.csv"),
            (WORKSPACE / "eLumenCatalogBuild", "parsers/elumen/lemoore.py", WORKSPACE / "eLumenCatalogBuild/out/lemoore/outcomes.csv"),
            (WORKSPACE / "eLumenCatalogBuild", "parsers/elumen/modesto.py", WORKSPACE / "eLumenCatalogBuild/out/modesto/outcomes.csv"),
            (WORKSPACE / "eLumenCatalogBuild", "parsers/elumen/columbia.py", WORKSPACE / "eLumenCatalogBuild/out/columbia/outcomes.csv"),
            (WORKSPACE / "PdfCatalogBuild", "parsers/pdf/cerro_coso.py", WORKSPACE / "PdfCatalogBuild/out/cerro_coso/outcomes.csv"),
            (WORKSPACE / "PdfCatalogBuild", "parsers/pdf/coalinga.py", WORKSPACE / "PdfCatalogBuild/out/coalinga/outcomes.csv"),
            (WORKSPACE / "PdfCatalogBuild", "parsers/pdf/merced.py", WORKSPACE / "PdfCatalogBuild/out/merced/outcomes.csv"),
            (WORKSPACE / "PdfCatalogBuild", "parsers/pdf/porterville.py", WORKSPACE / "PdfCatalogBuild/out/porterville/outcomes.csv"),
            (WORKSPACE / "PdfCatalogBuild", "parsers/pdf/san_joaquin_delta.py", WORKSPACE / "PdfCatalogBuild/out/san_joaquin_delta/outcomes.csv"),
            (WORKSPACE / "PdfCatalogBuild", "parsers/pdf/sequoias.py", WORKSPACE / "PdfCatalogBuild/out/sequoias/outcomes.csv"),
            (WORKSPACE / "PerkinsVDashboard", "parsers/curriqunet/clovis.py", WORKSPACE / "PerkinsVDashboard/out/clovis/outcomes.csv"),
            (WORKSPACE / "PerkinsVDashboard", "parsers/curriqunet/fresno_city.py", WORKSPACE / "PerkinsVDashboard/out/fresno_city/outcomes.csv"),
            (WORKSPACE / "PerkinsVDashboard", "parsers/curriqunet/madera.py", WORKSPACE / "PerkinsVDashboard/out/madera/outcomes.csv"),
            (WORKSPACE / "PerkinsVDashboard", "parsers/curriqunet/reedley.py", WORKSPACE / "PerkinsVDashboard/out/reedley/outcomes.csv"),
        ]
        for repo, script_rel, out_csv in targets:
            before_sha = sha256_file(out_csv)
            res = subprocess.run([sys.executable, script_rel], cwd=str(repo), capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"{repo}/{script_rel} failed: {res.stderr}")
            after_sha = sha256_file(out_csv)
            self.assertEqual(before_sha, after_sha, f"Byte mismatch on rebuild of {out_csv}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
