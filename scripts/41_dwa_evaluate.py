#!/usr/bin/env python
"""Round 6, Experiment A: program learning objectives -> DWAs.

    uv run --with numpy --with requests python scripts/41_dwa_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/41_dwa_evaluate.py --pilot
    uv run --with numpy --with requests python scripts/41_dwa_evaluate.py
    uv run --with numpy --with requests python scripts/41_dwa_evaluate.py --reliability

One independent per-SOC prompt per call. The prompt carries the program
title, the four verified PLOs, the official SOC title/description and the
UNIQUE occupation-linked DWA list (deduplicated across tasks and hierarchy
paths). Round 4/5 judgments, scores and linked task statements are NOT shown:
the judge evaluates the PLOs against the DWAs on their own.

Outputs (outputs/run_006/):
    plo_dwa_judgments.csv            one row per unique (SOC, DWA) per draw
    plo_dwa_scores.csv               per-SOC call metadata and usage
    plo_dwa_validation_failures.json only when a call cannot validate
    prompt_packet_round6_condition_a.txt   sanitized, no credentials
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

CONDITION = "A"
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
VALID_LABELS = set(CREDIT)
MAX_RETRIES = 2

RUBRIC = """STRICT ACTIVITY-MATCHING RUBRIC (Round 6, Condition A)

Evaluate each O*NET Detailed Work Activity (DWA) below against the four
program learning objectives. A DWA names a *generalized work activity* that
workers in this occupation perform (for example "Research crop management
methods" or "Recommend products or services to customers").

LABELS
  direct    (credit 1.0)  A PLO explicitly establishes the principal activity
                          or competency described by the DWA.
  partial   (credit 0.5)  A PLO establishes a substantive, identifiable
                          COMPONENT of the activity, but significant parts of
                          the activity remain unsupported.
  none      (credit 0.0)  No PLO establishes a meaningful component of the
                          activity.
  uncertain (credit 0.0)  The evidence is ambiguous or insufficient for a
                          reliable classification. Keep distinct from 'none'.

EVIDENCE RULES
 E1  Evidence must come from a LEARNING OBJECTIVE. Never cite the occupation
     description, the occupation title, the program title, the DWA wording
     itself, a presumed license, or world knowledge.
 E2  For every 'direct' or 'partial' you MUST return all of:
       dwa_element_id and the exact DWA description as shown
       supporting_plo_ids        one or more of the four PLO ids
       evidence_quote            an EXACT VERBATIM substring of that PLO
       principal_activity_verb   the main verb of the activity (e.g. "research",
                                 "recommend", "apply", "calibrate")
       activity_object           what the verb acts on (e.g. "crop management
                                 methods", "customers")
       supported_competency      the competency the cited PLO establishes
       missing_competency        what the PLO does not establish ("" if direct)
       credit                    1.0 or 0.5
       explanation               short justification
     For 'none' and 'uncertain' the evidence fields must be empty and
     credit must be 0.0; explanation is still required.
 E3  SHARED TOPIC IS NOT A MATCH. Knowledge about a subject does not
     establish the ability to perform an activity.
       Example: DWA "Research crop management methods." vs PLO "Summarize
       practical applications of crop-production systems." -> the PLO
       documents knowledge of crop-production methods, not the activity of
       conducting research. Do not award partial credit for topical overlap.
       Example: DWA "Recommend products or services to customers." vs PLO
       "Articulate principles of integrated pest management." -> no
       customer-facing recommendation competency is established.
 E4  Do not infer an occupational competency from the program TITLE. The
     title identifies the subject only.
 E5  Judge each DWA exactly once, by dwa_element_id. Never invent an id and
     never omit one. Several tasks or hierarchy paths may point at the same
     DWA; it is still ONE judgment.
 E6  The linked Core Task statements are intentionally withheld: classify the
     DWA on the activity wording and the PLOs alone."""

SCHEMA = """OUTPUT JSON SCHEMA (exactly one record per dwa_element_id listed)
{
  "soc": "<the O*NET-SOC code shown to you>",
  "condition": "A",
  "items": [
    {"item_type": "dwa",
     "item_id": "<dwa_element_id>",
     "dwa_description": "<the exact DWA text shown to you>",
     "label": "direct" | "partial" | "none" | "uncertain",
     "credit": <1.0 | 0.5 | 0.0>,
     "supporting_plo_ids": ["<plo id>", ...],
     "evidence_quote": "<exact verbatim substring of that PLO>",
     "principal_activity_verb": "<main verb of the activity>",
     "activity_object": "<what the verb acts on>",
     "supported_competency": "<competency established by the PLO>",
     "missing_competency": "<what is not established, or empty>",
     "explanation": "<short justification>"}
  ],
  "notes": "<1-2 sentences: which kinds of activity this program does and does not reach>"
}
The 0-10 scale is NOT used in this condition; report only the item labels."""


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


def quote_supported(quote: str, plo_text: str) -> bool:
    q = norm_ws(quote)
    o = norm_ws(plo_text)
    if not q:
        return False
    if q in o:
        return True
    q2 = q.rstrip(".…").strip()
    return len(q2) >= 20 and q2 in o


def load_inventory():
    """{soc: [unique DWA rows sorted by n_linked_core_tasks desc]}"""
    out = {}
    for r in rd(os.path.join(OUT6, "onet_soc_dwa_inventory.csv")):
        out.setdefault(r["onetsoc_code"], []).append(r)
    for soc in out:
        out[soc].sort(key=lambda r: (-int(r["n_linked_core_tasks"]),
                                     r["dwa_element_id"]))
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


def dwa_block(rows) -> str:
    L = [f"OCCUPATION-SPECIFIC O*NET DETAILED WORK ACTIVITIES "
         f"({len(rows)}) -- judge every one, exactly once:",
         "  Each DWA below is a deduplicated occupation-activity unit. The "
         "Core Tasks linked to it are withheld by design.",
         ""]
    for r in rows:
        L.append(f'  dwa {r["dwa_element_id"]}')
        L.append(f'      "{r["dwa_text"]}"')
        L.append(f'      hierarchy: under IWA {r["iwa_element_id"]} '
                 f'"{r["iwa_name"]}" / GWA {r["gwa_element_id"]} '
                 f'"{r["gwa_name"]}"')
    L.append("")
    return "\n".join(L)


def make_messages(profile, soc, soc_title, soc_desc, rows):
    L = [program_block(profile),
         f"OCCUPATION  {soc} -- {soc_title}",
         "  OFFICIAL OCCUPATION DESCRIPTION (context for what the occupation "
         "is; NEVER evidence that the program teaches anything):",
         f"    {soc_desc}",
         "",
         dwa_block(rows),
         RUBRIC,
         SCHEMA]
    sys_msg = ("You are an expert reviewer of community-college "
               "career-technical programs against O*NET occupational "
               "activities. You use only the evidence presented and never "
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


def validate(parsed, soc, rows, profile):
    errs = []
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    if parsed.get("condition") != CONDITION:
        errs.append(f"condition {parsed.get('condition')!r} != {CONDITION}")
    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    exp = {r["dwa_element_id"]: r["dwa_text"] for r in rows}
    plo = {o["objective_id"]: o["text"] for o in profile["objectives"]}
    seen = []
    for it in items:
        eid = str(it.get("item_id"))
        seen.append(eid)
        if it.get("item_type") != "dwa":
            errs.append(f"item_type must be 'dwa' (got {it.get('item_type')!r})")
        lab = it.get("label")
        if lab not in VALID_LABELS:
            errs.append(f"bad label {lab!r} for {eid}")
        credit = it.get("credit")
        if not isinstance(credit, (int, float)) or \
                abs(float(credit) - CREDIT.get(lab, -1)) > 1e-9:
            errs.append(f"credit {credit!r} inconsistent with label {lab!r} "
                        f"on {eid}")
        # the model must echo the DWA text it judged (exact match)
        if eid in exp and norm_ws(str(it.get("dwa_description") or "")) != \
                norm_ws(exp[eid]):
            errs.append(f"dwa_description does not match the listed DWA on "
                        f"{eid}")
        ids = [str(x) for x in (it.get("supporting_plo_ids") or [])]
        quote = str(it.get("evidence_quote") or "")
        if lab in ("direct", "partial"):
            if not ids:
                errs.append(f"{lab} without supporting_plo_ids: {eid}")
            bad = [o for o in ids if o not in plo]
            if bad:
                errs.append(f"unknown plo id(s) {bad} on {eid}")
            if not quote:
                errs.append(f"{lab} without evidence_quote: {eid}")
            elif not bad and not any(quote_supported(quote, plo[o])
                                     for o in ids):
                errs.append(f"evidence_quote is not a verbatim substring of "
                            f"the cited PLO on {eid}: {quote[:60]!r}")
            for f in ("principal_activity_verb", "activity_object",
                      "supported_competency", "explanation"):
                if not str(it.get(f) or "").strip():
                    errs.append(f"{lab} missing {f} on {eid}")
            if float(credit or 0) <= 0:
                errs.append(f"{lab} must carry positive credit on {eid}")
        else:
            if ids or quote:
                errs.append(f"{lab} must not carry PLO evidence: {eid}")
            if float(credit or 0) != 0.0:
                errs.append(f"{lab} must carry credit 0.0 on {eid}")
            if not str(it.get("explanation") or "").strip():
                errs.append(f"{lab} missing explanation on {eid}")
        for f in ("principal_activity_verb", "activity_object",
                  "supported_competency", "explanation"):
            v = str(it.get(f) or "").lower()
            if "occupation description" in v or "job description" in v:
                errs.append(f"{eid} cites the occupation description as "
                            f"evidence in {f}")
    if set(seen) != set(exp):
        missing = set(exp) - set(seen)
        if missing:
            errs.append(f"{len(missing)} DWA(s) not judged, "
                        f"first: {sorted(missing)[0]}")
        extra = set(seen) - set(exp)
        if extra:
            errs.append(f"{len(extra)} fabricated DWA id(s), "
                        f"first: {sorted(extra)[0]}")
    if len(seen) != len(set(seen)):
        errs.append("duplicate DWA records")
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
    r6cfg = {"run_id": "run_006", "prompt_version": "pca_dwa_v1.0"}
    p = os.path.join(ROOT, "config_run_006.json")
    if os.path.exists(p):
        r6cfg.update(json.load(open(p, encoding="utf-8")))

    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)
    inv = load_inventory()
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
                 if s in r6cfg.get("reliability_sample", [])]
        mode = "reliability"
    elif args.pilot:
        order = [s for s in order if s in r6cfg.get("pilot_socs", [])]
        mode = "pilot"
    else:
        mode = "full"
    if args.limit:
        order = order[:args.limit]
    print(f"condition {CONDITION} (PLO -> DWA) | mode: {mode} -- "
          f"{len(order)} SOC(s): {', '.join(order)}")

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
    pj = os.path.join(OUT6, f"plo_dwa_judgments{suf}.csv")
    ps = os.path.join(OUT6, "plo_dwa_scores.csv")

    def _load(path):
        return rd(path) if os.path.exists(path) else []

    J, SC = _load(pj), _load(ps)
    done = {(r["onetsoc_code"], int(r["draw"])) for r in SC}
    print(f"resume (draw {draw}): {sum(1 for k in done if k[1]==draw)} SOC "
          f"calls done, {len(J)} judgment rows")
    os.makedirs(OUT6, exist_ok=True)

    if args.dry_run:
        tot = est = 0
        n = 0
        for soc in order:
            msgs = make_messages(profile, soc, title_by[soc], desc[soc],
                                 inv[soc])
            tok = orc._estimate_tokens("\n".join(m["content"] for m in msgs))
            cap = llm["max_tokens_independent"]
            est += tok / 1e6 * orc.price_for(model, "input")
            est += cap / 1e6 * orc.price_for(model, "output")
            tot += tok
            n += 1
            print(f"  {soc}: {len(inv[soc])} DWAs, ~{tok:,} prompt tokens")
        print(f"  {n} calls, ~{tot:,} prompt tokens, upper-bound ${est:.4f}")
        print(f"  spent so far: ${budget.spent:.4f} / ${budget.cap:.2f}")
        return 0

    failures = []
    packet_saved = False
    for i, soc in enumerate(order, start=1):
        if (soc, draw) in done:
            print(f"  [{i}/{len(order)}] {soc} already done")
            continue
        if budget.remaining <= 0:
            print("  budget exhausted -- stopping")
            break
        rows = inv[soc]
        msgs = make_messages(profile, soc, title_by[soc], desc[soc], rows)
        if not packet_saved and draw == 1:
            with open(os.path.join(OUT6,
                                   "prompt_packet_round6_condition_a.txt"),
                      "w", encoding="utf-8") as fh:
                fh.write("\n\n".join(m["content"] for m in msgs))
            packet_saved = True
        res, parsed = _call(model, msgs, budget, llm, temp, draw,
                            lambda x: validate(x, soc, rows, profile),
                            failures, soc)
        if not parsed:
            continue
        u = res.get("usage") or {}
        SC.append({
            "run_id": "run_006", "onetsoc_code": soc, "soc6": soc[:7],
            "condition": CONDITION, "draw": draw,
            "n_dwas_sent": len(rows),
            "n_dwas_judged": len(parsed.get("items") or []),
            "positive_matches": sum(1 for it in parsed["items"]
                                    if it["label"] in ("direct", "partial")),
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
        meta = {r["dwa_element_id"]: r for r in rows}
        for it in parsed["items"]:
            J.append(_judg_row(soc, it, meta, profile, r6cfg, model, res,
                               draw, temp))
        write_csv(pj, J)
        write_csv(ps, SC)
        npos = sum(1 for it in parsed["items"]
                   if it["label"] in ("direct", "partial"))
        print(f"  [{i}/{len(order)}] {soc} dwas={len(parsed['items'])}/"
              f"{len(rows)} pos={npos} tok={u.get('prompt_tokens')}/"
              f"{u.get('completion_tokens')} "
              f"${float(res['cost_usd']):.5f} "
              f"left=${budget.remaining:.4f}")

    if failures:
        fp = os.path.join(OUT6, "plo_dwa_validation_failures.json")
        with open(fp, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"WROTE {fp}")
    print(f"\njudgments: {len(J)} rows | score rows: {len(SC)}")
    print(f"budget: ${budget.spent:.4f} / ${budget.cap:.4f}")
    return 4 if failures else 0


def _judg_row(soc, it, meta, profile, r6cfg, model, res, draw, temp):
    eid = str(it["item_id"])
    m = meta[eid]
    return {
        "run_id": "run_006", "program_key": profile["program_key"],
        "onetsoc_code": soc, "soc6": soc[:7],
        "condition": CONDITION, "evidence_source": "plo", "draw": draw,
        "dwa_element_id": eid, "dwa_text": m["dwa_text"],
        "dwa_description_echoed": it.get("dwa_description", ""),
        "iwa_element_id": m["iwa_element_id"], "iwa_name": m["iwa_name"],
        "gwa_element_id": m["gwa_element_id"], "gwa_name": m["gwa_name"],
        "n_linked_core_tasks": m["n_linked_core_tasks"],
        "linked_core_task_ids": m["linked_core_task_ids"],
        "in_denominator": "Y",
        "label": it["label"], "credit": it["credit"],
        "supporting_plo_ids": "|".join(it.get("supporting_plo_ids") or []),
        "evidence_quote": it.get("evidence_quote", ""),
        "principal_activity_verb": it.get("principal_activity_verb", ""),
        "activity_object": it.get("activity_object", ""),
        "supported_competency": it.get("supported_competency", ""),
        "missing_competency": it.get("missing_competency", ""),
        "explanation": it.get("explanation", ""),
        "dwa_task_credit_transfer": "forbidden (diagnostic only)",
        "model": model, "prompt_version": r6cfg["prompt_version"],
        "temperature": temp, "response_id": res.get("response_id", ""),
        "onet_release": m["onet_release"],
    }


def _call(model, msgs, budget, llm, temp, draw, validator, failures, soc):
    for attempt in range(MAX_RETRIES + 1):
        res = orc.chat(model, msgs, budget, temperature=temp,
                       max_tokens=llm["max_tokens_independent"],
                       response_format=llm.get("response_format"),
                       cache_dir=LLM_CACHE, timeout=900,
                       cache_salt=("draw2" if draw == 2 else ""),
                       record_extra={"condition": CONDITION, "draw": draw})
        content = res["content"]
        try:
            parsed = parse_json(content)
            errs = validator(parsed)
        except Exception as exc:
            parsed, errs = None, [f"JSON parse error: {exc}"]
        if not errs:
            return res, parsed
        if attempt == MAX_RETRIES:
            failures.append({"soc": soc, "condition": CONDITION,
                             "errors": errs[:15]})
            print(f"  !! {soc} FAILED: {errs[0]}")
            return res, None
        print(f"  retrying {soc}: {errs[0]}")
        msgs = msgs + [{"role": "assistant", "content": content},
                       {"role": "user", "content":
                        "Your JSON failed validation. Fix ONLY what is needed "
                        "and return the complete corrected JSON in the same "
                        "schema:\n- " + "\n- ".join(errs[:15])}]
    return res, None


if __name__ == "__main__":
    orc.RUN_LABEL = "run_006"
    raise SystemExit(main())
