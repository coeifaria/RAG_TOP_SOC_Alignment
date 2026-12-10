#!/usr/bin/env python
"""Round 6, Experiments B and C: verified course-level evidence -> DWAs / Tasks.

    uv run --with numpy --with requests python scripts/44_course_evaluate.py --target dwa --dry-run
    uv run --with numpy --with requests python scripts/44_course_evaluate.py --target dwa --pilot
    uv run --with numpy --with requests python scripts/44_course_evaluate.py --target dwa
    uv run --with numpy --with requests python scripts/44_course_evaluate.py --target task --pilot
    uv run --with numpy --with requests python scripts/44_course_evaluate.py --target task
    ... add --reliability for an independent re-draw of either target

The two targets are SEPARATE conditions with independently built prompts:
no DWA judgment is copied into a task judgment and vice versa. Round 4's
PLO->Task baseline is never touched.

Evidence packet (identical for both targets, so the target granularity is the
only difference): the 21 official program courses of the verified Madera
Community College program with required/conditional status and, for each, its
verbatim official catalog description (evidence tier 4). Tiers 1-3 (course
objective, course content outline, assessment) are unavailable and are
stated as unavailable inside the prompt rather than being invented.

Outputs (outputs/run_006/):
    course_dwa_judgments.csv / course_task_judgments.csv
    course_dwa_scores.csv    / course_task_scores.csv
    prompt_packet_round6_condition_{b,c}.txt   (sanitized, no credentials)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)

import openrouter_client as orc  # noqa: E402

OUT1 = os.path.join(ROOT, "outputs")
OUT6 = os.path.join(OUT1, "run_006")
CACHE = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE, "llm_responses_run_006")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")

CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
VALID_LABELS = set(CREDIT)
MAX_RETRIES = 2
TARGET_COND = {"dwa": "B", "task": "C"}

RUBRIC_TEMPLATE = """STRICT EVIDENCE RUBRIC (Round 6, Condition {cond}, target: {target})

You are given VERIFIED COURSE-LEVEL CURRICULUM EVIDENCE for one program:
the official courses, their required/elective status, and each course's
official catalog description (evidence tier 4). Evaluate that evidence
against the occupation's {target}.

EVIDENCE HIERARCHY (tiers are NOT equally strong)
  tier 1  course objective / learning outcome   strongest: states what
          students are expected to learn or do
  tier 2  course content outline                subject matter covered;
          may not establish an assessed competency
  tier 3  assessment / performance requirement  strongest for demonstrated
          performance, if the official record describes one
  tier 4  catalog description                   context; often too broad to
          justify activity credit on its own
  In this packet ONLY tier 4 is available. Tiers 1-3 are recorded as
  unavailable. Do not invent course objectives, content outlines or
  assessment requirements.

LABELS
  direct    (credit 1.0)  The evidence explicitly establishes that students
                          are taught to perform the {targetSing} described,
                          not merely its subject matter.
  partial   (credit 0.5)  The evidence establishes a substantive,
                          identifiable component of the {targetSing}, but
                          significant parts remain unsupported.
  none      (credit 0.0)  No course evidence establishes a meaningful
                          component of the {targetSing}.
  uncertain (credit 0.0)  The evidence is ambiguous or insufficient. Keep
                          distinct from 'none'.

EVIDENCE RULES
 E1  Evidence must come from a COURSE RECORD in this packet: a course code,
     its status, and its verbatim official catalog description. Never cite
     the program title, the occupation title or description, the
     {targetText} wording itself, a presumed license, or world knowledge.
 E2  For every 'direct' or 'partial' you MUST return all of:
       item_id                  the exact {idField} shown to you
       course_control_number    the COCI course control number of the course
                                you rely on
       course_code              e.g. "PLS 6"
       course_name_institution  course title + institution
       evidence_type            "catalog_description" (the only tier present)
       evidence_quote           an EXACT VERBATIM substring of that course's
                                catalog description
       supported_occupational_activity  what the evidence does establish
       missing_occupational_competency  what it does not establish ("" if direct)
       required_elective_status must echo the status shown for that course
       pathway_applicability    "guaranteed" (required for all pathways) or
                                "conditional" (elective/alternative pathway)
       explanation              short justification
     For 'none' and 'uncertain' all evidence fields above must be empty and
     credit must be 0.0; explanation is still required.
 E3  TOPIC IS NOT COMPETENCE. A description that merely names a subject
     (e.g. "pesticides", "irrigation") does not establish that students are
     taught to PERFORM the activity. A tier-4 description may earn 'direct'
     only if it explicitly describes students doing the activity.
 E4  Only one course need support a judgment, but record the specific course
     you rely on; never merge several courses into an unnamed "the
     curriculum".
 E5  Judge every {targetText} exactly once by its {idField}. Never invent an
     id, never omit one.
 E6  Pathway honesty: evidence from a conditional (elective) course is still
     reportable, but must be marked 'conditional' so required-course evidence
     stays distinguishable."""

SCHEMA_TEMPLATE = """OUTPUT JSON SCHEMA (exactly one record per {idField} listed)
{{
  "soc": "<the O*NET-SOC code shown to you>",
  "condition": "{cond}",
  "items": [
    {{"item_type": "{target}",
      "item_id": "<{idField}>",
      "label": "direct" | "partial" | "none" | "uncertain",
      "credit": <1.0 | 0.5 | 0.0>,
      "course_control_number": "<COCI course control number or empty>",
      "course_code": "<e.g. PLS 6 or empty>",
      "course_name_institution": "<course title + institution or empty>",
      "evidence_type": "catalog_description" or "",
      "evidence_quote": "<exact verbatim substring of that course's description or empty>",
      "supported_occupational_activity": "<what is established>",
      "missing_occupational_competency": "<what is not established, or empty>",
      "required_elective_status": "required_all_pathways" | "conditional_selection_rule_unpublished" | "",
      "pathway_applicability": "guaranteed" | "conditional" | "",
      "explanation": "<short justification>"}}
  ],
  "notes": "<1-2 sentences: how much of this program's course evidence reaches this occupation>"
}}
No 0-10 score is used in this condition."""


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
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


def quote_supported(quote: str, text: str) -> bool:
    q = norm_ws(quote)
    o = norm_ws(text)
    if not q:
        return False
    if q in o:
        return True
    q2 = q.rstrip(".…").strip()
    return len(q2) >= 20 and q2 in o


# ------------------------------------------------------------------ packets
def load_course_evidence():
    rows = [r for r in rd(os.path.join(OUT6, "course_objectives_verified.csv"))
            if r["status"] == "available" and r["usable_for_scoring"] == "Y"]
    out = {}
    for r in rows:
        out.setdefault(r["course_code"], r)
    return out


def load_targets(target):
    if target == "dwa":
        src = os.path.join(OUT6, "onet_soc_dwa_inventory.csv")
        out = {}
        for r in rd(src):
            out.setdefault(r["onetsoc_code"], []).append(r)
        for soc in out:
            out[soc].sort(key=lambda r: (-int(r["n_linked_core_tasks"]),
                                         r["dwa_element_id"]))
        return out
    # Core Tasks, same eligible denominator as Rounds 1/4/5
    from collections import defaultdict
    ctx = rd(os.path.join(OUT1, "run_004", "onet_task_dwa_context.csv"))
    first = {}
    for r in ctx:
        first.setdefault((r["onetsoc_code"], r["task_id"]), r)
    out = defaultdict(list)
    for (soc, tid), r in first.items():
        out[soc].append({
            "task_id": tid, "task_text": r["task_text"],
            "task_importance": r["task_importance"],
            "task_relevance": r["task_relevance"],
            "n_dwas_for_this_task": r["task_n_dwas"],
        })
    for soc in out:
        out[soc].sort(key=lambda r: (-float(r["task_importance"]),
                                     r["task_id"]))
    return dict(out)


def course_block(evidence) -> str:
    L = [f"VERIFIED COURSE-LEVEL CURRICULUM EVIDENCE -- "
         f"{len(evidence)} official courses of Madera Community College "
         "program M.8281.CA (catalog 2026-2027):",
         "  Each course shows: required/elective status, COCI course control",
         "  number, units, and its official catalog description (tier 4).",
         "  TIERS 1-3 (course objectives / content outlines / assessments) "
         "are NOT available for any course -- they are unpublished in the "
         "sources used and must not be invented.",
         ""]
    for code in sorted(evidence,
                       key=lambda c: (evidence[c]["required_elective_status"],
                                      c)):
        e = evidence[code]
        role = ("REQUIRED for all pathways"
                if e["required_elective_status"] == "required_all_pathways"
                else "CONDITIONAL (elective/alternative pathway)")
        L.append(f'  {e["course_control_number"]} | {code} '
                 f'"{e["course_title"]}" | {role} | '
                 f'{e["evidence_type"]} (tier 4)')
        L.append(f'      "{e["evidence_text_verbatim"]}"')
    L.append("")
    return "\n".join(L)


def program_header() -> str:
    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)
    return ("\n".join([
        "PROGRAM (verified identity)",
        "  College: Madera Community College | control number 43705 | "
        "major M.8281.CA | Certificate of Achievement | catalog 2026-2027",
        f"  Title: {profile['program_title']}",
        "  The program title and its four program-level learning objectives "
        "are CONTEXT ONLY in this condition: every credit point must trace "
        "to a course record below.",
        ""])) + "\n"


def make_messages(target, soc, soc_title, soc_desc, targets, evidence):
    if target == "dwa":
        cond, tgt_desc = "B", "Detailed Work Activities (DWAs)"
        tgt_sing, id_field = "activity", "dwa_element_id"
        tgt_list = [f'  dwa {r["dwa_element_id"]}'
                    f'\n      "{r["dwa_text"]}"' for r in targets]
        head = (f"OCCUPATION-SPECIFIC O*NET DETAILED WORK ACTIVITIES "
                f"({len(targets)}) -- judge every one, exactly once:")
    else:
        cond, tgt_desc = "C", "occupation-specific Core Tasks"
        tgt_sing, id_field = "task", "task_id"
        tgt_list = [f'  task {r["task_id"]} '
                    f'[importance {float(r["task_importance"]):.2f}]'
                    f'\n      "{r["task_text"]}"' for r in targets]
        head = (f"OCCUPATION-SPECIFIC O*NET CORE TASKS ({len(targets)}) -- "
                "judge every one, exactly once:")
    body = [program_header(),
            course_block(evidence),
            f"OCCUPATION  {soc} -- {soc_title}",
            "  OFFICIAL OCCUPATION DESCRIPTION (context only; NEVER evidence "
            "that the program teaches anything):",
            f"    {soc_desc}",
            "",
            head, ""] + tgt_list + ["",
            RUBRIC_TEMPLATE.format(cond=cond, target=tgt_desc,
                                   targetSing=tgt_sing, idField=id_field,
                                   targetText=tgt_desc),
            SCHEMA_TEMPLATE.format(cond=cond, target=target,
                                   idField=id_field)]
    sys_msg = ("You are an expert reviewer of community-college "
               "career-technical curriculum against O*NET occupational "
               "content. You use only the evidence presented and never "
               "fabricate course records, occupational items, or "
               "quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(x for x in body if x)}]


# ------------------------------------------------------------------ validate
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


def validate(parsed, target, soc, rows, evidence):
    cond = TARGET_COND[target]
    errs = []
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    if parsed.get("condition") != cond:
        errs.append(f"condition {parsed.get('condition')!r} != {cond}")
    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    if target == "dwa":
        exp = {r["dwa_element_id"] for r in rows}
        id_field = "dwa_element_id"
    else:
        exp = {r["task_id"] for r in rows}
        id_field = "task_id"
    by_code = {e["course_control_number"]: e for e in evidence.values()}
    seen = []
    for it in items:
        eid = str(it.get("item_id"))
        seen.append(eid)
        if it.get("item_type") != target:
            errs.append(f"item_type must be {target!r} on {eid}")
        lab = it.get("label")
        if lab not in VALID_LABELS:
            errs.append(f"bad label {lab!r} on {eid}")
        credit = it.get("credit")
        if not isinstance(credit, (int, float)) or \
                abs(float(credit) - CREDIT.get(lab, -1)) > 1e-9:
            errs.append(f"credit {credit!r} inconsistent with label {lab!r} "
                        f"on {eid}")
        cn = str(it.get("course_control_number") or "")
        code = str(it.get("course_code") or "")
        quote = str(it.get("evidence_quote") or "")
        etype = str(it.get("evidence_type") or "")
        role = str(it.get("required_elective_status") or "")
        path = str(it.get("pathway_applicability") or "")
        if lab in ("direct", "partial"):
            if cn not in by_code:
                errs.append(f"unknown/empty course_control_number {cn!r} on "
                            f"{eid}")
            else:
                ev = by_code[cn]
                if code != ev["course_code"]:
                    errs.append(f"course_code {code!r} does not match "
                                f"control number {cn} on {eid}")
                if role != ev["required_elective_status"]:
                    errs.append(f"required_elective_status {role!r} != "
                                f"{ev['required_elective_status']} on {eid}")
                want_path = ("guaranteed" if role == "required_all_pathways"
                             else "conditional")
                if path != want_path:
                    errs.append(f"pathway_applicability {path!r} != "
                                f"{want_path!r} on {eid}")
                if not quote:
                    errs.append(f"{lab} without evidence_quote on {eid}")
                elif not quote_supported(quote, ev["evidence_text_verbatim"]):
                    errs.append(f"evidence_quote is not a verbatim substring "
                                f"of {ev['course_code']}'s catalog "
                                f"description on {eid}: {quote[:60]!r}")
            if etype != "catalog_description":
                errs.append(f"evidence_type must be catalog_description (only "
                            f"available tier); got {etype!r} on {eid}")
            for f in ("supported_occupational_activity", "explanation"):
                if not str(it.get(f) or "").strip():
                    errs.append(f"{lab} missing {f} on {eid}")
            if float(credit or 0) <= 0:
                errs.append(f"{lab} must carry positive credit on {eid}")
        else:
            if cn or code or quote or etype or role or path:
                errs.append(f"{lab} must carry no course evidence on {eid}")
            if float(credit or 0) != 0.0:
                errs.append(f"{lab} must carry credit 0.0 on {eid}")
            if not str(it.get("explanation") or "").strip():
                errs.append(f"{lab} missing explanation on {eid}")
        for f in ("supported_occupational_activity",
                  "missing_occupational_competency", "explanation"):
            v = str(it.get(f) or "").lower()
            if "occupation description" in v or "program title" in v:
                errs.append(f"{eid} cites {f} as evidence")
    if set(seen) != set(exp):
        miss, extra = set(exp) - set(seen), set(seen) - set(exp)
        if miss:
            errs.append(f"{len(miss)} {id_field}(s) not judged, first: "
                        f"{sorted(miss)[0]}")
        if extra:
            errs.append(f"{len(extra)} fabricated id(s), first: "
                        f"{sorted(extra)[0]}")
    if len(seen) != len(set(seen)):
        errs.append(f"duplicate {target} records")
    return errs


# ------------------------------------------------------------------ main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["dwa", "task"], required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--reliability", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    target = args.target
    cond = TARGET_COND[target]

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    r6cfg = {"run_id": "run_006", "prompt_version": "pca_dwa_v1.0"}
    p = os.path.join(ROOT, "config_run_006.json")
    if os.path.exists(p):
        r6cfg.update(json.load(open(p, encoding="utf-8")))

    evidence = load_course_evidence()
    targets = load_targets(target)
    import sqlite3
    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    desc = dict(conn.execute("select onetsoc_code, description "
                             "from occupation_data"))
    conn.close()
    ranks = rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    title_by = {r["onetsoc_code"]: r["title"] for r in ranks}
    order = [r["onetsoc_code"] for r in
             sorted(ranks, key=lambda x: int(x["retrieval_rank"]))
             if r["judged_top10"] == "Y"]
    if args.reliability:
        order = [s for s in order
                 if s in r6cfg.get("reliability_sample", [])]
        mode = "reliability"
    elif args.pilot:
        order = [s for s in order if s in r6cfg.get("pilot_socs", [])]
        mode = "pilot"
    else:
        mode = "full"
    if args.limit:
        order = order[:args.limit]
    print(f"condition {cond} (course -> {target}) | mode {mode} -- "
          f"{len(order)} SOC(s); {len(evidence)} course evidence rows")

    orc.init_credentials(ROOT)
    orc.RUN_LABEL = "run_006"
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    model = cfg["models"]["judge"]
    llm = cfg["llm"]
    draw = 2 if args.reliability else 1
    temp = 0.3 if args.reliability else llm["temperature"]
    print(f"judge {model} | prompt {r6cfg['prompt_version']} | temp {temp} "
          f"| draw {draw}")
    print(f"budget ${budget.spent:.4f} / ${budget.cap:.2f} "
          f"(remaining ${budget.remaining:.4f})")

    suf = "_draw2" if draw == 2 else ""
    pj = os.path.join(OUT6, f"course_{target}_judgments{suf}.csv")
    ps = os.path.join(OUT6, f"course_{target}_scores.csv")

    def _load(path):
        return rd(path) if os.path.exists(path) else []

    J, SC = _load(pj), _load(ps)
    done = {(r["onetsoc_code"], int(r["draw"])) for r in SC}
    print(f"resume (draw {draw}): {sum(1 for k in done if k[1]==draw)} done, "
          f"{len(J)} rows")
    os.makedirs(OUT6, exist_ok=True)

    if args.dry_run:
        tot = est = 0
        for soc in order:
            msgs = make_messages(target, soc, title_by[soc], desc[soc],
                                 targets[soc], evidence)
            tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
            est += tok / 1e6 * orc.price_for(model, "input")
            est += llm["max_tokens_independent"] / 1e6 * orc.price_for(
                model, "output")
            tot += tok
            print(f"  {soc}: {len(targets[soc])} {target}s, "
                  f"~{tok:,} prompt tokens")
        print(f"  {len(order)} calls, ~{tot:,} prompt tokens, "
              f"upper-bound ${est:.4f}")
        print(f"  spent so far: ${budget.spent:.4f} / ${budget.cap:.2f}")
        return 0

    failures = []
    packet = False
    for i, soc in enumerate(order, start=1):
        if (soc, draw) in done:
            print(f"  [{i}/{len(order)}] {soc} already done")
            continue
        if budget.remaining <= 0:
            print("  budget exhausted -- stopping")
            break
        rows = targets[soc]
        msgs = make_messages(target, soc, title_by[soc], desc[soc], rows,
                             evidence)
        if not packet and draw == 1:
            with open(os.path.join(OUT6,
                                   "prompt_packet_round6_condition_"
                                   f"{cond.lower()}.txt"),
                      "w", encoding="utf-8") as fh:
                fh.write("\n\n".join(m["content"] for m in msgs))
            packet = True
        res, parsed = _call(model, msgs, budget, llm, temp, draw,
                            lambda x: validate(x, target, soc, rows,
                                               evidence),
                            failures, soc, cond)
        if not parsed:
            continue
        u = res.get("usage") or {}
        SC.append({
            "run_id": "run_006", "onetsoc_code": soc, "soc6": soc[:7],
            "condition": cond, "target": target, "draw": draw,
            "n_items_sent": len(rows),
            "n_items_judged": len(parsed.get("items") or []),
            "positive_matches": sum(1 for it in parsed["items"]
                                    if it["label"] in ("direct", "partial")),
            "positive_required_courses": sum(
                1 for it in parsed["items"]
                if it["label"] in ("direct", "partial")
                and it.get("required_elective_status") ==
                "required_all_pathways"),
            "positive_conditional_courses": sum(
                1 for it in parsed["items"]
                if it["label"] in ("direct", "partial")
                and it.get("required_elective_status") !=
                "required_all_pathways"),
            "n_course_evidence_rows": len(evidence),
            "evidence_tiers_in_prompt": "4 only (tiers 1-3 unavailable)",
            "notes": parsed.get("notes", ""),
            "model": model, "prompt_version": r6cfg["prompt_version"],
            "temperature": temp,
            "max_tokens": llm["max_tokens_independent"],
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
        })
        meta = {r.get("dwa_element_id") or r.get("task_id"): r for r in rows}
        for it in parsed["items"]:
            J.append(_judg_row(soc, target, cond, it, meta, r6cfg, model,
                               res, draw, temp))
        write_csv(pj, J)
        write_csv(ps, SC)
        npos = sum(1 for it in parsed["items"]
                   if it["label"] in ("direct", "partial"))
        print(f"  [{i}/{len(order)}] {soc} items={len(parsed['items'])}/"
              f"{len(rows)} pos={npos} tok={u.get('prompt_tokens')}/"
              f"{u.get('completion_tokens')} "
              f"${float(res['cost_usd']):.5f} "
              f"left=${budget.remaining:.4f}")

    if failures:
        fp = os.path.join(OUT6, f"course_{target}_validation_failures.json")
        with open(fp, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"WROTE {fp}")
    print(f"\njudgments: {len(J)} rows | score rows: {len(SC)}")
    print(f"budget: ${budget.spent:.4f} / ${budget.cap:.4f}")
    return 4 if failures else 0


def _judg_row(soc, target, cond, it, meta, r6cfg, model, res, draw, temp):
    eid = str(it["item_id"])
    m = meta[eid]
    if target == "dwa":
        item_fields = {
            "dwa_element_id": eid, "dwa_text": m["dwa_text"],
            "iwa_element_id": m["iwa_element_id"],
            "gwa_element_id": m["gwa_element_id"],
            "n_linked_core_tasks": m["n_linked_core_tasks"],
            "linked_core_task_ids": m["linked_core_task_ids"],
            "item_importance": "",
            "item_relevance": "",
        }
    else:
        item_fields = {
            "dwa_element_id": "", "dwa_text": "",
            "iwa_element_id": "", "gwa_element_id": "",
            "n_linked_core_tasks": m.get("n_dwas_for_this_task", ""),
            "linked_core_task_ids": "",
            "item_importance": m["task_importance"],
            "item_relevance": m["task_relevance"],
            "task_id": eid,
        }
    return {
        "run_id": "run_006", "program_key": "pca_m8281ca",
        "onetsoc_code": soc, "soc6": soc[:7],
        "condition": cond, "target": target, "evidence_source": "course",
        "draw": draw,
        **item_fields,
        "item_text": (m.get("dwa_text") if target == "dwa"
                      else m.get("task_text", "")),
        "in_denominator": "Y",
        "label": it["label"], "credit": it["credit"],
        "course_control_number": it.get("course_control_number", ""),
        "course_code": it.get("course_code", ""),
        "course_name_institution": it.get("course_name_institution", ""),
        "evidence_type": it.get("evidence_type", ""),
        "evidence_quote": it.get("evidence_quote", ""),
        "supported_occupational_activity":
            it.get("supported_occupational_activity", ""),
        "missing_occupational_competency":
            it.get("missing_occupational_competency", ""),
        "required_elective_status": it.get("required_elective_status", ""),
        "pathway_applicability": it.get("pathway_applicability", ""),
        "explanation": it.get("explanation", ""),
        "round4_baseline_untouched": "Y (PLO->Task judgments not modified)",
        "model": model, "prompt_version": r6cfg["prompt_version"],
        "temperature": temp, "response_id": res.get("response_id", ""),
    }


def _call(model, msgs, budget, llm, temp, draw, validator, failures, soc,
          cond):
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
            failures.append({"soc": soc, "condition": cond,
                             "errors": errs[:15]})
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
    orc.RUN_LABEL = "run_006"
    raise SystemExit(main())
