#!/usr/bin/env python
"""Round 4, step 3: Conditions A / B / C with the strict competency rubric.

    uv run --with numpy --with requests python scripts/22_task_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/22_task_evaluate.py --pilot
    uv run --with numpy --with requests python scripts/22_task_evaluate.py
    uv run --with numpy --with requests python scripts/22_task_evaluate.py --reliability

Condition A  program title + 4 objectives + SOC title + eligible Core Tasks +
             official DWA context + strict rubric.  No SOC description, no Work Context.
Condition B  identical to A + the full official SOC description.
Condition C  uses B's validated task judgments + SOC title/description + DWA
             relationships + selected Work Context -> occupational suitability.
             It never rejudges tasks.

Outputs (outputs/run_004/):
    condition_a_task_judgments.csv   condition_a_task_judgments are written with
    condition_b_task_judgments.csv   scores in condition_scores.csv
    condition_c_context_evaluations.csv
    condition_scores.csv
    prompt_packet_round4_condition_{a,b,c}.txt   (sanitized, no credentials)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)

import openrouter_client as orc  # noqa: E402

OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_004")
CACHE = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE, "llm_responses_run_004")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")

CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
VALID_LABELS = set(CREDIT)
VALID_FIT = {"compatible", "partially_compatible", "incompatible",
             "insufficient_evidence"}
PILOT = ["45-2092.00", "37-2021.00", "37-3012.00"]
RELIABILITY_SAMPLE = ["45-2092.00", "37-2021.00"]
MAX_RETRIES = 2

WC_DIMENSIONS = [
    ("work_location", "Physical working environment / indoor-outdoor"),
    ("hazard_exposure", "Exposure to hazards or contaminants"),
    ("people_interaction", "Interactions with people"),
    ("decision_autonomy", "Decision-making autonomy"),
    ("decision_frequency_consequence",
     "Frequency and consequences of decisions"),
    ("accuracy_requirements", "Accuracy requirements"),
    ("work_organization", "Work organization (pace, schedule, week)"),
    ("physical_demands", "Physical demands"),
    ("physical_proximity", "Physical proximity to others"),
]

RUBRIC = """STRICT COMPETENCY-MATCHING RUBRIC (Round 4)

For every eligible Core Task below, evaluate the task's PRINCIPAL OCCUPATIONAL
ACTION against the competencies EXPLICITLY established by the four program
learning objectives.

LABELS
  direct    (credit 1.0)  An objective explicitly establishes a competency
                          substantially equivalent to the principal occupational
                          action, OR a clearly specified knowledge-based
                          responsibility the task genuinely requires.
  partial   (credit 0.5)  An objective establishes a specific, meaningful
                          COMPONENT of the occupational action but not all
                          essential components. Partial credit requires an
                          identifiable competency; general subject familiarity
                          is insufficient.
  none      (credit 0.0)  The objectives do not substantively support
                          performing the task.
  uncertain (credit 0.0)  The objective wording is ambiguous or the evidence
                          cannot support a defensible judgment. Preserve this
                          as distinct from 'none'.

EVIDENCE RULES
 E1  Evidence must come from a LEARNING OBJECTIVE. Never cite the occupation
     description, the occupation title, a task statement, DWA/IWA/GWA text, a
     presumed license, or general world knowledge as evidence.
 E2  For every 'direct' or 'partial' judgment you MUST return all of:
       supporting_objective_ids   one or more of the four objective ids
       evidence_quote             an EXACT VERBATIM substring of that objective
                                  (no paraphrase, no wording of your own)
       principal_occupational_action   what the task principally requires
       supported_competency       the competency the cited objective establishes
       missing_competency         what remains unestablished ("" if direct)
       explanation                short justification
     For 'none' and 'uncertain', supporting_objective_ids and evidence_quote
     must be empty; explanation is still required.
 E3  General subject familiarity (e.g. "knows about agriculture") earns no
     credit at any level.
 E4  Do NOT downgrade an objective merely because it uses the words
     "understand", "articulate" or "summarize". Evaluate what the OCCUPATIONAL
     TASK actually requires: a knowledge-oriented objective can earn credit for
     a genuinely knowledge-based task (identifying a pest, recalling a
     regulation), but cannot establish manual performance.
 E5  Physical-performance tasks (harvesting, operating tractors or machinery,
     repairing equipment, mixing or applying pesticide, doing paperwork in the
     field as the whole task) need objectives that establish that performance
     or its directly supporting knowledge. Topical overlap is not enough.
 E6  Judge each task exactly once, by its task_id. Never invent a task id and
     never omit one.
 E7  The program TITLE identifies the subject only; it is not evidence that any
     specific occupational task is taught."""

SCHEMA_A_B = """OUTPUT JSON SCHEMA (exactly one record per task id listed, no other keys)
{
  "soc": "<the O*NET-SOC code shown to you>",
  "score": <0-10 holistic occupational alignment score>,
  "rationale": "<1-3 sentences: which defining responsibilities are supported and which are missing>",
  "items": [
    {"item_type": "task",
     "item_id": "<task_id>",
     "label": "direct" | "partial" | "none" | "uncertain",
     "supporting_objective_ids": ["<objective id>", ...],
     "evidence_quote": "<exact verbatim substring of that objective>",
     "principal_occupational_action": "<what the task principally requires>",
     "supported_competency": "<competency established by the objective>",
     "missing_competency": "<what is not established, or empty>",
     "explanation": "<short justification>"}
  ]
}
The 0-10 score is a holistic judgment about preparation for the occupation's
defining responsibilities. It is NOT an arithmetic function of how many tasks
match, and the occupation description must never be used as evidence that the
program teaches something."""

SCHEMA_C = """OUTPUT JSON SCHEMA (no task rejudgments -- do NOT include an "items" array)
{
  "soc": "<the O*NET-SOC code shown to you>",
  "score": <0-10 holistic occupational alignment score after considering work context>,
  "work_context_fit": "compatible" | "partially_compatible" | "incompatible" | "insufficient_evidence",
  "work_context_evidence": [
    {"dimension": "<one of the dimension keys shown above>",
     "classification": "compatible" | "partially_compatible" | "incompatible" | "suppressed_to_insufficient_evidence",
     "measurement_ids": ["<element_id>", ...],
     "explanation": "<what the measurements show and how/whether program evidence bears on it>"}
  ],
  "elements_that_mattered": ["<element_id>", ...],
  "justified_by_program_evidence": <true|false>,
  "insufficient_evidence_notes": "<conditions the learning objectives say nothing about>",
  "difference_from_condition_b": "<how/why the holistic view differs from the task-only view, or 'no material difference'>",
  "rationale": "<1-3 sentences>"
}
RULES FOR THIS CONDITION
 - Classify a work condition as 'suppressed_to_insufficient_evidence' in a
   dimension row when the objectives simply do not speak to it: UNKNOWN
   instructional preparation is 'insufficient_evidence', never a mismatch.
 - 'incompatible' requires positive program evidence of a real conflict
   (e.g. the objectives imply desk-based work while the occupation is
   entirely outdoor/physical) -- not mere absence of mention.
 - Work Context must NOT change any task judgment or Task Coverage value.
 - Set justified_by_program_evidence=false if your overall assessment moved for
   reasons that the learning objectives do not actually support.
 - Do not compute percentages; do not restate every measurement."""


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(p, rows):
    if not rows:
        return
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def quote_supported(quote: str, objective_text: str) -> bool:
    """The quote must be a verbatim substring of a cited objective."""
    q = norm_ws(quote)
    o = norm_ws(objective_text)
    if not q:
        return False
    if q in o:
        return True
    q2 = q.rstrip(".…").strip()
    return len(q2) >= 20 and q2 in o


# --------------------------------------------------------------------------
def build_packets():
    """Load everything Condition A/B/C need for all ten SOCs."""
    tasks, rels = {}, {}
    for r in rd(os.path.join(OUT, "onet_task_dwa_context.csv")):
        rels.setdefault(r["onetsoc_code"], {}).setdefault(r["task_id"], []).append(r)
    for soc, rows in rels.items():
        seen, out = set(), []
        for tid in sorted(rows, key=lambda t: -float(rows[t][0]["task_importance"])):
            if tid in seen:
                continue
            seen.add(tid)
            first = rows[tid][0]
            out.append({
                "task_id": tid, "task_text": first["task_text"],
                "importance": float(first["task_importance"]),
                "relevance": float(first["task_relevance"] or 0),
                "dwas": [{"dwa_element_id": r["dwa_element_id"],
                          "dwa_name": r["dwa_name"],
                          "dwa_description": r["dwa_description"],
                          "iwa_element_id": r["iwa_element_id"],
                          "iwa_name": r["iwa_name"],
                          "gwa_element_id": r["gwa_element_id"],
                          "gwa_name": r["gwa_name"]}
                         for r in rows[tid] if r["dwa_element_id"]],
            })
        tasks[soc] = out

    profiles = {r["onetsoc_code"]: r for r in
                rd(os.path.join(OUT, "soc_occupation_profiles.csv"))}
    wcp = {}
    for r in rd(os.path.join(OUT, "work_context_profiles.csv")):
        wcp.setdefault(r["onetsoc_code"], []).append(r)

    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    desc = dict(conn.execute("select onetsoc_code, description from occupation_data"))
    conn.close()
    return tasks, profiles, wcp, desc


def program_block(profile) -> str:
    L = ["PROGRAM", f"  Title: {profile['program_title']} "
         f"({profile['award']}, major {profile['major_code']})",
         "  Learning objectives (the ONLY admissible evidence):"]
    for o in profile["objectives"]:
        L.append(f"    {o['objective_id']} (objective {o['objective_number']}): "
                 f"{o['text']}")
    L += ["", "  Program description (context only, never evidence):",
          f"    {profile['program_description']}", ""]
    return "\n".join(L)


def task_block(soc, tasks_for_soc, include_dwa=True) -> str:
    L = [f"ELIGIBLE CORE TASKS ({len(tasks_for_soc)}) -- judge every one, once:"]
    for t in tasks_for_soc:
        L.append(f'  task {t["task_id"]}  [importance {t["importance"]:.2f}, '
                 f'relevance {t["relevance"]:.0f}]')
        L.append(f'      "{t["task_text"]}"')
        if include_dwa:
            for d in t["dwas"]:
                L.append(f'      context DWA {d["dwa_element_id"]}: '
                         f'{d["dwa_name"]}'
                         + (f' -- {d["dwa_description"]}'
                            if d["dwa_description"] and
                            d["dwa_description"] != d["dwa_name"] else ""))
                L.append(f'                 under IWA {d["iwa_element_id"]} '
                         f'"{d["iwa_name"]}" / GWA {d["gwa_element_id"]} '
                         f'"{d["gwa_name"]}"')
            L.append("      (DWA/IWA/GWA describe the activity; they are "
                     "interpretive context and receive no separate credit)")
    L.append("")
    return "\n".join(L)


def make_messages_a(profile, soc, tasks_for_soc):
    user = [
        program_block(profile),
        f"OCCUPATION  {soc}",
        "  (the occupation description is intentionally not provided in this "
        "condition; judge only against the learning objectives)",
        "",
        task_block(soc, tasks_for_soc, include_dwa=True),
        RUBRIC,
        SCHEMA_A_B,
    ]
    sys_msg = ("You are an expert reviewer of community-college career-technical "
               "programs against O*NET occupational requirements. You use only "
               "the evidence presented and never fabricate occupational items, "
               "objective wording, or quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(x for x in user if x)}]


def make_messages_b(profile, soc, tasks_for_soc, soc_description, soc_title):
    msgs = make_messages_a(profile, soc, tasks_for_soc)
    body = msgs[1]["content"]
    insert = (f"\nOCCUPATION  {soc} -- {soc_title}\n"
              f"  OFFICIAL OCCUPATION DESCRIPTION (context for what the "
              f"occupation is; NEVER evidence that the program teaches "
              f"anything):\n    {soc_description}\n")
    body = body.replace(f"OCCUPATION  {soc}",
                        insert.strip(), 1)
    # remove the A-only disclaimer line
    body = body.replace("  (the occupation description is intentionally not "
                        "provided in this condition; judge only against the "
                        "learning objectives)\n", "")
    msgs = [{"role": "system", "content": msgs[0]["content"]},
            {"role": "user", "content": body}]
    return msgs


def make_messages_c(profile, soc, soc_title, soc_description, tasks_for_soc,
                    judgments_b, wc_rows):
    L = [program_block(profile),
         f"OCCUPATION  {soc} -- {soc_title}",
         f"  OFFICIAL OCCUPATION DESCRIPTION:\n    {soc_description}",
         "",
         "TASK JUDGMENTS ALREADY ESTABLISHED (Condition B) -- do not rejudge, "
         "do not change:",
         ]
    for t in tasks_for_soc:
        j = judgments_b.get(t["task_id"])
        if not j:
            continue
        L.append(f'  task {t["task_id"]} [{j["label"]}] (importance '
                 f'{t["importance"]:.2f}) "{t["task_text"]}"')
        if j["evidence_quote"]:
            L.append(f'      evidence: objective {j["supporting_objective_ids"]} '
                     f'-- "{j["evidence_quote"]}"')
        if j["missing_competency"]:
            L.append(f'      missing: {j["missing_competency"]}')
    L += ["",
          "OFFICIAL DWA RELATIONSHIPS (context only):"]
    for t in tasks_for_soc:
        ids = ", ".join(f'{d["dwa_element_id"]} "{d["dwa_name"]}"'
                        for d in t["dwas"])
        L.append(f'  task {t["task_id"]}: {ids}')
    L += ["",
          "SELECTED O*NET WORK CONTEXT MEASUREMENTS",
          "  Scale key: CX = occupation mean on a 1-5 context scale "
          "(NOT importance); CXP = percentage of responses in each category "
          "(NOT importance); CT/CTP = categorical response and its "
          "percentage distribution.",
          ""]
    for r in sorted(wc_rows, key=lambda x: (x["dimension"], x["element_id"])):
        val = (f'{r["value"]} on {r["scale_min"]}-{r["scale_max"]} scale'
               if r["scale_id"] in ("CX", "CT")
               else f'{r["value"]}% in category {r["category"]}')
        L.append(f'  [{r["dimension"]}] {r["element_id"]} '
                 f'"{r["element_name"]}" -- {val} ({r["unit"]})')
        if r["dominant_category"]:
            L.append(f'        dominant response: {r["dominant_category"]}')
    L += ["",
          "ASSESS OCCUPATIONAL SUITABILITY (Conditions A/B already scored the "
          "tasks):",
          "  1. Overall 0-10 occupational alignment score that also weighs "
          "whether this occupation is a realistic program outcome.",
          "  2. work_context_fit: one overall classification.",
          "  3. One entry per dimension key listed above, using the same four "
          "classifications (use 'suppressed_to_insufficient_evidence' inside a "
          "dimension row when the objectives say nothing about that condition).",
          "  4. Which measurements actually mattered, and whether the change in "
          "your view is justified by LEARNING-OBJECTIVE evidence rather than by "
          "the measurements alone.",
          "  5. difference_from_condition_b.",
          "",
          RUBRIC,
          SCHEMA_C]
    sys_msg = ("You are an expert reviewer of community-college career-technical "
               "programs against O*NET occupational requirements. You use only "
               "the evidence presented and never fabricate occupational items, "
               "objective wording, or quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(L)}]


# --------------------------------------------------------------------------
def parse_json(content):
    if content is None:
        raise ValueError("empty content")
    txt = content.strip()
    if txt.startswith("```"):
        txt = txt.split("```")[1]
        if txt.startswith("json"):
            txt = txt[4:]
    i, j = txt.find("{"), txt.rfind("}")
    if i == -1 or j == -1:
        raise ValueError("no JSON object found")
    return json.loads(txt[i:j + 1])


def validate_ab(parsed, soc, tasks_for_soc, profile, has_desc_in_prompt):
    errs = []
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    sc = parsed.get("score")
    if not isinstance(sc, (int, float)) or not (0 <= sc <= 10):
        errs.append(f"score {sc!r} not in 0..10")
    if not str(parsed.get("rationale") or "").strip():
        errs.append("rationale missing")
    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    exp = {t["task_id"] for t in tasks_for_soc}
    seen = []
    obj_ids = {o["objective_id"]: o["text"] for o in profile["objectives"]}
    for it in items:
        tid = str(it.get("item_id"))
        seen.append(tid)
        if it.get("item_type") != "task":
            errs.append(f"item_type must be 'task' (got {it.get('item_type')})")
        lab = it.get("label")
        if lab not in VALID_LABELS:
            errs.append(f"bad label {lab!r} for task {tid}")
        sup = [str(x) for x in (it.get("supporting_objective_ids") or [])]
        quote = str(it.get("evidence_quote") or "")
        if lab in ("direct", "partial"):
            if not sup:
                errs.append(f"{lab} without objective ids: task {tid}")
            bad = [o for o in sup if o not in obj_ids]
            if bad:
                errs.append(f"unknown objective id(s) {bad} on task {tid}")
            if not quote:
                errs.append(f"{lab} without evidence_quote: task {tid}")
            elif not bad:
                if not any(quote_supported(quote, obj_ids[o]) for o in sup):
                    errs.append(f"evidence_quote is not a verbatim substring "
                                f"of the cited objective for task {tid}: "
                                f"{quote[:60]!r}")
            for f in ("principal_occupational_action", "supported_competency",
                      "explanation"):
                if not str(it.get(f) or "").strip():
                    errs.append(f"{lab} missing {f} on task {tid}")
        else:
            if sup:
                errs.append(f"{lab} must not cite objectives: task {tid}")
            if quote:
                errs.append(f"{lab} must not carry evidence_quote: task {tid}")
            if not str(it.get("explanation") or "").strip():
                errs.append(f"{lab} missing explanation: task {tid}")
        # description may inform but never be cited as evidence
        for f in ("principal_occupational_action", "supported_competency",
                  "explanation"):
            v = str(it.get(f) or "")
            if has_desc_in_prompt and v and ("occupation description" in v
                                             or "job description" in v):
                errs.append(f"task {tid} cites the occupation description as "
                            f"evidence in {f}")
    if set(seen) != exp:
        if exp - set(seen):
            errs.append(f"{len(exp - set(seen))} task(s) not judged, first: "
                        f"{sorted(exp - set(seen))[0]}")
        if set(seen) - exp:
            errs.append(f"{len(set(seen) - exp)} fabricated task id(s), first: "
                        f"{sorted(set(seen) - exp)[0]}")
    if len(seen) != len(set(seen)):
        errs.append("duplicate task records")
    return errs


def validate_c(parsed, soc, dims, wc_element_ids):
    errs = []
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    sc = parsed.get("score")
    if not isinstance(sc, (int, float)) or not (0 <= sc <= 10):
        errs.append(f"score {sc!r} not in 0..10")
    if "items" in parsed:
        errs.append("Condition C must not contain an 'items' array "
                    "(no task rejudgment)")
    fit = parsed.get("work_context_fit")
    if fit not in VALID_FIT:
        errs.append(f"work_context_fit {fit!r} invalid")
    rows = parsed.get("work_context_evidence")
    if not isinstance(rows, list):
        errs.append("'work_context_evidence' not a list")
        rows = []
    got = {r.get("dimension") for r in rows}
    missing = {d for d, _ in dims} - got
    if missing:
        errs.append(f"missing dimension rows: {sorted(missing)}")
    extra = got - {d for d, _ in dims}
    if extra:
        errs.append(f"unknown dimension keys: {sorted(extra)}")
    for r in rows:
        if r.get("classification") not in (VALID_FIT | {"suppressed_to_insufficient_evidence"}):
            errs.append(f"bad classification {r.get('classification')!r} in "
                        f"dimension {r.get('dimension')}")
        if not str(r.get("explanation") or "").strip():
            errs.append(f"empty explanation in dimension {r.get('dimension')}")
        for m in (r.get("measurement_ids") or []):
            if m not in wc_element_ids:
                errs.append(f"unknown measurement id {m!r}")
        if r.get("classification") == "incompatible" and not (
                r.get("measurement_ids")):
            errs.append(f"'incompatible' without measurements in "
                        f"{r.get('dimension')}")
    for e in (parsed.get("elements_that_mattered") or []):
        if e not in wc_element_ids:
            errs.append(f"elements_that_mattered cites unknown id {e!r}")
    if not isinstance(parsed.get("justified_by_program_evidence"), bool):
        errs.append("justified_by_program_evidence must be true/false")
    for f in ("insufficient_evidence_notes", "difference_from_condition_b",
              "rationale"):
        if not str(parsed.get(f) or "").strip():
            errs.append(f"{f} missing")
    return errs


# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--reliability", action="store_true",
                    help="independent repeat draws for conditions A and B")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    r4cfg = {"run_id": "run_004", "prompt_version": "pca_task_v1.0"}
    rp = os.path.join(ROOT, "config_run_004.json")
    if os.path.exists(rp):
        r4cfg.update(json.load(open(rp, encoding="utf-8")))

    with open(os.path.join(OUT1, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)
    tasks, profiles, wcp, desc = build_packets()

    order = [r["onetsoc_code"] for r in sorted(
        rd(os.path.join(OUT1, "candidate_soc_rankings.csv")),
        key=lambda r: int(r["retrieval_rank"]))
        if r["judged_top10"] == "Y"]
    if args.reliability:
        order = [s for s in order if s in RELIABILITY_SAMPLE]
        mode = "reliability"
    elif args.pilot:
        order = [s for s in order if s in PILOT]
        mode = "pilot"
    else:
        mode = "full"
    if args.limit:
        order = order[:args.limit]
    print(f"mode: {mode} -- {len(order)} SOC(s): {', '.join(order)}")

    orc.init_credentials(ROOT)
    orc.RUN_LABEL = "run_004"
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    model = cfg["models"]["judge"]
    llm = cfg["llm"]
    draw = 2 if args.reliability else 1
    temp = 0.3 if args.reliability else llm["temperature"]
    print(f"judge {model} | prompt {r4cfg['prompt_version']} | temp {temp} "
          f"| draw {draw}")
    print(f"budget ${budget.spent:.4f} / ${budget.cap:.2f}")

    # resume state
    suf = "_draw2" if draw == 2 else ""
    pa = os.path.join(OUT, f"condition_a_task_judgments{suf}.csv")
    pb = os.path.join(OUT, f"condition_b_task_judgments{suf}.csv")
    pc = os.path.join(OUT, "condition_c_context_evaluations.csv")
    ps = os.path.join(OUT, "condition_scores.csv")

    def _load(path):
        return rd(path) if os.path.exists(path) else []

    JA, JB = _load(pa), _load(pb)
    SC = _load(ps)
    JC = [] if draw == 2 else _load(pc)
    done = {"A": set(), "B": set(), "C": set()}
    for r in SC:
        done.setdefault(r["condition"], set()).add(
            (r["onetsoc_code"], int(r["draw"])))
    print(f"resume (draw {draw}): A={sum(1 for k in done['A'] if k[1]==draw)} "
          f"B={sum(1 for k in done['B'] if k[1]==draw)} "
          f"C={sum(1 for k in done['C'] if k[1]==draw)} "
          f"score rows={len(SC)}")
    os.makedirs(OUT, exist_ok=True)

    # ---- dry run: sizes and cost estimate -------------------------------
    if args.dry_run:
        tot = est = 0
        for soc in order:
            for cond, msgs in (
                    ("A", make_messages_a(profile, soc, tasks[soc])),
                    ("B", make_messages_b(profile, soc, tasks[soc],
                                          desc[soc], profiles[soc]["occupation_title"])),
                    ("C", make_messages_c(profile, soc,
                                          profiles[soc]["occupation_title"],
                                          desc[soc], tasks[soc],
                                          {t["task_id"]: {
                                              "label": "partial",
                                              "evidence_quote": "",
                                              "supporting_objective_ids": "",
                                              "missing_competency": ""}
                                           for t in tasks[soc]},
                                          wcp[soc]))):
                tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
                cap = llm["max_tokens_independent"]
                est += tok / 1e6 * orc.price_for(model, "input")
                est += cap / 1e6 * orc.price_for(model, "output")
                tot += tok
                print(f"  {soc} cond {cond}: ~{tok:,} prompt tokens")
        print(f"  {len(order)*3} calls, ~{tot:,} prompt tokens, "
              f"upper-bound ${est:.4f}")
        print(f"  spent so far: ${budget.spent:.4f} / ${budget.cap:.2f}")
        return 0

    failures = []
    for n, soc in enumerate(order, start=1):
        title = profiles[soc]["occupation_title"]
        tj = tasks[soc]
        # ---------------- Condition A ----------------
        if (soc, draw) not in done["A"]:
            if budget.remaining <= 0:
                break
            msgs = make_messages_a(profile, soc, tj)
            if soc == order[0]:
                _save_packet("a", msgs)
            res, parsed = _call(model, msgs, budget, llm, temp, draw,
                                lambda p: validate_ab(p, soc, tj, profile, False),
                                failures, soc, "A")
            if parsed:
                SC.append(_score_row(soc, "A", parsed, res, r4cfg, model, llm,
                                     temp, draw, len(tj), 0))
                for it in parsed["items"]:
                    JA.append(_judg_row(soc, title, "A", it, tj, profile,
                                        r4cfg, model, res, draw, temp))
                _checkpoint(pa, JA, ps, SC)
                print(f"  [{n}/{len(order)}] {soc} A score={parsed['score']} "
                      f"items={len(parsed['items'])}/{len(tj)} "
                      f"tok={res['usage'].get('prompt_tokens')}/"
                      f"{res['usage'].get('completion_tokens')} "
                      f"${float(res['cost_usd']):.5f} left=${budget.remaining:.4f}")
        else:
            print(f"  [{n}/{len(order)}] {soc} A already done")

        # ---------------- Condition B ----------------
        if (soc, draw) not in done["B"]:
            if budget.remaining <= 0:
                break
            msgs = make_messages_b(profile, soc, tj, desc[soc], title)
            if soc == order[0]:
                _save_packet("b", msgs)
            res, parsed = _call(model, msgs, budget, llm, temp, draw,
                                lambda p: validate_ab(p, soc, tj, profile, True),
                                failures, soc, "B")
            if parsed:
                SC.append(_score_row(soc, "B", parsed, res, r4cfg, model, llm,
                                     temp, draw, len(tj), len(desc[soc])))
                for it in parsed["items"]:
                    JB.append(_judg_row(soc, title, "B", it, tj, profile,
                                        r4cfg, model, res, draw, temp))
                _checkpoint(pb, JB, ps, SC)
                print(f"  [{n}/{len(order)}] {soc} B score={parsed['score']} "
                      f"items={len(parsed['items'])}/{len(tj)} "
                      f"tok={res['usage'].get('prompt_tokens')}/"
                      f"{res['usage'].get('completion_tokens')} "
                      f"${float(res['cost_usd']):.5f} left=${budget.remaining:.4f}")
        else:
            print(f"  [{n}/{len(order)}] {soc} B already done")

        # ---------------- Condition C ----------------
        if args.reliability:
            continue
        if (soc, draw) not in done["C"]:
            if budget.remaining <= 0:
                break
            jb = {r["task_id"]: r for r in JB
                  if r["onetsoc_code"] == soc and int(r["draw"]) == draw}
            if not jb:
                print(f"  {soc} C skipped: no Condition B judgments yet")
                continue
            msgs = make_messages_c(profile, soc, title, desc[soc], tj, jb,
                                   wcp[soc])
            if soc == order[0]:
                _save_packet("c", msgs)
            wce = {r["element_id"] for r in wcp[soc]}
            res, parsed = _call(
                model, msgs, budget, llm, temp, draw,
                lambda p: validate_c(p, soc, WC_DIMENSIONS, wce),
                failures, soc, "C")
            if parsed:
                SC.append(_score_row(soc, "C", parsed, res, r4cfg, model, llm,
                                     temp, draw, len(tj), len(desc[soc])))
                for r in parsed["work_context_evidence"]:
                    meas = [m for m in (r.get("measurement_ids") or [])
                            if m in wce]
                    JC.append({
                        "run_id": "run_004",
                        "program_key": profile["program_key"],
                        "onetsoc_code": soc, "soc6": soc[:7],
                        "retrieval_rank": profiles[soc]["retrieval_rank"],
                        "draw": draw,
                        "dimension": r["dimension"],
                        "dimension_label": dict(WC_DIMENSIONS).get(
                            r["dimension"], ""),
                        "classification": r["classification"],
                        "measurement_ids": "|".join(meas),
                        "explanation": r["explanation"],
                        "overall_work_context_fit":
                            parsed["work_context_fit"],
                        "score_condition_c": parsed["score"],
                        "score_condition_b": next(
                            (s["llm_score"] for s in SC
                             if s["onetsoc_code"] == soc
                             and s["condition"] == "B"
                             and int(s["draw"]) == draw), ""),
                        "elements_that_mattered": "|".join(
                            parsed.get("elements_that_mattered") or []),
                        "justified_by_program_evidence":
                            parsed["justified_by_program_evidence"],
                        "insufficient_evidence_notes":
                            parsed["insufficient_evidence_notes"],
                        "difference_from_condition_b":
                            parsed["difference_from_condition_b"],
                        "rationale": parsed["rationale"],
                        "model": model,
                        "prompt_version": r4cfg["prompt_version"],
                        "response_id": res.get("response_id", ""),
                        "cost_usd": res.get("cost_usd", ""),
                        "prompt_tokens": (res.get("usage") or {}).get(
                            "prompt_tokens", ""),
                        "completion_tokens": (res.get("usage") or {}).get(
                            "completion_tokens", ""),
                    })
                _checkpoint(pc, JC, ps, SC)
                print(f"  [{n}/{len(order)}] {soc} C score={parsed['score']} "
                      f"fit={parsed['work_context_fit']} "
                      f"justified={parsed['justified_by_program_evidence']} "
                      f"${float(res['cost_usd']):.5f} "
                      f"left=${budget.remaining:.4f}")
        else:
            print(f"  [{n}/{len(order)}] {soc} C already done")

    if failures:
        p = os.path.join(OUT, "condition_validation_failures.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"WROTE {p}")

    print(f"\nscores: {len(SC)} rows | A={len(JA)} B={len(JB)} judgment rows "
          f"| C={len(JC)} context rows")
    print(f"budget: ${budget.spent:.4f} / ${budget.cap:.2f}")
    return 4 if failures else 0


def _score_row(soc, cond, parsed, res, r4cfg, model, llm, temp, draw,
               n_tasks, desc_len):
    u = res.get("usage") or {}
    return {
        "run_id": "run_004", "onetsoc_code": soc, "soc6": soc[:7],
        "condition": cond, "draw": draw, "llm_score": parsed["score"],
        "llm_rationale": parsed.get("rationale", ""),
        "work_context_fit": parsed.get("work_context_fit", ""),
        "n_items_judged": len(parsed.get("items") or []),
        "n_expected_items": n_tasks,
        "soc_description_in_prompt": "Y" if cond in ("B", "C") else "N",
        "work_context_in_prompt": "Y" if cond == "C" else "N",
        "n_tasks_sent": n_tasks, "soc_description_chars": desc_len,
        "model": model, "prompt_version": r4cfg["prompt_version"],
        "temperature": temp, "max_tokens": llm["max_tokens_independent"],
        "response_id": res.get("response_id", ""),
        "prompt_tokens": u.get("prompt_tokens", ""),
        "completion_tokens": u.get("completion_tokens", ""),
        "reasoning_tokens": (u.get("completion_tokens_details") or {}).get(
            "reasoning_tokens", ""),
        "cost_usd": res.get("cost_usd", ""),
        "latency_s": res.get("latency_s", ""),
        "finish_reason": res.get("finish_reason", ""),
        "cache_hit": res.get("cache_hit", False),
        "cache_key": res.get("cache_key", ""),
    }


def _judg_row(soc, title, cond, it, tj, profile, r4cfg, model, res, draw, temp):
    t = next(x for x in tj if x["task_id"] == str(it["item_id"]))
    return {
        "run_id": "run_004", "program_key": profile["program_key"],
        "onetsoc_code": soc, "soc6": soc[:7], "condition": cond, "draw": draw,
        "task_id": str(it["item_id"]), "task_text": t["task_text"],
        "task_importance": t["importance"], "task_relevance": t["relevance"],
        "in_denominator": "Y",
        "label": it["label"], "credit": CREDIT[it["label"]],
        "supporting_objective_ids": "|".join(
            it.get("supporting_objective_ids") or []),
        "evidence_quote": it.get("evidence_quote", ""),
        "principal_occupational_action": it.get("principal_occupational_action", ""),
        "supported_competency": it.get("supported_competency", ""),
        "missing_competency": it.get("missing_competency", ""),
        "explanation": it.get("explanation", ""),
        "model": model, "prompt_version": r4cfg["prompt_version"],
        "temperature": temp,
        "response_id": res.get("response_id", ""),
    }


def _checkpoint(path_judg, judg_rows, path_scores, score_rows):
    write_csv(path_judg, judg_rows)
    write_csv(path_scores, score_rows)


def _save_packet(cond, msgs):
    txt = "\n\n".join(m["content"] for m in msgs)
    with open(os.path.join(OUT, f"prompt_packet_round4_condition_{cond}.txt"),
              "w", encoding="utf-8") as fh:
        fh.write(txt)


def _call(model, msgs, budget, llm, temp, draw, validator, failures, soc, cond):
    for attempt in range(MAX_RETRIES + 1):
        res = orc.chat(model, msgs, budget, temperature=temp,
                       max_tokens=llm["max_tokens_independent"],
                       response_format=llm.get("response_format"),
                       cache_dir=LLM_CACHE, timeout=900,
                       cache_salt=("draw2" if draw == 2 else ""),
                       record_extra={"condition": cond, "draw": draw})
        content = res["content"]
        try:
            parsed = parse_json(content)
            errs = validator(parsed)
        except Exception as exc:
            parsed, errs = None, [f"JSON parse error: {exc}"]
        if not errs:
            return res, parsed
        if attempt == MAX_RETRIES:
            failures.append({"soc": soc, "condition": cond, "errors": errs[:15]})
            print(f"  !! {soc} condition {cond} FAILED: {errs[0]}")
            return res, None
        print(f"  retrying {soc} {cond}: {errs[0]}")
        msgs = msgs + [{"role": "assistant", "content": content},
                       {"role": "user", "content":
                        "Your JSON failed validation. Fix ONLY what is needed "
                        "and return the complete corrected JSON in the same "
                        "schema:\n- " + "\n- ".join(errs[:15])}]
    return res, None


if __name__ == "__main__":
    orc.RUN_LABEL = "run_004"
    raise SystemExit(main())