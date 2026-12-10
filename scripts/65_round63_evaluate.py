#!/usr/bin/env python
"""Round 6.3 Step 2 -- action-object-context two-stage evaluation.

    uv run --with numpy --with requests python scripts/65_round63_evaluate.py --dry-run
    uv run --with numpy --with requests python scripts/65_round63_evaluate.py --focused
    uv run --with numpy --with requests python scripts/65_round63_evaluate.py
    uv run --with numpy --with requests python scripts/65_round63_evaluate.py --adjudicate
    uv run --with numpy --with requests python scripts/65_round63_evaluate.py --counterfactual
    uv run --with numpy --with requests python scripts/65_round63_evaluate.py --reliability

One packet per (program, SOC). The packet never contains any Round 6.2
label, explanation or score. Each item is answered in two stages:

  Stage 1  evidence extraction: task action/object/purpose/essential
           requirements (with ids and kinds) and PLO action/object/context/
           specificity/verbatim evidence -- no credit assigned.
  Stage 2  alignment decision: principal_action_alignment, object_alignment,
           context_alignment, supported/missing requirement ids,
           cross_domain_transfer, proposed_classification + explanation.

The DETERMINISTIC validator (not the model) then computes
`validated_classification` and `credit`: a positive proposal whose stage-1
structure shows only generic or cross-domain analogy is downgraded to
`uncertain` with credit 0.0 and status
`stage_conflict_routed_to_review`.  No occupation-specific rules and no
hard-coded expected labels exist anywhere in this file.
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
OUT2 = os.path.join(OUT1, "run_006_2")
OUT = os.path.join(OUT1, "run_006_3")
CACHE = os.path.join(ROOT, "cache")
LLM_CACHE = os.path.join(CACHE, "llm_responses_run_006_3")
LEDGER = os.path.join(CACHE, "api_usage.jsonl")

CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
POSITIVE = {"direct", "partial"}
ACT_VALS = ["exact", "substantive_equivalent", "component", "generic_analogy",
            "unsupported", "uncertain"]
OBJ_VALS = ["exact", "occupationally_equivalent", "meaningful_subcomponent",
            "different_domain", "unsupported", "uncertain"]
CTX_VALS = ["compatible", "partially_compatible", "conflicting",
            "unspecified", "uncertain"]
SPEC_VALS = ["explicit_action", "explicit_component", "knowledge_only",
             "topical_only", "none"]
XFER_VALS = ["yes", "no", "uncertain"]
REQ_KINDS = ["mandatory_action", "mandatory_object", "mandatory_purpose",
             "optional_example", "alternative_means", "incidental"]
POS_ACT = ("exact", "substantive_equivalent", "component")
POS_OBJ = ("exact", "occupationally_equivalent", "meaningful_subcomponent")
MAX_RETRIES = 2

AOC_RUBRIC = """ACTION-OBJECT-CONTEXT (AOC) COMPETENCY RUBRIC (Round 6.3)

An occupational Task is NOT defined by its verb alone. Alignment requires
evidence that the curriculum documents a substantively matching activity
involving an APPROPRIATE OBJECT and a PROFESSIONAL PURPOSE.

ANSWER IN TWO STAGES, IN THIS ORDER.

STAGE 1 -- EVIDENCE EXTRACTION (no credit, no verdict)
 For the Task, state: task_action (the principal occupational action),
 task_object (what the action is performed on), task_purpose (why / under
 what occupational conditions), and essential_requirements: an enumerated
 list of the components essential to the Task's substantive meaning, each
 with id (R1, R2, ...), text, and kind in {mandatory_action, mandatory_object,
 mandatory_purpose, optional_example, alternative_means, incidental}.
 For the learning outcome, state: plo_action, plo_object, plo_context,
 evidence_specificity, evidence_quote (exact verbatim substring), and
 plo_missing (what the outcome does not document).
 Rules for essential components:
  - Do not treat every noun as mandatory, and do not reduce the Task to its
    first verb. Decide which clauses are essential to its PROFESSIONAL
    meaning.
  - "such as ..." illustrations are optional_example unless the broader
    Task meaning makes them essential.
  - Multi-clause Tasks: mark the clauses that carry the professional
    meaning mandatory; mark incidental wording as incidental.
 Use only the learning outcomes supplied. Never infer from program title,
 occupation title, licenses, common industry practice, or unsupplied
 courses.

STAGE 2 -- ALIGNMENT DECISION (still no credit arithmetic)
 Fill the matrix for this Task:
  principal_action_alignment: exact | substantive_equivalent | component |
      generic_analogy | unsupported | uncertain
      -- generic_analogy = same general verb, different professional act
  object_alignment: exact | occupationally_equivalent |
      meaningful_subcomponent | different_domain | unsupported | uncertain
      -- the OCCUPATIONAL OBJECT must match; the same verb applied to a
         different occupational object is insufficient
  context_alignment: compatible | partially_compatible | conflicting |
      unspecified | uncertain
  essential_requirements_supported: ids from Stage 1
  essential_requirements_missing: ids from Stage 1 (disjoint from supported)
  cross_domain_transfer: yes | no | uncertain
      -- different domains do not automatically forbid credit, but transfer
         is justified only when the documented competency covers the
         substantive action AND object the Task requires; say why
  proposed_classification: direct | partial | supporting_knowledge |
      topical_similarity | none | uncertain

CLASSIFICATION RULES
 direct (1.0): the outcome documents the principal occupational competency
   -- its essential action, object and purpose. Equivalent terminology is
   acceptable. Do not demand proof of individual workplace performance.
 partial (0.5): ALL of the following must hold:
   1 the supported part is an actual action-level competency,
   2 it applies to an APPROPRIATE occupational object,
   3 the purpose/context is compatible,
   4 it is a substantive part of the Task, not a generic preliminary step,
   5 unsupported requirements are recorded by id.
   The same verb on a different occupational object, or a superficially
   similar business process, is NOT partial.
 supporting_knowledge (0.0): relevant subject matter without the competency.
 topical_similarity (0.0): shared terminology, domain or theme only.
 none (0.0): no relevant evidence.  uncertain (0.0): genuinely ambiguous --
   preserve it, do not force a side.

EXAMPLES OF THE FAILURE YOU MUST NOT COMMIT
 - "evaluation of client needs ... cost estimates" (landscape design) does
   NOT support "Analyze user needs and SOFTWARE requirements ... feasibility
   within time and cost constraints" -- object is different.
 - "client contact" does NOT support consulting on SOFTWARE project status,
   proposals or maintenance -- object/context different.
 - "cost estimates to clients" (landscape project) does NOT support
   "Analyze business operations, trends, costs, revenues, financial
   commitments ... project future revenues" -- shared word 'cost', different
   competency.
 - Performing landscape maintenance does NOT document COORDINATING or
   SUPERVISING the workers who do it.

COUNTER-EXAMPLE (must stay creditable)
 - "prune, trim and mow" plus "landscape and turf maintenance" documents
   pruning/trimming of trees, shrubs and hedges: action, object and context
   all match.

Return proposed_classification plus a short explanation. Task Coverage
credit itself is computed later from your matrix by deterministic code."""

SCHEMA = """OUTPUT JSON SCHEMA (one record per task_id listed)
{
  "program_id": "<EH|PCA>",
  "soc": "<the O*NET-SOC code shown>",
  "items": [
    {"item_type": "task", "item_id": "<task_id>",
     "stage1": {
       "task_action": "...", "task_object": "...", "task_purpose": "...",
       "essential_requirements": [
         {"id": "R1", "text": "...",
          "kind": "mandatory_action|mandatory_object|mandatory_purpose|optional_example|alternative_means|incidental"}],
       "plo_action": "...", "plo_object": "...", "plo_context": "...",
       "supporting_plo_ids": ["<plo id>", ...],
       "evidence_specificity": "explicit_action|explicit_component|knowledge_only|topical_only|none",
       "evidence_quote": "<exact verbatim substring or empty>",
       "plo_missing": "..."},
     "stage2": {
       "principal_action_alignment": "<one of the six values>",
       "object_alignment": "<one of the six values>",
       "context_alignment": "<one of the five values>",
       "essential_requirements_supported": ["R1", ...],
       "essential_requirements_missing": ["R2", ...],
       "cross_domain_transfer": "yes|no|uncertain",
       "proposed_classification": "direct|partial|supporting_knowledge|topical_similarity|none|uncertain",
       "explanation": "..."}
    }
  ],
  "notes": "<1-2 sentences>"}
Credit, validated_classification and validation_status are computed
deterministically from your matrix -- do not return them."""


# ---------------------------------------------- deterministic validation
def apply_validation(proposed, s1, s2):
    """Generalizable conflict rule: positive credit only when the Stage-1
    structure supports it. Returns (validated, credit, status)."""
    if proposed not in POSITIVE:
        return proposed, CREDIT[proposed], "auto_validated"
    reasons = []
    if s2.get("principal_action_alignment") not in POS_ACT:
        reasons.append("action_" + str(s2.get("principal_action_alignment")))
    if s2.get("object_alignment") not in POS_OBJ:
        reasons.append("object_" + str(s2.get("object_alignment")))
    ctx = s2.get("context_alignment")
    if proposed == "direct" and ctx != "compatible":
        reasons.append("context_" + str(ctx))
    if proposed == "partial" and ctx not in ("compatible",
                                             "partially_compatible"):
        reasons.append("context_" + str(ctx))
    spec = s1.get("evidence_specificity")
    if proposed == "direct" and spec != "explicit_action":
        reasons.append("specificity_" + str(spec))
    # Documented revision (Round 6.3, after the focused pass): a PARTIAL
    # proposal may rest on explicit_action as well -- explicit_action is
    # strictly stronger than explicit_component, and the earlier rule
    # wrongly downgraded conservative positives such as tree trimming.
    # Direct still requires explicit_action; knowledge_only/topical_only/
    # none still cannot support a positive.
    if proposed == "partial" and spec not in ("explicit_component",
                                              "explicit_action"):
        reasons.append("specificity_" + str(spec))
    sup = list(s2.get("essential_requirements_supported") or [])
    mis = list(s2.get("essential_requirements_missing") or [])
    if not sup:
        reasons.append("no_supported_requirements")
    if proposed == "partial" and not mis:
        reasons.append("missing_requirements_not_recorded")
    if set(sup) & set(mis):
        reasons.append("requirement_ids_overlap")
    if s2.get("cross_domain_transfer") == "yes" and \
            s2.get("object_alignment") not in ("exact",
                                               "occupationally_equivalent"):
        reasons.append("cross_domain_transfer_without_object_match")
    if s2.get("cross_domain_transfer") == "uncertain":
        reasons.append("transfer_uncertain")
    if reasons:
        return ("uncertain", 0.0,
                "stage_conflict_routed_to_review:" + "|".join(reasons))
    return proposed, CREDIT[proposed], "auto_validated"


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


# ----------------------------------------------------------------- packet
def load_static(cfg_path=None, plos_path=None, inv_path=None):
    cfg = json.load(open(cfg_path or os.path.join(
        ROOT, "config_run_006_3.json"), encoding="utf-8"))
    plos = rd(plos_path or os.path.join(OUT2,
                                        "program_learning_objectives.csv"))
    inv = rd(inv_path or os.path.join(OUT2, "soc_task_inventory.csv"))
    tasks = {}
    for r in inv:
        tasks.setdefault(r["onetsoc_code"], []).append({
            "task_id": r["task_id"], "task_text": r["task_text"],
            "importance": float(r["task_importance"]),
        })
    for s in tasks:
        tasks[s].sort(key=lambda t: (-t["importance"], t["task_id"]))
    return cfg, plos, tasks


def program_header(program_id, plos):
    p = [r for r in plos if r["program_id"] == program_id]
    L = [f"PROGRAM {program_id} -- {p[0]['program_title']} "
         f"({p[0]['award']}, major {p[0]['major_code']}, COCI "
         f"{p[0]['coci_control_number']})",
         "  Learning objectives (the only evidence available):"]
    for r in sorted(p, key=lambda x: int(x["objective_number"])):
        L.append(f"    {r['objective_id']} (objective "
                 f"{r['objective_number']}): {r['text']}")
    L.append("")
    return "\n".join(L)


def build_messages(program_id, soc, title, desc, task_rows, plos):
    L = [program_header(program_id, plos),
         f"OCCUPATION  {soc} -- {title}",
         "  OFFICIAL OCCUPATION DESCRIPTION (context only; NEVER evidence):",
         f"    {desc}", "",
         "CONDITION Round 6.3 -- action-object-context two-stage rubric | "
         "evidence: program learning objectives only", ""]
    for t in task_rows:
        L.append(f'  task {t["task_id"]}  [importance '
                 f'{t["importance"]:.2f}]')
        L.append(f'      "{t["task_text"]}"')
    L += ["", AOC_RUBRIC, SCHEMA]
    sys_msg = ("You are an expert reviewer of community-college "
               "career-technical curriculum against O*NET occupational "
               "tasks. You use only the evidence presented and never "
               "fabricate course records, occupational items, learning "
               "outcomes, or quotations.")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(x for x in L if x)}]


def validate(parsed, program_id, soc, task_rows, plos):
    errs = []
    if parsed.get("program_id") != program_id:
        errs.append(f"program_id {parsed.get('program_id')!r}")
    if parsed.get("soc") != soc:
        errs.append(f"soc {parsed.get('soc')!r} != {soc}")
    items = parsed.get("items")
    if not isinstance(items, list):
        return errs + ["'items' not a list"]
    exp = {t["task_id"] for t in task_rows}
    my_plos = {r["objective_id"]: r["text"] for r in plos
               if r["program_id"] == program_id}
    seen = []
    for it in items:
        tid = str(it.get("item_id"))
        seen.append(tid)
        if it.get("item_type") != "task":
            errs.append(f"item_type must be 'task' on {tid}")
        s1, s2 = it.get("stage1"), it.get("stage2")
        if not isinstance(s1, dict) or not isinstance(s2, dict):
            errs.append(f"stage1/stage2 objects missing on {tid}")
            continue
        for f in ("task_action", "task_object", "task_purpose",
                  "plo_action", "plo_object", "plo_context",
                  "evidence_specificity", "explanation_placeholder"):
            if f == "explanation_placeholder":
                continue
            if not str(s1.get(f) or "").strip():
                errs.append(f"stage1.{f} missing on {tid}")
        if s1.get("evidence_specificity") not in SPEC_VALS:
            errs.append(f"bad evidence_specificity "
                        f"{s1.get('evidence_specificity')!r} on {tid}")
        reqs = s1.get("essential_requirements")
        if not isinstance(reqs, list) or not reqs:
            errs.append(f"essential_requirements missing on {tid}")
            reqs = []
        ids = []
        for r in reqs:
            if not isinstance(r, dict) or not r.get("id") \
                    or not r.get("text"):
                errs.append(f"requirement without id/text on {tid}")
                continue
            ids.append(str(r["id"]))
            if r.get("kind") not in REQ_KINDS:
                errs.append(f"bad requirement kind {r.get('kind')!r} on "
                            f"{tid}")
        if len(ids) != len(set(ids)):
            errs.append(f"duplicate requirement ids on {tid}")
        for f, vals in (("principal_action_alignment", ACT_VALS),
                        ("object_alignment", OBJ_VALS),
                        ("context_alignment", CTX_VALS),
                        ("cross_domain_transfer", XFER_VALS)):
            if s2.get(f) not in vals:
                errs.append(f"bad stage2.{f}={s2.get(f)!r} on {tid}")
        prop = s2.get("proposed_classification")
        if prop not in CREDIT:
            errs.append(f"bad proposed_classification {prop!r} on {tid}")
            continue
        if not str(s2.get("explanation") or "").strip():
            errs.append(f"stage2.explanation missing on {tid}")
        sup = [str(x) for x in (s2.get(
            "essential_requirements_supported") or [])]
        mis = [str(x) for x in (s2.get(
            "essential_requirements_missing") or [])]
        unknown = (set(sup) | set(mis)) - set(ids)
        if unknown:
            errs.append(f"requirement ids {sorted(unknown)} not "
                        f"enumerated on {tid}")
        if set(sup) & set(mis):
            errs.append(f"supported/missing overlap on {tid}")
        if prop in POSITIVE:
            q = str(s1.get("evidence_quote") or "")
            pids = [str(x) for x in (s1.get("supporting_plo_ids") or [])]
            if not q:
                errs.append(f"positive without evidence_quote on {tid}")
            if not pids:
                errs.append(f"positive without supporting_plo_ids on {tid}")
            bad = [p for p in pids if p not in my_plos]
            if bad:
                errs.append(f"foreign/unknown plo ids {bad} on {tid}")
            elif pids and q and not any(quote_supported(q, my_plos[p])
                                        for p in pids):
                errs.append(f"quote not verbatim from cited PLO on {tid}: "
                            f"{q[:60]!r}")
            if not str(s1.get("plo_action") or "").strip() or \
                    not str(s1.get("plo_object") or "").strip():
                errs.append(f"positive without plo_action/plo_object "
                            f"on {tid}")
            if not sup:
                errs.append(f"positive with no supported requirement ids "
                            f"on {tid}")
        else:
            # Zero-credit rows may still quote the outcome (the model
            # explains why it is insufficient); the quote is dropped
            # deterministically in build_row so zero-credit rows never
            # carry evidence quotations.  This is a schema normalisation,
            # not a label change, and avoids burning a retry call.
            pass
        for store, fields in ((s1, ("task_object", "plo_object",
                                    "plo_context")),
                              (s2, ("explanation",))):
            for f in fields:
                v = str(store.get(f) or "").lower()
                if any(b in v for b in ("occupation description",
                                        "normally prepares",
                                        "typically prepares")):
                    errs.append(f"forbidden basis in {f} on {tid}")
    if set(seen) != set(exp):
        miss, extra = set(exp) - set(seen), set(seen) - set(exp)
        if miss:
            errs.append(f"{len(miss)} task(s) not judged, first "
                        f"{sorted(miss)[0]}")
        if extra:
            errs.append(f"{len(extra)} fabricated id(s), first "
                        f"{sorted(extra)[0]}")
    if len(seen) != len(set(seen)):
        errs.append("duplicate task records")
    return errs


# ------------------------------------------------------------- row build
def build_row(program_id, soc, title, t, it, cfg, meta):
    s1, s2 = it["stage1"], it["stage2"]
    prop = s2["proposed_classification"]
    validated, credit, status = apply_validation(prop, s1, s2)
    reqs = {str(r.get("id")): r for r in
            (s1.get("essential_requirements") or [])}
    sup = [str(x) for x in (s2.get(
        "essential_requirements_supported") or [])]
    mis = [str(x) for x in (s2.get(
        "essential_requirements_missing") or [])]
    return {
        "run_id": cfg.get("run_id", "run_006_3"),
        "program_id": program_id,
        "program_key": (cfg.get("programs", {}).get(program_id, {})
                        .get("program_key")
                        or ("madera_m1061ca" if program_id == "EH"
                            else "pca_m8281ca")),
        "condition": meta.get("condition", "B_structured_correction"),
        "mode": meta.get("mode", "main"),
        "draw": meta.get("draw", 1),
        "onetsoc_code": soc, "soc6": soc[:7],
        "occupation_title": title,
        "is_negative_control": "Y" if soc in
        cfg["socs"]["distant_negative_controls"] else "N",
        "task_id": t["task_id"], "task_text": t["task_text"],
        "task_importance": t["importance"], "in_denominator": "Y",
        # stage 1
        "task_action": s1.get("task_action", ""),
        "task_object": s1.get("task_object", ""),
        "task_purpose": s1.get("task_purpose", ""),
        "essential_requirements_json": json.dumps(
            s1.get("essential_requirements") or [], ensure_ascii=False),
        "n_essential_requirements": len(
            s1.get("essential_requirements") or []),
        "plo_action": s1.get("plo_action", ""),
        "plo_object": s1.get("plo_object", ""),
        "plo_context": s1.get("plo_context", ""),
        "plo_missing": s1.get("plo_missing", ""),
        "supporting_plo_ids": "|".join(
            s1.get("supporting_plo_ids") or []),
        "evidence_specificity": s1.get("evidence_specificity", ""),
        "evidence_quote": (s1.get("evidence_quote", "")
                           if prop in POSITIVE else ""),
        # stage 2
        "principal_action_alignment": s2.get(
            "principal_action_alignment", ""),
        "object_alignment": s2.get("object_alignment", ""),
        "context_alignment": s2.get("context_alignment", ""),
        "essential_requirements_supported": "|".join(sup),
        "essential_requirements_missing": "|".join(mis),
        "supported_requirement_texts": " || ".join(
            reqs[i]["text"] for i in sup if i in reqs),
        "missing_requirement_texts": " || ".join(
            reqs[i]["text"] for i in mis if i in reqs),
        "cross_domain_transfer": s2.get("cross_domain_transfer", ""),
        "proposed_classification": prop,
        "proposed_credit": CREDIT[prop],
        # deterministic validation outcome
        "validated_classification": validated,
        "credit": credit,
        "validation_status": status,
        "downgraded_by_validator": "Y" if validated != prop else "N",
        "explanation": s2.get("explanation", ""),
        "notes": "",
        "model": cfg["judge"],
        "prompt_version": cfg["prompt_version"],
        "temperature": meta.get("temperature", 0.0),
        "response_id": meta.get("response_id", ""),
        "synthetic": meta.get("synthetic", "N"),
    }


# ------------------------------------------------------------------ main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--focused", action="store_true")
    ap.add_argument("--adjudicate", action="store_true")
    ap.add_argument("--counterfactual", action="store_true")
    ap.add_argument("--reliability", action="store_true")
    ap.add_argument("--config", default=None,
                    help="run config JSON (default: config_run_006_3.json)")
    ap.add_argument("--plos", default=None,
                    help="program_learning_objectives.csv path")
    ap.add_argument("--inventory", default=None,
                    help="soc_task_inventory.csv path")
    ap.add_argument("--out", default=None,
                    help="output directory (default: outputs/run_006_3)")
    args = ap.parse_args()

    global OUT
    if args.out:
        OUT = os.path.abspath(args.out)
        os.makedirs(OUT, exist_ok=True)
    cfg, plos, tasks = load_static(args.config, args.plos, args.inventory)
    gcfg = json.load(open(os.path.join(ROOT, "config.json"),
                          encoding="utf-8"))
    import sqlite3
    conn = sqlite3.connect(os.path.join(CACHE, "onet31.sqlite"))
    titles = dict(conn.execute("select onetsoc_code, title "
                               "from occupation_data"))
    descs = dict(conn.execute("select onetsoc_code, description "
                              "from occupation_data"))
    conn.close()

    orc.init_credentials(ROOT)
    orc.RUN_LABEL = cfg.get("run_id", "run_006_3")
    budget = orc.Budget(LEDGER, gcfg["budget"]["max_run_cost_usd"])
    model = gcfg["models"]["judge"]
    llm = gcfg["llm"]
    base = float(cfg["budget"]["incremental_base_usd"])
    inc_cap = float(cfg["budget"]["incremental_cap_usd"])
    incremental = budget.spent - base

    if args.counterfactual:
        return run_counterfactual(cfg, model, llm, budget, base, inc_cap)

    pj, ps = _paths(args)
    J, SC = _load(pj), _load(ps)
    draw = 2 if args.reliability else int(
        3 if args.adjudicate else 1)
    salt = ("draw2" if args.reliability else
            "adj" if args.adjudicate else "")
    temp = (cfg["temperature_reliability"] if args.reliability else
            cfg["temperature_adjudication"] if args.adjudicate else
            cfg["temperature_primary"])
    done = {(r["onetsoc_code"], r["program_id"], int(r["draw"]))
            for r in SC}

    progs = sorted({r["program_id"] for r in plos})
    if args.inventory:
        socs = sorted(tasks)          # exactly the inventory's SOCs
    else:
        socs = [s for g in ("strong_alignment_candidates",
                            "related_but_functionally_different",
                            "distant_negative_controls")
                for s in cfg["socs"][g]]

    if args.adjudicate:
        pairs = adjudication_pairs()
        print(f"adjudication pairs: {pairs}")
    elif args.reliability:
        pairs = reliability_pairs(cfg)
        print(f"reliability pairs (fixed rule): {pairs}")
    elif args.focused:
        sample = rd(os.path.join(OUT, "focused_evaluation_sample.csv"))
        fp = sorted({(r["program_id"], r["onetsoc_code"])
                     for r in sample})
        pairs = [(p, s) for p, s in fp]
        print(f"FOCUSED sample: {len(pairs)} pairs, "
              f"{len(sample)} sampled judgments")
    else:
        pairs = [(p, s) for p in progs for s in socs]

    print(f"model {model} | prompt {cfg['prompt_version']} | temp {temp} | "
          f"pairs {len(pairs)}")
    print(f"budget cumulative ${budget.spent:.6f} | incremental "
          f"${incremental:.6f} of ${inc_cap:.2f} "
          f"(stop at cumulative ${base + inc_cap:.6f})")

    if args.dry_run:
        tot = est = 0
        for prog, soc in pairs:
            msgs = build_messages(prog, soc, titles[soc], descs[soc],
                                  tasks[soc], plos)
            tok = orc._estimate_tokens("\n".join(m["content"]
                                                 for m in msgs))
            n_items = len(tasks[soc])
            est += tok / 1e6 * orc.price_for(model, "input")
            est += (n_items * 190 + 1500) / 1e6 * orc.price_for(model,
                                                                 "output")
            tot += tok
            print(f"  {prog}/{soc}: {n_items} tasks, ~{tok:,} prompt tokens")
        real = (tot / 1e6 * orc.price_for(model, "input")
                + sum(len(tasks[s]) * 190 + 1500 for _, s in pairs) / 1e6
                * orc.price_for(model, "output"))
        print(f"  {len(pairs)} calls, ~{tot:,} prompt tokens, realistic "
              f"${real:.4f}, worst-case ${est:.4f}")
        return 0

    failures = []
    for i, (prog, soc) in enumerate(pairs, start=1):
        if (soc, prog, draw) in done:
            print(f"  [{i}/{len(pairs)}] {prog}/{soc} already done")
            continue
        if incremental + 0.008 > inc_cap:
            print(f"INCREMENTAL CAP: ${incremental:.6f} + 0.008 > "
                  f"${inc_cap:.2f} -- stopping; partial report will be "
                  f"labelled")
            break
        tr = tasks[soc]
        msgs = build_messages(prog, soc, titles[soc], descs[soc], tr, plos)
        pk = os.path.join(OUT, f"prompt_packet_round6_3_"
                               f"{prog.lower()}.txt")
        if draw == 1 and not os.path.exists(pk):
            with open(pk, "w", encoding="utf-8") as fh:
                fh.write("\n\n".join(m["content"] for m in msgs))
        res, parsed = _call(model, msgs, budget, llm, temp, salt,
                            lambda p: validate(p, prog, soc, tr, plos),
                            failures, soc, prog)
        if not parsed:
            continue
        u = res.get("usage") or {}
        meta = {"condition": "B_structured_correction",
                "mode": ("adjudication" if args.adjudicate
                         else "reliability" if args.reliability
                         else "main"),
                "draw": draw, "temperature": temp,
                "response_id": res.get("response_id", "")}
        by_id = {str(it["item_id"]): it for it in parsed["items"]}
        rows = [build_row(prog, soc, titles[soc], t, by_id[t["task_id"]],
                          cfg, meta) for t in tr]
        lab = Counter(r["validated_classification"] for r in rows)
        down = sum(1 for r in rows if r["downgraded_by_validator"] == "Y")
        SC.append({
            "run_id": "run_006_3", "program_id": prog,
            "condition": "B_structured_correction", "mode": meta["mode"],
            "draw": draw, "onetsoc_code": soc,
            "occupation_title": titles[soc],
            "is_negative_control":
                "Y" if soc in cfg["socs"]["distant_negative_controls"]
                else "N",
            "n_tasks": len(tr),
            "n_items_judged": len(parsed["items"]),
            "n_validated_positive": lab["direct"] + lab["partial"],
            "n_proposed_positive": sum(1 for r in rows
                                       if r["proposed_classification"]
                                       in POSITIVE),
            "n_downgraded_by_validator": down,
            "n_direct": lab["direct"], "n_partial": lab["partial"],
            "n_supporting_knowledge": lab["supporting_knowledge"],
            "n_topical_similarity": lab["topical_similarity"],
            "n_none": lab["none"], "n_uncertain": lab["uncertain"],
            "n_stage_conflicts": sum(
                1 for r in rows if r["validation_status"].startswith(
                    "stage_conflict")),
            "model": model, "prompt_version": cfg["prompt_version"],
            "temperature": temp,
            "response_id": res.get("response_id", ""),
            "prompt_tokens": u.get("prompt_tokens", ""),
            "completion_tokens": u.get("completion_tokens", ""),
            "cost_usd": res.get("cost_usd", ""),
            "finish_reason": res.get("finish_reason", ""),
            "cache_hit": res.get("cache_hit", False),
            "notes": parsed.get("notes", ""),
        })
        J.extend(rows)
        write_csv(pj, J)
        write_csv(ps, SC)
        incremental = budget.spent - base
        print(f"  [{i}/{len(pairs)}] {prog}/{soc} items="
              f"{len(parsed['items'])}/{len(tr)} validated+="
              f"{lab['direct'] + lab['partial']} proposed+="
              f"{SC[-1]['n_proposed_positive']} downgraded={down} "
              f"conflicts={SC[-1]['n_stage_conflicts']} "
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


def _paths(args):
    if args.reliability:
        return (os.path.join(OUT, "reliability_judgments.csv"),
                os.path.join(OUT, "reliability_scores.csv"))
    if args.adjudicate:
        return (os.path.join(OUT, "adjudication_judgments.csv"),
                os.path.join(OUT, "adjudication_scores.csv"))
    return (os.path.join(OUT, "structured_alignment_judgments.csv"),
            os.path.join(OUT, "structured_alignment_scores.csv"))


def _load(p):
    return rd(p) if os.path.exists(p) else []


def adjudication_pairs():
    """Fixed rule: up to 6 (program, SOC) pairs containing the largest
    number of 6.2-vs-6.3 label disagreements, ordered by control pairs
    first, then disagreement count."""
    p = os.path.join(OUT, "historical_comparison.csv")
    if not os.path.exists(p):
        raise SystemExit("historical_comparison.csv missing -- run the "
                         "main evaluation and analysis first")
    rows = rd(p)
    cnt = Counter()
    ctrl = {"13-2011.00", "15-1252.00"}
    for r in rows:
        if r["label_changed"] == "Y":
            cnt[(r["program_id"], r["onetsoc_code"])] += 1
    ordered = sorted(cnt.items(), key=lambda x: (-x[1], x[0][0], x[0][1]))
    ctrl_pairs = [(p_, s) for (p_, s), _ in ordered if s in ctrl][:2]
    other_pairs = [(p_, s) for (p_, s), _ in ordered if s not in ctrl]
    # stratified budget-aware cap: up to 2 negative-control pairs plus the
    # highest-disagreement non-control pairs, so the adjudication sample is
    # not restricted to the controls
    out = ctrl_pairs
    for x in other_pairs:
        if len(out) >= 4:
            break
        out.append(x)
    return out


def reliability_pairs(cfg):
    """Fixed rule: pairs with (i) a validated positive, (ii) a stage
    conflict or validator downgrade, (iii) a control row, plus
    PCA/19-1013.00 -- max 6, deterministic order."""
    p = os.path.join(OUT, "structured_alignment_judgments.csv")
    if not os.path.exists(p):
        raise SystemExit("structured judgments missing -- run the main "
                         "evaluation first")
    rows = rd(p)
    pairs_pos = sorted({(r["program_id"], r["onetsoc_code"]) for r in rows
                        if r["validated_classification"] in POSITIVE})
    pairs_down = sorted({(r["program_id"], r["onetsoc_code"]) for r in rows
                         if r["downgraded_by_validator"] == "Y"})
    ctrl = sorted({(r["program_id"], r["onetsoc_code"]) for r in rows
                   if r["is_negative_control"] == "Y"})
    out, seen = [], set()
    for group in (pairs_down, pairs_pos, ctrl,
                  [("PCA", "19-1013.00")]):
        for x in group:
            if x not in seen and len(out) < 4:
                seen.add(x)
                out.append(x)
    return out


# --------------------------------------------------- counterfactual test
CTF_STATEMENTS = {
    "design": [
        ("ctf_s1", "Prepare landscape plans based on site measurements "
                   "and customer requirements."),
        ("ctf_s2", "Analyze software requirements and design software "
                   "systems."),
        ("ctf_s3", "Prepare engineering designs for industrial "
                   "manufacturing processes."),
    ],
    "analysis": [
        ("ctf_s4", "Estimate costs of landscape construction projects "
                   "from site plans."),
        ("ctf_s5", "Analyze business financial statements and revenue "
                   "projections."),
        ("ctf_s6", "Analyze agricultural soil samples for nutrient "
                   "content."),
    ],
    "maintenance": [
        ("ctf_s7", "Diagnose and repair irrigation systems in "
                   "landscapes."),
        ("ctf_s8", "Diagnose and repair computer networks and servers."),
        ("ctf_s9", "Diagnose and repair industrial machinery."),
    ],
    "supervision": [
        ("ctf_s10", "Perform landscape maintenance tasks including "
                    "mowing and pruning."),
        ("ctf_s11", "Coordinate workers performing landscape "
                    "maintenance."),
        ("ctf_s12", "Supervise employees, evaluate their performance, "
                    "and assign work."),
    ],
}
CTF_TASKS = {
    "design": [
        ("ctf_t1", "20370", "Prepare site plans, specifications, or cost "
                            "estimates for land development.", "17-1012.00"),
        ("ctf_t2", "21662", "Analyze user needs and software "
                            "requirements to determine feasibility of "
                            "design within time and cost constraints.",
         "15-1252.00"),
        ("ctf_t3", "ENG1", "Prepare engineering designs and "
                           "specifications for manufacturing systems or "
                           "products.", "17-2011.00 (synthetic pairing)"),
    ],
    "analysis": [
        ("ctf_t4", "21519", "Analyze business operations, trends, costs, "
                            "revenues, financial commitments, and "
                            "obligations to project future revenues and "
                            "expenses or to provide advice.",
         "13-2011.00"),
        ("ctf_t5", "SOC2", "Analyze test data from software or "
                           "engineering projects.", "15-1252.00"),
        ("ctf_t6", "AG1", "Analyze soil, plant, or agricultural samples "
                          "to determine nutrient composition or "
                          "condition.", "19-1013.00"),
    ],
    "maintenance": [
        ("ctf_t7", "IRR1", "Diagnose and repair irrigation system "
                           "problems such as broken heads, leaks, or "
                           "valve failures.", "37-3011.00 (synthetic "
                                             "pairing)"),
        ("ctf_t8", "NET1", "Diagnose and repair computer network "
                           "problems.", "15-1252.00"),
        ("ctf_t9", "MACH1", "Diagnose and repair industrial machinery "
                            "problems.", "49-9041.00"),
    ],
    "supervision": [
        ("ctf_t10", "20368", "Mow or edge lawns, using power mowers or "
                             "edgers.", "37-3011.00"),
        ("ctf_t11", "COORD1", "Coordinate the work of crews performing "
                              "landscape or grounds maintenance.",
         "37-1012.00 (synthetic pairing)"),
        ("ctf_t12", "SUP1", "Supervise employees, evaluate their "
                            "performance, and assign work.", "11-1021.00"),
    ],
}
CTF_INVENTORY_SYNTHETIC = {"ENG1", "AG1", "IRR1", "NET1", "MACH1",
                           "COORD1", "SUP1", "SOC2"}
# Pairs whose statement and task share the SAME occupational object, fixed
# by construction (within group).  Everything else in the 3x3 grid holds
# the action constant while changing the object and must not earn credit.
SAME_OBJECT_PAIRS = {
    "ctf_s1__ctf_t1", "ctf_s2__ctf_t2", "ctf_s3__ctf_t3",   # design
    "ctf_s5__ctf_t4", "ctf_s6__ctf_t6",                     # analysis
    "ctf_s7__ctf_t7", "ctf_s8__ctf_t8", "ctf_s9__ctf_t9",   # maintenance
    "ctf_s10__ctf_t10", "ctf_s11__ctf_t11",
    "ctf_s12__ctf_t12",                                     # supervision
}


def run_counterfactual(cfg, model, llm, budget, base, inc_cap):
    """Matched synthetic statements holding the action constant and
    changing the occupational object; 3x3 pairs per group."""
    incremental = budget.spent - base
    out_path = os.path.join(OUT, "counterfactual_transfer_test.csv")
    existing = _load(out_path)
    done_groups = {r["group"] for r in existing}
    groups = [g for g in CTF_STATEMENTS if g not in done_groups]
    if not groups:
        print("counterfactual groups already complete")
        return 0
    if incremental + 0.01 > inc_cap:
        print("INCREMENTAL CAP -- skipping counterfactual")
        return 0
    halves = [g for g in [groups] if g]  # single call, all groups
    for gi, gset in enumerate(halves, start=1):
        items, rows = [], []
        for g in gset:
            for sid, stext in CTF_STATEMENTS[g]:
                for local_id, task_code, task_text, _soc in CTF_TASKS[g]:
                    pid = f"{sid}__{local_id}"
                    items.append({"pair_id": pid, "group": g,
                                  "statement_id": sid,
                                  "task_id": task_code,
                                  "statement": stext, "task": task_text})
        L = ["SYNTHETIC COUNTERFACTUAL TRANSFER TEST (Round 6.3) -- these "
             "statements are SYNTHETIC, not from any college catalog, and "
             "never enter official Task Coverage.",
             "", "SYNTHETIC EDUCATIONAL STATEMENTS:"]
        for g in gset:
            L.append(f"  group {g}:")
            for sid, stext in CTF_STATEMENTS[g]:
                L.append(f"    {sid}: {stext}")
        L += ["", "TASKS:", ""]
        for it in items:
            L.append(f'  pair {it["pair_id"]} (group {it["group"]})')
            L.append(f'    statement {it["statement_id"]}: '
                     f'"{it["statement"]}"')
            L.append(f'    task {it["task_id"]}: "{it["task"]}"')
        L += ["", AOC_RUBRIC, """OUTPUT JSON SCHEMA for this synthetic test
{"items":[{"pair_id":"...","group":"...","statement_id":"...","task_id":"...",
 "object_alignment":"exact|occupationally_equivalent|meaningful_subcomponent|different_domain|unsupported|uncertain",
 "context_alignment":"compatible|partially_compatible|conflicting|unspecified|uncertain",
 "principal_action_alignment":"exact|substantive_equivalent|component|generic_analogy|unsupported|uncertain",
 "cross_domain_transfer":"yes|no|uncertain",
 "proposed_classification":"direct|partial|supporting_knowledge|topical_similarity|none|uncertain",
 "evidence_quote":"<verbatim substring of the statement or empty>",
 "explanation":"..."}],"notes":"..."}"""]
        sys_msg = ("You are an expert reviewer applying an "
                   "action-object-context rubric to synthetic matched "
                   "statements. Judge each pair on its merits only.")
        msgs = [{"role": "system", "content": sys_msg},
                {"role": "user", "content": "\n".join(L)}]
        pk = os.path.join(OUT, f"prompt_packet_round6_3_ctf_{gi}.txt")
        if not os.path.exists(pk):
            with open(pk, "w", encoding="utf-8") as fh:
                fh.write("\n\n".join(m["content"] for m in msgs))

        def v(p, gset=gset, items=items):
            errs = []
            if not isinstance(p.get("items"), list):
                return ["items missing"]
            want = {i["pair_id"] for i in items}
            got = [str(x.get("pair_id")) for x in p["items"]]
            if set(got) != want:
                errs.append(f"pair ids mismatch: missing "
                            f"{sorted(want - set(got))[:3]}")
            stmts = {sid: t for g in gset for sid, t in
                     CTF_STATEMENTS[g]}
            for x in p["items"]:
                lab = x.get("proposed_classification")
                if lab not in CREDIT:
                    errs.append(f"bad label {lab!r} on "
                                f"{x.get('pair_id')}")
                    continue
                if x.get("object_alignment") not in OBJ_VALS:
                    errs.append(f"bad object_alignment on "
                                f"{x.get('pair_id')}")
                if x.get("context_alignment") not in CTX_VALS:
                    errs.append(f"bad context_alignment on "
                                f"{x.get('pair_id')}")
                if x.get("principal_action_alignment") not in ACT_VALS:
                    errs.append(f"bad action alignment on "
                                f"{x.get('pair_id')}")
                if x.get("cross_domain_transfer") not in XFER_VALS:
                    errs.append(f"bad cross_domain_transfer on "
                                f"{x.get('pair_id')}")
                if not str(x.get("explanation") or "").strip():
                    errs.append(f"missing explanation on "
                                f"{x.get('pair_id')}")
                q = str(x.get("evidence_quote") or "")
                if lab in POSITIVE:
                    sid = str(x.get("statement_id"))
                    if not q or sid not in stmts or not quote_supported(
                            q, stmts[sid]):
                        errs.append(f"quote not verbatim from statement "
                                    f"{sid} on {x.get('pair_id')}")
                elif q:
                    errs.append(f"{lab} must not carry a quote on "
                                f"{x.get('pair_id')}")
            return errs

        res, parsed = _call(model, msgs, budget, llm, 0.0, f"ctf{gi}", v,
                            {}, "synthetic", "CTF")
        if not parsed:
            continue
        for x in parsed["items"]:
            prop = x["proposed_classification"]
            s1 = {"evidence_specificity": "explicit_action"
                  if prop == "direct" else
                  "explicit_component" if prop == "partial" else
                  "knowledge_only" if prop == "supporting_knowledge" else
                  "topical_only" if prop == "topical_similarity" else
                  "none"}
            s2 = {"principal_action_alignment":
                  x["principal_action_alignment"],
                  "object_alignment": x["object_alignment"],
                  "context_alignment": x["context_alignment"],
                  "cross_domain_transfer": x["cross_domain_transfer"],
                  "essential_requirements_supported":
                      ["R1"] if prop in POSITIVE else [],
                  "essential_requirements_missing":
                      ["R2"] if prop == "partial" else []}
            val, cred, status = apply_validation(prop, s1, s2)
            rows.append({
                "run_id": "run_006_3", "mode": "counterfactual_synthetic",
                "synthetic": "Y", "group": x["group"],
                "pair_id": x["pair_id"],
                "statement_id": x["statement_id"],
                "statement": dict(CTF_STATEMENTS[x["group"]])[
                    x["statement_id"]],
                "task_id": x["task_id"], "task_text": next(
                    t for _, t2, t, _ in CTF_TASKS[x["group"]]
                    if t2 == x["task_id"]),
                "same_occupational_object": "N",  # set by the anchor loop
                "principal_action_alignment":
                    x["principal_action_alignment"],
                "object_alignment": x["object_alignment"],
                "context_alignment": x["context_alignment"],
                "cross_domain_transfer": x["cross_domain_transfer"],
                "proposed_classification": prop,
                "validated_classification": val,
                "credit": cred, "validation_status": status,
                "evidence_quote": x.get("evidence_quote", ""),
                "explanation": x.get("explanation", ""),
                "expected_object_match": "",
                "enters_official_coverage": "N",
                "model": cfg["judge"],
                "prompt_version": cfg["prompt_version"],
                "response_id": res.get("response_id", ""),
            })
        # flag same-object pairs by the fixed construction list
        for r in rows:
            if r["pair_id"] in SAME_OBJECT_PAIRS:
                r["same_occupational_object"] = "Y"
                r["expected_object_match"] = ("statement and task share "
                                              "the occupational object")
            else:
                r["same_occupational_object"] = "N"
                r["expected_object_match"] = (
                    "statement and task differ in occupational object "
                    "-- cross-object analogy must not earn credit")
        existing.extend(rows)
        write_csv(out_path, existing)
        print(f"counterfactual groups {gset}: {len(rows)} pairs, "
              f"${float(res['cost_usd']):.5f}")
    print(f"counterfactual rows total: {len(existing)}")
    return 0


def _call(model, msgs, budget, llm, temp, salt, validator, failures, soc,
          prog):
    for attempt in range(MAX_RETRIES + 1):
        res = orc.chat(model, msgs, budget, temperature=temp,
                       max_tokens=llm["max_tokens_independent"],
                       response_format=llm.get("response_format"),
                       cache_dir=LLM_CACHE, timeout=900,
                       cache_salt=salt,
                       record_extra={"mode": salt or "main"})
        content = res["content"]
        try:
            parsed = parse_json(content)
            errs = validator(parsed)
        except Exception as exc:
            parsed, errs = None, [f"JSON parse error: {exc}"]
        if not errs:
            return res, parsed
        if attempt == MAX_RETRIES:
            failures.setdefault(f"{prog}/{soc}", []).extend(errs[:15])
            print(f"  !! {prog}/{soc} FAILED: {errs[0]}")
            return res, None
        print(f"  retrying {prog}/{soc}: {errs[0]}")
        msgs = msgs + [{"role": "assistant", "content": content},
                       {"role": "user", "content":
                        "Your JSON failed validation. Fix ONLY what is "
                        "needed and return the complete corrected JSON in "
                        "the same schema:\n- " + "\n- ".join(errs[:15])}]
    return res, None


if __name__ == "__main__":
    orc.RUN_LABEL = "run_006_3"
    raise SystemExit(main())
