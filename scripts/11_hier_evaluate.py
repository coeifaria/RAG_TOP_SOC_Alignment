#!/usr/bin/env python
"""Round 2, step 2: integrated hierarchical LLM evaluation, one independent
session per SOC (no grouped prompt this round).

    uv run --with numpy --with requests python scripts/11_hier_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/11_hier_evaluate.py --pilot
    uv run --with numpy --with requests python scripts/11_hier_evaluate.py

The rubric, program block, labels, generation settings and JSON item schema are
IMPORTED from Round 1 (scripts/04_llm_evaluate.py) so that only the evidence
organization changes.  Round 2 adds hierarchy rules + an `inconsistencies` array.

Pilot SOCs (checked before the remaining eight): 37-2021.00, 37-3012.00.

Outputs (run_002):
    outputs/run_002/hierarchical_llm_judgments.csv
    outputs/run_002/hierarchical_llm_scores.csv
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)

import openrouter_client as orc  # noqa: E402

OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_002")
CACHE_DIR = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE_DIR, "llm_responses_run_002")
LEDGER = os.path.join(CACHE_DIR, "api_usage.jsonl")

VALID_LABELS = {"direct", "partial", "none", "uncertain"}
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}
MAX_RETRIES = 2
PILOT = ["37-2021.00", "37-3012.00"]

HIER_RULES = """
ROUND 2 -- HOW TO USE THE HIERARCHY (in addition to rules 1-7 above)

 8. The occupational evidence is organized as GWA > IWA > DWA > Task using the
    OFFICIAL O*NET relationships. Read each task together with its parent DWA,
    IWA and GWA: the parents describe the broader work activity the task sits in.
 9. Judge each unique eligible Core Task EXACTLY ONCE, keyed by task_id, even
    when the same task appears under more than one branch. Repeated appearances
    are cross-references showing the task's other parents -- never emit a second
    judgment for them.
10. Judge every GWA marked [JUDGE: gwa ...] exactly once, keyed by element_id.
    GWAs marked [CONTEXTUAL] are below the occupation's importance threshold;
    they appear only to interpret their tasks and MUST NOT appear in your
    `items` output. They are excluded from the scoring denominator.
11. Do NOT copy a label from a task onto its parent GWA, or from a GWA onto its
    tasks. They are different levels of work activity and are scored separately.
    A broad GWA can only be `direct` if the objectives genuinely support the
    whole activity -- sharing generic vocabulary (decision making, planning,
    communicating) is not sufficient.
12. After judging, check consistency across each branch: if a task's judgment is
    materially inconsistent with a related GWA judgment (or two branches imply
    contradictory support), record it in `inconsistencies`. If everything is
    consistent, return an empty array. Never invent ids that are not in the
    packet.
13. Tasks listed under UNMAPPED TASKS (no resolvable parent chain) are still in
    the task denominator; judge them normally on their own text."""

SCHEMA = """OUTPUT JSON SCHEMA (one record per JUDGE item, no extra keys)
{
  "soc": "<the O*NET-SOC code shown to you>",
  "score": <integer or number 0-10>,
  "rationale": "<1-3 sentences: why this score, naming the most important
                 matched responsibilities and the most important gaps>",
  "items": [
    {"item_type": "task" | "gwa",
     "item_id": "<task_id or gwa element_id exactly as listed>",
     "label": "direct" | "partial" | "none" | "uncertain",
     "supporting_objective_ids": ["<objective id>", ...],
     "explanation": "<short justification citing the objective wording>"}
  ],
  "inconsistencies": [
    {"gwa_element_id": "<gwa element_id from this packet>",
     "task_ids": ["<task_id>", ...],
     "explanation": "<what is inconsistent and why it matters>"}
  ]
}"""


def load_round1():
    spec = importlib.util.spec_from_file_location(
        "r1_llm", os.path.join(SCRIPTS, "04_llm_evaluate.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["r1_llm"] = mod
    spec.loader.exec_module(mod)
    return mod


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


# --------------------------------------------------------------------------
def build_hierarchy_block(soc_obj: dict) -> str:
    seen = set()
    L = []
    A = L.append
    A(f"OCCUPATION  {soc_obj['onetsoc_code']} -- {soc_obj['occupation_title']}")
    A(f"  Description: {soc_obj['description']}")
    A("")
    A(f"ELIGIBLE CORE TASKS: {len(soc_obj['eligible_task_ids'])}   "
      f"IMPORTANT GWAs (denominator): {len(soc_obj['eligible_gwa_ids'])}")
    A("Every item marked [JUDGE] must appear exactly once in your output.")
    A("")
    A("HIERARCHY  (GWA > IWA > DWA > Task)")
    A("-" * 78)
    for g in soc_obj["branches"]:
        flag = "[JUDGE: gwa %s]" % g["gwa_element_id"] if g["in_gwa_denominator"] \
            else "[CONTEXTUAL -- excluded from GWA denominator]"
        im = ("importance %.2f" % g["gwa_importance"]) if g["gwa_importance"] is not None \
            else "no rating"
        A(f'GWA {g["gwa_element_id"]}  "{g["gwa_name"]}"  ({im})  {flag}')
        A(f'    {g["gwa_description"]}')
        if not g["iwas"]:
            continue      # standalone GWAs are listed in their own section
        for i in g["iwas"]:
            A(f'  IWA {i["iwa_element_id"]}  "{i["iwa_name"]}"')
            if i["iwa_description"] and i["iwa_description"] != i["iwa_name"]:
                A(f'      {i["iwa_description"]}')
            for d in i["dwas"]:
                A(f'    DWA {d["dwa_element_id"]}  "{d["dwa_name"]}"')
                for t in d["tasks"]:
                    im_t = (f'importance {t["task_importance"]:.2f}'
                            if t["task_importance"] is not None else "no rating")
                    rt_t = (f' relevance {t["task_relevance"]:.0f}'
                            if t["task_relevance"] is not None else "")
                    if t["task_id"] in seen:
                        A(f'        task {t["task_id"]}  [CROSS-REFERENCE: '
                          f'judged once elsewhere under another branch; '
                          f'parentage only]  "{t["task_text"]}"')
                    else:
                        seen.add(t["task_id"])
                        A(f'        task {t["task_id"]}  [JUDGE: task '
                          f'{t["task_id"]}]  ({im_t}{rt_t})')
                        A(f'            "{t["task_text"]}"')
        A("")
    # eligible GWAs that never got a branch are appended by the caller
    A("-" * 78)
    return "\n".join(L)


def make_messages(profile, r1, soc_obj):
    hier = build_hierarchy_block(soc_obj)
    standalone = [g for g in soc_obj["branches"]
                  if not any(i["dwas"] for i in g["iwas"])]
    lines = [hier, ""]
    if standalone:
        lines.append(f"IMPORTANT GWAs WITH NO ELIGIBLE DESCENDANT CORE TASK "
                     f"({len(standalone)}) -- judge each normally:")
        for g in standalone:
            im = (f'importance {g["gwa_importance"]:.2f}'
                  if g["gwa_importance"] is not None else "no rating")
            lines.append(f'  GWA {g["gwa_element_id"]}  "{g["gwa_name"]}"  '
                         f'({im})  [JUDGE: gwa {g["gwa_element_id"]}]')
            lines.append(f'      {g["gwa_description"]}')
        lines.append("")
    if soc_obj["unmapped_tasks"]:
        lines.append(f"UNMAPPED TASKS ({len(soc_obj['unmapped_tasks'])}) -- in "
                     f"the task denominator, judge on their own text:")
        for u in soc_obj["unmapped_tasks"]:
            lines.append(f'  task {u["task_id"]}  [JUDGE: task {u["task_id"]}]  '
                         f'(importance {u["im"]})  "{u["task_text"]}"')
            lines.append(f"      reason: {u['reason']}")
        lines.append("")
    else:
        lines.append("UNMAPPED TASKS: none (every eligible task resolves to a "
                     "GWA > IWA > DWA chain).")
        lines.append("")
    lines.append(r1.RUBRIC)
    lines.append(r1.ITEM_RULES_HINT)
    lines.append(HIER_RULES)
    lines.append(SCHEMA)
    user = [r1.build_program_block(profile), "\n".join(lines)]
    sys_msg = ("You are an expert reviewer of community-college career-technical "
               "programs against occupational requirements from the O*NET "
               "database. You evaluate only the evidence that is presented and "
               "you never fabricate occupational items or program objectives.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(user)}]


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
        raise ValueError("no JSON object found in response")
    return json.loads(txt[i:j + 1])


def validate(parsed, soc_obj, profile):
    errs = []
    exp = {("task", t) for t in soc_obj["eligible_task_ids"]} | \
          {("gwa", g) for g in soc_obj["eligible_gwa_ids"]}
    obj_ids = {o["objective_id"] for o in profile["objectives"]}
    contextual = {g["gwa_element_id"] for g in soc_obj["branches"]
                  if not g["in_gwa_denominator"]}

    if parsed.get("soc") != soc_obj["onetsoc_code"]:
        errs.append(f"returned soc {parsed.get('soc')!r} != "
                    f"{soc_obj['onetsoc_code']}")
    sc = parsed.get("score")
    if not isinstance(sc, (int, float)) or not (0 <= sc <= 10):
        errs.append(f"score {sc!r} not in 0..10")
    if not parsed.get("rationale") or len(str(parsed["rationale"]).strip()) < 20:
        errs.append("rationale missing/too short")

    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    seen = []
    for it in items:
        key = (it.get("item_type"), str(it.get("item_id")))
        seen.append(key)
        lab = it.get("label")
        if lab not in VALID_LABELS:
            errs.append(f"bad label {lab!r} for {key}")
        sup = [str(x) for x in (it.get("supporting_objective_ids") or [])]
        if any(o not in obj_ids for o in sup):
            errs.append(f"unknown objective id(s) {sup} for {key}")
        if lab in ("direct", "partial") and not sup:
            errs.append(f"label {lab} without objective ids for {key}")
        if lab in ("none", "uncertain") and sup:
            errs.append(f"label {lab} with objective ids for {key}")
        if lab in ("direct", "partial") and \
                not str(it.get("explanation") or "").strip():
            errs.append(f"empty explanation for positive match {key}")
        if key[0] == "gwa" and key[1] in contextual:
            errs.append(f"contextual GWA {key[1]} must not be judged")
    got = set(seen)
    if len(seen) != len(got):
        dup = sorted(k for k in got if seen.count(k) > 1)
        errs.append(f"duplicate item records: {dup[:5]}")
    if exp - got:
        errs.append(f"{len(exp - got)} eligible item(s) not judged, first: "
                    f"{sorted(exp - got)[0]}")
    if got - exp:
        errs.append(f"{len(got - exp)} fabricated/unknown item(s), first: "
                    f"{sorted(got - exp)[0]}")

    inc = parsed.get("inconsistencies")
    if not isinstance(inc, list):
        errs.append("'inconsistencies' array missing")
    else:
        all_tasks = {str(t) for t in soc_obj["eligible_task_ids"]}
        all_gwas = {g["gwa_element_id"] for g in soc_obj["branches"]}
        for e in inc:
            g = e.get("gwa_element_id")
            if g not in all_gwas:
                errs.append(f"inconsistency cites unknown GWA {g!r}")
            for t in (e.get("task_ids") or []):
                if str(t) not in all_tasks:
                    errs.append(f"inconsistency cites unknown task {t!r}")
            if len(str(e.get("explanation") or "").strip()) < 15:
                errs.append(f"inconsistency explanation too short for {g}")
    return errs


# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pilot", action="store_true",
                    help="evaluate only the two pilot SOCs")
    args = ap.parse_args()

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_002.json"), encoding="utf-8") as fh:
        r2cfg = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)
    with open(os.path.join(OUT, "onet_task_activity_hierarchy.json"),
              encoding="utf-8") as fh:
        hier = json.load(fh)

    desc = {}
    conn_note = None
    import sqlite3
    conn = sqlite3.connect(os.path.join(CACHE_DIR, "onet31.sqlite"))
    for code, d in conn.execute("select onetsoc_code, description from occupation_data"):
        desc[code] = d
    conn.close()

    soc_objs = {s["onetsoc_code"]: s for s in hier["socs"]}
    for s in soc_objs.values():
        s["description"] = desc[s["onetsoc_code"]]
        # task_id -> number of official hierarchy paths (cross-reference count)
        npaths, itext, iimp = {}, {}, {}
        for g in s["branches"]:
            iimp[("gwa", g["gwa_element_id"])] = g["gwa_importance"]
            itext[("gwa", g["gwa_element_id"])] = g["gwa_description"]
            for i in g["iwas"]:
                for d in i["dwas"]:
                    for t in d["tasks"]:
                        npaths[str(t["task_id"])] = t["n_hierarchy_paths"]
                        itext[("task", str(t["task_id"]))] = t["task_text"]
                        iimp[("task", str(t["task_id"]))] = t["task_importance"]
        for u in s["unmapped_tasks"]:
            itext[("task", str(u["task_id"]))] = u["task_text"]
            iimp[("task", str(u["task_id"]))] = u["im"]
        s["task_path_count"] = npaths
        s["item_text"] = itext
        s["item_importance"] = iimp

    order = [s["onetsoc_code"] for s in sorted(hier["socs"],
                                               key=lambda x: x["retrieval_rank"])]
    todo = PILOT if args.pilot else order
    if args.pilot:
        todo = [s for s in PILOT if s in soc_objs]
        print("PILOT MODE -- " + ", ".join(todo))

    r1 = load_round1()
    orc.init_credentials(ROOT)
    orc.RUN_LABEL = "run_002"
    budget = orc.Budget(LEDGER, cfg["budget"]["max_run_cost_usd"])
    model = cfg["models"]["judge"]
    llm = cfg["llm"]
    print(f"judge: {model}   prompt version: {r2cfg['prompt_version']}")
    print(f"budget: ${budget.spent:.4f} spent of ${budget.cap:.2f} total cap")

    # ---- dry run: size + cost estimate ----------------------------------
    msgs = {s: make_messages(profile, r1, soc_objs[s]) for s in todo}
    if args.dry_run:
        tot_in = 0
        est = 0.0
        for s, m in msgs.items():
            chars = sum(len(x["content"]) for x in m)
            tok = orc._estimate_tokens("\n".join(x["content"] for x in m))
            tot_in += tok
            est += tok / 1e6 * orc.price_for(model, "input")
            est += llm["max_tokens_independent"] / 1e6 * orc.price_for(model, "output")
            print(f"  {s}: {chars:,} chars ~ {tok:,} prompt tokens "
                  f"(hierarchy rows: {len(soc_objs[s]['branches'])} GWA branches)")
        print(f"  {len(todo)} calls, ~{tot_in:,} prompt tokens, "
              f"upper-bound est ${est:.4f} (output billed at actual tokens)")
        print(f"  spent so far (all runs): ${budget.spent:.4f} / ${budget.cap:.2f}")
        return 0

    # ---- existing results (resume) ---------------------------------------
    judg_path = os.path.join(OUT, "hierarchical_llm_judgments.csv")
    score_path = os.path.join(OUT, "hierarchical_llm_scores.csv")
    judgments, score_rows = [], []
    done = set()
    if os.path.exists(judg_path) and os.path.exists(score_path):
        for r in read_csv(judg_path):
            judgments.append(r)
        for r in read_csv(score_path):
            score_rows.append(r)
            done.add(r["onetsoc_code"])
    print(f"resume: {len(done)} SOCs already judged")

    failures = []
    for i, soc in enumerate(todo, start=1):
        if soc in done:
            print(f"  [{i}/{len(todo)}] {soc} already done -- skipping")
            continue
        obj = soc_objs[soc]
        m = msgs[soc]
        if budget.remaining <= 0:
            print("budget exhausted -- stopping")
            break
        res = orc.chat(model, m, budget, temperature=llm["temperature"],
                       max_tokens=llm["max_tokens_independent"],
                       response_format=llm.get("response_format"),
                       cache_dir=LLM_CACHE, timeout=900)
        content = res["content"]
        for attempt in range(MAX_RETRIES + 1):
            try:
                parsed = parse_json(content)
            except Exception as exc:
                errs = [f"JSON parse error: {exc}"]
                parsed = None
            else:
                errs = validate(parsed, obj, profile)
            if not errs:
                break
            if attempt == MAX_RETRIES:
                failures.append({"soc": soc, "errors": errs[:15]})
                print(f"  !! {soc} FAILED validation: {errs[0]}")
                parsed = None
                break
            print(f"  retrying {soc}: {errs[0]}")
            retry_msgs = m + [{"role": "assistant", "content": content},
                              {"role": "user", "content":
                               "Your JSON failed validation. Fix ONLY what is "
                               "needed and return the complete corrected JSON "
                               "in the same schema:\n- " + "\n- ".join(errs[:15])}]
            res = orc.chat(model, retry_msgs, budget,
                           temperature=llm["temperature"],
                           max_tokens=llm["max_tokens_independent"],
                           response_format=llm.get("response_format"),
                           cache_dir=LLM_CACHE, timeout=900)
            res["cache_hit"] = False
            content = res["content"]
        if parsed is None:
            continue

        usage = res.get("usage") or {}
        for it in parsed["items"]:
            src_t = next((t for t in obj["eligible_task_ids"]
                          if str(t) == str(it["item_id"])), None)
            is_task = it["item_type"] == "task"
            judgments.append({
                "run_id": "run_002", "program_key": profile["program_key"],
                "onetsoc_code": soc, "soc6": soc[:7],
                "retrieval_rank": obj["retrieval_rank"],
                "item_type": it["item_type"], "item_id": str(it["item_id"]),
                "label": it["label"], "credit": CREDIT[it["label"]],
                "supporting_objective_ids": "|".join(
                    it.get("supporting_objective_ids") or []),
                "explanation": it.get("explanation", ""),
                "item_text": obj["item_text"].get(
                    (it["item_type"], str(it["item_id"])), ""),
                "item_importance": obj["item_importance"].get(
                    (it["item_type"], str(it["item_id"])), ""),
                "in_denominator": "Y",
                "model": model, "prompt_version": r2cfg["prompt_version"],
                "response_id": res.get("response_id", ""),
                "task_hierarchy_path_count":
                    obj["task_path_count"].get(str(it["item_id"]), "")
                    if is_task else "",
            })
        score_rows.append({
            "run_id": "run_002", "program_key": profile["program_key"],
            "onetsoc_code": soc, "soc6": soc[:7],
            "retrieval_rank": obj["retrieval_rank"],
            "occupation_title": obj["occupation_title"],
            "llm_score": parsed["score"],
            "llm_rationale": parsed["rationale"],
            "n_inconsistencies": len(parsed["inconsistencies"]),
            "inconsistencies": json.dumps(parsed["inconsistencies"],
                                          ensure_ascii=False),
            "n_items_judged": len(parsed["items"]),
            "n_expected_items": len(obj["eligible_task_ids"])
                                + len(obj["eligible_gwa_ids"]),
            "prompt_version": r2cfg["prompt_version"],
            "model": model, "temperature": llm["temperature"],
            "max_tokens": llm["max_tokens_independent"],
            "response_id": res.get("response_id", ""),
            "prompt_tokens": usage.get("prompt_tokens", ""),
            "completion_tokens": usage.get("completion_tokens", ""),
            "reasoning_tokens": (usage.get("completion_tokens_details")
                                 or {}).get("reasoning_tokens", ""),
            "cost_usd": res.get("cost_usd", ""),
            "latency_s": res.get("latency_s", ""),
            "finish_reason": res.get("finish_reason", ""),
            "cache_hit": res.get("cache_hit", False),
        })
        print(f"  [{i}/{len(todo)}] {soc} score={parsed['score']} "
              f"items={len(parsed['items'])}/"
              f"{len(obj['eligible_task_ids']) + len(obj['eligible_gwa_ids'])} "
              f"inc={len(parsed['inconsistencies'])} "
              f"tok={usage.get('prompt_tokens')}/{usage.get('completion_tokens')} "
              f"cost=${float(res.get('cost_usd') or 0):.5f} "
              f"left=${budget.remaining:.4f}")

        # checkpoint after every SOC
        with open(judg_path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(judgments[0].keys()))
            w.writeheader(); w.writerows(judgments)
        with open(score_path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(score_rows[0].keys()))
            w.writeheader(); w.writerows(score_rows)

    if failures:
        p = os.path.join(OUT, "hierarchical_validation_failures.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2)
        print(f"WROTE {p}")

    print(f"\njudged SOCs: {len(score_rows)}/10   judgment rows: {len(judgments)}")
    print(f"budget: ${budget.spent:.4f} / ${budget.cap:.2f} "
          f"(round-002 rows tagged run=run_002 in the ledger)")
    return 4 if failures else 0


if __name__ == "__main__":
    # Budget.record() tags every new ledger row with the active run label
    orc.RUN_LABEL = "run_002"
    raise SystemExit(main())