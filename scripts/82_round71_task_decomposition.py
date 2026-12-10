#!/usr/bin/env python
"""Round 7.1 Phase 4 — deterministic O*NET Task component decomposition.

Rule-based and fully reproducible: no model calls. Splits a Task statement into
  primary action / occupational object / central purpose / additional actions /
  required methods or tools / contextual qualifiers / optional examples.

Design rules (Phase 4 of the Round 7.1 brief):
  * clauses introduced by "including", "such as", "e.g.", "for example",
    "like" are OPTIONAL EXAMPLES, never requirements;
  * the original Task stays the scoring unit with its original Importance
    weight -- components are never split into extra denominator items;
  * only one primary action is chosen (the first main-clause finite verb);
    further same-level verbs are "additional actions", which is what makes a
    Task multi-component.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R7 = ROOT / "outputs" / "run_007"
OUT = ROOT / "outputs" / "run_007_1"
RULE_VERSION = "task_decomp_v1.0"

# occupational verbs (lemmatized), ordered by typical primacy
VERBS = {
    "administer", "analyze", "apply", "assess", "assist", "audit", "calculate",
    "collect", "communicate", "compare", "conduct", "consult", "confer",
    "construct", "control", "coordinate", "counsel", "create", "decide",
    "design", "develop", "direct", "display", "document", "drive", "determine",
    "diagnose", "edit", "establish", "evaluate", "examine", "estimate",
    "monitor", "implement", "improve", "inspect", "install", "instruct",
    "interpret", "interview", "identify", "maintain", "manage", "measure",
    "modify", "monitor", "notify", "observe", "operate", "order", "organize",
    "perform", "plan", "position", "prepare", "prescribe", "process",
    "produce", "program", "propose", "protect", "provide", "recommend",
    "record", "recruit", "regulate", "release", "repair", "report",
    "represent", "research", "resolve", "review", "revise", "schedule",
    "select", "sell", "set", "solve", "specify", "spray", "start", "supervise",
    "supply", "train", "transfer", "treat", "update", "utilize", "verify",
    "view", "write", "manipulate", "engage", "participate", "inform",
    "influence", "compile", "compute", "configure", "contribute", "deliver",
    "demonstrate", "diagnose", "draft", "enter", "ensure", "exercise",
    "explain", "extract", "follow", "gather", "generate", "guide", "handle",
    "influence", "initiate", "interact", "interpret", "intervene", "involve",
    "issue", "judge", "label", "lead", "lecture", "load", "locate", "market",
    "mediate", "negotiate", "orient", "outline", "oversee", "participate",
    "patrol", "persuade", "photograph", "place", "print", "prioritize",
    "profile", "project", "promote", "propose", "prove", "purchase", "rank",
    "rate", "reach", "realize", "receive", "recognize", "reconcile", "recover",
    "recruit", "refer", "refine", "rehabilitate", "rely", "remedy", "render",
    "renew", "repair", "reproduce", "request", "require", "reserve", "reside",
    "resist", "respond", "restore", "restrict", "retain", "retire", "retrieve",
    "reveal", "review", "revise", "reward", "safeguard", "scan", "search",
    "secure", "seek", "serve", "share", "sign", "sort", "specialize", "specify",
    "simulate", "sketch", "speak", "speculate", "standardize", "stimulate",
    "streamline", "structure", "submit", "subscribe", "substitute", "summarize",
    "supervise", "supplement", "supply", "support", "surround", "survey",
    "sustain", "symbolize", "systematize", "tabulate", "tailor", "target",
    "teach", "terminate", "test", "track", "trade", "transcribe", "translate",
    "transmit", "transport", "treat", "trigger", "troubleshoot", "tutor",
    "undergo", "underline", "unify", "unite", "update", "upgrade", "uphold",
    "utilize", "validate", "value", "verify", "view", "visit", "visualize",
    "weigh", "welcome", "wire", "witness", "work", "write", "yield",
}

EXAMPLE_MARKERS = re.compile(
    r"\b(?:including|such as|e\.g\.|eg\b|for example|like|namely)\b", re.I)
PURPOSE = re.compile(r"\b(?:to|in order to|so as to)\s+([a-z]+)", re.I)
METHODS = re.compile(
    r"\b(?:using|by|with|through|via|according to|based on|in accordance with)\b[^,;]+",
    re.I)
QUALIFIERS = re.compile(
    r"\b(?:in|within|at|for|during|after|before|under|over|upon|from|between|"
    r"among|while|when|if|as)\s+[^,;.]+", re.I)


def split_examples(text: str) -> tuple[str, list[str]]:
    """Return (requirement_text, example_phrases)."""
    examples: list[str] = []
    parts = re.split(r",\s*(?=(?:including|such as)\b)|\s+(?=(?:e\.g\.|for example)\b)",
                     text, flags=re.I)
    head = parts[0]
    for p in parts[1:]:
        m = re.match(r",?\s*((?:including|such as|e\.g\.|for example)\b.*)$",
                     p.strip(), re.I)
        examples.append((m.group(1) if m else p).strip())
    # also handle an inline example that never got its own segment
    m = EXAMPLE_MARKERS.search(head)
    if m:
        examples.append(head[m.start():].strip())
        head = head[:m.start()].rstrip(" ,")
    return head, examples


def find_verbs(text: str) -> list[tuple[int, str]]:
    """Positions + lemmas of recognised occupational verbs in `text`."""
    out = []
    for m in re.finditer(r"[A-Za-z][a-z]+", text):
        w = m.group(0).lower()
        lemma = w[:-2] if w.endswith("ies") else (w[:-1] if w.endswith("s") and w[:-1] in VERBS else w)
        if w in VERBS:
            out.append((m.start(), w))
        elif lemma in VERBS:
            out.append((m.start(), lemma))
    return out


def decompose(task_text: str) -> dict:
    text = re.sub(r"\s+", " ", task_text).strip()
    head, examples = split_examples(text)

    # strip a leading contextual qualifier ("In a health care facility, ...")
    lead = ""
    m = re.match(r"^((?:In|Within|At|Under|During|According to)\s+[^,]{3,60}),\s*",
                 head, re.I)
    if m:
        lead = m.group(1).strip()
        head = head[m.end():]

    verbs = find_verbs(head)
    if not verbs:
        return {
            "primary_action": "", "occupational_object": head.strip(),
            "central_purpose": "", "additional_actions": "",
            "required_methods_or_tools": "", "contextual_qualifiers": lead,
            "optional_examples": " | ".join(examples),
            "example_markers": " | ".join(EXAMPLE_MARKERS.findall(text)),
            "n_distinct_actions": 0, "is_multi_component": "N",
            "decomposition_rule_version": RULE_VERSION,
            "requirement_text": head.strip(),
        }

    first_pos, primary = verbs[0]

    def token_end(pos: int) -> int:
        m = re.match(r"[A-Za-z]+", head[pos:])
        return pos + (m.end() if m else 0)

    # --- group coordinated verbs into one predicate: "Direct, supervise and
    # evaluate ..." is a single predicate with a single object. A comma
    # between two verbs marks a clause boundary, so the group stops there.
    group = [verbs[0]]
    for pos, _v in verbs[1:]:
        seg = head[token_end(group[-1][0]):pos]
        if re.fullmatch(r"[\s]*(?:,|\band\b|\bor\b|,?\s*(?:and|or))+[\s]*", seg, re.I):
            group.append((pos, _v))
        else:
            break
    group_end = token_end(group[-1][0])

    # --- occupational object: everything the primary predicate acts on.
    # Commas inside a noun list ("work activities of medical, nursing, ...
    # personnel") belong to the object, so the object runs until a subordinate
    # marker, not until the first comma. A later clause opened by
    # ", and <verb>" ("... and program environmental control computers")
    # contributes its noun content too, with the clause verb removed.
    raw = head[group_end:]
    raw = re.split(r"\s+to\s+|\s+in order to\s+|\s+that\s+|\s+which\s+|"
                   r"\s+so\s+that\s+", raw, 1, flags=re.I)[0]
    verb_alt = "|".join(sorted(re.escape(v) for v in VERBS))
    raw = re.sub(rf"\s*,?\s*(?:and|or)\s+(?:{verb_alt})\b\s*", " ", raw, flags=re.I)
    raw = re.sub(r"\s*[,;]\s*$", "", raw)
    obj = re.sub(r"\s+", " ", raw).strip(" ,;.")[:400]

    # additional actions: every recognised verb except the primary
    additional = [v for _, v in verbs[1:]]
    # purpose: infinitive purpose clauses
    purposes = [m.group(1) for m in PURPOSE.finditer(head)]
    central_purpose = purposes[0] if purposes else ""
    # methods/tools
    methods = [re.sub(r"\s+", " ", x).strip() for x in METHODS.findall(head)]
    # contextual qualifiers: prepositional phrases not already used as methods
    quals = []
    for q in QUALIFIERS.findall(head):
        q = re.sub(r"\s+", " ", q).strip()
        if not any(q[:20].lower() in mm.lower() for mm in methods) and q != lead:
            quals.append(q)
    if lead:
        quals.insert(0, lead)

    n = len(set(additional)) + 1
    return {
        "primary_action": primary,
        "occupational_object": obj[:400],
        "central_purpose": central_purpose,
        "additional_actions": "|".join(dict.fromkeys(additional)),
        "required_methods_or_tools": " | ".join(methods[:4]),
        "contextual_qualifiers": " | ".join(dict.fromkeys(quals[:5])),
        "optional_examples": " | ".join(examples),
        "example_markers": "|".join(dict.fromkeys(
            x.lower() for x in EXAMPLE_MARKERS.findall(text))),
        "n_distinct_actions": n,
        "is_multi_component": "Y" if n >= 2 else "N",
        "decomposition_rule_version": RULE_VERSION,
        "requirement_text": head.strip(),
    }


def main() -> int:
    with (OUT / "diagnostic_case_selection.csv").open(encoding="utf-8-sig", newline="") as fh:
        sel = list(csv.DictReader(fh))
    rows = []
    for case in sel:
        d = decompose(case["task_text"])
        rows.append({
            "run_id": "run_007_1", "case_id": case["case_id"],
            "diagnostic_group": case["diagnostic_group"],
            "program_id": case["program_id"], "onetsoc_code": case["onetsoc_code"],
            "task_id": case["task_id"], "task_text": case["task_text"],
            "task_importance": case["task_importance"],
            "scoring_unit_preserved": "Y",
            "importance_weight_preserved": "Y",
            **d,
        })
    path = OUT / "task_component_decomposition.csv"
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    print(f"task_component_decomposition.csv: {len(rows)} rows "
          f"({rule_version()})")
    for r in rows:
        print(f'  {r["case_id"]:8s} multi={r["is_multi_component"]} '
              f'actions={r["n_distinct_actions"]:>2} '
              f'primary={r["primary_action"]:<14} '
              f'addl=[{r["additional_actions"][:44]}]')
        print(f'           object={r["occupational_object"][:96]}')
        if r["optional_examples"]:
            print(f'           EXAMPLES({r["example_markers"]}): '
                  f'{r["optional_examples"][:88]}')
    return 0


def rule_version() -> str:
    return RULE_VERSION


if __name__ == "__main__":
    raise SystemExit(main())
