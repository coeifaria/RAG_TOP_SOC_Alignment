#!/usr/bin/env python
"""Round 6.1 Phase 2 -- controlled curriculum-expansion conditions.

    uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --condition A
    uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py
    uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --reliability

Four evidence conditions against the SAME Core Task inventory, rubric, schema,
judge and titles; only the course pool changes:

    A  plo_only                          (4 PLOs, no course excerpts)
    B  plo_plus_four_specialized_required_courses
    C  plo_plus_all_ten_required_courses
    D  stress_test_all_listed_courses    (overinclusive on purpose)

Fixed evidence selection (identical for every condition and task, no LLM):
at most 2 course excerpts of at most 500 chars each, chosen by deterministic
lexical retrieval from the condition's pool (see config_run_006_1.json). The
four PLOs are always available. Evidence excerpts are verbatim substrings of
the official catalog descriptions and are validated before a row is written.

Budget: incremental cap $0.15 over the recorded base; calls stop automatically
if it would be crossed.

Outputs (outputs/run_006_1/):
    condition_task_judgments.csv / _draw2
    condition_task_scores.csv
    prompt_packet_round6_1_{condition}.txt (sanitized)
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

OUT1 = os.path.join(ROOT, "outputs")
OUT6 = os.path.join(OUT1, "run_006")
OUT = os.path.join(OUT1, "run_006_1")
CACHE = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE, "llm_responses_run_006_1")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")

CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
VALID_LABELS = set(CREDIT)
POSITIVE = {"direct", "partial"}
MAX_EXCERPTS = 2
MAX_EXCERPT_CHARS = 500
MIN_SCORE = 0.15
MIN_OVERLAP_TOKENS = 2
MAX_RETRIES = 2

STOP = set("""the and for with from that this into onto upon about their
there which while where when what whom whose will shall can could would
should may might must not than then them they these those out over under
between during before after above below through each any all some one two
very just because also however whether within without being were was has
have had does did done doing their itself himself herself""".split())

RUBRIC = """STRICT COMPETENCY RUBRIC (Round 6.1 selectivity stress test)

You are given the program's FOUR learning objectives (always available) and,
in some conditions, up to two catalog-description excerpts for the individual
task being judged. Classify each Core Task.

LABELS  (only the first two carry task-performance credit)
  direct                (credit 1.0) The instructional evidence explicitly
                          establishes the principal occupational action.
  partial               (credit 0.5) The evidence establishes an identifiable
                          COMPONENT of that occupational action.
  supporting_knowledge  (credit 0.0) The evidence teaches relevant subject
                          matter WITHOUT establishing the occupational action.
  topical_similarity    (credit 0.0) The source discusses related subject
                          matter but does not establish the task competency.
  none                  (credit 0.0) No substantive evidence.
  uncertain             (credit 0.0) Available evidence is ambiguous.

EVIDENCE RULES
 E1  Evidence comes only from: a LEARNING OBJECTIVE, or a VERBATIM excerpt of
     an official catalog course description shown for this task. Never cite
     the occupation description, the occupation or program title, a presumed
     license, or world knowledge.
 E2  For 'direct' and 'partial' you MUST return:
       evidence_source      "plo" | "required_course" | "optional_course"
       supporting_plo_ids   (only when evidence_source is "plo")
       course_codes         (only when the source is a course; at most 2,
                             and only codes shown in this task's evidence)
       evidence_quote       an EXACT VERBATIM substring of that PLO or that
                             course's catalog description
       supported_occupational_action  the actual occupational action shown
       missing_competency   what is still not established ("" if direct)
       establishes_occupational_action  true
       explanation          short justification
     For the other four labels: no quote, no course codes, empty PLO ids,
     establishes_occupational_action = false, credit 0.0, explanation given.
     ('supporting_knowledge' and 'topical_similarity' must still name the
     subject in the explanation.)
 E3  KNOWLEDGE IS NOT PERFORMANCE. Examples that are NOT direct/partial:
       knowing pesticide science        does not establish mixing pesticide
                                        solutions;
       studying soil properties         does not establish conducting
                                        scientific research;
       studying irrigation management   does not establish installing or
                                        operating irrigation equipment;
       learning IPM principles          does not automatically establish
                                        making treatment recommendations to
                                        clients.
 E4  Do not combine several weak subject references into one performance
     competency: the cited evidence for a positive must itself establish the
     action.
 E5  Judge every Core Task exactly once, by task_id. Never invent or omit one.
 E6  A longer evidence list must not make you generous: add credit only where
     the evidence, by itself, establishes the action."""

SCHEMA = """OUTPUT JSON SCHEMA (exactly one record per task_id listed)
{
  "soc": "<the O*NET-SOC code shown to you>",
  "condition": "<A|B|C|D>",
  "items": [
    {"item_type": "task",
     "item_id": "<task_id>",
     "label": "direct" | "partial" | "supporting_knowledge" | "topical_similarity" | "none" | "uncertain",
     "credit": <1.0 | 0.5 | 0.0>,
     "evidence_source": "plo" | "required_course" | "optional_course" | "none",
     "supporting_plo_ids": ["<plo id>", ...],
     "course_codes": ["<course code shown for this task>", ...],
     "evidence_quote": "<exact verbatim substring or empty>",
     "supported_occupational_action": "<the actual action, or empty>",
     "missing_competency": "<what is not established, or empty>",
     "establishes_occupational_action": true | false,
     "explanation": "<short justification>"}
  ],
  "notes": "<1-2 sentences: how the evidence supported or failed to support this occupation>"
}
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


def norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def toks(s):
    s = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())
    return [t for t in s.split() if len(t) >= 4 and t not in STOP]


def quote_supported(quote, text):
    q, o = norm_ws(quote), norm_ws(text)
    if not q:
        return False
    if q in o:
        return True
    q2 = q.rstrip(".…").strip()
    return len(q2) >= 20 and q2 in o


# ------------------------------------------------------- fixed evidence rule
def select_excerpts(task_text, pool_codes, courses):
    """Deterministic lexical retrieval; identical rule for all conditions."""
    tt = set(toks(task_text))
    if not tt:
        return []
    scored = []
    for code in pool_codes:
        c = courses.get(code)
        if not c:
            continue
        blob = f"{c['course_title']} {c['evidence_text_verbatim']}"
        bt = set(toks(blob))
        ov = tt & bt
        if len(ov) < MIN_OVERLAP_TOKENS:
            continue
        score = len(ov) / len(tt)
        if score < MIN_SCORE:
            continue
        scored.append((score, code, ov))
    scored.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for score, code, ov in scored[:MAX_EXCERPTS]:
        c = courses[code]
        desc = c["evidence_text_verbatim"]
        low = desc.lower()
        pos = -1
        for tok in sorted(ov):
            i = low.find(tok)
            if i >= 0 and (pos == -1 or i < pos):
                pos = i
        if pos < 0:
            pos = 0
        start = max(0, pos - MAX_EXCERPT_CHARS // 2)
        end = min(len(desc), start + MAX_EXCERPT_CHARS)
        if start > 0:
            sp = desc.find(" ", start)
            if sp != -1 and sp < end:
                start = sp + 1
        if end < len(desc):
            sp = desc.rfind(" ", start, end)
            if sp > start:
                end = sp
        excerpt = desc[start:end].strip()
        out.append({
            "course_code": code,
            "course_control_number": c["course_control_number"],
            "role": c["required_elective_status"],
            "excerpt": excerpt,
            "score": round(score, 4),
            "overlap_tokens": "|".join(sorted(ov)[:12]),
        })
    return out


# ------------------------------------------------------------------ packets
def load_static():
    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)
    courses = {}
    for r in rd(os.path.join(OUT6, "course_objectives_verified.csv")):
        if r["status"] == "available" and r["usable_for_scoring"] == "Y":
            courses[r["course_code"]] = r
    roles = {r["course_code"]: r for r in
             rd(os.path.join(OUT6, "program_course_requirements.csv"))}
    tasks = {}
    for r in rd(os.path.join(OUT1, "onet_items.csv")):
        if r["item_type"] == "task" and r["eligible"] == "Y":
            tasks.setdefault(r["onetsoc_code"], []).append({
                "task_id": r["item_id"], "task_text": r["text"],
                "importance": float(r["im_value"]),
            })
    for soc in tasks:
        tasks[soc].sort(key=lambda t: (-t["importance"], t["task_id"]))
    return profile, courses, roles, tasks


def program_block(profile):
    L = ["PROGRAM", f"  Title: {profile['program_title']} "
         f"({profile['award']}, major {profile['major_code']})",
         "  Learning objectives (always available as evidence):"]
    for o in profile["objectives"]:
        L.append(f"    {o['objective_id']} (objective {o['objective_number']}): "
                 f"{o['text']}")
    L += ["", "  Program description (context only, never evidence):",
          f"    {profile['program_description']}", ""]
    return "\n".join(L)


def make_messages(profile, cond, cond_cfg, soc, soc_title, soc_desc,
                  task_rows, courses, roles):
    pool = cond_cfg["course_pool"]
    L = [program_block(profile),
         f"OCCUPATION  {soc} -- {soc_title}",
         "  OFFICIAL OCCUPATION DESCRIPTION (context only; NEVER evidence "
         "that the program teaches anything):",
         f"    {soc_desc}",
         "",
         f"EVIDENCE CONDITION {cond} -- {cond_cfg['label']}",
         f"  Allowed course pool: "
         f"{', '.join(pool) if pool else '(none: PLOs only)'}",
         f"  Fixed evidence rule: at most {MAX_EXCERPTS} catalog excerpts of "
         f"at most {MAX_EXCERPT_CHARS} characters per task, chosen by "
         "deterministic lexical retrieval from the pool; the four learning "
         "objectives above are evidence for every task.",
         "",
         f"OCCUPATION-SPECIFIC O*NET CORE TASKS ({len(task_rows)}) -- judge "
         "every one, exactly once:"]
    for t in task_rows:
        ex = select_excerpts(t["task_text"], pool, courses)
        L.append(f'  task {t["task_id"]}  [importance {t["importance"]:.2f}]')
        L.append(f'      "{t["task_text"]}"')
        if not pool:
            L.append("      course excerpts: none (condition A carries no "
                     "course evidence)")
        elif not ex:
            L.append("      course excerpts: none of the allowed courses "
                     "overlapped this task under the fixed rule")
        else:
            L.append(f"      course excerpts (verbatim catalog text):")
            for e in ex:
                role = ("required" if e["role"] == "required_all_pathways"
                        else "optional")
                L.append(f'        [{e["course_code"]}] {role}, '
                         f'{e["course_control_number"]}, lexical score '
                         f'{e["score"]}:')
                L.append(f'        "{e["excerpt"]}"')
    L += ["", RUBRIC, SCHEMA]
    sys_msg = ("You are an expert reviewer of community-college "
               "career-technical curriculum against O*NET occupational "
               "tasks. You use only the evidence presented and never "
               "fabricate course records, occupational items, or quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(x for x in L if x)}]


# --------------------------------------------------------------- validation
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


def validate(parsed, cond, cond_cfg, soc, task_rows, profile, courses, roles,
             offered):
    errs = []
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    if parsed.get("condition") != cond:
        errs.append(f"condition {parsed.get('condition')!r} != {cond}")
    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    exp = {t["task_id"] for t in task_rows}
    plo = {o["objective_id"]: o["text"] for o in profile["objectives"]}
    seen = []
    for it in items:
        tid = str(it.get("item_id"))
        seen.append(tid)
        if it.get("item_type") != "task":
            errs.append(f"item_type must be 'task' on {tid}")
        lab = it.get("label")
        if lab not in VALID_LABELS:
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
                errs.append(f"{lab} must set establishes_occupational_action "
                            f"true on {tid}")
            if src not in ("plo", "required_course", "optional_course"):
                errs.append(f"{lab} needs a real evidence_source (got {src!r}) "
                            f"on {tid}")
            if not quote:
                errs.append(f"{lab} without evidence_quote on {tid}")
            for f in ("supported_occupational_action", "explanation"):
                if not str(it.get(f) or "").strip():
                    errs.append(f"{lab} missing {f} on {tid}")
            if src == "plo":
                if not ids:
                    errs.append(f"plo source without supporting_plo_ids "
                                f"on {tid}")
                bad = [o for o in ids if o not in plo]
                if bad:
                    errs.append(f"unknown plo id(s) {bad} on {tid}")
                elif ids and quote and not any(
                        quote_supported(quote, plo[o]) for o in ids):
                    errs.append(f"quote is not a verbatim PLO substring "
                                f"on {tid}: {quote[:50]!r}")
                if codes:
                    errs.append(f"plo source must not cite courses on {tid}")
            else:
                if ids:
                    errs.append(f"course source must not cite PLO ids on {tid}")
                if not codes:
                    errs.append(f"course source without course_codes on {tid}")
                if len(codes) > MAX_EXCERPTS:
                    errs.append(f"more than {MAX_EXCERPTS} courses cited "
                                f"on {tid}")
                for code in codes:
                    if code not in cond_cfg["course_pool"]:
                        errs.append(f"{code} is outside the condition pool "
                                    f"on {tid}")
                    if code not in courses:
                        errs.append(f"unknown course {code} on {tid}")
                        continue
                    if quote and not quote_supported(
                            quote, courses[code]["evidence_text_verbatim"]):
                        errs.append(f"quote is not a verbatim excerpt of "
                                    f"{code} on {tid}: {quote[:50]!r}")
                    want_src = ("required_course"
                                if roles[code]["course_role"] ==
                                "required_all_pathways" else "optional_course")
                    if src != want_src:
                        errs.append(f"evidence_source {src!r} != {want_src} "
                                    f"for {code} on {tid}")
                # cited courses must have been OFFERED for this task
                off = {c["course_code"] for c in offered.get(tid, [])}
                for code in codes:
                    if code not in off:
                        errs.append(f"{code} cited on {tid} but not offered "
                                    f"by the fixed selection rule")
            if str(it.get("supported_occupational_action") or "").strip() == "":
                errs.append(f"{tid} missing supported_occupational_action")
        else:
            if est is not False:
                errs.append(f"{lab} must set establishes_occupational_action "
                            f"false on {tid}")
            if float(credit or 0) != 0.0:
                errs.append(f"{lab} must carry credit 0.0 on {tid}")
            if quote or codes or ids:
                errs.append(f"{lab} must not carry quote/courses/PLO ids "
                            f"on {tid}")
            if not str(it.get("explanation") or "").strip():
                errs.append(f"{lab} missing explanation on {tid}")
        for f in ("supported_occupational_action", "missing_competency",
                  "explanation"):
            v = str(it.get(f) or "").lower()
            if "occupation description" in v or "program title" in v:
                errs.append(f"{tid} cites {f} as evidence")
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
    ap.add_argument("--condition", choices=["A", "B", "C", "D"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--reliability", action="store_true")
    args = ap.parse_args()

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_006_1.json"),
              encoding="utf-8") as fh:
        r61 = json.load(fh)
    profile, courses, roles, tasks = load_static()

    conds = {k: v for k, v in r61["conditions"].items()}
    socs = list(r61["pilot_socs"]) + list(r61["negative_controls"])
    if args.condition:
        cond_list = [args.condition]
    else:
        cond_list = ["A", "B", "C", "D"]
    ranks = {r["onetsoc_code"]: r for r in
             rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))}

    import sqlite3
    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    desc = dict(conn.execute("select onetsoc_code, description "
                             "from occupation_data"))
    titles = dict(conn.execute("select onetsoc_code, title "
                               "from occupation_data"))
    conn.close()

    orc.init_credentials(ROOT)
    orc.RUN_LABEL = "run_006_1"
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    model = cfg["models"]["judge"]
    llm = cfg["llm"]
    base = float(r61["budget"]["incremental_base_usd"])
    inc_cap = float(r61["budget"]["incremental_cap_usd"])
    incremental = budget.spent - base
    print(f"condition set: {cond_list} | SOCs: {len(socs)} "
          f"({len(r61['pilot_socs'])} pilot + "
          f"{len(r61['negative_controls'])} negative controls)")
    print(f"judge {model} | prompt {r61['prompt_version']} | "
          f"temp {llm['temperature']}")
    print(f"budget cumulative ${budget.spent:.6f} | incremental this test "
          f"${incremental:.6f} of ${inc_cap:.2f} "
          f"(stop at cumulative ${base + inc_cap:.6f})")

    suf = "_draw2" if args.reliability else ""
    pj = os.path.join(OUT, f"condition_task_judgments{suf}.csv")
    ps = os.path.join(OUT, "condition_task_scores.csv")

    def _load(path):
        return rd(path) if os.path.exists(path) else []

    J, SC = _load(pj), _load(ps)
    done = {(r["onetsoc_code"], r["condition"], int(r["draw"])) for r in SC}

    pairs = [(cond, soc) for cond in cond_list for soc in socs]
    if args.reliability:
        pairs = _reliability_pairs(_load(os.path.join(
            OUT, "condition_task_judgments.csv")), conds, socs)
        print(f"reliability sample (fixed rule): {pairs}")

    if args.dry_run:
        tot = est = 0
        for cond, soc in pairs:
            msgs = make_messages(profile, cond, conds[cond], soc,
                                 titles[soc], desc[soc], tasks[soc],
                                 courses, roles)
            tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
            est += tok / 1e6 * orc.price_for(model, "input")
            est += llm["max_tokens_independent"] / 1e6 * orc.price_for(
                model, "output")
            tot += tok
            n_ex = sum(len(select_excerpts(t["task_text"],
                                           conds[cond]["course_pool"],
                                           courses)) for t in tasks[soc])
            print(f"  {cond} {soc}: {len(tasks[soc])} tasks, "
                  f"{n_ex} excerpts offered, ~{tok:,} prompt tokens")
        realistic = (tot / 1e6 * orc.price_for(model, "input")
                     + len(pairs) * 3000 / 1e6 * orc.price_for(model,
                                                               "output"))
        print(f"  {len(pairs)} calls, ~{tot:,} prompt tokens, "
              f"realistic ${realistic:.4f} (3k output tokens/call), "
              f"worst-case ${est:.4f} (max_tokens ceiling)")
        print(f"  incremental so far ${incremental:.6f} of ${inc_cap:.2f}")
        return 0

    if args.limit:
        pairs = pairs[:args.limit]

    failures = []
    packets = set()
    for i, (cond, soc) in enumerate(pairs, start=1):
        draw = 2 if args.reliability else 1
        if (soc, cond, draw) in done:
            print(f"  [{i}/{len(pairs)}] {cond}/{soc} already done")
            continue
        est_call = 0.004  # expected per-call cost (actual incremental
        # spend is re-read from the ledger before every call)
        if incremental + est_call > inc_cap:
            print(f"INCREMENTAL CAP: ${incremental:.6f} + ${est_call:.4f} "
                  f"> ${inc_cap:.2f} -- stopping, completed sample reported "
                  f"as is")
            break
        if budget.remaining <= 0:
            print("cumulative cap reached -- stopping")
            break
        task_rows = tasks[soc]
        offered = {t["task_id"]: select_excerpts(
            t["task_text"], conds[cond]["course_pool"], courses)
            for t in task_rows}
        msgs = make_messages(profile, cond, conds[cond], soc, titles[soc],
                             desc[soc], task_rows, courses, roles)
        if draw == 1 and cond not in packets:
            with open(os.path.join(OUT,
                                   f"prompt_packet_round6_1_{cond.lower()}"
                                   ".txt"), "w", encoding="utf-8") as fh:
                fh.write("\n\n".join(m["content"] for m in msgs))
            packets.add(cond)
        temp = (r61["temperature_reliability"] if draw == 2
                else llm["temperature"])
        res, parsed = _call(model, msgs, budget, llm, temp, draw,
                            lambda p: validate(p, cond, conds[cond], soc,
                                               task_rows, profile, courses,
                                               roles, offered),
                            failures, soc, cond)
        if not parsed:
            continue
        u = res.get("usage") or {}
        n_pos = sum(1 for it in parsed["items"]
                    if it["label"] in POSITIVE)
        SC.append({
            "run_id": "run_006_1", "onetsoc_code": soc, "soc6": soc[:7],
            "condition": cond, "condition_label": conds[cond]["label"],
            "draw": draw,
            "is_negative_control":
                "Y" if soc in r61["negative_controls"] else "N",
            "n_tasks": len(task_rows),
            "n_items_judged": len(parsed.get("items") or []),
            "n_positive": n_pos,
            "n_direct": sum(1 for it in parsed["items"]
                            if it["label"] == "direct"),
            "n_partial": sum(1 for it in parsed["items"]
                             if it["label"] == "partial"),
            "n_supporting_knowledge": sum(
                1 for it in parsed["items"]
                if it["label"] == "supporting_knowledge"),
            "n_topical_similarity": sum(
                1 for it in parsed["items"]
                if it["label"] == "topical_similarity"),
            "n_pool_courses": len(conds[cond]["course_pool"]),
            "n_excerpts_offered": sum(len(v) for v in offered.values()),
            "notes": parsed.get("notes", ""),
            "model": model, "prompt_version": r61["prompt_version"],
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
        by_id = {t["task_id"]: t for t in task_rows}
        for it in parsed["items"]:
            tid = str(it["item_id"])
            t = by_id[tid]
            ex = offered.get(tid, [])
            J.append({
                "run_id": "run_006_1",
                "program_key": profile["program_key"],
                "onetsoc_code": soc, "soc6": soc[:7],
                "occupation_title": titles[soc],
                "retrieval_rank": ranks.get(soc, {}).get("retrieval_rank",
                                                          "negative_control"),
                "condition": cond,
                "condition_label": conds[cond]["label"],
                "draw": draw,
                "is_negative_control":
                    "Y" if soc in r61["negative_controls"] else "N",
                "task_id": tid, "task_text": t["task_text"],
                "task_importance": t["importance"],
                "in_denominator": "Y",
                "pool_size": len(conds[cond]["course_pool"]),
                "n_excerpts_offered": len(ex),
                "offered_course_codes": "|".join(e["course_code"]
                                                 for e in ex),
                "offered_scores": "|".join(str(e["score"]) for e in ex),
                "label": it["label"], "credit": it["credit"],
                "evidence_source": it.get("evidence_source", ""),
                "supporting_plo_ids": "|".join(
                    it.get("supporting_plo_ids") or []),
                "course_codes": "|".join(it.get("course_codes") or []),
                "course_control_numbers": "|".join(
                    roles[c]["coci_course_control_number"]
                    for c in (it.get("course_codes") or []) if c in roles),
                "evidence_quote": it.get("evidence_quote", ""),
                "evidence_quote_chars": len(it.get("evidence_quote", "")),
                "supported_occupational_action":
                    it.get("supported_occupational_action", ""),
                "missing_competency": it.get("missing_competency", ""),
                "establishes_occupational_action":
                    it.get("establishes_occupational_action", ""),
                "explanation": it.get("explanation", ""),
                "model": model, "prompt_version": r61["prompt_version"],
                "temperature": temp,
                "response_id": res.get("response_id", ""),
            })
        write_csv(pj, J)
        write_csv(ps, SC)
        incremental = budget.spent - base
        print(f"  [{i}/{len(pairs)}] {cond}/{soc} items="
              f"{len(parsed['items'])}/{len(task_rows)} pos={n_pos} "
              f"tok={u.get('prompt_tokens')}/{u.get('completion_tokens')} "
              f"${float(res['cost_usd']):.5f} "
              f"incr=${incremental:.5f}/${inc_cap:.2f}")

    if failures:
        fp = os.path.join(OUT, "condition_validation_failures.json")
        with open(fp, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"WROTE {fp}")
    print(f"\njudgments: {len(J)} rows | score rows: {len(SC)}")
    print(f"cumulative ${budget.spent:.6f} | incremental "
          f"${budget.spent - base:.6f} of ${inc_cap:.2f}")
    return 4 if failures else 0


def _reliability_pairs(J1, conds, socs):
    """Fixed rule: (SOC, condition) pairs with >=1 None->positive change
    vs Condition A, ordered by SOC then condition, max 4."""
    a = {(r["onetsoc_code"], r["task_id"]): r for r in J1
         if r["condition"] == "A" and r["draw"] == "1"}
    hits = set()
    for r in J1:
        if r["condition"] == "A" or r["draw"] != "1":
            continue
        base = a.get((r["onetsoc_code"], r["task_id"]))
        if base and base["label"] in ("none", "uncertain",
                                      "supporting_knowledge",
                                      "topical_similarity") \
                and r["label"] in POSITIVE:
            hits.add((r["onetsoc_code"], r["condition"]))
    ordered = sorted(hits, key=lambda x: (x[0], x[1]))[:4]
    # Documented top-up rule: changed pairs come first; if fewer than four
    # pairs contain a None->positive change, top the sample up (to four)
    # with condition-D pairs carrying the most zero-credit labels, ordered
    # by count then SOC, so the stability of the negative result is also
    # measured.  The sample is fixed once the primary run is complete.
    counts = Counter((r["onetsoc_code"], r["condition"])
                     for r in J1 if r["condition"] == "D"
                     and r["label"] not in POSITIVE)
    topup = [x for x in sorted(counts.items(),
                               key=lambda x: (-x[1], x[0]))
             if x[0] not in ordered]
    while len(ordered) < 4 and topup:
        (soc, cond), _ = topup.pop(0)
        ordered.append((soc, cond))
    return [(cond, soc) for soc, cond in ordered]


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
    orc.RUN_LABEL = "run_006_1"
    raise SystemExit(main())
