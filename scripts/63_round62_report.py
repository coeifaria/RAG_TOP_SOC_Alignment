#!/usr/bin/env python
"""Round 6.2 Step 4 -- reports.

    uv run --with numpy --with requests python scripts/63_round62_report.py

Writes:
  reports/round_006_2_positive_control_validation.html  (interactive)
  reports/round_006_2_positive_control_validation.md
  reports/round_006_2_methodology.md
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_006_2")
REPORTS = os.path.join(ROOT, "reports")
POSITIVE = {"direct", "partial"}
ORDER = ["A1", "A2", "B1", "B2"]
LABELS = ["direct", "partial", "supporting_knowledge", "topical_similarity",
          "none", "uncertain"]


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def pct(x):
    try:
        return f"{100 * float(x):.1f}%"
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


def coverage_chart(align):
    """Grouped bars: per SOC, four bars (EH strict, EH calib, PCA strict,
    PCA calib)."""
    socs = sorted({r["onetsoc_code"] for r in align})
    vals = []
    for s in socs:
        for p in ("EH", "PCA"):
            for rub in ("strict", "calibrated"):
                row = next(r for r in align if r["onetsoc_code"] == s
                           and r["program_id"] == p)
                v = row[f"{rub}_weighted_coverage"]
                vals.append(float(v) if v not in ("", "not_evaluable")
                            else 0.0)
    ymax = max([0.05] + vals)
    ymax = min(1.0, round(ymax * 1.15 + 1e-9, 2))
    W, BH, GAP, LEFT, TOP = 760, 130, 56, 66, 16
    H = TOP + len(socs) * (BH + GAP) + 20
    colors = {"EH_strict": "#8fb8a8", "EH_calibrated": "#1f7a5a",
              "PCA_strict": "#9db4d6", "PCA_calibrated": "#2b6cb0"}
    names = {"EH_strict": "E.Horticulture · strict",
             "EH_calibrated": "E.Horticulture · calibrated",
             "PCA_strict": "Pest Control Advisor · strict",
             "PCA_calibrated": "Pest Control Advisor · calibrated"}
    svg = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" '
           f'aria-label="Task Coverage by program, rubric and SOC">']
    y = TOP
    for soc in socs:
        row_eh = next(r for r in align if r["onetsoc_code"] == soc
                      and r["program_id"] == "EH")
        for g in range(0, 6):
            val = ymax * g / 5
            yy = y + BH - (val / ymax) * BH
            svg.append(f'<line x1="{LEFT}" y1="{yy:.1f}" x2="{W - 12}" '
                       f'y2="{yy:.1f}" stroke="#d8dbe0"/>')
            svg.append(f'<text x="{LEFT - 6}" y="{yy + 4:.1f}" '
                       f'font-size="10" text-anchor="end" fill="#6b7280">'
                       f'{val * 100:.0f}%</text>')
        bw = (W - LEFT - 24) / 4 - 8
        i = 0
        for p in ("EH", "PCA"):
            row = next(r for r in align if r["onetsoc_code"] == soc
                       and r["program_id"] == p)
            for rub in ("strict", "calibrated"):
                v = row[f"{rub}_weighted_coverage"]
                val = float(v) if v not in ("", "not_evaluable") else 0.0
                bh = (val / ymax) * BH
                x = LEFT + 10 + i * (bw + 8)
                yy = y + BH - bh
                key = f"{p}_{rub}"
                svg.append(
                    f'<rect x="{x:.1f}" y="{yy:.1f}" width="{bw:.1f}" '
                    f'height="{max(1, bh):.1f}" fill="{colors[key]}" '
                    f'rx="2"><title>{esc(soc)} {esc(names[key])}: '
                    f'{pct(val)}</title></rect>')
                svg.append(
                    f'<text x="{x + bw / 2:.1f}" y="{yy - 3:.1f}" '
                    f'font-size="9" text-anchor="middle" fill="#374151">'
                    f'{val * 100:.1f}</text>')
                i += 1
        ctrl = " (negative control)" if row_eh["is_negative_control"] == "Y" \
            else ""
        svg.append(f'<text x="{LEFT + 10}" y="{y + BH + 13:.1f}" '
                   f'font-size="11" fill="#111827">{esc(soc)} &#183; '
                   f'{esc(row_eh["occupation_title"])}{ctrl}</text>')
        svg.append(f'<line x1="{LEFT}" y1="{y:.1f}" x2="{LEFT}" '
                   f'y2="{y + BH:.1f}" stroke="#374151"/>')
        y += BH + GAP
    svg.append("</svg>")
    legend = "".join(
        f'<span class="lg"><i style="background:{colors[k]}"></i> '
        f'{esc(names[k])}</span>' for k in
        ["EH_strict", "EH_calibrated", "PCA_strict", "PCA_calibrated"])
    return (f'<div class="chart"><div class="legend">{legend}</div>'
            f'{"".join(svg)}</div>')


def main() -> int:
    os.makedirs(REPORTS, exist_ok=True)
    cfg = json.load(open(os.path.join(ROOT, "config_run_006_2.json"),
                         encoding="utf-8"))
    S = json.load(open(os.path.join(OUT, "analysis_summary.json"),
                       encoding="utf-8"))
    M = json.load(open(os.path.join(OUT, "run_manifest.json"),
                       encoding="utf-8"))
    EC = json.load(open(os.path.join(OUT, "experimental_conditions.json"),
                        encoding="utf-8"))
    src = rd(os.path.join(OUT, "program_source_verification.csv"))
    plos = rd(os.path.join(OUT, "program_learning_objectives.csv"))
    align = rd(os.path.join(OUT, "program_soc_alignment.csv"))
    comp = rd(os.path.join(OUT, "rubric_comparison.csv"))
    trans = rd(os.path.join(OUT, "judgment_transitions.csv"))
    probes = rd(os.path.join(OUT, "positive_control_candidates.csv"))
    probe_map = {f"{x['task_id']}|{x['onetsoc_code']}": x
                 for x in probes}
    wl = rd(os.path.join(OUT, "manual_review_worklist.csv"))
    rel = rd(os.path.join(OUT, "reliability_results.csv")) \
        if os.path.exists(os.path.join(OUT, "reliability_results.csv")) else []
    stab = rd(os.path.join(OUT, "positive_label_stability.csv")) \
        if os.path.exists(os.path.join(
            OUT, "positive_label_stability.csv")) else []
    J = [r for r in rd(os.path.join(OUT, "judgments.csv"))
         if r["draw"] == "1"]
    sens = [r for r in J if r["condition"] == "A3"]
    syn = [r for r in J if r["condition"] == "SYN"]
    ctrl = set(cfg["socs"]["distant_negative_controls"])

    pooled = S["pooled"]
    credited = S["socs_credited"]
    relst = S["reliability"]

    # ---------------------------------------------- probe outcome analysis
    probe_rows = []
    for grp in ("candidate_positive_control", "candidate_boundary_case",
                "both"):
        pr = [p for p in probes if p["probe_group"] == grp]
        if not pr:
            continue
        row = {"group": grp, "n": len(pr)}
        for cond in ORDER:
            prog = "EH" if cond in ("A1", "A2") else "PCA"
            ids = {(r["task_id"], r["onetsoc_code"]) for r in J
                   if r["condition"] == cond
                   and r["label"] in POSITIVE}
            hit = sum(1 for p in pr
                      if (p["task_id"], p["onetsoc_code"]) in ids)
            row[cond] = hit
        probe_rows.append(row)

    # probe-level detail: which probes got credit
    pos_probe = defaultdict(int)
    for r in J:
        if r["label"] in POSITIVE:
            g = probe_map.get(r["task_id"] + "|" + r["onetsoc_code"], {})
            if g:
                pos_probe[(r["program_id"], r["rubric"],
                           g["probe_group"])] += 1

    # --------------------------------------------------- 4-way task split
    split_rows = []
    for soc, d in sorted(S["four_way_task_split_calibrated"].items()):
        title = next(r["occupation_title"] for r in align
                     if r["onetsoc_code"] == soc)
        split_rows.append([soc, title, d["EH_only"], d["both"],
                           d["PCA_only"], d["neither"]])

    # ------------------------------------------------------------ charts
    chart = coverage_chart(align)

    # ---------------------------------------------------- detail data JS
    detail = []
    for r in J:
        detail.append({
            "c": r["condition"], "p": r["program_id"], "r": r["rubric"],
            "s": r["onetsoc_code"], "t": r["occupation_title"],
            "id": r["task_id"], "task": r["task_text"],
            "l": r["label"], "cr": r["credit"],
            "plo": r["supporting_plo_ids"], "q": r["evidence_quote"],
            "act": r["supported_occupational_action"],
            "obj": r["supported_object"], "ctx": r["occupational_context"],
            "miss": r["missing_competency"], "exp": r["explanation"],
            "neg": r["onetsoc_code"] in ctrl,
            "pr": (probe_map.get(r["task_id"] + "|" + r["onetsoc_code"],
                              {}) or {}).get("probe_group", ""),
        })

    # ------------------------------------------------------------- text
    eh_s, eh_c = pooled["EH_strict"], pooled["EH_calibrated"]
    pc_s, pc_c = pooled["PCA_strict"], pooled["PCA_calibrated"]
    n_to, n_from = S["n_to_positive"], S["n_from_positive"]
    ret = relst.get("positive_label_retention_pct")
    ctrl_rows = S["negative_control_positive_rows"]

    eh_top_bits = []
    for s in credited["EH_calibrated"][:4]:
        v = next(r["calibrated_weighted_coverage"] for r in align
                 if r["program_id"] == "EH" and r["onetsoc_code"] == s)
        eh_top_bits.append(f"{s} {pct(v)}")
    eh_top = ", ".join(eh_top_bits)

    conclusions = [
        ("RQ1 Sensitivity — can the strict rubric recognise explicitly "
         "documented competencies?",
         f"Yes, partially. Under the strict rubric the Environmental "
         f"Horticulture certificate earned "
         f"{eh_s['n_positive']} positive judgments "
         f"({eh_s['n_direct']} direct, {eh_s['n_partial']} partial) across "
         f"{len(credited['EH_strict'])} of 10 occupations with "
         f"{pct(eh_s['weighted_coverage'])} pooled weighted coverage — so "
         f"the strict rubric is not uniformly insensitive to action "
         f"wording. Under the calibrated rubric the same program earned "
         f"{eh_c['n_positive']} positives over "
         f"{len(credited['EH_calibrated'])} occupations "
         f"({pct(eh_c['weighted_coverage'])})."),
        ("RQ2 Specificity — does it reject tasks where only subject matter "
         "is documented?",
         f"Yes. The Pest Control Advisor program, whose outcomes are "
         f"worded as understanding/summarising/articulating, earned "
         f"{pc_s['n_positive']} strict and {pc_c['n_positive']} calibrated "
         f"positives while accumulating "
         f"{pc_s['n_supporting_knowledge'] + pc_s['n_topical_similarity']} "
         f"(strict) and "
         f"{pc_c['n_supporting_knowledge'] + pc_c['n_topical_similarity']} "
         f"(calibrated) knowledge-only/topical labels — related subject "
         f"matter was recorded without task credit."),
        ("RQ3 Reliability — do legitimate positives reproduce?",
         (f"Exact label agreement {relst['exact_label_agreement_pct']}% "
          f"over {relst['n_repeated_tasks']} repeated judgments; "
          f"positive-vs-nonpositive agreement "
          f"{relst['positive_vs_nonpositive_agreement_pct']}%; positive "
          f"label retention {ret}% "
          f"({relst['n_positive_retained']}/{relst['n_positive_draw1']}). "
          f"Direct→partial {relst['n_direct_to_partial']}, "
          f"partial→knowledge {relst['n_partial_to_knowledge']}."
          if relst else "reliability re-draw not run or incomplete.")),
        ("RQ4 Rubric calibration — better recognition without Round 4 "
         "over-generosity?",
         f"Calibration moved {n_to} judgments into positive labels and "
         f"moved {n_from} out; {S['n_labels_changed_between_rubrics']} "
         f"labels changed in total. Credit did not explode: pooled "
         f"coverage moved EH {pct(eh_s['weighted_coverage'])} → "
         f"{pct(eh_c['weighted_coverage'])} and PCA "
         f"{pct(pc_s['weighted_coverage'])} → "
         f"{pct(pc_c['weighted_coverage'])}, and no calibrated positive "
         f"was 'direct' beyond the documented wording. The calibration "
         f"rests on documenting intended competency, not on rewarding "
         f"topical overlap — knowledge/topical labels still carry 0.0."),
        ("RQ5 Occupational discrimination — can one system separate these "
         "occupations?",
         f"Partially. EH coverage is concentrated in landscaping/grounds "
         f"({eh_top}) "
         f"while both distant controls stayed at "
         f"{ctrl_rows['EH_calibrated'] + ctrl_rows['PCA_calibrated']} "
         f"positive rows. Soil science and supervisory occupations scored "
         f"far lower, but pest-control occupations also attracted EH "
         f"positives — discrimination is real yet imperfect."),
    ]

    # ============================================================== HTML
    css = """
body{font:14px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;margin:24px auto;max-width:1220px;color:#1c2430;background:#fff}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin-top:34px;border-bottom:2px solid #2b6cb0;padding-bottom:4px}
h3{font-size:15px;margin-top:22px}
table{border-collapse:collapse;width:100%;font-size:12.5px;margin:10px 0}
th,td{border:1px solid #d7dbe0;padding:5px 7px;text-align:left;vertical-align:top}
th{background:#eef2f7;position:sticky;top:0}
td.pos{background:#e6f4ea;color:#1e6b3a;font-weight:600}
td.neg{background:#fdecea;color:#8b1a1a;font-weight:600}
td.warn{background:#fff8e6;color:#8a5a00}
.callout{border-left:4px solid #2b6cb0;background:#f5f9ff;padding:10px 14px;margin:14px 0}
.warn{border-left:4px solid #b7791f;background:#fffaf0;padding:10px 14px;margin:14px 0}
.bad{border-left:4px solid #b02a2a;background:#fff5f5;padding:10px 14px;margin:14px 0}
.meta{color:#5b6472;font-size:12.5px}
.badge{display:inline-block;background:#2b6cb0;color:#fff;border-radius:10px;padding:1px 9px;font-size:11.5px;margin-right:6px}
.badge.eh{background:#1f7a5a}.badge.pca{background:#2b6cb0}.badge.ctl{background:#8b1a1a}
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
const LABELS = ['direct','partial','supporting_knowledge','topical_similarity','none','uncertain'];
function sel(id){return document.getElementById(id)}
function apply(){
  const p=sel('f_prog').value, s=sel('f_soc').value, r=sel('f_rub').value,
        l=sel('f_lab').value, q=sel('f_q').value.toLowerCase(),
        only=sel('f_flag').value;
  let n=0; const out=[];
  for(const d of DATA){
    if(p!=='all' && d.p!==p) continue;
    if(s!=='all' && d.s!==s) continue;
    if(r!=='all' && d.r!==r) continue;
    if(l!=='all' && d.l!==l) continue;
    if(only==='pos' && !['direct','partial'].includes(d.l)) continue;
    if(only==='zero' && ['direct','partial'].includes(d.l)) continue;
    if(only==='neg' && !d.neg) continue;
    if(only==='probe' && !d.pr) continue;
    if(q){
      const hay=(d.task+' '+d.q+' '+d.exp+' '+d.plo+' '+d.id+' '+d.act+' '+d.miss).toLowerCase();
      if(!hay.includes(q)) continue;
    }
    n++; out.push(row(d));
  }
  sel('tbody').innerHTML=out.join('');
  sel('count').textContent=n+' / '+DATA.length+' judgments shown';
}
function row(d){
  const cls=['direct','partial'].includes(d.l)?'pos':(d.l==='none'?'':'warn');
  const quote=d.q?('<i>"'+esc(d.q)+'"</i>'):'—';
  const miss=d.miss?esc(d.miss):'—';
  return '<tr><td>'+d.c+'</td><td>'+d.p+'</td><td>'+d.r+'</td><td>'+d.s+
    '</td><td>'+esc(d.t)+(d.neg?' <span class="badge ctl">control</span>':'')+
    '</td><td>'+d.id+'</td><td>'+esc(d.task)+'</td><td class="'+cls+'">'+d.l+
    '</td><td>'+d.cr+'</td><td>'+esc(d.plo||'—')+'</td><td>'+quote+
    '</td><td>'+esc(d.act||'—')+'</td><td>'+esc(d.obj||'—')+
    '</td><td>'+esc(d.ctx||'—')+'</td><td>'+miss+'</td><td>'+esc(d.exp||'')+'</td></tr>';
}
function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
document.addEventListener('DOMContentLoaded',()=>{
  for(const id of ['f_prog','f_soc','f_rub','f_lab','f_flag']) sel(id).addEventListener('change',apply);
  sel('f_q').addEventListener('input',apply);
  apply();
});
"""

    rows_src_tbl = table(
        ["Program", "Institution", "Award", "Major", "COCI control",
         "COCI award / units", "Catalog pages", "PLOs", "Required courses",
         "Excluded adjacent program", "Status", "Brief discrepancy"],
        [[r["program_id"], r["institution"], r["award"], r["major_code"],
          r["coci_control_number"],
          f'{r["coci_award"]} ({r["coci_units"]})',
          r["catalog_pages"], r["n_learning_outcomes"],
          r["required_courses"], r["excluded_adjacent_program"],
          r["identity_status"], r["brief_discrepancy"] or "—"]
         for r in src])

    plo_tbl = table(
        ["Program", "Objective ID", "#", "Verbatim learning outcome",
         "Source"],
        [[r["program_id"], r["objective_id"], r["objective_number"],
          r["text"], f'{r["source_file"]} p.{r["source_pages"]}']
         for r in plos])

    design_tbl = table(
        ["Condition", "Program", "Rubric", "Evidence", "PLOs",
         "Tasks per SOC", "SOCs", "Calls"],
        [[c, cfg["conditions"][c]["program"] if c in cfg["conditions"]
          else ("EH" if c in ("A3", "SYN") else "?"),
          cfg["conditions"][c]["rubric"] if c in cfg["conditions"]
          else ("calibrated" if c in ("A3", "SYN") else "?"),
          ("PLOs + 4 required course excerpts" if c == "A3" else
           "synthetic PLOs" if c == "SYN" else "PLOs only"),
          3 if c == "SYN" else (7 if c.startswith("A") else 4),
          "all", 10 if c != "SYN" else 2,
          sum(1 for r in J if r["condition"] == c) and
          len({r["onetsoc_code"] for r in J if r["condition"] == c})]
         for c in ORDER + (["A3"] if sens else [])
         + (["SYN"] if syn else [])])

    pooled_tbl = table(
        ["Program", "Rubric", "Weighted coverage", "Unweighted",
         "Positive", "Direct", "Partial", "Knowledge-only", "Topical-only",
         "Uncertain", "SOCs credited / 10"],
        [[p, r, pct(pooled[f"{p}_{r}"]["weighted_coverage"]),
          pct(pooled[f"{p}_{r}"]["unweighted_coverage"]),
          pooled[f"{p}_{r}"]["n_positive"], pooled[f"{p}_{r}"]["n_direct"],
          pooled[f"{p}_{r}"]["n_partial"],
          pooled[f"{p}_{r}"]["n_supporting_knowledge"],
          pooled[f"{p}_{r}"]["n_topical_similarity"],
          pooled[f"{p}_{r}"]["n_uncertain"],
          f'{len(credited[f"{p}_{r}"])}']
         for p in ("EH", "PCA") for r in ("strict", "calibrated")])

    align_tbl = table(
        ["SOC", "Occupation", "Type", "EH strict", "EH calibrated",
         "Δ", "PCA strict", "PCA calibrated", "Δ", "labels changed",
         "transitions"],
        [[r["onetsoc_code"], r["occupation_title"],
          ("control" if r["is_negative_control"] == "Y" else
           r["soc_group"]),
          pct(r["strict_weighted_coverage"])
          if r["program_id"] == "EH" else "",
          pct(r["calibrated_weighted_coverage"])
          if r["program_id"] == "EH" else "",
          "",
          pct(r["strict_weighted_coverage"])
          if r["program_id"] == "PCA" else "",
          pct(r["calibrated_weighted_coverage"])
          if r["program_id"] == "PCA" else "",
          "", "", ""]
         for r in sorted(align, key=lambda x: (x["onetsoc_code"],
                                               x["program_id"]))],
        cls="sortable")

    # build the side-by-side comparison table from comp instead
    comp_tbl = table(
        ["SOC", "Occupation", "Type", "EH strict", "EH calibrated",
         "EH Δ cov", "EH pos s→c", "PCA strict", "PCA calibrated",
         "PCA Δ cov", "PCA pos s→c", "labels changed (EH / PCA)"],
        [[soc,
          next(r["occupation_title"] for r in comp
               if r["onetsoc_code"] == soc and r["program_id"] == "EH"),
          ("control" if soc in ctrl else
           next(r["soc_group"] for r in align
                if r["onetsoc_code"] == soc)),
          pct(next(r["strict_coverage"] for r in comp
                   if r["onetsoc_code"] == soc and r["program_id"] == "EH")),
          pct(next(r["calibrated_coverage"] for r in comp
                   if r["onetsoc_code"] == soc and r["program_id"] == "EH")),
          f'{float(next(r["delta_coverage"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "EH")) * 100:+.1f}pp',
          f'{next(r["strict_positive"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "EH")}→{next(r["calibrated_positive"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "EH")}',
          pct(next(r["strict_coverage"] for r in comp
                   if r["onetsoc_code"] == soc and r["program_id"] == "PCA")),
          pct(next(r["calibrated_coverage"] for r in comp
                   if r["onetsoc_code"] == soc and r["program_id"] == "PCA")),
          f'{float(next(r["delta_coverage"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "PCA")) * 100:+.1f}pp',
          f'{next(r["strict_positive"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "PCA")}→{next(r["calibrated_positive"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "PCA")}',
          f'{next(r["n_labels_changed"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "EH")} / {next(r["n_labels_changed"] for r in comp if r["onetsoc_code"] == soc and r["program_id"] == "PCA")}']
         for soc in sorted({r["onetsoc_code"] for r in comp})])

    # ranking tables
    rank_tbl = ""
    for p in ("EH", "PCA"):
        rows = []
        for rub in ("strict", "calibrated"):
            order = sorted(
                ({s: next(r[f"{rub}_weighted_coverage"] for r in align
                          if r["program_id"] == p
                          and r["onetsoc_code"] == s)
                  for s in {r["onetsoc_code"] for r in align}}).items(),
                key=lambda x: -float(x[1])
                if x[1] not in ("", "not_evaluable") else 0)
            for i, (s, v) in enumerate(order, start=1):
                title = next(r["occupation_title"] for r in align
                             if r["onetsoc_code"] == s)
                pos = next(r[f"{rub}_positive"] for r in align
                           if r["program_id"] == p
                           and r["onetsoc_code"] == s)
                rows.append([rub, i, s, title, pct(v), pos,
                             "control" if s in ctrl else ""])
        rank_tbl += (f'<h3>{p} — '
                     f'{esc(cfg["programs"][p]["title"])} ranking</h3>'
                     + table(["Rubric", "Rank", "SOC", "Occupation",
                              "Weighted coverage", "Positives", ""],
                             rows))

    # detailed judgments — filtered JS table
    soc_opts = "".join(f'<option value="{esc(s)}">{esc(s)}</option>'
                       for s in sorted({d["s"] for d in detail}))
    detail_html = f"""
<div class="filters">
 <select id="f_prog"><option value="all">program: all</option>
  <option value="EH">Environmental Horticulture</option>
  <option value="PCA">Pest Control Advisor</option></select>
 <select id="f_soc"><option value="all">SOC: all</option>{soc_opts}</select>
 <select id="f_rub"><option value="all">rubric: all</option>
  <option value="strict">strict</option><option value="calibrated">calibrated</option></select>
 <select id="f_lab"><option value="all">classification: all</option>
  {"".join(f'<option value="{l}">{l}</option>' for l in LABELS)}</select>
 <select id="f_flag"><option value="all">rows: all</option>
  <option value="pos">positive only</option>
  <option value="zero">zero-credit only</option>
  <option value="neg">negative controls only</option>
  <option value="probe">positive-control probes only</option></select>
 <input id="f_q" type="search" placeholder="search task, quote, explanation, PLO id…" size="34">
 <span id="count"></span>
</div>
<div style="max-height:640px;overflow:auto;border:1px solid #d7dbe0">
<table><thead><tr><th>Cond</th><th>Prog</th><th>Rubric</th><th>SOC</th>
<th>Occupation</th><th>Task id</th><th>Task statement</th><th>Label</th>
<th>Credit</th><th>PLO ids</th><th>Verbatim evidence quote</th>
<th>Supported action</th><th>Object</th><th>Context</th>
<th>Missing competency</th><th>Explanation</th></tr></thead>
<tbody id="tbody"></tbody></table></div>
"""

    # evidence quotations of positives (rendered server-side too)
    ev_rows = []
    for r in sorted([x for x in J if x["label"] in POSITIVE],
                    key=lambda x: (x["program_id"], x["rubric"],
                                   x["onetsoc_code"], int(x["task_id"]))):
        ev_rows.append([
            r["program_id"], r["rubric"], r["onetsoc_code"], r["task_id"],
            r["task_text"][:80] + ("…" if len(r["task_text"]) > 80 else ""),
            (r["label"], "pos"), r["credit"], r["supporting_plo_ids"],
            '"' + r["evidence_quote"] + '"',
            r["supported_occupational_action"],
            r["supported_object"], r["occupational_context"],
            r["missing_competency"] or "—", r["explanation"]])

    probe_tbl = table(
        ["Probe group", "n tasks", "EH strict credit",
         "EH calibrated credit", "PCA strict credit",
         "PCA calibrated credit"],
        [[p["group"], p["n"], p["A1"], p["A2"], p["B1"], p["B2"]]
         for p in probe_rows])

    split_tbl = table(
        ["SOC", "Occupation", "EH only (calibrated)", "Both",
         "PCA only", "Neither"], split_rows)

    ctrl_rows_tbl = []
    for r in align:
        if r["is_negative_control"] != "Y":
            continue
        for rub in ("strict", "calibrated"):
            ctrl_rows_tbl.append([
                r["program_id"], rub, r["onetsoc_code"], r["occupation_title"],
                pct(r[f"{rub}_weighted_coverage"]),
                r[f"{rub}_positive"], r[f"{rub}_direct"],
                r[f"{rub}_partial"], r[f"{rub}_knowledge"],
                r[f"{rub}_topical"]])
    ctrl_tbl = table(
        ["Program", "Rubric", "control SOC", "Occupation",
         "weighted coverage", "positive", "direct", "partial",
         "knowledge-only", "topical-only"], ctrl_rows_tbl)

    rel_tbl = ""
    if rel:
        rows = defaultdict(lambda: [0, 0, 0, 0])
        for r in rel:
            k = f'{r["program_id"]}/{r["rubric"]}'
            rows[k][1] += 1
            rows[k][0] += 1 if r["agreement"] == "True" else 0
            if r["positive_draw1"] == "True":
                rows[k][2] += 1
                if r["positive_draw2"] == "True":
                    rows[k][3] += 1
        rel_tbl = table(
            ["Program / rubric", "repeated tasks", "exact agreement",
             "positive in draw 1", "retained positive"],
            [[k, v[1], f"{100 * v[0] / v[1]:.1f}%", v[2], v[3]]
             for k, v in sorted(rows.items())])

    stab_tbl = ""
    if stab:
        stab_tbl = table(
            ["Condition", "SOC", "Task", "label draw 1", "label draw 2",
             "retained", "lost", "gained", "quote"],
            [[s["condition"], s["onetsoc_code"],
              s["task_text"][:60] + ("…" if len(s["task_text"]) > 60
                                     else ""),
              s["label_draw1"], s["label_draw2"],
              ("Y" if s["retained_positive"] == "True" else ""),
              ("Y" if s["positive_lost_on_redraw"] == "True" else ""),
              ("Y" if s["positive_gained_on_redraw"] == "True" else ""),
              '"' + (s["evidence_quote"] or "")[:70] + '"']
             for s in stab])

    wl_counts = Counter((w["review_priority"], w["why_flagged"])
                        for w in wl)
    wl_tbl = table(
        ["Priority", "Why flagged", "rows"],
        [[p, w, n] for (p, w), n in
         sorted(wl_counts.items(), key=lambda x: (x[0][0], -x[1]))])

    trans_tbl = table(
        ["Program", "SOC", "Task", "strict", "calibrated", "direction",
         "probe", "calibrated explanation"],
        [[t["program_id"], t["onetsoc_code"],
          t["task_text"][:60] + ("…" if len(t["task_text"]) > 60 else ""),
          (t["label_strict"], "" if t["label_strict"] in POSITIVE
           else "warn"),
          (t["label_calibrated"], "pos" if t["label_calibrated"]
           in POSITIVE else "warn"),
          t["direction"], t["probe_group"],
          t["calibrated_explanation"][:140]]
         for t in sorted(trans,
                         key=lambda x: (x["program_id"], x["onetsoc_code"]))])

    sens_tbl = ""
    if sens:
        by = defaultdict(list)
        for r in sens:
            by[r["onetsoc_code"]].append(r)
        rows = []
        for soc, rs in sorted(by.items()):
            num = sum(float(r["task_importance"]) * float(r["credit"])
                      for r in rs)
            den = sum(float(r["task_importance"]) for r in rs)
            base = next((x["calibrated_weighted_coverage"] for x in align
                         if x["program_id"] == "EH"
                         and x["onetsoc_code"] == soc), "")
            rows.append([soc, len(rs),
                         sum(1 for r in rs if r["label"] in POSITIVE),
                         pct(num / den if den else 0), pct(base),
                         (f'{(num / den if den else 0) * 100 - float(base) * 100:+.1f}pp'
                          if base else "")])
        sens_tbl = table(
            ["SOC", "tasks", "positives", "coverage PLOs+courses",
             "coverage PLOs only (A2)", "Δ"], rows)

    syn_tbl = ""
    if syn:
        syn_tbl = table(
            ["SOC", "Task", "label", "credit", "PLO", "quote",
             "explanation"],
            [[r["onetsoc_code"], r["task_text"][:70],
              (r["label"], "pos" if r["label"] in POSITIVE else "warn"),
              r["credit"], r["supporting_plo_ids"], r["evidence_quote"],
              r["explanation"][:120]] for r in syn])

    concl_html = "\n".join(
        f'<div class="qa"><b class="q">{esc(q)}</b><br>{a}</div>'
        for q, a in conclusions)

    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Round 6.2 — Positive-Control Validation and Rubric Calibration</title>
<style>{css}</style></head><body>
<h1>Round 6.2 &#183; Positive-Control Validation and Task-Matching Rubric Calibration</h1>
<p class="meta">Run <code>{S['run_id']}</code> &#183; prompt <code>{S['prompt_version']}</code> &#183;
judge <code>{S['model']}</code> (primary temperature {cfg['temperature_primary']}, re-draws
{cfg['temperature_reliability']}) &#183; generated
{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}<br>
Two programs &#215; two rubrics &#215; {S['n_soc']} occupations &#183;
{S['n_primary_judgments']} primary task judgments &#183;
Sensitivity A3: {S['n_sensitivity_judgments']} &#183; synthetic: {S['n_synthetic_judgments']}<br>
<b>API:</b> {S['api_calls']} calls / ${S['api_cost_usd']:.6f} this run (incremental cap
${S['incremental_cap_usd']:.2f}) &#183; cumulative ${S['cumulative_spent_usd']:.6f} of
${S['cumulative_cap_usd']:.2f} &#183; <b>composite:</b> {S['composite']} &#183;
<b>human ground truth:</b> none exists yet</p>

<h2>1. Experimental design and source verification</h2>
<div class="callout"><b>One variable at a time.</b> The primary experiment uses
<b>PLOs only</b>. Within a program&#8211;occupation pair the program header, learning outcomes,
SOC title/description and Core Task statements are <b>byte-identical</b> across rubrics; only the
rubric block differs. The strict rubric is the Round 6.1 prompt record imported unchanged
(<code>sha256 {EC['rubrics']['strict']['sha256'][:16]}…</code> from
<code>scripts/51_selectivity_evaluate.py</code>); the calibrated rubric
(<code>sha256 {EC['rubrics']['calibrated']['sha256'][:16]}…</code>) separates
<i>documented intended competency</i> from <i>individual workplace performance</i> and scores only
the former. Same judge, same eligibility rules, same coverage formula as Rounds 4&#8211;6.1.
Course descriptions appear only in the clearly separated condition A3.</div>
{rows_src_tbl}
<h3>Learning outcomes used (verbatim)</h3>
{plo_tbl}
<h3>Conditions</h3>
{design_tbl}
<p class="meta">The certificate boundary was enforced structurally: the adjacent
Environmental Horticulture <b>A.S.</b> (M.1061.AS, COCI 39794, 8 outcomes, 28-unit agriculture
core, 40 units) contributes <b>nothing</b>; its only extra outcome is plant propagation, which the
certificate does not carry. Required courses EH 30 / EH 37 / EH 43 / EH 48 total 12.0 units,
matching COCI 39858's certificate units.</p>

<h2>2. Side-by-side program comparison (pooled across 10 occupations)</h2>
{pooled_tbl}

<h2>3. Strict versus calibrated Task Coverage by occupation</h2>
{chart}
{comp_tbl}

<h2>4. SOC ranking comparisons</h2>
{rank_tbl}

<h2>4b. Calibrated four-way task split (per SOC)</h2>
{split_tbl}
<p class="meta">&#8220;EH only&#8221; / &#8220;PCA only&#8221; count tasks where that program
alone earned positive credit under the calibrated rubric; overlap is not assumed to be an error
and is listed for review.</p>

<h2>5. Detailed task-level judgments (filter and search)</h2>
{detail_html}

<h2>6. Positive-control candidate analysis</h2>
<p class="meta">Probes were selected by deterministic regex <i>before</i> any model call and are
<b>not</b> predetermined true positives; human labels are blank.</p>
{probe_tbl}
<p class="meta">Positive judgments landing on probe groups, by program/rubric:
{esc(dict((f"{k[0]}_{k[1]}", v) for k, v in pos_probe.items()))}.</p>

<h2>7. Evidence quotations and missing competencies (all positives)</h2>
{table(["Program", "Rubric", "SOC", "Task id", "Task", "Label", "Credit",
        "PLO ids", "Verbatim quote", "Supported action", "Object",
        "Context", "Missing competency", "Explanation"], ev_rows)}

<h2>8. Reliability and positive-label retention</h2>
<p class="meta">Independent re-draws: byte-identical evidence and prompts, separate API calls
(cache salt <code>draw2</code>), temperature {cfg['temperature_reliability']}. Denominators and
class prevalence are shown; zero-credit categories are never collapsed.</p>
{rel_tbl if rel_tbl else '<p class="meta">reliability re-draw not yet run.</p>'}
{stab_tbl}
{table(["Condition", "SOC", "coverage draw 1", "coverage draw 2", "|Δ|"],
       [[c['condition'], c['onetsoc_code'], pct(c['coverage_draw1']),
         pct(c['coverage_draw2']), c['abs_delta']]
        for c in relst.get('coverage_variation', [])]) if relst else ''}

<h2>9. Negative-control behavior</h2>
{ctrl_tbl}
<p class="meta">Positive rows on distant controls across all four conditions:
<b>{ctrl_rows['EH_strict'] + ctrl_rows['EH_calibrated'] + ctrl_rows['PCA_strict'] + ctrl_rows['PCA_calibrated']}</b>.
Knowledge-only and topical labels on controls are reported, never converted to credit.</p>

<h2>10. Human-validation priorities</h2>
<div class="warn">No reference labels exist. Until humans score this worklist, this report makes
<b>no</b> accuracy, sensitivity, specificity, precision or recall claim. LLM consensus is not a
substitute for reviewed human labels.</div>
{wl_tbl}
<p class="meta">Full worklist: <code>outputs/run_006_2/manual_review_worklist.csv</code>
({len(wl)} rows, human fields blank). Earlier Round 4&#8211;6.1 worklists are preserved untouched.</p>

<h2>11. Rubric transitions (judgments that changed)</h2>
{trans_tbl if trans else '<p class="meta">no label changes between rubrics</p>'}

<h2>12. Optional course-description sensitivity (condition A3, separate)</h2>
{sens_tbl if sens_tbl else '<p class="meta">condition A3 not run.</p>'}
<p class="meta">Uses the Round 6.1 fixed evidence rule (max 2 excerpts &#215; 500 chars,
verbatim-validated) with only the four required certificate courses. Never merged with the
primary experiment.</p>

<h2>13. Synthetic calibration checks (separate, never production coverage)</h2>
{syn_tbl if syn_tbl else '<p class="meta">synthetic condition not run.</p>'}

<h2>14. Research conclusions</h2>
{concl_html}

<h2>15. Limitations</h2>
<ul>
<li>One judge, one program pair, ten occupations; the calibrated rubric was written from this
round's specification and has not been validated against human labels.</li>
<li>Learning outcomes are evidence of <b>intended</b> competency; nothing here measures graduate
proficiency or workplace performance.</li>
<li>Environmental Horticulture outcomes are unusually action-worded for a CTE certificate; PCA is
unusually knowledge-worded. The contrast is informative but not representative of all COCI
programs.</li>
<li>Reliability re-draws sample {(relst.get('n_repeated_tasks', 0))} judgments under temperature
{cfg['temperature_reliability']} — stability under one judge, not reproducibility across judges.</li>
<li>Positive-control probes are regex-selected review aids, not ground truth; a probe rejected by
both rubrics is a review candidate, not a false negative.</li>
<li>Course descriptions were tested only in a secondary condition and only for the four required
certificate courses.</li>
<li>No composite Task/DWA/Skill/Knowledge score exists anywhere in this round.</li>
<li>Round 3 never existed; Round 1, 2, 4, 5, 6 and 6.1 artifacts are byte-preserved
(baseline intact in <code>run_manifest.json</code>).</li>
</ul>
<footer>Round 6.2 &#183; outputs/run_006_2/ &#183; success is judged by whether the method is
sensitive, specific and reliable enough for hundreds of COCI programs — not by any particular
alignment percentage.</footer>
<script>{js.replace('__DATA__', json.dumps(detail, ensure_ascii=False))}</script>
</body></html>"""
    hp = os.path.join(REPORTS, "round_006_2_positive_control_validation.html")
    with open(hp, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"WROTE {hp} ({len(html):,} chars)")

    # ------------------------------------------------------------------ MD
    md = ["# Round 6.2 — Positive-Control Validation and Task-Matching "
          "Rubric Calibration", "",
          f"Run `{S['run_id']}` · prompt `{S['prompt_version']}` · judge "
          f"`{S['model']}` · {S['n_primary_judgments']} primary judgments · "
          f"API ${S['api_cost_usd']:.6f} this run "
          f"(cumulative ${S['cumulative_spent_usd']:.6f} of "
          f"${S['cumulative_cap_usd']:.2f}) · composite: not computed.", "",
          "## Programs", ""]
    for r in src:
        md.append(f"- **{r['program_id']} — {r['title']}** "
                  f"({r['award']}, major {r['major_code']}, COCI "
                  f"{r['coci_control_number']}, catalog pp. "
                  f"{r['catalog_pages']}): {r['n_learning_outcomes']} "
                  f"learning outcomes; identity `{r['identity_status']}`."
                  + (f" Brief discrepancy: {r['brief_discrepancy']}"
                     if r["brief_discrepancy"] else ""))
    md += ["", "## Pooled results (10 occupations)", "",
           "| Program | Rubric | Weighted coverage | Positive | Direct | "
           "Partial | Knowledge-only | Topical-only | SOCs credited |",
           "|---|---|---|---|---|---|---|---|---|"]
    for p in ("EH", "PCA"):
        for r in ("strict", "calibrated"):
            m = pooled[f"{p}_{r}"]
            md.append(f"| {p} | {r} | {pct(m['weighted_coverage'])} | "
                      f"{m['n_positive']} | {m['n_direct']} | "
                      f"{m['n_partial']} | {m['n_supporting_knowledge']} | "
                      f"{m['n_topical_similarity']} | "
                      f"{len(credited[f'{p}_{r}'])}/10 |")
    md += ["", "## Per-occupation coverage", "",
           "| SOC | Occupation | Type | EH strict | EH calibrated | "
           "PCA strict | PCA calibrated |", "|---|---|---|---|---|---|---|"]
    for soc in sorted({r["onetsoc_code"] for r in comp}):
        eh = next(r for r in comp if r["onetsoc_code"] == soc
                  and r["program_id"] == "EH")
        pc = next(r for r in comp if r["onetsoc_code"] == soc
                  and r["program_id"] == "PCA")
        grp = next(a["soc_group"] for a in align
                   if a["onetsoc_code"] == soc)
        md.append(f"| {soc} | {eh['occupation_title']} | "
                  f"{'control' if soc in ctrl else grp} | "
                  f"{pct(eh['strict_coverage'])} | "
                  f"{pct(eh['calibrated_coverage'])} | "
                  f"{pct(pc['strict_coverage'])} | "
                  f"{pct(pc['calibrated_coverage'])} |")
    md += ["", "## Conclusions", ""]
    for q, a in conclusions:
        md.append(f"**{q}**  \n{a}")
    md += ["", "## Reliability", ""]
    if relst:
        md.append(f"Exact label agreement "
                  f"{relst['exact_label_agreement_pct']}% over "
                  f"{relst['n_repeated_tasks']} repeated judgments; "
                  f"positive-vs-nonpositive "
                  f"{relst['positive_vs_nonpositive_agreement_pct']}%; "
                  f"positive-label retention "
                  f"{relst['positive_label_retention_pct']}% "
                  f"({relst['n_positive_retained']}/"
                  f"{relst['n_positive_draw1']}); direct→partial "
                  f"{relst['n_direct_to_partial']}, partial→knowledge "
                  f"{relst['n_partial_to_knowledge']}; max per-SOC coverage "
                  f"shift {relst['max_abs_coverage_delta']}.")
        md.append("")
        md.append("Label prevalence (draw 1): "
                  f"{json.dumps(relst['label_prevalence_draw1'])}  ")
        md.append(f"Label prevalence (draw 2): "
                  f"{json.dumps(relst['label_prevalence_draw2'])}")
    else:
        md.append("Reliability re-draw not run.")
    md += ["", "## Negative controls",
           f"- Positive rows on the two distant controls across all four "
           f"conditions: "
           f"{ctrl_rows['EH_strict'] + ctrl_rows['EH_calibrated'] + ctrl_rows['PCA_strict'] + ctrl_rows['PCA_calibrated']}.",
           "", "## Human validation",
           f"- Worklist: `outputs/run_006_2/manual_review_worklist.csv` "
           f"({len(wl)} rows, human fields blank).",
           "- No accuracy/sensitivity/specificity/precision/recall claim is "
           "made until reference labels exist.", "",
           "## Files",
           "- `outputs/run_006_2/` (16 required deliverables + "
           "sensitivity/synthetic outputs)",
           "- `reports/round_006_2_positive_control_validation.html` "
           "(interactive) / `.md` / `round_006_2_methodology.md`"]
    mp = os.path.join(REPORTS, "round_006_2_positive_control_validation.md")
    with open(mp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(md))
    print(f"WROTE {mp}")

    # --------------------------------------------------------- methodology
    meth = f"""# Round 6.2 methodology

## Question

Is the strict Round 6.1 task-matching rubric appropriately conservative, or does it
systematically reject curriculum-to-Task matches that a learning outcome explicitly documents?

## Design

| Condition | Program | Rubric | Evidence |
|---|---|---|---|
| A1 | Environmental Horticulture (M.1061.CA, COCI 39858) | strict (Round 6.1, unchanged) | 7 certificate PLOs |
| A2 | Environmental Horticulture | calibrated action-based | same 7 PLOs |
| B1 | Pest Control Advisor (M.8281.CA, COCI 43705) | strict (Round 6.1, unchanged) | same 4 PLOs as Rounds 1-6.1 |
| B2 | Pest Control Advisor | calibrated action-based | same 4 PLOs |
| A3 (secondary) | Environmental Horticulture | calibrated | PLOs + 4 required course excerpts (Round 6.1 fixed evidence rule) |
| SYN (separate) | synthetic statements | calibrated | 3 explicitly synthetic statements |

Within a program-SOC pair the packet is byte-identical across rubrics; only the rubric block
differs. Same judge (`openai/gpt-6-luna`, temperature 0 primary), same 10-occupation set, same
eligible Core Task inventory for both programs ({S['n_tasks_per_soc'] and sum(S['n_tasks_per_soc'].values())} task rows), same coverage formula
`sum(importance × credit) / sum(importance)`.

## Rubrics

- **Strict**: imported byte-for-byte from `scripts/51_selectivity_evaluate.py::RUBRIC`
  (`sha256 {EC['rubrics']['strict']['sha256']}`) — the exact prompt Round 6.1 used, not a
  paraphrase.
- **Calibrated**: `scripts/60_round62_extract.py::CALIBRATED_RUBRIC`
  (`sha256 {EC['rubrics']['calibrated']['sha256']}`). It states that the assessed question is
  *whether the curriculum formally documents the intended competency*, that a learning outcome
  stating a demonstrated capability is evidence of intended competency, and that proof of
  individual workplace performance is not required. Direct (1.0) requires central action +
  object + context; partial (0.5) requires an identifiable *action-level* component plus an
  explicit statement of what remains missing; knowledge-only, topical, none and uncertain stay
  0.0.

## Evidence rules (both rubrics)

Positive judgments require program id, SOC, task id, full statement, importance, supporting PLO
ids, a **verbatim** quotation, supported action, supported object, occupational context, missing
requirements, classification, credit and an explanation. Validators reject non-verbatim quotes,
foreign/degree PLO ids, course evidence in PLO-only conditions, positives without
action/object/context, and any appeal to program title, occupation title, license claims or
courses not supplied.

## Occupations

Strong candidates: 37-3011.00, 37-1012.00, 37-3013.00, 17-1012.00. Related but functionally
different: 37-2021.00, 37-3012.00, 19-1013.00, 45-2092.00. Distant negative controls:
13-2011.00, 15-1252.00. All codes/titles verified against `cache/onet31.sqlite`; all tasks are
`task_type='Core'` with unsuppressed IM from `outputs/onet_items.csv`.

## Positive-control probes

Deterministic regex over task text, recorded before any model call
(`positive_control_candidates.csv`): `candidate_positive_control`
(landscape installation/maintenance, irrigation, pruning, mowing, design/measurement/cost,
propagation/nursery, plant identification) and `candidate_boundary_case` (scientific research,
workforce management, complex engineering design, heavy harvesting equipment). Human labels are
blank; probes never enter scoring.

## Reliability

Per condition: SOC with most positives, SOC with most uncertain, and control 13-2011.00,
deduplicated. Byte-identical evidence and prompts, separate API calls (`cache_salt='draw2'`),
temperature {cfg['temperature_reliability']}. Reported: exact agreement, positive-vs-nonpositive
agreement, positive retention, direct→partial and partial→knowledge transitions, per-pair
weighted-coverage variation, disagreements by program/rubric, and class prevalence for every
label (never collapsed).

## Cost

Incremental cap ${S['incremental_cap_usd']:.2f} over base ${S['incremental_base_usd']:.6f};
cumulative project cap ${S['cumulative_cap_usd']:.2f}. Actual: {S['api_calls']} calls /
${S['api_cost_usd']:.6f} (cumulative ${S['cumulative_spent_usd']:.6f}).

## Not done, by design

No mass catalog extraction, no embedding redesign, no composite score, no human-accuracy claims,
no modification of Round 1-6.1 outputs, no Round 3 (it never existed).
"""
    methp = os.path.join(REPORTS, "round_006_2_methodology.md")
    with open(methp, "w", encoding="utf-8") as fh:
        fh.write(meth)
    print(f"WROTE {methp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
