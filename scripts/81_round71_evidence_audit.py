#!/usr/bin/env python
"""Round 7.1 Phase 3 — evidence pipeline audit (E1 historical vs E2 expanded).

Reads only Round 7 artifacts; writes into outputs/run_007_1/.

For every predeclared diagnostic case (Phase 2) and each condition A/B/C it
reconstructs:

  E1  exactly what Round 7 delivered to the judge (packet JSON), and
  E2  every verified, all-pathway-required course record that can reasonably
      bear on the task, quoted in full with no excerpt caps.

Each E2 record that E1 failed to deliver is attributed to exactly one bucket:
  absent_from_source          - not present in the catalog source at all
  available_not_extracted     - in the source but not carried into course_evidence.csv
  extracted_not_retrieved     - extracted, but failed the lexical retrieval gate
  retrieved_omitted_by_limits - passed retrieval but cut by max_excerpts/max_chars
  delivered_not_credited      - reached the judge but earned no credit
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R7 = ROOT / "outputs" / "run_007"
OUT = ROOT / "outputs" / "run_007_1"


def load(name: str, path: Path, api_stub: bool = False):
    existed = "openrouter_client" in sys.modules
    old = sys.modules.get("openrouter_client")
    if api_stub and not existed:
        sys.modules["openrouter_client"] = type(sys)("openrouter_client")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if api_stub and not existed:
        sys.modules.pop("openrouter_client", None)
    elif api_stub and old is not None:
        sys.modules["openrouter_client"] = old
    return mod


def rd(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def wrcsv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def tokens(text: str) -> set[str]:
    stop = {"about", "after", "also", "and", "are", "for", "from", "into",
            "that", "the", "their", "then", "this", "through", "with", "will",
            "when", "which"}
    return {x for x in re.findall(r"[a-z0-9]+", re.sub(r"\s+", " ", text).lower())
            if len(x) >= 4 and x not in stop}


def main() -> int:
    core = load("r71_core", ROOT / "scripts" / "run_007_core.py")
    sel = rd(OUT / "diagnostic_case_selection.csv")
    den = {(r["program_id"], r["onetsoc_code"], r["task_id"]): r
           for r in rd(R7 / "task_denominators.csv")}
    judgments = {(r["program_id"], r["onetsoc_code"], r["condition"], r["task_id"]): r
                 for r in rd(R7 / "task_judgments_by_condition.csv")}
    courses = {}
    for r in rd(R7 / "course_evidence.csv"):
        courses.setdefault(r["program_id"], []).append(r)
    panels = {(r["program_id"], r["onetsoc_code"]): r
              for r in rd(R7 / "fixed_soc_panels.csv")}
    plos: dict[str, list[dict]] = {}
    for r in rd(R7 / "program_learning_objectives.csv"):
        plos.setdefault(r["program_id"], []).append(r)
    descs = {r["program_id"]: r for r in rd(R7 / "program_descriptions.csv")}
    occs = {(r["program_id"], r["onetsoc_code"]): r
            for r in rd(R7 / "occupation_summaries.csv")}

    trace, audit, excluded, packets = [], [], [], []
    soc_slug = {}

    for case in sel:
        pid, soc, tid = case["program_id"], case["onetsoc_code"], case["task_id"]
        d = den[(pid, soc, tid)]
        slug = soc.replace(".", "_")
        soc_slug[soc] = slug
        elig = [c for c in courses.get(pid, [])
                if c.get("eligible_condition_c") == "Y"
                and c.get("requirement_status") == "required_all_pathways"]
        all_c = courses.get(pid, [])

        for cond in "ABC":
            pk_path = R7 / "task_packets" / pid / slug / f"condition_{cond}.json"
            packet = json.loads(pk_path.read_text(encoding="utf-8")) if pk_path.is_file() else {}
            e1 = (packet.get("course_excerpts_by_task") or {}).get(tid, []) \
                if cond == "C" else []
            user = [m for m in packet.get("messages", []) if m.get("role") == "user"]
            user_text = user[-1]["content"] if user else ""
            j = judgments.get((pid, soc, cond, tid), {})

            # E1 delivered text per course (verbatim slice inside the packet)
            e1_by_course = {x.get("course_code", ""): x.get("excerpt", "") for x in e1}

            # --- E2: every eligible course, full description, ranked by overlap
            tt = tokens(d["task_text"])
            e2 = []
            if not elig:
                audit.append({
                    "run_id": "run_007_1", "case_id": case["case_id"],
                    "program_id": pid, "onetsoc_code": soc, "task_id": tid,
                    "condition": cond, "course_code": "",
                    "requirement_status": "no_required_all_pathway_course",
                    "eligible_condition_c": "N", "retrieval_passes": "N",
                    "overlap_terms": 0, "overlap_fraction": 0.0,
                    "delivered_in_E1": "N", "E1_excerpt_chars": 0,
                    "E2_full_description_chars": 0,
                    "attribution": ("not_applicable_condition_A_or_B" if cond in ("A", "B")
                                    else "absent_from_source"),
                    "attribution_detail": (
                        "Round 7 admits verified course evidence only in Condition C."
                        if cond in ("A", "B") else
                        "No course row for this program is established as required in "
                        "every valid pathway, so no verified course evidence exists "
                        "(Madera: all 21 rows are listed_not_proven_required)."),
                })
            for c in elig:
                desc = c.get("description_verbatim", "") or ""
                ov = sorted(tt & tokens(desc))
                e2.append({
                    "course_code": c["course_code"],
                    "full_description": desc,
                    "n_chars": len(desc),
                    "overlap_tokens": ov,
                    "n_overlap": len(ov),
                    "overlap_fraction": round(len(ov) / len(tt), 4) if tt else 0.0,
                })
            e2.sort(key=lambda x: (-x["n_overlap"], x["course_code"]))

            # retrieval gate replay (exact Round 7 parameters)
            MIN_TERMS, MIN_FRAC, MAX_EXCERPTS, MAX_CHARS = 2, 0.15, 2, 500
            for c in elig:
                desc = c.get("description_verbatim", "") or ""
                ov = tt & tokens(desc)
                frac = len(ov) / len(tt) if tt else 0.0
                passes = len(ov) >= MIN_TERMS and frac >= MIN_FRAC
                in_e1 = c["course_code"] in e1_by_course
                if cond in ("A", "B"):
                    bucket = "not_applicable_condition_A_or_B"
                    detail = ("Round 7 admits verified course evidence only in "
                              "Condition C; A and B are PLO-only by design, so no "
                              "course record can be delivered or excluded there.")
                elif len(elig) == 0:
                    bucket = "absent_from_source"
                    detail = ("No all-pathway-required course is established for this "
                              "program, so no verified course evidence exists to retrieve.")
                elif not passes:
                    bucket = "extracted_not_retrieved"
                    detail = (f"retrieval gate failed: {len(ov)} overlap terms "
                              f"(need >= {MIN_TERMS}), fraction {frac:.3f} "
                              f"(need >= {MIN_FRAC})")
                elif not in_e1:
                    # passed retrieval but did not reach the packet
                    n_above = sum(
                        1 for c2 in elig
                        if (len(tt & tokens(c2.get("description_verbatim", "") or "")) >= MIN_TERMS
                            and (len(tt & tokens(c2.get("description_verbatim", "") or "")) / len(tt)
                                 if tt else 0) >= MIN_FRAC))
                    bucket = "retrieved_omitted_by_limits"
                    detail = (f"passed retrieval but ranked outside the top "
                              f"{MAX_EXCERPTS} (eligible passers={n_above}) or "
                              f"its {len(desc)}-char description exceeded the "
                              f"{MAX_CHARS}-char window")
                else:
                    bucket = "delivered_not_credited"
                    detail = (f"delivered to the judge as a {len(e1_by_course[c['course_code']])}"
                              f"-char excerpt of a {len(desc)}-char description; "
                              f"classification={j.get('validated_classification','')}")
                row = {
                    "run_id": "run_007_1", "case_id": case["case_id"],
                    "program_id": pid, "onetsoc_code": soc, "task_id": tid,
                    "condition": cond, "course_code": c["course_code"],
                    "requirement_status": c["requirement_status"],
                    "eligible_condition_c": c["eligible_condition_c"],
                    "retrieval_passes": "Y" if passes else "N",
                    "overlap_terms": len(ov), "overlap_fraction": round(frac, 4),
                    "delivered_in_E1": "Y" if in_e1 else "N",
                    "E1_excerpt_chars": len(e1_by_course.get(c["course_code"], "")),
                    "E2_full_description_chars": len(desc),
                    "attribution": bucket, "attribution_detail": detail,
                }
                audit.append(row)
                # Only genuinely task-relevant evidence is "excluded evidence":
                # the retrieval gate is allowed to drop a course that shares
                # fewer than two content terms with the task.
                if cond == "C" and bucket in ("extracted_not_retrieved",
                              "retrieved_omitted_by_limits") and len(ov) >= MIN_TERMS:
                    excluded.append({**row, "E2_full_description": desc,
                                     "E2_overlap_tokens": "|".join(ov)})

            # --- historical evidence trace (Phase 3 items 1-14)
            trace.append({
                "run_id": "run_007_1", "case_id": case["case_id"],
                "diagnostic_group": case["diagnostic_group"],
                "program_id": pid,
                "coci_control_number": (panels.get((pid, soc), {}) or {}).get("coci_control_number", ""),
                "institution": (panels.get((pid, soc), {}) or {}).get("institution", ""),
                "onetsoc_code": soc,
                "occupation_title": (panels.get((pid, soc), {}) or {}).get("title", ""),
                "occupation_summary": (occs.get((pid, soc), {}) or {}).get("occupation_summary", ""),
                "task_id": tid, "task_text": d["task_text"],
                "task_importance": d["importance"],
                "program_plos": " || ".join(f"{r['objective_id']}: {r['text']}"
                                            for r in plos.get(pid, [])),
                "program_description": (descs.get(pid, {}) or {}).get("text", ""),
                "eligible_all_pathway_courses": "|".join(c["course_code"] for c in elig),
                "n_eligible_courses": len(elig),
                "course_descriptions_available": "yes" if elig else "no_verified_source",
                "course_learning_outcomes": "not_provided_in_source",
                "E1_n_excerpts": len(e1),
                "E1_courses": "|".join(sorted(e1_by_course)),
                "E1_excerpts_json": json.dumps(e1, ensure_ascii=False),
                "E2_n_courses": len(e2),
                "E2_relevance_json": json.dumps(e2, ensure_ascii=False),
                "condition": cond,
                "historical_classification": j.get("validated_classification", ""),
                "historical_credit": j.get("credit", ""),
                "historical_rationale": j.get("explanation", ""),
                "historical_evidence_source": j.get("evidence_source", ""),
                "historical_supporting_ids": j.get("supporting_plo_ids", ""),
                "historical_course_codes": j.get("course_codes", ""),
                "historical_quote": j.get("evidence_quote", ""),
                "judge_saw_course_evidence": "Y" if e1 else ("N" if cond == "C" else "n/a"),
            })

            # --- packet record for downstream judging (R1/R2/R3)
            packets.append({
                "run_id": "run_007_1", "case_id": case["case_id"],
                "program_id": pid, "onetsoc_code": soc, "task_id": tid,
                "condition": cond,
                "E1_excerpts": e1,
                "E1_user_text_sha256": (hashlib.sha256(user_text.encode("utf-8")).hexdigest()
                                        if user_text else ""),
                "E2_courses": e2,
                "historical_packet_path": str(pk_path.relative_to(ROOT)),
            })

    wrcsv(OUT / "historical_evidence_trace.csv", trace)
    wrcsv(OUT / "course_evidence_retrieval_audit.csv", audit)
    wrcsv(OUT / "excluded_relevant_evidence.csv", excluded)
    with (OUT / "evidence_packets_by_condition.jsonl").open("w", encoding="utf-8") as fh:
        for p in packets:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")

    from collections import Counter
    print(f"historical_evidence_trace.csv      {len(trace)} rows")
    print(f"course_evidence_retrieval_audit    {len(audit)} rows")
    print(f"excluded_relevant_evidence.csv     {len(excluded)} rows")
    print(f"evidence_packets_by_condition      {len(packets)} records")
    print("\nattribution distribution (condition C rows only):")
    for k, v in sorted(Counter(r["attribution"] for r in audit
                               if r["condition"] == "C").items()):
        print(f"   {k:34s} {v}")
    print("\ncondition C: cases where the judge saw NO course evidence")
    for t in trace:
        if t["condition"] == "C" and int(t["E1_n_excerpts"]) == 0:
            print(f'   {t["case_id"]:8s} {t["onetsoc_code"]} T{t["task_id"]:>5} '
                  f'eligible={t["n_eligible_courses"]} | '
                  f'{t["historical_classification"]}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
