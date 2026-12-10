"""Deterministic, offline Round 7 helpers. No API or credential access."""
from __future__ import annotations
import re

CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}

def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()

def adapt_aoc_plos(program_id, legacy_id, profile, plo_rows):
    """Adapt a single program's prepared PLOs to the frozen R6.3 builder schema."""
    required = ("program_title", "award", "major_code", "control_number")
    missing = [k for k in required if not profile.get(k)]
    if missing:
        raise ValueError(f"program profile missing {missing}")
    rows = []
    for row in plo_rows:
        if row.get("program_id") != program_id:
            continue
        rows.append({
            "program_id": legacy_id,
            "program_title": profile["program_title"],
            "award": profile["award"],
            "major_code": profile["major_code"],
            "coci_control_number": profile["control_number"],
            "objective_id": row["objective_id"],
            "objective_number": row["objective_number"],
            "text": row["text"],
        })
    if not rows:
        raise ValueError(f"no PLO rows for {program_id}")
    return rows

def reuse_matching_pairs(program_id, legacy_id, current_plos, historical_plos,
                         historical_rows, tasks_by_soc, panel_socs, *,
                         packet_compatible_socs, model, prompt_version,
                         temperature):
    """Return only complete, packet-compatible historical SOC task rows."""
    cur = {(r["objective_id"], norm(r["text"])) for r in current_plos
           if r.get("program_id") == program_id}
    old = {(r["objective_id"], norm(r["text"])) for r in historical_plos
           if r.get("program_id") == legacy_id}
    if cur != old:
        return []
    output = []
    for soc in panel_socs:
        if soc not in packet_compatible_socs:
            continue
        rows = [r for r in historical_rows if r.get("program_id") == legacy_id
                and r.get("onetsoc_code") == soc and r.get("draw") == "1"
                and r.get("mode", "main") == "main"]
        want = {str(t["task_id"]): t for t in tasks_by_soc.get(soc, [])}
        if not want or {str(r["task_id"]) for r in rows} != set(want):
            continue
        okay = True
        for row in rows:
            task = want[str(row["task_id"])]
            if (norm(row["task_text"]) != norm(task["task_text"])
                    or abs(float(row["task_importance"]) - float(task["importance"])) > 1e-9
                    or row.get("model") != model
                    or row.get("prompt_version") != prompt_version
                    or abs(float(row.get("temperature") or 0) - temperature) > 1e-9):
                okay = False
                break
        if not okay:
            continue
        for row in rows:
            item = dict(row)
            item["program_id"] = program_id
            item["condition"] = "A"
            item["reuse_source"] = "historical_verified_packet_and_complete_denominator"
            output.append(item)
    return output

def select_course_excerpts(task_text, courses, *, max_excerpts=2, max_chars=500,
                           min_overlap_terms=2, min_token_fraction=0.15):
    """Select deterministic bounded excerpts from required-all-pathways prose."""
    stop = {"about", "after", "also", "and", "are", "for", "from", "into", "that",
            "the", "their", "then", "this", "through", "with", "will", "when", "which"}
    def tokens(text):
        return {x for x in re.findall(r"[a-z0-9]+", norm(text).lower())
                if len(x) >= 4 and x not in stop}
    tt = tokens(task_text)
    if not tt:
        return []
    scored = []
    for course in courses:
        if course.get("requirement_status") != "required_all_pathways":
            continue
        desc = course.get("description_verbatim", "")
        ov = tt & tokens(desc)
        frac = len(ov) / len(tt)
        if len(ov) >= min_overlap_terms and frac >= min_token_fraction:
            scored.append((-frac, course["course_code"], sorted(ov), desc))
    scored.sort()
    out = []
    for negfrac, code, overlaps, desc in scored[:max_excerpts]:
        low = desc.lower()
        positions = [low.find(tok) for tok in overlaps if low.find(tok) >= 0]
        pos = min(positions) if positions else 0
        start = max(0, pos - max_chars // 2)
        end = min(len(desc), start + max_chars)
        if start and (sp := desc.find(" ", start, end)) >= 0:
            start = sp + 1
        if end < len(desc) and (sp := desc.rfind(" ", start, end)) > start:
            end = sp
        excerpt = desc[start:end].strip()
        if excerpt and len(excerpt) <= max_chars and excerpt in desc:
            out.append({"course_code": code, "excerpt": excerpt,
                        "score": round(-negfrac, 4), "overlap_tokens": overlaps})
    return out

def compute_task_coverage(denominator, judgments):
    by_id = {str(r["task_id"]): r for r in judgments}
    want = {str(r["task_id"]): r for r in denominator}
    if len(by_id) != len(judgments) or set(by_id) != set(want):
        raise ValueError("judgments must exactly cover the fixed Task denominator")
    total_w = sum(float(r["importance"]) for r in want.values())
    if not want or total_w <= 0:
        raise ValueError("Task denominator must be nonempty with positive importance")
    for task_id, row in by_id.items():
        label = row["validated_classification"]
        if label not in CREDIT or abs(float(row["credit"]) - CREDIT[label]) > 1e-9:
            raise ValueError(f"classification/credit mismatch for Task {task_id}")
    weighted = sum(float(want[k]["importance"]) * float(by_id[k]["credit"])
                   for k in want) / total_w
    unweighted = sum(float(r["credit"]) for r in by_id.values()) / len(want)
    return {"n_tasks": len(want), "sum_importance": total_w,
            "weighted_task_coverage": weighted,
            "unweighted_task_coverage": unweighted}

def check_budget(base_spend, estimate, round_cap, project_cap):
    if base_spend + estimate > project_cap:
        raise RuntimeError(f"project cap exceeded: {base_spend + estimate:.6f} > {project_cap:.6f}")
    if estimate > round_cap:
        raise RuntimeError(f"Round cap exceeded: {estimate:.6f} > {round_cap:.6f}")
    return None

def normalize_labels(parsed, aoc_module, program_id, soc, denominator,
                     current_plos, condition, course_sources=None,
                     legacy_program_id=None):
    """Run the frozen R6.3 structural/matrix gates, with tier-aware quotes.

    `current_plos` maps objective ID to verbatim text. Course citation metadata
    is validated separately because the canonical validator is intentionally
    PLO-only; it is never relaxed for Conditions A or B.
    """
    courses = course_sources or {}
    legacy_program_id = legacy_program_id or program_id
    items = parsed.get("items")
    if not isinstance(items, list):
        raise ValueError("items is not a list")
    expected = {str(t["task_id"]) for t in denominator}
    got = [str(i.get("item_id")) for i in items]
    if set(got) != expected or len(got) != len(expected):
        raise ValueError("Task IDs do not exactly match the fixed denominator")
    for item in items:
        s1, s2 = item.get("stage1"), item.get("stage2")
        if not isinstance(s1, dict) or not isinstance(s2, dict):
            raise ValueError(f"AOC stages missing for Task {item.get('item_id')}")
        proposed = s2.get("proposed_classification")
        source = s1.get("evidence_source")
        quote = norm(s1.get("evidence_quote", ""))
        ids = s1.get("supporting_plo_ids") or []
        codes = s1.get("course_codes") or []
        if proposed in {"direct", "partial"}:
            if source == "plo" and condition in {"A", "B", "C"}:
                if not quote or not ids or any(i not in current_plos for i in ids):
                    raise ValueError(f"PLO evidence IDs/quote invalid for {item.get('item_id')}")
                if not any(norm(quote) in norm(current_plos[i]) for i in ids):
                    raise ValueError(f"PLO quote is not verbatim for {item.get('item_id')}")
            elif source == "required_course" and condition == "C":
                if not quote or not codes or any(c not in courses for c in codes):
                    raise ValueError(f"course evidence IDs/quote invalid for {item.get('item_id')}")
                if not any(norm(quote) in norm(courses[c]) for c in codes):
                    raise ValueError(f"course quote is not verbatim for {item.get('item_id')}")
            else:
                raise ValueError(f"evidence tier {source!r} cannot create Task credit in {condition}")
        if condition in {"A", "B"} and (source == "required_course" or codes):
            raise ValueError(f"course evidence prohibited in Condition {condition}")
        if condition == "B" and source == "program_description":
            raise ValueError("program description is context only in Condition B")

        # Run the frozen Round 6.3 structural/schema validator. Course-only
        # evidence is validated separately above, so mask its PLO-only
        # evidence fields in this temporary validator projection only.
        check_item = {"item_type": "task", "item_id": str(item.get("item_id")),
                      "stage1": dict(s1), "stage2": dict(s2)}
        if proposed in {"direct", "partial"} and source == "required_course":
            check_item["stage2"]["proposed_classification"] = "supporting_knowledge"
            check_item["stage1"]["evidence_quote"] = ""
            check_item["stage1"]["supporting_plo_ids"] = []
        canonical_plos = [{"program_id": legacy_program_id,
                           "objective_id": key, "text": value}
                          for key, value in current_plos.items()]
        errors = aoc_module.validate(
            {"program_id": legacy_program_id, "soc": soc,
             "items": [check_item]}, legacy_program_id, soc,
            [{"task_id": str(item.get("item_id"))}], canonical_plos)
        if errors:
            raise ValueError(f"Round 6.3 validation failed for Task {item.get('item_id')}: {errors[0]}")
        # A deliberate downgrade to uncertain is valid output, not a schema failure.
        validated, credit, status = aoc_module.apply_validation(proposed, s1, s2)
        item["proposed_classification"] = proposed
        item["validated_classification"] = validated
        item["credit"] = credit
        item["validation_status"] = status
    return items
