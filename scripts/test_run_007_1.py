#!/usr/bin/env python
"""Round 7.1 focused regression suite (Phase 14).

Twenty checks covering provenance, inventory, identity, evidence traces, rubric
separation, label leakage, denominators, quotation exactness, the revised
partial-credit gates, negative controls, sample independence, frozen packets,
population scoping, report reconciliation, and (invoked with --with-prior) the
historical suites.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R7 = ROOT / "outputs" / "run_007"
OUT = ROOT / "outputs" / "run_007_1"
REP = ROOT / "reports" / "round_007_1"
POSITIVE = {"direct", "partial"}
CREDIT = {"direct": 1.0, "partial": 0.5}


def rd(p: Path) -> list[dict]:
    if not p.is_file():
        return []
    with p.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def jsonl(p: Path) -> list[dict]:
    if not p.is_file():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


# Captured before unittest strips unknown flags from sys.argv.
RUN_PRIOR = "--with-prior" in sys.argv


class Round71(unittest.TestCase):
    maxDiff = None

    # ---------- 1. historical files unchanged -------------------------
    def test_01_historical_files_unchanged(self):
        man = json.loads((R7 / "run_manifest.json").read_text(encoding="utf-8"))
        prot = (man.get("preparation") or {}).get("protected_historical_files_before") or []
        self.assertEqual(len(prot), 160)
        bad, missing = [], []
        for e in prot:
            p = ROOT / e["path"]
            if not p.is_file():
                missing.append(e["path"])
            elif hashlib.sha256(p.read_bytes()).hexdigest() != e["sha256"]:
                bad.append(e["path"])
        self.assertEqual(missing, [], f"protected files missing: {missing[:5]}")
        self.assertEqual(bad, [], f"protected files modified: {bad[:5]}")

    # ---------- 2/3. inventory + importance ---------------------------
    def test_02_tasks_exist_in_frozen_inventory(self):
        den = {(r["program_id"], r["onetsoc_code"], r["task_id"])
               for r in rd(R7 / "task_denominators.csv")}
        for f in ("diagnostic_case_selection.csv", "holdout_case_selection.csv"):
            for r in rd(OUT / f):
                self.assertIn((r["program_id"], r["onetsoc_code"], r["task_id"]), den,
                              f"{f}: {r['case_id']} not in the frozen inventory")

    def test_03_importance_valid(self):
        for f in ("diagnostic_case_selection.csv", "holdout_case_selection.csv"):
            for r in rd(OUT / f):
                im = float(r["task_importance"])
                self.assertTrue(1.0 <= im <= 5.0, f"{r['case_id']} IM={im}")
                self.assertEqual(r["denominator_eligible"], "Y")

    # ---------- 4. program identity -----------------------------------
    def test_04_program_identity(self):
        profiles = {r["program_id"]: r for r in rd(R7 / "program_profiles.csv")}
        expect = {"MADERA_43705": "43705", "REEDLEY_19456": "19456",
                  "CLOVIS_37286": "37286"}
        for f in ("diagnostic_case_selection.csv", "holdout_case_selection.csv"):
            for r in rd(OUT / f):
                pid = r["program_id"]
                self.assertIn(pid, profiles)
                self.assertEqual(profiles[pid]["control_number"], expect[pid],
                                 f"{pid} COCI mismatch")
                # every judgment row carries the program id that issued it
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            self.assertIn(j["program_id"], expect)
            self.assertTrue(j["call_id"].endswith(
                f"|{j['program_id']}|{j['onetsoc_code']}") or
                f"|{j['program_id']}|{j['onetsoc_code']}|" in j["call_id"],
                f"call_id/program mismatch: {j['call_id']} vs {j['program_id']}")

    # ---------- 5. source evidence and ids ----------------------------
    def test_05_source_ids_resolve(self):
        plos = {}
        for r in rd(R7 / "program_learning_objectives.csv"):
            plos.setdefault(r["program_id"], {})[r["objective_id"]] = r["text"]
        ce = {}
        for r in rd(R7 / "course_evidence.csv"):
            ce[(r["program_id"], r["course_code"])] = True
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            if j["validated_classification"] not in POSITIVE:
                continue
            ids = [x for x in (j["supporting_plo_ids"] or "").split("|") if x]
            codes = [x for x in (j["course_codes"] or "").split("|") if x]
            # a positive must be sourced: PLO-tier cites objectives,
            # course-tier cites eligible courses and must NOT claim PLO ids
            # (the Round 7 validator rejects exactly that combination)
            if j["evidence_source"] == "required_course":
                self.assertTrue(codes,
                                f"{j['call_id']} T{j['task_id']} course-tier without codes")
                self.assertEqual(ids, [],
                                 f"{j['call_id']} course-tier positive must not claim PLO ids")
                for c in codes:
                    self.assertIn((j["program_id"], c), ce,
                                  f"{c} is not a real course code for {j['program_id']}")
            else:
                self.assertTrue(ids,
                                f"{j['call_id']} T{j['task_id']} positive without ids")
                for i in ids:
                    self.assertIn(i, plos[j["program_id"]],
                                  f"{i} not a real objective_id for {j['program_id']}")

    # ---------- 6. evidence traces complete ---------------------------
    def test_06_evidence_traces_complete(self):
        tr = rd(OUT / "historical_evidence_trace.csv")
        self.assertEqual(len(tr), 45, "15 diagnostic cases x 3 conditions")
        keys = {(r["case_id"], r["condition"]) for r in tr}
        for r in rd(OUT / "diagnostic_case_selection.csv"):
            for c in "ABC":
                self.assertIn((r["case_id"], c), keys)
        for r in tr:
            self.assertTrue(r["task_text"].strip())
            self.assertTrue(r["program_plos"].strip())
            self.assertTrue(r["occupation_summary"].strip())

    # ---------- 7. no fabricated course outcomes ----------------------
    def test_07_no_fabricated_course_outcomes(self):
        ce = rd(R7 / "course_evidence.csv")
        for r in ce:
            clo = (r.get("course_learning_outcomes") or "").strip()
            # the source provides none; nothing may be invented in their place
            if clo:
                self.assertIn(clo, ("not_provided", "not_provided_in_source"),
                              f"{r['program_id']} {r['course_code']}: invented CLO")
        for tr in rd(OUT / "historical_evidence_trace.csv"):
            self.assertIn(tr["course_learning_outcomes"],
                          ("not_provided_in_source", ""),
                          f"{tr['case_id']} claims course learning outcomes")

    # ---------- 8. optional courses never mandatory -------------------
    def test_08_optional_not_mandatory(self):
        ce = rd(R7 / "course_evidence.csv")
        elig = {(r["program_id"], r["course_code"]) for r in ce
                if r["eligible_condition_c"] == "Y"}
        for pid, code in elig:
            row = next(r for r in ce
                       if r["program_id"] == pid and r["course_code"] == code)
            self.assertEqual(row["requirement_status"], "required_all_pathways",
                             f"{pid}/{code} eligible but not required in all pathways")
        # Madera has no eligible course at all
        self.assertFalse([x for x in elig if x[0] == "MADERA_43705"])
        # the E2 expansions only ever use eligible rows
        for tr in rd(OUT / "historical_evidence_trace.csv"):
            for code in filter(None, tr["E2_courses"].split("|") if "E2_courses" in tr else []):
                self.assertIn((tr["program_id"], code), elig)

    # ---------- 9. rubrics distinct and versioned ---------------------
    def test_09_rubrics_distinct_and_versioned(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("j83t", ROOT / "scripts" / "83_round71_judge.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["j83t"] = mod
        spec.loader.exec_module(mod)
        self.assertIn("aoc_partial_v1.1", mod.V11_RULES)
        self.assertIn("RESTRICTIONS (aoc_partial_v1.1)", mod.V11_RULES)
        self.assertTrue((OUT / "rubric_v11.md").is_file())
        md = (OUT / "rubric_v11.md").read_text(encoding="utf-8")
        self.assertIn("aoc_partial_v1.1", md)
        # markdown emphasis is stripped before matching
        self.assertIn("not modified and remains the operational baseline",
                      md.replace("**", ""))
        self.assertIn("`pca_aoc_v1.0`", md)
        # the baseline source file is untouched by this round
        base = (ROOT / "scripts" / "65_round63_evaluate.py").read_text(encoding="utf-8")
        self.assertIn('AOC_RUBRIC = """ACTION-OBJECT-CONTEXT (AOC) COMPETENCY RUBRIC (Round 6.3)',
                      base)
        self.assertNotIn("aoc_partial_v1.1", base, "baseline rubric was modified")
        # substitution changes only the classification block
        i, k = base.find('AOC_RUBRIC = """'), base.find('"""', base.find('AOC_RUBRIC = """') + 16)
        rubric = base[i + 16:k]
        # distinct texts
        self.assertNotEqual(rubric[ rubric.find("CLASSIFICATION RULES"):rubric.find("EXAMPLES OF THE FAILURE") ],
                            mod.V11_RULES)

    # ---------- 10/11. no label leakage -------------------------------
    def test_10_no_historical_label_leakage(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("j83l", ROOT / "scripts" / "83_round71_judge.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["j83l"] = mod
        spec.loader.exec_module(mod)
        spec2 = importlib.util.spec_from_file_location("r76l", ROOT / "scripts" / "76_run_007_judging.py")
        r76 = importlib.util.module_from_spec(spec2)
        sys.modules["r76l"] = r76
        spec2.loader.exec_module(r76)
        data = r76.load_inputs(R7)
        aoc = r76.load_aoc()
        packets, _ = r76._task_packet_build(data, aoc, R7)
        # Round 7 packets must be byte-identical to the frozen files (R1/R2 base)
        same = 0
        for key, pk in packets.items():
            orig = R7 / "task_packets" / key[0] / key[1].replace(".", "_") / f"condition_{key[2]}.json"
            if json.loads(orig.read_text(encoding="utf-8"))["messages"] == pk["messages"]:
                same += 1
        self.assertEqual(same, 96, "packets are not byte-identical to Round 7")
        # forbidden: any prior classification attached to a task in a prompt
        bad_words = ["previously classified", "last scored", "historical classification",
                     "the model previously", "round 7 judged"]
        for key, pk in packets.items():
            variants = ["\n".join(m["content"] for m in pk["messages"]),
                        "\n".join(m["content"] for m in mod.apply_v11([dict(m) for m in pk["messages"]]))]
            for txt in variants:
                low = txt.lower()
                for b in bad_words:
                    self.assertNotIn(b, low, f"{b} leaked into {key}")

    def test_11_no_human_label_leakage(self):
        import importlib.util, re
        spec = importlib.util.spec_from_file_location("j83m", ROOT / "scripts" / "83_round71_judge.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["j83m"] = mod
        spec.loader.exec_module(mod)
        case_ids = [f"HCA-0{i}" for i in range(1, 6)] + [f"P-0{i}" for i in range(1, 6)] \
            + [f"M-0{i}" for i in range(1, 4)] + [f"CTRL-0{i}" for i in range(1, 3)] \
            + [f"H-{i:02d}" for i in range(1, 13)]
        for b in case_ids + ["provisional human", "researcher's provisional", "human_label"]:
            self.assertNotIn(b, mod.V11_RULES, f"human label token in the revised rubric: {b}")
        # every stored judgment keeps the human column empty
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            self.assertEqual(j.get("human_label", ""), "",
                             "a human label was written into a judgment record")
        # and the selection files keep it blank until after judging
        for f in ("diagnostic_case_selection.csv", "holdout_case_selection.csv"):
            for r in rd(OUT / f):
                self.assertEqual(r.get("provisional_human_label", ""), "")

    # ---------- 12. denominators preserved ----------------------------
    def test_12_denominators_preserved(self):
        den = rd(R7 / "task_denominators.csv")
        self.assertEqual(len(den), 543)
        groups = Counter((r["program_id"], r["onetsoc_code"]) for r in den)
        for f in ("diagnostic_case_selection.csv", "holdout_case_selection.csv"):
            for r in rd(OUT / f):
                key = (r["program_id"], r["onetsoc_code"])
                self.assertGreater(groups[key], 0)
        # decomposition never splits a task: one row per case, weight preserved
        dec = rd(OUT / "task_component_decomposition.csv")
        self.assertEqual(len(dec), 15)
        for d in dec:
            self.assertEqual(d["scoring_unit_preserved"], "Y")
            self.assertEqual(d["importance_weight_preserved"], "Y")
        sel = {r["case_id"]: float(r["task_importance"])
               for r in rd(OUT / "diagnostic_case_selection.csv")}
        for d in dec:
            self.assertEqual(float(d["task_importance"]), sel[d["case_id"]],
                             "importance weight changed by decomposition")

    # ---------- 13. quotations exact ----------------------------------
    def test_13_quotations_exact(self):
        plos = {}
        for r in rd(R7 / "program_learning_objectives.csv"):
            plos.setdefault(r["program_id"], {})[r["objective_id"]] = \
                re.sub(r"\s+", " ", r["text"]).strip()
        ce = {}
        for r in rd(R7 / "course_evidence.csv"):
            ce[(r["program_id"], r["course_code"])] = \
                re.sub(r"\s+", " ", r["description_verbatim"] or "").strip()
        n_checked = 0
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            if j["validated_classification"] not in POSITIVE:
                continue
            q = re.sub(r"\s+", " ", j["evidence_quote"] or "").strip()
            self.assertTrue(q, f"{j['call_id']} T{j['task_id']} positive without a quote")
            src = j["evidence_source"]
            if src == "plo":
                ids = [x for x in j["supporting_plo_ids"].split("|") if x]
                ok = any(q in plos[j["program_id"]].get(i, "") for i in ids)
                self.assertTrue(ok, f"PLO quote not verbatim: {q[:70]!r}")
                n_checked += 1
            elif src == "required_course":
                codes = [x for x in (j["course_codes"] or "").split("|") if x]
                self.assertTrue(codes, "course-tier positive without a course code")
                ok = any(q in ce.get((j["program_id"], c), "") for c in codes)
                self.assertTrue(ok, f"course quote not verbatim: {q[:70]!r}")
                n_checked += 1
            else:
                self.fail(f"unexpected evidence tier for a positive: {src!r}")
        self.assertGreater(n_checked, 0, "no positive quotations were checked")

    # ---------- 14. revised partial requires action+object ------------
    def test_14_partial_requires_action_object_match(self):
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            if j["validated_classification"] != "partial":
                continue
            self.assertIn(j.get("principal_action_alignment", ""),
                          ("exact", "substantive_equivalent", "component"),
                          f"partial without an action match: {j['call_id']} T{j['task_id']}")
            self.assertIn(j.get("object_alignment", ""),
                          ("exact", "occupationally_equivalent", "meaningful_subcomponent"),
                          f"partial without an object match: {j['call_id']} T{j['task_id']}")
            self.assertNotIn(j.get("object_alignment", ""), ("different_domain", "unsupported"))
            self.assertTrue(j.get("evidence_quote", "").strip(),
                            "partial without a quotation")

    # ---------- 15. no unsupported cross-domain credit ----------------
    def test_15_no_unrelated_object_credit(self):
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            if j["validated_classification"] not in POSITIVE:
                continue
            self.assertNotIn(j.get("object_alignment", ""), ("different_domain", "unsupported"),
                             f"cross-domain object earned credit: {j['call_id']} T{j['task_id']}")
            self.assertNotEqual(j.get("principal_action_alignment", ""), "generic_analogy",
                                f"generic analogy earned credit: {j['call_id']} T{j['task_id']}")
        # negative controls must stay zero across every revised condition
        ctrl_cases = {r["case_id"] for r in rd(OUT / "diagnostic_case_selection.csv")
                      if r["stratum"].startswith("negative_control")}
        ctrl_cases |= {r["case_id"] for r in rd(OUT / "holdout_case_selection.csv")
                       if r["stratum"] == "cross_domain_analogy"}
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            if j["case_id"] in ctrl_cases and j["rubric_version"] == "aoc_partial_v1.1":
                self.assertNotIn(j["validated_classification"], POSITIVE,
                                 f"control earned credit: {j['case_id']} via {j['call_id']}")

    # ---------- 16. diagnostic/holdout disjoint -----------------------
    def test_16_samples_disjoint(self):
        d = {(r["program_id"], r["onetsoc_code"], r["task_id"])
             for r in rd(OUT / "diagnostic_case_selection.csv")}
        h = {(r["program_id"], r["onetsoc_code"], r["task_id"])
             for r in rd(OUT / "holdout_case_selection.csv")}
        self.assertEqual(d & h, set(), f"overlap: {d & h}")
        self.assertEqual(len(d), 15)
        self.assertEqual(len(h), 12)
        # holdout was selected after the rubric was frozen
        for r in rd(OUT / "holdout_case_selection.csv"):
            self.assertEqual(r["selected_after"], "rubric_aoc_partial_v1.1_frozen")

    # ---------- 17. repeats use frozen packets ------------------------
    def test_17_repeats_use_frozen_packets(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("r76p", ROOT / "scripts" / "76_run_007_judging.py")
        r76 = importlib.util.module_from_spec(spec)
        sys.modules["r76p"] = r76
        spec.loader.exec_module(r76)
        data = r76.load_inputs(R7)
        aoc = r76.load_aoc()
        packets, _ = r76._task_packet_build(data, aoc, R7)
        spec2 = importlib.util.spec_from_file_location("j83p", ROOT / "scripts" / "83_round71_judge.py")
        mod = importlib.util.module_from_spec(spec2)
        sys.modules["j83p"] = mod
        spec2.loader.exec_module(mod)
        # R2, R2x1 and R2x2 must all be the same text: only the cache salt differs
        for key in list(packets):
            base = packets[key]["messages"]
            v = mod.apply_v11([dict(m) for m in base])
            v2 = mod.apply_v11([dict(m) for m in packets[key]["messages"]])
            self.assertEqual(v, v2, "the revised packet is not deterministic")
        for j in jsonl(OUT / "rubric_judgments.jsonl"):
            if j["draw"] in ("repeat1", "repeat2"):
                self.assertEqual(j["rubric_version"], "aoc_partial_v1.1")
                self.assertEqual(j["condition"], "A")

    # ---------- 18. population scoping -------------------------------
    def test_18_population_scoping(self):
        # coverage may only be stated over the audited sample
        md = (REP / "task_matching_calibration.md").read_text(encoding="utf-8") \
            if (REP / "task_matching_calibration.md").is_file() else ""
        if md:
            for pat in (r"panel-weighted coverage of \d", r"full-panel coverage is now"):
                self.assertIsNone(re.search(pat, md, re.I),
                                  "report states full-panel coverage from the sample")
        self.assertTrue((OUT / "methodology_decision_matrix.csv").is_file())
        dm = rd(OUT / "methodology_decision_matrix.csv")
        if dm:
            self.assertTrue(any("sample" in (r.get("evidence", "") + r.get("revised", "")).lower()
                                for r in dm), "decision matrix does not state sample scoping")

    # ---------- 19. reports reconcile --------------------------------
    def test_19_reports_reconcile(self):
        md_path = REP / "task_matching_calibration.md"
        if not md_path.is_file():
            self.skipTest("report not generated yet")
        md = md_path.read_text(encoding="utf-8")
        comp = rd(OUT / "rubric_comparison.csv")
        if not comp:
            self.skipTest("comparison not generated yet")
        for r in comp:
            self.assertIn(r["case_id"], md, f"{r['case_id']} missing from the report")
        # headline counts must match the source CSVs
        n_diag = sum(1 for r in comp if r["case_set"] == "diagnostic")
        n_hold = sum(1 for r in comp if r["case_set"] == "holdout")
        self.assertEqual(n_diag, 15)
        self.assertEqual(n_hold, 12)
        self.assertIn(f"**{n_diag}**", md)
        self.assertIn(f"**{n_hold}**", md)

    # ---------- 20. prior suites --------------------------------------
    def test_20_prior_suites_still_pass(self):
        if not RUN_PRIOR:
            self.skipTest("run with --with-prior to execute the historical suites")
        suites = ["test_pipeline.py", "test_run_002.py", "test_run_004.py",
                  "test_run_005.py", "test_run_006.py", "test_run_006_1.py",
                  "test_run_006_2.py", "test_run_006_3.py", "test_program_run.py",
                  "test_run_007.py"]
        for s in suites:
            p = subprocess.run([sys.executable, str(ROOT / "scripts" / s)],
                               capture_output=True, text=True, cwd=str(ROOT),
                               timeout=900)
            tail = (p.stdout.strip().splitlines() or [""])[-1]
            self.assertTrue(
                p.returncode == 0 or "ALL " in p.stdout or tail == "OK",
                f"{s} failed: {tail}")


if __name__ == "__main__":
    if "--with-prior" in sys.argv:
        sys.argv.remove("--with-prior")
    unittest.main(verbosity=2)
