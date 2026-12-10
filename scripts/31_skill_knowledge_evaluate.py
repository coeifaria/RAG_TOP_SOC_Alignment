#!/usr/bin/env python
"""Round 5, step 2: independent Skills and Knowledge judgments.

    uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py --pilot
    uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py
    uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py --reliability

Two INDEPENDENT prompts per SOC, never merged:
    component 'skill'      essential + transferable skill elements
    component 'knowledge'  knowledge elements (2.C.*)

Both carry the program title, the four learning objectives, the official SOC
title and full description (Round 4 Condition B parity), the element name and
the ORIGINAL O*NET description, IM (Importance 1-5, the only weight) and LV
(Level 0-7, descriptive only).  Same strict rubric and verbatim-evidence rule
as Round 4.  Round 4 task judgments are never touched by this script.

Outputs (outputs/run_005/):
    skill_knowledge_judgments.csv           one row per element judgment
    skill_knowledge_scores.csv              per component and draw
    skill_knowledge_validation_failures.json (only when a call cannot validate)
    prompt_packet_round5_{skill,knowledge}.txt  sanitized, no credentials
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)

import openrouter_client as orc  # noqa: E402

OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_005")
CACHE = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE, "llm_responses_run_005")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")

CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
VALID_LABELS = set(CREDIT)
COMPONENTS = ("skill", "knowledge")
MAX_RETRIES = 2

RUBRIC = """STRICT COMPETENCY-MATCHING RUBRIC (Round 5)

For every O*NET element listed below, evaluate whether the four program
learning objectives establish a competency that supports that element as it
applies to THIS occupation.

LABELS
  direct    (credit 1.0)  An objective explicitly establishes a competency
                          substantially equivalent to what the element requires
                          of an occupational incumbent.
  partial   (credit 0.5)  An objective establishes a specific, meaningful
                          COMPONENT of the element's occupational requirement
                          but not all essential components. Partial credit
                          requires an identifiable competency; general subject
                          familiarity is insufficient.
  none      (credit 0.0)  The objectives do not substantively support it.
  uncertain (credit 0.0)  The wording is ambiguous or the evidence cannot
                          support a defensible judgment. Keep distinct from
                          'none'.

EVIDENCE RULES
 E1  Evidence must come from a LEARNING OBJECTIVE. Never cite the occupation
     description, the occupation title, an O*NET element name or description,
     the importance/level numbers, a presumed license, or world knowledge.
 E2  For every 'direct' or 'partial' you MUST return all of:
       supporting_objective_ids   one or more of the four objective ids
       evidence_quote             an EXACT VERBATIM substring of that objective
       principal_occupational_action   what this element principally requires
                                       of the incumbent in this occupation
       supported_competency       the competency the cited objective establishes
       missing_competency         what remains unestablished ("" if direct)
       establishes_task_performance   true only if the cited objective(s)
                                       establish an actual performance
                                       capability for this element, not merely
                                       knowledge of it
       explanation                short justification
     For 'none' and 'uncertain', supporting_objective_ids and evidence_quote
     must be empty; explanation is still required.
 E3  General subject familiarity earns no credit at any level.
 E4  Do NOT downgrade an objective because it uses words such as
     'understand', 'articulate' or 'summarize', and do NOT inflate one either.
     Evaluate what the element actually requires of the occupation.
 E5  Judge each element exactly once, by its element_id. Never invent an id
     and never omit one.
 E6  The program TITLE identifies the subject only; it is never evidence.

COMPONENT-SPECIFIC RULES
 S1  'skill' component: O*NET skill ratings are OCCUPATION-level. The official
     Skills-to-Work-Activities notes shown with each element are element-level
     context (they do not identify which tasks this program covers). They are
     never evidence and never a reason to raise a label.
 K1  'knowledge' component: a positive label documents support for the
     occupation's KNOWLEDGE BASE only. It must never be read as proof that a
     graduate can perform an occupational task. Set
     establishes_task_performance=true for a knowledge element only when the
     cited objective explicitly establishes hands-on or applied capability for
     that element; conceptual wording alone keeps it false.
 K2  O*NET 31.0 provides no official knowledge-to-work-activity relationship;
     do not assert one."""

SCHEMA = """OUTPUT JSON SCHEMA (exactly one record per element id listed, no other keys)
{
  "soc": "<the O*NET-SOC code shown to you>",
  "component": "skill" | "knowledge",
  "score": <0-10 holistic score for how well the objectives support THIS
            component's occupational requirements>,
  "rationale": "<1-3 sentences>",
  "items": [
    {"item_type": "skill" | "knowledge",
     "item_id": "<element_id>",
     "label": "direct" | "partial" | "none" | "uncertain",
     "supporting_objective_ids": ["<objective id>", ...],
     "evidence_quote": "<exact verbatim substring of that objective>",
     "principal_occupational_action": "<what the element requires of the incumbent>",
     "supported_competency": "<competency established by the objective>",
     "missing_competency": "<what is not established, or empty>",
     "establishes_task_performance": true | false,
     "explanation": "<short justification>"}
  ]
}
The 0-10 score is a component-specific judgment, NOT an arithmetic function of
the match count, and it is NOT comparable to or combinable with the other
component's score."""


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
    q = norm_ws(quote)
    o = norm_ws(objective_text)
    if not q:
        return False
    if q in o:
        return True
    q2 = q.rstrip(".…").strip()
    return len(q2) >= 20 and q2 in o


def load_items():
    """{component: {soc: [element rows sorted by IM desc]}} for all 10 SOCs."""
    out = {c: {} for c in COMPONENTS}
    for r in rd(os.path.join(OUT, "onet_skill_knowledge_items.csv")):
        # excluded rows (suppressed / not relevant) are never judged
        if r["in_denominator_all_rated"] != "Y":
            continue
        out[r["component"]].setdefault(r["onetsoc_code"], []).append(r)
    for comp in COMPONENTS:
        for soc in out[comp]:
            out[comp][soc].sort(
                key=lambda r: (-float(r["im_value"]), r["element_id"]))
    return out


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


def element_block(comp, rows, im_min) -> str:
    if comp == "skill":
        L = [f"OCCUPATION-SPECIFIC O*NET SKILLS ({len(rows)}) -- judge every "
             "one, once:",
             "  Scale key: IM = Importance 1-5 (the only weight used for "
             "alignment); LV = Level 0-7 (descriptive context, NOT "
             "importance).",
             f"  Denominators: elements with IM >= {im_min:.1f} are the "
             "primary 'important element' set; lower-importance elements are "
             "judged too and reported separately as a sensitivity set.",
             "  Official-relationship context: O*NET 31.0 maps skills to work "
             "activities at ELEMENT level (never to individual tasks). The "
             "'official links' line is interpretive context only -- never "
             "evidence, never credit.",
             ""]
    else:
        L = [f"OCCUPATION-SPECIFIC O*NET KNOWLEDGE ({len(rows)}) -- judge "
             "every one, once:",
             "  Scale key: IM = Importance 1-5 (the only weight used for "
             "alignment); LV = Level 0-7 (descriptive context, NOT "
             "importance).",
             f"  Denominators: elements with IM >= {im_min:.1f} are the "
             "primary 'important element' set; lower-importance elements are "
             "judged too and reported separately as a sensitivity set.",
             "  O*NET 31.0 provides NO official knowledge-to-work-activity "
             "relationship, so no path notes appear here. A knowledge match "
             "supports the occupation's knowledge base -- it is never "
             "evidence of task performance.",
             ""]
    for r in rows:
        cls = (f", class {r['skill_class']}" if r["skill_class"] else "")
        L.append(f'  {r["component"]} {r["element_id"]} '
                 f'"{r["element_name"]}"{cls} '
                 f'[IM {float(r["im_value"]):.2f}, '
                 f'LV {float(r["lv_value"]):.2f}]')
        L.append(f'      "{r["element_description"]}"')
        if comp == "skill":
            gwas = int(r["n_official_gwa_links"])
            if gwas:
                ex = r["official_gwa_names_example"].split(" | ")
                L.append(f"      official links: {gwas} O*NET work "
                         f"activities (e.g. {ex[0]}"
                         + (f"; {ex[1]}" if len(ex) > 1 else "")
                         + (f"); official paths reach "
                            f"{r['n_official_path_core_tasks']} of this "
                            f"occupation's eligible Core Tasks -- context "
                            "only" if r["n_official_path_core_tasks"] else
                            ") -- context only"))
            else:
                L.append("      official links: none in O*NET 31.0 "
                         "(context only)")
        if r["in_denominator_important"] == "Y":
            L.append("      denominator: important (primary)")
        else:
            L.append("      denominator: below the importance threshold "
                     "(sensitivity set only)")
    L.append("")
    return "\n".join(L)


def make_messages(profile, comp, soc, soc_title, soc_desc, rows, im_min):
    L = [program_block(profile),
         f"OCCUPATION  {soc} -- {soc_title}",
         "  OFFICIAL OCCUPATION DESCRIPTION (context for what the occupation "
         "is; NEVER evidence that the program teaches anything):",
         f"    {soc_desc}",
         "",
         element_block(comp, rows, im_min),
         RUBRIC,
         SCHEMA]
    sys_msg = ("You are an expert reviewer of community-college "
               "career-technical programs against O*NET occupational "
               "requirements. You use only the evidence presented and never "
               "fabricate occupational items, objective wording, or "
               "quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(x for x in L if x)}]


# ---------------------------------------------------------------- validation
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


def validate(parsed, comp, soc, rows, profile):
    errs = []
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    if parsed.get("component") != comp:
        errs.append(f"component {parsed.get('component')!r} != {comp}")
    sc = parsed.get("score")
    if not isinstance(sc, (int, float)) or not (0 <= sc <= 10):
        errs.append(f"score {sc!r} not in 0..10")
    if not str(parsed.get("rationale") or "").strip():
        errs.append("rationale missing")
    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    exp = {r["element_id"] for r in rows}
    obj_ids = {o["objective_id"]: o["text"] for o in profile["objectives"]}
    seen = []
    for it in items:
        eid = str(it.get("item_id"))
        seen.append(eid)
        if it.get("item_type") != comp:
            errs.append(f"item_type must be {comp!r} (got "
                        f"{it.get('item_type')!r}) for element {eid}")
        lab = it.get("label")
        if lab not in VALID_LABELS:
            errs.append(f"bad label {lab!r} for element {eid}")
        sup = [str(x) for x in (it.get("supporting_objective_ids") or [])]
        quote = str(it.get("evidence_quote") or "")
        if lab in ("direct", "partial"):
            if not sup:
                errs.append(f"{lab} without objective ids: {eid}")
            bad = [o for o in sup if o not in obj_ids]
            if bad:
                errs.append(f"unknown objective id(s) {bad} on {eid}")
            if not quote:
                errs.append(f"{lab} without evidence_quote: {eid}")
            elif not bad and not any(quote_supported(quote, obj_ids[o])
                                     for o in sup):
                errs.append(f"evidence_quote is not a verbatim substring of "
                            f"the cited objective for {eid}: {quote[:60]!r}")
            for f in ("principal_occupational_action", "supported_competency",
                      "explanation"):
                if not str(it.get(f) or "").strip():
                    errs.append(f"{lab} missing {f} on {eid}")
        else:
            if sup:
                errs.append(f"{lab} must not cite objectives: {eid}")
            if quote:
                errs.append(f"{lab} must not carry evidence_quote: {eid}")
            if not str(it.get("explanation") or "").strip():
                errs.append(f"{lab} missing explanation on {eid}")
        if not isinstance(it.get("establishes_task_performance"), bool):
            errs.append(f"establishes_task_performance must be true/false "
                        f"on {eid}")
        elif it["establishes_task_performance"] and lab not in ("direct",
                                                                "partial"):
            errs.append(f"establishes_task_performance=true requires a "
                        f"positive label on {eid} (got {lab!r})")
        for f in ("principal_occupational_action", "supported_competency",
                  "explanation"):
            v = str(it.get(f) or "")
            if "occupation description" in v or "job description" in v:
                errs.append(f"{eid} cites the occupation description as "
                            f"evidence in {f}")
    if set(seen) != exp:
        if exp - set(seen):
            errs.append(f"{len(exp - set(seen))} element(s) not judged, first: "
                        f"{sorted(exp - set(seen))[0]}")
        if set(seen) - exp:
            errs.append(f"{len(set(seen) - exp)} fabricated element id(s), "
                        f"first: {sorted(set(seen) - exp)[0]}")
    if len(seen) != len(set(seen)):
        errs.append("duplicate element records")
    return errs


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--reliability", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    r5cfg = {"run_id": "run_005", "prompt_version": "pca_sk_v1.0"}
    rp = os.path.join(ROOT, "config_run_005.json")
    if os.path.exists(rp):
        r5cfg.update(json.load(open(rp, encoding="utf-8")))
    im_min = float(r5cfg["eligibility"]["im_min"])

    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)
    items = load_items()
    prof_by = {r["onetsoc_code"]: r for r in
               rd(os.path.join(OUT, "skill_knowledge_profiles.csv"))}
    import sqlite3
    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    desc = dict(conn.execute("select onetsoc_code, description "
                             "from occupation_data"))
    conn.close()
    title_by = {r["onetsoc_code"]: r["title"] for r in rd(
        os.path.join(OUT1, "candidate_soc_rankings.csv"))}

    order = [r["onetsoc_code"] for r in sorted(
        rd(os.path.join(OUT1, "candidate_soc_rankings.csv")),
        key=lambda r: int(r["retrieval_rank"]))
        if r["judged_top10"] == "Y"]
    if args.reliability:
        order = [s for s in order
                 if s in r5cfg.get("reliability_sample", [])]
        mode = "reliability"
    elif args.pilot:
        order = [s for s in order if s in r5cfg.get("pilot_socs", [])]
        mode = "pilot"
    else:
        mode = "full"
    if args.limit:
        order = order[:args.limit]
    print(f"mode: {mode} -- {len(order)} SOC(s): {', '.join(order)}")

    orc.init_credentials(ROOT)
    orc.RUN_LABEL = "run_005"
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    model = cfg["models"]["judge"]
    llm = cfg["llm"]
    draw = 2 if args.reliability else 1
    temp = 0.3 if args.reliability else llm["temperature"]
    print(f"judge {model} | prompt {r5cfg['prompt_version']} | temp {temp} "
          f"| draw {draw}")
    print(f"budget ${budget.spent:.4f} / ${budget.cap:.2f} "
          f"(remaining ${budget.remaining:.4f})")

    suf = "_draw2" if draw == 2 else ""
    pj = os.path.join(OUT, f"skill_knowledge_judgments{suf}.csv")
    ps = os.path.join(OUT, "skill_knowledge_scores.csv")

    def _load(path):
        return rd(path) if os.path.exists(path) else []

    J = _load(pj)
    SC = _load(ps)
    done = set()
    for r in SC:
        if int(r["draw"]) == draw:
            done.add((r["onetsoc_code"], r["component"]))
    print(f"resume (draw {draw}): {len(done)} component-calls done, "
          f"{len(J)} judgment rows")
    os.makedirs(OUT, exist_ok=True)

    packets = {c: False for c in COMPONENTS}

    # ---- dry run -------------------------------------------------------
    if args.dry_run:
        tot = est = 0
        for soc in order:
            for comp in COMPONENTS:
                rows = items[comp].get(soc, [])
                if not rows:
                    continue
                msgs = make_messages(profile, comp, soc, title_by[soc],
                                     desc[soc], rows, im_min)
                tok = orc._estimate_tokens("\n".join(m["content"]
                                                     for m in msgs))
                cap = llm["max_tokens_independent"]
                est += tok / 1e6 * orc.price_for(model, "input")
                est += cap / 1e6 * orc.price_for(model, "output")
                tot += tok
                print(f"  {soc} {comp:>9}: {len(rows):>2} elements, "
                      f"~{tok:,} prompt tokens")
        n_calls = sum(1 for soc in order for comp in COMPONENTS
                      if items[comp].get(soc))
        print(f"  {n_calls} calls, ~{tot:,} prompt tokens, upper-bound "
              f"${est:.4f}")
        print(f"  spent so far: ${budget.spent:.4f} / ${budget.cap:.2f} "
              f"(remaining ${budget.remaining:.4f})")
        return 0

    failures = []
    for n, soc in enumerate(order, start=1):
        for comp in COMPONENTS:
            rows = items[comp].get(soc, [])
            if not rows:
                print(f"  {soc} {comp}: no rated elements (skipped)")
                continue
            if (soc, comp) in done:
                print(f"  [{n}/{len(order)}] {soc} {comp} already done")
                continue
            if budget.remaining <= 0:
                break
            msgs = make_messages(profile, comp, soc, title_by[soc],
                                 desc[soc], rows, im_min)
            if not packets[comp] and draw == 1:
                with open(os.path.join(
                        OUT, f"prompt_packet_round5_{comp}.txt"),
                        "w", encoding="utf-8") as fh:
                    fh.write("\n\n".join(m["content"] for m in msgs))
                packets[comp] = True
            res, parsed = _call(model, msgs, budget, llm, temp, draw,
                                lambda p: validate(p, comp, soc, rows,
                                                   profile),
                                failures, soc, comp)
            if parsed:
                SC.append(_score_row(soc, comp, parsed, res, r5cfg, model,
                                     llm, temp, draw, rows, len(desc[soc]),
                                     im_min))
                for it in parsed["items"]:
                    J.append(_judg_row(soc, comp, it, rows, profile, r5cfg,
                                       model, res, draw, temp))
                write_csv(pj, J)
                write_csv(ps, SC)
                n_pos = sum(1 for it in parsed["items"]
                            if it["label"] in ("direct", "partial"))
                print(f"  [{n}/{len(order)}] {soc} {comp} "
                      f"score={parsed['score']} pos={n_pos}/{len(rows)} "
                      f"tok={res['usage'].get('prompt_tokens')}/"
                      f"{res['usage'].get('completion_tokens')} "
                      f"${float(res['cost_usd']):.5f} "
                      f"left=${budget.remaining:.4f}")
        if budget.remaining <= 0:
            print("  budget exhausted -- stopping")
            break

    if failures:
        p = os.path.join(OUT, "skill_knowledge_validation_failures.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"WROTE {p}")

    print(f"\njudgments: {len(J)} rows | scores: {len(SC)} rows")
    print(f"budget: ${budget.spent:.4f} / ${budget.cap:.2f}")
    return 4 if failures else 0


def _score_row(soc, comp, parsed, res, r5cfg, model, llm, temp, draw, rows,
               desc_len, im_min):
    u = res.get("usage") or {}
    n_imp = sum(1 for r in rows if r["in_denominator_important"] == "Y")
    return {
        "run_id": "run_005", "onetsoc_code": soc, "soc6": soc[:7],
        "component": comp, "draw": draw, "llm_score": parsed["score"],
        "llm_rationale": parsed.get("rationale", ""),
        "n_elements_judged": len(parsed.get("items") or []),
        "n_expected_elements": len(rows),
        "n_important_elements": n_imp,
        "im_min_threshold": im_min,
        "soc_description_in_prompt": "Y",
        "n_elements_sent": len(rows),
        "soc_description_chars": desc_len,
        "model": model, "prompt_version": r5cfg["prompt_version"],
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


def _judg_row(soc, comp, it, rows, profile, r5cfg, model, res, draw, temp):
    meta = next(r for r in rows if r["element_id"] == str(it["item_id"]))
    return {
        "run_id": "run_005", "program_key": profile["program_key"],
        "onetsoc_code": soc, "soc6": soc[:7], "component": comp,
        "draw": draw, "skill_class": meta["skill_class"],
        "element_id": str(it["item_id"]),
        "element_name": meta["element_name"],
        "element_description": meta["element_description"],
        "importance_im": meta["im_value"],
        "level_lv": meta["lv_value"],
        "in_denominator_important": meta["in_denominator_important"],
        "in_denominator_all_rated": "Y",
        "label": it["label"], "credit": CREDIT[it["label"]],
        "supporting_objective_ids": "|".join(
            it.get("supporting_objective_ids") or []),
        "evidence_quote": it.get("evidence_quote", ""),
        "principal_occupational_action":
            it.get("principal_occupational_action", ""),
        "supported_competency": it.get("supported_competency", ""),
        "missing_competency": it.get("missing_competency", ""),
        "establishes_task_performance": it.get(
            "establishes_task_performance", ""),
        "explanation": it.get("explanation", ""),
        "n_official_gwa_links": meta["n_official_gwa_links"],
        "relationship_status": meta["relationship_status"],
        "model": model, "prompt_version": r5cfg["prompt_version"],
        "temperature": temp, "response_id": res.get("response_id", ""),
    }


def _call(model, msgs, budget, llm, temp, draw, validator, failures, soc,
           comp):
    for attempt in range(MAX_RETRIES + 1):
        res = orc.chat(model, msgs, budget, temperature=temp,
                       max_tokens=llm["max_tokens_independent"],
                       response_format=llm.get("response_format"),
                       cache_dir=LLM_CACHE, timeout=900,
                       cache_salt=("draw2" if draw == 2 else ""),
                       record_extra={"component": comp, "draw": draw})
        content = res["content"]
        try:
            parsed = parse_json(content)
            errs = validator(parsed)
        except Exception as exc:
            parsed, errs = None, [f"JSON parse error: {exc}"]
        if not errs:
            return res, parsed
        if attempt == MAX_RETRIES:
            failures.append({"soc": soc, "component": comp,
                             "errors": errs[:15]})
            print(f"  !! {soc} {comp} FAILED: {errs[0]}")
            return res, None
        print(f"  retrying {soc} {comp}: {errs[0]}")
        msgs = msgs + [{"role": "assistant", "content": content},
                       {"role": "user", "content":
                        "Your JSON failed validation. Fix ONLY what is needed "
                        "and return the complete corrected JSON in the same "
                        "schema:\n- " + "\n- ".join(errs[:15])}]
    return res, None


if __name__ == "__main__":
    orc.RUN_LABEL = "run_005"
    raise SystemExit(main())
