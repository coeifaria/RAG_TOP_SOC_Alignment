#!/usr/bin/env python
"""Coverage, evidence tables, validation and report for a program run.

    uv run --with numpy --with requests python scripts/73_program_report.py \
        --dir outputs/program_37286

Computes weighted Task Coverage in deterministic code from the saved
judgments (never from prose):
    TaskCoverage(s) = sum(task_importance * credit) / sum(task_importance)
over the COMPLETE eligible Core-Task denominator of each judged SOC.
Uncertain = 0.0 credit and is flagged.  Direct-only sensitivity is
reported alongside.  Tasks, GWAs, Skills and Knowledge are never merged
into a composite (project constraint).

Writes into the program directory:
    task_coverage_results.csv   per-SOC coverage and counts
    matched_evidence.csv        every positive row with its objective quote
    manual_review_worklist.csv  uncertain / downgraded / control positives
    alignment_report.html       human-readable report
    run_manifest.json           inputs, hashes, models, cost, checks
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "cache", "api_usage.jsonl")
CREDITS = {"direct": 1.0, "partial": 0.5, "none": 0.0,
           "supporting_knowledge": 0.0, "topical_similarity": 0.0,
           "uncertain": 0.0}


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def wr(p, rows, fields=None):
    if not rows:
        rows = [{"note": "no rows"}]
    f = fields or list(rows[0].keys())
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=f)
        w.writeheader()
        w.writerows(rows)


def fnum(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def qnorm(s):
    return re.sub(r"\s+", " ", (s or "").replace("\u2019", "'")
                  .replace("\u201c", '"').replace("\u201d", '"')).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "outputs",
                                                   "program_37286"))
    args = ap.parse_args()
    D = os.path.abspath(args.dir)

    checks = []

    def chk(name, ok, detail=""):
        checks.append((bool(ok), name, detail))

    profile = json.load(open(os.path.join(D, "program_profile.json"),
                             encoding="utf-8"))
    inv = rd(os.path.join(D, "soc_task_inventory.csv"))
    jud = rd(os.path.join(D, "structured_alignment_judgments.csv"))
    rank = rd(os.path.join(D, "candidate_soc_rankings.csv"))

    jud = [r for r in jud if r.get("draw", "1") in ("1", "", "None")
           and r.get("synthetic", "N") != "Y"]
    inv_key = {(r["onetsoc_code"], r["task_id"]) for r in inv}
    jud_key = {(r["onetsoc_code"], r["task_id"]) for r in jud}
    chk("every inventory task has exactly one primary judgment",
        inv_key == jud_key,
        f"inv={len(inv_key)} jud={len(jud_key)} "
        f"missing={sorted(inv_key - jud_key)[:3]} "
        f"extra={sorted(jud_key - inv_key)[:3]}")
    chk("no duplicate (soc, task) judgments",
        len(jud_key) == len(jud), f"{len(jud) - len(jud_key)} duplicates")

    by_task = {(r["onetsoc_code"], r["task_id"]): r for r in jud}
    inv_by_soc = defaultdict(list)
    for r in inv:
        inv_by_soc[r["onetsoc_code"]].append(r)

    # -------------------------------------------------- coverage per SOC
    plos = {r["objective_id"]: r["text"]
            for r in rd(os.path.join(D, "program_learning_objectives.csv"))}
    results, evidence, worklist = [], [], []
    bad_credit = []

    for soc, items in inv_by_soc.items():
        rows = [by_task.get((soc, it["task_id"])) for it in items]
        missing = [it["task_id"] for it, j in zip(items, rows) if not j]
        jrows = [j for j in rows if j]
        den = sum(fnum(it["task_importance"]) for it in items)
        num = 0.0
        n_direct = n_partial = n_unc = n_flag = 0
        cls = Counter()
        for it, j in zip(items, rows):
            if not j:
                continue
            c = fnum(j["credit"], -1.0)
            if c not in (0.0, 0.5, 1.0):
                bad_credit.append((soc, it["task_id"], j["credit"]))
            cv = j["validated_classification"]
            cls[cv] += 1
            im = fnum(it["task_importance"])
            num += im * max(c, 0.0)
            n_direct += c == 1.0
            n_partial += c == 0.5
            n_unc += (cv == "uncertain" or j.get("validation_status", "")
                      == "flagged_for_adjudication")
            n_flag += j.get("downgraded_by_validator") == "Y" or \
                j.get("validation_status", "") != "auto_validated"
            if c > 0:
                evidence.append({
                    "program_id": j["program_id"],
                    "onetsoc_code": soc,
                    "occupation_title": it["occupation_title"],
                    "task_id": it["task_id"],
                    "task_importance": it["task_importance"],
                    "task_text": it["task_text"],
                    "credit": c,
                    "classification": cv,
                    "proposed_classification": j["proposed_classification"],
                    "validation_status": j["validation_status"],
                    "downgraded_by_validator": j["downgraded_by_validator"],
                    "objective_ids": j["supporting_plo_ids"],
                    "evidence_quote": j["evidence_quote"],
                    "evidence_specificity": j["evidence_specificity"],
                    "principal_action_alignment":
                        j["principal_action_alignment"],
                    "object_alignment": j["object_alignment"],
                    "context_alignment": j["context_alignment"],
                    "cross_domain_transfer": j["cross_domain_transfer"],
                    "is_negative_control": j["is_negative_control"],
                    "explanation": j["explanation"],
                })
            if cv == "uncertain" or c == 0.0 and j.get(
                    "validation_status", "") == "flagged_for_adjudication" \
                    or (c > 0 and j["is_negative_control"] == "Y") \
                    or j.get("downgraded_by_validator") == "Y":
                worklist.append({
                    "program_id": j["program_id"],
                    "onetsoc_code": soc,
                    "occupation_title": it["occupation_title"],
                    "task_id": it["task_id"],
                    "task_importance": it["task_importance"],
                    "task_text": it["task_text"],
                    "validated_classification": cv,
                    "credit": c,
                    "reason": (
                        "negative-control positive" if c > 0 and
                        j["is_negative_control"] == "Y" else
                        "downgraded_by_validator" if
                        j.get("downgraded_by_validator") == "Y" else
                        "uncertain_classification" if cv == "uncertain" else
                        "flagged"),
                    "evidence_quote": j["evidence_quote"],
                    "objective_ids": j["supporting_plo_ids"],
                    "explanation": j["explanation"],
                })

        coverage = round(num / den, 6) if den > 0 and not missing else None
        direct_only = round(sum(
            fnum(it["task_importance"]) *
            (1.0 if by_task.get((soc, it["task_id"]), {}).get(
                "validated_classification") == "direct" else 0.0)
            for it in items) / den, 6) if den > 0 else None
        results.append({
            "program_id": profile["program_key"],
            "onetsoc_code": soc,
            "soc6": soc[:7],
            "occupation_title": items[0]["occupation_title"],
            "soc_group": items[0].get("soc_group", ""),
            "retrieval_rank": next(
                (r["retrieval_rank"] for r in rank
                 if r["onetsoc_code"] == soc), ""),
            "n_tasks": len(items),
            "n_judged": len(jrows),
            "denominator_importance": round(den, 4),
            "task_coverage_weighted": (
                "not_evaluable" if coverage is None else coverage),
            "direct_only_coverage": (
                "not_evaluable" if direct_only is None else direct_only),
            "n_direct": n_direct,
            "n_partial": n_partial,
            "n_zero_credit": len(jrows) - n_direct - n_partial,
            "n_uncertain": n_unc,
            "n_validator_flagged": n_flag,
            "n_missing_judgments": len(missing),
            "is_negative_control": items[0].get("soc_group", "") ==
            "distant_negative_control",
            "classifications": json.dumps(dict(cls), sort_keys=True),
        })

    numeric = [r for r in results
               if r["task_coverage_weighted"] != "not_evaluable"]
    numeric.sort(key=lambda r: (-r["task_coverage_weighted"],
                                int(r["retrieval_rank"] or 99)))
    for i, r in enumerate(numeric, start=1):
        r["coverage_rank"] = i
    for r in results:
        r.setdefault("coverage_rank", "")
    ordered = numeric + [r for r in results if r not in numeric]
    results = ordered

    chk("no bad credit values", not bad_credit, str(bad_credit[:3]))
    chk("coverage values within [0, 1]",
        all(0.0 <= float(r["task_coverage_weighted"]) <= 1.0
            for r in numeric))
    chk("negative controls present and flagged in the results table",
        any(r["is_negative_control"] for r in results),
        str([r["onetsoc_code"] for r in results
             if r["is_negative_control"]]))

    # ------------------------------------------ evidence rule verification
    ev_fail = []
    for e in evidence:
        ids = [i.strip() for i in str(e["objective_ids"]).replace(
            "|", " ").replace(",", " ").split() if i.strip()]
        if not ids or not qnorm(e["evidence_quote"]):
            ev_fail.append((e["soc6"], e["task_id"], "missing ids/quote"))
            continue
        ok = any(qnorm(e["evidence_quote"]) in qnorm(plos.get(i, ""))
                 for i in ids)
        if not ok:
            ev_fail.append((e["soc6"], e["task_id"], ids))
    chk("every positive match quotes a verbatim substring of a cited PLO",
        not ev_fail, str(ev_fail[:3]))

    # ------------------------------------------------------- no composite
    all_fields = set()
    for p in ("task_coverage_results.csv", "matched_evidence.csv"):
        rows = rd(os.path.join(D, p)) if os.path.exists(
            os.path.join(D, p)) else []
        all_fields |= set(rows[0].keys() if rows else [])
    chk("no composite / merged score field is ever produced",
        not any("composite" in f.lower() for f in all_fields))

    wr(os.path.join(D, "task_coverage_results.csv"), results)
    wr(os.path.join(D, "matched_evidence.csv"), evidence,
       list(evidence[0].keys()) if evidence else None)
    wr(os.path.join(D, "manual_review_worklist.csv"), worklist,
       list(worklist[0].keys()) if worklist else ["note"])

    # --------------------------------------------------------- manifest
    spend_now = 0.0
    if os.path.exists(LEDGER):
        for line in open(LEDGER, encoding="utf-8"):
            try:
                spend_now += float(json.loads(line).get("cost_usd", 0.0) or
                                   0.0)
            except (ValueError, KeyError, TypeError):
                pass
    inputs = {}
    audit_p = os.path.join(D, "metadata_normalization.json")
    for f in ("program_profile.json", "program_learning_objectives.csv",
              "soc_task_inventory.csv", "structured_alignment_judgments.csv",
              "structured_alignment_scores.csv",
              "candidate_soc_rankings.csv",
              "embedding_retrieval_matches.csv"):
        p = os.path.join(D, f)
        if os.path.exists(p):
            inputs[f] = sha(p)
    manifest = {
        "run_id": os.path.basename(D),
        "program": {k: profile.get(k) for k in
                    ("program_key", "program_title", "award", "major_code",
                     "college", "coci_control_number", "top_code",
                     "cip_code", "objective_count", "source_page")},
        "objective_texts": [o["text"] for o in profile["objectives"]],
        "models": {"judge": "openai/gpt-6-luna",
                   "embedding": "voyageai/voyage-4-large"},
        "prompt_version": "pca_aoc_v1.0",
        "rubric_version": "r63_calibration_v1",
        "coverage_formula": "sum(task importance * credit) / "
                            "sum(task importance)",
        "labels": {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
                   "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0},
        "n_socs_judged": len(inv_by_soc),
        "n_tasks": len(inv),
        "n_positive_matches": len(evidence),
        "n_manual_review_rows": len(worklist),
        "controls": [r["onetsoc_code"] for r in results
                     if r["is_negative_control"]],
        "cumulative_api_usd": round(spend_now, 6),
        "project_cap_usd": "unlimited (the user lifted the $2.00 ceiling "
                           "on 2026-11-02; spend is still reported every run)",
        "input_sha256": inputs,
        "tests": {"n_checks": len(checks),
                  "n_passed": sum(1 for ok, _, _ in checks if ok)},
        "composite": "not_computed",
        "metadata_normalization": (
            json.load(open(audit_p, encoding="utf-8"))
            if os.path.exists(audit_p) else None),
    }
    with open(os.path.join(D, "run_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    # ------------------------------------------------------------- report
    npass = sum(1 for ok, _, _ in checks if ok)
    top_rank = {r["onetsoc_code"]: r["retrieval_rank"] for r in rank}
    title = profile["program_title"]

    def tr(cells):
        return "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>"
                                for c in cells) + "</tr>"

    cov_rows = "\n".join(tr([
        r["coverage_rank"] or "-", r["onetsoc_code"], r["occupation_title"],
        top_rank.get(r["onetsoc_code"], "-"),
        f"{r['task_coverage_weighted']}",
        f"{r['direct_only_coverage']}", r["n_tasks"], r["n_direct"],
        r["n_partial"], r["n_zero_credit"], r["n_uncertain"],
        "control" if r["is_negative_control"] else ""]) for r in results)
    ev_rows = "\n".join(tr([
        e["soc6"], e["task_id"], e["credit"], e["classification"],
        e["objective_ids"], qnorm(e["evidence_quote"])[:180],
        e["object_alignment"], e["context_alignment"],
        "Y" if e["downgraded_by_validator"] == "Y" else ""
    ]) for e in sorted(evidence,
                       key=lambda x: (x["onetsoc_code"],
                                      -float(x["credit"]))))
    controls_pos = [e for e in evidence if e["is_negative_control"] == "Y"]
    ev_block = ("<p class='meta'>No positive matches.</p>"
                if not evidence else f"""
<table><thead><tr><th>SOC</th><th class="num">task</th><th class="num">credit</th>
<th>classification</th><th>objective id</th><th>verbatim objective quote</th>
<th>object alignment</th><th>context</th><th>downgraded</th></tr></thead><tbody>
{ev_rows}</tbody></table>""")
    ctrl_block = ("<strong>Leakage detected: </strong>"
                  + str(len(controls_pos))
                  + " positive(s) on control occupations &mdash; see "
                    "manual review."
                  if controls_pos else
                  "No positive Task matches on the two distant negative "
                  "controls (Accountants 13-2011.00, Software Developers "
                  "15-1252.00). Zero here reflects the judge's own "
                  "outputs &mdash; no rows were excluded.")
    chk_rows = "\n".join(
        f"<li class='{'ok' if ok else 'bad'}'>"
        f"{'PASS' if ok else 'FAIL'} &mdash; {html.escape(name)}"
        + (f" <span class='det'>({html.escape(detail)})</span>"
           if detail and not ok else "") + "</li>"
        for ok, name, detail in checks)
    unc_n = sum(int(r["n_uncertain"]) for r in results)

    # reliability repeat (temperature 0.3), if it has been run
    rel_p = os.path.join(D, "reliability_agreement.json")
    if os.path.exists(rel_p):
        rel = json.load(open(rel_p, encoding="utf-8"))
        soc_agree = "".join(
            f"<tr><td>{html.escape(s)}</td><td>{v}%</td></tr>"
            for s, v in rel["agreement_by_occupation"].items())
        rel_block = f"""<p class="meta">Byte-identical packets re-judged at
temperature 0.3 as an independent draw ({rel['n_paired_tasks']} paired tasks).
Stability measure only &mdash; agreement is not accuracy.</p>
<table><thead><tr><th>measure</th><th>value</th></tr></thead><tbody>
<tr><td>exact classification agreement</td><td>{rel['exact_classification_pct']}%</td></tr>
<tr><td>positive-vs-zero agreement</td><td>{rel['positive_vs_zero_agreement_pct']}%</td></tr>
<tr><td>positives, primary vs repeat</td><td>{rel['primary_positive_count']} vs {rel['repeat_positive_count']}</td></tr>
<tr><td>label transitions</td><td>{html.escape(str(rel['label_transitions'] or 'none'))}</td></tr>
</tbody></table>
<table><thead><tr><th>SOC</th><th>exact agreement</th></tr></thead><tbody>{soc_agree}</tbody></table>"""
    else:
        rel_block = ("<p class='meta'>Reliability repeat not run for this "
                     "program.</p>")

    doc = f"""<!doctype html><html><head><meta charset="utf-8">
<title>Program alignment: {html.escape(title)} ({profile['college']} {profile['coci_control_number']})</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:2rem auto;max-width:1080px;color:#1a1a1a;padding:0 1rem;line-height:1.45}}
h1{{font-size:1.5rem;margin-bottom:.2rem}} h2{{margin-top:2rem;border-bottom:2px solid #e3e3e3;padding-bottom:.25rem;font-size:1.15rem}}
table{{border-collapse:collapse;width:100%;font-size:.85rem}} th,td{{border:1px solid #ddd;padding:.4rem .5rem;text-align:left;vertical-align:top}}
th{{background:#f5f5f5;position:sticky;top:0}} tr:nth-child(even){{background:#fafafa}}
td.num,th.num{{text-align:right;font-variant-numeric:tabular-nums}}
.meta{{color:#555;font-size:.9rem}} .badge{{display:inline-block;background:#eef;border:1px solid #ccd;padding:.1rem .5rem;border-radius:.6rem;margin-right:.4rem;font-size:.8rem}}
ul.checks{{list-style:none;padding-left:0}} ul.checks li{{padding:.3rem .5rem;border-left:4px solid #4a4;margin:.2rem 0;background:#f7fff7}}
ul.checks li.bad{{border-left-color:#c33;background:#fff6f6;font-weight:600}}
.det{{color:#777;font-weight:400;font-size:.85rem}}
.note{{background:#fffbe8;border:1px solid #e8d98a;padding:.7rem 1rem;border-radius:.4rem}}
code{{background:#f2f2f2;padding:.1rem .3rem;border-radius:.2rem}}
.quote{{font-style:italic;color:#333}}
</style></head><body>
<h1>Program-to-O*NET alignment &mdash; {html.escape(title)}</h1>
<p class="meta">{html.escape(profile['college'])} &middot; control {profile['coci_control_number']}
 &middot; major {html.escape(str(profile['major_code']))} &middot; {html.escape(profile['award'])}<br>
TOP <code>{html.escape(profile['top_code'])}</code> &middot; CIP <code>{html.escape(profile['cip_code'])}</code>
 &middot; PLOs: {profile['objective_count']} from <code>{html.escape(profile['source_file'])}</code>
 &middot; catalog {html.escape(profile['catalog'])}</p>
<p><span class="badge">judge openai/gpt-6-luna</span>
<span class="badge">prompt pca_aoc_v1.0 (Round 6.3 AOC rubric)</span>
<span class="badge">temperature 0.0</span>
<span class="badge">embeddings voyage-4-large</span>
<span class="badge">cumulative ${manifest['cumulative_api_usd']:.4f} / $2.00</span>
<span class="badge">composite: not computed</span></p>

<h2>1. Program learning objectives (verbatim, unedited)</h2>
<ol>{''.join(f'<li>{html.escape(o["text"])}</li>' for o in profile["objectives"])}</ol>

<h2>2. Candidate retrieval (title + objectives vs {len(rank)} ranked SOCs)</h2>
<p class="meta">Top 30 retrieved &mdash; full ranking in <code>candidate_soc_rankings.csv</code>.
Primary score = mean over objectives of each objective's max core-task cosine.
Judged: the top 10 plus the two standing protocol negative controls.</p>

<h2>3. Task Coverage by occupation (weighted, complete denominators)</h2>
<table><thead><tr><th class="num">rank</th><th>SOC</th><th>occupation</th>
<th class="num">retrieval rk</th><th class="num">coverage</th>
<th class="num">direct-only</th><th class="num">#tasks</th>
<th class="num">direct</th><th class="num">partial</th><th class="num">zero</th>
<th class="num">uncertain</th><th>note</th></tr></thead>
<tbody>
{cov_rows}
</tbody></table>
<p class="meta">Coverage = &Sigma;(task importance &times; credit) / &Sigma;(task importance)
over every eligible Core Task of that occupation. Credits: direct 1.0, partial 0.5,
all other labels 0.0 (uncertain flagged, never credited).</p>

<h2>4. Positive matches &mdash; every credited Task with its objective evidence</h2>
{ev_block}

<h2>5. Negative-control audit</h2>
<p>{ctrl_block}</p>

<h2>6. Validation checks ({npass}/{len(checks)} passed)</h2>
<ul class="checks">{chk_rows}</ul>

<h2>7. Reliability repeat (independent re-draw, temperature 0.3)</h2>
{rel_block}

<h2>8. Manual review worklist</h2>
<p>{len(worklist)} row(s) in <code>manual_review_worklist.csv</code>
(uncertain: {unc_n}, control positives: {len(controls_pos)}). Reviewing them
against the catalog transcript is the human ground-truth step.</p>

<div class="note"><strong>Interpretation limits.</strong>
These percentages are documented objective support in source PLOs &mdash; not measured
graduate competency or occupational readiness. The LLM label is a judgment, not a
calibrated probability. Tasks, GWAs, Skills and Knowledge are reported separately
and never merged. Crosswalk/TOP comparison happens only after inference and the
TOP code never entered retrieval or judging.</div>

<h2>9. Reproduce</h2>
<pre>uv run python scripts/71_program_profile.py --college {profile['college']} --control {profile['coci_control_number']} --transcript {profile['catalog']} --page {profile['source_page']}
uv run --with numpy --with requests python scripts/72_program_retrieve.py --profile outputs/{os.path.basename(D)}/program_profile.json
uv run --with numpy --with requests python scripts/65_round63_evaluate.py --config config_program_run.json --plos outputs/{os.path.basename(D)}/program_learning_objectives.csv --inventory outputs/{os.path.basename(D)}/soc_task_inventory.csv --out outputs/{os.path.basename(D)}
uv run --with numpy --with requests python scripts/73_program_report.py --dir outputs/{os.path.basename(D)}</pre>
</body></html>"""
    with open(os.path.join(D, "alignment_report.html"), "w",
              encoding="utf-8") as fh:
        fh.write(doc)

    print(f"{npass}/{len(checks)} program-report checks passed")
    for ok, name, detail in checks:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    print(f"\nTask Coverage (weighted) for {title}:")
    print(f"{'rk':>3} {'SOC':<11} {'cov':>7} {'dir':>7} {'T':>3} {'+':>3} "
          f"{'½':>3} {'unc':>3}  occupation")
    for r in results:
        cov = r["task_coverage_weighted"]
        print(f"{str(r['coverage_rank'] or '-'):>3} {r['onetsoc_code']:<11} "
              f"{str(cov):>7} {str(r['direct_only_coverage']):>7} "
              f"{r['n_tasks']:>3} {r['n_direct']:>3} {r['n_partial']:>3} "
              f"{r['n_uncertain']:>3}  {r['occupation_title']}"
              + ("  [CONTROL]" if r["is_negative_control"] else ""))
    print(f"\npositive matches: {len(evidence)} | manual review rows: "
          f"{len(worklist)} | cumulative ${manifest['cumulative_api_usd']:.4f}")
    print(f"wrote task_coverage_results.csv, matched_evidence.csv, "
          f"manual_review_worklist.csv, alignment_report.html, "
          f"run_manifest.json in {D}")
    return 0 if npass == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())