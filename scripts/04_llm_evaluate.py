#!/usr/bin/env python
"""Step 4: LLM item judgments + 0-10 SOC scores.

    uv run --with numpy --with requests python scripts/04_llm_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/04_llm_evaluate.py

Phases:
  1. calibration : one independent evaluation of the top-ranked SOC, validated
                   against the exact eligible task/GWA id set, then cost check
  2. independent : the remaining 9 SOCs, one call each (no other SOC visible)
  3. grouped     : all 10 SOCs in a single request (same rubric, same schema)
  4. reversed    : the grouped request with candidate order reversed
                   (order-sensitivity repeat; labelled separately)

Every call is budget-checked and cached; a rerun never re-bills a call.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import openrouter_client as orc  # noqa: E402

OUT_DIR = os.path.join(ROOT, "outputs")
CACHE_DIR = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE_DIR, "llm_responses")
LEDGER = os.path.join(CACHE_DIR, "api_usage.jsonl")

VALID_LABELS = {"direct", "partial", "none", "uncertain"}
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
MAX_RETRIES = 2

RUBRIC = """SCORING RUBRIC -- occupational alignment of this program with this occupation (0-10)
  0-1  No substantive occupational alignment shown
  2-3  Limited overlap, mostly general transferable activities
  4-5  Some relevant competencies, but substantial occupational gaps
  6-7  Strong alignment with several important occupational responsibilities, with material gaps
  8-9  Very strong alignment with most defining responsibilities, documented evidence
  10   Comprehensive documented alignment with nearly all Core Tasks (rare)

ITEM LABELS (one per eligible item)
  direct     (credit 1.0)  a learning objective clearly addresses the principal occupational
                           action or competency this item requires
  partial    (credit 0.5)  a learning objective addresses a meaningful component of the item,
                           but not the full activity
  none       (credit 0.0)  no substantive evidence in the learning objectives
  uncertain  (credit 0.0)  source wording is ambiguous or the objectives give insufficient
                           evidence; keep the uncertainty flag in the explanation

RULES
 1. The program's LEARNING OBJECTIVES are the evidence. The program title and course
    titles are context only; shared technical terminology in a title or description is
    NOT evidence of a direct match.
 2. Distinguish conceptual understanding ("articulate the principles of ...") from
    demonstrated preparation to perform a practical occupational activity. A purely
    conceptual objective supports at most 'partial' for a hands-on task.
 3. Judge only against the items listed. Never invent, merge, split or skip an item.
    Every item must appear EXACTLY once in your output with its own record.
 4. For 'direct' and 'partial' you MUST list the supporting objective id(s) from the
    program's objective list; for 'none' and 'uncertain' the list must be empty.
 5. Give a short, specific explanation for every item (name the objective wording you
    relied on, or say precisely why the objectives do not support the item).
 6. The overall 0-10 score weighs the IMPORTANCE of matched responsibilities, the
    specificity of the objectives, and critical missing competencies. Do NOT derive it
    mechanically from the number of matches and do not do arithmetic -- your own
    judgment of occupational preparation sets the score.
 7. Return JSON only, exactly in the requested schema."""

ITEM_RULES_HINT = """OUTPUT JSON SCHEMA (one record per eligible item, no extra keys)
{
  "soc": "<the O*NET-SOC code shown to you>",
  "score": <integer or number 0-10>,
  "rationale": "<1-3 sentences: why this score, including the most important matched
                 responsibilities and the most important missing competencies>",
  "items": [
    {"item_type": "task" | "gwa",
     "item_id": "<id exactly as listed>",
     "label": "direct" | "partial" | "none" | "uncertain",
     "supporting_objective_ids": ["<objective id>", ...],
     "explanation": "<short justification>"}
  ]
}"""

GROUPED_SCHEMA = """OUTPUT JSON SCHEMA (one evaluation per SOC, in the order the SOCs appear)
{
  "evaluations": [
    {"soc": "<O*NET-SOC code>",
     "score": <0-10>,
     "rationale": "<1-3 sentences>",
     "items": [
       {"item_type": "task" | "gwa",
        "item_id": "<id exactly as listed>",
        "label": "direct" | "partial" | "none" | "uncertain",
        "supporting_objective_ids": ["<objective id>", ...],
        "explanation": "<short justification>"}
     ]}
  ]
}
Judge each occupation independently against the rubric. Do NOT rank the occupations
against each other, do not force the scores to be distinct, and do not carry evidence
from one occupation into another."""


# --------------------------------------------------------------------------
def build_program_block(profile: dict) -> str:
    lines = ["PROGRAM", f"  Title: {profile['program_title']} "
             f"({profile['award']}, major {profile['major_code']})",
             "  Learning objectives:"]
    for o in profile["objectives"]:
        lines.append(f"    {o['objective_id']} (objective {o['objective_number']}): "
                     f"{o['text']}")
    lines += ["", "  Program description (supplementary context only, not evidence):",
              f"    {profile['program_description']}", ""]
    return "\n".join(lines)


def build_soc_block(soc: dict) -> str:
    lines = [f"OCCUPATION  {soc['onetsoc_code']} -- {soc['title']}",
             f"  Description: {soc['description']}", "",
             f"ELIGIBLE CORE TASKS ({len(soc['tasks'])}) -- each must be judged",
             "  [item_type=task, item_id is the O*NET task_id]"]
    for t in soc["tasks"]:
        lines.append(f"  task {t['item_id']}  [importance {t['im']}]  {t['text']}")
    lines += ["", f"ELIGIBLE IMPORTANT GENERALIZED WORK ACTIVITIES "
                  f"({len(soc['gwas'])}) -- each must be judged",
              "  [item_type=gwa, item_id is the O*NET element_id]"]
    for g in soc["gwas"]:
        lines.append(f"  gwa {g['item_id']}  [importance {g['im']}]  "
                     f"{g['label']}: {g['text']}")
    lines += ["", "=" * 78, ""]
    return "\n".join(lines)


def make_messages(profile: dict, socs: list) -> list:
    sys_msg = ("You are an expert reviewer of community-college career-technical "
               "programs against occupational requirements from the O*NET "
               "database. You evaluate only the evidence that is presented and "
               "you never fabricate occupational items or program objectives.")
    user = [build_program_block(profile),
            RUBRIC,
            "\n" + "\n".join(build_soc_block(s) for s in socs),
            GROUPED_SCHEMA if len(socs) > 1 else ITEM_RULES_HINT]
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(user)}]


# --------------------------------------------------------------------------
def parse_json(content: str) -> dict:
    if content is None:
        raise ValueError("empty content")
    txt = content.strip()
    if txt.startswith("```"):
        txt = txt.split("```")[1]
        if txt.startswith("json"):
            txt = txt[4:]
    i, j = txt.find("{"), txt.rfind("}")
    if i == -1 or j == -1:
        raise ValueError("no JSON object found in response")
    return json.loads(txt[i:j + 1])


def validate(parsed: dict, socs: list, grouped: bool) -> list:
    """Return a list of problems (empty == valid)."""
    errs = []
    expected = {}
    for s in socs:
        expected[s["onetsoc_code"]] = {
            ("task", t["item_id"]) for t in s["tasks"]} | {
            ("gwa", g["item_id"]) for g in s["gwas"]}
    obj_ids = {o["objective_id"] for o in socs[0]["program_objectives"]}

    evals = []
    if grouped:
        evals = parsed.get("evaluations")
        if not isinstance(evals, list):
            return ["top-level 'evaluations' array missing"]
    else:
        evals = [parsed]

    seen_socs = []
    for ev in evals:
        soc = ev.get("soc")
        seen_socs.append(soc)
        if soc not in expected:
            errs.append(f"{soc}: unknown SOC in response")
            continue
        sc = ev.get("score")
        if not isinstance(sc, (int, float)) or not (0 <= sc <= 10):
            errs.append(f"{soc}: score {sc!r} not in 0..10")
        if not ev.get("rationale") or len(str(ev["rationale"]).strip()) < 20:
            errs.append(f"{soc}: rationale missing/too short")
        items = ev.get("items")
        if not isinstance(items, list):
            errs.append(f"{soc}: 'items' not a list")
            continue
        seen = []
        for it in items:
            key = (it.get("item_type"), str(it.get("item_id")))
            seen.append(key)
            lab = it.get("label")
            if lab not in VALID_LABELS:
                errs.append(f"{soc}: bad label {lab!r} for {key}")
            sup = it.get("supporting_objective_ids")
            if sup is None or not isinstance(sup, list):
                errs.append(f"{soc}: supporting_objective_ids missing for {key}")
                sup = []
            sup = [str(x) for x in sup]
            bad = [o for o in sup if o not in obj_ids]
            if bad:
                errs.append(f"{soc}: unknown objective id(s) {bad} for {key}")
            if lab in ("direct", "partial") and not sup:
                errs.append(f"{soc}: label {lab} without objective ids for {key}")
            if lab in ("none", "uncertain") and sup:
                errs.append(f"{soc}: label {lab} with objective ids for {key}")
            if lab in ("direct", "partial") and not str(it.get("explanation") or "").strip():
                errs.append(f"{soc}: empty explanation for positive match {key}")
        exp = expected[soc]
        got = set(seen)
        if len(seen) != len(got):
            dup = [k for k in got if seen.count(k) > 1]
            errs.append(f"{soc}: duplicate item records {dup}")
        missing = exp - got
        extra = got - exp
        if missing:
            errs.append(f"{soc}: {len(missing)} eligible item(s) not judged, "
                        f"first: {sorted(missing)[0]}")
        if extra:
            errs.append(f"{soc}: {len(extra)} fabricated/unknown item(s), "
                        f"first: {sorted(extra)[0]}")
    for s in socs:
        if s["onetsoc_code"] not in seen_socs:
            errs.append(f"{s['onetsoc_code']}: SOC missing from response")
    if grouped and len(seen_socs) != len(set(seen_socs)):
        errs.append("duplicate SOC blocks in grouped response")
    return errs


# --------------------------------------------------------------------------
def load_packets(cfg: dict, profile: dict) -> tuple:
    import sqlite3

    ranks = []
    with open(os.path.join(OUT_DIR, "candidate_soc_rankings.csv"),
              encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            ranks.append(row)
    n = cfg["retrieval"]["judge_top_n"]
    top = [r for r in ranks if r["judged_top10"] == "Y"]
    if len(top) != n:
        raise SystemExit(f"expected {n} judged SOCs, found {len(top)}")

    conn = sqlite3.connect(os.path.join(CACHE_DIR, "onet31.sqlite"))
    conn.row_factory = sqlite3.Row
    titles = dict(conn.execute("select onetsoc_code, title from occupation_data"))
    descs = dict(conn.execute("select onetsoc_code, description from occupation_data"))

    items = {"task": {}, "gwa": {}}
    with open(os.path.join(OUT_DIR, "onet_items.csv"), encoding="utf-8",
              newline="") as fh:
        for row in csv.DictReader(fh):
            if row["eligible"] != "Y":
                continue
            items[row["item_type"]].setdefault(row["onetsoc_code"], []).append(row)
    conn.close()

    packets = []
    for r in sorted(top, key=lambda x: int(x["retrieval_rank"])):
        soc = r["onetsoc_code"]
        tasks = [{"item_id": x["item_id"], "text": x["text"],
                  "im": x["im_value"]} for x in items["task"].get(soc, [])]
        gwas = [{"item_id": x["item_id"], "text": x["text"],
                 "label": x["label"], "im": x["im_value"]}
                for x in items["gwa"].get(soc, [])]
        tasks.sort(key=lambda t: t["item_id"])
        gwas.sort(key=lambda g: g["item_id"])
        packets.append({
            "onetsoc_code": soc,
            "soc6": r["soc6"],
            "title": titles[soc],
            "description": descs[soc],
            "tasks": tasks,
            "gwas": gwas,
            "retrieval_rank": int(r["retrieval_rank"]),
            "program_objectives": profile["objectives"],
        })
    return packets


def est_cost_chat(model: str, messages: list, max_tokens: int) -> float:
    txt = "\n".join(m["content"] for m in messages)
    return (orc._estimate_tokens(txt) / 1e6 * orc.price_for(model, "input")
            + max_tokens / 1e6 * orc.price_for(model, "output"))


def run_call(label: str, soc_code: str, messages: list, cfg: dict,
             budget: orc.Budget, dry: bool) -> dict:
    llm = cfg["llm"]
    res = orc.chat(
        cfg["models"]["judge"], messages, budget,
        temperature=llm["temperature"],
        max_tokens=(llm["max_tokens_grouped"] if len(soc_code.split("+")) > 1
                    else llm["max_tokens_independent"]),
        response_format=llm.get("response_format"),
        cache_dir=LLM_CACHE, dry_run=dry,
    )
    res["label"] = label
    res["soc"] = soc_code
    res["n_messages"] = len(messages)
    res["prompt_chars"] = sum(len(m["content"]) for m in messages)
    return res


def save_raw(label: str, name: str, payload: dict) -> None:
    os.makedirs(LLM_CACHE, exist_ok=True)
    p = os.path.join(LLM_CACHE, f"parsed__{label}__{name}.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-grouped-reversed", action="store_true")
    args = ap.parse_args()

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(OUT_DIR, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)

    orc.init_credentials(ROOT)
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    dry = args.dry_run or cfg.get("dry_run", False)
    model = cfg["models"]["judge"]
    packets = load_packets(cfg, profile)
    print(f"judge model   : {model}")
    print(f"budget        : spent ${budget.spent:.4f} / cap ${budget.cap:.2f}")
    print(f"packets       : {len(packets)} SOCs, "
          f"{sum(len(p['tasks']) for p in packets)} tasks + "
          f"{sum(len(p['gwas']) for p in packets)} GWAs total")

    # ---- dry run: cost estimate for every planned call -------------------
    if dry:
        ind_est = sum(est_cost_chat(model, make_messages(profile, [p]), cfg["llm"]["max_tokens_independent"])
                      for p in packets)
        grp = est_cost_chat(model, make_messages(profile, packets),
                            cfg["llm"]["max_tokens_grouped"])
        print(f"  independent: {len(packets)} calls, "
              f"est input ~{sum(orc._estimate_tokens(''.join(m['content'] for m in make_messages(profile, [p]))) for p in packets):,} tokens, "
              f"upper-bound est cost ${ind_est:.4f}")
        print(f"  grouped    : 1 call, est input "
              f"~{orc._estimate_tokens(''.join(m['content'] for m in make_messages(profile, packets))):,} tokens, "
              f"upper-bound est cost ${grp:.4f}")
        print(f"  grouped_reversed: 1 call (same size) est ${grp:.4f}")
        print(f"  NOTE: estimates use max_tokens as the output ceiling; "
              f"actual billed output is typically far smaller.")
        print(f"  budget spent so far (embeddings): ${budget.spent:.4f} / ${budget.cap:.2f}")
        return 0

    judgments = []       # rows for task_gwa_judgments.csv
    score_rows = []      # rows for soc_alignment_*.csv
    failures = []

    def handle(condition: str, packets_for_call: list, msgs: list,
               res: dict) -> list:
        """validate + persist; returns score rows (empty on failure)."""
        grouped = len(packets_for_call) > 1
        if res.get("dry_run"):
            return []
        if not res.get("content"):
            failures.append({"condition": condition, "error": "empty content",
                             "finish_reason": res.get("finish_reason")})
            return []
        for attempt in range(MAX_RETRIES + 1):
            try:
                parsed = parse_json(res["content"])
            except Exception as exc:
                errs = [f"JSON parse error: {exc}"]
                parsed = None
            else:
                errs = validate(parsed, packets_for_call, grouped)
            if not errs:
                break
            if attempt == MAX_RETRIES:
                failures.append({"condition": condition,
                                 "soc": [p["onetsoc_code"] for p in packets_for_call],
                                 "errors": errs[:20],
                                 "cache_key": res.get("cache_key")})
                print(f"  !! {condition}: validation failed after "
                      f"{attempt + 1} attempts: {errs[0]}")
                return []
            print(f"  retrying {condition} "
                  f"({[p['onetsoc_code'] for p in packets_for_call]}): {errs[0]}")
            msgs = msgs + [{"role": "assistant", "content": res["content"]},
                           {"role": "user", "content":
                            "Your JSON failed validation. Fix ONLY what is needed and "
                            "return the complete corrected JSON in the same schema:\n- "
                            + "\n- ".join(errs[:15])}]
            res = orc.chat(model, msgs, budget,
                           temperature=cfg["llm"]["temperature"],
                           max_tokens=cfg["llm"]["max_tokens_grouped" if grouped
                                               else "max_tokens_independent"],
                           response_format=cfg["llm"].get("response_format"),
                           cache_dir=LLM_CACHE, dry_run=False)
            res["cache_hit"] = False

        evals = parsed["evaluations"] if grouped else [parsed]
        order = {p["onetsoc_code"]: i + 1
                 for i, p in enumerate(packets_for_call)}
        rows = []
        for ev in evals:
            soc = ev["soc"]
            pk = next(p for p in packets_for_call if p["onetsoc_code"] == soc)
            for it in ev["items"]:
                key = str(it["item_id"])
                src = next((x for x in pk["tasks"] + pk["gwas"]
                            if x["item_id"] == key), None)
                judgments.append({
                    "run_id": cfg["run_id"],
                    "program_key": profile["program_key"],
                    "condition": condition,
                    "onetsoc_code": soc,
                    "soc6": soc[:7],
                    "item_type": it["item_type"],
                    "item_id": key,
                    "label": it["label"],
                    "credit": CREDIT[it["label"]],
                    "supporting_objective_ids": "|".join(
                        it.get("supporting_objective_ids") or []),
                    "explanation": it.get("explanation", ""),
                    "item_text": (src or {}).get("text", ""),
                    "item_importance": (src or {}).get("im", ""),
                    "model": model,
                    "prompt_version": cfg["llm"]["prompt_version"],
                    "response_id": res.get("response_id", ""),
                })
            rows.append({
                "run_id": cfg["run_id"],
                "program_key": profile["program_key"],
                "condition": condition,
                "onetsoc_code": soc,
                "soc6": soc[:7],
                "occupation_title": pk["title"],
                "retrieval_rank": pk["retrieval_rank"],
                "position_in_prompt": order[soc],
                "llm_score": ev["score"],
                "llm_rationale": ev["rationale"],
                "n_eligible_tasks": len(pk["tasks"]),
                "n_eligible_gwas": len(pk["gwas"]),
                "model": model,
                "prompt_version": cfg["llm"]["prompt_version"],
                "response_format": cfg["llm"].get("response_format"),
                "temperature": cfg["llm"]["temperature"],
                "max_tokens": cfg["llm"]["max_tokens_grouped" if grouped
                                          else "max_tokens_independent"],
                "response_id": res.get("response_id", ""),
                "prompt_chars": res.get("prompt_chars", ""),
                "prompt_tokens": (res.get("usage") or {}).get("prompt_tokens", ""),
                "completion_tokens": (res.get("usage") or {}).get("completion_tokens", ""),
                "reasoning_tokens": ((res.get("usage") or {})
                                     .get("completion_tokens_details", {}) or {}).get("reasoning_tokens", ""),
                "cost_usd": res.get("cost_usd", ""),
                "latency_s": res.get("latency_s", ""),
                "cache_hit": res.get("cache_hit", False),
            })
        return rows

    # ---- phase 1: calibration on the top-ranked SOC ----------------------
    print("\n[1/4] calibration -- independent evaluation of the top-ranked SOC")
    first = packets[0]
    t0 = time.time()
    msgs0 = make_messages(profile, [first])
    res = run_call("independent", first["onetsoc_code"], msgs0, cfg, budget, dry)
    rows = handle("independent", [first], msgs0, res)
    if not rows:
        print("  calibration FAILED -- stopping before any further spend")
        print(json.dumps(failures, indent=2)[:2000])
        return 2
    score_rows.extend(rows)
    save_raw("independent", first["onetsoc_code"], parse_json(res["content"]))
    print(f"  PASS  score={rows[0]['llm_score']}  "
          f"prompt_tokens={rows[0]['prompt_tokens']}  "
          f"completion_tokens={rows[0]['completion_tokens']} "
          f"(reasoning {rows[0]['reasoning_tokens']})  "
          f"cost=${float(rows[0]['cost_usd']):.5f}  "
          f"latency={rows[0]['latency_s']}s  wall={time.time()-t0:.1f}s")
    n_judged = len([j for j in judgments
                    if j["condition"] == "independent"
                    and j["onetsoc_code"] == first["onetsoc_code"]])
    expect = len(first["tasks"]) + len(first["gwas"])
    print(f"  judgments for calibration SOC: {n_judged}/{expect}")
    per_call = float(rows[0]["cost_usd"])
    remaining_calls = (len(packets) - 1) + 2  # 9 independent + grouped + reversed
    print(f"  projection: ${per_call:.4f}/call x {remaining_calls} calls "
          f"= ${per_call * remaining_calls:.4f}; budget left ${budget.remaining:.4f}")
    if budget.remaining <= 0:
        print("  budget exhausted -- stopping")
        return 3

    # ---- phase 2: remaining independent evaluations ----------------------
    print(f"\n[2/4] independent evaluations for {len(packets)-1} remaining SOCs")
    for p in packets[1:]:
        msgs = make_messages(profile, [p])
        res = run_call("independent", p["onetsoc_code"], msgs, cfg, budget, dry)
        rws = handle("independent", [p], msgs, res)
        if rws:
            score_rows.extend(rws)
            save_raw("independent", p["onetsoc_code"], parse_json(res["content"]))
            print(f"  {p['onetsoc_code']} score={rws[0]['llm_score']} "
                  f"tokens={rws[0]['prompt_tokens']}/{rws[0]['completion_tokens']} "
                  f"cost=${float(rws[0]['cost_usd']):.5f} "
                  f"left=${budget.remaining:.4f}")
        if budget.remaining <= 0:
            print("  budget exhausted -- stopping")
            break

    # ---- phase 3: grouped evaluation -------------------------------------
    print("\n[3/4] grouped evaluation (all 10 SOCs in one request)")
    if budget.remaining > 0:
        msgs = make_messages(profile, packets)
        res = run_call("grouped", "+".join(p["onetsoc_code"] for p in packets),
                       msgs, cfg, budget, dry)
        rws = handle("grouped", packets, msgs, res)
        score_rows.extend(rws)
        if rws:
            save_raw("grouped", "all", parse_json(res["content"]))
            print(f"  grouped: {len(rws)} SOCs scored, "
                  f"tokens={rws[0]['prompt_tokens']}/{rws[0]['completion_tokens']} "
                  f"cost=${float(rws[0]['cost_usd']):.5f} "
                  f"left=${budget.remaining:.4f}")

    # ---- phase 4: reversed-order repeat ----------------------------------
    print("\n[4/4] grouped evaluation with reversed candidate order")
    if not args.skip_grouped_reversed and budget.remaining > 0:
        rev = list(reversed(packets))
        msgs = make_messages(profile, rev)
        res = run_call("grouped_reversed",
                       "+".join(p["onetsoc_code"] for p in rev), msgs, cfg,
                       budget, dry)
        rws = handle("grouped_reversed", rev, msgs, res)
        score_rows.extend(rws)
        if rws:
            save_raw("grouped_reversed", "all", parse_json(res["content"]))
            print(f"  grouped_reversed: {len(rws)} SOCs scored, "
                  f"tokens={rws[0]['prompt_tokens']}/{rws[0]['completion_tokens']} "
                  f"cost=${float(rws[0]['cost_usd']):.5f} "
                  f"left=${budget.remaining:.4f}")

    # ---- persist ---------------------------------------------------------
    os.makedirs(OUT_DIR, exist_ok=True)
    if judgments:
        p = os.path.join(OUT_DIR, "task_gwa_judgments.csv")
        with open(p, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(judgments[0].keys()))
            w.writeheader()
            w.writerows(judgments)
        print(f"\nwrote {p} ({len(judgments)} rows)")
    if score_rows:
        ind = [r for r in score_rows if r["condition"] == "independent"]
        grp = [r for r in score_rows if r["condition"] != "independent"]
        for name, rows_ in (("soc_alignment_independent.csv", ind),
                            ("soc_alignment_grouped.csv", grp)):
            p = os.path.join(OUT_DIR, name)
            with open(p, "w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows_[0].keys()))
                w.writeheader()
                w.writerows(rows_)
            print(f"wrote {p} ({len(rows_)} rows)")
    if failures:
        p = os.path.join(OUT_DIR, "llm_validation_failures.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"wrote {p} ({len(failures)} failures)")

    print(f"\nbudget: spent ${budget.spent:.4f} / cap ${budget.cap:.2f} "
          f"(remaining ${budget.remaining:.4f})")
    return 0 if not failures else 4


if __name__ == "__main__":
    raise SystemExit(main())