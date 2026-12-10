#!/usr/bin/env python
"""Round 7.1 Phase 13 — interactive HTML + Markdown research report.

Offline. Renders outputs/run_007_1 artifacts into
reports/round_007_1/task_matching_calibration.{html,md} and methodology.md.
"""
from __future__ import annotations

import csv
import html
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R7 = ROOT / "outputs" / "run_007"
OUT = ROOT / "outputs" / "run_007_1"
REP = ROOT / "reports" / "round_007_1"
POSITIVE = {"direct", "partial"}
CREDIT = {"direct": 1.0, "partial": 0.5, "supporting_knowledge": 0.0,
          "topical_similarity": 0.0, "none": 0.0, "uncertain": 0.0}


def rd(p: Path) -> list[dict]:
    if not p.is_file():
        return []
    with p.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def esc(x) -> str:
    return html.escape(str(x if x is not None else ""))


def load_jsonl(p: Path) -> list[dict]:
    if not p.is_file():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    REP.mkdir(parents=True, exist_ok=True)
    comp = rd(OUT / "rubric_comparison.csv")
    trans = rd(OUT / "classification_transitions.csv")
    rel = rd(OUT / "reliability_comparison.csv")
    hold = rd(OUT / "holdout_validation.csv")
    hca = rd(OUT / "hca_disputed_tasks.csv")
    pca = rd(OUT / "pca_program_comparison.csv")
    ctl = rd(OUT / "negative_control_audit.csv")
    decomp = rd(OUT / "task_component_decomposition.csv")
    trace = rd(OUT / "historical_evidence_trace.csv")
    audit = rd(OUT / "course_evidence_retrieval_audit.csv")
    excluded = rd(OUT / "excluded_relevant_evidence.csv")
    sel = rd(OUT / "diagnostic_case_selection.csv")
    holdsel = rd(OUT / "holdout_case_selection.csv")
    judgments = load_jsonl(OUT / "rubric_judgments.jsonl")
    dm = rd(OUT / "methodology_decision_matrix.csv")

    def ag(a_key, b_key, rows=None):
        rows = rows if rows is not None else comp
        n = e = pz = 0
        for r in rows:
            a, b = r.get(a_key, ""), r.get(b_key, "")
            if not a or not b:
                continue
            n += 1
            e += int(a == b)
            pz += int((a in POSITIVE) == (b in POSITIVE))
        return n, e, pz

    stats = {
        "R0_R1": ag("R0_historical_A", "R1_classification"),
        "R1_R2": ag("R1_classification", "R2_classification"),
        "R2_R2x1": ag("R2_classification", "R2x1_classification"),
        "R2_R2x2": ag("R2_classification", "R2x2_classification"),
        "R2x1_R2x2": ag("R2x1_classification", "R2x2_classification"),
        "R2C_R3": ag("R2C_classification", "R3_classification"),
    }
    n_diag = sum(1 for r in comp if r["case_set"] == "diagnostic")
    n_hold = sum(1 for r in comp if r["case_set"] == "holdout")
    gained = sum(1 for r in comp
                 if (r["R1_classification"] or r["H1_classification"]) not in POSITIVE
                 and (r["R2_classification"] or r["H2_classification"]) in POSITIVE)
    lost = sum(1 for r in comp
               if (r["R1_classification"] or r["H1_classification"]) in POSITIVE
               and (r["R2_classification"] or r["H2_classification"]) not in POSITIVE)
    ctl_positive = sum(1 for r in ctl if r.get("any_positive_under_v11") == "Y")
    excl_c = [r for r in excluded if r["condition"] == "C"]
    c_no_evidence = [t for t in trace if t["condition"] == "C"
                     and int(t["E1_n_excerpts"]) == 0]

    # ---------------- Markdown -------------------------------------
    L: list[str] = []
    L.append("# Round 7.1 — Task Matching Calibration and Curriculum Evidence Audit\n")
    L.append("Diagnostic calibration of the Round 6.3 action–object–context rubric. "
             "**Round 7 results are unchanged**; everything here is a new, separate "
             "experiment in `outputs/run_007_1/`.\n")
    L.append("## Headline\n")
    L.append(f"- Diagnostic cases: **{n_diag}** · holdout cases: **{n_hold}** · "
             f"judgment records: **{len(judgments)}**")
    L.append(f"- Baseline re-evaluation reproduces history: **R0→R1 "
             f"{stats['R0_R1'][1]}/{stats['R0_R1'][0]} exact**")
    L.append(f"- Revised rubric changes **{gained + lost}** diagnostic/holdout "
             f"classifications ({gained} gained, {lost} lost positive credit)")
    L.append(f"- Negative-control positives created by v1.1: **{ctl_positive}**")
    L.append(f"- Course evidence never delivered to the judge: "
             f"**{len(c_no_evidence)}** of 15 diagnostic cases in Condition C")
    L.append(f"- Relevant course–task pairs excluded by the retrieval gate: "
             f"**{len(excl_c)}** (0 by packet size limits)\n")

    L.append("## 1. Baseline versus revised rubric\n")
    L.append("| Case | Program | SOC | Task | Stratum | R0 hist | R1 baseline | R2 revised | R2C | R3 (+E2) | Δ credit |")
    L.append("|---|---|---|---:|---|---|---|---|---|---|---:|")
    for r in comp:
        base = r["R1_classification"] or r["H1_classification"]
        rev = r["R2_classification"] or r["H2_classification"]
        mark = " **changed**" if base != rev and base and rev else ""
        L.append(f"| {r['case_id']} | {r['program_id'][:8]} | {r['onetsoc_code']} | "
                 f"{r['task_id']} | {r['stratum']} | {r['R0_historical_A']} | "
                 f"{base or '—'} | {rev or '—'}{mark} | {r['R2C_classification'] or '—'} | "
                 f"{r['R3_classification'] or '—'} | {r['credit_delta_R1_R2'] or '0'} |")
    L.append("")

    L.append("## 2. Agreement summary\n")
    L.append("| Comparison | n | exact | positive-vs-zero | what it isolates |")
    L.append("|---|---:|---:|---:|---|")
    labels = {"R0_R1": "R0 → R1 (unchanged rubric, frozen packet)",
              "R1_R2": "R1 → R2 (**rubric only**)",
              "R2_R2x1": "R2 → repeat 1 (v1.1 repeatability)",
              "R2_R2x2": "R2 → repeat 2 (v1.1 repeatability)",
              "R2x1_R2x2": "repeat 1 → repeat 2 (v1.1 repeatability)",
              "R2C_R3": "R2C → R3 (**expanded verified course evidence**)"}
    for k, (n, e, pz) in stats.items():
        if n:
            L.append(f"| {labels[k]} | {n} | {100*e/n:.1f}% | {100*pz/n:.1f}% | — |")
    L.append("")
    L.append("> Unchanged zero-credit status is *not* evidence of accuracy; the "
             "positive-vs-zero row is the informative one.\n")

    L.append("## 3. Evidence retrieval audit (Condition C)\n")
    L.append("| Case | Eligible courses | Delivered in E1 | Excluded by gate | Judge saw evidence |")
    L.append("|---|---:|---|---|---|")
    for t in c_no_evidence:
        case_rows = [a for a in audit if a["case_id"] == t["case_id"] and a["condition"] == "C"]
        delivered = [a["course_code"] for a in case_rows if a["delivered_in_E1"] == "Y"]
        excl = sorted({a["course_code"] for a in case_rows
                       if a["attribution"] in ("extracted_not_retrieved",
                                               "retrieved_omitted_by_limits")
                       and int(a["overlap_terms"]) >= 2})
        L.append(f"| {t['case_id']} | {t['n_eligible_courses']} | "
                 f"{','.join(delivered) or '**none**'} | {','.join(excl) or '—'} | no |")
    L.append("")
    L.append("Attribution buckets observed in Condition C: "
             + ", ".join(f"`{k}` ({v})" for k, v in
                         sorted(Counter(a["attribution"] for a in audit
                                        if a["condition"] == "C").items())) + ".\n")

    L.append("## 4. Reliability of the revised rubric (two independent repeats)\n")
    if rel:
        n = len(rel)
        exact3 = sum(1 for r in rel if r["exact_all_three"] == "Y")
        pz = sum(1 for r in rel if r["positive_vs_zero_all_three"] == "Y")
        flips = sum(1 for r in rel if r["flips_positive_zero"] == "Y")
        L.append(f"- Cases with all three draws identical: **{exact3}/{n}** "
                 f"({100*exact3/n:.1f}%)")
        L.append(f"- Cases stable on positive-vs-zero across all three: **{pz}/{n}** "
                 f"({100*pz/n:.1f}%)")
        L.append(f"- Cases that flipped positive↔zero between repeats: **{flips}**")
        L.append("\n| Case | draw1 | repeat1 | repeat2 | all exact | flips |")
        L.append("|---|---|---|---|:-:|:-:|")
        for r in rel:
            L.append(f"| {r['case_id']} | {r['R2_draw1']} | {r['R2_repeat1']} | "
                     f"{r['R2_repeat2']} | {r['exact_all_three']} | {r['flips_positive_zero']} |")
    else:
        L.append("_Reliability records not available yet._")
    L.append("")

    L.append("## 5. Disputed HCA tasks\n")
    L.append("> The researcher's provisional labels are shown **separately** and were "
             "never exposed to any judging prompt.\n")
    L.append("| Case | Task | Multi-component | Primary action | R1 | R2 | R3 (+E2) | "
             "Provisional human | Evidence level |")
    L.append("|---|---|:-:|---|---|---|---|---|---|")
    for r in hca:
        L.append(f"| {r['case_id']} | {esc(r['task_text'][:90])}… | {r['is_multi_component']} | "
                 f"{r['primary_action']} | {r['baseline_R1']} | {r['revised_R2']} | "
                 f"{r['revised_R3_with_E2'] or '—'} | _held out_ | {r['evidence_level']} |")
    L.append("")

    L.append("## 6. Madera versus Reedley\n")
    L.append("| Task | SOC | Madera hist | Reedley hist | Madera R2 | Reedley R2 | "
             "divergence persists |")
    L.append("|---:|---|---|---|---|---|:-:|")
    for r in pca:
        if r["program_id"] == "REEDLEY_19456" and r["paired_program"] == "MADERA_43705":
            L.append(f"| {r['task_id']} | {r['onetsoc_code']} | {r['paired_historical_A']} | "
                     f"{r['own_historical_A']} | {r['paired_revised_R2']} | "
                     f"{r['own_revised_R2']} | {r['divergence_persists_under_v11']} |")
        elif r["program_id"] == "MADERA_43705" and not r["paired_program"]:
            L.append(f"| {r['task_id']} | {r['onetsoc_code']} | {r['own_historical_A']} | "
                     f"— | {r['own_revised_R2']} | — | — |")
    L.append("")

    L.append("## 7. Negative controls\n")
    L.append("| Case | Task | R0 | R1 | R2 | R2C | R3 | unsupported positive? |")
    L.append("|---|---|---|---|---|---|---|---|")
    for r in ctl:
        L.append(f"| {r['case_id']} | {esc(r['task_text'][:80])}… | {r['R0_classification'] or '—'} | "
                 f"{r['R1_classification'] or '—'} | {r['R2_classification'] or '—'} | "
                 f"{r['R2C_classification'] or '—'} | {r['R3_classification'] or '—'} | "
                 f"{r['failed_positive_call'] or 'no'} |")
    L.append("")
    L.append("Holdout controls: " + ", ".join(
        f"{r['case_id']} ({r['baseline_R1']}→{r['revised_R2']}, "
        f"preserved={r['revised_zero_preserved']})"
        for r in hold if r["must_stay_zero"] == "Y") + ".\n")

    if dm:
        L.append("## 8. Methodology decision matrix\n")
        L.append("| Criterion | Baseline pca_aoc_v1.0 | Revised aoc_partial_v1.1 | Evidence |")
        L.append("|---|---|---|---|")
        for r in dm:
            L.append(f"| {r['criterion']} | {r['baseline']} | {r['revised']} | "
                     f"{r['evidence']} |")
        L.append("")
        rec = dm[0].get("recommendation", "")
        if rec:
            L.append(f"**Recommendation: {rec}**\n")

    L.append("## 9. Limitations\n")
    L.append("- LLM agreement is not accuracy; no human ground truth exists for these "
             "cases (`human_label` columns are blank by design throughout the project).")
    L.append("- The diagnostic set is predeclared and purposive, **not** a random sample: "
             "its agreement rates are diagnostics, never accuracy estimates.")
    L.append("- Round 7 full-panel coverage percentages are **not** recomputed here; the "
             "revised rubric has been evaluated only on the audited sample.")
    L.append("- `task_decomp_v1.0` is a deterministic heuristic parser; it occasionally "
             "keeps a coordinating conjunction inside the object field.")
    (REP / "task_matching_calibration.md").write_text("\n".join(L), encoding="utf-8")

    # ---------------- HTML -----------------------------------------
    data = {
        "comp": comp, "decomp": decomp, "trace": trace, "audit": audit,
        "excluded": excluded, "rel": rel, "ctl": ctl, "hca": hca,
        "trans": trans, "stats": {k: {"n": v[0], "exact": v[1], "pz": v[2]}
                                  for k, v in stats.items()},
        "summary": {"diagnostic": n_diag, "holdout": n_hold,
                    "judgments": len(judgments), "gained": gained, "lost": lost,
                    "control_positives": ctl_positive,
                    "cases_no_course_evidence": len(c_no_evidence),
                    "excluded_pairs": len(excl_c)},
        "dm": dm,
    }
    h = build_html(data)
    (REP / "task_matching_calibration.html").write_text(h, encoding="utf-8")
    print(f"reports/round_007_1/task_matching_calibration.md   {len(chr(10).join(L))} chars")
    print(f"reports/round_007_1/task_matching_calibration.html {len(h)} chars")
    print(f"summary: {json.dumps(data['summary'])}")
    return 0


def build_html(d: dict) -> str:
    comp = d["comp"]
    decomp = {r["case_id"]: r for r in d["decomp"]}
    trace = {(r["case_id"], r["condition"]): r for r in d["trace"]}
    rows_json = json.dumps([{**r,
                             "decomp": decomp.get(r["case_id"], {}),
                             "trace_C": trace.get((r["case_id"], "C"), {}),
                             "trace_A": trace.get((r["case_id"], "A"), {})}
                            for r in comp], ensure_ascii=False)
    ctl_json = json.dumps(d["ctl"], ensure_ascii=False)
    rel_json = json.dumps(d["rel"], ensure_ascii=False)
    excl_json = json.dumps(d["excluded"], ensure_ascii=False)
    dm_json = json.dumps(d["dm"], ensure_ascii=False)
    stats_json = json.dumps(d["stats"], ensure_ascii=False)
    sum_json = json.dumps(d["summary"], ensure_ascii=False)

    programs = sorted({r["program_id"] for r in comp})
    socs = sorted({r["onetsoc_code"] for r in comp})
    cases = sorted({r["case_id"] for r in comp})

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Round 7.1 — Task Matching Calibration</title>
<style>
:root {{ --fg:#1c1c1c; --muted:#666; --accent:#0b6bcb; --border:#dcdcdc; --card:#f7f8fa; }}
* {{ box-sizing:border-box; }}
body {{ font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif; color:var(--fg);
        margin:0; padding:24px; background:#fff; }}
h1 {{ font-size:22px; margin:0 0 4px; }} h2 {{ font-size:17px; margin:28px 0 8px;
     border-bottom:1px solid var(--border); padding-bottom:4px; }}
h3 {{ font-size:14px; margin:18px 0 6px; color:var(--muted); }}
.sub {{ color:var(--muted); margin-bottom:18px; }}
.filters {{ display:flex; gap:14px; flex-wrap:wrap; align-items:center;
            background:var(--card); border:1px solid var(--border);
            border-radius:6px; padding:10px 12px; margin-bottom:16px; }}
.filters label {{ font-size:12px; color:var(--muted); }}
.filters select,.filters input {{ font:13px inherit; padding:4px 6px;
            border:1px solid var(--border); border-radius:4px; background:#fff; }}
table {{ border-collapse:collapse; width:100%; margin:8px 0 18px; font-size:12.5px; }}
th,td {{ border:1px solid var(--border); padding:5px 7px; text-align:left;
        vertical-align:top; }}
th {{ background:var(--card); position:sticky; top:0; }}
tr:hover td {{ background:#fbfcff; }}
.badge {{ display:inline-block; padding:1px 7px; border-radius:9px; font-size:11px;
          border:1px solid var(--border); background:#fff; }}
.b-direct {{ background:#d7f2dc; border-color:#8fd39d; }}
.b-partial {{ background:#fff2cc; border-color:#e6c766; }}
.b-uncertain {{ background:#ede3f7; border-color:#c3a8e6; }}
.b-none,.b-topical_similarity,.b-supporting_knowledge {{ background:#f1f1f1;
          border-color:#d5d5d5; color:#555; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
          gap:10px; margin:12px 0 4px; }}
.card {{ background:var(--card); border:1px solid var(--border);
         border-radius:6px; padding:10px 12px; }}
.card .n {{ font-size:20px; font-weight:600; }}
.card .k {{ font-size:11.5px; color:var(--muted); }}
.detail {{ background:var(--card); border:1px solid var(--border);
           border-radius:6px; padding:14px; margin:10px 0 20px; }}
.kv {{ display:grid; grid-template-columns:190px 1fr; gap:4px 10px; font-size:13px; }}
.kv dt {{ color:var(--muted); }} .kv dd {{ margin:0; }}
.quote {{ border-left:3px solid var(--accent); padding:4px 0 4px 10px;
          margin:6px 0; font-style:italic; color:#333; }}
.muted {{ color:var(--muted); }} .warn {{ color:#a11; }} .ok {{ color:#176b2c; }}
details {{ margin:8px 0; }} summary {{ cursor:pointer; font-weight:600; }}
small {{ color:var(--muted); }}
</style></head><body>
<h1>Round 7.1 — Task Matching Calibration and Curriculum Evidence Audit</h1>
<div class="sub">Diagnostic calibration of the Round 6.3 action–object–context rubric.
Round 7 results are unchanged; all new work lives in <code>outputs/run_007_1/</code>.</div>

<div class="cards">
  <div class="card"><div class="n">{d['summary']['diagnostic']}</div><div class="k">diagnostic cases</div></div>
  <div class="card"><div class="n">{d['summary']['holdout']}</div><div class="k">holdout cases</div></div>
  <div class="card"><div class="n">{d['summary']['judgments']}</div><div class="k">judgment records</div></div>
  <div class="card"><div class="n">{d['summary']['gained']}</div><div class="k">positives gained by v1.1</div></div>
  <div class="card"><div class="n">{d['summary']['lost']}</div><div class="k">positives lost by v1.1</div></div>
  <div class="card"><div class="n {'warn' if d['summary']['control_positives'] else 'ok'}">{d['summary']['control_positives']}</div><div class="k">control positives under v1.1</div></div>
  <div class="card"><div class="n">{d['summary']['cases_no_course_evidence']}</div><div class="k">cases whose judge saw no course evidence</div></div>
  <div class="card"><div class="n">{d['summary']['excluded_pairs']}</div><div class="k">relevant course–task pairs excluded by the gate</div></div>
</div>

<div class="filters">
  <label>Program <select id="fProg"><option value="">all</option>{''.join(f'<option>{esc(p)}</option>' for p in programs)}</select></label>
  <label>SOC <select id="fSoc"><option value="">all</option>{''.join(f'<option>{esc(s)}</option>' for s in socs)}</select></label>
  <label>Task case <select id="fCase"><option value="">all</option>{''.join(f'<option>{esc(c)}</option>' for c in cases)}</select></label>
  <label>Stratum <select id="fStr"><option value="">all</option>{''.join(f'<option>{esc(s)}</option>' for s in sorted({r['stratum'] for r in comp}))}</select></label>
  <label>Changed under v1.1 <select id="fChg"><option value="">all</option><option value="Y">changed</option><option value="N">unchanged</option></select></label>
  <label><input id="fQ" type="search" placeholder="search task text…"></label>
</div>

<h2>1 · Baseline versus revised rubric</h2>
<table id="t1"><thead><tr>
<th>Case</th><th>Program</th><th>SOC</th><th>Task</th><th>Stratum</th>
<th>multi</th><th>R0 history</th><th>R1 baseline</th><th>R2 revised</th>
<th>R2C</th><th>R3 (+E2)</th><th>Δ credit</th><th></th>
</tr></thead><tbody></tbody></table>

<div id="detail" class="detail"><span class="muted">Select a case row to inspect its
full Task statement, component breakdown, E1/E2 evidence packets, verbatim
quotas and rationales.</span></div>

<h2>2 · Agreement between conditions</h2>
<table id="t2"><thead><tr><th>Comparison</th><th>n</th><th>exact</th>
<th>positive-vs-zero</th><th>isolates</th></tr></thead><tbody></tbody></table>

<h2>3 · Evidence retrieval audit (Condition C)</h2>
<div class="muted">Every diagnostic case and the courses that could have supported it.
<strong>E1</strong> is what Round 7 actually put in the packet; <strong>E2</strong> is
the full verified all-pathway course text.</div>
<table id="t3"><thead><tr><th>Case</th><th>Condition</th><th>Course</th>
<th>Overlap</th><th>Gate</th><th>In E1</th><th>Attribution</th><th>Detail</th>
</tr></thead><tbody></tbody></table>

<h2>4 · Reliability of the revised rubric</h2>
<div class="muted">Two independent re-draws of the identical packet under
<code>aoc_partial_v1.1</code>.</div>
<table id="t4"><thead><tr><th>Case</th><th>draw1</th><th>repeat1</th><th>repeat2</th>
<th>all exact</th><th>positive-vs-zero</th><th>flips</th></tr></thead><tbody></tbody></table>

<h2>5 · Negative controls</h2>
<table id="t5"><thead><tr><th>Case</th><th>Task</th><th>R0</th><th>R1</th>
<th>R2</th><th>R2C</th><th>R3</th><th>unsupported positive</th></tr></thead>
<tbody></tbody></table>

<h2>6 · Methodology decision matrix</h2>
<table id="t6"><thead><tr><th>Criterion</th><th>Baseline</th><th>Revised</th>
<th>Evidence</th></tr></thead><tbody></tbody></table>
<div id="rec"></div>

<h2>7 · Caveats</h2>
<ul>
<li>LLM agreement is not accuracy; <strong>no human ground truth exists</strong> for
these cases (<code>human_label</code> columns are blank by design and were never
shown to a judge).</li>
<li>The diagnostic set is predeclared and purposive, not random — agreement rates
are diagnostics, not accuracy estimates.</li>
<li>Round 7 full-panel coverage is <strong>not</strong> recomputed: the revised rubric
was evaluated only on the audited sample.</li>
</ul>

<script>
const DATA={rows_json}, CTL={ctl_json}, REL={rel_json}, EXCL={excl_json},
      DM={dm_json}, STATS={stats_json}, SUM={sum_json};
const POS=new Set(['direct','partial']);
const cls=s=>`<span class="badge b-${{s}}">${{s||'—'}}</span>`;
const LAB={{R0:'R0 historical',R1:'R1 baseline (pca_aoc_v1.0)',
            R2:'R2 revised (aoc_partial_v1.1)',R2C:'R2C revised + condition C',
            R3:'R3 revised + expanded E2 course evidence'}};
function matches(r){{
  const p=fProg.value,s=fSoc.value,c=fCase.value,st=fStr.value,ch=fChg.value,
        q=fQ.value.toLowerCase();
  if(p&&r.program_id!==p)return false;
  if(s&&r.onetsoc_code!==s)return false;
  if(c&&r.case_id!==c)return false;
  if(st&&r.stratum!==st)return false;
  const base=r.R1_classification||r.H1_classification||'';
  const rev=r.R2_classification||r.H2_classification||'';
  if(ch&&((base!==rev)?'Y':'N')!==ch)return false;
  if(q&&!(r.task_text||'').toLowerCase().includes(q))return false;
  return true;}}
function render(){{
  const rows=DATA.filter(matches);
  t1.tBodies[0].innerHTML=rows.map((r,i)=>{{
    const base=r.R1_classification||r.H1_classification||'',
          rev=r.R2_classification||r.H2_classification||'';
    return `<tr onclick="show(${{DATA.indexOf(r)}})" style="cursor:pointer">
    <td>${{r.case_id}}</td><td>${{r.program_id}}</td><td>${{r.onetsoc_code}}</td>
    <td>${{r.task_id}}</td><td>${{r.stratum}}</td>
    <td>${{r.is_multi_component||'—'}}${{r.n_distinct_actions?'/'+r.n_distinct_actions:''}}</td>
    <td>${{cls(r.R0_historical_A)}}</td><td>${{cls(base)}}</td>
    <td>${{cls(rev)}}${{base&&rev&&base!==rev?' <b>changed</b>':''}}</td>
    <td>${{cls(r.R2C_classification)}}</td><td>${{cls(r.R3_classification)}}</td>
    <td>${{r.credit_delta_R1_R2||'0'}}</td><td>▸</td></tr>`;}}).join('');
}}
function show(i){{
  const r=DATA[i], base=r.R1_classification||r.H1_classification||'',
        rev=r.R2_classification||r.H2_classification||'';
  const ev=(k)=>r[k+'_evidence_source']||'—';
  const q=(k)=>r[k+'_quote']||'';
  const ex=(k)=>r[k+'_explanation']||'';
  const al=(k)=>`action=${{r[k+'_action_align']||'—'}}, object=${{r[k+'_object_align']||'—'}}, context=${{r[k+'_context_align']||'—'}}`;
  const d=r.decomp||{{}}, t=r.trace_C||{{}}, ta=r.trace_A||{{}};
  const del=(t.E1_courses||'').split('|').filter(Boolean);
  const e2=JSON.parse(t.E2_relevance_json||'[]');
  detail.innerHTML=`
  <h3>${{r.case_id}} · ${{r.onetsoc_code}} task ${{r.task_id}} · ${{r.program_id}}</h3>
  <div class="quote"><b>Original O*NET Task:</b> “${{r.task_text}}”</div>
  <dl class="kv">
   <dt>Importance</dt><dd>${{r.task_importance}}</dd>
   <dt>Stratum (predeclared)</dt><dd>${{r.stratum}}</dd>
   <dt>Component breakdown (task_decomp_v1.0)</dt>
     <dd>primary action <b>${{d.primary_action||'—'}}</b> · object <i>${{d.occupational_object||'—'}}</i>
         · additional actions [${{d.additional_actions||'none'}}] · multi-component <b>${{d.is_multi_component||'—'}}</b>
         · purpose ${{d.central_purpose||'—'}}</dd>
   <dt>Optional examples (not requirements)</dt><dd>${{d.optional_examples||'none'}}</dd>
   <dt>E1 packet (Round 7, Condition C)</dt>
     <dd>${{del.length?del.map(c=>'<code>'+c+'</code>').join(', '):'<span class="warn">no course evidence delivered</span>'}}
         · ${{t.n_eligible_courses||0}} course(s) eligible</dd>
   <dt>E2 expanded verified evidence</dt>
     <dd>${{e2.length?e2.map(c=>'<code>'+c.course_code+'</code> ('+c.n_chars+' chars, '+c.n_overlap+' overlap term(s))').join(' · '):'<span class="muted">no all-pathway-required course exists for this program</span>'}}</dd>
  </dl>
  <h3>Classification comparison</h3>
  <table><thead><tr><th>Condition</th><th>Label</th><th>Credit</th><th>Evidence tier</th>
  <th>Alignment</th><th>Quotation</th><th>Rationale</th></tr></thead><tbody>
  <tr><td>R0 historical (Round 7)</td><td>${{cls(r.R0_historical_A)}}</td>
      <td>${{r.R0_credit_A}}</td><td>${{r.R0_evidence_source}}</td><td>—</td>
      <td class="quote">${{r.R0_quote||'—'}}</td><td class="muted">saved result; not re-judged</td></tr>
  <tr><td>R1 baseline, frozen packet</td><td>${{cls(r.R1_classification)}}</td>
      <td>${{r.R1_credit_A!==undefined&&r.R1_credit!==undefined?r.R1_credit:''}}</td>
      <td>${{ev('R1')}}</td><td>${{al('R1')}}</td><td class="quote">${{q('R1')||'—'}}</td>
      <td>${{ex('R1')||'—'}}</td></tr>
  <tr><td><b>R2 revised, same packet</b></td><td>${{cls(r.R2_classification)}}</td>
      <td>${{r.R2_credit}}</td><td>${{ev('R2')}}</td><td>${{al('R2')}}</td>
      <td class="quote">${{q('R2')||'—'}}</td><td>${{ex('R2')||'—'}}</td></tr>
  <tr><td>R2C revised, condition C</td><td>${{cls(r.R2C_classification)}}</td>
      <td>${{r.R2C_credit}}</td><td>${{ev('R2C')}}</td><td>${{al('R2C')}}</td>
      <td class="quote">${{q('R2C')||'—'}}</td><td>${{ex('R2C')||'—'}}</td></tr>
  <tr><td>R3 revised + expanded E2</td><td>${{cls(r.R3_classification)}}</td>
      <td>${{r.R3_credit}}</td><td>${{ev('R3')}}</td><td>${{al('R3')}}</td>
      <td class="quote">${{q('R3')||'—'}}</td><td>${{ex('R3')||'—'}}</td></tr>
  <tr><td>R2 repeat 1</td><td>${{cls(r.R2x1_classification)}}</td><td>${{r.R2x1_credit}}</td>
      <td>${{ev('R2x1')}}</td><td>${{al('R2x1')}}</td><td class="quote">${{q('R2x1')||'—'}}</td>
      <td>${{ex('R2x1')||'—'}}</td></tr>
  <tr><td>R2 repeat 2</td><td>${{cls(r.R2x2_classification)}}</td><td>${{r.R2x2_credit}}</td>
      <td>${{ev('R2x2')}}</td><td>${{al('R2x2')}}</td><td class="quote">${{q('R2x2')||'—'}}</td>
      <td>${{ex('R2x2')||'—'}}</td></tr>
  </tbody></table>
  <div class="muted">Provisional human label: <i>held out by design</i> — never shown to the judge.</div>`;
}}
function tables(){{
  const pct=(a)=>a.n?(100*a.exact/a.n).toFixed(1)+'%':'—';
  const pzp=(a)=>a.n?(100*a.pz/a.n).toFixed(1)+'%':'—';
  const order=[['R0_R1','R0 → R1, unchanged rubric + frozen packet','model repeat variation'],
               ['R1_R2','R1 → R2, rubric only','<b>effect of the revised rubric</b>'],
               ['R2_R2x1','R2 → repeat 1','v1.1 repeatability'],
               ['R2_R2x2','R2 → repeat 2','v1.1 repeatability'],
               ['R2x1_R2x2','repeat 1 → repeat 2','v1.1 repeatability'],
               ['R2C_R3','R2C → R3, expanded evidence','<b>effect of additional verified courses</b>']];
  t2.tBodies[0].innerHTML=order.filter(([k])=>STATS[k]&&STATS[k].n)
    .map(([k,l,w])=>`<tr><td>${{l}}</td><td>${{STATS[k].n}}</td><td>${{pct(STATS[k])}}</td>
    <td>${{pzp(STATS[k])}}</td><td>${{w}}</td></tr>`).join('');
  t3.tBodies[0].innerHTML=EXCL.map(r=>`<tr><td>${{r.case_id}}</td><td>${{r.condition}}</td>
    <td><code>${{r.course_code}}</code></td><td>${{r.overlap_terms}} term(s) / ${{r.overlap_fraction}}</td>
    <td>${{r.retrieval_passes}}</td><td>${{r.delivered_in_E1}}</td>
    <td>${{r.attribution}}</td><td class="muted">${{r.attribution_detail}}</td></tr>`).join('');
  t4.tBodies[0].innerHTML=REL.map(r=>`<tr><td>${{r.case_id}}</td>
    <td>${{cls(r.R2_draw1)}}</td><td>${{cls(r.R2_repeat1)}}</td><td>${{cls(r.R2_repeat2)}}</td>
    <td>${{r.exact_all_three}}</td><td>${{r.positive_vs_zero_all_three}}</td>
    <td>${{r.flips_positive_zero==='Y'?'<span class="warn">yes</span>':'no'}}</td></tr>`).join('');
  t5.tBodies[0].innerHTML=CTL.map(r=>`<tr><td>${{r.case_id}}</td>
    <td>${{r.task_text.slice(0,72)}}…</td><td>${{cls(r.R0_classification)}}</td>
    <td>${{cls(r.R1_classification)}}</td><td>${{cls(r.R2_classification)}}</td>
    <td>${{cls(r.R2C_classification)}}</td><td>${{cls(r.R3_classification)}}</td>
    <td>${{r.failed_positive_call?'<span class="warn">'+r.failed_positive_call+'</span>':'no'}}</td>
    </tr>`).join('');
  t6.tBodies[0].innerHTML=DM.map(r=>`<tr><td>${{r.criterion}}</td><td>${{r.baseline}}</td>
    <td>${{r.revised}}</td><td class="muted">${{r.evidence}}</td></tr>`).join('');
  rec.innerHTML=DM.length?`<div class="detail"><b>Recommendation:</b> ${{DM[0].recommendation||'—'}}</div>`:'';
}}
[fProg,fSoc,fCase,fStr,fChg,fQ].forEach(el=>el.addEventListener('input',render));
render(); tables();
</script></body></html>"""


if __name__ == "__main__":
    raise SystemExit(main())
