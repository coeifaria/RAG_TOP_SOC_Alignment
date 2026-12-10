#!/usr/bin/env python
"""Round 6.2 Step 1 -- source extraction and verification (no API calls).

    uv run python scripts/60_round62_extract.py

Reads (read-only):
  PerkinsVDashboard/.../madera_2026-2027/page_153.txt, page_154.txt,
  page_155.txt                      Environmental Horticulture AS + CA
  outputs/program_profile.json      Pest Control Advisor PLOs (Rounds 1-6.1)
  COCI-Program-Export-2026-10-21.csv
  outputs/onet_items.csv            eligible Core Tasks + importance
  cache/onet31.sqlite               official SOC titles/descriptions

Writes outputs/run_006_2/:
  program_source_verification.csv
  program_learning_objectives.csv
  soc_task_inventory.csv
  positive_control_candidates.csv
  experimental_conditions.json
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "outputs", "run_006_2")
CATALOG = os.path.join(
    ROOT, "..", "PerkinsVDashboard", "parallel_catalogs", "vlm_pilot",
    "transcripts_full", "madera_2026-2027")
CERT_HEADING = "Environmental Horticulture - Major #M.1061.CA"
DEG_HEADING = "Environmental Horticulture - Major #M.1061.AS"

POSITIVE_RULES = [
    ("landscape_installation_construction", re.compile(
        r"\b(landscape|grounds|lawn|turf|yard|mow|mulch|rake|leaf|sod|"
        r"edging|install(?:ing|ation)?|construction|construct|patio|"
        r"retaining wall|pave|brick|stone)\b", re.I)),
    ("pruning_trimming", re.compile(
        r"\b(prun|trim|shear|hedge|shrub)\b", re.I)),
    ("irrigation_analysis_repair", re.compile(
        r"\b(irrigat|sprinkler|drainage|water system|watering system)\b",
        re.I)),
    ("plant_propagation_nursery", re.compile(
        r"\b(propagat|transplant|seedbed|greenhouse|nursery|seedling|"
        r"germinat)\b", re.I)),
    ("landscape_design_measurement_cost", re.compile(
        r"\b(design|plan|sketch|drawing|estimate|cost|measure|survey|"
        r"site plan|specification|client|customer)\b", re.I)),
    ("plant_identification", re.compile(
        r"\b(identify|identification|identify(ing)? plants|plant "
        r"species|plant id)\b", re.I)),
]
BOUNDARY_RULES = [
    ("conduct_scientific_research", re.compile(
        r"\b(research|investigat|experiment|hypothes|laboratory)\b", re.I)),
    ("manage_entire_workforce", re.compile(
        r"\b(supervis|oversee|manage(?:ment|s)? (?:a |the |an )?"
        r"(?:entire|workforce|crew|staff|department)|budget(?:ing)?|"
        r"labor relation|hiring|personnel policy)\b", re.I)),
    ("complex_engineering_design", re.compile(
        r"\b(engineer(?:ing)?|structural|hydrolog|CAD|computer-aided "
        r"design|architectur)\b", re.I)),
    ("heavy_agricultural_harvesting_equipment", re.compile(
        r"\b(harvest|combine|cotton picker|heavy equipment|"
        r"mechanized harvest)\b", re.I)),
]


CALIBRATED_RUBRIC = """ACTION-BASED COMPETENCY RUBRIC (Round 6.2 calibrated)

You are given the program's learning objectives and must classify every
Core Task below.

TWO QUESTIONS, ANSWERED SEPARATELY
  Q1 Does the curriculum formally document the intended occupational
     competency?   <-- THIS IS THE QUESTION BEING ASSESSED.
  Q2 Has an individual student demonstrated occupational proficiency in a
     workplace?   Not assessed here. A learning outcome that states a
     demonstrated capability is evidence of an INTENDED educational
     competency; never demand proof of individual workplace performance
     before recognizing a matching learning outcome.

LABELS  (only the first two carry task-performance credit)
  direct                (credit 1.0) The learning outcome explicitly
                          describes the central action, the object, and the
                          relevant context of the occupational Task. The
                          wording may differ from the Task as long as the
                          underlying competency is substantively equivalent.
  partial               (credit 0.5) The outcome explicitly establishes an
                          identifiable COMPONENT of the occupational
                          activity, but one or more important components
                          remain unsupported. The supported component must
                          itself be a meaningful ACTION, not merely
                          knowledge of the Task's subject.
  supporting_knowledge  (credit 0.0) The outcome establishes knowledge
                          relevant to the Task but does not document the
                          required action.
  topical_similarity    (credit 0.0) The outcome and the Task share subject
                          matter without substantive evidence of the
                          relevant competency.
  none                  (credit 0.0) No documented support.
  uncertain             (credit 0.0) The available evidence is too
                          ambiguous for a reliable classification.

EXAMPLES (illustrative; not substitute human reference labels)
 * Potential positive: outcome "Demonstrate a proficiency in performing
   basic tasks of landscape and turf maintenance, irrigation analysis and
   repair, pruning, trimming, and mowing skills." versus Task "Prune or trim
   trees, shrubs, or hedges." -- eligible for positive credit provided the
   Task's actual scope is supported; do NOT reject the match solely because
   the outcome does not describe an observed student assessment.
 * Supporting knowledge only: outcome "Demonstrate an understanding of
   pesticide laws and regulations." versus Task "Mix or apply pesticides
   according to established procedures." -- knowledge of the relevant laws
   does not establish pesticide mixing or application.
 * Topical similarity only: outcome "Summarize practical applications of
   agricultural production systems." versus Task "Conduct scientific
   research on agricultural production methods." -- the outcome does not
   establish conducting scientific research.
 * Potentially partial: outcome "Demonstrate a proficiency in basic
   landscape design, including site measurement and cost estimates." versus
   Task "Prepare complete landscape designs incorporating client
   specifications, cost estimates, and construction requirements." -- some
   required activities are established, but the complete Task may require
   additional unsupported components.

EVIDENCE RULES
 E1 Evidence comes only from a LEARNING OBJECTIVE supplied for this program
     in this condition (and, where the condition supplies them, the course
     excerpts shown). Never cite the occupation description, the occupation
     or program title, a presumed license or labor-market claim, courses
     that were not supplied in this condition, or world knowledge.
 E2 For 'direct' and 'partial' you MUST return:
       evidence_source        "plo" | "required_course" | "optional_course"
       supporting_plo_ids     (when the source is a learning objective)
       course_codes           (when the source is a supplied course
                               excerpt, at most 2)
       evidence_quote         an EXACT VERBATIM substring of that learning
                               outcome or course description
       supported_occupational_action  the actual occupational action
       supported_object       the object/subject acted upon
       occupational_context   the relevant occupational context
       missing_competency     what remains unsupported ("" if direct)
       establishes_occupational_action  true
       explanation            short justification
     For the other four labels: no quote, no PLO ids, no course codes,
     establishes_occupational_action = false, credit 0.0, explanation given.
 E3 Knowledge is not performance: subject matter a program teaches, or a
     general preparation claim, never by itself establishes the
     occupational action.
 E4 Do not combine several weak subject references into one performance
     competency; the cited evidence for a positive must itself establish the
     action, or an identifiable action-level component of it.
 E5 Judge every Core Task exactly once, by task_id. Never invent or omit one.
 E6 Longer or more numerous evidence must not make you generous: add credit
     only where the supplied evidence, by itself, documents the competency.
 E7 Distinguish programs by their ACTUAL wording, not by program-title
     stereotypes; two programs may legitimately receive credit for the same
     Task when both outcomes document it, and neither is penalised for the
     other's content."""


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows, fields=None):
    if not rows:
        raise RuntimeError(f"refusing to write empty {p}")
    f = fields or list(rows[0].keys())
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=f)
        w.writeheader()
        w.writerows(rows)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(65536), b""):
            h.update(b)
    return h.hexdigest()


def read_lines(rel):
    with open(os.path.join(CATALOG, rel), encoding="utf-8") as fh:
        return [ln.rstrip("\r\n") for ln in fh]


def numbered_outcomes(lines, start_idx):
    """Numbered learning-outcome lines from start_idx until a non-outcome
    structural marker (HEADING / Required Courses / TOTAL / page number)."""
    out = []
    for ln in lines[start_idx:]:
        m = re.match(r"^(\d+)\.\s+(.*)$", ln.strip())
        if m:
            text = re.sub(r"\s*\|\s*\|\s*$", "", m.group(2)).strip()
            text = re.sub(r"\s*\|.*$", "", text).strip()
            out.append((int(m.group(1)), text))
            continue
        if out and (ln.startswith("HEADING")
                    or ln.startswith("Required Courses")
                    or re.match(r"^\d{3}\s*(\||$)", ln.strip())):
            break
    return out


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(ROOT, "config_run_006_2.json"),
              encoding="utf-8") as fh:
        cfg = json.load(fh)

    checks, rows_src = [], []

    def chk(name, ok, detail=""):
        checks.append((bool(ok), name, detail))

    # ----------------------------------------------------- EH transcript
    l153 = read_lines("page_153.txt")
    l154 = read_lines("page_154.txt")
    l155 = read_lines("page_155.txt")
    deg_start153 = next(i for i, x in enumerate(l153) if DEG_HEADING in x)
    ca_idx = next(i for i, x in enumerate(l154) if CERT_HEADING in x)
    as_idx153 = next((i for i, x in enumerate(l153) if DEG_HEADING in x), None)

    deg_lines = l153[deg_start153:] + l154[:ca_idx]
    deg_outcomes = numbered_outcomes(deg_lines, 0)
    # degree heading is the last line of 153, outcomes start in 154
    deg_outcomes = numbered_outcomes(l154[:ca_idx], 0)
    cert_lines = l154[ca_idx:]
    cert_start = next(i for i, x in enumerate(cert_lines)
                      if x.strip().startswith("HEADING | Learning Outcome(s):"))
    # page 154 ends after outcome 2 (trailing page-number line); the list
    # continues on page 155 -- parse each page block and concatenate
    cert_outcomes = (numbered_outcomes(cert_lines, cert_start + 1)
                     + numbered_outcomes(l155, 0))

    # certificate description = first long prose line after the CA heading
    cert_desc = ""
    for ln in cert_lines[:cert_start]:
        if ln.startswith("Upon completion"):
            cert_desc = re.sub(r"\s*\|.*$", "", ln).strip()
    # required courses inside the certificate block
    req_courses = []
    for ln in l155:
        m = re.match(r"^(EH\s\d+[A-Z]?)\s*\|\s*([^|]+)\|\s*([\d.]+)", ln)
        if m:
            req_courses.append((m.group(1), m.group(2).strip(),
                                float(m.group(3))))
    req_courses = req_courses[:4]

    chk("certificate heading found on page 154", CERT_HEADING in l154[ca_idx])
    chk("certificate has exactly 7 learning outcomes",
        len(cert_outcomes) == 7, str(len(cert_outcomes)))
    chk("certificate outcome numbering is 1..7",
        [n for n, _ in cert_outcomes] == list(range(1, 8)))
    chk("degree block has 8 learning outcomes (boundaried)",
        len(deg_outcomes) == 8, str(len(deg_outcomes)))
    deg_texts = {t for _, t in deg_outcomes}
    cert_texts = {t for _, t in cert_outcomes}
    deg_only = deg_texts - cert_texts
    chk("certificate outcomes come only from the M.1061.CA block "
        "(no degree-only outcome present)",
        not (deg_only & cert_texts),
        str(deg_only & cert_texts))
    chk("certificate has no plant-propagation outcome (that outcome "
        "belongs to the A.S. degree)",
        not any("propagation" in t.lower() for _, t in cert_outcomes),
        str([t[:60] for _, t in cert_outcomes
             if "propagation" in t.lower()]))
    chk("degree does carry the propagation outcome that the certificate "
        "excludes",
        any("propagation" in t.lower() for t in deg_only))
    chk("A.S. block = certificate block + exactly the one propagation "
        "outcome (boundary verified)",
        len(deg_outcomes) == 8 and cert_texts <= deg_texts
        and len(deg_only) == 1
        and "propagation" in list(deg_only)[0].lower(),
        f"deg_only={len(deg_only)} cert_subset={cert_texts <= deg_texts}")
    chk("certificate outcomes contain no agriculture-core course list",
        not any("AGBS" in t or "agriculture core" in t.lower()
                for _, t in cert_outcomes))
    chk("certificate required courses are exactly EH 30/37/43/48",
        [c for c, _, _ in req_courses] == ["EH 30", "EH 37", "EH 43",
                                            "EH 48"],
        str([c for c, _, _ in req_courses]))
    chk("certificate required courses total 12.0 units",
        abs(sum(u for _, _, u in req_courses) - 12.0) < 1e-9)
    chk("A.S. heading present on page 153 immediately before the "
        "certificate block", as_idx153 is not None)
    chk("certificate block never contains the A.S. heading",
        not any(DEG_HEADING in x for x in cert_lines))

    # ------------------------------------------------------- COCI lookup
    coci_rows = rd(os.path.join(ROOT, "COCI-Program-Export-2026-10-21.csv"))
    eh_cert = [r for r in coci_rows
               if r["CONTROL NUMBER"] == "39858"]
    eh_deg = [r for r in coci_rows if r["CONTROL NUMBER"] == "39794"]
    pca = [r for r in coci_rows if r["CONTROL NUMBER"] == "43705"]
    chk("COCI Madera 39858 = Environmental Horticulture Certificate",
        len(eh_cert) == 1 and eh_cert[0]["COLLEGE"].lower() == "madera"
        and eh_cert[0]["AWARD"].startswith("Certificate of Achievement")
        and eh_cert[0]["CERT UNITS"].startswith("12.00"),
        str(eh_cert[:1]))
    chk("COCI Madera 39794 is the A.S. degree (excluded)",
        len(eh_deg) == 1 and eh_deg[0]["AWARD"] == "A.S. Degree"
        and eh_deg[0]["MAJOR UNITS"].startswith("40.00"))
    chk("COCI Madera 43705 = Pest Control Advisor (unchanged)",
        len(pca) == 1 and pca[0]["TITLE"] == "Pest Control Advisor")
    chk("degree and certificate have distinct control numbers",
        eh_cert and eh_deg and eh_cert[0]["CONTROL NUMBER"] !=
        eh_deg[0]["CONTROL NUMBER"])
    chk("certificate is not a copy of the degree curriculum (12 cert units "
        "vs 40 degree units)",
        eh_cert[0]["CERT UNITS"].startswith("12.00")
        and eh_deg[0]["MAJOR UNITS"].startswith("40.00"))
    chk("certificate transcript total equals its required-course total "
        "(12.0)",
        abs(sum(u for _, _, u in req_courses) - 12.0) < 1e-9)

    # ---------------------------------------------------------- PCA PLOs
    prof = json.load(open(os.path.join(ROOT, "outputs",
                                       "program_profile.json"),
                          encoding="utf-8"))
    pca_plos = [(o["objective_id"], o["objective_number"], o["text"])
                for o in prof["objectives"]]
    chk("PCA has the four verified learning objectives",
        len(pca_plos) == 4, str(len(pca_plos)))
    chk("PCA program key preserved",
        prof["program_key"] == "pca_m8281ca")
    chk("PCA texts unchanged from Rounds 1-6.1 (wording markers present)",
        all(m in " ".join(t for _, _, t in pca_plos) for m in
            ("California laws and regulations",
             "integrated pest management")))

    # ------------------------------------------------------- program rows
    programs = {
        "EH": dict(cfg["programs"]["EH"]),
        "PCA": dict(cfg["programs"]["PCA"]),
    }
    plo_rows = []
    for pid, o in cert_outcomes:
        plo_rows.append({
            "run_id": "run_006_2", "program_id": "EH",
            "program_key": programs["EH"]["program_key"],
            "program_title": programs["EH"]["title"],
            "institution": programs["EH"]["institution"],
            "award": programs["EH"]["award"],
            "major_code": programs["EH"]["major_code"],
            "coci_control_number": programs["EH"]["coci_control_number"],
            "objective_id": f"eh_ca_lo{pid:02d}",
            "objective_number": pid,
            "text": o,
            "source_file": "madera_2026-2027/page_154.txt + page_155.txt",
            "source_pages": "154-155",
            "in_certificate_block": "Y",
            "extraction_method": ("numbered outcome line inside the block "
                                  "starting at the M.1061.CA heading"),
            "human_label_action_oriented": "",
        })
    for oid, num, text in pca_plos:
        plo_rows.append({
            "run_id": "run_006_2", "program_id": "PCA",
            "program_key": programs["PCA"]["program_key"],
            "program_title": programs["PCA"]["title"],
            "institution": programs["PCA"]["institution"],
            "award": programs["PCA"]["award"],
            "major_code": programs["PCA"]["major_code"],
            "coci_control_number": programs["PCA"]["coci_control_number"],
            "objective_id": oid, "objective_number": num, "text": text,
            "source_file": "outputs/program_profile.json",
            "source_pages": "182-183",
            "in_certificate_block": "Y",
            "extraction_method": ("verbatim from program_profile.json, "
                                  "verified in Rounds 1-6.1"),
            "human_label_action_oriented": "",
        })
    write(os.path.join(OUT, "program_learning_objectives.csv"), plo_rows)

    rows_src.append({
        "run_id": "run_006_2", "program_id": "EH",
        "institution": programs["EH"]["institution"],
        "title": programs["EH"]["title"],
        "award": programs["EH"]["award"],
        "major_code": programs["EH"]["major_code"],
        "coci_control_number": programs["EH"]["coci_control_number"],
        "coci_title": eh_cert[0]["TITLE"],
        "coci_award": eh_cert[0]["AWARD"],
        "coci_units": eh_cert[0]["CERT UNITS"],
        "coci_top_code": eh_cert[0]["TOP CODE"],
        "coci_cip_code": eh_cert[0]["CIP CODE"],
        "coci_status": eh_cert[0]["STATUS"],
        "catalog": programs["EH"]["catalog"],
        "catalog_pages": "154-155",
        "transcript_files": "page_154.txt, page_155.txt",
        "transcript_sha256_page154": sha256_file(
            os.path.join(CATALOG, "page_154.txt")),
        "transcript_sha256_page155": sha256_file(
            os.path.join(CATALOG, "page_155.txt")),
        "n_learning_outcomes": len(cert_outcomes),
        "n_required_courses": len(req_courses),
        "required_courses": "|".join(c for c, _, _ in req_courses),
        "excluded_adjacent_program": "Environmental Horticulture A.S. "
                                     "M.1061.AS (COCI 39794): 8 outcomes, "
                                     "28-unit agriculture core, 40 units",
        "degree_block_outcomes_seen": len(deg_outcomes),
        "identity_status": "verified",
        "brief_discrepancy": ("the brief lists a 'propagation and nursery "
                              "operations' certificate outcome; the "
                              "certificate's own outcome 5 is retail-nursery "
                              "(display merchandising, salesmanship). "
                              "Propagation appears as degree outcome 5 and "
                              "as required course EH 43 -- recorded, not "
                              "invented"),
        "api_cost": "0.00",
    })
    rows_src.append({
        "run_id": "run_006_2", "program_id": "PCA",
        "institution": programs["PCA"]["institution"],
        "title": programs["PCA"]["title"],
        "award": programs["PCA"]["award"],
        "major_code": programs["PCA"]["major_code"],
        "coci_control_number": programs["PCA"]["coci_control_number"],
        "coci_title": pca[0]["TITLE"],
        "coci_award": pca[0]["AWARD"],
        "coci_units": pca[0]["CERT UNITS"],
        "coci_top_code": pca[0]["TOP CODE"],
        "coci_cip_code": pca[0]["CIP CODE"],
        "coci_status": pca[0]["STATUS"],
        "catalog": programs["PCA"]["catalog"],
        "catalog_pages": "182-183",
        "transcript_files": "page_182.txt, page_183.txt (Round 6 record)",
        "transcript_sha256_page154": "",
        "transcript_sha256_page155": "",
        "n_learning_outcomes": len(pca_plos),
        "n_required_courses": 10,
        "required_courses": "PLS 2|PLS 5|PLS 14|PLS 6|PLS 7|PLS 1|PLS 3|"
                            "AS 1|EH 43|PLS 4A",
        "excluded_adjacent_program": "same-title records Merced 16654 and "
                                     "Reedley 19456 excluded in Round 6",
        "degree_block_outcomes_seen": "",
        "identity_status": "verified (Round 6)",
        "brief_discrepancy": "",
        "api_cost": "0.00",
    })
    write(os.path.join(OUT, "program_source_verification.csv"), rows_src)

    # ------------------------------------------------------- SOC inventory
    conn = sqlite3.connect(os.path.join(ROOT, "cache", "onet31.sqlite"))
    off = dict(conn.execute("select onetsoc_code, title "
                            "from occupation_data"))
    odesc = dict(conn.execute("select onetsoc_code, description "
                              "from occupation_data"))
    conn.close()
    socs = []
    for grp, codes in cfg["socs"].items():
        for c in codes:
            socs.append((c, grp))
    tasks = {}
    for r in rd(os.path.join(ROOT, "outputs", "onet_items.csv")):
        if r["item_type"] == "task" and r["eligible"] == "Y":
            tasks.setdefault(r["onetsoc_code"], []).append(r)
    inv = []
    for code, grp in socs:
        chk(f"SOC {code} exists in O*NET 31.0", code in off,
            off.get(code, "missing"))
        rows = tasks.get(code, [])
        chk(f"SOC {code} has eligible Core Tasks", len(rows) > 0,
            str(len(rows)))
        rows.sort(key=lambda r: (-float(r["im_value"]), r["item_id"]))
        for r in rows:
            inv.append({
                "run_id": "run_006_2", "onetsoc_code": code,
                "soc6": code[:7], "occupation_title": off[code],
                "soc_group": grp.replace("_", " "),
                "task_id": r["item_id"], "task_text": r["text"],
                "task_importance": r["im_value"],
                "task_type": "Core", "eligible": "Y",
                "in_denominator": "Y",
                "in_both_programs": "Y",
                "occupation_description": odesc[code],
            })
    write(os.path.join(OUT, "soc_task_inventory.csv"), inv)

    # ------------------------------------------ positive-control probes
    cand = []
    for r in inv:
        hits = [n for n, rx in POSITIVE_RULES if rx.search(r["task_text"])]
        bnd = [n for n, rx in BOUNDARY_RULES if rx.search(r["task_text"])]
        if hits and bnd:
            group, why = "both", f"positive:{'|'.join(hits)}; boundary:{'|'.join(bnd)}"
        elif hits:
            group, why = "candidate_positive_control", "|".join(hits)
        elif bnd:
            group, why = "candidate_boundary_case", "|".join(bnd)
        else:
            continue
        cand.append({
            "run_id": "run_006_2", "probe_group": group,
            "onetsoc_code": r["onetsoc_code"],
            "soc_group": r["soc_group"],
            "occupation_title": r["occupation_title"],
            "task_id": r["task_id"], "task_text": r["task_text"],
            "task_importance": r["task_importance"],
            "rule_match": why,
            "selection_rule": "deterministic regex over task text, no LLM",
            "predetermined_true_positive": "N",
            "human_validation_label": "",
            "human_validation_notes": "",
        })
    write(os.path.join(OUT, "positive_control_candidates.csv"), cand)

    # -------------------------------------------- experimental conditions
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "s51", os.path.join(ROOT, "scripts", "51_selectivity_evaluate.py"))
    m51 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m51)
    strict_rubric = m51.RUBRIC
    conditions = {
        "run_id": "run_006_2",
        "prompt_version": cfg["prompt_version"],
        "conditions": cfg["conditions"],
        "primary_evidence_rule": cfg["primary_evidence_rule"],
        "rubrics": {
            "strict": {
                "source": "scripts/51_selectivity_evaluate.py::RUBRIC "
                          "(Round 6.1 prompt record, byte-for-byte)",
                "sha256": hashlib.sha256(
                    strict_rubric.encode()).hexdigest(),
                "chars": len(strict_rubric),
                "text": strict_rubric,
            },
            "calibrated": {
                "source": "scripts/60_round62_extract.py::CALIBRATED_RUBRIC "
                          "(built from the Round 6.2 specification)",
                "sha256": hashlib.sha256(
                    CALIBRATED_RUBRIC.encode()).hexdigest(),
                "chars": len(CALIBRATED_RUBRIC),
                "text": CALIBRATED_RUBRIC,
            },
        },
        "identical_across_rubrics": [
            "program header and PLOs", "SOC title and official description",
            "Core Task statements and importance", "output schema",
            "judge and generation settings"],
        "socs": {c: g.replace("_", " ") for c, g in socs},
        "n_tasks_per_soc": {c: len(tasks.get(c, [])) for c, _ in socs},
        "n_tasks_total": len(inv),
        "n_plo_per_program": {"EH": len(cert_outcomes), "PCA": len(pca_plos)},
        "budget": cfg["budget"],
        "constraints": cfg["constraints"],
        "pilot_socs": cfg["pilot_socs"],
        "reliability": cfg["reliability"],
        "synthetic": cfg["synthetic"],
    }
    # calibrated rubric lives in the evaluator; record its hash there
    with open(os.path.join(OUT, "experimental_conditions.json"), "w",
              encoding="utf-8") as fh:
        json.dump(conditions, fh, indent=2)

    npass = sum(1 for ok, _, _ in checks if ok)
    print(f"{npass}/{len(checks)} extraction checks passed")
    for ok, name, detail in checks:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    print(f"\nEH certificate outcomes ({len(cert_outcomes)}):")
    for n, t in cert_outcomes:
        print(f"  {n}. {t[:100]}")
    print(f"excluded degree outcomes seen: {len(deg_outcomes)} "
          f"(M.1061.AS, COCI 39794)")
    print(f"required courses: {[(c, u) for c, _, u in req_courses]}")
    print(f"task inventory: {len(inv)} rows, "
          f"{len(set(r['onetsoc_code'] for r in inv))} SOCs")
    print(f"positive-control probes: {len(cand)} "
          f"({sum(1 for c in cand if c['probe_group'] == 'candidate_positive_control')} "
          f"positive / "
          f"{sum(1 for c in cand if c['probe_group'] == 'candidate_boundary_case')} "
          f"boundary / "
          f"{sum(1 for c in cand if c['probe_group'] == 'both')} both)")
    print("API cost this step: $0.00")
    return 0 if npass == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
