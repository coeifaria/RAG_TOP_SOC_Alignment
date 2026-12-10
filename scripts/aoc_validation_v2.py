#!/usr/bin/env python
"""Versioned AOC Validator v2 (deterministic, pure, zero API).

Wraps `scripts/65_round63_evaluate.py::apply_validation` so `v1_saved`
reproduces the Round 6.3 validator byte-for-byte, and adds variants:
  - v1_saved : exact Round 6.3 apply_validation behavior
  - V1       : fixes cross_domain_transfer="yes" blocking valid partial
               matches with object_alignment="meaningful_subcomponent"
  - V2       : tightens positive matches deterministically using returned
               Stage-1/Stage-2 fields only (rules a -> b -> c)
  - V1V2     : applies V1 first, then V2 on the resulting label/credit
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

CREDIT = {
    "direct": 1.0,
    "partial": 0.5,
    "supporting_knowledge": 0.0,
    "topical_similarity": 0.0,
    "none": 0.0,
    "uncertain": 0.0,
}
POSITIVE = {"direct", "partial"}
VALID_VARIANTS = ("v1_saved", "V1", "V2", "V1V2")

KNOWLEDGE_VERB_REGEX_STR = (
    r"^\s*(demonstrate (an )?(knowledge|understanding)|understand|"
    r"knowledge of|describe|explain|recognize|be familiar)"
)
KNOWLEDGE_VERB_RE = re.compile(KNOWLEDGE_VERB_REGEX_STR, re.IGNORECASE)

_AOC63_MOD = None


def _get_aoc63():
    global _AOC63_MOD
    if _AOC63_MOD is None:
        spec = importlib.util.spec_from_file_location(
            "aoc63_v1", SCRIPTS / "65_round63_evaluate.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _AOC63_MOD = mod
    return _AOC63_MOD


def compute_v1_reasons(proposed: str, s1: dict, s2: dict) -> list[str]:
    """Return the exact v1 conflict reason list from 65_round63_evaluate.apply_validation."""
    aoc63 = _get_aoc63()
    validated, credit, status = aoc63.apply_validation(proposed, s1, s2)
    prefix = "stage_conflict_routed_to_review:"
    if status.startswith(prefix):
        return status[len(prefix):].split("|")
    return []


def parse_pipe_list(val) -> list[str]:
    if val is None:
        return []
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return []
    return [x.strip() for x in s.split("|") if x.strip()]


def rebuild_s1_s2_from_row(row: dict) -> tuple[str, dict, dict]:
    """Rebuild (proposed, s1, s2) deterministically from a saved CSV row."""
    def clean(v) -> str:
        if v is None:
            return ""
        s = str(v)
        return "" if s.lower() == "nan" else s

    proposed = clean(row.get("proposed_classification")).strip()
    req_raw = clean(row.get("essential_requirements_json")).strip() or "[]"
    s1 = {
        "evidence_specificity": clean(row.get("evidence_specificity")).strip(),
        "essential_requirements": json.loads(req_raw),
        "plo_action": clean(row.get("plo_action")),
        "plo_object": clean(row.get("plo_object")),
    }
    s2 = {
        "principal_action_alignment": clean(row.get("principal_action_alignment")).strip(),
        "object_alignment": clean(row.get("object_alignment")).strip(),
        "context_alignment": clean(row.get("context_alignment")).strip(),
        "cross_domain_transfer": clean(row.get("cross_domain_transfer")).strip(),
        "essential_requirements_supported": parse_pipe_list(
            row.get("essential_requirements_supported")
        ),
        "essential_requirements_missing": parse_pipe_list(
            row.get("essential_requirements_missing")
        ),
    }
    return proposed, s1, s2


def apply_validation_v2_detailed(
    proposed: str, s1: dict, s2: dict, variant: str
) -> dict:
    """Apply validator variant and return full trace dict."""
    if variant not in VALID_VARIANTS:
        raise ValueError(f"Unknown variant {variant!r}; expected one of {VALID_VARIANTS}")

    aoc63 = _get_aoc63()
    v1_val, v1_cred, v1_status = aoc63.apply_validation(proposed, s1, s2)
    v1_reasons = compute_v1_reasons(proposed, s1, s2)

    if variant == "v1_saved":
        return {
            "validated": v1_val,
            "credit": float(v1_cred),
            "status": v1_status,
            "v1_reasons": v1_reasons,
            "rules_fired": [],
            "unknown_kinds": [],
        }

    # Step 1: V1 restoration if requested (V1 or V1V2)
    cur_val = v1_val
    cur_cred = float(v1_cred)
    cur_status = v1_status
    rules_fired: list[str] = []

    if variant in ("V1", "V1V2"):
        if (
            proposed == "partial"
            and v1_reasons == ["cross_domain_transfer_without_object_match"]
            and s2.get("object_alignment") == "meaningful_subcomponent"
        ):
            cur_val = "partial"
            cur_cred = 0.5
            cur_status = "auto_validated:v1_subcomponent_transfer_restored"
            rules_fired.append("v1_subcomponent_transfer_restored")

    if variant == "V1":
        return {
            "validated": cur_val,
            "credit": cur_cred,
            "status": cur_status,
            "v1_reasons": v1_reasons,
            "rules_fired": rules_fired,
            "unknown_kinds": [],
        }

    # Step 2: V2 deterministic tightening (for variant in {"V2", "V1V2"})
    known_kinds = set(aoc63.REQ_KINDS)
    reqs_by_id: dict[str, str] = {}
    unknown_kinds: list[str] = []
    for req in (s1.get("essential_requirements") or []):
        if not isinstance(req, dict):
            continue
        rid = str(req.get("id", ""))
        kind = str(req.get("kind", "") or "")
        if kind and kind not in known_kinds:
            unknown_kinds.append(kind)
        reqs_by_id[rid] = kind

    sup = [str(x) for x in (s2.get("essential_requirements_supported") or [])]
    mis = [str(x) for x in (s2.get("essential_requirements_missing") or [])]

    v2_fired: list[str] = []
    if cur_val in POSITIVE:
        # Rule a: no_mandatory_action_supported
        has_mandatory_action = any(
            reqs_by_id.get(rid) == "mandatory_action" for rid in sup
        )
        if not has_mandatory_action:
            cur_val = "uncertain"
            cur_cred = 0.0
            v2_fired.append("no_mandatory_action_supported")

        # Rule b: knowledge_verb_plo_action (evaluated if still positive)
        if cur_val in POSITIVE and KNOWLEDGE_VERB_RE.match(s1.get("plo_action") or ""):
            cur_val = "uncertain"
            cur_cred = 0.0
            v2_fired.append("knowledge_verb_plo_action")

        # Rule c: direct_missing_mandatory (evaluated if still positive and direct)
        if cur_val == "direct":
            has_missing_mandatory = any(
                reqs_by_id.get(rid, "").startswith("mandatory_")
                and reqs_by_id.get(rid, "") in known_kinds
                for rid in mis
            )
            if has_missing_mandatory:
                cur_val = "partial"
                cur_cred = 0.5
                v2_fired.append("direct_missing_mandatory")

    all_rules = rules_fired + v2_fired
    # Compose status string preserving exact required tags
    status_parts = []
    if v2_fired == ["direct_missing_mandatory"] and not rules_fired:
        status_parts.append("direct_capped_to_partial:missing_mandatory")
    elif v2_fired:
        tags = []
        for rname in v2_fired:
            if rname == "direct_missing_mandatory":
                tags.append("direct_capped_to_partial:missing_mandatory")
            else:
                tags.append(rname)
        if rules_fired:
            status_parts.append("+".join(rules_fired + tags))
        else:
            status_parts.append("v2_tightened:" + "|".join(tags))
    else:
        status_parts.append(cur_status)

    for uk in sorted(set(unknown_kinds)):
        status_parts.append(f"kind_unknown:{uk}")

    return {
        "validated": cur_val,
        "credit": cur_cred,
        "status": "; ".join(status_parts),
        "v1_reasons": v1_reasons,
        "rules_fired": all_rules,
        "unknown_kinds": sorted(set(unknown_kinds)),
    }


def apply_validation_v2(
    proposed: str, s1: dict, s2: dict, variant: str
) -> tuple[str, float, str]:
    """Public API: apply_validation_v2(proposed, s1, s2, variant) -> (validated, credit, status)."""
    res = apply_validation_v2_detailed(proposed, s1, s2, variant)
    return res["validated"], res["credit"], res["status"]
