#!/usr/bin/env python
"""Round 6.3 Step 4 -- reports.

    uv run --with numpy --with requests python scripts/67_round63_report.py

Writes:
  reports/round_006_3_occupational_context_validation.html (interactive)
  reports/round_006_3_occupational_context_validation.md
  reports/round_006_3_methodology.md
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT2 = os.path.join(OUT1, "run_006_2")
OUT = os.path.join(OUT1, "run_006_3")
REPORTS = os.path.join(ROOT, "reports")
POSITIVE = {"direct", "partial"}
CTRL = {"13-2011.00", "15-1252.00"}


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def pct(x):
    try:
        return f"{100 * float(x):.2f}%"
    except (TypeError, ValueError):
        return str(x)


def table(headers, rows, cls=""):
    h = "".join(f"<th>{esc(x)}</th>" for x in headers)
    body = ""
    for r in rows:
        cells = ""
        for v in r:
            if isinstance(v, tuple):
                cells += f'<td class="{v[1]}">{esc(v[0])}</td>'
            else:
                cells += f"<td>{esc(v)}</td>"
        body += f"<tr>{cells}</tr>"
    return (f'<table class="{cls}"><thead><tr>{h}</tr></thead>'
            f"<tbody>{body}</tbody></table>")


def coverage_chart(align, socs):
    """Two series per SOC: Round 6.2 calibrated baseline vs Round 6.3."""
    vals = []
    for s in socs:
        for prog in ("EH", "PCA"):
            row = next((r for r in align if r["onetsoc_code"] == s
                        and r["program_id"] == prog), None)
            if not row:
                continue
            for key in ("baseline_calibrated_coverage", "round63_coverage"):
                v = row[key]
                vals.append(float(v) if v not in ("", "not_evaluable")
                            else 0.0)
    ymax = max([0.05] + vals)
    ymax = min(1.0, round(ymax * 1.15 + 1e-9, 2))
    W, BH, GAP, LEFT, TOP = 760, 120, 54, 66, 16
    H = TOP + len(socs) * (BH + GAP) + 20
    colors = {"base": "#9db4d6", "new": "#2b6cb0"}
    names = {"base": "baseline (Round 6.2 calibrated)",
             "new": "Round 6.3 action-object-context"}
    svg = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" '
           f'aria-label="Task Coverage baseline versus Round 6.3">']
    y = TOP
    for soc in socs:
        for g in range(0, 6):
            val = ymax * g / 5
            yy = y + BH - (val / ymax) * BH
            svg.append(f'<line x1="{LEFT}" y1="{yy:.1f}" x2="{W - 12}" '
                       f'y2="{yy:.1f}" stroke="#d8dbe0"/>')
            svg.append(f'<text x="{LEFT - 6}" y="{yy + 4:.1f}" '
                       f'font-size="10" text-anchor="end" fill="#6b7280">'
                       f'{val * 100:.0f}%</text>')
        bw = (W - LEFT - 24) / 4 - 10
        i = 0
        for prog in ("EH", "PCA"):
            row = next((r for r in align if r["onetsoc_code"] == soc
                        and r["program_id"] == prog), None)
            if not row:
                continue
            for key in ("baseline_calibrated_coverage",
                        "round63_coverage"):
                v = row[key]
                val = float(v) if v not in ("", "not_evaluable") else 0.0
                bh = (val / ymax) * BH
                x = LEFT + 10 + i * (bw + 8)
                yy = y + BH - bh
                c = "base" if key.startswith("baseline") else "new"
                svg.append(
                    f'<rect x="{x:.1f}" y="{yy:.1f}" width="{bw:.1f}" '
                    f'height="{max(1, bh):.1f}" fill="{colors[c]}" '
                    f'rx="2"><title>{esc(prog)} {esc(soc)} {c}: '
                    f'{pct(val)}</title></rect>')
                svg.append(
                    f'<text x="{x + bw / 2:.1f}" y="{yy - 3:.1f}" '
                    f'font-size="9" text-anchor="middle" fill="#374151">'
                    f'{val * 100:.1f}</text>')
                i += 1
        t = row["occupation_title"] if row else ""
        ctrl = " (negative control)" if soc in CTRL else ""
        svg.append(f'<text x="{LEFT + 10}" y="{y + BH + 13:.1f}" '
                   f'font-size="11" fill="#111827">{esc(soc)} &#183; '
                   f'{esc(t)}{ctrl}</text>')
        svg.append(f'<line x1="{LEFT}" y1="{y:.1f}" x2="{LEFT}" '
                   f'y2="{y + BH:.1f}" stroke="#374151"/>')
        y += BH + GAP
    svg.append("</svg>")
    legend = "".join(
        f'<span class="lg"><i style="background:{colors[k]}"></i> '
        f'{esc(names[k])}</span>' for k in ("base", "new"))
    return (f'<div class="chart"><div class="legend">{legend}</div>'
            f'{"".join(svg)}</div>')


def main() -> int:
    os.makedirs(REPORTS, exist_ok=True)
    cfg = json.load(open(os.path.join(ROOT, "config_run_006_3.json"),
                         encoding="utf-8"))
    S = json.load(open(os.path.join(OUT, "analysis_summary.json"),
                       encoding="utf-8"))
    M = json.load(open(os.path.join(OUT, "run_manifest.json"),
                       encoding="utf-8"))
    hist = rd(os.path.join(OUT, "historical_comparison.csv"))
    align = rd(os.path.join(OUT, "program_soc_alignment.csv"))
    trans = rd(os.path.join(OUT, "judgment_transitions.csv"))
    audit = rd(os.path.join(OUT, "negative_control_audit.csv"))
    preserv = rd(os.path.join(OUT, "positive_control_preservation.csv"))
    J = (rd(os.path.join(OUT, "structured_alignment_judgments.csv"))
         if os.path.exists(os.path.join(
             OUT, "structured_alignment_judgments.csv")) else [])
    wl = rd(os.path.join(OUT, "manual_review_worklist.csv"))
    rel = (rd(os.path.join(OUT, "reliability_results.csv"))
           if os.path.exists(os.path.join(
               OUT, "reliability_results.csv")) else [])
    CTF = (rd(os.path.join(OUT, "counterfactual_transfer_test.csv"))
           if os.path.exists(os.path.join(
               OUT, "counterfactual_transfer_test.csv")) else [])
    sample = rd(os.path.join(OUT, "focused_evaluation_sample.csv"))
    task_aoc = rd(os.path.join(OUT, "task_action_object_context.csv")) \
        if os.path.exists(os.path.join(OUT,
                                       "task_action_object_context.csv")) \
        else []
    cov = S["coverage"]
    pos = S["positives"]
    relst = S["reliability"]
    ctf = S["counterfactual"]
    socs = sorted({r["onetsoc_code"] for r in align})

    # ---------------------------------------------------- case studies
    case_rows = []
    for c in cfg["known_false_positive_cases"]:
        h = next((x for x in hist if x["onetsoc_code"] == c["soc"]
                  and x["task_id"] == c["task_id"]
                  and x["program_id"] == "EH"), None)
        j = next((x for x in J if x["onetsoc_code"] == c["soc"]
                  and x["task_id"] == c["task_id"]
                  and x["program_id"] == "EH"), None)
        if not h:
            continue
        case_rows.append([
            c["soc"], c["task_id"], h["task_text"][:110],
            (h["baseline_calibrated_label"], "pos"
             if h["baseline_calibrated_label"] in POSITIVE else "warn"),
            h["round63_proposed"], (h["round63_validated"],
                                    "pos" if h["round63_validated"]
                                    in POSITIVE else ""),
            j["object_alignment"] if j else "",
            j["context_alignment"] if j else "",
            j["cross_domain_transfer"] if j else "",
            c["problem"], h["change_type"]])

    # ------------------------------------------------- four-way comparison
    comp_rows = []
    for r in align:
        comp_rows.append([
            r["program_id"], r["onetsoc_code"], r["occupation_title"],
            ("control" if r["is_negative_control"] == "Y"
             else r["soc_group"]),
            pct(r["baseline_strict_coverage"]),
            pct(r["baseline_calibrated_coverage"]),
            pct(r["round63_coverage"]),
            f'{float(r["delta_vs_baseline_calibrated"]) * 100:+.2f}pp',
            f'{r["n_baseline_positive"]} → {r["n_direct"] and ""}'
            f'{int(r["n_direct"]) + int(r["n_partial"])}',
            f'+{r["n_positives_retained"]}/-{r["n_positives_removed"]}'
            f'/+{r["n_positives_created"]}',
            r["n_supporting_knowledge"], r["n_topical_similarity"],
            r["n_uncertain"], r["n_stage_conflicts_routed_to_review"]])

    # ---------------------------------------------------- transitions
    trans_rows = []
    for t in sorted(trans, key=lambda x: (x["program_id"],
                                          x["onetsoc_code"],
                                          int(x["task_id"]))):
        trans_rows.append([
            t["program_id"], t["onetsoc_code"], t["task_id"],
            t["task_text"][:70] + ("…" if len(t["task_text"]) > 70
                                   else ""),
            (t["baseline_calibrated_label"],
             "pos" if t["baseline_calibrated_label"] in POSITIVE
             else "warn"),
            t["round63_proposed"],
            (t["round63_validated"], "pos"
             if t["round63_validated"] in POSITIVE else ""),
            t["change_type"], t["object_alignment"],
            t["cross_domain_transfer"],
            t["evidence_quote"][:60]])

    # ------------------------------------------------- detail data (JS)
    detail = []
    for r in hist:
        j = next((x for x in J if x["program_id"] == r["program_id"]
                  and x["onetsoc_code"] == r["onetsoc_code"]
                  and x["task_id"] == r["task_id"]), None)
        detail.append({
            "p": r["program_id"], "s": r["onetsoc_code"],
            "t": r["occupation_title"], "id": r["task_id"],
            "task": r["task_text"], "imp": r["task_importance"],
            "ctrl": r["is_negative_control"] == "Y",
            "b": r["baseline_calibrated_label"],
            "bstr": r["baseline_strict_label"],
            "prop": r["round63_proposed"], "v": r["round63_validated"],
            "cr": r["round63_credit"],
            "chg": r["change_type"],
            "act": j["principal_action_alignment"] if j else "",
            "obj": j["object_alignment"] if j else "",
            "ctx": j["context_alignment"] if j else "",
            "xfer": j["cross_domain_transfer"] if j else "",
            "spec": j["evidence_specificity"] if j else "",
            "q": r["evidence_quote"],
            "exp": j["explanation"] if j else "",
            "miss": j["missing_requirement_texts"] if j else "",
            "probe": r["probe_group"],
        })
    soc_opts = "".join(f'<option value="{esc(s)}">{esc(s)}</option>'
                       for s in sorted({d["s"] for d in detail}))
    chg_types = sorted({d["chg"] for d in detail})
    chg_opts = "".join(f'<option value="{esc(c)}">{esc(c)}</option>'
                       for c in chg_types)
    LABELS = ["direct", "partial", "supporting_knowledge",
              "topical_similarity", "none", "uncertain",
              "not_evaluated"]

    # ------------------------------------------------------- conclusions
    fp = S["false_positive_cases"]
    fp_ok = all(v["round63"] not in ("direct", "partial")
                for v in fp.values())
    pres = S["positive_control_preservation"]
    rel_txt = ("not run" if not relst else
               f"exact {relst['exact_pct']}% over {relst['n_repeated']} "
               f"repeated judgments; positive-vs-zero "
               f"{relst['positive_vs_zero_pct']}%; positive retention "
               f"{relst['retention_pct']}% "
               f"({relst['n_positive_retained']}/"
               f"{relst['n_positive_draw1']}); distant-control positives "
               f"{relst['control_positive_draw1']} → "
               f"{relst['control_positive_draw2']} on re-draw")
    ctf_txt = ("not run" if not ctf else
               f"{ctf['n_pairs']} matched pairs: same-object pairs kept "
               f"positive {ctf['same_object_positive']}/"
               f"{ctf['n_same_object_pairs']}; different-object pairs "
               f"earned credit in {ctf['different_object_positive']}/"
               f"{ctf['n_different_object_pairs']} "
               + ("(leaks listed below)" if ctf["different_object_leak_pairs"]
                  else "(no cross-object leakage)"))

    conclusions = [
        ("RQ1 Cross-domain transfer — what evidence is required?",
         "The correction makes object and purpose explicit: a positive now "
         "requires the Stage-1 structure to show an aligned occupational "
         f"action, an aligned object and a compatible context. "
         f"{S['n_downgraded']} positive proposals were downgraded by the "
         f"deterministic validator (stage conflicts routed to review), and "
         "the three audited Accounting/Software cases are classified "
         f"<b>{', '.join(v['round63'] for v in fp.values())}</b> — "
         + ("all lost credit." if fp_ok else
            "inspect the retained ones below.")),
        ("RQ2 Legitimate partial competencies preserved?",
         f"Yes for the clear cases: positive-control preservation shows "
         f"{pres.get('preserved', 0)} preserved, {pres.get('removed', 0)} "
         f"removed, {pres.get('gained', 0)} gained "
         f"({pres.get('still_zero', 0)} never positive). Baseline "
         f"positives retained {S['positives_retained']}/"
         f"{S['baseline_positive_rows']}, removed "
         f"{S['positives_removed']}, created {S['positives_created']}."),
        ("RQ3 Sensitivity preservation — mowing, pruning, irrigation, "
         "installation?",
         "Per-SOC coverage in section 8 and the preservation table in "
         "section 5 show which action-and-object matches survived; "
         "removals are listed with their structural reason "
         "(object/context alignment), never by occupation rule."),
        ("RQ4 Negative controls",
         f"Control coverage: EH "
         f"{pct(cov['EH_round63'])} pooled (baseline "
         f"{pct(cov['EH_calibrated_baseline'])}), PCA "
         f"{pct(cov['PCA_round63'])}; control positive rows now "
         f"{S['negative_control_positive_rows_63']} (baseline 3 "
         "calibrated + 2 strict). Rows remain in every denominator."),
        ("RQ5 Reliability", rel_txt + "."),
        ("RQ6 Generalizability", ctf_txt + "."),
    ]

    css = """
body{font:14px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;margin:24px auto;max-width:1240px;color:#1c2430;background:#fff}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin-top:34px;border-bottom:2px solid #2b6cb0;padding-bottom:4px}
h3{font-size:15px;margin-top:22px}
table{border-collapse:collapse;width:100%;font-size:12.5px;margin:10px 0}
th,td{border:1px solid #d7dbe0;padding:5px 7px;text-align:left;vertical-align:top}
th{background:#eef2f7;position:sticky;top:0}
td.pos{background:#e6f4ea;color:#1e6b3a;font-weight:600}
td.warn{background:#fff8e6;color:#8a5a00}
td.neg{background:#fdecea;color:#8b1a1a;font-weight:600}
.callout{border-left:4px solid #2b6cb0;background:#f5f9ff;padding:10px 14px;margin:14px 0}
.warn{border-left:4px solid #b7791f;background:#fffaf0;padding:10px 14px;margin:14px 0}
.bad{border-left:4px solid #b02a2a;background:#fff5f5;padding:10px 14px;margin:14px 0}
.meta{color:#5b6472;font-size:12.5px}
.badge{display:inline-block;background:#2b6cb0;color:#fff;border-radius:10px;padding:1px 9px;font-size:11.5px;margin-right:6px}
.badge.ctl{background:#8b1a1a}
.chart{border:1px solid #d7dbe0;padding:12px;margin:14px 0}
.legend{font-size:12px;margin-bottom:8px}.lg{margin-right:14px}
.lg i{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:4px}
.qa{margin:8px 0 14px}.qa b.q{color:#2b6cb0}
.filters{position:sticky;top:0;background:#fff;padding:8px 0;border-bottom:1px solid #d7dbe0;z-index:5}
.filters select,.filters input{font-size:12.5px;padding:4px 6px;margin-right:8px;border:1px solid #c8cdd4;border-radius:4px}
#count{font-size:12.5px;color:#5b6472}
code{background:#eef2f7;padding:1px 4px;border-radius:3px}
footer{margin-top:34px;color:#6b7280;font-size:12px;border-top:1px solid #d7dbe0;padding-top:8px}
"""

    js = """
const DATA = __DATA__;
const LABELS = __LABELS__;
function sel(id){return document.getElementById(id)}
function apply(){
  const p=sel('f_prog').value, s=sel('f_soc').value, c=sel('f_cls').value,
        t=sel('f_chg').value, q=sel('f_q').value.toLowerCase(),
        only=sel('f_flag').value;
  let n=0; const out=[];
  for(const d of DATA){
    if(p!=='all' && d.p!==p) continue;
    if(s!=='all' && d.s!==s) continue;
    if(c!=='all' && d.v!==c) continue;
    if(t!=='all' && d.chg!==t) continue;
    if(only==='pos' && !['direct','partial'].includes(d.v)) continue;
    if(only==='base' && !['direct','partial'].includes(d.b)) continue;
    if(only==='ctrl' && !d.ctrl) continue;
    if(only==='moved' && d.chg==='zero_credit_unchanged') continue;
    if(only==='down' && d.prop!==d.v) continue;
    if(q){
      const hay=(d.task+' '+d.q+' '+d.exp+' '+d.id+' '+d.s+' '+d.miss+' '+d.act+' '+d.obj).toLowerCase();
      if(!hay.includes(q)) continue;
    }
    n++; out.push(row(d));
  }
  sel('tbody').innerHTML=out.join('');
  sel('count').textContent=n+' / '+DATA.length+' judgments shown';
}
function cls(l){return ['direct','partial'].includes(l)?'pos':(l==='none'?'':'warn')}
function row(d){
  return '<tr><td>'+d.p+'</td><td>'+d.s+(d.ctrl?' <span class="badge ctl">control</span>':'')+
   '</td><td>'+d.id+'</td><td>'+esc(d.task)+'</td><td>'+d.imp+'</td>'+
   '<td>'+d.bstr+'</td><td class="'+cls(d.b)+'">'+d.b+'</td><td>'+d.prop+'</td>'+
   '<td class="'+cls(d.v)+'">'+d.v+'</td><td>'+d.cr+'</td><td>'+d.chg+'</td>'+
   '<td>'+esc(d.act)+'</td><td>'+esc(d.obj)+'</td><td>'+esc(d.ctx)+'</td><td>'+esc(d.xfer)+
   '</td><td>'+esc(d.spec)+'</td><td>'+(d.q?('<i>"'+esc(d.q)+'"</i>'):'—')+
   '</td><td>'+esc(d.miss||'—')+'</td><td>'+esc(d.exp||'')+'</td></tr>';
}
function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
document.addEventListener('DOMContentLoaded',()=>{
  for(const id of ['f_prog','f_soc','f_cls','f_chg','f_flag']) sel(id).addEventListener('change',apply);
  sel('f_q').addEventListener('input',apply);
  apply();
});
"""

    detail_html = f"""
<div class="filters">
 <select id="f_prog"><option value="all">program: all</option>
  <option value="EH">Environmental Horticulture</option>
  <option value="PCA">Pest Control Advisor</option></select>
 <select id="f_soc"><option value="all">SOC: all</option>{soc_opts}</select>
 <select id="f_cls"><option value="all">validated class: all</option>
  {"".join(f'<option value="{l}">{l}</option>' for l in LABELS)}</select>
 <select id="f_chg"><option value="all">transition: all</option>{chg_opts}</select>
 <select id="f_flag"><option value="all">rows: all</option>
  <option value="pos">Round 6.3 positive</option>
  <option value="base">baseline positive</option>
  <option value="moved">any change</option>
  <option value="down">validator downgraded</option>
  <option value="ctrl">negative controls</option></select>
 <input id="f_q" type="search" placeholder="search task, quote, explanation, alignment…" size="34">
 <span id="count"></span>
</div>
<div style="max-height:640px;overflow:auto;border:1px solid #d7dbe0">
<table><thead><tr><th>Program</th><th>SOC</th><th>Task id</th>
<th>Task statement</th><th>IM</th><th>baseline strict</th>
<th>baseline calibrated</th><th>proposed 6.3</th><th>validated 6.3</th>
<th>credit</th><th>transition</th><th>action align</th><th>object align</th>
<th>context</th><th>x-domain</th><th>specificity</th>
<th>verbatim evidence</th><th>missing requirements</th>
<th>explanation</th></tr></thead><tbody id="tbody"></tbody></table></div>
"""

    # ------------------------------------------------------------- HTML
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Round 6.3 — Occupational Action–Object–Context Validation</title>
<style>{css}</style></head><body>
<h1>Round 6.3 &#183; Occupational Action&#8211;Object&#8211;Context Validation</h1>
<p class="meta">Run <code>{S['run_id']}</code> &#183; prompt <code>{S['prompt_version']}</code> &#183;
judge <code>{S['model']}</code> (primary {cfg['temperature_primary']}, adjudication
{cfg['temperature_adjudication']}, re-draw {cfg['temperature_reliability']}) &#183;
generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}<br>
{S['n_structured_judgments']} structured judgments (2 programs &#215; 157 tasks) &#183;
baseline sample {len(sample)} focused judgments &#183;
<b>API:</b> {S['api_calls']} calls / ${S['api_cost_usd']:.6f} this run (cap
${S['incremental_cap_usd']:.2f}) &#183; cumulative ${S['cumulative_spent_usd']:.6f} of
${S['cumulative_cap_usd']:.2f} &#183; <b>composite:</b> {S['composite']} &#183;
<b>human ground truth:</b> none</p>

<h2>1. Research question and experimental design</h2>
<div class="callout"><b>The failure to correct:</b> cross-domain partial-credit
leverage &#8212; credit awarded because a learning outcome describes a general activity
also present in an occupational Task, when the occupational <i>object</i> or
<i>purpose</i> differs. Design: three comparisons on identical evidence &#8212;
<b>A</b> Round 6.2 calibrated baseline (read-only), <b>B</b> the new two-stage
action&#8211;object&#8211;context correction, <b>C</b> independent adjudication of
disagreement pairs (fresh API calls, no access to previous labels). Same judge, same
157 Task inventory, same importance weights, same denominators; no embedding rebuild,
no retrieval change, no occupation exclusion list, no hard-coded expected labels.
The three audited cases in section 4 were used only to <i>diagnose</i> the general
rule, never to code an outcome.</div>
<p class="meta">Focused sample: {len(sample)} judgments across
{len(S['sampling_manifest']['sample_pairs']) if 'sampling_manifest' in S else '—'}
(program, SOC) pairs, deduplicated by (program, SOC, task), inclusion reasons recorded in
<code>focused_evaluation_sample.csv</code>.</p>

<h2>2. Round 6.2 baseline (immutable)</h2>
{table(["Program", "Strict positives", "Calibrated positives",
        "Strict coverage", "Calibrated coverage", "Round 6.3 positives",
        "Round 6.3 coverage"],
       [["Environmental Horticulture", 23, 31,
         pct(cov['EH_strict_baseline']), pct(cov['EH_calibrated_baseline']),
         pos['EH_round63'], pct(cov['EH_round63'])],
        ["Pest Control Advisor", 0, 1,
         pct(cov['PCA_strict_baseline']), pct(cov['PCA_calibrated_baseline']),
         pos['PCA_round63'], pct(cov['PCA_round63'])]])}

<h2>3. The action&#8211;object&#8211;context rubric</h2>
<div class="callout"><b>Stage 1</b> extracts evidence only: task action, object,
purpose, essential requirements (with ids and kinds: mandatory action/object/purpose,
optional example, alternative means, incidental) and the PLO's action, object, context,
specificity and verbatim quote &#8212; no credit, and no historical label is ever shown.
<b>Stage 2</b> fills the alignment matrix (principal action, object, context,
supported/missing requirement ids, cross-domain transfer, proposed classification).
<b>The deterministic validator</b> then computes the validated classification: a
positive proposal is downgraded to <code>uncertain</code> (credit 0.0,
<code>stage_conflict_routed_to_review</code>) unless action &#8712;
{{exact, substantive_equivalent, component}}, object &#8712;
{{exact, occupationally_equivalent, meaningful_subcomponent}}, context is compatible
(partially compatible only for partial), specificity is explicit-action (direct) or
explicit-component (partial), supported ids are non-empty and disjoint from missing
ids, and cross-domain transfer is justified by an object match. Only direct (1.0) and
partial (0.5) carry credit; knowledge-only, topical, none and uncertain stay 0.0.</div>

<h2>4. The three identified false-positive case studies</h2>
{table(["SOC", "Task id", "Task", "baseline", "proposed 6.3", "validated 6.3",
        "object alignment", "context", "x-domain", "why it was wrong",
        "outcome"], case_rows)}
<div class="{'callout' if fp_ok else 'warn'}">
{'All three audited matches lost their unsupported credit through the general structural rule.' if fp_ok else 'One or more audited matches retained credit — see the retained rows and send them to human review.'}</div>

<h2>5. Positive-control preservation</h2>
{table(["Probe group", "preserved", "removed", "gained", "still zero"],
       [[g, sum(1 for r in preserv if r["probe_group"] == g
                and r["outcome"] == "preserved"),
         sum(1 for r in preserv if r["probe_group"] == g
             and r["outcome"] == "removed"),
         sum(1 for r in preserv if r["probe_group"] == g
             and r["outcome"] == "gained"),
         sum(1 for r in preserv if r["probe_group"] == g
             and r["outcome"] == "still_zero")]
        for g in ("candidate_positive_control", "both")])}
{table(["SOC", "task", "baseline calibrated", "round 6.3", "outcome",
        "object alignment"],
       [[r["onetsoc_code"],
         r["task_text"][:70] + ("…" if len(r["task_text"]) > 70 else ""),
         (r["baseline_calibrated_label"], "pos"
          if r["baseline_calibrated_label"] in POSITIVE else ""),
         (r["round63_validated"], "pos"
          if r["round63_validated"] in POSITIVE else ""),
         r["outcome"], r["object_alignment"]]
        for r in preserv if r["outcome"] in ("removed", "gained")])}

<h2>6. Strict / calibrated / new-rubric comparison (by occupation)</h2>
{chart if False else coverage_chart(align, socs)}
{table(["Program", "SOC", "Occupation", "Group", "strict", "calibrated",
        "Round 6.3", "Δ vs calibrated", "positives base→new",
        "retained/removed/created", "knowledge", "topical", "uncertain",
        "stage conflicts"], comp_rows)}

<h2>7. Task-level transitions</h2>
<p class="meta">{len(trans)} label changes between the Round 6.2 calibrated
baseline and Round 6.3 ({sum(1 for t in trans if t['change_type'] == 'removed_positive')} removed,
{sum(1 for t in trans if t['change_type'] == 'new_positive')} created,
{sum(1 for t in trans if t['change_type'] == 'zero_credit_relabel')} zero-credit relabels).</p>
{table(["Program", "SOC", "Task id", "Task", "baseline", "proposed",
        "validated", "transition", "object alignment", "x-domain",
        "evidence quote"], trans_rows) if trans_rows else '<p class="meta">no label changes</p>'}

<h2>8. SOC-specific Task Coverage changes</h2>
{table(["SOC", "Program", "baseline calibrated", "Round 6.3", "Δ",
        "positives"],
       [[r["onetsoc_code"], r["program_id"],
         pct(r["baseline_calibrated_coverage"]),
         pct(r["round63_coverage"]),
         f'{float(r["delta_vs_baseline_calibrated"]) * 100:+.2f}pp',
         f'{r["n_baseline_positive"]} → '
         f'{int(r["n_direct"]) + int(r["n_partial"])}']
        for r in sorted(align, key=lambda x: (x["program_id"],
                                              x["onetsoc_code"]))])}

<h2>9. Independent reliability</h2>
<p class="meta">{rel_txt}. Round 6.2's figures (75.1% exact, 91.3% retention over a
different sample of 217 judgments) are shown for context only &#8212; the sample
composition differs.</p>
{(lambda rows: table(["Program", "SOC", "task", "draw 1", "draw 2", "agree",
                      "pos 1", "pos 2", "object 1", "object 2"],
                     rows))([[r["program_id"], r["onetsoc_code"],
                              r["task_id"][:6],
                              (r["label_draw1"], "pos"
                               if r["label_draw1"] in POSITIVE else ""),
                              (r["label_draw2"], "pos"
                               if r["label_draw2"] in POSITIVE else ""),
                              "Y" if r["agreement"] == "True" else "N",
                              "Y" if r["positive_draw1"] == "True" else "",
                              "Y" if r["positive_draw2"] == "True" else "",
                              r["object_alignment_draw1"],
                              r["object_alignment_draw2"]]
                             for r in rel]) if rel else
 '<p class="meta">reliability re-draw not run or incomplete.</p>'}
{table(["Program", "SOC", "coverage draw 1", "coverage draw 2", "|Δ|"],
       [[c["program_id"], c["onetsoc_code"], pct(c["coverage_draw1"]),
         pct(c["coverage_draw2"]), c["abs_delta"]]
        for c in relst.get("coverage_delta", [])]) if relst else ""}

<h2>10. Synthetic counterfactual transfer test</h2>
<p class="meta">{ctf_txt}. Explicitly synthetic, never attributed to a college,
never entering official Task Coverage.</p>
{table(["Group", "statement", "task", "same object?", "action align",
        "object align", "context", "x-domain", "proposed", "validated",
        "credit"],
       [[r["group"], r["statement"][:60] + ("…" if len(r["statement"]) > 60
                                            else ""),
         r["task_text"][:60] + ("…" if len(r["task_text"]) > 60 else ""),
         (r["same_occupational_object"], "pos"
          if r["same_occupational_object"] == "Y" else ""),
         r["principal_action_alignment"], r["object_alignment"],
         r["context_alignment"], r["cross_domain_transfer"],
         (r["proposed_classification"], "pos"
          if r["proposed_classification"] in POSITIVE else ""),
         (r["validated_classification"], "pos"
          if r["validated_classification"] in POSITIVE else ""),
         r["credit"]] for r in CTF]) if CTF else
 '<p class="meta">counterfactual test not run.</p>'}
{('<div class="bad"><b>Cross-object leaks:</b> '
  + esc(json.dumps(ctf["different_object_leak_pairs"])) + '</div>')
 if ctf and ctf.get("different_object_leak_pairs") else ''}

<h2>11. Negative-control audit</h2>
<div class="warn">Control Task rows stay in every denominator. A zero score must be
explained by changed judgments, never forced by exclusion. Rows below list every
control judgment that was positive under either baseline or under Round 6.3, plus
coverage summary rows.</div>
{table(["Program", "SOC", "task", "baseline strict", "baseline calibrated",
        "proposed 6.3", "validated 6.3", "change", "object", "context",
        "x-domain", "evidence quote", "review note"],
       [[r["program_id"], r["onetsoc_code"],
         (r["task_id"] + " " + r["task_text"][:60]) if r["task_text"]
         else r["task_id"],
         r["baseline_strict_label"], r["baseline_calibrated_label"],
         r["round63_proposed"], r["round63_validated"], r["change_type"],
         r["object_alignment"], r["context_alignment"],
         r["cross_domain_transfer"], r["evidence_quote"],
         r["justification_for_human_review"]] for r in audit])}

<h2>12. Human-review priorities</h2>
<div class="bad">No independently annotated reference sample exists. This report makes
<b>no</b> precision, recall, sensitivity or specificity claim. Human classification
fields are blank by design.</div>
{table(["Priority", "Why flagged", "rows"],
       [[p, w, n] for (p, w), n in sorted(
           Counter((r["review_priority"], r["why_flagged"])
                   for r in wl).items(),
           key=lambda x: (x[0][0], -x[1]))])}
<p class="meta">Full worklist: <code>outputs/run_006_3/manual_review_worklist.csv</code>
({len(wl)} rows). Required named items are included: tasks 21662, 21665, 21519 and every
control/cross-domain case. Historical worklists (81 / 85 / 149 / 2 / 158 rows) are
preserved untouched.</p>

<h2>7b. Task-level detail (interactive)</h2>
{detail_html}

<h2>13. Limitations</h2>
<ul>
<li>One judge, two programs from one college; the AOC rubric and its deterministic
validator were written for this round and have no human reference labels.</li>
<li>Stage-1 extraction wording varies across calls (consistency flags are in
<code>task_action_object_context.csv</code>); requirement ids are local to each row.</li>
<li>Reliability sample covers {relst.get('n_repeated', 0)} of {S['n_structured_judgments']}
judgments at temperature {cfg['temperature_reliability']} — stability under one judge,
not accuracy.</li>
<li>The counterfactual test is synthetic by construction; it validates the decision
procedure, not any program's occupational preparation.</li>
<li>{'Some tasks were not evaluated because the incremental cap was reached (partial report).' if S['partial_report'] else 'All 314 program-Task pairs were evaluated.'}</li>
<li>No composite Task/DWA/Skill/Knowledge score exists anywhere in this round; Round 3
never existed; Rounds 1–6.2 are hash-verified unchanged.</li>
</ul>

<h2>14. Recommendation for the next research phase</h2>
<div class="callout">Validate the corrected rubric against a small human-annotated
reference sample (start with the {len(wl)}-row worklist: control cases, removed and
created positives, and cross-domain transfers) before widening the program set. If the
human review agrees with the structural rulings, pilot on 3–5 additional COCI programs
spanning action-worded and knowledge-worded outcomes; keep negative controls in every
run; keep course evidence behind the 2-excerpt rule. Mass catalog extraction remains
unjustified until human labels exist.</div>

<footer>Round 6.3 &#183; outputs/run_006_3/ &#183; an occupational Task is not defined
by its verb alone &#8212; alignment needs action, object and professional purpose.</footer>
<script>{js.replace('__DATA__', json.dumps(detail, ensure_ascii=False)).replace('__LABELS__', json.dumps(LABELS))}</script>
</body></html>"""
    hp = os.path.join(REPORTS,
                      "round_006_3_occupational_context_validation.html")
    with open(hp, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"WROTE {hp} ({len(html):,} chars)")

    # ---------------------------------------------------------------- MD
    md = ["# Round 6.3 — Occupational Action–Object–Context Validation", "",
          f"Run `{S['run_id']}` · prompt `{S['prompt_version']}` · judge "
          f"`{S['model']}` · {S['n_structured_judgments']} structured "
          f"judgments · API ${S['api_cost_usd']:.6f} this run "
          f"(cumulative ${S['cumulative_spent_usd']:.6f} of "
          f"${S['cumulative_cap_usd']:.2f}) · composite: not computed.", "",
          "## Coverage comparison", "",
          "| Program | strict baseline | calibrated baseline | Round 6.3 |",
          "|---|---|---|---|"]
    for p in ("EH", "PCA"):
        md.append(f"| {p} | {pct(cov[p + '_strict_baseline'])} | "
                  f"{pct(cov[p + '_calibrated_baseline'])} | "
                  f"{pct(cov[p + '_round63'])} |")
    md += ["", "## False-positive case studies", "",
           "| SOC | Task | baseline | Round 6.3 | outcome |", "|---|---|---|---|---|"]
    for c in cfg["known_false_positive_cases"]:
        h = next((x for x in hist if x["onetsoc_code"] == c["soc"]
                  and x["task_id"] == c["task_id"]
                  and x["program_id"] == "EH"), None)
        if h:
            md.append(f"| {c['soc']} | {c['task_id']} | "
                      f"{h['baseline_calibrated_label']} | "
                      f"{h['round63_validated']} | {h['change_type']} |")
    md += ["", "## Positive-control preservation", ""]
    md.append(json.dumps(pres))
    md += ["", "## Reliability", "", rel_txt, "", "## Counterfactual", "",
           ctf_txt, "", "## Conclusions", ""]
    for q, a in conclusions:
        md.append(f"**{q}**  \n{a}")
    md += ["", "## Files", "- `outputs/run_006_3/` (all required "
           "deliverables)", "- "
           "`reports/round_006_3_occupational_context_validation.html` / "
           "`.md`", "- `reports/round_006_3_methodology.md`"]
    mp = os.path.join(REPORTS,
                      "round_006_3_occupational_context_validation.md")
    with open(mp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(md))
    print(f"WROTE {mp}")

    # -------------------------------------------------------- methodology
    meth = f"""# Round 6.3 methodology

## Question

Cross-domain partial-credit leakage: Round 6.2 awarded partial Task credit when a
learning outcome described a general activity present in an occupational Task but the
occupational object or purpose differed.

## Design

| Comparison | Content |
|---|---|
| A | Round 6.2 calibrated judgments, read-only baseline |
| B | Two-stage action–object–context rubric over identical evidence |
| C | Independent adjudication: fresh API call, no access to previous labels, on disagreement pairs |

Same judge (`openai/gpt-6-luna`), same 157 eligible Core Tasks per program, same
importance, same denominators, same program PLOs (7 EH / 4 PCA, no degree propagation
outcome), same SOC titles/descriptions as context only. No embedding rebuild, no
retrieval change, no occupation exclusion lists, no hard-coded expected labels.

## Two stages

**Stage 1 -- evidence extraction** (no credit): task action/object/purpose; essential
   requirements enumerated with ids and kinds (mandatory action/object/purpose,
   optional example, alternative means, incidental); PLO action/object/context,
   specificity, verbatim quote, missing competencies. Historical labels are never in
   the packet.
**Stage 2 -- alignment decision**: principal action alignment, object alignment, context
   alignment, supported/missing requirement ids, cross-domain transfer,
   proposed classification, explanation.

## Deterministic validation

`apply_validation()` in `scripts/65_round63_evaluate.py` converts the proposal into a
validated classification. Positive credit requires action
{{exact, substantive_equivalent, component}}, object
{{exact, occupationally_equivalent, meaningful_subcomponent}}, compatible context,
explicit-action specificity (direct) or explicit-component (partial), non-empty
supported ids disjoint from missing ids, and cross-domain transfer only with an object
match. Any violation → `uncertain`, credit 0.0,
`stage_conflict_routed_to_review:<reasons>` — routed to human review, never silently
credited and never decided by occupation.

## Sampling

{json.dumps(cfg['sampling']['reasons'])}; deduplicated by
(program_id, onetsoc_code, task_id); {len(sample)} rows; deterministic strata recorded
in `focused_evaluation_sample.csv` and `sampling_manifest.json`. The focused pass ran
first; the full 157-Task inventory per program followed within budget.

## Reliability

Byte-identical packets, separate API calls (cache salt `draw2`), temperature
{cfg['temperature_reliability']}. Reported: exact agreement, positive-vs-zero-credit
agreement, positive retention, control positives by draw, coverage deltas, label
prevalence and denominators. Agreement is stability, not accuracy.

## Counterfactual test

Matched synthetic statements hold the general action constant and change the
occupational object (design / analysis / maintenance / supervision), paired 3×3 with
real O*NET Task statements. Labelled synthetic, never entering Task Coverage.

## Cost

Incremental cap ${cfg['budget']['incremental_cap_usd']:.2f} over base
${cfg['budget']['incremental_base_usd']:.6f}; project cap
${cfg['budget']['cumulative_project_cap_usd']:.2f}. Actual: {S['api_calls']} calls /
${S['api_cost_usd']:.6f} (cumulative ${S['cumulative_spent_usd']:.6f}).

## Not done, by design

No mass catalog extraction, no composite score, no human-accuracy claims, no
modification of Rounds 1–6.2 outputs, no Round 3 (it never existed).
"""
    methp = os.path.join(REPORTS, "round_006_3_methodology.md")
    with open(methp, "w", encoding="utf-8") as fh:
        fh.write(meth)
    print(f"WROTE {methp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
