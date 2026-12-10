#!/usr/bin/env python
"""Round 6.2 Step 2 -- LLM evaluation of two programs under two rubrics.

    uv run --with numpy --with requests python scripts/61_round62_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/61_round62_evaluate.py --pilot
    uv run --with numpy --with requests python scripts/61_round62_evaluate.py
    uv run --with numpy --with requests python scripts/61_round62_evaluate.py --reliability
    uv run --with numpy --with requests python scripts/61_round62_evaluate.py --synthetic
    uv run --with numpy --with requests python scripts/61_round62_evaluate.py --sensitivity

Primary conditions (PLOs only, one variable at a time):

    A1  Environmental Horticulture + STRICT Round 6.1 rubric
    A2  Environmental Horticulture + CALIBRATED action-based rubric
    B1  Pest Control Advisor      + STRICT Round 6.1 rubric
    B2  Pest Control Advisor      + CALIBRATED action-based rubric

Within a program-SOC pair the evidence packet (program header, PLOs, SOC
title/description, Core Task statements + importance) is byte-identical
across rubrics; only the rubric block differs. The strict rubric is imported
from scripts/51_selectivity_evaluate.py unchanged.

Optional: --sensitivity (condition A3, EH PLOs + 4 required course excerpts
under the Round 6.1 fixed evidence rule) and --synthetic (explicitly
synthetic PLOs, reported separately, never production coverage).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)

import openrouter_client as orc  # noqa: E402

import importlib.util
_spec = importlib.util.spec_from_file_location(
    "s60", os.path.join(SCRIPTS, "60_round62_extract.py"))
m60 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m60)
_spec51 = importlib.util.spec_from_file_location(
    "s51", os.path.join(SCRIPTS, "51_selectivity_evaluate.py"))
m51 = importlib.util.module_from_spec(_spec51)
_spec51.loader.exec_module(m51)

STRICT_RUBRIC = m51.RUBRIC          # byte-for-byte Round 6.1 prompt record
CALIBRATED_RUBRIC = m60.CALIBRATED_RUBRIC
select_excerpts = m51.select_excerpts

OUT1 = os.path.join(ROOT, "outputs")
OUT6 = os.path.join(OUT1, "run_006")
OUT = os.path.join(OUT1, "run_006_2")
CACHE = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE, "llm_responses_run_006_2")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")

CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
POSITIVE = {"direct", "partial"}
MAX_EXCERPTS = 2
MAX_EXCERPT_CHARS = 500
MAX_RETRIES = 2

SCHEMA = """OUTPUT JSON SCHEMA (exactly one record per task_id listed)
{
  "program_id": "<EH|PCA|SYN>",
  "soc": "<the O*NET-SOC code shown to you>",
  "condition": "<A1|A2|B1|B2|A3|SYN>",
  "items": [
    {"item_type": "task",
     "item_id": "<task_id>",
     "label": "direct" | "partial" | "supporting_knowledge" | "topical_similarity" | "none" | "uncertain",
     "credit": <1.0 | 0.5 | 0.0>,
     "evidence_source": "plo" | "required_course" | "optional_course" | "none",
     "supporting_plo_ids": ["<plo id>", ...],
     "course_codes": ["<supplied course code>", ...],
     "evidence_quote": "<exact verbatim substring or empty>",
     "supported_occupational_action": "<the actual occupational action, or empty>",
     "supported_object": "<the object/subject acted upon, or empty>",
     "occupational_context": "<relevant occupational context, or empty>",
     "missing_competency": "<what remains unsupported, or empty>",
     "establishes_occupational_action": true | false,
     "explanation": "<short justification>"}
  ],
  "notes": "<1-2 sentences: how the evidence supported or failed to support this occupation>"
}
No 0-10 score is used in this experiment."""

SYNTHETIC_PLOS = [
    {"objective_id": "syn_lo01", "objective_number": 1, "text":
     "SYNTHETIC STATEMENT (not from any college catalog): Prune or trim "
     "trees, shrubs, and hedges using hand tools and pruning equipment, "
     "including making proper cuts at the branch collar."},
    {"objective_id": "syn_lo02", "objective_number": 2, "text":
     "SYNTHETIC STATEMENT (not from any college catalog): Identify plants, "
     "pests, and weeds to determine the selection and application of "
     "pesticides and fertilizers."},
    {"objective_id": "syn_lo03", "objective_number": 3, "text":
     "SYNTHETIC TOPIC-ONLY STATEMENT (not from any college catalog): Study "
     "the principles and theories underlying plant growth, soil chemistry, "
     "and pest management systems."},
]


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(p, rows, fields=None):
    if not rows:
        return
    f = fields or list(rows[0].keys())
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=f)
        w.writeheader()
        w.writerows(rows)


def norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def quote_supported(quote, text):
    q, o = norm_ws(quote), norm_ws(text)
    if not q:
        return False
    if q in o:
        return True
    q2 = q.rstrip(".…").strip()
    return len(q2) >= 20 and q2 in o


# ------------------------------------------------------------------ packets
def load_static():
    with open(os.path.join(OUT, "program_learning_objectives.csv"),
              encoding="utf-8") as fh:
        plos = list(csv.DictReader(fh))
    inv = rd(os.path.join(OUT, "soc_task_inventory.csv"))
    tasks = {}
    for r in inv:
        tasks.setdefault(r["onetsoc_code"], []).append({
            "task_id": r["task_id"], "task_text": r["task_text"],
            "importance": float(r["task_importance"]),
        })
    for s in tasks:
        tasks[s].sort(key=lambda t: (-t["importance"], t["task_id"]))
    with open(os.path.join(ROOT, "config_run_006_2.json"),
              encoding="utf-8") as fh:
        cfg = json.load(fh)
    courses = {}
    for r in rd(os.path.join(OUT6, "course_objectives_verified.csv")):
        if r["status"] == "available" and r["usable_for_scoring"] == "Y":
            courses[r["course_code"]] = r
    return cfg, plos, tasks, courses


def program_header(program_id, plos):
    p = [r for r in plos if r["program_id"] == program_id]
    L = [f"PROGRAM {program_id}",
         f"  Title: {p[0]['program_title']} ({p[0]['award']}, "
         f"major {p[0]['major_code']})",
         "  Learning objectives (the only evidence available):"]
    for r in sorted(p, key=lambda x: int(x["objective_number"])):
        L.append(f"    {r['objective_id']} (objective "
                 f"{r['objective_number']}): {r['text']}")
    L.append("")
    return "\n".join(L)


def build_messages(program_id, cond, rubric_key, soc, soc_title, soc_desc,
                   task_rows, plos, extra_excerpt=False, courses=None):
    rubric = STRICT_RUBRIC if rubric_key == "strict" else CALIBRATED_RUBRIC
    L = [program_header(program_id, plos),
         f"OCCUPATION  {soc} -- {soc_title}",
         "  OFFICIAL OCCUPATION DESCRIPTION (context only; NEVER evidence "
         "that the program teaches anything):",
         f"    {soc_desc}",
         "",
         f"CONDITION {cond} -- rubric: "
         f"{'strict (Round 6.1)' if rubric_key == 'strict' else 'calibrated (Round 6.2)'}"
         + (" | evidence: program learning objectives only"
            if not extra_excerpt else
            " | evidence: learning objectives + supplied course excerpts"),
         ""]
    for t in task_rows:
        L.append(f'  task {t["task_id"]}  [importance '
                 f'{t["importance"]:.2f}]')
        L.append(f'      "{t["task_text"]}"')
        if extra_excerpt and courses is not None:
            pool = ["EH 30", "EH 37", "EH 43", "EH 48"]
            ex = select_excerpts(t["task_text"], pool, courses)
            if not ex:
                L.append("      course excerpts: none of the supplied "
                         "required courses overlapped this task under the "
                         "fixed rule")
            else:
                L.append("      course excerpts (verbatim catalog text):")
                for e in ex:
                    L.append(f'        [{e["course_code"]}] required, '
                             f'{e["course_control_number"]}, lexical score '
                             f'{e["score"]}:')
                    L.append(f'        "{e["excerpt"]}"')
    L += ["", rubric, SCHEMA]
    sys_msg = ("You are an expert reviewer of community-college "
               "career-technical curriculum against O*NET occupational "
               "tasks. You use only the evidence presented and never "
               "fabricate course records, occupational items, learning "
               "outcomes, or quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(x for x in L if x)}]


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


def validate(parsed, cond, program_id, soc, task_rows, plos, rubric_key,
             extra_excerpt, courses):
    errs = []
    if parsed.get("program_id") not in (program_id, "SYN"):
        errs.append(f"program_id {parsed.get('program_id')!r} != {program_id}")
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    if parsed.get("condition") != cond:
        errs.append(f"condition {parsed.get('condition')!r} != {cond}")
    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    exp = {t["task_id"] for t in task_rows}
    my_plos = {r["objective_id"]: r["text"] for r in plos
               if r["program_id"] == program_id}
    seen = []
    pool = ["EH 30", "EH 37", "EH 43", "EH 48"] if extra_excerpt else []
    for it in items:
        tid = str(it.get("item_id"))
        seen.append(tid)
        if it.get("item_type") != "task":
            errs.append(f"item_type must be 'task' on {tid}")
        lab = it.get("label")
        if lab not in CREDIT:
            errs.append(f"bad label {lab!r} on {tid}")
            continue
        credit = it.get("credit")
        if not isinstance(credit, (int, float)) or \
                abs(float(credit) - CREDIT[lab]) > 1e-9:
            errs.append(f"credit {credit!r} inconsistent with {lab} on {tid}")
        src = str(it.get("evidence_source") or "none")
        ids = [str(x) for x in (it.get("supporting_plo_ids") or [])]
        codes = [str(x) for x in (it.get("course_codes") or [])]
        quote = str(it.get("evidence_quote") or "")
        est = it.get("establishes_occupational_action")
        if not isinstance(est, bool):
            errs.append(f"establishes_occupational_action must be boolean "
                        f"on {tid}")
            est = None
        if lab in POSITIVE:
            if est is not True:
                errs.append(f"{lab} must set establishes=true on {tid}")
            if src not in ("plo", "required_course", "optional_course"):
                errs.append(f"{lab} needs a real evidence_source (got "
                            f"{src!r}) on {tid}")
            if not quote:
                errs.append(f"{lab} without evidence_quote on {tid}")
            for f in ("supported_occupational_action", "supported_object",
                      "occupational_context", "explanation"):
                if not str(it.get(f) or "").strip():
                    errs.append(f"{lab} missing {f} on {tid}")
            if src == "plo":
                if not ids:
                    errs.append(f"plo source without supporting_plo_ids "
                                f"on {tid}")
                bad = [o for o in ids if o not in my_plos]
                if bad:
                    errs.append(f"unknown/foreign plo id(s) {bad} on {tid}")
                elif ids and quote and not any(
                        quote_supported(quote, my_plos[o]) for o in ids):
                    errs.append(f"quote is not a verbatim learning-outcome "
                                f"substring on {tid}: {quote[:60]!r}")
                if codes:
                    errs.append(f"plo source must not cite courses on {tid}")
            else:
                if ids:
                    errs.append(f"course source must not cite PLO ids "
                                f"on {tid}")
                if not extra_excerpt:
                    errs.append(f"course evidence not allowed in condition "
                                f"{cond} on {tid}")
                elif not codes:
                    errs.append(f"course source without course_codes on {tid}")
                elif len(codes) > MAX_EXCERPTS:
                    errs.append(f"more than {MAX_EXCERPTS} courses on {tid}")
                else:
                    for c in codes:
                        if c not in pool:
                            errs.append(f"{c} not supplied in this condition "
                                        f"on {tid}")
                        elif quote and not quote_supported(
                                quote, courses[c]["evidence_text_verbatim"]):
                            errs.append(f"quote is not a verbatim excerpt of "
                                        f"{c} on {tid}: {quote[:60]!r}")
            if lab == "direct" and str(it.get("missing_competency")
                                       or "").strip():
                errs.append(f"direct must leave missing_competency empty "
                            f"on {tid}")
            if lab == "partial" and not str(
                    it.get("missing_competency") or "").strip():
                errs.append(f"partial must state what remains missing "
                            f"on {tid}")
        else:
            if est is not False:
                errs.append(f"{lab} must set establishes=false on {tid}")
            if float(credit or 0) != 0.0:
                errs.append(f"{lab} must carry credit 0.0 on {tid}")
            if quote or codes or ids:
                errs.append(f"{lab} must not carry quote/courses/PLO ids "
                            f"on {tid}")
            if not str(it.get("explanation") or "").strip():
                errs.append(f"{lab} missing explanation on {tid}")
        for f in ("supported_occupational_action", "supported_object",
                  "occupational_context", "missing_competency",
                  "explanation"):
            v = str(it.get(f) or "").lower()
            if any(bad in v for bad in ("occupation description",
                                        "program title", "normally prepares",
                                        "typically prepares")):
                errs.append(f"{tid} cites forbidden basis in {f}")
        if src == "plo" and ids and any(o.startswith("eh_as_") for o in ids):
            errs.append(f"degree (A.S.) objective cited on {tid}")
    if set(seen) != set(exp):
        miss, extra = set(exp) - set(seen), set(seen) - set(exp)
        if miss:
            errs.append(f"{len(miss)} task(s) not judged, first: "
                        f"{sorted(miss)[0]}")
        if extra:
            errs.append(f"{len(extra)} fabricated task id(s), first: "
                        f"{sorted(extra)[0]}")
    if len(seen) != len(set(seen)):
        errs.append("duplicate task records")
    return errs


# --------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--condition", choices=["A1", "A2", "B1", "B2",
                                            "A3", "SYN"])
    ap.add_argument("--reliability", action="store_true")
    ap.add_argument("--sensitivity", action="store_true")
    ap.add_argument("--synthetic", action="store_true")
    args = ap.parse_args()

    cfg, plos, tasks, courses = load_static()
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        gcfg = json.load(fh)

    import sqlite3
    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    titles = dict(conn.execute("select onetsoc_code, title "
                               "from occupation_data"))
    descs = dict(conn.execute("select onetsoc_code, description "
                              "from occupation_data"))
    conn.close()

    if args.reliability:
        conds = ["A1", "A2", "B1", "B2"]
    elif args.sensitivity:
        conds = ["A3"]
    elif args.synthetic:
        conds = ["SYN"]
    elif args.condition:
        conds = [args.condition]
    else:
        conds = ["A1", "A2", "B1", "B2"]
    socs_all = list(cfg["socs"]["strong_alignment_candidates"]) + \
        list(cfg["socs"]["related_but_functionally_different"]) + \
        list(cfg["socs"]["distant_negative_controls"])
    pilot_set = set(cfg["pilot_socs"])

    orc.init_credentials(ROOT)
    orc.RUN_LABEL = "run_006_2"
    budget = orc.Budget(LEDGER, gcfg["budget"]["max_run_cost_usd"])
    model = gcfg["models"]["judge"]
    llm = gcfg["llm"]
    base = float(cfg["budget"]["incremental_base_usd"])
    inc_cap = float(cfg["budget"]["incremental_cap_usd"])
    incremental = budget.spent - base

    def condition_meta(cond):
        if cond == "A3":
            return "EH", "calibrated", True, False
        if cond == "SYN":
            return "SYN", "calibrated", False, True
        c = cfg["conditions"][cond]
        return c["program"], c["rubric"], False, False

    pairs = []
    for cond in conds:
        _, _, _, syn = condition_meta(cond)
        ss = ["37-3011.00", "37-2021.00"] if syn else socs_all
        if args.pilot and not syn and not args.reliability:
            ss = [s for s in socs_all if s in pilot_set]
        for soc in ss:
            pairs.append((cond, soc))

    # reliability sample (documented deterministic rule)
    if args.reliability:
        pairs = _reliability_pairs(OUT, conds, cfg, tasks)
        print(f"reliability sample (fixed rule): {pairs}")

    print(f"conditions: {conds} | pairs: {len(pairs)} | model {model} | "
          f"prompt {cfg['prompt_version']}")
    print(f"budget cumulative ${budget.spent:.6f} | incremental "
          f"${incremental:.6f} of ${inc_cap:.2f} "
          f"(stop at cumulative ${base + inc_cap:.6f})")

    suf = "_draw2" if args.reliability else ""
    pj = os.path.join(OUT, f"judgments{suf}.csv")
    ps = os.path.join(OUT, f"scores{suf}.csv")

    def _load(p):
        return rd(p) if os.path.exists(p) else []

    J, SC = _load(pj), _load(ps)
    draw = 2 if args.reliability else 1
    done = {(r["onetsoc_code"], r["condition"], int(r["draw"]))
            for r in SC}

    if args.dry_run:
        tot = est = 0
        for cond, soc in pairs:
            pid, rub, extra, syn = condition_meta(cond)
            tr = tasks[soc]
            if syn:
                msgs = _synthetic_messages(cond, soc, tr, titles[soc],
                                           descs[soc])
            else:
                msgs = build_messages(pid, cond, rub, soc, titles[soc],
                                      descs[soc], tr, plos, extra, courses)
            tok = orc._estimate_tokens("\n".join(m["content"]
                                                 for m in msgs))
            est += tok / 1e6 * orc.price_for(model, "input")
            est += llm["max_tokens_independent"] / 1e6 * orc.price_for(
                model, "output")
            tot += tok
            print(f"  {cond} {soc}: {len(tr)} tasks, ~{tok:,} prompt tokens")
        realistic = (tot / 1e6 * orc.price_for(model, "input")
                     + len(pairs) * 3500 / 1e6 * orc.price_for(model,
                                                                "output"))
        print(f"  {len(pairs)} calls, ~{tot:,} prompt tokens, realistic "
              f"${realistic:.4f}, worst-case ${est:.4f}")
        return 0

    failures = []
    for i, (cond, soc) in enumerate(pairs, start=1):
        if (soc, cond, draw) in done:
            print(f"  [{i}/{len(pairs)}] {cond}/{soc} already done")
            continue
        est_call = 0.006
        if incremental + est_call > inc_cap:
            print(f"INCREMENTAL CAP: ${incremental:.6f} + ${est_call:.4f} "
                  f"> ${inc_cap:.2f} -- stopping; completed sample reported "
                  f"as is")
            break
        pid, rub, extra, syn = condition_meta(cond)
        tr = tasks[soc]
        if syn:
            msgs = _synthetic_messages(cond, soc, tr, titles[soc],
                                       descs[soc])
            validator = lambda p: validate(p, cond, "SYN", soc, tr,
                                           _synthetic_plos(), rub, False,
                                           courses)
        else:
            msgs = build_messages(pid, cond, rub, soc, titles[soc],
                                  descs[soc], tr, plos, extra, courses)
            validator = lambda p: validate(p, cond, pid, soc, tr, plos,
                                           rub, extra, courses)
        if draw == 1 and cond in ("A1", "A2", "B1", "B2", "A3", "SYN"):
            pk = os.path.join(OUT, f"prompt_packet_round6_2_"
                                   f"{cond.lower()}.txt")
            if not os.path.exists(pk):
                with open(pk, "w", encoding="utf-8") as fh:
                    fh.write("\n\n".join(m["content"] for m in msgs))
        temp = (cfg["temperature_reliability"] if draw == 2
                else cfg["temperature_primary"])
        res, parsed = _call(model, msgs, budget, llm, temp, draw, validator,
                            failures, soc, cond)
        if not parsed:
            continue
        u = res.get("usage") or {}
        labs = Counter(it["label"] for it in parsed["items"])
        SC.append({
            "run_id": "run_006_2", "condition": cond,
            "program_id": parsed.get("program_id", pid),
            "rubric": rub, "evidence": ("plo_plus_required_courses"
                                        if extra else "plo_only"),
            "synthetic": "Y" if syn else "N",
            "onetsoc_code": soc, "occupation_title": titles[soc],
            "soc_group": _soc_group(cfg, soc),
            "is_negative_control":
                "Y" if soc in cfg["socs"]["distant_negative_controls"]
                else "N",
            "draw": draw, "n_tasks": len(tr),
            "n_items_judged": len(parsed["items"]),
            "n_positive": labs["direct"] + labs["partial"],
            "n_direct": labs["direct"], "n_partial": labs["partial"],
            "n_supporting_knowledge": labs["supporting_knowledge"],
            "n_topical_similarity": labs["topical_similarity"],
            "n_none": labs["none"], "n_uncertain": labs["uncertain"],
            "notes": parsed.get("notes", ""),
            "model": model, "prompt_version": cfg["prompt_version"],
            "rubric_sha256": _rubric_sha(cfg, rub),
            "temperature": temp,
            "max_tokens": llm["max_tokens_independent"],
            "response_id": res.get("response_id", ""),
            "prompt_tokens": u.get("prompt_tokens", ""),
            "completion_tokens": u.get("completion_tokens", ""),
            "cost_usd": res.get("cost_usd", ""),
            "finish_reason": res.get("finish_reason", ""),
            "cache_hit": res.get("cache_hit", False),
            "cache_key": res.get("cache_key", ""),
        })
        by_id = {t["task_id"]: t for t in tr}
        for it in parsed["items"]:
            tid = str(it["item_id"])
            t = by_id[tid]
            J.append(_row(cond, pid, rub, extra, syn, soc, titles[soc],
                          t, it, res, cfg, draw))
        write_csv(pj, J)
        write_csv(ps, SC)
        incremental = budget.spent - base
        print(f"  [{i}/{len(pairs)}] {cond}/{soc} items="
              f"{len(parsed['items'])}/{len(tr)} "
              f"pos={labs['direct'] + labs['partial']} "
              f"d={labs['direct']} p={labs['partial']} "
              f"k={labs['supporting_knowledge']} t={labs['topical_similarity']} "
              f"u={labs['uncertain']} tok={u.get('prompt_tokens')}/"
              f"{u.get('completion_tokens')} "
              f"${float(res['cost_usd']):.5f} incr=${incremental:.5f}")

    if failures:
        fp = os.path.join(OUT, "validation_failures.json")
        with open(fp, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"WROTE {fp}")
    print(f"\njudgments: {len(J)} rows | score rows: {len(SC)}")
    print(f"cumulative ${budget.spent:.6f} | incremental "
          f"${budget.spent - base:.6f} of ${inc_cap:.2f}")
    return 4 if failures else 0


def _row(cond, pid, rub, extra, syn, soc, title, t, it, res, cfg, draw):
    return {
        "run_id": "run_006_2", "condition": cond,
        "program_id": pid, "program_key": (
            "madera_m1061ca" if pid == "EH" else
            "pca_m8281ca" if pid == "PCA" else "synthetic"),
        "rubric": rub, "evidence": ("plo_plus_required_courses"
                                    if extra else "plo_only"),
        "synthetic": "Y" if syn else "N",
        "onetsoc_code": soc, "soc6": soc[:7],
        "occupation_title": title, "draw": draw,
        "task_id": t["task_id"], "task_text": t["task_text"],
        "task_importance": t["importance"], "in_denominator": "Y",
        "label": it["label"], "credit": it["credit"],
        "evidence_source": it.get("evidence_source", ""),
        "supporting_plo_ids": "|".join(it.get("supporting_plo_ids") or []),
        "course_codes": "|".join(it.get("course_codes") or []),
        "evidence_quote": it.get("evidence_quote", ""),
        "evidence_quote_chars": len(it.get("evidence_quote", "")),
        "supported_occupational_action":
            it.get("supported_occupational_action", ""),
        "supported_object": it.get("supported_object", ""),
        "occupational_context": it.get("occupational_context", ""),
        "missing_competency": it.get("missing_competency", ""),
        "establishes_occupational_action":
            it.get("establishes_occupational_action", ""),
        "explanation": it.get("explanation", ""),
        "model": cfg["judge"], "prompt_version": cfg["prompt_version"],
        "temperature":
            cfg["temperature_reliability"] if draw == 2
            else cfg["temperature_primary"],
        "response_id": res.get("response_id", ""),
    }


def _soc_group(cfg, soc):
    for g, codes in cfg["socs"].items():
        if soc in codes:
            return g.replace("_", " ")
    return "unknown"


def _rubric_sha(cfg, rub):
    import hashlib
    if rub == "strict":
        return hashlib.sha256(STRICT_RUBRIC.encode()).hexdigest()
    return hashlib.sha256(CALIBRATED_RUBRIC.encode()).hexdigest()


def _synthetic_plos():
    return [{"program_id": "SYN", "objective_id": p["objective_id"],
             "objective_number": p["objective_number"], "text": p["text"]}
            for p in SYNTHETIC_PLOS]


def _synthetic_messages(cond, soc, task_rows, title, desc):
    L = ["PROGRAM SYN  (SYNTHETIC CALIBRATION SET -- these statements are "
         "not from any college catalog and are never attributed to any "
         "institution)",
         "  Learning objectives (the only evidence available):"]
    for p in SYNTHETIC_PLOS:
        L.append(f"    {p['objective_id']} (objective "
                 f"{p['objective_number']}): {p['text']}")
    L += ["", f"OCCUPATION  {soc} -- {title}",
          "  OFFICIAL OCCUPATION DESCRIPTION (context only; NEVER "
          "evidence):", f"    {desc}", "",
          f"CONDITION {cond} -- rubric: calibrated (Round 6.2) | evidence: "
          "learning objectives only", ""]
    for t in task_rows:
        L.append(f'  task {t["task_id"]}  [importance '
                 f'{t["importance"]:.2f}]')
        L.append(f'      "{t["task_text"]}"')
    L += ["", CALIBRATED_RUBRIC, SCHEMA]
    sys_msg = ("You are an expert reviewer of community-college "
               "career-technical curriculum against O*NET occupational "
               "tasks. You use only the evidence presented and never "
               "fabricate course records, occupational items, learning "
               "outcomes, or quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(x for x in L if x)}]


def _reliability_pairs(OUT, conds, cfg, tasks):
    """Per condition: (i) SOC with most positives, (ii) SOC with most
    uncertain, (iii) negative control 13-2011.00 -- deduplicated."""
    p = os.path.join(OUT, "scores.csv")
    if not os.path.exists(p):
        raise SystemExit("scores.csv missing -- run the primary experiment "
                         "before --reliability")
    SC = rd(p)
    ctrl = "13-2011.00"
    out = []
    for cond in conds:
        rows = [r for r in SC if r["condition"] == cond
                and r["draw"] == "1"]
        by = {r["onetsoc_code"]: r for r in rows}
        pick = []
        if by:
            pos = max(by.values(), key=lambda r: int(r["n_positive"]))
            unc = max(by.values(), key=lambda r: int(r["n_uncertain"]))
            for r in (pos, unc):
                if r["onetsoc_code"] not in [x[1] for x in pick]:
                    pick.append((cond, r["onetsoc_code"]))
            if ctrl in by and ctrl not in [x[1] for x in pick]:
                pick.append((cond, ctrl))
        out.extend(pick)
    seen, uniq = set(), []
    for c, s in out:
        if (c, s) not in seen:
            seen.add((c, s))
            uniq.append((c, s))
    return uniq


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
                        "Your JSON failed validation. Fix ONLY what is "
                        "needed and return the complete corrected JSON in "
                        "the same schema:\n- " + "\n- ".join(errs[:15])}]
    return res, None


if __name__ == "__main__":
    orc.RUN_LABEL = "run_006_2"
    raise SystemExit(main())
