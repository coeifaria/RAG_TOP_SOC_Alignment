#!/usr/bin/env python
"""Round 7.1 Phases 6-7 — controlled rubric comparison and reliability.

Conditions evaluated for every predeclared diagnostic group (program, SOC):

  R0   historical Round 7 classification            (saved, no API call)
  R1   pca_aoc_v1.0  + frozen Condition A packet    (isolates repeat variation)
  R2   aoc_partial_v1.1 + the SAME frozen packet    (isolates the rubric)
  R2C  aoc_partial_v1.1 + frozen Condition C packet (isolates the condition)
  R3   aoc_partial_v1.1 + expanded E2 course evidence (evidence availability)
  R2x1 R2 repeated, independent cache salt          (repeatability of v1.1)
  R2x2 R2 repeated again, independent cache salt

The packet for R1 and R2 is byte-identical apart from the rubric block, so
R1 -> R2 measures the rubric alone. Historical labels and human labels never
appear in any prompt.

Run with --dry-run to inspect planned calls without network access.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R7 = ROOT / "outputs" / "run_007"
OUT = ROOT / "outputs" / "run_007_1"
RUN = "run_007_1"
CHAT_MODEL = "openai/gpt-6-luna"
TEMPERATURE = 0.0
RANDOMIZATION_SEED = 71011
MAX_TOKENS = 24000

sys.path.insert(0, str(ROOT / "scripts"))


def load(name: str, path: Path, api_stub: bool = False):
    existed = "openrouter_client" in sys.modules
    old = sys.modules.get("openrouter_client")
    if api_stub and not existed:
        sys.modules["openrouter_client"] = type(sys)("openrouter_client")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    if api_stub and not existed:
        sys.modules.pop("openrouter_client", None)
    elif api_stub and old is not None:
        sys.modules["openrouter_client"] = old
    return mod


def rd(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


V11_RULES = """CLASSIFICATION RULES (aoc_partial_v1.1)
 direct (1.0): the outcome documents the Task's central occupational
   competency -- its essential action, object and purpose -- with no material
   competency gap. Exact wording is unnecessary when the documented action is
   substantively equivalent. Generic program relevance is insufficient.
 partial (0.5): the evidence establishes ONE SUBSTANTIAL, CENTRAL COMPONENT of
   the occupational Task while other documented requirements remain
   unsupported. ALL of the following must hold:
   1 an explicitly documented action, or one clearly equivalent as a
     performance competency, is established;
   2 the occupational OBJECT of that action is compatible with the Task's
     object (same occupation-level thing acted on -- not merely a shared
     business process);
   3 the professional context or purpose is compatible with the Task's
     purpose;
   4 the component is CENTRAL to the Task: it carries occupational meaning
     beyond background knowledge, and it is not an optional_example,
     incidental, or a generic preliminary step;
   5 the rationale names, by id, which essential_requirements are supported
     AND which remain unsupported.
   A Task may be multi-component. Covering ONE central component is enough for
   partial even when the Task's other clauses -- including its first-listed
   action -- stay undocumented. The supported component must still be central
   under rule 4; a merely adjacent, enabling, or illustrative clause is not.
   The same verb on a different occupational object, or a superficially
   similar business process, is NOT partial.
 supporting_knowledge (0.0): relevant theory, awareness or subject knowledge
   exists, but no occupational action is established.
 topical_similarity (0.0): shared terminology, domain or theme only; no
   meaningful component of the Task is established.
 none (0.0): no substantive relevant evidence.
 uncertain (0.0): genuinely insufficient or ambiguous evidence -- preserve it,
   do not force a side.

RESTRICTIONS (aoc_partial_v1.1) -- partial must NOT be awarded merely because
 - the program title resembles the occupation;
 - the program description claims career preparation;
 - a learning outcome mentions management, analysis, design, systems or
   communication generically;
 - the outcome and the Task involve unrelated occupational objects;
 - an action is plausible in the curriculum but is nowhere documented;
 - an occupation would normally require a skill the program might teach.
Broad management language may support a component of a management Task ONLY
when the action, the institutional object and the purpose are genuinely
compatible. That is the line between reasonable abstraction and unsupported
inference. When it is not clear which side a case falls on, return uncertain
rather than partial."""

RULES_START = "CLASSIFICATION RULES"
RULES_END = "EXAMPLES OF THE FAILURE YOU MUST NOT COMMIT"


def apply_v11(messages: list[dict]) -> list[dict]:
    """Swap only the classification-rules block; Stage 1/Stage 2 stay intact."""
    out = []
    changed = False
    for m in messages:
        if m.get("role") == "user" and RULES_START in m["content"]:
            body = m["content"]
            i = body.find(RULES_START)
            j = body.find(RULES_END)
            if i < 0 or j < 0 or j <= i:
                raise ValueError("could not locate the baseline classification block")
            m = {**m, "content": body[:i] + V11_RULES + "\n\n" + body[j:]}
            changed = True
        out.append(m)
    if not changed:
        raise ValueError("v1.1 rubric substitution did not apply")
    return out


def e2_excerpts_by_task(task_ids: list[str], eligible: list[dict]) -> dict:
    """Full verified course descriptions, no caps -- the E2 expansion."""
    per = [{"course_code": c["course_code"],
            "excerpt": c["description_verbatim"],
            "score": "", "overlap_tokens": []} for c in eligible]
    return {tid: [dict(x) for x in per] for tid in task_ids}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-groups", type=int, default=0)
    ap.add_argument("--max-seconds", type=float, default=0.0,
                    help="stop issuing new calls after N seconds, then checkpoint")
    args = ap.parse_args()
    started = time.monotonic()

    def limit_reached() -> bool:
        # Checked only BETWEEN calls so a batch always exits cleanly.
        if args.max_groups and issued_planned[0] >= args.max_groups:
            return True
        if args.max_seconds and (time.monotonic() - started) >= args.max_seconds:
            return True
        return False

    issued_planned = [0]

    r76 = load("r76_for_71", ROOT / "scripts" / "76_run_007_judging.py")
    core = load("r71_core2", ROOT / "scripts" / "run_007_core.py")
    # Round 7 prepared inputs are the authority for panels/tasks/plos
    data = r76.load_inputs(R7)
    aoc = r76.load_aoc()
    packets, meta = r76._task_packet_build(data, aoc, R7)

    sel = rd(OUT / "diagnostic_case_selection.csv")
    hold = rd(OUT / "holdout_case_selection.csv")
    hist = {(r["program_id"], r["onetsoc_code"], r["condition"], r["task_id"]): r
            for r in rd(R7 / "task_judgments_by_condition.csv")}
    courses = defaultdict(list)
    for r in rd(R7 / "course_evidence.csv"):
        courses[r["program_id"]].append(r)

    # case -> group key
    def groups_for(cases):
        g = defaultdict(list)
        for c in cases:
            g[(c["program_id"], c["onetsoc_code"])].append(c)
        return g

    diag_g = groups_for(sel)
    hold_g = groups_for(hold)

    plan = []          # (call_id, case_ids, pid, soc, cond, rubric, draw, kind)
    for (pid, soc), cases in sorted(diag_g.items()):
        plan.append((f"R1|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "A", "pca_aoc_v1.0", "draw1", "task"))
        plan.append((f"R2|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "A", "aoc_partial_v1.1", "draw1", "task"))
        plan.append((f"R2C|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "C", "aoc_partial_v1.1", "draw1", "task"))
        elig = [c for c in courses[pid] if c.get("eligible_condition_c") == "Y"
                and c.get("requirement_status") == "required_all_pathways"]
        if elig:
            plan.append((f"R3|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "C", "aoc_partial_v1.1", "draw1", "e2"))
        else:
            plan.append((f"R3|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "C",
                         "aoc_partial_v1.1", "n/a", "skipped_no_verified_course_evidence"))
        plan.append((f"R2x1|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "A", "aoc_partial_v1.1", "repeat1", "task"))
        plan.append((f"R2x2|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "A", "aoc_partial_v1.1", "repeat2", "task"))
    for (pid, soc), cases in sorted(hold_g.items()):
        plan.append((f"H1|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "A", "pca_aoc_v1.0", "draw1", "task"))
        plan.append((f"H2|{pid}|{soc}", [c["case_id"] for c in cases], pid, soc, "A", "aoc_partial_v1.1", "draw1", "task"))

    callable_plan = [p for p in plan if p[7] in ("task", "e2")]
    print(f"planned calls: {len(plan)} total | {len(callable_plan)} payable | "
          f"{len(plan) - len(callable_plan)} skipped (no verified course evidence)")
    by_prefix = defaultdict(int)
    for p in plan:
        by_prefix[p[0].split("|")[0]] += 1
    for k in sorted(by_prefix):
        print(f"   {k:6s} {by_prefix[k]}")

    if args.dry_run:
        for p in plan:
            print(f"  {p[0]:34s} cond={p[4]} rubric={p[5]:18s} draw={p[6]:8s} kind={p[7]}")
        return 0

    # ---- execute -------------------------------------------------------
    client = r76.load_module("openrouter_client_run7",
                              ROOT / "scripts" / "openrouter_client.py")
    sys.modules["openrouter_client"] = client
    client.init_credentials(str(ROOT))
    budget = client.Budget(str(r76.LEDGER), float("inf"))

    rng = random.Random(RANDOMIZATION_SEED)
    rng.shuffle(callable_plan)          # randomized submission order

    judgments_path = OUT / "rubric_judgments.jsonl"
    done = {}
    if judgments_path.is_file():
        for line in judgments_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done[(rec["call_id"], rec["task_id"])] = rec

    issued = 0
    failures = []
    for call_id, case_ids, pid, soc, cond, rubric, draw, kind in callable_plan:
        if limit_reached():
            break
        if all((call_id, t) in done for t in
               [c["task_id"] for c in sel + hold if c["case_id"] in case_ids]):
            continue
        tasks = data["tasks"][pid][soc]
        packet = packets[(pid, soc, cond)]
        messages = [dict(m) for m in packet["messages"]]
        excerpts = dict(packet.get("excerpts") or {})
        if kind == "e2":
            eligible = [c for c in courses[pid]
                        if c.get("eligible_condition_c") == "Y"
                        and c.get("requirement_status") == "required_all_pathways"]
            excerpts = e2_excerpts_by_task([str(t["task_id"]) for t in tasks], eligible)
            messages = swap_course_section(messages, eligible)
        if rubric == "aoc_partial_v1.1":
            messages = apply_v11(messages)

        validator = lambda parsed, _p=pid, _s=soc, _t=tasks, _e=excerpts, _c=cond: \
            r76.validate_task(aoc, parsed, _p, _s, _t, data["plos"][_p], _e, _c)
        salt = f"run_007_1|task|{pid}|{soc}|{cond}|{rubric}|{draw}"
        try:
            result, parsed = r76.call_one(
                client, budget, OUT, messages, validator, pid=pid, soc=soc,
                condition=cond, request_kind="task",
                max_tokens=MAX_TOKENS, packet_sha=packet["packet_sha256"],
                expected_ids=[str(t["task_id"]) for t in tasks],
                draw=salt, temperature=TEMPERATURE)
        except Exception as exc:
            failures.append({"call_id": call_id, "error": f"{type(exc).__name__}: {exc}"})
            print(f"  FAIL {call_id}: {type(exc).__name__}: {exc}")
            continue
        issued += 1
        issued_planned[0] += 1
        by_item = {str(x["item_id"]): x for x in parsed["items"]}
        wanted = {c["task_id"]: c for c in sel + hold if c["case_id"] in case_ids}
        with judgments_path.open("a", encoding="utf-8") as fh:
            for tid, case in sorted(wanted.items()):
                item = by_item.get(tid)
                if item is None:
                    continue
                row = r76.task_row(item, next(t for t in tasks if str(t["task_id"]) == tid),
                                   pid, soc, cond, data["profiles"][pid], result,
                                   packet["packet_sha256"],
                                   packet["excerpts"].get(tid, []))
                rec = {
                    "run_id": RUN, "call_id": call_id, "case_id": case["case_id"],
                    "case_set": "diagnostic" if case["case_id"] in {c["case_id"] for c in sel}
                                else "holdout",
                    "rubric_version": rubric, "condition": cond, "draw": draw,
                    "program_id": pid, "onetsoc_code": soc, "task_id": tid,
                    "task_text": row["task_text"], "task_importance": row["task_importance"],
                    "validated_classification": row["validated_classification"],
                    "credit": row["credit"],
                    "proposed_classification": row["proposed_classification"],
                    "evidence_source": row["evidence_source"],
                    "supporting_plo_ids": row["supporting_plo_ids"],
                    "course_codes": row.get("course_codes", ""),
                    "evidence_quote": row["evidence_quote"],
                    "explanation": row.get("explanation", ""),
                    # task_row exposes the Stage-2 action alignment as action_alignment
                    "principal_action_alignment": row.get("action_alignment", ""),
                    "object_alignment": row.get("object_alignment", ""),
                    "context_alignment": row.get("context_alignment", ""),
                    "cross_domain_transfer": row.get("cross_domain_transfer", ""),
                    "response_id": result.get("response_id", ""),
                    "model": CHAT_MODEL, "temperature": TEMPERATURE,
                    "evidence_packet": "E2_expanded" if kind == "e2" else "E1_frozen",
                    "human_label": "",   # never populated: held out by design
                }
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done[(call_id, tid)] = rec
        print(f"  ok {call_id} ({len(wanted)} case rows)")

    if failures:
        (OUT / "rubric_judgment_failures.json").write_text(
            json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"issued={issued} failures={len(failures)}")
    return 1 if failures else 0


def swap_course_section(messages: list[dict], eligible: list[dict]) -> list[dict]:
    """Replace the per-task bounded excerpts with the full verified set."""
    head = "TASK-SPECIFIC VERIFIED COURSE DESCRIPTION EXCERPTS (course code + excerpt only; title omitted):"
    out = []
    for m in messages:
        if m.get("role") != "user":
            out.append(m)
            continue
        body = m["content"]
        i = body.find(head)
        if i < 0:
            out.append(m)
            continue
        block = [head,
                 "EXPANDED VERIFIED EVIDENCE (E2): every course below is required in "
                 "ALL pathways, quoted in full and uncapped. Apply the unchanged "
                 "action/object/context standard; a positive based on a course must "
                 "cite its exact course code and an exact quote from this text. "
                 "Course titles are not evidence."]
        for c in eligible:
            block.append(f"\n[{c['course_code']}] {c['description_verbatim']}")
        out.append({**m, "content": body[:i] + "\n".join(block)})
    return out


if __name__ == "__main__":
    raise SystemExit(main())
