#!/usr/bin/env python
"""Round 6.1 Phase 1 -- attribute the SAVED Round 6 course judgments.

    uv run python scripts/50_phase1_attribution.py

Zero API expenditure: reads only
    outputs/run_006/course_task_judgments.csv     (Condition C, course -> Task)
    outputs/run_006/course_dwa_judgments.csv      (Condition B, course -> DWA)
    outputs/run_006/program_course_requirements.csv
    outputs/run_006/course_objectives_verified.csv

Output (outputs/run_006_1/):
    course_soc_attribution.csv   one row per (course, SOC) that a saved
                                 judgment cites, plus per-course aggregates

Question answered here: which courses carry the positive judgments, across
how many SOCs, and how much of that support is topical rather than
action-level?  Attribution is *descriptive*: removing a course is not
predicted from this file -- that is what Phase 2 measures by rerunning the
model.
"""

from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT6 = os.path.join(OUT1, "run_006")
OUT = os.path.join(OUT1, "run_006_1")

STOP = set("""the and for with from that this into onto upon about their
there which while where when what whom whose will shall can could would
should may might must not than then them they these those into out over
under between during before after above below through each any all some
one two three four more most other others such only own same very just
because also however whether within without upon being were was has have
had does did done doing""".split())

# documented occupational-category regexes (first match wins, order fixed)
CATEGORIES = [
    ("advisory", re.compile(
        r"\b(recommend|advis|consult|client|customer|consumer|prescrib|"
        r"suggest|persuade|sell)\b", re.I)),
    ("scientific_research", re.compile(
        r"\b(research|investigat|experiment|analys|analyz|studying|study|"
        r"scientist|hypothes|laboratory)\b", re.I)),
    ("supervisory", re.compile(
        r"\b(supervis|oversee|direct(ing)?\s+(workers|staff|others)|"
        r"train(ing)?\s+(workers|staff|others)|assign\s+(tasks|work)|"
        r"schedule\s+(workers|staff))\b", re.I)),
    ("equipment_operation", re.compile(
        r"\b(operate|operating|operated|tractor|machinery|equipment|"
        r"calibrat|repair|maintain|mechanic|vehicle|drive|driving)\b", re.I)),
    ("agricultural_labor", re.compile(
        r"\b(harvest|planting|prun|weeding|weeds|feed|feeding|watering|"
        r"loading|lifting|manual|nursery|greenhouse|transplant|"
        r"application|applicator|spray|spraying|mixing|apply|applying|"
        r"pesticide)\b", re.I)),
]


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write(p, rows):
    if not rows:
        raise RuntimeError(f"refusing to write empty {p}")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def tokens(s):
    s = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())
    return {t for t in s.split() if len(t) >= 4 and t not in STOP}


def overlap(quote, text):
    a, b = tokens(quote), tokens(text)
    if not a:
        return 0.0
    return round(len(a & b) / len(a), 4)


def task_text(row):
    """Round 6 stores the task wording in task_text."""
    return row.get("task_text") or row.get("item_text") or ""


TOPIC_WORDS = re.compile(
    r"\b(mentions|mentions|relates to|related to|describ|subject matter|"
    r"topical|covers the topic|names the|touches on|background)\b", re.I)


def topic_dependent(row):
    """Round 6's schema had no knowledge/topical labels, so approximate:
    a positive whose explanation is topic-flavoured or whose quote barely
    overlaps the task wording is flagged for review."""
    if row["label"] not in ("direct", "partial"):
        return False
    low = overlap(row["evidence_quote"], task_text(row)) < 0.15
    return low or bool(TOPIC_WORDS.search(row.get("explanation") or ""))


def categorize(text):
    for name, rx in CATEGORIES:
        if rx.search(text or ""):
            return name
    return "other"


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(ROOT, "config_run_006.json"),
              encoding="utf-8") as fh:
        r6 = json.load(fh)

    JT = [r for r in rd(os.path.join(OUT6, "course_task_judgments.csv"))
          if r["draw"] == "1"]
    JD = [r for r in rd(os.path.join(OUT6, "course_dwa_judgments.csv"))
          if r["draw"] == "1"]
    preq = {r["course_code"]: r for r in
            rd(os.path.join(OUT6, "program_course_requirements.csv"))}
    titles = {r["onetsoc_code"]: r["occupation_title"] for r in
              rd(os.path.join(OUT6, "round_006_soc_comparison.csv"))}
    ranks = {r["onetsoc_code"]: r["retrieval_rank"] for r in
             rd(os.path.join(OUT6, "round_006_soc_comparison.csv"))}

    pos = [r for r in JT if r["label"] in ("direct", "partial")]
    knowledge = [r for r in JT if r["label"] == "supporting_knowledge"]
    topical = [r for r in JT if r["label"] == "topical_similarity"]

    # ------------------------------------------------------------ matrix
    cells = defaultdict(lambda: {
        "n_pos": 0, "n_direct": 0, "n_partial": 0,
        "tasks": [], "quotes": Counter(), "cats": Counter(),
        "overlaps": [], "n_uncertain_cited": 0, "dwa_pos": 0,
        "n_topic_dep": 0})
    for r in pos + knowledge + topical + [x for x in JT
                                          if x["label"] == "uncertain"]:
        code = r["course_code"]
        if not code:
            continue
        c = cells[(code, r["onetsoc_code"])]
        if r["label"] in ("direct", "partial"):
            c["n_pos"] += 1
            c["n_" + r["label"]] += 1
            c["tasks"].append(r["task_id"])
            c["cats"][categorize(task_text(r))] += 1
            if topic_dependent(r):
                c["n_topic_dep"] += 1
            if r["evidence_quote"]:
                c["quotes"][r["evidence_quote"]] += 1
                c["overlaps"].append(overlap(r["evidence_quote"],
                                             task_text(r)))
        elif r["label"] == "uncertain":
            c["n_uncertain_cited"] += 1
    for r in JD:
        if r["label"] in ("direct", "partial") and r["course_code"]:
            cells[(r["course_code"], r["onetsoc_code"])]["dwa_pos"] += 1

    # per-course aggregates (across all SOCs)
    per_course_soc = defaultdict(set)
    per_course_pos = Counter()
    per_course_quotes = defaultdict(Counter)
    per_course_cats = defaultdict(Counter)
    for (code, soc), c in cells.items():
        if c["n_pos"]:
            per_course_soc[code].add(soc)
            per_course_pos[code] += c["n_pos"]
            per_course_quotes[code].update(c["quotes"])
            per_course_cats[code].update(c["cats"])

    rows = []
    for (code, soc), c in sorted(cells.items()):
        role = preq.get(code, {}).get("course_role", "unknown")
        ov = c["overlaps"]
        rows.append({
            "run_id": "run_006_1",
            "course_code": code,
            "course_title": preq.get(code, {}).get(
                "course_title_from_screenshot", ""),
            "course_control_number": preq.get(code, {}).get(
                "coci_course_control_number", ""),
            "course_role": role,
            "course_pathway": ("required_all_pathways"
                               if role == "required_all_pathways"
                               else "conditional_selection_rule_unpublished"),
            "onetsoc_code": soc,
            "occupation_title": titles.get(soc, ""),
            "retrieval_rank": ranks.get(soc, ""),
            "n_positive_tasks": c["n_pos"],
            "n_direct": c["n_direct"],
            "n_partial": c["n_partial"],
            "n_supporting_knowledge_or_topical":
                sum(1 for r in knowledge + topical
                    if r["course_code"] == code
                    and r["onetsoc_code"] == soc),
            "n_uncertain_attributed": c["n_uncertain_cited"],
            "positive_task_ids": "|".join(c["tasks"]),
            "positive_task_categories": "|".join(
                f"{k}:{v}" for k, v in sorted(c["cats"].items())),
            "n_distinct_quotes": len(c["quotes"]),
            "max_tasks_per_quote": max(c["quotes"].values()) if c["quotes"]
            else 0,
            "quote_reused_across_tasks":
                "Y" if any(v > 1 for v in c["quotes"].values()) else "N",
            "mean_quote_task_token_overlap":
                round(sum(ov) / len(ov), 4) if ov else "",
            "n_positives_with_low_overlap": sum(1 for x in ov if x < 0.15),
            "n_positives_flagged_topic_dependent": c["n_topic_dep"],
            "n_positive_dwa_attributed": c["dwa_pos"],
            "course_total_positive_tasks_all_socs":
                per_course_pos.get(code, 0),
            "course_total_socs_credited":
                len(per_course_soc.get(code, set())),
            "course_socs_credited": "|".join(
                sorted(per_course_soc.get(code, set()))),
            "course_mean_quote_task_token_overlap":
                round(sum(x for x in
                          [ov2 for (cc, s2), c2 in cells.items()
                           if cc == code for ov2 in c2["overlaps"]])
                      / max(1, sum(len(c2["overlaps"])
                                   for (cc, s2), c2 in cells.items()
                                   if cc == code)), 4)
                if any(c2["overlaps"] for (cc, s2), c2 in cells.items()
                       if cc == code) else "",
            "source": ("saved Round 6 judgments -- descriptive attribution, "
                       "no counterfactual inference"),
            "api_cost": "0.00 (no model calls in this phase)",
        })
    write(os.path.join(OUT, "course_soc_attribution.csv"), rows)

    # ------------------------------------------------------------ summary
    top = sorted(per_course_pos.items(), key=lambda x: -x[1])
    summary = {
        "run_id": "run_006_1",
        "phase": "1_attribution_zero_api",
        "source_file": "outputs/run_006/course_task_judgments.csv",
        "n_task_judgments_read": len(JT),
        "n_positive_task_judgments": len(pos),
        "n_supporting_knowledge": len(knowledge),
        "n_topical_similarity": len(topical),
        "n_courses_cited_any_positive": len(per_course_pos),
        "courses_by_positive_tasks": top,
        "course_soc_cells": len(rows),
        "courses_crediting_more_than_one_soc": [
            (c, sorted(s)) for c, s in per_course_soc.items() if len(s) > 1],
        "positive_task_categories": dict(
            Counter(categorize(task_text(r)) for r in pos)),
        "positives_with_low_quote_task_overlap": sum(
            1 for r in pos if overlap(r["evidence_quote"],
                                      task_text(r)) < 0.15),
        "positives_flagged_topic_dependent": sum(1 for r in pos
                                                 if topic_dependent(r)),
        "schema_note": ("Round 6 used labels direct/partial/none/uncertain; "
                        "it had no explicit supporting_knowledge or "
                        "topical_similarity label, so those two counts are 0 "
                        "by construction and topical dependence is "
                        "approximated by a documented lexical/explanation "
                        "heuristic"),
        "course_quote_pairs_reused_across_tasks": sum(
            1 for code in per_course_pos
            for n in per_course_quotes[code].values() if n > 1),
    }
    with open(os.path.join(OUT, "phase1_summary.json"), "w",
              encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    print(f"attribution cells (course x SOC): {len(rows)}")
    print(f"positive task judgments read    : {len(pos)} "
          f"({len(knowledge)} supporting-knowledge, {len(topical)} topical "
          f"in the same file)")
    print("\ncourses ranked by positive Task matches attributed:")
    for code, n in top:
        socs = sorted(per_course_soc[code])
        print(f"  {code:<10} {n:>3} positives across {len(socs)} SOC(s): "
              f"{', '.join(socs)}")
    print("\npositive matches by occupational category:")
    for k, v in Counter(categorize(task_text(r)) for r in pos).most_common():
        print(f"  {k:<22} {v}")
    print(f"positives flagged topic-dependent (heuristic): "
          f"{summary['positives_flagged_topic_dependent']}")
    print(f"\nlow quote/task token overlap (<0.15): "
          f"{summary['positives_with_low_quote_task_overlap']} of {len(pos)}")
    print(f"courses credited in >1 SOC: "
          f"{len(summary['courses_crediting_more_than_one_soc'])}")
    print("API cost this phase: $0.00")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
