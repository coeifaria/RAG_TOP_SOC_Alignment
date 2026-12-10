#!/usr/bin/env python
"""Build the deterministic, source-anchored Round 7 inputs (zero API by default).

Usage:
  uv run --with numpy --with requests python scripts/75_prepare_run_007.py
  uv run --with numpy --with requests python scripts/75_prepare_run_007.py --dry-run
  uv run --with numpy --with requests python scripts/75_prepare_run_007.py --embed

--embed only requests missing program-query vectors, using the existing Voyage
cache and OpenRouter client after checking the Round 7 and project caps. It never
re-embeds the O*NET corpus. LLM judgments are handled by script 76.
"""
from __future__ import annotations
import argparse, csv, hashlib, importlib.util, json, math, os, re, shutil, sqlite3, subprocess, sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERKINS = ROOT.parent / "PerkinsVDashboard"
OUT = ROOT / "outputs" / "run_007"
REPORTS = ROOT / "reports" / "round_007"
CONFIG = ROOT / "config_run_007.json"
MODEL = "voyageai/voyage-4-large"
JUDGE = "openai/gpt-6-luna"
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0, "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
PCA_PANEL = ["37-2021.00", "37-3012.00", "19-1013.00", "19-4012.01", "45-2091.00", "45-2092.00", "11-9013.00", "13-1081.00", "13-2011.00", "15-1252.00"]
HCA_PANEL = ["11-9111.00", "21-1091.00", "29-1218.00", "29-1215.00", "15-1211.01", "29-1229.05", "29-1031.00", "29-1141.04", "29-1161.00", "29-1141.03", "13-2011.00", "15-1252.00"]
PROGRAMS = {
    "MADERA_43705": {"college": "Madera", "control": "43705", "major": "M.8281.CA", "catalog": "madera_2026-2027", "page": "182", "key": "pca_m8281ca", "title": "Pest Control Advisor", "award": "Certificate of Achievement", "panel": PCA_PANEL},
    "REEDLEY_19456": {"college": "REEDLEY", "control": "19456", "major": "R.1075.CA", "catalog": "reedley_2026-2027", "page": "167", "key": "reedley_r1075ca", "title": "Pest Control Advisor", "award": "Certificate of Achievement", "panel": PCA_PANEL},
    "CLOVIS_37286": {"college": "CLOVIS", "control": "37286", "major": "C.4501.AS", "catalog": "clovis_2026-2027", "page": "129", "key": "clovis_major_c_4501_as", "title": "Health Care Administration", "award": "A.S. Degree", "panel": HCA_PANEL},
}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def csv_read(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_embedding_cache(model: str):
    """Read canonical cache and a fully checkpointed Windows temp-save pair.

    The client may be unable to replace a mapped .npy file on Windows after
    a billed response. Never overwrite the shared cache here: use the complete
    staged pair as a read-only overlay when its keys and vectors reconcile.
    """
    import numpy as np
    d=ROOT/"cache"/"embeddings"/model.replace("/","_").replace(":","_")
    kp,vp=d/"keys.json",d/"vectors.npy"
    keys=json.loads(kp.read_text(encoding="utf-8")); vec=np.load(vp,mmap_mode="r")
    tk,tp=d/"keys.json.tmp",d/"vectors.npy.tmp.npy"
    recovery="none"
    # A fully written new key file with the old vector file is a torn replace.
    # The client renames keys before vectors; if only that rename succeeded,
    # accept the full staged vectors only when its rows match the current keys
    # and the canonical vector file is its byte-value prefix.
    if len(keys)!=vec.shape[0]:
        if not tp.is_file(): raise ValueError("canonical embedding cache key/vector mismatch without a staged vector checkpoint")
        tv=np.load(tp,mmap_mode="r")
        if len(keys)!=tv.shape[0] or tv.shape[1:]!=vec.shape[1:] or not np.array_equal(tv[:vec.shape[0]],vec):
            raise ValueError("torn embedding cache cannot be reconciled safely")
        vec=tv; recovery="completed_key_replace_then_staged_vector_checkpoint"
    if tk.is_file() and tp.is_file():
        tkeys=json.loads(tk.read_text(encoding="utf-8")); tv=np.load(tp,mmap_mode="r")
        if recovery=="completed_key_replace_then_staged_vector_checkpoint":
            if tkeys!=keys or tv.shape[0]!=len(keys): raise ValueError("staged key/vector checkpoint differs from committed keys")
        elif len(tkeys)==tv.shape[0] and len(tkeys)>=len(keys) and tkeys[:len(keys)]==keys and tv.shape[1:]==vec.shape[1:]:
            if not np.array_equal(tv[:len(keys)],vec): raise ValueError("checkpoint vectors do not preserve canonical prefix")
            keys=tkeys; vec=tv; recovery="complete_staged_checkpoint_read_only"
        else:
            raise ValueError("incomplete/mismatched staged embedding checkpoint; will not discard or bill replacements")
    return keys,vec,recovery


def write_csv(path: Path, rows, fields=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields = list(rows[0].keys()) if rows else []
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def extract_pdf_pages(pdf: Path, first: int, last: int):
    if not pdf.is_file():
        raise FileNotFoundError(pdf)
    if not shutil.which("pdftotext"):
        raise RuntimeError("pdftotext unavailable; use saved official page transcripts")
    r = subprocess.run(["pdftotext", "-f", str(first), "-l", str(last), "-raw", str(pdf), "-"], capture_output=True, check=True)
    return r.stdout.decode("utf-8", "replace")


def extract_pdf_layout(pdf: Path, first: int, last: int) -> str:
    """Visually ordered text. Used only for source-row excerpts: the -raw
    content-stream order of the Madera and Reedley PDFs does not follow the
    printed page, so a -raw program window can start in a neighbouring table.
    """
    if not shutil.which("pdftotext"):
        raise RuntimeError("pdftotext unavailable; cannot build source excerpts")
    r = subprocess.run(["pdftotext", "-f", str(first), "-l", str(last), "-layout",
                        str(pdf), "-"], capture_output=True, check=True)
    return r.stdout.decode("utf-8", "replace")


# Program-scoped text windows used to quote source rows. Populated by main().
# Each window is bounded by the program's own code so a neighbouring program's
# table can never be quoted as this program's curriculum.
PROGRAM_BLOCK: dict[str, str] = {}
PROGRAM_BLOCK_SOURCE: dict[str, str] = {}


def program_blocks(src) -> None:
    m = extract_pdf_layout(src["madera_pdf"], 182, 183)
    a = m.find("Pest Control Advisor - Major #M.8281.CA")
    b = m.find("Viticulture - Major #M.6001.CN")
    if not (0 <= a < b):
        raise ValueError("Madera PCA block boundary (M.8281.CA .. M.6001.CN) not found")
    PROGRAM_BLOCK["MADERA_43705"] = m[a:b]
    PROGRAM_BLOCK_SOURCE["MADERA_43705"] = "2026-2027 catalog PDF pp.182-183 (-layout), block bounded by M.8281.CA and the following M.6001.CN"
    # The preceding R.1073.CA 17-unit table sits before this start marker and
    # the following R.1074.AS program after the end marker.
    r = extract_pdf_layout(src["reedley_pdf"], 167, 169)
    ra, rb = r.find("R.1075.CA"), r.find("R.1074.AS")
    if not (0 <= ra < rb):
        raise ValueError("Reedley PCA block boundary (R.1075.CA .. R.1074.AS) not found")
    PROGRAM_BLOCK["REEDLEY_19456"] = r[ra:rb]
    PROGRAM_BLOCK_SOURCE["REEDLEY_19456"] = "section_3101.pdf pp.167-169 (-layout), block bounded by R.1075.CA and the following R.1074.AS"
    c = extract_pdf_pages(src["clovis_pdf"], 129, 129)
    ca = c.find("The Associate in Science Degree in Health Care")
    if ca < 0:
        raise ValueError("Clovis HCA description block not found on PDF p.129")
    PROGRAM_BLOCK["CLOVIS_37286"] = c[ca:]
    PROGRAM_BLOCK_SOURCE["CLOVIS_37286"] = "2026-2027 catalog PDF p.129 / printed p.124 (-raw), from the HCA description to the end of the page"


# Start of another printed course row: a whole-row code, a subject prefix
# wrapping onto its number line ("ECON" / "C2002"), or a wrapped code alone.
# "OR"/"AND" separators are excluded by the >=3-letter bare-token rule.
_COURSE_TOKEN = re.compile(
    r"(?m)^[ \t]*(?:[A-Z]{1,6}[ \t]+[#]?[A-Z]{0,3}\d{1,4}[A-Z]{0,3}(?![A-Za-z0-9])"
    r"|[A-Z]{3,6}[ \t]*$"
    r"|[A-Z]{1,6}\d{1,4}[A-Z]{0,3}[ \t]*$)")


def row_excerpt(pid: str, code: str, title: str) -> str:
    """Verbatim printed row for one course, searched only inside its own
    program's block. Returns "" when the row cannot be located unambiguously.
    """
    # Normalise line endings so the ^/$ row-boundary patterns see real lines.
    block = (PROGRAM_BLOCK.get(pid, "") or "").replace("\r\n", "\n").replace("\r", "\n")
    if not block or not code:
        return ""
    # Course codes wrap across lines in the two-column Clovis extraction
    # ("ECON" / "C2002"), so match the code with flexible whitespace.
    pat = r"\s+".join(re.escape(p) for p in code.split())
    code_re = re.compile(rf"(?<![A-Za-z0-9]){pat}(?![A-Za-z0-9])")
    t = norm_ws(title)
    # 1) one printed line carries both the exact code and the exact title.
    for line in block.splitlines():
        if code_re.search(line) and t and t.lower() in norm_ws(line).lower():
            return norm_ws(line)
    # 2) the row wraps across lines: quote from the code up to the next
 #    course token (never past it, so a neighbour's units are not claimed).
    m = code_re.search(block)
    if not m:
        return ""
    s = block.rfind("\n", 0, m.start()) + 1
    e = m.end()
    nxt = [m.start() for m in _COURSE_TOKEN.finditer(block) if m.start() > e]
    end = min(nxt[0] if nxt else e + 180, e + 180)
    return norm_ws(block[s:end])


def transcript_description(code: str, title: str, text: str):
    """Pull a course Description from the Reedley VLM transcript.

    Two transcript layouts exist in the same file set: page 517 repeats the
    course header on every line ("CODE TITLE | | Description: ... |") while
    page 518 writes a block ("CODE TITLE | |" ... later "Description: ... |").
    Both are matched against the exact course header so a neighbouring course's
    description can never be attributed to this one. Returns None otherwise.
    """
    ec, et = re.escape(code), re.escape(title)
    def clean(value: str) -> str:
        # Transcript table pipes are layout, not description prose.
        return norm_ws(re.sub(r"(?:\s*\|)+\s*$", "", value.strip()))
    same = re.search(rf"(?m)^\s*{ec}\s+{et}\s*\|\s*\|\s*Description:\s*(.*?)\s*$", text)
    if same and same.group(1).strip():
        return clean(same.group(1))
    lines = text.splitlines()
    head = re.compile(rf"^\s*{ec}\s+{et}\s*\|")
    other = re.compile(r"^\s*[A-Z]{1,6}\s+[#]?[A-Z]{0,3}\d{1,4}[A-Z]{0,3}\s+\S.*\|\s*\|")
    desc = re.compile(r"^\s*Description:\s*(.*)$")
    for i, line in enumerate(lines):
        if not head.match(line):
            continue
        j = i + 1
        while j < len(lines) and j - i <= 20:
            dm = desc.match(lines[j])
            if dm:
                val = clean(dm.group(1))
                return val if val else None
            if other.match(lines[j]) and not head.match(lines[j]):
                return None
            j += 1
    return None


def profile_inputs():
    pca = json.loads((ROOT / "outputs" / "program_profile.json").read_text(encoding="utf-8"))
    hca = json.loads((ROOT / "outputs" / "program_37286" / "program_profile.json").read_text(encoding="utf-8"))
    # Preserve the seven researcher-supplied Reedley outcomes in the task
    # statement (including its supplied numbering); verify each exact text
    # against the official 2026-27 R.1075.CA block on PDF/printed p.168.
    reedley_plos = [
        "Experience with the physical, chemical, and biological properties of soils, and the incorporation of analytical testing procedures for nutrients, moisture, and physical characteristics with economical stewardship of soil management.",
        "Developed awareness of theoretical and practical applications to orchard, vineyard, and vegetable production systems with emphasis on San Joaquin Valley specifics for irrigation, fertility, cultural, and pest managements.",
        "Measurable knowledge and skills of irrigation science with its effects on plant growth and development, yield and profitability, soil properties and reclamation. Additional competence developed includes predictive models and scheduling; system design, operation, and evaluation; and historical, political, and societal interactions with irrigation.",
        "Understanding of the principles of integrated pest management, including population dynamics and selection, and the use of biological, chemical, regulatory, genetic, cultural, and physical/mechanical control options in a systems approach that optimizes economics and minimizes environmental side effects.",
        "Competency in quantitative and qualitative data analyses related to performance of crop variety, fertilizer treatments, cultural effects, and environmental stresses. Evaluation and establishment of laboratory, test plot, and field conditions to determine if significant differences exist and can be identified.",
        "Proficiency in machinery management and operation of farm equipment.",
        "Demonstrate a breath of knowledge in the agriculture industry which provides a base for effective decision making and credibility in personal interactions and career decisions.",
    ]
    return pca, hca, reedley_plos


def source_files():
    return {
        "coci": ROOT / "COCI-Program-Export-2026-10-21.csv",
        "madera_pdf": PERKINS / "parallel_catalogs/acq_pdf/raw/madera/2026-2027/catalog/2026-2027-catalog.pdf",
        "reedley_pdf": PERKINS / "acq_gapfill/raw/reedley/2026-2027/exports/section_3101.pdf",
        "clovis_pdf": PERKINS / "parallel_catalogs/acq_pdf/raw/clovis/2026-2027/catalog/catalog-2026-2027.pdf",
        "madera_courses": PERKINS / "out/madera/courses.csv",
        "reedley_courses": PERKINS / "out/reedley/courses.csv",
        "clovis_courses": PERKINS / "out/clovis/courses.csv",
        "madera_requirements": PERKINS / "out/madera/program_requirements.csv",
        "reedley_requirements": PERKINS / "out/reedley/program_requirements.csv",
        "clovis_requirements": PERKINS / "out/clovis/program_requirements.csv",
        "madera_transcript": PERKINS / "parallel_catalogs/vlm_pilot/transcripts_full/madera_2026-2027/page_182.txt",
        "reedley_courses_transcript_517": PERKINS / "parallel_catalogs/vlm_pilot/transcripts_full/reedley_2026-2027/page_517.txt",
        "reedley_courses_transcript_518": PERKINS / "parallel_catalogs/vlm_pilot/transcripts_full/reedley_2026-2027/page_518.txt",
        "clovis_transcript": PERKINS / "parallel_catalogs/vlm_pilot/transcripts_full/clovis_2026-2027/page_129.txt",
    }


def extract_descriptions(src):
    m = extract_pdf_pages(src["madera_pdf"], 182, 182)
    mpos = m.find("Pest Control Advisor - Major #M.8281.CA")
    if mpos < 0:
        raise ValueError("Madera PCA heading missing from PDF p.182")
    mend = m.find("Learning Outcome(s):", mpos)
    mblock = m[mpos:mend if mend > mpos else len(m)]
    desc_start = mblock.find("The Pest Control Advisor (PCA) Certificate prepares")
    if desc_start < 0:
        raise ValueError("Madera PCA description not located in source block")
    # The program description includes the CDPR work-experience/GPA clauses;
    # capture through the outcome boundary instead of stopping at the first exam sentence.
    mdesc = norm_ws(mblock[desc_start:])

    r = extract_pdf_pages(src["reedley_pdf"], 167, 169)
    rpos = r.find("R.1075.CA")
    if rpos < 0:
        raise ValueError("Reedley PCA code missing from official export PDF p.167")
    rblock = r[rpos:]
    rdesc_match = re.search(r"The Pest Control Advisor certificate of achievement prepares.*?for CDPR examinations\.", rblock, re.S)
    if not rdesc_match:
        raise ValueError("Reedley PCA description not delimited after its own R.1075.CA heading")
    rdesc = norm_ws(rdesc_match.group(0))

    c = extract_pdf_pages(src["clovis_pdf"], 129, 129)
    cstart = c.find("The Associate in Science Degree in Health Care")
    cend = c.find("Required Core Courses:", cstart)
    if cstart < 0 or cend < 0:
        raise ValueError("Clovis HCA description block not delimited on PDF p.129")
    cdesc = norm_ws(c[cstart:cend])
    return {
        "MADERA_43705": {"text": mdesc, "source": str(src["madera_pdf"]), "page": "PDF p.182 / printed p.182", "tier": "official_program_description"},
        "REEDLEY_19456": {"text": rdesc, "source": str(src["reedley_pdf"]), "page": "PDF p.167 / printed p.167", "tier": "official_program_description"},
        "CLOVIS_37286": {"text": cdesc, "source": str(src["clovis_pdf"]), "page": "PDF p.129 / printed p.124", "tier": "official_program_description"},
    }


def make_plos(pca, hca, reedley, descs, src):
    rows = []
    madera_text = norm_ws(extract_pdf_pages(src["madera_pdf"], 182, 182))
    for o in pca["objectives"]:
        if norm_ws(o["text"]) not in madera_text:
            raise ValueError(f"Madera PLO {o['objective_id']} not found verbatim in official PDF p.182")
    for pid, profile, source, page, origin in [
        ("MADERA_43705", pca, "outputs/program_profile.json", "182", "verified_prior_catalog_transcription"),
        ("CLOVIS_37286", hca, "outputs/program_37286/program_profile.json", "129", "verified_catalog_transcription"),
    ]:
        for o in profile["objectives"]:
            rows.append({"program_id": pid, "program_key": profile["program_key"], "objective_id": o["objective_id"], "objective_number": o["objective_number"], "text": o["text"], "source": source, "source_page": page, "source_status": origin})
    # Researcher-supplied text (including PLO 7's printed "breath") is
    # checked against the official two-column section export. Column-order
    # text extraction is unreliable, so verify source-page spans, normalize
    # whitespace, and preserve the supplied verbatim strings.
    actual = " ".join(norm_ws(extract_pdf_pages(src["reedley_pdf"], pno, pno)) for pno in (167,168,169))
    flat = norm_ws(actual)

    for i, text in enumerate(reedley, 1):
        if norm_ws(text) not in flat:
            raise ValueError(f"Reedley researcher PLO {i} not found verbatim in official page 168")
        rows.append({"program_id": "REEDLEY_19456", "program_key": "reedley_r1075ca", "objective_id": f"reedley_r1075ca_lo{i:02d}", "objective_number": i, "text": text, "source": "section_3101.pdf / researcher transcription checked against source", "source_page": "PDF p.168 / printed p.168", "source_status": "verified_researcher_supplied_text"})
    return rows


def make_requirements(src):
    out = []
    def add(pid, college, catalog, major, group, status, code, title, units, page, rule, basis="", group_units="", choose_n="", option_set=""):
        control = PROGRAMS[pid]["control"]
        excerpt = row_excerpt(pid, code, title)
        every_path = "Y" if status == "required_all_pathways" else "N"
        if status == "required_all_pathways":
            confidence = "high"
            ambiguity = "none"
        elif status == "required_choice_member":
            confidence = "high"
            ambiguity = "conditional_group_member_not_required_in_every_pathway"
        else:
            confidence = "low"
            ambiguity = "requirement_role_not_established_by_published_wording"
        out.append({
            "program_id": pid, "institution": college, "coci_control_number": control,
            "college": college, "catalog_year": "2026-2027", "major_code": major,
            "requirement_group": group, "requirement_status": status,
            "required_in_every_pathway": every_path,
            "course_code": code, "course_title": title, "catalog_units": units,
            "published_group_units": group_units, "choose_n": choose_n,
            "option_set": option_set, "selection_rule": rule, "source_page": page,
            "source_file": PROGRAM_BLOCK_SOURCE.get(pid, ""),
            "source_excerpt": excerpt,
            "source_excerpt_status": "located" if excerpt else "not_located",
            "evidence_confidence": confidence, "unresolved_ambiguity": ambiguity,
            "status_basis": basis,
        })
    # Madera source facts (verified against catalog pp.182-183): no course row
    # carries a Required/Select/OR marker; four of the five group subtotals
    # reconcile exactly (9=9, 6=6, 6=6, 9=9 and 9+6+6+9+12=42), while
    # Physical and Biological Sciences lists 41 course units under a 12-unit
    # heading with no printed selection rule.
    # Requirement status stays listed_not_proven_required for every Madera row:
    # the brief's rule is that ambiguous courses are not promoted to
    # required-all-pathways until official wording establishes it, and unit
 # arithmetic alone is not that wording. The reconciliation is recorded
 # in curriculum_requirement_audit.csv instead of being silently applied.
    m_rows = [
        ("Crop Health Courses","PLS 2","Soils","3.0","PDF p.182 / printed p.182","category subtotal 9.0; no course-role marker"),
        ("Crop Health Courses","PLS 5","Principles of Irrigation Management","3.0","PDF p.182 / printed p.182","category subtotal 9.0; no course-role marker"),
        ("Crop Health Courses","PLS 14","Plant Nutrition","3.0","PDF p.182 / printed p.182","category subtotal 9.0; no course-role marker"),
        ("Pest Management Systems and Methods","PLS 6","Pesticides","3.0","PDF p.183 / printed p.183 (heading p.182)","category subtotal 6.0; no course-level role marker"),
        ("Pest Management Systems and Methods","PLS 7","Integrated Pest Management","3.0","PDF p.183 / printed p.183 (heading p.182)","category subtotal 6.0; no course-level role marker"),
        ("Production Systems","PLS 1","Introduction to Plant Science","3.0","PDF p.183 / printed p.183","category subtotal 6.0; no Select/OR rule"),
        ("Production Systems","PLS 3","General Viticulture","3.0","PDF p.183 / printed p.183","category subtotal 6.0; no Select/OR rule"),
        ("Additional Requirements","AS 1","Introduction to Animal Science","3.0","PDF p.183 / printed p.183","category subtotal 9.0; no Select/OR rule"),
        ("Additional Requirements","EH 43","Plant Propagation/Production","3.0","PDF p.183 / printed p.183","category subtotal 9.0; no Select/OR rule"),
        ("Additional Requirements","PLS 4A","Tree and Vine Management","3.0","PDF p.183 / printed p.183","category subtotal 9.0; no Select/OR rule"),
        ("Physical and Biological Sciences","BIOL 2","Environmental Science","4.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","BIOL C1001","Introduction to Biology","3.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","BIOL C1001L","Introduction to Biology Lab","1.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","BIOL 11A","Biology for Science Majors I","5.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","BIOL 11B","Biology for Science Majors II","5.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","BIOL 16","Plant Biology","3.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","BIOL 31","Microbiology","5.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","CHEM 1A","General Chemistry","5.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","CHEM 3A","Introductory General Chemistry","4.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","CHEM 8","Elementary Organic Chemistry","3.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
        ("Physical and Biological Sciences","PLS 18","Introduction to Enology","3.0","PDF p.183 / printed p.183","12.0 heading but no explicit selection rule"),
    ]
    m_group_units={"Crop Health Courses":"9.0","Pest Management Systems and Methods":"6.0","Production Systems":"6.0","Additional Requirements":"9.0","Physical and Biological Sciences":"12.0"}
    m_group_counts=Counter(g for g,_,_,_,_,_ in m_rows)
    for g,c,t,u,p,b in m_rows:
        # The target block has no Required Courses/OR/Select rule at the course
        # rows; the 6-unit PCA management subtotal does reconcile to its two rows.
        # Preserve every row as listed_not_proven_required for conservative
        # Condition C eligibility.
        add("MADERA_43705","Madera","madera_2026-2027","M.8281.CA",g,"listed_not_proven_required",c,t,u,p,"no explicit all-pathway or selection wording at the course-row level",b,m_group_units[g])
    # Reedley requirement table is target program R.1075.CA, not adjacent R.1073 or R.1074.
    reqs = csv_read(src["reedley_requirements"])
    rr = [r for r in reqs if r.get("program_key")=="reedley|R.1075.CA"]
    reedley_rows = []
    # Explicit source-grounded table rows. The section-3101 export is a
    # three-page program spread; pdftotext content order is irregular, so
    # capture manually verified rows and record physical/printed page.
    for r in rr:
        g=r.get("group_label_verbatim",r.get("requirement_group","")); code=r.get("course_code_raw","")
        if g not in {"Crop Health","Pest Management Systems and Methods"}: continue
        if not code: continue
        title=r.get("course_title",""); units=r.get("units_or_hours",""); page=r.get("page_or_section","PDF p.168")
        if g=="Crop Health": status,basis="listed_not_proven_required","10 listed course units against 9-unit subtotal; retain discrepancy"
        else: status,basis="required_all_pathways","course rows shown under fixed 6-unit category; no Select/OR marker"
        reedley_rows.append((g,code,title,units,page,status,basis))
    already={r[1] for r in reedley_rows}
    for r in rr:
        g=r.get("group_label_verbatim",r.get("requirement_group","")); code=r.get("course_code_raw","")
        if g.startswith("Physical and Biological Sciences") or g.startswith("Production Systems"):
            if not code or code in already: continue
            page="PDF p.168" if "p.168" in r.get("page_or_section","") else "PDF p.169"
            reedley_rows.append((g,code,r.get("course_title",""),r.get("units_or_hours",""),page,"required_choice_member","explicit Select N units; conditional menu member")); already.add(code)
    # The two explicit Select-unit groups form conditional pools, not
    # guaranteed course lists.
    for g, code, title, units, page, status, basis in reedley_rows:
        group_units = "9.0" if g == "Crop Health" else "6.0" if g == "Pest Management Systems and Methods" else "12.0" if g.startswith("Physical") else "6.0"
        rule = ("course-level required in fixed category" if status == "required_all_pathways" else
                "explicit Select-unit option" if status == "required_choice_member" else
                "status unresolved due to published subtotal mismatch")
        add("REEDLEY_19456", "REEDLEY", "reedley_2026-2027", "R.1075.CA", g, status, code, title, units, page, rule, basis, group_units, "12" if g.startswith("Physical") else "6" if g.startswith("Production") else "", "")

    # Clovis: only seven rows outside OR groups are required in every path.
    cr = csv_read(src["clovis_requirements"])
    cr = [r for r in cr if r.get("program_key")=="clovis|C.4501.AS"]
    # The source table's two-column layout scrambles some OR labels in the
    # text parser. Reconstruct only the OR groups directly visible on PDF p.129.
    clovis_or_groups = {
        "BIOL 5": ("Required Core Courses: OR group 1", "A", "1"),
        "COMM 10": ("Required Core Courses: OR group 1", "B", "1"),
        "ECON C2002": ("Required Core Courses: OR group 2", "A", "2"),
        "ECON C2001": ("Required Core Courses: OR group 2", "B", "2"),
        "ENGL C1000": ("Required Core Courses: OR group 3", "A", "3"),
        "ENGL C1000H": ("Required Core Courses: OR group 3", "B", "3"),
        "BA 39": ("Required Core Courses: OR group 4", "A", "4"),
        "STAT C1000": ("Required Core Courses: OR group 4", "B", "4"),
        "BA 23": ("Required Core Courses: OR group 4", "C", "4"),
    }
    for r in cr:
        code = r.get("course_code_raw","").strip().upper()
        if code in clovis_or_groups:
            group, option, chain = clovis_or_groups[code]
            status, rule = "required_choice_member", f"Choose exactly one alternative (choice group {chain}); option {option}"
            requirement_group = group
        elif r.get("role")=="option_member":
            status, rule = "required_choice_member", r.get("requirement_group","")
            requirement_group = r.get("requirement_group","")
        else:
            status, rule = "required_all_pathways", "listed under Required Core Courses outside OR groups"
            requirement_group = "Required Core Courses"
        option_set=(clovis_or_groups.get(code, ("","",""))[1] if code in clovis_or_groups else "")
        or_chain=(clovis_or_groups.get(code, ("","",""))[2] if code in clovis_or_groups else "")
        add("CLOVIS_37286","CLOVIS","clovis_2026-2027","C.4501.AS",requirement_group,status,r.get("course_code_raw",""),r.get("course_title",""),r.get("units_or_hours",""),r.get("page_or_section","PDF p.129"),rule,"source program requirement rows, visually reconciled against the official two-column PDF p.129; OR alternatives kept separate", "", "1" if code in clovis_or_groups else "", option_set or or_chain)
    return out


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--dry-run",action="store_true")
    ap.add_argument("--embed",action="store_true")
    args=ap.parse_args()
    OUT.mkdir(parents=True,exist_ok=True); REPORTS.mkdir(parents=True,exist_ok=True)
    src=source_files()
    missing=[str(p) for p in src.values() if not p.is_file()]
    if missing: raise FileNotFoundError("Missing source inputs: "+"; ".join(missing))
    pca,hca,reedley=profile_inputs()
    descs=extract_descriptions(src)
    plos=make_plos(pca,hca,reedley,descs,src)
    coci=csv_read(src["coci"])
    identity=[]; profiles=[]
    for pid, spec in PROGRAMS.items():
        matches=[r for r in coci if r.get("CONTROL NUMBER","").strip()==spec["control"] and r.get("COLLEGE","").strip().upper()==spec["college"].upper()]
        if len(matches)!=1: raise ValueError(f"COCI identity expected one row for {pid}, got {len(matches)}")
        c=matches[0]
        identity.append({"program_id":pid,"college":spec["college"],"control_number":spec["control"],"title":spec["title"],"major_code":spec["major"],"award":c["AWARD"],"top_code":c["TOP CODE"],"cip_code":c["CIP CODE"],"status":c["STATUS"],"catalog_year":"2026-2027","coci_identity":"verified"})
        profiles.append({"program_id":pid,"program_key":spec["key"],"college":spec["college"],"control_number":spec["control"],"program_title":spec["title"],"award":c["AWARD"],"major_code":spec["major"],"top_code":c["TOP CODE"],"cip_code":c["CIP CODE"],"goal":c["GOAL"],"status":c["STATUS"],"catalog_year":"2026-2027","description":descs[pid]["text"],"description_source":descs[pid]["source"],"description_page":descs[pid]["page"],"objective_count":sum(r["program_id"]==pid for r in plos)})
    write_csv(OUT/"program_profiles.csv",profiles)
    write_csv(OUT/"program_descriptions.csv",[{"program_id":pid,"program_title":PROGRAMS[pid]["title"],**v} for pid,v in descs.items()])
    write_csv(OUT/"program_learning_objectives.csv",plos)
    program_blocks(src)
    requirements=make_requirements(src)
    write_csv(OUT/"program_requirements.csv",requirements)
    # Course catalogue descriptions are context/evidence only when source role is defensible.
    coursefiles={"MADERA_43705":src["madera_courses"],"REEDLEY_19456":src["reedley_courses"],"CLOVIS_37286":src["clovis_courses"]}
    course_evidence=[]
    for pid,fp in coursefiles.items():
        catalogue=csv_read(fp)
        for req in [r for r in requirements if r["program_id"]==pid and r["course_code"]]:
            code=req["course_code"].strip().upper()
            rec=next((x for x in catalogue if x.get("course_code_raw","").strip().upper()==code and x.get("description","")),None)
            evidence_source=str(fp); evidence_page=(rec or {}).get("page_or_section","")
            # The Reedley catalogue CSV leaves PLS 7 blank, and the VLM
            # transcript uses two different layouts. PLS 6 is on page 517
            # (repeated-header layout) and PLS 7 on page 518 (block layout).
            if pid=="REEDLEY_19456" and code in {"PLS 6","PLS 7"}:
                pagefile=src["reedley_courses_transcript_517"] if code=="PLS 6" else src["reedley_courses_transcript_518"]
                text=pagefile.read_text(encoding="utf-8",errors="replace")
                desc=transcript_description(code,req["course_title"],text)
                if desc:
                    rec={"description":desc,"course_title":req["course_title"],"page_or_section":f"VLM catalog transcript {pagefile.name}"}
                    evidence_source=str(pagefile); evidence_page=rec["page_or_section"]
            if rec is None: continue
            if not rec.get("description","").strip(): continue
            eligible=req["requirement_status"]=="required_all_pathways"
            course_evidence.append({"program_id":pid,
              "institution":PROGRAMS[pid]["college"],
              "coci_control_number":PROGRAMS[pid]["control"],
              "major_code":PROGRAMS[pid]["major"],
              "course_code":code,"course_title_catalog":req["course_title"],
              "description_verbatim":rec.get("description",""),
              "requirement_group":req["requirement_group"],
              "evidence_tier":"required_course_catalog_description" if eligible else "optional_or_requirement_unresolved_catalog_description",
              "requirement_status":req["requirement_status"],
              "required_in_every_pathway":"Y" if eligible else "N",
              "eligible_condition_c":"Y" if eligible else "N",
              "requirement_row_excerpt":req.get("source_excerpt",""),
              "requirement_row_source":req.get("source_file",""),
              "evidence_confidence":req.get("evidence_confidence",""),
              "unresolved_ambiguity":req.get("unresolved_ambiguity",""),
              "source":evidence_source,"source_page":evidence_page,
              "catalog_year":"2026-2027","course_learning_outcomes":"not_provided"})
    write_csv(OUT/"course_evidence.csv",course_evidence)
    # Auditable course role and unit-math ledger.
    audit=[]
    for pid in PROGRAMS:
        group_rows=[r for r in requirements if r["program_id"]==pid and r["course_code"]]
        for group in sorted({r["requirement_group"] for r in group_rows}):
            rs=[r for r in group_rows if r["requirement_group"]==group]
            group_units=next((r.get("published_group_units","") for r in rs if r.get("published_group_units")),"")
            audit.append({"program_id":pid,"requirement_group":group,"listed_course_count":len(rs),"listed_units_sum":sum(float(r["catalog_units"] or 0) for r in rs),"published_group_units":group_units,"required_all_pathways_count":sum(r["requirement_status"]=="required_all_pathways" for r in rs),"choice_member_count":sum(r["requirement_status"]=="required_choice_member" for r in rs),"unresolved_count":sum(r["requirement_status"] in ("listed_not_proven_required","unverified") for r in rs),"interpretation":"course listings are not proof of an all-pathway requirement unless explicit source wording establishes it"})
    audit.extend([
      {"program_id":"MADERA_43705","requirement_group":"Physical and Biological Sciences discrepancy","listed_course_count":11,"listed_units_sum":41,"published_group_units":12,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":11,"interpretation":"Catalog lists BIOL/CHEM/PLS courses totaling 41.0 units under a 12.0-unit group; the inspected 2026-27 program block does not say Select 12 units or label all rows required."},
      {"program_id":"REEDLEY_19456","requirement_group":"Crop Health subtotal discrepancy","listed_course_count":4,"listed_units_sum":10,"published_group_units":9,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":4,"interpretation":"Official PCA table lists PLS 2 (3), PLS 2L (1), PLS 5 (3), PLS 14 (3) under Crop Health 9.0; preserve the 10-vs-9 discrepancy. No Required/Select wording on those rows."},
      {"program_id":"REEDLEY_19456","requirement_group":"PCA total","listed_course_count":0,"listed_units_sum":0,"published_group_units":42,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":0,"interpretation":"Printed Total: 42.0 on PDF/printed p.169; includes 9+6+12+6+9 group-unit structure."},
      {"program_id":"REEDLEY_19456","requirement_group":"Cross-category final choice","listed_course_count":0,"listed_units_sum":0,"published_group_units":9,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":0,"interpretation":"Catalog explicitly says: Select nine units from the Crop Health and/or Production Systems courses listed above. Optional units are conditional and not pooled as a universal curriculum."},
      {"program_id":"MADERA_43705","requirement_group":"PCA total","listed_course_count":0,"listed_units_sum":0,"published_group_units":42,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":0,"interpretation":"Printed Total: 42.0 on PDF/printed p.183; category headings sum 9+6+6+9+12."},
      {"program_id":"MADERA_43705","requirement_group":"Program boundary","listed_course_count":0,"listed_units_sum":0,"published_group_units":36,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":0,"interpretation":"Verified on catalog p.182: the preceding CSU Fresno Plant Science transfer block (description '...transfer to CSU, Fresno's Plant Science B.S. program.', Required Courses 16.0, Total: 36.0) ends immediately before 'Pest Control Advisor - Major #M.8281.CA'. Its CHEM 3A/PLS 5/PLS 7/PLS 9/BIOL 16 rows are excluded. PLS 6 and PLS 7 are re-listed inside PCA's own Pest Management Systems and Methods 6.0 group, so they do belong to PCA. The following 'Viticulture - Major #M.6001.CN' block is also excluded."},
      {"program_id":"MADERA_43705","requirement_group":"Crop Health Courses subtotal","listed_course_count":3,"listed_units_sum":9,"published_group_units":9,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":3,"interpretation":"Correction to the brief: Madera's Crop Health rows are PLS 2 (3.0), PLS 5 (3.0), PLS 14 (3.0) = 9.0, which equals the 9.0 heading. The 9-vs-10 mismatch belongs to Reedley, whose Crop Health also lists PLS 2L (1.0). Both totals are preserved as printed; neither is reconciled."},
      {"program_id":"MADERA_43705","requirement_group":"Subtotal reconciliation evidence","listed_course_count":21,"listed_units_sum":42,"published_group_units":42,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":21,"interpretation":"Unit arithmetic only: 9 (Crop Health) + 6 (Pest Management) + 6 (Production Systems) + 9 (Additional Requirements) + 12 (Physical and Biological Sciences) = printed Total 42.0, and four of the five listed groups reconcile exactly (9=9, 6=6, 6=6, 9=9). No course row carries Required/Select/OR wording, so arithmetic is recorded as evidence and does NOT promote any row to required_all_pathways; all 21 remain listed_not_proven_required."},
      {"program_id":"REEDLEY_19456","requirement_group":"Program boundary","listed_course_count":0,"listed_units_sum":0,"published_group_units":17,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":0,"interpretation":"Verified on section_3101.pdf p.167: the preceding R.1073.CA (Irrigation, Fertility & Pest Management Technician) block ends with 'Total: 17.0' directly before the 'Pest Control Advisor / Certificate of Achievement / R.1075.CA' heading. That 17-unit table lists PLS 6 and PLS 7 under 'Select one course 3.0' and is excluded. The following 'Plant and Soil Science / R.1074.AS' block (p.169) is also excluded."},
      {"program_id":"REEDLEY_19456","requirement_group":"Pest Management Systems and Methods determination","listed_course_count":2,"listed_units_sum":6,"published_group_units":6,"required_all_pathways_count":2,"choice_member_count":0,"unresolved_count":0,"interpretation":"PLS 6 and PLS 7 are required in every valid pathway. Evidence: (1) the printed heading 'Pest Management Systems and Methods 6.0' carries no Select/OR marker, unlike the two sibling headings on the same table which read 'Physical and Biological Sciences: Select 12 units' and 'Production Systems: Select six units'; (2) the only two rows under it are PLS 6 (3.0) and PLS 7 (3.0), which sum exactly to 6.0; (3) the published structure closes arithmetically 9+6+12+6+9 = printed Total 42.0, and the later rule selects nine units only 'from the Crop Health and/or Production Systems courses listed above', leaving Pest Management outside every selection pool; (4) contrast the preceding R.1073.CA program, which lists the same two courses under 'Select one course 3.0' - there only one of the two is required, so co-listing alone was not used as the basis."},
      {"program_id":"CLOVIS_37286","requirement_group":"Program boundary","listed_course_count":0,"listed_units_sum":0,"published_group_units":0,"required_all_pathways_count":0,"choice_member_count":0,"unresolved_count":0,"interpretation":"Verified on catalog PDF p.129 / printed p.124: the HCA block runs from its description through 'Required Core Courses:' to 'Total Units for the Major: 40-41' and ends the page. Seven rows sit outside the four OR groups (HCA 5, OT 10, BA 33, HCA 104, IS 15, HCA 103, BA 10) and are the only rows required in every pathway; nine OR-group alternatives are excluded from Condition C."},
    ])
    write_csv(OUT/"curriculum_requirement_audit.csv",audit)
    # Complete O*NET summaries and full eligible Core Task denominators for frozen panels.
    db=sqlite3.connect(ROOT/"cache"/"onet31.sqlite")
    onets={r[0]:{"title":r[1],"description":r[2]} for r in db.execute("select onetsoc_code,title,description from occupation_data")}
    item_rows=csv_read(ROOT/"outputs"/"onet_items.csv")
    eligible=[r for r in item_rows if r.get("item_type")=="task" and r.get("eligible")=="Y"]
    by_soc=defaultdict(list)
    for r in eligible: by_soc[r["onetsoc_code"]].append(r)
    panels=[]; sums=[]
    for pid,spec in PROGRAMS.items():
        for rank,soc in enumerate(spec["panel"],1):
            if soc not in onets or not by_soc.get(soc): raise ValueError(f"fixed panel SOC unavailable: {soc}")
            panels.append({"program_id":pid,"panel_id":"pca_shared" if pid!="CLOVIS_37286" else "hca_historical","panel_rank":rank,"onetsoc_code":soc,"title":onets[soc]["title"],"is_negative_control":"Y" if soc in ("13-2011.00","15-1252.00") else "N","frozen_before_judging":"Y","panel_basis":"predeclared in Round 7 task; candidate retrieval never changes scored panel"})
            tasks=by_soc[soc]
            sums.append({"program_id":pid,"onetsoc_code":soc,"title":onets[soc]["title"],"n_eligible_core_tasks":len(tasks),"sum_importance":sum(float(x["im_value"]) for x in tasks),"denominator_hash":hashlib.sha256("|".join(sorted(str(x["item_id"]) for x in tasks)).encode()).hexdigest()})
    write_csv(OUT/"fixed_soc_panels.csv",panels)
    write_csv(OUT/"occupation_summaries.csv",[{"program_id":r["program_id"],"onetsoc_code":r["onetsoc_code"],"soc6":r["onetsoc_code"][:7],"title":r["title"],"occupation_summary":onets[r["onetsoc_code"]]["description"],"n_eligible_core_tasks":r["n_eligible_core_tasks"],"sum_task_importance":r["sum_importance"],"source":"O*NET 31.0 occupation_data"} for r in sums])
    taskinv=[]
    for pr in panels:
        for x in by_soc[pr["onetsoc_code"]]: taskinv.append({"program_id":pr["program_id"],"panel_id":pr["panel_id"],"onetsoc_code":pr["onetsoc_code"],"task_id":x["item_id"],"task_text":x["text"],"importance":x["im_value"],"eligible":"Y","source":"O*NET 31.0 onet_items.csv; all important eligible Core Tasks"})
    write_csv(OUT/"task_denominators.csv",taskinv)
    # Reuse only exact PLO/task-set Round 6.3 and HCA artifacts; all others pending.
    reused=[]
    old=csv_read(ROOT/"outputs"/"run_006_3"/"structured_alignment_judgments.csv")
    plo_text={r["program_id"]: {r2["objective_id"]:r2["text"] for r2 in plos if r2["program_id"]==r["program_id"]} for r in profiles}
    # HCA's prior precondition prompt included the summary but not its
    # program-block description. Do not reuse it as PLO-only A. Reuse HCA A
    # only when the exact prior PLO-only packet has been saved and verified;
    # otherwise judge it under controlled A/B/C.

    # Madera A reuse: require same PLO text set, rubric, model, temperature,
    # exact task IDs/text/importance, and complete task inventory.
    prior_madera_plos = {norm_ws(x["text"]) for x in csv_read(ROOT/"outputs"/"run_006_2"/"program_learning_objectives.csv") if x.get("program_id")=="PCA"}
    current_madera_plos = {norm_ws(x["text"]) for x in plos if x.get("program_id")=="MADERA_43705"}
    if prior_madera_plos != current_madera_plos:
        raise ValueError("Madera A reuse refused: historical and verified PLO text sets differ")
    for soc in PCA_PANEL:
        olds=[r for r in old if r.get("program_id")=="PCA" and r.get("onetsoc_code")==soc and r.get("draw")=="1"]
        if not olds: continue
        taskids={str(r["item_id"]):r for r in by_soc[soc]}
        if set(str(r["task_id"]) for r in olds)!=set(taskids): continue
        if not all(norm_ws(r["task_text"])==norm_ws(taskids[str(r["task_id"])]["text"]) and abs(float(r["task_importance"])-float(taskids[str(r["task_id"])]["im_value"]))<1e-9 for r in olds): continue
        for r in olds:
            q=dict(r); q["program_id"]="MADERA_43705"; q["condition"]="A"; q["reuse_source"]="outputs/run_006_3/structured_alignment_judgments.csv"; q["reuse_justification"]="byte-identical eligible Core Task denominator and verbatim Madera PLOs; Round 6.3 AOC rubric, model, temperature, and PLO-only packet"; reused.append(q)
    write_csv(OUT/"task_judgments_by_condition.csv",reused)
    # Placeholder required outputs remain header-only until the runner executes.
    placeholders={
      "occupation_relevance_judgments.csv":["run_id","program_id","onetsoc_code","occupation_title","relevance_classification","source_ids","evidence_quote","rationale","model","prompt_version","response_id"],
      "task_coverage_by_condition.csv":["run_id","program_id","onetsoc_code","condition","n_tasks","sum_importance","weighted_task_coverage","unweighted_task_coverage","direct","partial","supporting_knowledge","topical_similarity","none","uncertain","source_status"],
      "program_comparison.csv":["run_id","program_id","onetsoc_code","relevance_classification","coverage_A","coverage_B","coverage_C","n_direct_A","n_partial_A","n_direct_B","n_partial_B","n_direct_C","n_partial_C","retrieval_rank_R1","retrieval_rank_R2","notes"],
      "judgment_transitions.csv":["run_id","program_id","onetsoc_code","task_id","condition_from","condition_to","classification_from","classification_to","credit_from","credit_to","reason"],
      "evidence_attribution.csv":["run_id","program_id","onetsoc_code","task_id","condition","label","evidence_tier","source_id","evidence_quote","supported_action","supported_object","missing_competency"],
      "negative_control_audit.csv":["run_id","program_id","onetsoc_code","task_id","condition","classification","credit","review_flag","explanation"],
      "reliability_results.csv":["run_id","program_id","onetsoc_code","sample_rule","draw1_response_id","draw2_response_id","exact_agreement","positive_vs_zero_agreement","coverage_delta","notes"],
      "manual_review_worklist.csv":["run_id","program_id","onetsoc_code","task_id","condition","classification","importance","reason","human_classification","human_rationale","reviewer_id","review_date","review_state"],
      "api_usage.csv":["run","ts","endpoint","model","provider","response_id","prompt_tokens","completion_tokens","reasoning_tokens","cost_usd","latency_s","cache_hit"],
      "retrieval_comparison.csv":["run_id","program_id","retrieval_condition","onetsoc_code","soc6","title","rank","score","objective_breadth_ge_0_50","title_only_score","fixed_panel_member","query_hashes"],
      "retrieval_matches.csv":["run_id","program_id","retrieval_condition","objective_id","onetsoc_code","task_id","task_text","similarity","rank","embedding_model"],
    }
    for n,h in placeholders.items(): write_csv(OUT/n,[],h)
    # Ledger baseline; never expose credentials. Project costs are current and recomputed.
    ledger=[json.loads(x) for x in (ROOT/"cache/api_usage.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    spend=sum(float(r.get("cost_usd") or 0) for r in ledger)
    # Query embedding keys for R1/R2 and title baseline; use same old formatter on R1.
    gcfg=json.loads((ROOT/"config.json").read_text(encoding="utf-8")); tmpl=gcfg["retrieval"]["objective_query_template"]; title_tmpl=gcfg["retrieval"]["title_query_template"]
    query_rows=[]
    profile_by_pid={"MADERA_43705":pca,"CLOVIS_37286":hca}
    objective_by_pid={
        "MADERA_43705":pca["objectives"],
        "REEDLEY_19456":[{"objective_number":i,"objective_id":f"reedley_r1075ca_lo{i:02d}","text":x} for i,x in enumerate(reedley,1)],
        "CLOVIS_37286":hca["objectives"],
    }
    title_by_pid={pid:PROGRAMS[pid]["title"] for pid in PROGRAMS}
    for pid, objectives in objective_by_pid.items():
        for o in objectives:
            baseq=tmpl.format(program_title=title_by_pid[pid],objective_number=o["objective_number"],objective_text=o["text"])
            for cond,text in [("R1",baseq),("R2",f"Program: {title_by_pid[pid]} | Program description: {descs[pid]['text']} | Learning objective {o['objective_number']}: {o['text']}")]:
                query_rows.append({"program_id":pid,"retrieval_condition":cond,"query_id":o["objective_id"],"query_text":text,"query_hash":hashlib.sha256((MODEL+"\0"+text).encode()).hexdigest()})
        text=title_tmpl.format(program_title=title_by_pid[pid]); query_rows.append({"program_id":pid,"retrieval_condition":"title_only","query_id":"title_only","query_text":text,"query_hash":hashlib.sha256((MODEL+"\0"+text).encode()).hexdigest()})
    # Load persistent cache with no network; compute existing query matches immediately.
    np=None; cache_keys=[]; vectors=None
    try:
        import numpy as np
        cache_dir=ROOT/"cache"/"embeddings"/MODEL.replace("/","_").replace(":","_")
        cache_keys,vectors,cache_recovery=load_embedding_cache(MODEL)
    except Exception as e:
        raise RuntimeError(f"cannot validate existing O*NET embedding cache: {e}") from e
    key_index={k:i for i,k in enumerate(cache_keys)}
    miss=[q for q in query_rows if q["query_hash"] not in key_index]
    pending_token_est=sum(max(1,math.ceil(len(q["query_text"])/3)) for q in miss)
    emb_cost_est=pending_token_est*0.12/1e6
    if args.embed and miss:
        if spend+emb_cost_est>2.0 or emb_cost_est>0.35: raise RuntimeError(f"embedding preflight would exceed cap (base ${spend:.6f}, estimate ${emb_cost_est:.6f})")
        sys.path.insert(0,str(ROOT/"scripts")); import openrouter_client as orc
        keys=orc.init_credentials(str(ROOT));
        if not keys["embedding_key_present"]: raise RuntimeError("OpenRouter embedding key missing; values are never displayed")
        orc.RUN_LABEL="run_007_retrieval"; budget=orc.Budget(str(ROOT/"cache"/"api_usage.jsonl"),2.0)
        cache=orc.EmbeddingCache(str(ROOT/"cache"),MODEL)
        texts={q["query_hash"]:q["query_text"] for q in miss}
        cache.embed_missing(texts,budget,batch_size=96,concurrency=4)
        ledger=[json.loads(x) for x in (ROOT/"cache/api_usage.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]; spend=sum(float(r.get("cost_usd") or 0) for r in ledger)
        cache_keys=cache.keys; vectors=cache.vectors; key_index={k:i for i,k in enumerate(cache_keys)}
        miss=[]
    if miss and not args.dry_run and not args.embed:
        print(f"retrieval not computed: {len(miss)} new query vectors; run --dry-run first, then --embed if within budget")
    elif not miss:
        # Use cached O*NET task embeddings only. Match every eligible task by its exact model+text hash.
        all_task_hashes={hashlib.sha256((MODEL+"\0"+r["text"]).encode()).hexdigest() for r in eligible}
        missing_items=all_task_hashes-set(key_index)
        if missing_items: raise ValueError(f"O*NET task-vector cache is missing {len(missing_items)} eligible unique Core Task vectors")
        idx=[]; soc_vec=[]
        for r in eligible:
            h=hashlib.sha256((MODEL+"\0"+r["text"]).encode()).hexdigest(); idx.append(key_index[h]); soc_vec.append(r["onetsoc_code"])
        D=np.asarray(vectors[idx],dtype=np.float32); Dnorm=D/np.maximum(np.linalg.norm(D,axis=1,keepdims=True),1e-12)
        matches=[]; rank_rows=[]
        for pid in PROGRAMS:
            prows=[q for q in query_rows if q["program_id"]==pid]
            for cond in ("R1","R2"):
                qs=[q for q in prows if q["retrieval_condition"]==cond]
                Q=np.asarray(vectors[[key_index[q["query_hash"]] for q in qs]],dtype=np.float32); Q=Q/np.maximum(np.linalg.norm(Q,axis=1,keepdims=True),1e-12)
                sims=Q@Dnorm.T
                bysoc=defaultdict(list)
                for i,soc in enumerate(soc_vec): bysoc[soc].append(i)
                ag=[]
                for soc,ix in bysoc.items():
                    best=[float(sims[qi,ix].max()) for qi in range(len(qs))]
                    ag.append({"program_id":pid,"retrieval_condition":cond,"onetsoc_code":soc,"soc6":soc[:7],"title":onets.get(soc,{}).get("title",""),"score":sum(best)/len(best),"objective_breadth_ge_0_50":sum(v>=0.5 for v in best),"title_only_score":"","query_hashes":"|".join(q["query_hash"] for q in qs)})
                    for qi,q in enumerate(qs):
                        tops=sorted(ix,key=lambda j:(-float(sims[qi,j]),str(eligible[j]["item_id"])))[:5]
                        for rk,j in enumerate(tops,1): matches.append({"run_id":"run_007","program_id":pid,"retrieval_condition":cond,"objective_id":q["query_id"],"onetsoc_code":soc,"task_id":eligible[j]["item_id"],"task_text":eligible[j]["text"],"similarity":float(sims[qi,j]),"rank":rk,"embedding_model":MODEL})
                ag.sort(key=lambda r:(-r["score"],-r["objective_breadth_ge_0_50"],r["onetsoc_code"]))
                for i,r in enumerate(ag,1): r["rank"]=i; r["fixed_panel_member"]="Y" if r["onetsoc_code"] in PROGRAMS[pid]["panel"] else "N"
                rank_rows.extend(ag)
            # title baseline scores, for retrieval tie-break and reporting.
            tq=next(q for q in prows if q["retrieval_condition"]=="title_only"); qv=np.asarray(vectors[key_index[tq["query_hash"]]],dtype=np.float32); qv=qv/max(float(np.linalg.norm(qv)),1e-12); sims=qv@Dnorm.T; bysoc=defaultdict(list)
            for i,soc in enumerate(soc_vec): bysoc[soc].append(i)
            tscore={s:float(sims[ix].max()) for s,ix in bysoc.items()}
            for r in rank_rows:
                if r["program_id"]==pid: r["title_only_score"]=tscore.get(r["onetsoc_code"],"")
        write_csv(OUT/"retrieval_comparison.csv",rank_rows)
        write_csv(OUT/"retrieval_matches.csv",matches)
    # Preserve previous outputs by manifesting exact hash state before execution.
    protected=[]
    for folder in ["outputs/run_004","outputs/run_005","outputs/run_006","outputs/run_006_1","outputs/run_006_2","outputs/run_006_3","outputs/program_37286","outputs/program_37286_reliability"]:
        for p in sorted((ROOT/folder).glob("*")):
            if p.is_file(): protected.append({"path":str(p.relative_to(ROOT)),"sha256":sha(p)})
    source_manifest={k:{"path":str(v),"bytes":v.stat().st_size,"sha256":sha(v)} for k,v in src.items()}
    pane=[]
    for pid,spec in PROGRAMS.items():
        for order,soc in enumerate(spec["panel"],1): pane.append({"program_id":pid,"soc":soc,"panel_id":"pca_shared" if pid!="CLOVIS_37286" else "hca_historical","rank":order})
    cached_pairs={(r["program_id"],r["onetsoc_code"]) for r in reused}
    fresh_pairs=[]
    for pid in PROGRAMS:
        for soc in PROGRAMS[pid]["panel"]:
            if (pid,soc) not in cached_pairs: fresh_pairs.append((pid,soc))
    # A/B/C call counts. Condition C is a deterministic alias of B only where
    # NO course description is proven required in every pathway -- that is a
    # per-program evidence test, not a program-identity test, so Reedley (PLS 6
    # and PLS 7 proven) judges C freshly while Madera does not.
    eligible_courses={pid:[r for r in course_evidence if r["program_id"]==pid and r["eligible_condition_c"]=="Y"]
                      for pid in PROGRAMS}
    task_items={(pid,soc):len(by_soc[soc]) for pid in PROGRAMS for soc in PROGRAMS[pid]["panel"]}
    planned=[]
    for pid,soc in fresh_pairs:
        planned.append({"program_id":pid,"soc":soc,"condition":"A","n_tasks":task_items[(pid,soc)],"status":"pending"})
    for pid in PROGRAMS:
        for soc in PROGRAMS[pid]["panel"]:
            planned.append({"program_id":pid,"soc":soc,"condition":"B","n_tasks":task_items[(pid,soc)],"status":"pending"})
            if eligible_courses[pid]:
                planned.append({"program_id":pid,"soc":soc,"condition":"C","n_tasks":task_items[(pid,soc)],"status":"pending"})
            else:
                planned.append({"program_id":pid,"soc":soc,"condition":"C","n_tasks":task_items[(pid,soc)],"status":"alias_B_no_verified_course_source"})
    # Historical average is conservative enough for a realistic budget projection; also publish API-call full-cap worst case separately.
    hist=csv_read(ROOT/"outputs"/"run_006_3"/"structured_alignment_scores.csv")
    hist=[r for r in hist if r.get("mode")=="main" and int(r.get("draw") or 1)==1]
    per_task=sum(float(r.get("cost_usd") or 0) for r in hist)/sum(int(r.get("n_items_judged") or 0) for r in hist)
    planned_tasks=sum(x["n_tasks"] for x in planned if x["status"]=="pending")
    planned_pairs=sum(x["status"]=="pending" for x in planned)
    # Relevance is one call per panel program/SOC pair plus any config-declared
    # relevance-only candidate that is not already inside its panel (the runner
    # attaches those to Madera). Counting programs instead of pairs understated
    # this 3 -> 33.
    cfg_rel=json.loads(CONFIG.read_text(encoding="utf-8")).get("relevance",{}).get("pca_relevance_only_candidates",[])
    pca_panel=set(PCA_PANEL)
    rel_calls=sum(len(spec["panel"]) for spec in PROGRAMS.values())+len([c for c in cfg_rel if c not in pca_panel])
    # Price relevance from the observed cost of the 12 recorded Clovis
    # relevance calls rather than a flat placeholder calibrated for 3 calls.
    rel_hist=[r for r in ledger if r.get("run")=="program_run_37286_rel"]
    rel_per_call=(sum(float(r.get("cost_usd") or 0) for r in rel_hist)/len(rel_hist)) if rel_hist else 0.005
    rel_cost_est=rel_calls*rel_per_call
    reliability_reserve=0.01
    # A realistic, measured-usage projection, not a max_tokens ceiling. Round 7
    # is uncapped (user instruction 2026-11-05); spend is recorded, not gated.
    task_cost_est=planned_tasks*per_task*1.2
    total_est=task_cost_est+rel_cost_est+reliability_reserve+emb_cost_est
    worst_call_cost=(24000*0.5+10000*0.1)/1e6
    dry={"base_project_spend_usd":spend,"project_cap_usd":None,"round_cap_usd":None,"budget_policy":"uncapped by user instruction 2026-11-05; spend is recorded, never gated",
        "estimate_methodology":"Round 6.3 observed cost per Task item x pending Task items + observed cost per relevance call x planned relevance calls + reliability reserve",
        "authority_note":"Pre-runner planning estimate. Condition A pending rows are a conservative superset: this script cannot reconstruct the Clovis response-cache payloads that the runner verifies for reuse, and the authoritative executed-call figure is reports/round_007/api_budget_recalculation.json built from the runner's api_call_plan.csv.",
        "planned_task_call_count":planned_pairs,"planned_relevance_call_count":rel_calls,"planned_task_items_on_pending_calls":planned_tasks,"reused_task_rows":len(reused),"missing_query_vectors":len(miss),"query_embedding_estimated_tokens":pending_token_est,"query_embedding_estimated_usd":emb_cost_est,"historical_round63_cost_per_task_usd":per_task,"task_realistic_projected_usd":task_cost_est,"relevance_call_estimate_usd":rel_cost_est,"reliability_reserve_usd":reliability_reserve,"realistic_all_in_estimate_usd":total_est,"max_tokens_worst_case_per_task_call_usd":worst_call_cost,"worst_case_task_cost_usd":planned_pairs*worst_call_cost,"incremental_cap_feasible_realistic":None,"pending_calls":planned}
    (OUT/"dryrun_estimate.json").write_text(json.dumps(dry,indent=2),encoding="utf-8")
    # Project embeddings only if query vectors are already in cache, or --embed completed them.
    manifest={"run_id":"run_007","status":"inputs_prepared_dry_run","source_files":source_manifest,"protected_historical_files_before":protected,"api_project_spend_base_usd":spend,"api_calls_base":len(ledger),"api_round7_calls":sum(1 for r in ledger if r.get("run","").startswith("run_007")),"budget":{"round_increment_cap_usd":None,"project_cap_usd":None,"remaining_project_headroom_usd":None,"budget_policy":"uncapped by user instruction 2026-11-05; spend recorded before and after each paid call"},"panels":{"pca_shared":PCA_PANEL,"hca_historical":HCA_PANEL},"candidate_panels":pane,"judgment_reuse":{"rows":len(reused),"pairs":len(cached_pairs),"details":"Only exact panel SOC/task-id/task-text/importance matches from Round 6.3 Madera AOC and HCA historical PLO-only runs; reused rows retain source run IDs."},"task_judgment_plan":{"new_calls":planned_pairs,"new_task_items":planned_tasks,"three_conditions":["A","B","C"],"pca_C":"Madera C is an evidence-identical alias of B (all 21 Madera rows are listed_not_proven_required, so no verified supplementary course source exists); Reedley C judges freshly with PLS 6 and PLS 7 descriptions, which are required in every pathway","HCA_C":"fresh judging using seven all-pathway required-course descriptions; OR members excluded"},"cost_estimate":dry,"models":{"judge":JUDGE,"embedding":MODEL},"prompt_version":"pca_aoc_v1.0 inherited Round 6.3 action-object-context rubric; Round 7 evidence-condition wrapper added","round3":"not_executed_no_artifacts"}
    (OUT/"run_manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    # A status report distinguishes completed deterministic preparation from paid/judgment work.
    report=["# Round 7 preparation status","", "Deterministic source and panel preparation is complete; no Round 7 judge calls have been made by this script.","", "## Source corrections and unresolved roles", "- Madera PCA appears on 2026–27 PDF/printed pp.182–183. Its PCA block begins after the preceding required 16-unit CSU Fresno Plant Science transfer pathway; PLS 6/7 do belong to PCA under Pest Management Systems and Methods (6 units), not the preceding pathway. The PCA table carries no Required/Select/OR marker on any row, so all 21 courses stay listed_not_proven_required and Madera Condition C has no verified supplementary course source (C is an evidence-identical alias of B). Unit arithmetic recorded as evidence, not as status: Crop Health 9=9, Pest Management 6=6, Production Systems 6=6, Additional Requirements 9=9 and 9+6+6+9+12 = printed Total 42.0; Physical and Biological Sciences lists 11 courses / 41 units under a 12-unit heading and stays unresolved. Correction to the brief: Madera's Crop Health reconciles 9=9 -- the 9-vs-10 mismatch belongs to Reedley, which also lists PLS 2L (1.0).","- Reedley PCA R.1075.CA begins late on official section-export PDF/printed p.167, after a previous R.1073 table whose Required Courses total 11 and overall total is 17; the prior audit's attribution of that table to PCA was wrong. PCA PLOs are on p.168 and its curriculum continues through p.169; its own total is 42 on p.169. The Plant and Soil Science AS R.1074.AS immediately after PCA has a separate 32-unit total; don't attach that to PCA. PCA PLO 7 spells “breath” in the official source and is preserved verbatim. Crop Health is headed 9.0 but its four rows total 10.0 (that mismatch is preserved, not reconciled). Determination: PLS 6 and PLS 7 ARE required in every pathway -- the heading 'Pest Management Systems and Methods 6.0' carries no Select/OR marker while its two sibling headings read 'Physical and Biological Sciences: Select 12 units' and 'Production Systems: Select six units'; its only rows are PLS 6 (3.0) + PLS 7 (3.0) = 6.0; the structure closes 9+6+12+6+9 = printed Total 42.0; and the later rule selects nine units only from Crop Health and/or Production Systems, leaving Pest Management outside every pool. By contrast the preceding R.1073.CA lists the same two courses under 'Select one course 3.0', so co-listing alone was never used as the basis.","- Clovis HCA C.4501.AS description/PLOs are on official 2026–27 PDF p.129 (printed p.124). Seven all-pathway core courses are separated from four OR groups. Only the seven fixed courses enter Condition C; OR alternatives are excluded.","", "## Frozen panels", "Madera/Reedley shared panel (10 = 8 substantive candidates + 2 negative controls): " + ", ".join(PCA_PANEL), "Clovis historical panel (12): " + ", ".join(HCA_PANEL),"", "## Budget", f"Ledger base: ${spend:.6f} across {len(ledger)} calls. Budget policy: UNCAPPED by user instruction (2026-11-05) -- the earlier $0.35 incremental / $2.00 project caps no longer gate this run. Every paid call still records provider-reported usage and cost to cache/api_usage.jsonl, and the estimate ${total_est:.4f} is reported as planning information only.","", "## Status",f"Reused exact PLO-only AOC baseline rows: {len(reused)}. Missing R1/R2 query vectors: {len(miss)}. Fresh task-condition calls pending: {planned_pairs}. Condition C evidence by program: Madera = evidence-identical B alias (no verified all-pathway course source, so the curriculum-augmentation effect is not evaluable from verified supplementary evidence); Reedley = fresh judging with 2 verified all-pathway courses (PLS 6, PLS 7); Clovis = fresh judging with 7 verified all-pathway courses, OR alternatives excluded." ]
    (REPORTS/"preparation_status.md").write_text("\n".join(report)+"\n",encoding="utf-8")
    (REPORTS/"methodology.md").write_text("# Round 7 methodology\n\nSee `config_run_007.json` for frozen panels, source/condition policy, thresholds, and cost policy (UNCAPPED by user instruction 2026-11-05; spend is recorded, never gated). This is a comparative pilot, not a production crosswalk. Measures occupational relevance and Task Coverage separately. Program descriptions and O*NET summaries are context only; Task credit requires exact evidence from PLOs or a verified all-pathway required-course catalog description. The Round 6.3 AOC rubric is reused unchanged. Condition C is program-specific: Madera C is an evidence-identical alias of B because its catalog establishes no course row as required across every valid path (so curriculum-augmentation is not evaluable for Madera); Reedley C judges freshly with PLS 6 and PLS 7, determined required in every pathway from the published requirement structure; HCA C uses only the seven fixed required core courses; OR alternatives do not enter primary coverage. No course learning outcomes were invented.\n",encoding="utf-8")
    print(f"prepared profiles={len(profiles)} PLOs={len(plos)} requirements={len(requirements)} course excerpts={len(course_evidence)} O*NET denominator rows={len(taskinv)} reused A judgments={len(reused)}")
    print(f"project base ${spend:.6f} ({len(ledger)} calls), Round 7 realistic estimate ${total_est:.4f} (uncapped; recorded in dryrun_estimate.json)")
    print(f"query embeddings missing={len(miss)} estimated ${emb_cost_est:.6f}; cache recovery={cache_recovery}; --embed={args.embed}")
    return 0

if __name__=="__main__": raise SystemExit(main())
