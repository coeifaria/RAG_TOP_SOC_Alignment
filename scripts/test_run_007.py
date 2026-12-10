"""Round 7 offline tests for deterministic helpers, reuse gates and runner contracts."""
from __future__ import annotations
import importlib.util
import sys
import tempfile
import hashlib
import json
import csv
import collections
import contextlib
import io
import re
import types
from unittest.mock import patch
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import run_007_core as CORE

def load_runner():
    spec=importlib.util.spec_from_file_location('r7runner',ROOT/'scripts'/'76_run_007_judging.py')
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
RUNNER=load_runner()

class Round7CoreTests(unittest.TestCase):
    def test_runner_has_cli_entrypoint(self):
        self.assertTrue(callable(getattr(RUNNER,'main',None)))

    def test_task_normalizer_allows_intended_aoc_downgrade(self):
        aoc=RUNNER.load_aoc()
        plo={"o1":"The program studies crop pests."}
        positive={"program_id":"PCA","soc":"11-1111.00","items":[{"item_type":"task","item_id":"1","stage1":{"evidence_source":"plo","task_action":"manage","task_object":"crop pests","task_purpose":"reduce damage","essential_requirements":[{"id":"R1","text":"Manage pests","kind":"mandatory_action"},{"id":"R2","text":"on crops","kind":"mandatory_object"}],"plo_action":"study","plo_object":"crop pests","plo_context":"agriculture","supporting_plo_ids":["o1"],"evidence_specificity":"explicit_action","evidence_quote":"The program studies crop pests."},"stage2":{"principal_action_alignment":"exact","object_alignment":"different_domain","context_alignment":"compatible","essential_requirements_supported":["R1"],"essential_requirements_missing":["R2"],"cross_domain_transfer":"no","proposed_classification":"partial","explanation":"Action match but object differs."}}]}
        items=CORE.normalize_labels(positive,aoc,"MADERA_43705","11-1111.00",[{"task_id":"1"}],plo,"A",legacy_program_id="PCA")
        self.assertEqual(items[0]["validated_classification"],"uncertain")
        self.assertEqual(items[0]["credit"],0.0)

    def test_aoc_adapter_maps_verified_program_fields_without_mixing_plos(self):
        profile={"program_id":"MADERA_43705","program_title":"Pest Control Advisor","award":"Certificate of Achievement","major_code":"M.8281.CA","control_number":"43705"}
        rows=[{"program_id":"MADERA_43705","objective_id":"m1","objective_number":"1","text":"Verbatim PLO."},{"program_id":"REEDLEY_19456","objective_id":"r1","objective_number":"1","text":"Different program."}]
        adapted=CORE.adapt_aoc_plos("MADERA_43705","PCA",profile,rows)
        self.assertEqual(len(adapted),1); self.assertEqual(adapted[0]["program_id"],"PCA")
        self.assertEqual(adapted[0]["program_title"],"Pest Control Advisor"); self.assertEqual(adapted[0]["coci_control_number"],"43705")
        self.assertEqual(adapted[0]["text"],"Verbatim PLO.")

    def test_reuse_is_per_soc_and_requires_packet_compatibility(self):
        plos=[{"program_id":"MADERA_43705","objective_id":"o1","text":"Exact outcome."}]; hist=[{"program_id":"PCA","objective_id":"o1","text":"Exact outcome."}]
        rows=[]; tasks={"11-1111.00":[{"task_id":"1","task_text":"Task one.","importance":4.0}],"22-2222.00":[{"task_id":"2","task_text":"Task two.","importance":3.0}]}
        for soc,task in (("11-1111.00",tasks["11-1111.00"][0]),("22-2222.00",tasks["22-2222.00"][0])):
            rows.append({"program_id":"PCA","onetsoc_code":soc,"task_id":task["task_id"],"task_text":task["task_text"],"task_importance":str(task["importance"]),"model":"openai/gpt-6-luna","prompt_version":"pca_aoc_v1.0","temperature":"0.0","draw":"1","mode":"main"})
        out=CORE.reuse_matching_pairs("MADERA_43705","PCA",plos,hist,rows,tasks,["11-1111.00","22-2222.00"],packet_compatible_socs={"11-1111.00"},model="openai/gpt-6-luna",prompt_version="pca_aoc_v1.0",temperature=0.0)
        self.assertEqual({r["onetsoc_code"] for r in out},{"11-1111.00"}); self.assertEqual(out[0]["condition"],"A")

    def test_course_excerpts_are_deterministic_bounded_and_verbatim(self):
        desc=("Students analyze soil samples and measure nutrient levels. They interpret test results and recommend soil management practices. Additional content about unrelated topics. "*30)
        courses=[{"course_code":"PLS 2","course_title_catalog":"Soils","description_verbatim":desc,"requirement_status":"required_all_pathways"}]
        task="Analyze soil samples and measure nutrient levels to recommend soil management practices."
        first=CORE.select_course_excerpts(task,courses,max_excerpts=2,max_chars=500,min_overlap_terms=2,min_token_fraction=0.15)
        second=CORE.select_course_excerpts(task,courses,max_excerpts=2,max_chars=500,min_overlap_terms=2,min_token_fraction=0.15)
        self.assertEqual(first,second); self.assertLessEqual(len(first),2)
        for item in first:
            self.assertLessEqual(len(item["excerpt"]),500); self.assertIn(item["excerpt"],desc); self.assertEqual(item["course_code"],"PLS 2")

    def test_weighted_task_coverage_uses_fixed_complete_denominator(self):
        den=[{"task_id":"1","importance":4.0},{"task_id":"2","importance":2.0}]
        judgments=[{"task_id":"1","validated_classification":"direct","credit":1.0},{"task_id":"2","validated_classification":"partial","credit":0.5}]
        result=CORE.compute_task_coverage(den,judgments)
        self.assertEqual(result["n_tasks"],2); self.assertAlmostEqual(result["weighted_task_coverage"],5/6); self.assertAlmostEqual(result["unweighted_task_coverage"],0.75)
        with self.assertRaises(ValueError): CORE.compute_task_coverage(den,judgments[:1])

    def test_budget_gate_checks_user_capped_examples(self):
        self.assertIsNone(CORE.check_budget(0.895,0.20,0.35,2.0))
        with self.assertRaises(RuntimeError): CORE.check_budget(0.895,0.351,0.35,2.0)
        with self.assertRaises(RuntimeError): CORE.check_budget(1.90,0.11,0.35,2.0)

    def test_uncapped_round7_policy_supersedes_historical_budget_helpers(self):
        self.assertIsNone(RUNNER.ROUND_CAP_USD)
        self.assertIsNone(RUNNER.PROJECT_CAP_USD)

    def test_task_packet_conditions_keep_context_and_evidence_separate(self):
        aoc=RUNNER.load_aoc()
        profile={"program_id":"MADERA_43705","program_title":"Pest Control Advisor","award":"Certificate of Achievement","major_code":"M.8281.CA","control_number":"43705"}
        RUNNER.CURRENT_PROFILES["MADERA_43705"]=profile
        plo=[{"program_id":"MADERA_43705","objective_id":"o1","objective_number":"1","text":"Measure crop nutrient levels and interpret soil tests."}]
        tasks=[{"task_id":"1","task_text":"Analyze soil samples to determine nutrient levels.","importance":4.0}]
        courses=[{"course_code":"PLS 2","course_title_catalog":"Soils","description_verbatim":"Analyze soil samples and interpret nutrient results. "*30,"requirement_status":"required_all_pathways"},
                 {"course_code":"PLS 99","course_title_catalog":"Optional Soil Topics","description_verbatim":"Analyze soil samples and interpret nutrient results. "*30,"requirement_status":"required_choice_member"}]
        packets={}
        for cond in "ABC":
            msgs,excerpt_map=RUNNER.task_messages(aoc,"MADERA_43705","11-1111.00","Test occupation","OFFICIAL PROGRAM DESCRIPTION","O*NET summary",tasks,{"MADERA_43705":plo},courses,cond)
            packets[cond]=(msgs,excerpt_map)
        self.assertIn("ACTION-OBJECT-CONTEXT (AOC) COMPETENCY RUBRIC (Round 6.3)",packets["A"][0][1]["content"])
        self.assertNotIn("OFFICIAL PROGRAM DESCRIPTION",packets["A"][0][1]["content"])
        self.assertIn("OFFICIAL PROGRAM DESCRIPTION (context only",packets["B"][0][1]["content"])
        self.assertNotIn("Soils:",packets["C"][0][1]["content"])
        excerpt_map=packets["C"][1]
        self.assertLessEqual(len(excerpt_map["1"]),2)
        self.assertEqual({x["course_code"] for x in excerpt_map["1"]},{"PLS 2"})
        self.assertTrue(all(len(x["excerpt"])<=500 for x in excerpt_map["1"]))
        self.assertTrue(all(x["excerpt"] in courses[0]["description_verbatim"] for x in excerpt_map["1"]))

    def test_historical_reuse_requires_exact_payload_cache_and_protocol(self):
        messages=[{"role":"system","content":"system"},{"role":"user","content":"exact packet"}]
        cache_key=RUNNER.request_cache_key(messages,"openai/gpt-6-luna",0.0,24000,"json_object")
        with tempfile.TemporaryDirectory() as td:
            cache=Path(td)/"cache"; cache.mkdir(); (cache/f"{cache_key}.json").write_text("{}",encoding="utf-8")
            old=[{"program_id":"PCA","onetsoc_code":"11-1111.00","task_id":"1","task_text":"Task","task_importance":"4.0","draw":"1","mode":"main","model":"openai/gpt-6-luna","prompt_version":"pca_aoc_v1.0","temperature":"0.0"}]
            current=[{"program_id":"MADERA_43705","objective_id":"o1","text":"PLO"}]
            historical=[{"program_id":"PCA","objective_id":"o1","text":"PLO"}]
            tasks={"11-1111.00":[{"task_id":"1","task_text":"Task","importance":4.0}]}
            good=RUNNER.reusable_historical_rows("MADERA_43705","PCA",current,historical,old,tasks,["11-1111.00"],{"11-1111.00":cache_key},cache)
            self.assertEqual(len(good),1)
            bad=RUNNER.reusable_historical_rows("MADERA_43705","PCA",current,historical,old,tasks,["11-1111.00"],{"11-1111.00":"0"*64},cache)
            self.assertEqual(bad,[])

    def test_dry_run_writes_packets_status_and_call_plan_without_api(self):
        ledger=ROOT/"cache"/"api_usage.jsonl"
        before=hashlib.sha256(ledger.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
            out=Path(td)
            for name in ["program_profiles.csv","program_learning_objectives.csv","program_descriptions.csv","program_requirements.csv","course_evidence.csv","fixed_soc_panels.csv","task_denominators.csv","occupation_summaries.csv"]:
                (out/name).write_bytes((RUNNER.DEFAULT_OUT/name).read_bytes())
            rc=RUNNER.main(["--dry-run","--out",td])
            self.assertEqual(rc,0)
            out=Path(td)
            manifest=json.loads((out/"run_manifest.json").read_text(encoding="utf-8"))
            plan=list(csv.DictReader((out/"api_call_plan.csv").open(encoding="utf-8")))
            packets=list((out/"task_packets").rglob("*.json"))
            self.assertIn(manifest["status"],{"dry_run_ready","partially_judged"})
            self.assertIsNone(manifest["budget"]["cap_usd"])
            self.assertEqual(manifest["api_calls_this_execution"],0)
            self.assertGreater(len(plan),0)
            self.assertGreater(len(packets),0)
        self.assertEqual(hashlib.sha256(ledger.read_bytes()).hexdigest(),before)

PCA_EXPECTED=["37-2021.00","37-3012.00","19-1013.00","19-4012.01","45-2091.00","45-2092.00","11-9013.00","13-1081.00","13-2011.00","15-1252.00"]
HCA_EXPECTED=["11-9111.00","21-1091.00","29-1218.00","29-1215.00","15-1211.01","29-1229.05","29-1031.00","29-1141.04","29-1161.00","29-1141.03","13-2011.00","15-1252.00"]
COCI_EXPECTED={"43705":("Madera","Pest Control Advisor","M.8281.CA"),
               "19456":("REEDLEY","Pest Control Advisor","R.1075.CA"),
               "37286":("CLOVIS","Health Care Administration","C.4501.AS")}


def rd(name):
    with (RUNNER.DEFAULT_OUT/name).open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


class Round7PreflightTests(unittest.TestCase):
    """The 23 preflight checks required before any paid Round 7 call."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="r7pf_")
        cls.out = Path(cls.tmp)
        cls.data = RUNNER.load_inputs(RUNNER.DEFAULT_OUT)
        cls.aoc = RUNNER.load_aoc()
        cls.packets, cls.task_meta = RUNNER._task_packet_build(cls.data, cls.aoc, cls.out)

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # 1 -- COCI identities
    def test_01_coci_identities(self):
        rows = list(csv.DictReader((ROOT/"COCI-Program-Export-2026-10-21.csv").open(encoding="utf-8-sig",newline="")))
        for pid,(college,title,major) in COCI_EXPECTED.items():
            hits=[r for r in rows if r["CONTROL NUMBER"].strip()==pid]
            self.assertEqual(len(hits),1,f"control {pid} must be unique")
            coci=hits[0]
            prof=self.data["profiles"][{"43705":"MADERA_43705","19456":"REEDLEY_19456","37286":"CLOVIS_37286"}[pid]]
            self.assertEqual(prof["control_number"],pid)
            self.assertEqual(prof["program_title"],title)
            self.assertEqual(prof["award"],coci["AWARD"])
            self.assertEqual(prof["top_code"],coci["TOP CODE"])
            self.assertEqual(coci["TITLE"],title)
            self.assertEqual(coci["COLLEGE"].strip().lower(),college.lower())
            self.assertEqual(prof["major_code"],major)

    # 2 -- program boundaries
    def test_02_program_boundaries(self):
        audit = rd("curriculum_requirement_audit.csv")
        bound = {r["program_id"] for r in audit if r["requirement_group"]=="Program boundary"}
        self.assertEqual(bound, {"MADERA_43705","REEDLEY_19456","CLOVIS_37286"})
        req = rd("program_requirements.csv")
        m = [r for r in req if r["program_id"]=="MADERA_43705"]
        r_ = [r for r in req if r["program_id"]=="REEDLEY_19456"]
        c = [r for r in req if r["program_id"]=="CLOVIS_37286"]
        # Madera: transfer-pathway rows excluded, PCA's own PLS 6/7 kept.
        m_codes = {r["course_code"] for r in m}
        self.assertNotIn("PLS 9", m_codes)          # only in the CSU Fresno block
        self.assertIn("PLS 6", m_codes); self.assertIn("PLS 7", m_codes)
        self.assertEqual({r["requirement_group"] for r in m if r["course_code"] in {"PLS 6","PLS 7"}},
                         {"Pest Management Systems and Methods"})
        self.assertNotIn("16.0", {r["published_group_units"] for r in m})
        # Reedley: the preceding R.1073 17-unit table is excluded.
        self.assertEqual({r["requirement_group"] for r in r_},
                         {"Crop Health","Pest Management Systems and Methods",
                          "Physical and Biological Sciences: Select 12 units",
                          "Production Systems: Select six units"})
        self.assertNotIn("17.0", {r["published_group_units"] for r in r_})
        self.assertNotIn("11.0", {r["published_group_units"] for r in r_})
        r_codes={r["course_code"] for r in r_}
        self.assertFalse({"AGBS 2B","AGBS 3A","STAT 7"} & r_codes)
        self.assertEqual({r["course_code"] for r in r_ if r["requirement_group"]=="Crop Health"},
                         {"PLS 2","PLS 2L","PLS 5","PLS 14"})
        # Clovis: HCA block only.
        self.assertTrue(all(r["major_code"]=="C.4501.AS" for r in c))

    # 3 -- no course mixing across programs
    def test_03_no_cross_program_course_mixing(self):
        req = rd("program_requirements.csv")
        ce = rd("course_evidence.csv")
        idx = {(r["program_id"], r["course_code"], r["requirement_group"], r["requirement_status"]): r for r in req}
        for row in ce:
            key = (row["program_id"], row["course_code"], row["requirement_group"], row["requirement_status"])
            self.assertIn(key, idx, f"{row['program_id']}/{row['course_code']} not in its own requirement table")
            self.assertEqual(idx[key]["coci_control_number"], row["coci_control_number"])
            self.assertEqual(idx[key]["major_code"], row["major_code"])
            self.assertEqual(idx[key]["source_excerpt"], row["requirement_row_excerpt"])
            self.assertIn(row["course_code"], row["requirement_row_excerpt"])

    # 4 -- exactly seven Reedley PLOs, "breath" preserved
    def test_04_reedley_seven_plos(self):
        rows=[r for r in self.data["plos"]["REEDLEY_19456"]]
        self.assertEqual(len(rows),7)
        self.assertEqual([r["objective_id"] for r in rows],
                         [f"reedley_r1075ca_lo{i:02d}" for i in range(1,8)])
        self.assertIn("breath of knowledge", rows[6]["text"])
        self.assertNotIn("breadth of knowledge", rows[6]["text"])
        # every PLO must appear verbatim in the official section export
        import importlib.util
        spec=importlib.util.spec_from_file_location("p75", ROOT/"scripts"/"75_prepare_run_007.py")
        p75=importlib.util.module_from_spec(spec); spec.loader.exec_module(p75)
        src=p75.source_files()
        flat=" ".join(p75.norm_ws(p75.extract_pdf_pages(src["reedley_pdf"], p, p)) for p in (167,168,169))
        for row in rows:
            self.assertIn(p75.norm_ws(row["text"]), flat, row["objective_id"])
        self.assertEqual(len(self.data["plos"]["MADERA_43705"]),4)
        self.assertEqual(len(self.data["plos"]["CLOVIS_37286"]),2)
        self.assertEqual(sum(len(v) for v in self.data["plos"].values()),13)

    # 5 -- Reedley PLS 7 description extracted verbatim from page_518
    def test_05_reedley_pls7_description(self):
        ce = rd("course_evidence.csv")
        p7=[r for r in ce if r["program_id"]=="REEDLEY_19456" and r["course_code"]=="PLS 7"]
        self.assertEqual(len(p7),1)
        row=p7[0]
        self.assertEqual(row["eligible_condition_c"],"Y")
        self.assertTrue(row["source"].endswith("page_518.txt"), row["source"])
        self.assertIn("Integrated pest management of insects, diseases, and weeds", row["description_verbatim"])
        raw=(ROOT.parent/"PerkinsVDashboard/parallel_catalogs/vlm_pilot/transcripts_full/reedley_2026-2027/page_518.txt").read_text(encoding="utf-8",errors="replace")
        self.assertIn(row["description_verbatim"], raw, "PLS 7 description is not verbatim in the source transcript")
        p6=[r for r in ce if r["program_id"]=="REEDLEY_19456" and r["course_code"]=="PLS 6"]
        self.assertEqual(len(p6),1); self.assertEqual(p6[0]["eligible_condition_c"],"Y")

    # 6 -- Clovis fixed core vs OR alternatives
    def test_06_clovis_fixed_vs_or(self):
        req=rd("program_requirements.csv")
        c=[r for r in req if r["program_id"]=="CLOVIS_37286"]
        fixed={r["course_code"] for r in c if r["requirement_status"]=="required_all_pathways"}
        self.assertEqual(fixed,{"HCA 5","OT 10","BA 33","HCA 104","IS 15","HCA 103","BA 10"})
        ors=[r for r in c if r["requirement_status"]=="required_choice_member"]
        self.assertEqual(len(ors),9)
        groups=collections.Counter()
        for r in ors:
            m=re.search(r"choice group (\d+)", r["selection_rule"])
            self.assertIsNotNone(m, r["selection_rule"])
            groups[m.group(1)]+=1
        self.assertEqual(sorted(groups),["1","2","3","4"])
        self.assertEqual([groups[g] for g in ("1","2","3","4")],[2,2,2,3])
        for r in ors: self.assertEqual(r["required_in_every_pathway"],"N")
        for r in c:
            if r["requirement_status"]=="required_all_pathways": self.assertEqual(r["required_in_every_pathway"],"Y")

    # 7 -- required-course classifications per program
    def test_07_required_course_classification(self):
        req=rd("program_requirements.csv")
        def allpath(pid): return {r["course_code"] for r in req if r["program_id"]==pid and r["requirement_status"]=="required_all_pathways"}
        self.assertEqual(allpath("MADERA_43705"), set())
        self.assertEqual(allpath("REEDLEY_19456"), {"PLS 6","PLS 7"})
        self.assertEqual(len(allpath("CLOVIS_37286")), 7)
        self.assertEqual(sum(1 for r in req if r["program_id"]=="MADERA_43705"),21)
        for r in req:
            if r["program_id"]=="MADERA_43705":
                self.assertEqual(r["requirement_status"],"listed_not_proven_required")
                self.assertEqual(r["required_in_every_pathway"],"N")

    # 8 -- source provenance for every curriculum entry and evidence excerpt
    def test_08_source_provenance_complete(self):
        for name,fields in (("program_requirements.csv",
                             ["institution","coci_control_number","major_code","source_page","source_file",
                              "course_code","course_title","source_excerpt","requirement_group",
                              "required_in_every_pathway","evidence_confidence","unresolved_ambiguity"]),
                            ("course_evidence.csv",
                             ["institution","coci_control_number","major_code","source","source_page",
                              "course_code","course_title_catalog","description_verbatim","requirement_group",
                              "required_in_every_pathway","evidence_confidence","unresolved_ambiguity"])):
            rows=rd(name)
            self.assertGreater(len(rows),0)
            for r in rows:
                for f in fields:
                    self.assertTrue(str(r.get(f,"")).strip(), f"{name}: {r.get('course_code')} missing {f}")
                self.assertEqual(r["source_excerpt_status"],"located") if "source_excerpt_status" in r else None
            self.assertTrue(all(r.get("source_excerpt_status")=="located" for r in rows if "source_excerpt_status" in r))

    # 9 -- shared PCA panel is 10 SOCs
    def test_09_pca_panel_is_ten_socs(self):
        rows=rd("fixed_soc_panels.csv")
        cfg=json.loads((ROOT/"config_run_007.json").read_text(encoding="utf-8"))
        for pid in ("MADERA_43705","REEDLEY_19456"):
            panel=[r["onetsoc_code"] for r in sorted([x for x in rows if x["program_id"]==pid], key=lambda x:int(x["panel_rank"]))]
            self.assertEqual(panel, PCA_EXPECTED, pid)
            self.assertEqual(cfg["panels"]["pca_shared"], panel, "config/CSV panel mismatch")
        controls=[r["onetsoc_code"] for r in rows if r["program_id"]=="MADERA_43705" and r["is_negative_control"]=="Y"]
        self.assertEqual(sorted(controls),["13-2011.00","15-1252.00"])
        self.assertEqual(sum(1 for r in rows if r["program_id"]=="MADERA_43705"),10)
        self.assertEqual(sum(1 for r in rows if r["program_id"]=="REEDLEY_19456"),10)

    # 10 -- HCA panel is the historical 12 SOCs
    def test_10_hca_panel_is_twelve_socs(self):
        rows=rd("fixed_soc_panels.csv")
        cfg=json.loads((ROOT/"config_run_007.json").read_text(encoding="utf-8"))
        panel=[r["onetsoc_code"] for r in sorted([x for x in rows if x["program_id"]=="CLOVIS_37286"], key=lambda x:int(x["panel_rank"]))]
        self.assertEqual(panel,HCA_EXPECTED)
        self.assertEqual(cfg["panels"]["hca_historical"], panel, "config/CSV panel mismatch")
        self.assertEqual(len(panel),12)
        self.assertEqual(panel[0],"11-9111.00")
        manifest=json.loads((RUNNER.DEFAULT_OUT/"run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["panels"]["MADERA_43705"], PCA_EXPECTED)
        self.assertEqual(manifest["panels"]["REEDLEY_19456"], PCA_EXPECTED)
        self.assertEqual(manifest["panels"]["CLOVIS_37286"], HCA_EXPECTED)
        self.assertEqual((manifest.get("preparation") or {}).get("panels", {}).get("pca_shared"), PCA_EXPECTED)
        self.assertEqual((manifest.get("preparation") or {}).get("panels", {}).get("hca_historical"), HCA_EXPECTED)

    # 11 -- identical Task denominators across A/B/C
    def test_11_denominators_identical_across_conditions(self):
        for (pid,soc,cond),meta in self.task_meta.items():
            if cond!="A": continue
            bodies={}
            for c in "ABC":
                path=RUNNER.task_packet_path(self.out,pid,soc,c)
                body=json.loads(path.read_text(encoding="utf-8"))
                bodies[c]=body["denominator_task_ids"]
            self.assertEqual(bodies["A"],bodies["B"])
            self.assertEqual(bodies["A"],bodies["C"])
            self.assertEqual(len(bodies["A"]),len(set(bodies["A"])), "duplicate Task ids in denominator")

    # 12 -- no invented or duplicate Task ids; every id exists in O*NET 31.0
    def test_12_no_invented_or_duplicate_tasks(self):
        import sqlite3
        den=rd("task_denominators.csv")
        keys=[(r["program_id"],r["onetsoc_code"],r["task_id"]) for r in den]
        self.assertEqual(len(keys),len(set(keys)))
        with sqlite3.connect(ROOT/"cache"/"onet31.sqlite") as db:
            socs={str(a) for a, in db.execute("select onetsoc_code from occupation_data")}
            for r in rd("fixed_soc_panels.csv"):
                self.assertIn(r["onetsoc_code"], socs, "panel SOC missing from O*NET 31.0")
                self.assertTrue(r["title"].strip(), "panel SOC has no O*NET title")
            known={(str(a),str(b)) for a,b in db.execute("select onetsoc_code,task_id from task_statements")}
            core={(str(a),str(b)) for a,b in db.execute("select onetsoc_code,task_id from task_statements where task_type='Core'")}
        for r in den:
            self.assertIn((r["onetsoc_code"],r["task_id"]),known, "invented Task id")
            self.assertIn((r["onetsoc_code"],r["task_id"]),core, "non-Core Task in denominator")
        for (pid,soc,cond),body_ids in {(k[0],k[1],k[2]): json.loads(RUNNER.task_packet_path(self.out,k[0],k[1],k[2]).read_text(encoding="utf-8"))["denominator_task_ids"] for k in self.task_meta}.items():
            want=[r["task_id"] for r in den if r["program_id"]==pid and r["onetsoc_code"]==soc]
            self.assertEqual(set(body_ids),set(want))

    # 13 -- Task Importance values match O*NET 31.0 ratings
    def test_13_task_importance_matches_onet(self):
        import sqlite3
        den=rd("task_denominators.csv")
        with sqlite3.connect(ROOT/"cache"/"onet31.sqlite") as db:
            for r in den:
                val=db.execute("select data_value from task_ratings where onetsoc_code=? and task_id=? and scale_id='IM'",
                               (r["onetsoc_code"],int(r["task_id"]))).fetchone()
                self.assertIsNotNone(val, f"missing IM for {r['onetsoc_code']}/{r['task_id']}")
                self.assertAlmostEqual(float(val[0]), float(r["importance"]), places=6)

    # 14 -- Condition A carries PLO-only evidence
    def test_14_condition_a_is_plo_only(self):
        desc=self.data["descriptions"]["MADERA_43705"]["text"][:80]
        for pid in self.data["panels"]:
            for row in self.data["panels"][pid]:
                soc=row["onetsoc_code"]
                msgs=json.loads(RUNNER.task_packet_path(self.out,pid,soc,"A").read_text(encoding="utf-8"))["messages"]
                text="\n".join(m["content"] for m in msgs)
                self.assertNotIn("OFFICIAL PROGRAM DESCRIPTION", text, f"{pid}/{soc} A packet leaks the program description")
                self.assertNotIn(desc, text)
                self.assertNotIn("TASK-SPECIFIC VERIFIED COURSE DESCRIPTION EXCERPTS", text)
                self.assertIn("ACTION-OBJECT-CONTEXT (AOC) COMPETENCY RUBRIC (Round 6.3)", text)
                for plo in self.data["plos"][pid]:
                    self.assertIn(plo["text"], text, f"{pid}/{soc} A packet missing PLO {plo['objective_id']}")

    # 15 -- Condition B: description present as context, never as credit
    def test_15_condition_b_description_is_context_only(self):
        for pid in self.data["panels"]:
            desc=self.data["descriptions"][pid]["text"]
            for row in self.data["panels"][pid]:
                soc=row["onetsoc_code"]
                msgs=json.loads(RUNNER.task_packet_path(self.out,pid,soc,"B").read_text(encoding="utf-8"))["messages"]
                text="\n".join(m["content"] for m in msgs)
                self.assertIn("OFFICIAL PROGRAM DESCRIPTION (context only", text)
                self.assertIn(desc, text)
                self.assertIn("CONDITION B", text)
                self.assertNotIn("TASK-SPECIFIC VERIFIED COURSE DESCRIPTION EXCERPTS", text)
        # a positive claim whose only source is the program description must fail
        pid="MADERA_43705"; soc=self.data["panels"][pid][0]["onetsoc_code"]
        tasks=self.data["tasks"][pid][soc]
        parsed=self._synthetic(tasks, source="program_description", label="direct")
        with self.assertRaises(ValueError):
            RUNNER.validate_task(self.aoc, parsed, pid, soc, tasks, self.data["plos"][pid], {}, "B")

    # 16 -- Condition C excerpts: bounded, verbatim, required-course only
    def test_16_condition_c_course_evidence_rules(self):
        eligible={pid:{r["course_code"]:r["description_verbatim"] for r in self.data["courses"].get(pid,[])}
                  for pid in self.data["panels"]}
        for pid in self.data["panels"]:
            alias = not self.data["courses"].get(pid)
            for row in self.data["panels"][pid]:
                soc=row["onetsoc_code"]
                body=json.loads(RUNNER.task_packet_path(self.out,pid,soc,"C").read_text(encoding="utf-8"))
                if alias:
                    self.assertTrue(self.task_meta[(pid,soc,"C")]["c_alias_of_b"])
                    b=json.loads(RUNNER.task_packet_path(self.out,pid,soc,"B").read_text(encoding="utf-8"))
                    self.assertEqual(body["messages"], b["messages"], "Madera C must be byte-identical to B")
                    self.assertEqual(body["denominator_task_ids"], b["denominator_task_ids"])
                    continue
                self.assertFalse(self.task_meta[(pid,soc,"C")]["c_alias_of_b"])
                per_task=body["course_excerpts_by_task"]
                self.assertEqual(set(per_task), {str(t["task_id"]) for t in self.data["tasks"][pid][soc]})
                for tid,items in per_task.items():
                    self.assertLessEqual(len(items),2)
                    for it in items:
                        self.assertIn(it["course_code"], eligible[pid])
                        self.assertLessEqual(len(it["excerpt"]),500)
                        self.assertIn(it["excerpt"], eligible[pid][it["course_code"]])
                text="\n".join(m["content"] for m in body["messages"])
                self.assertIn("TASK-SPECIFIC VERIFIED COURSE DESCRIPTION EXCERPTS", text)
                self.assertIn("OFFICIAL PROGRAM DESCRIPTION (context only", text)

    def _synthetic(self, tasks, source="plo", label="direct", quote=None, ids=None, codes=None):
        items=[]
        for t in tasks:
            tid=str(t["task_id"])
            s1={"task_action":"apply","task_object":"the occupational object","task_purpose":"to perform the work",
                "essential_requirements":[{"id":"R1","text":"apply to the object","kind":"mandatory_action"}],
                "plo_action":"apply","plo_object":"the occupational object","plo_context":"the program context",
                "supporting_plo_ids":ids if ids is not None else (["o1"] if label in {"direct","partial"} else []),
                "evidence_specificity":"explicit_action" if label in {"direct","partial"} else "none",
                "evidence_quote":quote if quote is not None else "",
                "plo_missing":"the unsupported remainder"}
            if source: s1["evidence_source"]=source
            if codes is not None: s1["course_codes"]=codes
            s2={"principal_action_alignment":"exact" if label in {"direct","partial"} else "unsupported",
                "object_alignment":"exact" if label in {"direct","partial"} else "unsupported",
                "context_alignment":"compatible" if label in {"direct","partial"} else "unspecified",
                "essential_requirements_supported":["R1"] if label in {"direct","partial"} else [],
                "essential_requirements_missing":[] if label in {"direct","partial"} else ["R1"],
                "cross_domain_transfer":"no","proposed_classification":label,
                "explanation":"synthetic preflight fixture"}
            items.append({"item_type":"task","item_id":tid,"stage1":s1,"stage2":s2})
        return {"program_id":RUNNER._legacy_program_id("MADERA_43705"),"soc":tasks[0]["onetsoc_code"] if "onetsoc_code" in tasks[0] else "",
                "items":items,"notes":"preflight fixture"}

    # 17 -- positive matches require an exact quotation
    def test_17_positive_quotes_must_be_verbatim(self):
        pid="MADERA_43705"; soc=self.data["panels"][pid][0]["onetsoc_code"]
        tasks=self.data["tasks"][pid][soc]
        pmap={r["objective_id"]:r["text"] for r in self.data["plos"][pid]}
        good=self._synthetic(tasks, source="plo", label="partial", quote=pmap["pca_m8281ca_lo01"], ids=["pca_m8281ca_lo01"])
        good["program_id"]="PCA"; good["soc"]=soc
        errors=RUNNER.validate_task(self.aoc, good, pid, soc, tasks, self.data["plos"][pid], {}, "A")
        self.assertEqual(errors, [], "valid fixture must return no validation errors")
        items=good["items"]
        self.assertTrue(all(i["validated_classification"] in {"direct","partial","uncertain"} for i in items))
        bad=self._synthetic(tasks, source="plo", label="direct", quote="an invented quotation that no objective contains", ids=["pca_m8281ca_lo01"])
        bad["program_id"]="PCA"; bad["soc"]=soc
        with self.assertRaises(ValueError):
            RUNNER.validate_task(self.aoc, bad, pid, soc, tasks, self.data["plos"][pid], {}, "A")

    # 18 -- Round 6.3 rubric unchanged
    def test_18_round63_rubric_unchanged(self):
        frozen=(ROOT/"outputs"/"run_006_3"/"prompt_packet_round6_3_pca.txt").read_text(encoding="utf-8")
        self.assertIn(self.aoc.AOC_RUBRIC, frozen)
        self.assertIn("ACTION-OBJECT-CONTEXT (AOC) COMPETENCY RUBRIC (Round 6.3)", self.aoc.AOC_RUBRIC)
        self.assertEqual(RUNNER.RUBRIC_VERSION, "pca_aoc_v1.0")
        cfg=json.loads((ROOT/"config_run_007.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["rubric"]["source"], "scripts/65_round63_evaluate.py::AOC_RUBRIC")

    # 19 -- API call keys are independent and idempotent
    def test_19_call_keys_independent_and_idempotent(self):
        pid="REEDLEY_19456"; soc=self.data["panels"][pid][0]["onetsoc_code"]
        a=json.loads(RUNNER.task_packet_path(self.out,pid,soc,"A").read_text(encoding="utf-8"))["messages"]
        b=json.loads(RUNNER.task_packet_path(self.out,pid,soc,"B").read_text(encoding="utf-8"))["messages"]
        k1=RUNNER.request_cache_key(a,"openai/gpt-6-luna",0.0,24000,"json_object","run_007|task|X|A")
        k2=RUNNER.request_cache_key(a,"openai/gpt-6-luna",0.0,24000,"json_object","run_007|task|X|A")
        k3=RUNNER.request_cache_key(a,"openai/gpt-6-luna",0.0,24000,"json_object","run_007|task|X|B")
        k4=RUNNER.request_cache_key(b,"openai/gpt-6-luna",0.0,24000,"json_object","run_007|task|X|A")
        self.assertEqual(k1,k2); self.assertNotEqual(k1,k3); self.assertNotEqual(k1,k4)
        plan=list(csv.DictReader((RUNNER.DEFAULT_OUT/"api_call_plan.csv").open(encoding="utf-8-sig",newline="")))
        keys=[(r["request_kind"],r["program_id"],r["onetsoc_code"],r["condition"]) for r in plan]
        self.assertEqual(len(keys),len(set(keys)), "duplicate planned call key")

    # 20 -- budget refusal still works while Round 7 itself is uncapped
    def test_20_budget_refusal(self):
        self.assertIsNone(RUNNER.ROUND_CAP_USD)
        self.assertIsNone(RUNNER.PROJECT_CAP_USD)
        with self.assertRaises(RuntimeError):
            CORE.check_budget(0.895, 0.40, 0.35, 2.0)
        with self.assertRaises(RuntimeError):
            CORE.check_budget(1.95, 0.10, 0.35, 2.0)
        self.assertIsNone(CORE.check_budget(0.895, 0.10, 0.35, 2.0))
        cfg=json.loads((ROOT/"config_run_007.json").read_text(encoding="utf-8"))
        self.assertIsNone(cfg["cost"]["incremental_cap_usd"])
        self.assertIsNone(cfg["cost"]["project_cap_usd"])
        self.assertFalse(cfg["cost"]["stop_before_either_cap"])

    # 21 -- checkpoint/resume behaviour is idempotent and never re-bills
    def test_21_checkpoint_and_resume(self):
        ledger=ROOT/"cache"/"api_usage.jsonl"
        before=hashlib.sha256(ledger.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
            out=Path(td)
            for name in ["program_profiles.csv","program_learning_objectives.csv","program_descriptions.csv",
                         "program_requirements.csv","course_evidence.csv","fixed_soc_panels.csv",
                         "task_denominators.csv","occupation_summaries.csv"]:
                (out/name).write_bytes((RUNNER.DEFAULT_OUT/name).read_bytes())
            self.assertEqual(RUNNER.main(["--dry-run","--out",td]),0)
            first=(out/"api_call_plan.csv").read_bytes()
            self.assertEqual(RUNNER.main(["--dry-run","--out",td]),0)
            second=(out/"api_call_plan.csv").read_bytes()
            self.assertEqual(first,second,"dry run is not idempotent")
            self.assertEqual(hashlib.sha256(ledger.read_bytes()).hexdigest(),before)

    # 22 -- historical artifacts untouched
    def test_22_historical_artifact_integrity(self):
        manifest=json.loads((RUNNER.DEFAULT_OUT/"run_manifest.json").read_text(encoding="utf-8"))
        prep=manifest.get("preparation") or manifest
        protected=prep.get("protected_historical_files_before")
        self.assertTrue(protected, "preparation manifest lost its protected-file list")
        mismatch=[]
        for entry in protected:
            path=ROOT/entry["path"]
            if not path.is_file(): mismatch.append((entry["path"],"missing")); continue
            if hashlib.sha256(path.read_bytes()).hexdigest()!=entry["sha256"]:
                mismatch.append((entry["path"],"changed"))
        self.assertEqual(mismatch,[])
        self.assertEqual(len(protected),160)

    # 23 -- report reconciles with the CSVs
    def test_23_report_reconciles_with_csv(self):
        text=(ROOT/"reports"/"round_007"/"preparation_status.md").read_text(encoding="utf-8")
        self.assertIn("shared panel (10 = 8 substantive candidates + 2 negative controls)", text)
        for code in PCA_EXPECTED: self.assertIn(code, text)
        self.assertIn("Clovis historical panel (12)", text)
        for code in HCA_EXPECTED: self.assertIn(code, text)
        self.assertIn("PLS 6 and PLS 7 ARE required in every pathway", text)
        self.assertIn("evidence-identical B alias", text)
        self.assertIn("UNCAPPED by user instruction", text)
        req=rd("program_requirements.csv"); ce=rd("course_evidence.csv")
        self.assertEqual(len(req),89)
        self.assertEqual(len(ce),79)
        # The preparation report is a point-in-time snapshot of the ledger
        # base recorded when preparation ran; it must reconcile to that value,
        # not to a live ledger that paid execution is still appending to.
        manifest=json.loads((RUNNER.DEFAULT_OUT/"run_manifest.json").read_text(encoding="utf-8"))
        base=(manifest.get("preparation") or manifest).get("api_project_spend_base_usd")
        self.assertIsNotNone(base, "preparation manifest lost its ledger base")
        self.assertIn(f"${float(base):.6f}", text)

    # 24 -- sample A/B/C prompts are saved and differ as specified
    def test_24_sample_prompts_saved(self):
        sample_dir=RUNNER.DEFAULT_OUT/"sample_prompts"
        for pid in self.data["panels"]:
            soc=self.data["panels"][pid][0]["onetsoc_code"]
            sample_dir.mkdir(parents=True, exist_ok=True)
            texts={}
            for cond in "ABC":
                body=json.loads(RUNNER.task_packet_path(self.out,pid,soc,cond).read_text(encoding="utf-8"))
                rendered="\n\n".join(f"[{m['role']}]\n{m['content']}" for m in body["messages"])
                texts[cond]=rendered
                (sample_dir/f"{pid}_{cond}.txt").write_text(rendered, encoding="utf-8")
            self.assertNotEqual(texts["A"], texts["B"])
            self.assertIn("OFFICIAL PROGRAM DESCRIPTION (context only", texts["B"])
            self.assertNotIn("OFFICIAL PROGRAM DESCRIPTION", texts["A"])
            if self.data["courses"].get(pid):
                self.assertNotEqual(texts["B"], texts["C"])
                self.assertIn("TASK-SPECIFIC VERIFIED COURSE DESCRIPTION EXCERPTS", texts["C"])
            else:
                self.assertEqual(texts["B"], texts["C"])
            for cond in "ABC":
                self.assertNotIn("sk-", texts[cond])
                self.assertNotIn("OPENROUTER", texts[cond])

    # 25 -- the judging script really executes end-to-end with a mocked model
    def test_26_schema_program_token_and_denominator_repair(self):
        """The frozen schema offers `<EH|PCA>`; identity is pinned by SOC.
        An incomplete denominator triggers exactly one explicit repair call."""
        pid="REEDLEY_19456"; soc="37-2021.00"
        tasks=self.data["tasks"][pid][soc]
        ids=[str(t["task_id"]) for t in tasks]
        # 1) schema placeholder token accepted for a non-PCA Round 7 program
        good={"program_id":"PCA","soc":soc,"items":[
            {"item_type":"task","item_id":tid,
             "stage1":{"evidence_source":"plo","task_action":"apply","task_object":"o",
                       "task_purpose":"p","essential_requirements":[{"id":"R1","text":"r","kind":"mandatory_action"}],
                       "plo_action":"apply","plo_object":"o","plo_context":"c","supporting_plo_ids":[],
                       "evidence_specificity":"none","evidence_quote":"","plo_missing":"m"},
             "stage2":{"principal_action_alignment":"unsupported","object_alignment":"unsupported",
                       "context_alignment":"unspecified","essential_requirements_supported":[],
                       "essential_requirements_missing":["R1"],"cross_domain_transfer":"no",
                       "proposed_classification":"none","explanation":"x"}} for tid in ids]}
        self.assertEqual(RUNNER.validate_task(self.aoc, good, pid, soc, tasks,
                           self.data["plos"][pid], {}, "A"), [])
        self.assertEqual(good["items"][0]["responded_program_id"], "PCA")
        # an unoffered token must still be rejected
        bad=dict(good); bad["program_id"]="MADERA_43705"
        with self.assertRaises(ValueError):
            RUNNER.validate_task(self.aoc, bad, pid, soc, tasks, self.data["plos"][pid], {}, "A")
        # 2) denominator repair path: first response drops Tasks, second is complete
        with tempfile.TemporaryDirectory() as td:
            out=Path(td); seen=[]
            first=json.dumps({"program_id":pid,"soc":soc,
                              "items":good["items"][:max(1,len(ids)-1)]})
            second=json.dumps({"program_id":pid,"soc":soc,"items":good["items"]})
            class FakeClient:
                RUN_LABEL=""
                def chat(self, model, messages, budget, **kw):
                    seen.append(kw.get("cache_salt"))
                    content = first if len(seen)==1 else second
                    return {"model":model,"content":content,"response_id":f"r{len(seen)}",
                            "usage":{"prompt_tokens":5,"completion_tokens":5,
                                     "completion_tokens_details":{"reasoning_tokens":0}},
                            "cost_usd":0.01,"cache_hit":False,"latency_s":0.0}
            def validator(parsed):
                if {str(i.get("item_id")) for i in parsed["items"]} != set(ids):
                    raise ValueError("response is not the exact complete fixed Task denominator")
                return []
            res,parsed=RUNNER.call_one(FakeClient(), None, out,
                [{"role":"user","content":"packet"}], validator,
                pid=pid, soc=soc, condition="A", request_kind="task",
                max_tokens=100, packet_sha="x", expected_ids=ids)
            self.assertEqual(len(seen),2,"expected one repair request")
            self.assertEqual(seen[0], f"run_007|task|{pid}|{soc}|A|draw1")
            self.assertEqual(seen[1], f"run_007|task|{pid}|{soc}|A|draw1|repair1")
            self.assertEqual(len(parsed["items"]),len(ids))
            events=[json.loads(x) for x in (out/"call_events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
            self.assertEqual([e["repair_attempt"] for e in events],[0,1])
            # a second failure must NOT loop forever
            class AlwaysBad(FakeClient):
                def chat(self,*a,**kw):
                    seen.append(kw.get("cache_salt"))
                    return {"model":"m","content":first,"response_id":"rb",
                            "usage":{"prompt_tokens":1,"completion_tokens":1,
                                     "completion_tokens_details":{"reasoning_tokens":0}},
                            "cost_usd":0.0,"cache_hit":False,"latency_s":0.0}
            with self.assertRaises(ValueError):
                RUNNER.call_one(AlwaysBad(), None, out, [{"role":"user","content":"p"}],
                    validator, pid=pid, soc=soc, condition="A", request_kind="task",
                    max_tokens=100, packet_sha="x", expected_ids=ids)

    def test_25_mocked_execute_runtime(self):
        ledger=ROOT/"cache"/"api_usage.jsonl"
        before=hashlib.sha256(ledger.read_bytes()).hexdigest()
        calls={"task":0,"relevance":0}

        def fake_call_one(client, budget, out, messages, validator, *, pid, soc, condition,
                          request_kind, max_tokens, packet_sha, expected_ids=None):
            calls[request_kind]=calls.get(request_kind,0)+1
            if request_kind=="task":
                tasks=self.data["tasks"][pid][soc]
                parsed=self._synthetic(tasks, source=None, label="none")
                parsed["program_id"]=RUNNER._legacy_program_id(pid); parsed["soc"]=soc
            else:
                plo0=self.data["plos"][pid][0]
                parsed={"program_id":pid,"soc":soc,
                        "relevance_classification":"moderate_relevance",
                        "source_ids":[plo0["objective_id"]],"evidence_quote":plo0["text"],
                        "rationale":"mocked preflight response","relevance_gap":"none"}
            errors=validator(parsed)
            if errors: raise ValueError("mock validation failed: "+str(errors[:3]))
            result={"model":RUNNER.CHAT_MODEL,"provider":"mock","response_id":f"mock-{pid}-{soc}-{condition}",
                    "usage":{"prompt_tokens":10,"completion_tokens":10,"completion_tokens_details":{"reasoning_tokens":0}},
                    "cost_usd":0.0,"cache_hit":False,"latency_s":0.0,"content":json.dumps(parsed)}
            RUNNER.append_jsonl(Path(out)/"call_events.jsonl",
                {"ts":"2026-11-05T00:00:00Z","run":RUNNER.RUN,"request_kind":request_kind,
                 "program_id":pid,"onetsoc_code":soc,"condition":condition,"endpoint":"chat/completions",
                 "model":result["model"],"provider":"mock","response_id":result["response_id"],
                 "prompt_tokens":10,"completion_tokens":10,"reasoning_tokens":0,
                 "actual_incremental_cost_usd":0.0,"provider_reported_or_reference_cost_usd":0.0,
                 "latency_s":0.0,"cache_hit":False,"cache_key":None,"packet_sha256":packet_sha})
            return result, parsed

        class DummyClient:
            RUN_LABEL=""
            def init_credentials(self,*a,**k): return None
            def Budget(self,*a,**k): return None

        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
            out=Path(td)
            for name in ["program_profiles.csv","program_learning_objectives.csv","program_descriptions.csv",
                         "program_requirements.csv","course_evidence.csv","fixed_soc_panels.csv",
                         "task_denominators.csv","occupation_summaries.csv"]:
                (out/name).write_bytes((RUNNER.DEFAULT_OUT/name).read_bytes())
            original_call, original_load = RUNNER.call_one, RUNNER.load_module
            def fake_load(name, path, *a, **k):
                # Only the API client is stubbed; the frozen Round 6.3
                # evaluator must still load for real.
                return DummyClient() if "openrouter_client" in str(path) else original_load(name, path, *a, **k)
            RUNNER.call_one, RUNNER.load_module = fake_call_one, fake_load
            had_client = "openrouter_client" in sys.modules
            saved_client = sys.modules.get("openrouter_client")
            try:
                rc=RUNNER.main(["--execute","--out",td])
            finally:
                RUNNER.call_one, RUNNER.load_module = original_call, original_load
                if had_client:
                    sys.modules["openrouter_client"] = saved_client
                else:
                    sys.modules.pop("openrouter_client", None)
            if rc != 0:
                detail = (out/"validation_failures.json").read_text(encoding="utf-8")[:2500] \
                    if (out/"validation_failures.json").is_file() else "no validation_failures.json"
                self.fail(f"runner returned {rc}; {detail}")
            self.assertGreater(calls["task"],0)
            self.assertGreater(calls["relevance"],0)
            rows=list(csv.DictReader((out/"task_judgments_by_condition.csv").open(encoding="utf-8",newline="")))
            conds=collections.Counter((r["program_id"],r["condition"]) for r in rows)
            for pid in self.data["panels"]:
                n=sum(1 for r in self.data["panels"][pid] for _ in [0])
                ntasks=sum(len(self.data["tasks"][pid][r["onetsoc_code"]]) for r in self.data["panels"][pid])
                for cond in "ABC":
                    self.assertEqual(conds[(pid,cond)], ntasks, f"{pid}/{cond} row count")
            cov=list(csv.DictReader((out/"task_coverage_by_condition.csv").open(encoding="utf-8",newline="")))
            self.assertEqual(len(cov), 3*32)
            # Madera C must be an explicit alias, never an independent condition
            madera_c=[r for r in rows if r["program_id"]=="MADERA_43705" and r["condition"]=="C"]
            self.assertTrue(madera_c)
            self.assertTrue(all(r["c_evidence_status"].startswith("alias_of_B") for r in madera_c))
            self.assertTrue(all(r["curriculum_augmentation"]=="not_evaluable_from_verified_supplementary_evidence" for r in madera_c))
            for r in rows:
                self.assertEqual(r["credit"], str(CORE.CREDIT[r["validated_classification"]]))
            plan=list(csv.DictReader((out/"api_call_plan.csv").open(encoding="utf-8-sig",newline="")))
            self.assertTrue(all(r["planned_api_call"]=="N" for r in plan if r["condition"]=="C" and r["program_id"]=="MADERA_43705"))
            self.assertTrue((out/"api_usage.csv").is_file())
            self.assertEqual(hashlib.sha256(ledger.read_bytes()).hexdigest(),before,"mocked run must not bill the ledger")


if __name__=='__main__': unittest.main(verbosity=2)
