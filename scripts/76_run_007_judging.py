#!/usr/bin/env python
"""Offline-first, resumable Round 7 task judging runner.

Default invocation and --dry-run build auditable request packets/plans and make
no network requests. Use --execute only to send one explicit chat request per
pending condition/program/SOC and one separate relevance request per
program/SOC. The Round 6.3 AOC rubric is loaded directly from the frozen source.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "outputs" / "run_007"
LEDGER = ROOT / "cache" / "api_usage.jsonl"
RUN = "run_007_judging"
CHAT_MODEL = "openai/gpt-6-luna"
PROMPT_VERSION = "r7_task_aoc_1.0"
RUBRIC_VERSION = "pca_aoc_v1.0"
ROUND_CAP_USD = None
PROJECT_CAP_USD = None
GENERATION = {"temperature": 0.0, "max_tokens": 24000, "response_format": "json_object"}
# The frozen Round 6.3 JSON schema literally reads `"program_id": "<EH|PCA>"`,
# so a model asked for a *Reedley* packet may echo either placeholder token
# instead of the Round 7 program id. Identity is pinned by the exact SOC (one
# packet per program/SOC), so those schema tokens are accepted as formatting
# variants only -- the stored row still takes its program_id from the packet we
# sent, never from the response.
SCHEMA_PROGRAM_TOKENS = {"EH", "PCA"}
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}
RELEVANCE_LEVELS = {"high_relevance", "moderate_relevance", "low_relevance",
                    "not_relevant", "uncertain"}
USAGE_FIELDS = ["run", "ts", "endpoint", "model", "provider", "response_id",
                "prompt_tokens", "completion_tokens", "reasoning_tokens", "cost_usd",
                "latency_s", "cache_hit", "cache_key", "program_id", "onetsoc_code",
                "condition", "request_kind"]
TASK_KEY = ("program_id", "onetsoc_code", "condition", "draw", "task_id")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # Windows can transiently deny replace while an indexer/antivirus has
        # the destination open; a failed bookkeeping write must never abort a
        # paid run.
        last = None
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                last = None
                break
            except PermissionError as exc:
                last = exc
                time.sleep(0.1 * (attempt + 1))
        if last is not None:
            raise last
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_json(path: Path, value: Any) -> None:
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def atomic_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    if fields is None:
        fields = list(dict.fromkeys(k for r in rows for k in r))
    import io
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    atomic_write(path, buffer.getvalue().encode("utf-8"))


def load_module(name: str, path: Path, *, api_stub: bool = False):
    """Load a sibling source file, optionally hiding the network client import.

    The Round 6.3 evaluator imports openrouter_client but only uses its
    constants/builders/validator here. The stub keeps dry-runs dependency-free.
    """
    existed = "openrouter_client" in sys.modules
    old = sys.modules.get("openrouter_client")
    if api_stub and not existed:
        sys.modules["openrouter_client"] = type(sys)("openrouter_client")
    spec = importlib.util.spec_from_file_location(name, path)
    if not spec or not spec.loader:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if api_stub and not existed:
        sys.modules.pop("openrouter_client", None)
    elif api_stub and old is not None:
        sys.modules["openrouter_client"] = old
    return module


def load_aoc():
    return load_module("round63_aoc_for_run7", ROOT / "scripts" / "65_round63_evaluate.py", api_stub=True)


def request_payload(messages: list[dict], model: str = CHAT_MODEL,
                    temperature: float = 0.0, max_tokens: int = 24000,
                    response_format: str | None = "json_object") -> dict:
    payload = {"model": model, "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    if response_format:
        payload["response_format"] = {"type": response_format}
    return payload


def request_cache_key(messages: list[dict], model: str = CHAT_MODEL,
                      temperature: float = 0.0, max_tokens: int = 24000,
                      response_format: str | None = "json_object",
                      cache_salt: str = "") -> str:
    blob = json.dumps(request_payload(messages, model, temperature, max_tokens,
                                      response_format), sort_keys=True) + "\0" + cache_salt
    return sha256_text(blob)


def load_inputs(out: Path) -> dict:
    required = ["program_profiles.csv", "program_learning_objectives.csv",
                "program_descriptions.csv", "program_requirements.csv",
                "course_evidence.csv", "fixed_soc_panels.csv",
                "task_denominators.csv", "occupation_summaries.csv"]
    source_dir = out if all((out / name).is_file() for name in required) else DEFAULT_OUT
    missing = [str(source_dir / name) for name in required if not (source_dir / name).is_file()]
    if missing:
        raise FileNotFoundError("Round 7 prepared inputs missing: " + "; ".join(missing))
    cfg = json.loads((ROOT / "config_run_007.json").read_text(encoding="utf-8"))
    profiles = {r["program_id"]: r for r in read_csv(source_dir / "program_profiles.csv")}
    plos: dict[str, list[dict]] = defaultdict(list)
    for row in read_csv(source_dir / "program_learning_objectives.csv"):
        plos[row["program_id"]].append(row)
    descriptions = {r["program_id"]: r for r in read_csv(source_dir / "program_descriptions.csv")}
    requirements: dict[str, list[dict]] = defaultdict(list)
    for row in read_csv(source_dir / "program_requirements.csv"):
        requirements[row["program_id"]].append(row)
    courses: dict[str, list[dict]] = defaultdict(list)
    for row in read_csv(source_dir / "course_evidence.csv"):
        if (row.get("requirement_status") == "required_all_pathways"
                and row.get("eligible_condition_c") == "Y"
                and row.get("description_verbatim", "").strip()
                and row.get("course_code", "").strip()
                and row.get("source", "").strip()):
            courses[row["program_id"]].append(row)
    panels: dict[str, list[dict]] = defaultdict(list)
    for row in read_csv(source_dir / "fixed_soc_panels.csv"):
        if row.get("frozen_before_judging") != "Y":
            raise ValueError(f"Panel row not frozen: {row}")
        panels[row["program_id"]].append(row)
    for pid in panels:
        panels[pid].sort(key=lambda r: int(r["panel_rank"]))
    tasks: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for row in read_csv(source_dir / "task_denominators.csv"):
        if row.get("eligible") != "Y":
            raise ValueError(f"ineligible task in denominator file: {row}")
        row["importance"] = float(row["importance"])
        tasks[row["program_id"]][row["onetsoc_code"]].append(row)
    for pid in tasks:
        for soc in tasks[pid]:
            tasks[pid][soc].sort(key=lambda r: (-float(r["importance"]), str(r["task_id"])))
    occupations = {(r["program_id"], r["onetsoc_code"]): r
                   for r in read_csv(source_dir / "occupation_summaries.csv")}
    return {"cfg": cfg, "source_dir": source_dir, "profiles": profiles, "plos": plos,
            "descriptions": descriptions, "requirements": requirements,
            "courses": courses, "panels": panels, "tasks": tasks,
            "occupations": occupations}


def _legacy_program_id(pid: str) -> str:
    return {"MADERA_43705": "PCA", "CLOVIS_37286": "CLOVIS_37286",
            "REEDLEY_19456": "REEDLEY_19456"}.get(pid, pid)


def _legacy_profile(pid: str, profile: dict) -> dict:
    """Use historically saved Round 6.3 header values when reconstructing A."""
    item = dict(profile)
    # Old PCA/Round 6.3 prompt used this short award label; COCI's detailed
    # award string is not allowed to create a cache-key false positive.
    if pid == "MADERA_43705":
        item["award"] = "Certificate of Achievement"
    return item


def reusable_historical_rows(program_id: str, legacy_id: str,
                             current_plos: list[dict], historical_plos: list[dict],
                             historical_rows: list[dict], tasks_by_soc: dict,
                             panel_socs: list[str], packet_keys: dict[str, str],
                             cache_dir: Path) -> list[dict]:
    """Small strict reuse gate, independently testable without source files."""
    import run_007_core as core
    current = {(r["objective_id"], core.norm(r["text"])) for r in current_plos
               if r.get("program_id") == program_id}
    old = {(r["objective_id"], core.norm(r["text"])) for r in historical_plos
           if r.get("program_id") == legacy_id}
    if current != old:
        return []
    out = []
    for soc in panel_socs:
        key = packet_keys.get(soc)
        if not key or not (cache_dir / f"{key}.json").is_file():
            continue
        rows = [r for r in historical_rows if r.get("program_id") == legacy_id
                and r.get("onetsoc_code") == soc and r.get("draw") == "1"
                and r.get("mode", "main") == "main"]
        want = {str(r["task_id"]): r for r in tasks_by_soc.get(soc, [])}
        if not rows or {str(r["task_id"]) for r in rows} != set(want) or len(rows) != len(want):
            continue
        if any(norm(r.get("task_text")) != norm(want[str(r["task_id"])]["task_text"])
               or abs(float(r.get("task_importance") or 0) - float(want[str(r["task_id"])]["importance"])) > 1e-9
               or r.get("model") != CHAT_MODEL or r.get("prompt_version") != RUBRIC_VERSION
               or float(r.get("temperature") or 0) != 0.0 for r in rows):
            continue
        for row in rows:
            q = dict(row)
            q.update({"program_id": program_id, "condition": "A",
                      "reuse_source": "verified_historical_packet_and_complete_denominator",
                      "packet_sha256": key, "response_cache_key": key})
            out.append(q)
    return out


def _aoc_plos(pid: str, legacy_id: str, profile: dict, plo_rows: list[dict]) -> list[dict]:
    import run_007_core as core
    return core.adapt_aoc_plos(pid, legacy_id, _legacy_profile(pid, profile), plo_rows)


def task_messages(aoc, pid: str, soc: str, title: str, description: str,
                  summary: str, tasks: list[dict], plos: dict[str, list[dict]],
                  course_pool: list[dict], condition: str) -> tuple[list[dict], dict[str, list[dict]]]:
    """Build one program/SOC/condition AOC packet and item-bounded course extracts."""
    import run_007_core as core
    legacy = _legacy_program_id(pid)
    # Prepared PLO rows don't always carry header fields; use verified profile
    # values in their adapted form (legacy award string on Madera).
    profile_row = CURRENT_PROFILES[pid]
    adapted = _aoc_plos(pid, legacy, profile_row, plos[pid])
    msgs = [dict(m) for m in aoc.build_messages(legacy, soc, title, summary, tasks, adapted)]
    excerpts_by_task: dict[str, list[dict]] = {}
    base_user = msgs[-1]["content"]
    if condition == "A":
        # This is byte-identical to the frozen Round 6.3 prompt if no source or
        # protocol has changed. Only PLOs are competency evidence.
        return msgs, excerpts_by_task
    if condition == "B":
        # Preserve the exact R6.3 task/rubric packet as one message, and attach
        # the official program description only as a separately labelled
        # context message; its content is prohibited from earning Task credit.
        msgs[-1]["content"] = msgs[-1]["content"] + "\n\n" + (
            "CONDITION B — OFFICIAL PROGRAM DESCRIPTION IS CONTEXT ONLY, NEVER TASK EVIDENCE. "
            "Do not award Task credit from it; every positive match requires an exact quote "
            "from a cited program learning outcome.\nOFFICIAL PROGRAM DESCRIPTION (context only):\n" + description)
        return msgs, excerpts_by_task
    if condition != "C":
        raise ValueError(f"unknown task condition {condition}")
    addition = ("\n\nCONDITION C — OFFICIAL PROGRAM DESCRIPTION IS CONTEXT ONLY, NEVER TASK EVIDENCE. "
                "Verified required-all-pathways course descriptions below are additional eligible "
                "competency sources. Apply the unchanged Round 6.3 action/object/context standard; "
                "a positive based on a course must cite its exact course code and an exact quote "
                "from the supplied excerpt. Course titles are not evidence. The Task must represent "
                "documented action-level competency, not knowledge alone. For each Task, include "
                "stage1.evidence_source as plo|required_course|none and stage1.course_codes as an array "
                "of eligible supplied course codes; use required_course only when the exact quote comes "
                "from that Task's excerpt, and do not claim PLO IDs for course-only evidence. PLO-based "
                "positives must set evidence_source=plo and cite the exact PLO quote/ID. Zero-credit rows "
                "may set evidence_source=none.\nOFFICIAL PROGRAM DESCRIPTION (context only):\n" + description)
    for task in tasks:
        selected = core.select_course_excerpts(task["task_text"], course_pool,
            max_excerpts=2, max_chars=500, min_overlap_terms=2, min_token_fraction=0.15)
        excerpts_by_task[str(task["task_id"])] = selected
    addition += "\n\nTASK-SPECIFIC VERIFIED COURSE DESCRIPTION EXCERPTS (course code + excerpt only; title omitted):"
    for task in tasks:
        tid = str(task["task_id"])
        selected = excerpts_by_task[tid]
        if not selected:
            addition += f"\nTask {tid}: no deterministic eligible excerpt selected."
            continue
        addition += f"\nTask {tid}:"
        for excerpt in selected:
            addition += f"\n[{excerpt['course_code']}] {excerpt['excerpt']}"
    msgs[-1]["content"] = msgs[-1]["content"] + "\n" + addition
    return msgs, excerpts_by_task


# Set by load_inputs before packet building; avoids threading profile through
# the frozen Round 6.3 helper signature.
CURRENT_PROFILES: dict[str, dict] = {}


def relevance_messages(pid: str, soc: str, title: str, summary: str,
                       description: str, plos: list[dict], profile: dict) -> list[dict]:
    objective_block = "\n".join(f"{r['objective_id']}: {r['text']}" for r in plos)
    user = "\n\n".join([
        f"Program: {profile['program_title']} ({profile['major_code']}, COCI {profile['control_number']})",
        "Official program description (context about intended purpose; not Task evidence):\n" + description,
        "Program learning outcomes (verbatim):\n" + objective_block,
        f"O*NET-SOC {soc} — {title}",
        "Official O*NET occupation summary (context):\n" + summary,
        "Judge whether this occupation is substantively relevant to the program's documented educational/career purpose. This is a distinct occupational-relevance measure, not Task Coverage, not a normal retrieval candidate filter, and not graduate competency or license attainment.",
        "Return one JSON object with program_id, soc, relevance_classification (high_relevance | moderate_relevance | low_relevance | not_relevant | uncertain), source_ids, evidence_quote (exact verbatim quote from a cited program source), rationale, and relevance_gap.",
        f"Required identifiers: program_id={pid}; soc={soc}. Source IDs may be a supplied objective_id or program_description."])
    system = "Assess occupational relevance conservatively from only supplied program source evidence. Never fabricate identifiers or quotations. Negative-control SOCs remain included and must not be removed or promoted into retrieval candidates."
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def validate_relevance(parsed: dict, pid: str, soc: str, profile: dict,
                       description: str, plos: list[dict]) -> list[str]:
    errors = []
    if parsed.get("program_id") != pid or parsed.get("soc") != soc:
        errors.append("program/SOC mismatch")
    if parsed.get("relevance_classification") not in RELEVANCE_LEVELS:
        errors.append("invalid relevance_classification")
    for field in ("rationale", "relevance_gap"):
        if not str(parsed.get(field) or "").strip():
            errors.append(f"{field} missing")
    ids = parsed.get("source_ids")
    if not isinstance(ids, list) or not ids:
        errors.append("source_ids missing")
        ids = []
    source_map = {r["objective_id"]: r["text"] for r in plos}
    source_map["program_description"] = description
    quote = norm(parsed.get("evidence_quote"))
    if not quote or not ids or any(i not in source_map for i in ids):
        errors.append("quote or cited source id invalid")
    elif not any(quote in norm(source_map[i]) for i in ids):
        errors.append("evidence_quote is not verbatim from cited program source")
    return errors


def validate_task(aoc, parsed: dict, pid: str, soc: str, tasks: list[dict],
                  plos: list[dict], excerpts_by_task: dict[str, list[dict]],
                  condition: str) -> list[dict]:
    import run_007_core as core
    normalize_requirement_kinds(parsed)
    responded = norm(parsed.get("program_id"))
    allowed_ids = {_legacy_program_id(pid)} | SCHEMA_PROGRAM_TOKENS
    if parsed.get("soc") != soc:
        raise ValueError("program/SOC mismatch")
    if responded not in allowed_ids:
        raise ValueError("program/SOC mismatch")
    for item in parsed.get("items") or []:
        if isinstance(item, dict):
            item["responded_program_id"] = responded
    expected = {str(r["task_id"]) for r in tasks}
    items = parsed.get("items")
    if not isinstance(items, list):
        raise ValueError("items is not a list")
    got = [str(x.get("item_id")) for x in items]
    if len(got) != len(expected) or set(got) != expected:
        raise ValueError("response is not the exact complete fixed Task denominator")
    pmap = {r["objective_id"]: r["text"] for r in plos}
    course_sources: dict[str, str] = {}
    for per_task in excerpts_by_task.values():
        for excerpt in per_task:
            course_sources[excerpt["course_code"]] = excerpt["excerpt"]
    # Check evidence source tier first; then use the canonical R6.3 validator
    # and matrix conflict gate. Course-only positives are masked only in its
    # temporary PLO-only structural projection by run_007_core.normalize_labels.
    for item in items:
        s1 = item.get("stage1") or {}
        s2 = item.get("stage2") or {}
        label = s2.get("proposed_classification")
        if label not in CREDIT:
            raise ValueError(f"invalid Task classification for {item.get('item_id')}")
        for field in ("task_action", "task_object", "task_purpose", "plo_action",
                      "plo_object", "plo_context", "evidence_specificity"):
            if not str(s1.get(field) or "").strip():
                raise ValueError(f"Round 6.3 stage-1 field {field} missing for Task {item.get('item_id')}")
        if not isinstance(s1.get("essential_requirements"), list) or not s1["essential_requirements"]:
            raise ValueError(f"Round 6.3 essential requirements missing for Task {item.get('item_id')}")
        for field in ("principal_action_alignment", "object_alignment", "context_alignment",
                      "cross_domain_transfer", "explanation"):
            if not str(s2.get(field) or "").strip():
                raise ValueError(f"Round 6.3 stage-2 field {field} missing for Task {item.get('item_id')}")
        if not isinstance(s2.get("essential_requirements_supported"), list) or not isinstance(s2.get("essential_requirements_missing"), list):
            raise ValueError(f"Round 6.3 requirement matrix missing for Task {item.get('item_id')}")
        source = s1.get("evidence_source")
        quote = norm(s1.get("evidence_quote"))
        plo_ids = s1.get("supporting_plo_ids") or []
        course_codes = s1.get("course_codes") or []
        tid = str(item.get("item_id"))
        if label in {"direct", "partial"}:
            if not source and condition in {"A", "B"}:
                # The frozen Round 6.3 JSON schema predates the explicit
                # tier field; in A/B its only allowed evidence tier is PLO.
                s1["evidence_source"] = source = "plo"
            elif not source and condition == "C":
                # Condition C uses an explicit tier, but the model sometimes
                # omits it while still citing course codes or PLO ids. Infer
                # the tier from the citations it actually supplied -- never
                # from the program description -- and keep failing if neither
                # citation is present.
                if course_codes:
                    s1["evidence_source"] = source = "required_course"
                elif plo_ids:
                    s1["evidence_source"] = source = "plo"
                else:
                    raise ValueError(
                        f"positive lacks an explicit evidence tier in condition C: {tid}")
            if source == "plo":
                if condition not in {"A", "B", "C"} or not quote or not plo_ids:
                    raise ValueError(f"positive lacks PLO quote/source for Task {tid}")
                if any(x not in pmap for x in plo_ids) or not any(quote in norm(pmap[x]) for x in plo_ids):
                    raise ValueError(f"positive PLO quote/source is not exact for Task {tid}")
                if course_codes:
                    raise ValueError(f"PLO evidence must not carry course citations for Task {tid}")
            elif source == "required_course" and condition == "C":
                eligible = {x["course_code"]: x["excerpt"] for x in excerpts_by_task.get(tid, [])}
                if not quote or not course_codes or any(code not in eligible for code in course_codes):
                    raise ValueError(f"positive course evidence must cite an eligible per-Task course code: {tid}")
                if not any(quote in norm(eligible[code]) for code in course_codes):
                    raise ValueError(f"course quote is not exact in supplied excerpt for Task {tid}")
                if plo_ids:
                    raise ValueError(f"course-only evidence must not claim supporting PLO IDs for Task {tid}")
            else:
                raise ValueError(f"positive evidence tier {source!r} prohibited in condition {condition}")
        elif source == "required_course" and condition != "C":
            raise ValueError(f"course evidence prohibited in condition {condition}")
        elif course_codes and condition != "C":
            raise ValueError(f"course citations prohibited in condition {condition}")
    items = core.normalize_labels(parsed, aoc, pid, soc, tasks, pmap,
                                  condition, course_sources=course_sources,
                                  legacy_program_id=_legacy_program_id(pid))
    for item in items:
        source = item["stage1"].get("evidence_source")
        if item.get("validated_classification") not in CREDIT:
            raise ValueError("R6.3 validator produced an invalid label")
        # Revalidate the exact course citation after deterministic credit gate.
        if item["validated_classification"] in {"direct", "partial"} and source == "required_course":
            tid = str(item["item_id"])
            if not any(norm(item["stage1"].get("evidence_quote")) in norm(x["excerpt"])
                       and x["course_code"] in (item["stage1"].get("course_codes") or [])
                       for x in excerpts_by_task.get(tid, [])):
                raise ValueError(f"course attribution failed for Task {tid}")
    # Success must be falsy: call_one() treats a non-empty return as a list of
    # validation errors (the same contract validate_relevance() follows). The
    # normalized items are mutated in place on parsed["items"] for task_row().
    return []


def normalize_requirement_kinds(parsed: dict) -> None:
    """Project invented `essential_requirements[].kind` values onto the frozen
    Round 6.3 enum.

    The kind is only membership-checked by scripts/65_round63_evaluate.py and
    is never read by the credit gate (`apply_validation` scores the action /
    object / context alignment matrix and the supported/missing requirement
    ids), so this substitution cannot change any label or credit. The model's
    original wording is preserved on the item for audit instead of being
    silently dropped.
    """
    allowed = set(REQ_KINDS_FALLBACK)
    aoc_mod = sys.modules.get("round63_aoc_for_run7")
    if aoc_mod is not None and getattr(aoc_mod, "REQ_KINDS", None):
        allowed = set(aoc_mod.REQ_KINDS)
    for item in parsed.get("items") or []:
        if not isinstance(item, dict):
            continue
        s1 = item.get("stage1")
        if not isinstance(s1, dict):
            continue
        notes = []
        for req in s1.get("essential_requirements") or []:
            if not isinstance(req, dict):
                continue
            kind = req.get("kind")
            if kind in allowed:
                continue
            mapped = "mandatory_purpose" if str(kind).startswith("mandatory_") else "incidental"
            notes.append(f"{req.get('id')}:{kind}->{mapped}")
            req["kind"] = mapped
        if notes:
            item["requirement_kind_normalized"] = ";".join(notes)


REQ_KINDS_FALLBACK = ["mandatory_action", "mandatory_object", "mandatory_purpose",
                      "optional_example", "alternative_means", "incidental"]


def parse_json(content: str) -> dict:
    if not content:
        raise ValueError("empty model content")
    text = content.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in response")
    return json.loads(text[start:end + 1])


def task_packet_path(out: Path, pid: str, soc: str, condition: str) -> Path:
    return out / "task_packets" / pid / soc.replace(".", "_") / f"condition_{condition}.json"


def write_packet(path: Path, messages: list[dict], packet_meta: dict) -> dict:
    body = {"messages": messages, **packet_meta}
    body["built_packet_sha256"] = sha256_bytes(json_bytes(body))
    atomic_json(path, body)
    return body


def historical_a_reuse(data: dict, out: Path, aoc) -> tuple[list[dict], dict, dict]:
    """Reuse only complete SOCs whose reconstructed exact R6.3 payload is cached."""
    old_specs = [
        ("MADERA_43705", "PCA", ROOT / "outputs" / "run_006_3" / "structured_alignment_judgments.csv",
         ROOT / "outputs" / "run_006_3" / "structured_alignment_scores.csv",
         ROOT / "outputs" / "run_006_2" / "program_learning_objectives.csv",
         ROOT / "cache" / "llm_responses_run_006_3"),
        ("CLOVIS_37286", "CLOVIS_37286", ROOT / "outputs" / "program_37286" / "structured_alignment_judgments.csv",
         ROOT / "outputs" / "program_37286" / "structured_alignment_scores.csv",
         ROOT / "outputs" / "program_37286" / "program_learning_objectives.csv",
         ROOT / "cache" / "llm_responses_run_006_3"),
    ]
    reused: list[dict] = []
    audit: dict[str, Any] = {}
    cache_keys: dict[tuple[str, str], str] = {}
    gcfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    expected_protocol = (CHAT_MODEL, RUBRIC_VERSION, 0.0, int(gcfg["llm"]["max_tokens_independent"]), "json_object")
    for pid, legacy, judgments_path, scores_path, old_plos_path, cache_dir in old_specs:
        if not judgments_path.is_file() or not scores_path.is_file() or not old_plos_path.is_file():
            audit[pid] = {"reused_socs": [], "reason": "historical source artifact missing"}
            continue
        old_judgments, old_scores, old_plos = read_csv(judgments_path), read_csv(scores_path), read_csv(old_plos_path)
        old_plos_set = {(r.get("objective_id"), norm(r.get("text"))) for r in old_plos if r.get("program_id") == legacy}
        cur_plos_set = {(r.get("objective_id"), norm(r.get("text"))) for r in data["plos"].get(pid, [])}
        if old_plos_set != cur_plos_set:
            audit[pid] = {"reused_socs": [], "reason": "historical/current PLO IDs or exact texts differ"}
            continue
        allowed_socs = {r["onetsoc_code"] for r in data["panels"].get(pid, [])}
        reused_socs = []
        rejected: dict[str, str] = {}
        for soc in sorted(allowed_socs):
            rows = [r for r in old_judgments if r.get("program_id") == legacy and r.get("onetsoc_code") == soc
                    and r.get("draw") == "1" and r.get("mode", "main") == "main"]
            score = next((r for r in old_scores if r.get("program_id") == legacy and r.get("onetsoc_code") == soc
                          and r.get("draw") == "1" and r.get("mode", "main") == "main"), None)
            want = {str(t["task_id"]): t for t in data["tasks"].get(pid, {}).get(soc, [])}
            if not rows or not score or len(rows) != len(want) or {str(r.get("task_id")) for r in rows} != set(want):
                rejected[soc] = "not a complete exact per-SOC Task denominator"
                continue
            if any(norm(r.get("task_text")) != norm(want[str(r["task_id"])]["task_text"])
                   or abs(float(r.get("task_importance") or 0) - float(want[str(r["task_id"])]["importance"])) > 1e-9
                   for r in rows):
                rejected[soc] = "Task text or IM differs"
                continue
            if any((r.get("model"), r.get("prompt_version"), float(r.get("temperature") or 0)) != expected_protocol[:3]
                   for r in rows) or (score.get("model"), score.get("prompt_version"), float(score.get("temperature") or 0)) != expected_protocol[:3]:
                rejected[soc] = "model/rubric/temperature differs"
                continue
            tasks = data["tasks"][pid][soc]
            profile = _legacy_profile(pid, data["profiles"][pid])
            # For Round 6.3, previous profile headers used short award labels.
            adapted = _aoc_plos(pid, legacy, profile, data["plos"][pid])
            occ = data["occupations"][(pid, soc)]
            messages = aoc.build_messages(legacy, soc, score.get("occupation_title", occ["title"]),
                                          occ["occupation_summary"], tasks, adapted)
            # Reconstruct the old request payload exactly, including its
            # legacy client cache salt. Round 6.3 first-draw main calls used
            # an empty salt in the OpenRouter response cache.
            payload = {"model": CHAT_MODEL, "messages": messages,
                       "temperature": 0.0, "max_tokens": expected_protocol[3],
                       "response_format": {"type": "json_object"}}
            key = sha256_text(json.dumps(payload, sort_keys=True) + "\0")
            cache_file = cache_dir / f"{key}.json"
            saved = None
            if cache_file.is_file():
                try:
                    saved = json.loads(cache_file.read_text(encoding="utf-8"))
                except Exception:
                    saved = None
            if not saved or saved.get("cache_key") != key or saved.get("response_id") != score.get("response_id"):
                rejected[soc] = "exact built packet is not the historical response cache payload"
                continue
            # Confirm the response's Task/object IDs again with the canonical R6.3 validator.
            try:
                parsed = parse_json(saved.get("content") or "")
                errs = aoc.validate(parsed, legacy, soc, tasks, adapted)
                if errs:
                    rejected[soc] = "cached response fails frozen Round 6.3 validation: " + errs[0]
                    continue
            except Exception as exc:
                rejected[soc] = f"cached response could not be validated: {type(exc).__name__}"
                continue
            for row in rows:
                item = dict(row)
                # Historical rows carry the legacy program id (PCA); Round 7
                # rows are keyed by the verified Round 7 program id, otherwise
                # the reuse groups never match the fixed panel.
                item.update({"run_id": "run_007", "program_id": pid,
                             "condition": "A", "mode": "main", "draw": "1",
                             "reuse_source": str(judgments_path.relative_to(ROOT)).replace("\\", "/"),
                             "reuse_justification": "exact complete per-SOC denominator + reconstructed R6.3 request cache payload, protocol, and cached response validated",
                             "packet_sha256": sha256_bytes(json_bytes(messages)), "response_cache_key": key,
                             "is_negative_control": next((p["is_negative_control"] for p in data["panels"][pid] if p["onetsoc_code"] == soc), "N")})
                reused.append(item)
            reused_socs.append(soc)
            cache_keys[(pid, soc)] = key
        audit[pid] = {"reused_socs": sorted(reused_socs), "reused_rows": sum(1 for r in reused if r["program_id"] == pid),
                      "rejected_socs": rejected, "expected_historical_denominator_socs": len(allowed_socs)}
    return reused, audit, {f"{p}|{s}": k for (p, s), k in cache_keys.items()}


def task_row(item: dict, task: dict, pid: str, soc: str, condition: str,
             profile: dict, response: dict | None, packet_sha: str,
             excerpt_rows: list[dict]) -> dict:
    s1, s2 = item["stage1"], item["stage2"]
    label = item["validated_classification"]
    source = s1.get("evidence_source") or ("plo" if label in {"direct", "partial"} else "none")
    quote = s1.get("evidence_quote", "") if label in {"direct", "partial"} else ""
    ids = s1.get("supporting_plo_ids") or []
    codes = s1.get("course_codes") or []
    return {
        "run_id": "run_007", "program_id": pid, "program_key": profile["program_key"],
        "onetsoc_code": soc, "condition": condition, "draw": 1,
        "task_id": str(task["task_id"]), "task_text": task["task_text"],
        "task_importance": task["importance"], "in_denominator": "Y",
        "is_negative_control": "Y" if soc in {"13-2011.00", "15-1252.00"} else "N",
        "proposed_classification": item["proposed_classification"],
        "validated_classification": label, "credit": item["credit"],
        "responded_program_id": item.get("responded_program_id", ""),
        "requirement_kind_normalized": item.get("requirement_kind_normalized", ""),
        "evidence_source": source, "supporting_plo_ids": "|".join(ids),
        "course_codes": "|".join(codes), "evidence_quote": quote,
        "supported_occupational_action": s2.get("supported_occupational_action", s2.get("principal_action_alignment", "")),
        "supported_competency": s2.get("supported_competency", ""),
        "missing_competency": s2.get("missing_competency", s1.get("plo_missing", "")),
        "task_action": s1.get("task_action", ""), "task_object": s1.get("task_object", ""),
        "task_purpose": s1.get("task_purpose", ""), "plo_action": s1.get("plo_action", ""),
        "plo_object": s1.get("plo_object", ""), "plo_context": s1.get("plo_context", ""),
        "evidence_specificity": s1.get("evidence_specificity", ""),
        "action_alignment": s2.get("principal_action_alignment", ""),
        "object_alignment": s2.get("object_alignment", ""),
        "context_alignment": s2.get("context_alignment", ""),
        "cross_domain_transfer": s2.get("cross_domain_transfer", ""),
        "validation_status": item.get("validation_status", "historical_validated" if response is None else ""),
        "explanation": s2.get("explanation", ""),
        "model": (response or {}).get("model", CHAT_MODEL), "prompt_version": RUBRIC_VERSION,
        "temperature": 0.0, "response_id": (response or {}).get("response_id", ""),
        "prompt_tokens": ((response or {}).get("usage") or {}).get("prompt_tokens", ""),
        "completion_tokens": ((response or {}).get("usage") or {}).get("completion_tokens", ""),
        "reasoning_tokens": (((response or {}).get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens", ""),
        "cost_usd": (0.0 if (response or {}).get("cache_hit") else (response or {}).get("cost_usd", "")),
        "cache_hit": (response or {}).get("cache_hit", "historical_reuse"),
        "packet_sha256": packet_sha,
        "excerpt_source_json": json.dumps(excerpt_rows, ensure_ascii=False, sort_keys=True),
        "notes": "",
    }


def relevance_row(parsed: dict, pid: str, soc: str, title: str, result: dict,
                  packet_sha: str) -> dict:
    usage = result.get("usage") or {}
    return {"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
            "occupation_title": title,
            "is_negative_control": "Y" if soc in {"13-2011.00", "15-1252.00"} else "N",
            "is_relevance_only": "Y" if soc == "45-1011.00" else "N",
            "relevance_classification": parsed["relevance_classification"],
            "source_ids": "|".join(parsed["source_ids"]),
            "evidence_quote": parsed["evidence_quote"], "rationale": parsed["rationale"],
            "relevance_gap": parsed["relevance_gap"], "model": result.get("model", CHAT_MODEL),
            "prompt_version": PROMPT_VERSION, "response_id": result.get("response_id", ""),
            "prompt_tokens": usage.get("prompt_tokens", ""),
            "completion_tokens": usage.get("completion_tokens", ""),
            "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", ""),
            "cost_usd": 0.0 if result.get("cache_hit") else result.get("cost_usd", ""),
            "cache_hit": result.get("cache_hit", False), "packet_sha256": packet_sha}


def read_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    rows = []
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def ledger_totals(rows: list[dict]) -> dict:
    project = sum(float(r.get("cost_usd") or 0) for r in rows)
    run_rows = [r for r in rows if str(r.get("run", "")).startswith("run_007")]
    return {"project_total_usd": project,
            "run_007_total_usd": sum(float(r.get("cost_usd") or 0) for r in run_rows),
            "project_api_call_count": len(rows), "run_007_api_call_count": len(run_rows)}


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as f:
        f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def call_one(client, budget, out: Path, messages: list[dict],
             validator, *, pid: str, soc: str, condition: str,
             request_kind: str, max_tokens: int, packet_sha: str,
             expected_ids: list[str] | None = None,
             draw: str = "draw1", temperature: float = 0.0) -> tuple[dict, dict]:
    client.RUN_LABEL = RUN
    base_salt = f"run_007|{request_kind}|{pid}|{soc}|{condition}|{draw}"
    salt = base_salt
    working = list(messages)
    repairs = 0
    MAX_REPAIRS = 2
    while True:
        result = client.chat(CHAT_MODEL, working, budget, temperature=temperature,
                             max_tokens=max_tokens, response_format="json_object",
                             cache_dir=str(ROOT / "cache" / "llm_responses_run_007"),
                             timeout=900, cache_salt=salt,
                             record_extra={"program_id": pid, "onetsoc_code": soc,
                                           "condition": condition, "request_kind": request_kind,
                                           "packet_sha256": packet_sha})
        event = {"ts": datetime.now(timezone.utc).isoformat(), "run": RUN,
                 "request_kind": request_kind, "program_id": pid, "onetsoc_code": soc,
                 "condition": condition, "endpoint": "chat/completions",
                 "repair_attempt": repairs,
                 "draw": draw, "temperature": temperature,
                 "model": result.get("model", CHAT_MODEL), "provider": result.get("provider"),
                 "response_id": result.get("response_id"),
                 "prompt_tokens": (result.get("usage") or {}).get("prompt_tokens"),
                 "completion_tokens": (result.get("usage") or {}).get("completion_tokens"),
                 "reasoning_tokens": ((result.get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens"),
                 "actual_incremental_cost_usd": 0.0 if result.get("cache_hit") else result.get("cost_usd"),
                 "provider_reported_or_reference_cost_usd": result.get("cost_usd"),
                 "latency_s": result.get("latency_s"), "cache_hit": result.get("cache_hit"),
                 "cache_key": result.get("cache_key"), "packet_sha256": packet_sha}
        append_jsonl(out / "call_events.jsonl", event)
        parsed: dict | None = None
        failure: str | None = None
        incomplete = False
        try:
            parsed = parse_json(result.get("content") or "")
            errors = validator(parsed)
            if errors:
                failure = "validation failed: " + "; ".join(errors[:5])
        # A rejection can be a ValueError from the validators, but a malformed
        # payload can also surface as AttributeError/TypeError/KeyError before
        # any validator runs. Every one of them is repairable, so none may
        # bypass the corrective turn.
        except Exception as exc:
            failure = str(exc)
            incomplete = bool(expected_ids) and \
                "exact complete fixed Task denominator" in failure
        if failure is None:
            return result, parsed
        if failure and repairs < MAX_REPAIRS:
            # One bounded corrective turn per call, whatever the rejection was.
            # The repair changes the payload, so it is a distinct cache key and
            # its own billed call; the rejected response is never silently reused.
            if incomplete and parsed is not None:
                got = {str(i.get("item_id")) for i in (parsed.get("items") or [])
                       if isinstance(i, dict)}
                missing = sorted(set(expected_ids) - got)
                detail = (f"the items array is not the exact fixed denominator; missing "
                          f"item_ids: {', '.join(missing) or 'none'}")
            else:
                detail = failure
            working = list(messages) + [
                {"role": "assistant", "content": result.get("content") or ""},
                {"role": "user", "content":
                 "REPAIR: your previous JSON was rejected by the validator with this exact "
                 f"error: {detail}. Return ONE corrected JSON object that satisfies the schema "
                 "in full. The items array must contain only objects -- never bare strings such "
                 "as 'notes:' or 'items_placeholder'. Every field named in the schema must be "
                 "present AND non-empty: task_action, task_object, task_purpose, plo_action, "
                 "plo_object, plo_context and evidence_specificity each need a real phrase even "
                 "when evidence_source is 'none' or proposed_classification is 'none' (state the "
                 "learning outcome's action, object and context; leave evidence_quote empty only "
                 "when no verbatim quote exists). Do not drop, merge, or rename any item."}]
            repairs += 1
            salt = f"{base_salt}|repair{repairs}"
            continue
        raise ValueError(failure)


def task_coverage_rows(task_rows: list[dict], tasks: dict) -> list[dict]:
    import run_007_core as core
    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in task_rows:
        groups[(row["program_id"], row["onetsoc_code"], row["condition"])].append(row)
    output = []
    for (pid, soc, cond), rows in sorted(groups.items()):
        den = tasks[pid][soc]
        stats = core.compute_task_coverage(den, rows)
        counts = Counter(r["validated_classification"] for r in rows)
        c_status = rows[0].get("c_evidence_status", "") if cond == "C" else ""
        augmentation = ("not_evaluable_from_verified_supplementary_evidence"
                        if c_status.startswith("alias_of_B")
                        else "evaluable_from_verified_supplementary_evidence"
                        if cond == "C" else "not_applicable")
        output.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                       "condition": cond, **stats,
                       **{label: counts.get(label, 0) for label in CREDIT},
                       "c_evidence_status": c_status,
                       "curriculum_augmentation": augmentation,
                       "source_status": "complete_fixed_denominator"})
    return output


def derive_audits(rows: list[dict], panels: dict) -> dict[str, list[dict]]:
    by: dict[tuple[str, str, str], dict[str, dict]] = defaultdict(dict)
    for row in rows:
        by[(row["program_id"], row["onetsoc_code"], row["condition"])][str(row["task_id"])] = row
    transitions, attribution, controls, reviews = [], [], [], []
    for (pid, soc, cond), items in sorted(by.items()):
        for tid, row in sorted(items.items()):
            label = row["validated_classification"]
            if label in {"direct", "partial", "uncertain"} or row.get("validation_status", "").startswith("stage_conflict"):
                reviews.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                                "task_id": tid, "condition": cond, "classification": label,
                                "importance": row["task_importance"],
                                "reason": "positive evidence review" if label in {"direct", "partial"} else "uncertain or validator conflict",
                                "human_classification": "", "human_rationale": "", "reviewer_id": "",
                                "review_date": "", "review_state": "pending"})
            if label in {"direct", "partial"}:
                attribution.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                                   "task_id": tid, "condition": cond, "label": label,
                                   "evidence_tier": row.get("evidence_source", ""),
                                   "source_id": row.get("supporting_plo_ids") or row.get("course_codes", ""),
                                   "evidence_quote": row.get("evidence_quote", ""),
                                   "supported_action": row.get("supported_occupational_action", ""),
                                   "supported_object": row.get("object_alignment", ""),
                                   "missing_competency": row.get("missing_competency", "")})
            if row.get("is_negative_control") == "Y":
                controls.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                                 "task_id": tid, "condition": cond, "classification": label,
                                 "credit": row["credit"],
                                 "review_flag": "review_positive_control" if float(row["credit"]) > 0 else "",
                                 "explanation": row.get("explanation", "")})
    for (pid, soc), condition_rows in sorted({(p, s): True for p, s, _ in by}.items()):
        for tid in sorted({t for (p, s, _), items in by.items() if p == pid and s == soc for t in items}):
            sequence = [(c, by[(pid, soc, c)].get(tid)) for c in "ABC" if (pid, soc, c) in by and tid in by[(pid, soc, c)]]
            for (c1, a), (c2, b) in zip(sequence, sequence[1:]):
                if a["validated_classification"] != b["validated_classification"]:
                    transitions.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                                        "task_id": tid, "condition_from": c1, "condition_to": c2,
                                        "classification_from": a["validated_classification"],
                                        "classification_to": b["validated_classification"],
                                        "credit_from": a["credit"], "credit_to": b["credit"],
                                        "reason": f"evidence_source {a.get('evidence_source')} -> {b.get('evidence_source')}; inspect packet/source attribution"})
    reliability = []
    # Deterministic future reliability worklist; this runner never spends on a repeat draw implicitly.
    pairs = sorted({(r["program_id"], r["onetsoc_code"]) for r in rows
                    if r["validated_classification"] in {"direct", "partial", "uncertain"} or r.get("is_negative_control") == "Y"})
    for pid, soc in pairs:
        reliability.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                            "sample_rule": "positive/uncertain or negative-control SOC; one SOC-level repeat draw",
                            "draw1_response_id": "", "draw2_response_id": "", "exact_agreement": "",
                            "positive_vs_zero_agreement": "", "coverage_delta": "",
                            "notes": "not run; no paid reliability calls in offline/dry-run workflow"})
    return {"judgment_transitions.csv": transitions,
            "evidence_attribution.csv": attribution,
            "negative_control_audit.csv": controls,
            "manual_review_worklist.csv": reviews,
            "reliability_results.csv": reliability}


def call_plan(data: dict, packet_meta: dict, relevance_meta: dict,
              reused_pairs: set[tuple[str, str]]) -> list[dict]:
    plan = []
    for (pid, soc, cond), meta in sorted(packet_meta.items()):
        status = "reused_verified_historical_A" if cond == "A" and (pid, soc) in reused_pairs else "pending"
        if cond == "C" and meta.get("c_alias_of_b"):
            # Deterministic alias: C's evidence set equals B's, so no separate
            # call is planned and curriculum augmentation is not evaluable.
            status = "alias_of_B_no_verified_supplementary_course_evidence"
            plan_status_only = True
        else:
            plan_status_only = False
        plan.append({"request_kind": "task", "program_id": pid, "onetsoc_code": soc,
                     "condition": cond,
                     "planned_api_call": "N" if (status.startswith("reused") or plan_status_only) else "Y",
                     "status": status, "n_tasks": meta["n_tasks"],
                     "c_evidence_status": meta.get("c_evidence_status", ""),
                     "packet_path": meta["packet_path"], "packet_sha256": meta["packet_sha256"],
                     "estimated_prompt_tokens": meta["estimated_prompt_tokens"],
                     "estimated_completion_tokens": meta["estimated_completion_tokens"],
                     "estimated_cost_usd": meta["estimated_cost_usd"]})
    for (pid, soc), meta in sorted(relevance_meta.items()):
        plan.append({"request_kind": "relevance", "program_id": pid, "onetsoc_code": soc,
                     "condition": "relevance", "planned_api_call": "Y", "status": "pending",
                     "n_tasks": 0, "packet_path": meta["packet_path"],
                     "packet_sha256": meta["packet_sha256"],
                     "estimated_prompt_tokens": meta["estimated_prompt_tokens"],
                     "estimated_completion_tokens": meta["estimated_completion_tokens"],
                     "estimated_cost_usd": meta["estimated_cost_usd"]})
    return plan


def _estimate(messages: list[dict], max_tokens: int, *, task_count: int = 0,
              input_price: float = 0.10, output_price: float = 0.50) -> tuple[int, int, float]:
    prompt = sum(len(m.get("content", "")) for m in messages)
    in_tokens = max(1, math.ceil(prompt / 3))
    out_tokens = max(700, task_count * 200 + 300) if task_count else 1100
    cost = in_tokens * input_price / 1e6 + out_tokens * output_price / 1e6
    return in_tokens, out_tokens, cost


def _task_packet_build(data: dict, aoc, out: Path) -> tuple[dict, dict]:
    global CURRENT_PROFILES
    CURRENT_PROFILES = data["profiles"]
    packets: dict[tuple[str, str, str], dict] = {}
    meta = {}
    cfg = data["cfg"]
    rates = cfg.get("cost", {}).get("estimated_rates_usd_per_million", {})
    in_price, out_price = float(rates.get("chat_input", .1)), float(rates.get("chat_output", .5))
    for pid, panel in data["panels"].items():
        for panel_row in panel:
            soc = panel_row["onetsoc_code"]
            if (pid, soc) not in data["occupations"] or soc not in data["tasks"].get(pid, {}):
                raise ValueError(f"fixed panel lacks occupation/task denominator: {pid}/{soc}")
            occ = data["occupations"][(pid, soc)]
            desc = data["descriptions"][pid]["text"]
            for condition in "ABC":
                # No verified all-pathway course source means C's evidence set
                # equals B's. Build the byte-identical B packet so C is a
                # deterministic alias instead of an independent condition.
                build_condition = "B" if (condition == "C" and not data["courses"].get(pid)) else condition
                messages, excerpts = task_messages(aoc, pid, soc, occ["title"], desc,
                    occ["occupation_summary"], data["tasks"][pid][soc], data["plos"],
                    data["courses"].get(pid, []), build_condition)
                packet_path = task_packet_path(out, pid, soc, condition)
                request_key = request_cache_key(messages, CHAT_MODEL, 0.0, GENERATION["max_tokens"], GENERATION["response_format"],
                                                f"run_007|task|{pid}|{soc}|{condition}|draw1")
                n_tasks = len(data["tasks"][pid][soc])
                input_tok, output_tok, cost = _estimate(messages, GENERATION["max_tokens"], task_count=n_tasks,
                                                        input_price=in_price, output_price=out_price)
                excerpt_count = sum(len(x) for x in excerpts.values())
                body = write_packet(packet_path, messages, {
                    "run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                    "condition": condition, "draw": 1, "model": CHAT_MODEL,
                    "rubric_version": RUBRIC_VERSION, "prompt_version": PROMPT_VERSION,
                    "temperature": 0.0, "max_tokens": GENERATION["max_tokens"],
                    "response_format": GENERATION["response_format"],
                    "payload_sha256": request_key,
                    "denominator_task_ids": [str(t["task_id"]) for t in data["tasks"][pid][soc]],
                    "denominator_rows": data["tasks"][pid][soc],
                    "course_excerpts_by_task": excerpts,
                    "n_tasks": n_tasks})
                packets[(pid, soc, condition)] = {"messages": messages, "excerpts": excerpts,
                    "packet_sha256": sha256_bytes(json_bytes(messages)),
                    "request_cache_key": request_key,
                    "historical_cache_key": request_cache_key(messages, CHAT_MODEL, 0.0,
                        GENERATION["max_tokens"], GENERATION["response_format"], ""),
                    "path": str(packet_path.relative_to(out)).replace("\\", "/")}
                meta[(pid, soc, condition)] = {"packet_path": packets[(pid, soc, condition)]["path"],
                    "packet_sha256": packets[(pid, soc, condition)]["packet_sha256"], "n_tasks": n_tasks,
                    "selected_course_excerpt_count": excerpt_count,
                    "c_alias_of_b": bool(condition == "C" and build_condition == "B"),
                    "c_evidence_status": ("no_verified_supplementary_course_evidence"
                                          if condition == "C" and not data["courses"].get(pid) else ""),
                    "estimated_prompt_tokens": input_tok, "estimated_completion_tokens": output_tok,
                    "estimated_cost_usd": cost}
    return packets, meta


def _relevance_packet_build(data: dict, out: Path) -> tuple[dict, dict]:
    packets, meta = {}, {}
    panel_soc_set = {(pid, x["onetsoc_code"]) for pid, panel in data["panels"].items() for x in panel}
    # The PCA retrieval-only rank-7 occupation is evaluated for relevance only;
    # it is not inserted into or scored as a fixed Task panel candidate.
    requested = set(panel_soc_set) | {("MADERA_43705", "45-1011.00")}
    rates = data["cfg"].get("cost", {}).get("estimated_rates_usd_per_million", {})
    for pid, soc in sorted(requested):
        occ = data["occupations"].get((pid, soc))
        if occ is None:
            # Fetch only the off-panel relevance summary from the already
            # prepared local O*NET database; it never enters retrieval scoring.
            import sqlite3
            db_path = ROOT / "cache" / "onet31.sqlite"
            if not db_path.is_file():
                raise ValueError(f"relevance-only occupation summary unavailable: {pid}/{soc}")
            with sqlite3.connect(db_path) as db:
                found = db.execute("select title, description from occupation_data where onetsoc_code=?", (soc,)).fetchone()
            if not found:
                raise ValueError(f"relevance-only occupation summary unavailable: {pid}/{soc}")
            occ = {"title": found[0], "occupation_summary": found[1]}
        messages = relevance_messages(pid, soc, occ["title"], occ["occupation_summary"],
                                      data["descriptions"][pid]["text"], data["plos"][pid], data["profiles"][pid])
        path = out / "relevance_packets" / pid / f"{soc.replace('.', '_')}.json"
        request_key = request_cache_key(messages, CHAT_MODEL, 0.0, 5000, "json_object",
                                        f"run_007|relevance|{pid}|{soc}|relevance|draw1")
        inp, outt, cost = _estimate(messages, 5000, input_price=float(rates.get("chat_input", .1)),
                                    output_price=float(rates.get("chat_output", .5)))
        body = write_packet(path, messages, {"run_id": "run_007", "program_id": pid,
            "onetsoc_code": soc, "request_kind": "relevance", "model": CHAT_MODEL,
            "prompt_version": PROMPT_VERSION, "temperature": 0.0, "max_tokens": 5000,
            "response_format": "json_object", "payload_sha256": request_key,
            "is_relevance_only": "Y" if (pid, soc) not in panel_soc_set else "N"})
        packets[(pid, soc)] = {"messages": messages, "packet_sha256": body["built_packet_sha256"],
                               "path": str(path.relative_to(out)).replace("\\", "/"), "title": occ["title"]}
        meta[(pid, soc)] = {"packet_path": packets[(pid, soc)]["path"],
            "packet_sha256": body["built_packet_sha256"], "estimated_prompt_tokens": inp,
            "estimated_completion_tokens": outt, "estimated_cost_usd": cost}
    return packets, meta


def existing_rows_for_resume(out: Path, packets: dict) -> tuple[list[dict], list[dict]]:
    task_rows, relevance_rows = [], []
    path = out / "task_judgments_by_condition.csv"
    if path.is_file():
        for row in read_csv(path):
            key = (row.get("program_id"), row.get("onetsoc_code"), row.get("condition"))
            packet = packets.get(key)
            if row.get("run_id") == "run_007" and packet and row.get("packet_sha256") == packet["packet_sha256"]:
                try:
                    row["credit"] = float(row["credit"])
                    row["task_importance"] = float(row["task_importance"])
                except (ValueError, TypeError):
                    continue
                task_rows.append(row)
    path = out / "occupation_relevance_judgments.csv"
    if path.is_file():
        for row in read_csv(path):
            key = (row.get("program_id"), row.get("onetsoc_code"))
            packet = None
            if key in RELEVANCE_PACKET_CACHE:
                packet = RELEVANCE_PACKET_CACHE[key]
            if row.get("run_id") == "run_007" and packet and row.get("packet_sha256") == packet["packet_sha256"]:
                relevance_rows.append(row)
    return task_rows, relevance_rows


RELEVANCE_PACKET_CACHE: dict[tuple[str, str], dict] = {}


def upsert_task_rows(out: Path, rows: list[dict]) -> None:
    path = out / "task_judgments_by_condition.csv"
    # Only our own rows with an exact current packet digest are resumable. Drop
    # pre-run preparation placeholders/reuse rows that lacked payload proof.
    current = []
    if path.is_file():
        for r in read_csv(path):
            if r.get("run_id") == "run_007" and r.get("packet_sha256"):
                current.append(r)
    mapping = {tuple(str(r.get(k, "")) for k in TASK_KEY): r for r in current}
    for row in rows:
        # Existing rows are admitted only when the full condition's
        # current packet identity is attached.
        if not row.get("packet_sha256"):
            continue
        mapping[tuple(str(row.get(k, "")) for k in TASK_KEY)] = row
    merged = list(mapping.values())
    atomic_csv(path, merged)


def upsert_relevance_rows(out: Path, rows: list[dict]) -> None:
    path = out / "occupation_relevance_judgments.csv"
    current = []
    if path.is_file():
        current = [r for r in read_csv(path) if r.get("run_id") == "run_007" and r.get("packet_sha256")]
    by = {(r["program_id"], r["onetsoc_code"]): r for r in current}
    for row in rows:
        by[(row["program_id"], row["onetsoc_code"])] = row
    atomic_csv(path, list(by.values()))


def write_coverage_and_audits(out: Path, data: dict, task_rows: list[dict]) -> None:
    coverage = task_coverage_rows(task_rows, data["tasks"])
    atomic_csv(out / "task_coverage_by_condition.csv", coverage)
    audits = derive_audits(task_rows, data["panels"])
    for filename, rows in audits.items():
        atomic_csv(out / filename, rows)
    comparisons = []
    by = {(r["program_id"], r["onetsoc_code"], r["condition"]): r for r in coverage}
    rel = {(r.get("program_id"), r.get("onetsoc_code")): r for r in read_csv(out / "occupation_relevance_judgments.csv")} if (out / "occupation_relevance_judgments.csv").is_file() else {}
    retrieval = {}
    retrieval_path = out / "retrieval_comparison.csv"
    if retrieval_path.is_file():
        for r in read_csv(retrieval_path):
            if r.get("retrieval_condition") in {"R1", "R2"}:
                retrieval[(r.get("program_id"), r.get("retrieval_condition"), r.get("onetsoc_code"))] = r.get("rank", "")
    for pid, panel in data["panels"].items():
        for p in panel:
            soc = p["onetsoc_code"]
            cr = {c: by.get((pid, soc, c), {}) for c in "ABC"}
            comparisons.append({"run_id": "run_007", "program_id": pid, "onetsoc_code": soc,
                "is_negative_control": p["is_negative_control"],
                "relevance_classification": rel.get((pid, soc), {}).get("relevance_classification", "pending"),
                **{f"weighted_task_coverage_{c}": cr[c].get("weighted_task_coverage", "") for c in "ABC"},
                **{f"unweighted_task_coverage_{c}": cr[c].get("unweighted_task_coverage", "") for c in "ABC"},
                **{f"n_direct_{c}": cr[c].get("direct", "") for c in "ABC"},
                **{f"n_partial_{c}": cr[c].get("partial", "") for c in "ABC"},
                "retrieval_rank_R1": retrieval.get((pid, "R1", soc), ""),
                "retrieval_rank_R2": retrieval.get((pid, "R2", soc), ""),
                "composite": "not_computed"})
    atomic_csv(out / "program_comparison.csv", comparisons)


def coverage_by_condition(rows: list[dict]) -> dict:
    summary = {}
    for cond in "ABC":
        groups = [r for r in rows if r["condition"] == cond]
        complete = sum(r.get("source_status") == "complete_fixed_denominator" for r in groups)
        summary[cond] = {"program_soc_pairs_complete": complete,
                         "program_soc_pairs_expected": len({(r["program_id"], r["onetsoc_code"]) for r in groups}),
                         "complete_task_rows": sum(int(r["n_tasks"]) for r in groups),
                         "mean_weighted_task_coverage": (sum(float(r["weighted_task_coverage"]) for r in groups) / len(groups)) if groups else None}
    return summary


def write_api_usage(out: Path) -> None:
    ledger = read_ledger()
    atomic_csv(out / "api_usage.csv", ledger, USAGE_FIELDS)
    events_path = out / "call_events.jsonl"
    events = []
    if events_path.is_file():
        events = [json.loads(x) for x in events_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    atomic_csv(out / "round7_call_usage.csv", events)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="build packets and audit plan; never call a model")
    parser.add_argument("--execute", action="store_true", help="send pending calls to OpenRouter; never budget-capped")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="prepared Round 7 output directory")
    parser.add_argument("--max-calls", type=int, default=0,
                        help="issue at most N paid calls this invocation, then checkpoint and exit cleanly (0 = no limit)")
    parser.add_argument("--max-seconds", type=float, default=0.0,
                        help="stop issuing new calls after N seconds of wall clock, then checkpoint (0 = no limit)")
    args = parser.parse_args(argv)
    if args.dry_run and args.execute:
        parser.error("--dry-run and --execute are mutually exclusive")
    execute = bool(args.execute)
    started = time.monotonic()
    progress = {"issued": 0}

    def checkpoint_reached() -> bool:
        """True when this invocation should stop issuing *new* calls.

        Checked only between calls, never mid-request, so a bounded batch always
        exits through the normal write path and leaves a clean checkpoint.
        """
        if args.max_calls and progress["issued"] >= args.max_calls:
            return True
        if args.max_seconds and (time.monotonic() - started) >= args.max_seconds:
            return True
        return False
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    data = load_inputs(out)
    aoc = load_aoc()
    packets, task_meta = _task_packet_build(data, aoc, out)
    relevance_packets, relevance_meta = _relevance_packet_build(data, out)
    global RELEVANCE_PACKET_CACHE
    RELEVANCE_PACKET_CACHE = relevance_packets
    reused, reuse_audit, reuse_cache = historical_a_reuse(data, out, aoc)
    reused_pairs = {(r["program_id"], r["onetsoc_code"]) for r in reused}
    packet_dict = {(pid, soc, cond): value for (pid, soc, cond), value in packets.items()}
    old_task_rows, relevance_rows = existing_rows_for_resume(out, packet_dict)
    # Keep only current packet-identical previously completed rows.
    done_tasks: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in old_task_rows:
        done_tasks[(row["program_id"], row["onetsoc_code"], row["condition"])].append(row)
    reuse_groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in reused:
        reuse_groups[(row["program_id"], row["onetsoc_code"])].append(row)
    valid_reused = []
    for (pid, soc), group in reuse_groups.items():
        packet = packets.get((pid, soc, "A"))
        if not packet or reuse_cache.get(f"{pid}|{soc}") != packet["historical_cache_key"]:
            continue
        for row in group:
            row["packet_sha256"] = packet["packet_sha256"]
            row["condition"] = "A"
            done_tasks[(pid, soc, "A")].append(row)
            valid_reused.append(row)
    reused = valid_reused
    reused_pairs = {(r["program_id"], r["onetsoc_code"]) for r in reused}
    # Complete denominator only counts as resumed when it is exact and unique.
    for key, rows in list(done_tasks.items()):
        pid, soc, cond = key
        want = {str(x["task_id"]) for x in data["tasks"][pid][soc]}
        got = [str(x.get("task_id")) for x in rows]
        if set(got) != want or len(got) != len(want):
            done_tasks.pop(key, None)
    task_rows = [r for rows in done_tasks.values() for r in rows]
    # Ensure reuse replaces any duplicate Round 7 A group rather than double counting.
    task_rows = [r for r in task_rows if not (r.get("condition") == "A" and (r["program_id"], r["onetsoc_code"]) in reused_pairs)]
    task_rows.extend(reused)
    status_by_call: dict[str, dict] = {}
    failures = []
    plan = call_plan(data, task_meta, relevance_meta, reused_pairs)
    atomic_csv(out / "api_call_plan.csv", plan)
    checkpoint_stop = False
    for pid, panel in data["panels"].items():
        if checkpoint_stop:
            break
        for panel_row in panel:
            if checkpoint_stop:
                break
            soc = panel_row["onetsoc_code"]
            tasks = data["tasks"][pid][soc]
            for cond in "ABC":
                if checkpoint_stop:
                    break
                call_key = f"task|{pid}|{soc}|{cond}"
                packet = packets[(pid, soc, cond)]
                existing = done_tasks.get((pid, soc, cond), [])
                if cond == "C" and task_meta.get((pid, soc, "C"), {}).get("c_alias_of_b"):
                    # Deterministic alias of B: never call the model for C when
                    # there is no verified all-pathway course evidence.
                    b_rows = done_tasks.get((pid, soc, "B"), [])
                    if len(b_rows) == len(tasks):
                        c_rows = []
                        for base in b_rows:
                            row = dict(base)
                            row["condition"] = "C"
                            row["packet_sha256"] = packet["packet_sha256"]
                            row["course_codes"] = ""
                            row["c_evidence_status"] = "alias_of_B_no_verified_supplementary_course_evidence"
                            row["curriculum_augmentation"] = "not_evaluable_from_verified_supplementary_evidence"
                            row["reuse_source"] = (row.get("reuse_source", "") + "|"
                                                    + "deterministic_C_alias_of_B_packet_identical") if row.get("reuse_source") else \
                                                   "deterministic_C_alias_of_B_packet_identical"
                            c_rows.append(row)
                        done_tasks[(pid, soc, "C")] = c_rows
                        task_rows = [x for x in task_rows if not (
                            x.get("program_id") == pid and x.get("onetsoc_code") == soc
                            and x.get("condition") == "C")] + c_rows
                        status_by_call[call_key] = {
                            "status": "alias_of_B_no_verified_supplementary_course_evidence",
                            "rows": len(c_rows), "packet_sha256": packet["packet_sha256"]}
                    else:
                        status_by_call[call_key] = {
                            "status": "alias_of_B_pending_B_judgment", "rows": 0,
                            "packet_sha256": packet["packet_sha256"]}
                    continue
                if cond == "A" and (pid, soc) in reused_pairs:
                    status_by_call[call_key] = {"status": "reused_verified_historical_A",
                                                "rows": len(existing), "packet_sha256": packet["packet_sha256"]}
                    continue
                if len(existing) == len(tasks):
                    status_by_call[call_key] = {"status": "reused_verified_historical_A" if cond == "A" and (pid, soc) in reused_pairs else "resumed_complete",
                                                "rows": len(existing), "packet_sha256": packet["packet_sha256"]}
                    continue
                if not execute:
                    status_by_call[call_key] = {"status": "pending_offline_dry_run", "rows": 0,
                                                "packet_sha256": packet["packet_sha256"]}
                    continue
                if checkpoint_reached():
                    status_by_call[call_key] = {"status": "checkpoint_limit_reached",
                                                "rows": 0,
                                                "packet_sha256": packet["packet_sha256"]}
                    checkpoint_stop = True
                    break
                try:
                    if "openrouter_client" not in sys.modules:
                        client = load_module("openrouter_client_run7", ROOT / "scripts" / "openrouter_client.py")
                        sys.modules["openrouter_client"] = client
                    else:
                        client = sys.modules["openrouter_client"]
                    client.init_credentials(str(ROOT))
                    # The previous shared $0.35/$2.00 gates are deliberately absent.
                    budget = client.Budget(str(LEDGER), float("inf"))
                    validator = lambda parsed, _pid=pid, _soc=soc, _tasks=tasks, _cond=cond, _exc=packet["excerpts"]: validate_task(
                        aoc, parsed, _pid, _soc, _tasks, data["plos"][_pid], _exc, _cond)
                    result, parsed = call_one(client, budget, out, packet["messages"], validator,
                        pid=pid, soc=soc, condition=cond, request_kind="task",
                        max_tokens=GENERATION["max_tokens"], packet_sha=packet["packet_sha256"],
                        expected_ids=[str(t["task_id"]) for t in tasks])
                    progress["issued"] += 1
                    by_item = {str(x["item_id"]): x for x in parsed["items"]}
                    newrows = [task_row(by_item[str(t["task_id"])], t, pid, soc, cond,
                               data["profiles"][pid], result, packet["packet_sha256"],
                               packet["excerpts"].get(str(t["task_id"]), [])) for t in tasks]
                    task_rows = [r for r in task_rows if not (r["program_id"] == pid and r["onetsoc_code"] == soc and r["condition"] == cond)] + newrows
                    done_tasks[(pid, soc, cond)] = newrows
                    upsert_task_rows(out, task_rows)
                    status_by_call[call_key] = {"status": "completed_cache_hit" if result.get("cache_hit") else "completed",
                                                "rows": len(newrows), "response_id": result.get("response_id"),
                                                "packet_sha256": packet["packet_sha256"]}
                except Exception as exc:
                    failures.append({"request_kind": "task", "program_id": pid, "onetsoc_code": soc,
                                     "condition": cond, "error": f"{type(exc).__name__}: {exc}"})
                    status_by_call[call_key] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                    atomic_json(out / "validation_failures.json", failures)
                atomic_json(out / "run_status.json", {"status": "executing", "calls": status_by_call,
                            "failures": failures, "updated_at": datetime.now(timezone.utc).isoformat()})
    # Relevance is an independent one-call job per panel program/SOC plus the
    # Madera off-panel rank-7 relevance-only occupation.
    rel_by = {(r["program_id"], r["onetsoc_code"]): r for r in relevance_rows}
    if execute and not checkpoint_stop:
        for (pid, soc), packet in sorted(relevance_packets.items()):
            old = rel_by.get((pid, soc))
            if old and old.get("packet_sha256") == packet["packet_sha256"]:
                continue
            if checkpoint_reached():
                break
            try:
                if "openrouter_client" not in sys.modules:
                    client = load_module("openrouter_client_run7", ROOT / "scripts" / "openrouter_client.py")
                    sys.modules["openrouter_client"] = client
                else:
                    client = sys.modules["openrouter_client"]
                client.init_credentials(str(ROOT))
                budget = client.Budget(str(LEDGER), float("inf"))
                validator = lambda parsed, _pid=pid, _soc=soc, _p=packet: validate_relevance(
                    parsed, _pid, _soc, data["profiles"][_pid], data["descriptions"][_pid]["text"], data["plos"][_pid])
                result, parsed = call_one(client, budget, out, packet["messages"],
                    validator, pid=pid, soc=soc, condition="-", request_kind="relevance",
                    max_tokens=4096, packet_sha=packet["packet_sha256"])
                progress["issued"] += 1
                row = relevance_row(parsed, pid, soc, packet["title"], result, packet["packet_sha256"])
                rel_by[(pid, soc)] = row
                relevance_rows = list(rel_by.values())
                upsert_relevance_rows(out, relevance_rows)
            except Exception as exc:
                failures.append({"request_kind": "relevance", "program_id": pid, "onetsoc_code": soc,
                                 "error": f"{type(exc).__name__}: {exc}"})
                atomic_json(out / "validation_failures.json", failures)
            atomic_json(out / "run_status.json", {"status": "executing", "calls": status_by_call,
                        "failures": failures, "updated_at": datetime.now(timezone.utc).isoformat()})
    # In dry-run, write verified historical A rows; do not disturb prior-round files.
    upsert_task_rows(out, task_rows)
    upsert_relevance_rows(out, relevance_rows)
    # When execution is false, preserve all prepared per-call placeholders while
    # explicitly showing zero calls, no response usage, and no live spend.
    write_coverage_and_audits(out, data, task_rows)
    write_api_usage(out)
    plan = call_plan(data, task_meta, relevance_meta, reused_pairs)
    for entry in plan:
        if entry["request_kind"] == "task":
            k = f"task|{entry['program_id']}|{entry['onetsoc_code']}|{entry['condition']}"
            entry["status"] = status_by_call.get(k, {}).get("status", entry["status"] if entry["status"].startswith("reused") else "pending_offline_dry_run")
        elif (entry["program_id"], entry["onetsoc_code"]) in rel_by:
            entry["status"] = "resumed_complete"
        else:
            entry["status"] = "pending_offline_dry_run" if not execute else "pending"
    atomic_csv(out / "api_call_plan.csv", plan)
    coverage = read_csv(out / "task_coverage_by_condition.csv")
    ledger = read_ledger()
    totals = ledger_totals(ledger)
    api_calls_this_execution = 0
    if execute and (out / "call_events.jsonl").is_file():
        recent_events = [json.loads(x) for x in (out / "call_events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        api_calls_this_execution = sum(not e.get("cache_hit") for e in recent_events)
    expected_pairs = sum(len(p) for p in data["panels"].values())
    relevance_expected = len(relevance_packets)
    complete_counts = {cond: sum(1 for r in coverage if r["condition"] == cond) for cond in "ABC"}
    now = datetime.now(timezone.utc).isoformat()
    panel_note = ("Fixed SOC panels preserved exactly as prepared. PCA retrieval ranks 45-1011.00 #7; "
                  "the fixed panel retains 13-1081.00, whose retrieval ranks are #301/#371 as recorded for this run. "
                  "Retrieval ranks do not change the scored panel. Negative controls remain scored in "
                  "the denominator and relevance audit; relevance-only SOCs are never normal retrieval candidates.")
    manifest = {
        "run_id": "run_007", "runner": "scripts/76_run_007_judging.py",
        "status": ("dry_run_ready" if not execute else "completed" if not failures else "partially_judged"),
        "updated_at_utc": now, "offline_dry_run": not execute,
        "model": CHAT_MODEL, "rubric_source": "scripts/65_round63_evaluate.py::AOC_RUBRIC",
        "rubric_version": RUBRIC_VERSION, "prompt_version": PROMPT_VERSION,
        "generation": GENERATION,
        "conditions": {"A": "PLO-only evidence (frozen Round 6.3 AOC rubric)",
                        "B": "A plus official program description as context only",
                        "C": "B plus up to two deterministic <=500-character excerpts per Task from verified required-all-pathways course descriptions; course titles omitted and never evidence"},
        "fixed_panel_note": panel_note,
        "panels": {pid: [r["onetsoc_code"] for r in panel] for pid, panel in data["panels"].items()},
        "fixed_panel_program_soc_pairs": expected_pairs,
        "relevance_program_soc_pairs_expected": relevance_expected,
        "relevance_off_panel_only": [{"program_id": "MADERA_43705", "onetsoc_code": "45-1011.00", "retrieval_rank": 7}],
        "historical_reuse": reuse_audit,
        "budget": {"cap_usd": None, "cap_enforced": False,
                   "actual_project_spend_usd": totals["project_total_usd"],
                   "actual_run_007_spend_usd": totals["run_007_total_usd"],
                   "estimated_pending_spend_usd": sum(float(x["estimated_cost_usd"]) for x in plan if x["planned_api_call"] == "Y"),
                   "actual_cost_source": "cache/api_usage.jsonl provider-reported cost; reference-rate estimate when provider usage omits cost"},
        "api_call_count": {"project_ledger_entries": totals["project_api_call_count"],
                           "run_007_ledger_entries": totals["run_007_api_call_count"],
                           "api_calls_this_execution": api_calls_this_execution,
                           "actual_calls_this_execution": api_calls_this_execution,
                           "planned_task_calls": sum(x["request_kind"] == "task" and x["planned_api_call"] == "Y" for x in plan),
                           "planned_relevance_calls": sum(x["request_kind"] == "relevance" for x in plan)},
        "coverage_by_condition": {c: {"complete_program_soc_pairs": complete_counts[c],
                "task_rows": sum(int(r["n_tasks"]) for r in coverage if r["condition"] == c),
                "expected_program_soc_pairs": expected_pairs} for c in "ABC"},
        "composite": "not_computed",
        "outputs": ["task_packets/", "relevance_packets/", "task_judgments_by_condition.csv",
                    "occupation_relevance_judgments.csv", "api_usage.csv", "round7_call_usage.csv",
                    "api_call_plan.csv", "task_coverage_by_condition.csv", "program_comparison.csv",
                    "judgment_transitions.csv", "evidence_attribution.csv", "negative_control_audit.csv",
                    "reliability_results.csv", "manual_review_worklist.csv", "run_manifest.json",
                    "run_status.json"]}
    manifest["api_calls_this_execution"] = api_calls_this_execution
    # Preserve the deterministic preparation manifest (source hashes, protected
    # historical files, panels, reuse policy) instead of overwriting it.
    if (out / "run_manifest.json").is_file():
        try:
            prior = json.loads((out / "run_manifest.json").read_text(encoding="utf-8"))
            # Keep the first-seen preparation block across repeated runs.
            manifest["preparation"] = (prior.get("preparation")
                                       or {k: v for k, v in prior.items() if k != "preparation"})
        except Exception:
            manifest.setdefault("preparation_error", "existing run_manifest.json could not be parsed")
    atomic_json(out / "run_manifest.json", manifest)
    atomic_json(out / "run_status.json", {"status": manifest["status"], "updated_at_utc": now,
                "offline": not execute, "failures": failures,
                "call_status": status_by_call, "task_coverage_by_condition": manifest["coverage_by_condition"],
                "relevance_completed": len(rel_by), "relevance_expected": relevance_expected})
    report = ["# Round 7 Task judging runner status", "",
        "The runner is offline by default. This run wrote request packets and a resumable call plan; no API calls are made without `--execute`.", "",
        "## Method", "",
        "- A/B/C are separate per-program/SOC two-stage Task judgments using the exact imported Round 6.3 AOC rubric. A uses only learning outcomes as competency evidence. B adds the official program description as context only. C adds at most two deterministic excerpts of at most 500 characters per Task from verified required-all-pathways course descriptions; course titles are omitted and are not evidence.",
        "- Every positive requires an exact PLO quote, or in C an exact quote from the cited eligible course code and that Task's supplied excerpt. Fixed complete Task denominators and O*NET IM weights are preserved.",
        "- Occupational relevance is separate from Task Coverage: exactly one planned call per program/SOC (including negative controls), plus the Madera relevance-only 45-1011.00 call. The off-panel relevance-only SOC is not a normal retrieval candidate or Task-coverage row.",
        "- No composite is computed. Negative-control tasks remain in their fixed denominators.", "",
        "## Fixed SOC panels", "", panel_note, "",
        "## Historical reuse gate", "",
        json.dumps(reuse_audit, ensure_ascii=False, indent=2), "",
        "## Coverage by condition", "",
        json.dumps(manifest["coverage_by_condition"], indent=2), "",
        "## Spend and calls", "",
        f"Actual project spend recorded in the ledger: ${totals['project_total_usd']:.8f}; Round 7-labelled ledger spend: ${totals['run_007_total_usd']:.8f}. No budget cap is enforced. Pending spend is an estimate, not a cap.",
        f"Actual API calls this execution: {api_calls_this_execution}; planned Task calls: {manifest['api_call_count']['planned_task_calls']}; planned relevance calls: {manifest['api_call_count']['planned_relevance_calls']}.", "",
        "## Pending", "",
        "Use `--execute` to send calls. Reliability remains a review worklist; no repeat calls are silently started. Run artifacts are written atomically and exact cached calls/complete per-condition rows are reused on resume.", ""]
    atomic_write(out / "run_status.md", "\n".join(report).encode("utf-8"))
    print(f"Round 7 status={manifest['status']} | reuse: " + "; ".join(
        f"{pid} {len(v.get('reused_socs', []))} SOC / {v.get('reused_rows', 0)} Task rows"
        for pid, v in reuse_audit.items()))
    print(f"Fixed panels: {expected_pairs} program/SOC pairs; relevance packets: {relevance_expected}; A/B/C coverage rows={len(coverage)}")
    print(f"API calls this execution={api_calls_this_execution}; actual project spend=${totals['project_total_usd']:.8f}; pending estimate=${manifest['budget']['estimated_pending_spend_usd']:.6f}; cap=none")
    print(f"Packets: {out / 'task_packets'} and {out / 'relevance_packets'}; call plan: {out / 'api_call_plan.csv'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
