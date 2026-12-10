#!/usr/bin/env python
"""Round 4, step 5: task-centered reports (HTML + Markdown + methodology).

    uv run --with numpy --with requests python scripts/24_task_report.py

Reports:
    reports/round_004_task_centered_alignment.html   (sortable + filterable)
    reports/round_004_task_centered_alignment.md
    reports/round_004_methodology.md
"""

from __future__ import annotations

import html
import json
import os
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_004")
REPORTS = os.path.join(ROOT, "reports")
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv_module.DictReader(fh))


import csv as csv_module  # noqa: E402


def pc(v, nd=1):
    if v in ("", None, "None"):
        return "n/a"
    return f"{100 * float(v):.{nd}f}%"


def esc(s):
    return html.escape(str(s or ""))


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_004.json"), encoding="utf-8") as fh:
        r4 = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)

    cov = rd(os.path.join(OUT, "task_coverage_results.csv"))
    obj = rd(os.path.join(OUT, "program_objective_alignment.csv"))
    align = rd(os.path.join(OUT, "round_004_soc_alignment.csv"))
    comp = rd(os.path.join(OUT, "round_comparison.csv"))
    JA = rd(os.path.join(OUT, "condition_a_task_judgments.csv"))
    JB = rd(os.path.join(OUT, "condition_b_task_judgments.csv"))
    JC = rd(os.path.join(OUT, "condition_c_context_evaluations.csv"))
    SC = rd(os.path.join(OUT, "condition_scores.csv"))
    sp = rd(os.path.join(OUT, "soc_occupation_profiles.csv"))
    wcp = rd(os.path.join(OUT, "work_context_profiles.csv"))
    audit = json.load(open(os.path.join(OUT, "prompt_input_audit.json"),
                           encoding="utf-8"))
    usage = json.load(open(os.path.join(OUT, "api_usage_summary.json"),
                           encoding="utf-8")) if os.path.exists(
        os.path.join(OUT, "api_usage_summary.json")) else {}
    rel = (rd(os.path.join(OUT, "reliability_results.csv"))
           if os.path.exists(os.path.join(OUT, "reliability_results.csv")) else [])
    ranks = rd(os.path.join(OUT1, "candidate_soc_rankings.csv"))
    ctx = rd(os.path.join(OUT, "onet_task_dwa_context.csv"))

    rank_by = {r["onetsoc_code"]: int(r["retrieval_rank"]) for r in ranks}
    order = [r["onetsoc_code"] for r in
             sorted(ranks, key=lambda x: int(x["retrieval_rank"]))
             if r["judged_top10"] == "Y"]
    title_by = {r["onetsoc_code"]: r["title"] for r in ranks}
    sp_by = {r["onetsoc_code"]: r for r in sp}
    align_by = {r["onetsoc_code"]: r for r in align}
    cov_by = {r["onetsoc_code"]: r for r in cov}
    obj_by = defaultdict(dict)
    for r in obj:
        obj_by[r["onetsoc_code"]][r["objective_id"]] = r
    JAi = {(r["onetsoc_code"], r["task_id"]): r for r in JA}
    JBi = {(r["onetsoc_code"], r["task_id"]): r for r in JB}
    jc_by = defaultdict(list)
    for r in JC:
        jc_by[r["onetsoc_code"]].append(r)
    sc_by = {(r["onetsoc_code"], r["condition"]): r for r in SC
             if r["draw"] == "1"}
    dwas_by = defaultdict(lambda: defaultdict(list))
    for r in ctx:
        dwas_by[r["onetsoc_code"]][r["task_id"]].append(r)
    wcp_by = defaultdict(list)
    for r in wcp:
        wcp_by[r["onetsoc_code"]].append(r)

    sorted_soc = sorted(align, key=lambda r: int(r["rank_round4_weighted"]))

    # ---- analysis: description effect (A vs B) ---------------------------
    desc_stats = {"pos_to_none": 0, "none_to_pos": 0, "other": 0, "total": 0}
    changed_rows = []
    for (s, t), jb in JBi.items():
        ja = JAi.get((s, t))
        if not ja or ja["label"] == jb["label"]:
            continue
        desc_stats["total"] += 1
        pa = ja["label"] in ("direct", "partial")
        pb = jb["label"] in ("direct", "partial")
        kind = ("pos_to_none" if pa and not pb else
                "none_to_pos" if pb and not pa else "other")
        desc_stats[kind] += 1
        changed_rows.append({
            "soc": s, "task_id": t, "a": ja["label"], "b": jb["label"],
            "kind": kind, "task_text": jb["task_text"],
            "quote": jb["evidence_quote"], "comp": jb["supported_competency"],
            "missing": jb["missing_competency"],
            "expl_a": ja["explanation"], "expl_b": jb["explanation"],
        })

    # ---- analysis: context effect (B vs C) -------------------------------
    ctx_stats = {"up": 0, "down": 0, "same": 0, "justified_false": 0}
    for soc in order:
        b = sc_by.get((soc, "B"), {}).get("llm_score")
        c = sc_by.get((soc, "C"), {}).get("llm_score")
        if b is None or c in (None, ""):
            continue
        d = float(c) - float(b)
        ctx_stats["up" if d > 0 else "down" if d < 0 else "same"] += 1
        if any(r["justified_by_program_evidence"] == "False"
               for r in jc_by.get(soc, [])):
            ctx_stats["justified_false"] += 1

    os.makedirs(REPORTS, exist_ok=True)
    _write_html(profile, order, title_by, sp_by, align_by, cov_by, obj_by,
                JAi, JBi, jc_by, sc_by, wcp_by, dwas_by, sorted_soc, comp,
                audit, usage, rel, desc_stats, ctx_stats, changed_rows, cfg, r4)
    _write_md(profile, order, title_by, sp_by, align_by, cov_by, obj_by, JAi,
              JBi, jc_by, sc_by, wcp_by, sorted_soc, comp, usage, rel,
              desc_stats, ctx_stats, changed_rows, cfg, r4, ctx)
    _write_methodology(profile, r4, cfg, usage, audit)
    print("wrote reports/round_004_task_centered_alignment.{html,md}")
    print("wrote reports/round_004_methodology.md")
    return 0


# ==========================================================================
SCRIPT_JS = r"""<script>
function vals(id){const e=document.getElementById(id);return e?e.value:"";}
function applyFilters(){
  const soc=vals("f-soc"), label=vals("f-label"), cond=vals("f-cond"),
        obj=vals("f-obj"), fit=vals("f-fit"),
        imp=parseFloat(vals("f-imp")),
        chg=document.getElementById("f-chg").checked,
        pos=document.getElementById("f-pos").checked,
        q=vals("f-q").trim().toLowerCase();
  let shown=0,total=0;
  document.querySelectorAll(".task.row").forEach(el=>{
    total++;
    const la=el.dataset.labela, lb=el.dataset.labelb;
    const use = (cond==="A") ? la : lb;
    let ok=true;
    if(soc && el.dataset.soc!==soc) ok=false;
    if(ok && label && use!==label) ok=false;
    if(ok && obj){
      const ids=(el.dataset.obj||"").split("|").filter(Boolean);
      if(!ids.includes(obj)) ok=false;
    }
    if(ok && !isNaN(imp) && imp>0){
      const v=parseFloat(el.dataset.imp); if(isNaN(v)||v<imp) ok=false;}
    if(ok && chg && el.dataset.chg!=="Y") ok=false;
    if(ok && pos && el.dataset.pos!=="Y") ok=false;
    if(ok && q && !(el.dataset.txt||"").includes(q)) ok=false;
    el.style.display=ok?"":"none"; if(ok) shown++;
  });
  document.querySelectorAll("tr[data-soc]").forEach(el=>{
    let ok=true;
    if(soc && el.dataset.soc!==soc) ok=false;
    if(ok && fit && el.dataset.fit && el.dataset.fit!==fit) ok=false;
    if(ok && fit && !el.dataset.fit && el.tagName==="TR" &&
       el.closest("#cmp")) ok=false;
    el.style.display=ok?"":"none";
  });
  document.querySelectorAll(".soc").forEach(div=>{
    if(!soc){div.style.display="";return;}
    div.style.display = div.id==="soc-"+soc ? "" : "none";
  });
  document.getElementById("f-count").textContent =
    shown+" / "+total+" task rows";
}
document.querySelectorAll(".filters select,.filters input,.filters checkbox")
  .forEach(el=>el.addEventListener("input",applyFilters));
document.getElementById("f-chg").addEventListener("change",applyFilters);
document.getElementById("f-pos").addEventListener("change",applyFilters);

/* sortable comparison table */
document.querySelectorAll("#cmp th.sortable").forEach(th=>{
  th.addEventListener("click",()=>{
    const k=parseInt(th.dataset.k,10);
    const tb=th.closest("table").tBodies[0];
    const rows=[...tb.rows];
    const asc = th.dataset.dir!=="asc";
    rows.sort((a,b)=>{
      const x=(a.cells[k].textContent||"").trim(),
            y=(b.cells[k].textContent||"").trim();
      const nx=parseFloat(x.replace(/[^0-9.\-]/g,"")),
            ny=parseFloat(y.replace(/[^0-9.\-]/g,""));
      let r;
      if(!isNaN(nx)&&!isNaN(ny)) r=nx-ny; else r=x.localeCompare(y);
      return asc?r:-r;
    });
    [...th.parentNode.children].forEach(h=>delete h.dataset.dir);
    th.dataset.dir = asc?"asc":"desc";
    rows.forEach(r=>tb.appendChild(r));
  });
});
applyFilters();
</script>"""

HEAD = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Round 4 - Task-Centered Program-to-SOC Alignment</title>
<style>
:root{--line:#d9d9d9;--muted:#666;--card:#f7f7f8;--accent:#1a5fb4;
      --direct:#1a7f37;--partial:#b8860b;--none:#777;--uncertain:#a33}
*{box-sizing:border-box}
body{font:14px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;
     margin:0;padding:22px;color:#111}
h1{font-size:21px;margin:0 0 4px} h2{font-size:18px;margin:26px 0 8px}
h3{font-size:15px;margin:16px 0 6px}
.sub{color:var(--muted);margin-bottom:14px}
table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:13px}
th,td{border:1px solid var(--line);padding:5px 7px;text-align:left;
      vertical-align:top}
th{background:var(--card);position:sticky;top:0}
th.sortable{cursor:pointer;user-select:none}
th.sortable:after{content:"  \\2195";color:#aaa;font-size:10px}
tr:hover td{background:#fbfbfd}
.num{text-align:right;font-variant-numeric:tabular-nums}
.badge{display:inline-block;padding:1px 6px;border-radius:9px;font-size:11px;
       border:1px solid;white-space:nowrap}
.b-direct{color:var(--direct);border-color:var(--direct);background:#eaf6ee}
.b-partial{color:var(--partial);border-color:var(--partial);background:#fdf6e3}
.b-none{color:var(--none);border-color:#ccc;background:#f1f1f1}
.b-uncertain{color:var(--uncertain);border-color:var(--uncertain);background:#fdeeee}
.b-fit-compatible{color:var(--direct);border-color:var(--direct);background:#eaf6ee}
.b-fit-partially_compatible{color:var(--partial);border-color:var(--partial);background:#fdf6e3}
.b-fit-incompatible{color:var(--uncertain);border-color:var(--uncertain);background:#fdeeee}
.b-fit-insufficient_evidence{color:#555;border-color:#bbb;background:#eee}
.id{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;
    white-space:nowrap}
.quote{font-style:italic;color:#123}
.muted{color:var(--muted);font-size:12px}
.task{border:1px solid var(--line);border-radius:5px;padding:8px 10px;
      margin:8px 0;background:#fff}
.task h4{margin:0 0 4px;font-size:13.5px}
.dwa{margin:4px 0 0 14px;font-size:12px;color:#333}
.dwa summary{cursor:pointer;color:var(--accent)}
.soc{border:1px solid var(--line);border-radius:6px;padding:12px 14px;
     margin:16px 0;background:#fff}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));
    gap:2px 14px;font-size:13px;margin:6px 0 10px}
.kv div b{display:block;color:var(--muted);font-weight:600;font-size:11.5px;
          text-transform:uppercase}
.note{background:var(--card);border-left:3px solid var(--accent);padding:8px 12px;
      margin:8px 0;font-size:13px}
.warn{border-left-color:var(--uncertain)}
.filters{position:sticky;top:0;background:#fff;border-bottom:2px solid var(--line);
         padding:8px 0 10px;z-index:5}
.filters label{margin-right:11px;font-size:12.5px}
.filters select,.filters input{font-size:12.5px;padding:2px 4px}
.chips span{display:inline-block;margin:0 6px 6px 0;padding:3px 9px;
  border:1px solid var(--line);border-radius:12px;cursor:pointer;font-size:12px;
  background:var(--card)}
.chips span.on{background:var(--accent);color:#fff;border-color:var(--accent)}
.count{color:var(--muted);font-size:12px}
@media print{.filters{position:static}}
</style></head><body>"""


def _write_html(profile, order, title_by, sp_by, align_by, cov_by, obj_by,
                JAi, JBi, jc_by, sc_by, wcp_by, dwas_by, sorted_soc, comp,
                audit, usage, rel, desc_stats, ctx_stats, changed_rows,
                cfg, r4):
    L = []
    A = L.append
    A(HEAD)
    A("<h1>Round 4 — Task-Centered Program-to-SOC Alignment</h1>")
    A(f'<div class="sub">Program <b>{esc(profile["program_title"])}</b> '
      f'({esc(profile["major_code"])}) · run <code>{r4["run_id"]}</code> · '
      f'prompt <code>{r4["prompt_version"]}</code> · judge '
      f'<code>{cfg["models"]["judge"]}</code> · O*NET 31.0 · '
      f'{time.strftime("%Y-%m-%d %H:%M %z")} · '
      f'<b>primary metric = importance-weighted Core Task Coverage</b> '
      f'(GWAs receive no credit in Round 4)</div>')

    # ---------------- prompt audit box ----------------
    A("<h2>1. Prompt-input audit (what earlier rounds actually sent)</h2>")
    A("<table><thead><tr><th>Field in payload</th>"
      "<th>Round 1 independent</th><th>Round 2 hierarchical</th>"
      "<th>Round 4</th></tr></thead><tbody>")
    r1row, r2row = audit["field_matrix"]
    r4_map = {
        "program_title": "yes (A, B, C)",
        "all_four_objectives": "yes (A, B, C)",
        "soc_title": "yes (A, B, C)",
        "full_soc_description": "A: no · B: yes · C: yes",
        "core_tasks": "all eligible Core Tasks (A, B) / judgments (C)",
        "dwa_descriptions": "yes (A, B, C)",
        "gwa_descriptions": "A: no · B: no · C: no (GWA gets no credit)",
        "iwa_descriptions": "yes (A, B, C)",
        "work_context": "C only",
        "course_titles": "no (excluded by design)",
        "credentials_in_payload": "no (tested)",
    }
    for f in r4_map:
        A(f"<tr><td>{f.replace('_',' ')}</td>"
          f"<td>{esc(str(r1row.get(f, '')))}</td>"
          f"<td>{esc(str(r2row.get(f, '')))}</td>"
          f"<td>{esc(r4_map[f])}</td></tr>")
    A("</tbody></table>")
    A('<div class="note">Audit method: the original prompt builders were '
      'imported and their message arrays serialized with <b>no API call</b>, '
      'then substring-tested. Full SOC descriptions <b>were</b> present in '
      'both earlier rounds; DWA/IWA text only from Round 2; Work Context '
      'never. Round 3 does not exist in this project, so the strict rubric '
      'was implemented directly.</div>')

    # ---------------- comparison table ----------------
    A("<h2>2. SOC comparison (default sort = importance-weighted Task "
      "Coverage; click headers to re-sort)</h2>")
    A('<div class="filters"><label>SOC <select id="f-soc">'
      '<option value="">all</option>')
    for soc in order:
        A(f'<option value="{soc}">{soc} {esc(title_by[soc][:34])}</option>')
    A('</select></label>'
      "<label>label <select id='f-label'><option value=''>any</option>"
      "<option>direct</option><option>partial</option>"
      "<option>none</option><option>uncertain</option></select></label>"
      "<label>condition <select id='f-cond'><option value=''>A and B</option>"
      "<option value='A'>A only</option><option value='B'>B only</option>"
      "</select></label>"
      "<label>objective <select id='f-obj'><option value=''>any</option>")
    for o in profile["objectives"]:
        A(f'<option value="{o["objective_id"]}">{o["objective_id"]}</option>')
    A("</select></label>"
      "<label>min importance <input id='f-imp' type='number' step='0.5' "
      "min='0' max='5' style='width:60px'></label>"
      "<label><input type='checkbox' id='f-chg'> only tasks whose label "
      "changed A→B</label>"
      "<label><input type='checkbox' id='f-pos'> only matched "
      "(direct/partial)</label>"
      "<label>Work Context fit <select id='f-fit'><option value=''>any</option>"
      "<option>compatible</option><option>partially_compatible</option>"
      "<option>incompatible</option><option>insufficient_evidence</option>"
      "</select></label>"
      "<label>search <input id='f-q' type='search' style='width:150px'></label>"
      '<span class="count" id="f-count"></span></div>')

    A('<table id="cmp"><thead><tr>'
      '<th class="sortable" data-k="0">SOC</th>'
      '<th class="sortable" data-k="1">Occupation</th>'
      '<th class="sortable num" data-k="2">Retr.</th>'
      '<th class="sortable num" data-k="3">Tasks</th>'
      '<th class="sortable num" data-k="4">Σ IM</th>'
      '<th class="sortable num" data-k="5">R4 weighted TC</th>'
      '<th class="sortable num" data-k="6">R4 unweighted</th>'
      '<th class="sortable num" data-k="7">Obj align</th>'
      '<th class="sortable num" data-k="8">A</th>'
      '<th class="sortable num" data-k="9">B</th>'
      '<th class="sortable num" data-k="10">C</th>'
      '<th class="sortable" data-k="11">Work ctx fit</th>'
      '<th class="sortable num" data-k="12">R2 score</th>'
      '<th class="sortable num" data-k="13">R2 pooled</th>'
      '<th class="sortable num" data-k="14">rank Δ R2→R4</th>'
      '</tr></thead><tbody>')
    comp_by = {c["onetsoc_code"]: c for c in comp}
    for r in sorted_soc:
        soc = r["onetsoc_code"]
        c = comp_by.get(soc, {})
        A(f'<tr data-soc="{soc}" data-fit="{esc(r["work_context_fit"])}">'
          f'<td class=id>{soc}</td><td>{esc(r["occupation_title"])}'
          f'<div class="muted">{esc(sp_by[soc]["occupation_description"][:180])}…</div></td>'
          f'<td class=num>{r["retrieval_rank"]}</td>'
          f'<td class=num>{r["n_eligible_core_tasks"]}</td>'
          f'<td class=num>{r["sum_task_importance"]}</td>'
          f'<td class=num><b>{pc(r["task_coverage_weighted_condition_b"])}</b></td>'
          f'<td class=num>{pc(r["task_coverage_unweighted_condition_b"])}</td>'
          f'<td class=num>{pc(r["program_objective_alignment"])}</td>'
          f'<td class=num>{r["llm_score_condition_a"]}</td>'
          f'<td class=num>{r["llm_score_condition_b"]}</td>'
          f'<td class=num>{r["llm_score_condition_c"]}</td>'
          f'<td><span class="badge b-fit-{esc(r["work_context_fit"])}">'
          f'{esc(r["work_context_fit"])}</span></td>'
          f'<td class=num>{esc(c.get("round2_llm_score", ""))}</td>'
          f'<td class=num>{pc(c.get("round2_combined_coverage_gwa_based"))}</td>'
          f'<td class=num>{esc(str(c.get("rank_change_vs_round2", "")))}</td>'
          f'</tr>')
    A("</tbody></table>")

    # ---------------- analysis ----------------
    A("<h2>3. What changed, and why</h2>")
    A("<h3>Condition A → B (does the official SOC description help?)</h3>")
    A(f"<p>{desc_stats['total']} of {sum(1 for _ in JBi)} task labels changed "
      f"when the occupation description was added: "
      f"<b>{desc_stats['pos_to_none']}</b> positive→none (description "
      f"prevented a topical match), "
      f"<b>{desc_stats['none_to_pos']}</b> none→positive (description "
      f"justified a match), "
      f"{desc_stats['other']} other.</p>")
    if changed_rows:
        A('<table><thead><tr><th>SOC</th><th>task</th><th>A</th><th>B</th>'
          "<th>direction</th><th>Condition B explanation</th></tr></thead><tbody>")
        for ch in sorted(changed_rows, key=lambda x: (x["soc"], x["task_id"])):
            A(f'<tr data-soc="{ch["soc"]}" data-fit="">'
              f'<td class=id>{ch["soc"]}</td>'
              f'<td>{esc(ch["task_text"][:130])}</td>'
              f'<td><span class="badge b-{ch["a"]}">{ch["a"]}</span></td>'
              f'<td><span class="badge b-{ch["b"]}">{ch["b"]}</span></td>'
              f'<td>{ch["kind"].replace("_"," → ")}</td>'
              f'<td class=muted>{esc(ch["expl_b"][:200])}</td></tr>')
        A("</tbody></table>")
    A("<h3>Condition B → C (does Work Context change the holistic view?)</h3>")
    A(f"<p>Holistic score moved up for {ctx_stats['up']} SOC(s), down for "
      f"{ctx_stats['down']}, unchanged for {ctx_stats['same']}; "
      f"{ctx_stats['justified_false']} SOC(s) flagged "
      f"<i>justified_by_program_evidence = false</i>. Work Context never "
      f"changed a task judgment or Task Coverage value.</p>")

    # ---------------- reliability ----------------
    if rel:
        A("<h3>Reliability (independent re-draws, identical inputs)</h3>")
        A("<table><thead><tr><th>Condition</th><th>SOCs</th><th>Items</th>"
          "<th>Label agreement</th><th>Score draw 1</th><th>Score draw 2</th>"
          "<th>exact</th><th>within ±1</th></tr></thead><tbody>")
        for r in rel:
            A(f"<tr><td>{r['condition']}</td><td class=id>{r['socs']}</td>"
              f"<td class=num>{r['items_compared']}</td>"
              f"<td class=num>{100*float(r['label_agreement']):.1f}%</td>"
              f"<td>{esc(r['scores_draw1'])}</td>"
              f"<td>{esc(r['scores_draw2'])}</td>"
              f"<td class=num>{r['score_exact_matches']}</td>"
              f"<td class=num>{r['score_within_1']}</td></tr>")
        A("</tbody></table>")

    # ---------------- special analysis ----------------
    A("<h3>Special analysis: does the task-centered approach change the "
      "rankings?</h3>")
    A("<table><thead><tr><th>SOC</th><th>Occupation</th>"
      "<th>R2 rank (GWA-based)</th><th>R4 rank (weighted)</th>"
      "<th>rank Δ</th><th>judgment effect vs R2 (pp)</th>"
      "<th>importance-weight effect (pp)</th></tr></thead><tbody>")
    for c in sorted(comp, key=lambda x: int(x["rank_round4_weighted"])):
        A(f'<tr data-soc="{c["onetsoc_code"]}" data-fit="">'
          f'<td class=id>{c["onetsoc_code"]}</td>'
          f'<td>{esc(c["occupation_title"])}</td>'
          f'<td class=num>{c["rank_round2"]}</td>'
          f'<td class=num>{c["rank_round4_weighted"]}</td>'
          f'<td class=num>{esc(str(c["rank_change_vs_round2"]))}</td>'
          f'<td class=num>{esc(str(c["judgment_effect_vs_round2_pp"]))}</td>'
          f'<td class=num>{esc(str(c["importance_weight_effect_pp"]))}</td>'
          f"</tr>")
    A("</tbody></table>")
    A('<div class="note warn">General agricultural occupations previously '
      'benefited from GWA-level credit (Round 1/2 pooled figures included '
      'broad activities). In Round 4 only occupation-specific Core Tasks '
      'earn credit, and every positive credit must cite a verbatim phrase '
      'from a learning objective — so topical overlap alone can no longer '
      'raise a score. See section 6 per SOC for the tasks that actually '
      'drive each ranking.</div>')

    # ---------------- per SOC ----------------
    A("<h2>4. Occupational profiles and task-level evidence</h2>")
    for _row in sorted_soc:
        soc = _row["onetsoc_code"]
        s = sp_by[soc]
        a = align_by[soc]
        c = cov_by[soc]
        _soc_section(A, soc, s, a, c, obj_by[soc], JAi, JBi, jc_by[soc],
                     sc_by, wcp_by[soc], dwas_by[soc], profile, title_by)

    A(SCRIPT_JS)
    A("</body></html>")
    path = os.path.join(REPORTS, "round_004_task_centered_alignment.html")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _soc_section(A, soc, s, a, c, objmap, JAi, JBi, jc_rows, sc_by, wcp_rows,
                 dwas, profile, title_by):
    A(f'<div class="soc" id="soc-{soc}">')
    A(f'<h3>{soc} — {esc(s["occupation_title"])}</h3>')
    A('<div class="kv">')
    for lab, val in (
        ("Retrieval rank", s["retrieval_rank"]),
        ("Round 2 combined (GWA-based)", pc(a["round2_combined_coverage"])),
        ("Round 2 task coverage", pc(a["round2_task_coverage"])),
        ("Round 4 weighted Task Coverage (B)",
         f'<b>{pc(a["task_coverage_weighted_condition_b"])}</b>'),
        ("Round 4 unweighted (B)",
         pc(a["task_coverage_unweighted_condition_b"])),
        ("Round 4 weighted (A, no description)",
         pc(a["task_coverage_weighted_condition_a"])),
        ("Program Objective Alignment",
         pc(a["program_objective_alignment"])),
        ("Eligible Core Tasks", f'{a["n_eligible_core_tasks"]} '
                                f'(Σ importance {a["sum_task_importance"]})'),
        ("Scores A / B / C",
         f'{a["llm_score_condition_a"]} / {a["llm_score_condition_b"]} / '
         f'<b>{a["llm_score_condition_c"]}</b>'),
        ("Work Context fit",
         f'<span class="badge b-fit-{esc(a["work_context_fit"])}">'
         f'{esc(a["work_context_fit"])}</span>'),
        ("Labels A→B changed", a["label_changes_a_to_b"]),
        ("Direct / partial / none / uncertain (B)",
         f'{a["n_direct_condition_b"]} / {a["n_partial_condition_b"]} / '
         f'{a["n_none_condition_b"]} / {a["n_uncertain_condition_b"]}'),
        ("Rank change R2 → R4", a["rank_change_vs_round2"]),
    ):
        A(f"<div><b>{lab}</b>{val}</div>")
    A("</div>")
    A(f'<div class="note"><b>Official SOC description.</b> '
      f'{esc(s["occupation_description"])}</div>')
    A(f'<div class="note"><b>Defining tasks (highest importance).</b> '
      f'{esc(s["defining_task_1"])}<br>{esc(s["defining_task_2"])}'
      f'<br>{esc(s["defining_task_3"])}</div>')

    # work context
    A("<h4>Work Context (Condition C only — never part of Task Coverage)</h4>")
    A("<table><thead><tr><th>Dimension</th><th>Element</th>"
      "<th>Measurement</th><th>Scale/unit</th><th>Dominant response</th>"
      "<th>Classification</th><th>Explanation</th></tr></thead><tbody>")
    jc_by_dim = {r["dimension"]: r for r in jc_rows}
    for r in sorted(wcp_rows, key=lambda x: (x["dimension"], x["element_id"])):
        j = jc_by_dim.get(r["dimension"], {})
        A(f'<tr data-soc="{soc}" data-fit="{esc(j.get("classification",""))}">'
          f'<td>{esc(r["dimension"])}</td>'
          f'<td class=id>{r["element_id"]}<div class=muted>'
          f'{esc(r["element_name"])}</div></td>'
          f'<td class=num>{esc(r["value"])}</td>'
          f'<td class=muted>{esc(r["scale_id"])} {esc(r["scale_min"])}-'
          f'{esc(r["scale_max"])} · {esc(r["unit"])}</td>'
          f'<td class=muted>{esc(r["dominant_category"])}</td>'
          f'<td>{esc(j.get("classification",""))}</td>'
          f'<td class=muted>{esc((j.get("explanation") or "")[:220])}</td></tr>')
    A("</tbody></table>")
    if jc_rows:
        r0 = jc_rows[0]
        A(f'<div class="note"><b>Condition C assessment:</b> fit = '
          f'<b>{esc(r0["overall_work_context_fit"])}</b>, score '
          f'{esc(r0["score_condition_b"])} → {esc(r0["score_condition_c"])}. '
          f'{esc(r0["difference_from_condition_b"])} '
          f'<br><span class="muted">Justified by program evidence: '
          f'{esc(r0["justified_by_program_evidence"])} · '
          f'Insufficient-evidence notes: '
          f'{esc(r0["insufficient_evidence_notes"])}</span></div>')

    # tasks
    A("<h4>Core Tasks — Condition A (task+DWA) vs Condition B (+ description)"
      "</h4>")
    rows = [jb for (s2, tid), jb in JBi.items() if s2 == soc]
    rows.sort(key=lambda r: -float(r["task_importance"]))
    for jb in rows:
        ja = JAi.get((soc, jb["task_id"]))
        changed = ja and ja["label"] != jb["label"]
        pos = jb["label"] in ("direct", "partial")
        A(f'<div class="task row" data-soc="{soc}" data-type="task" '
          f'data-label="{jb["label"]}" '
          f'data-labela="{ja["label"] if ja else ""}" '
          f'data-labelb="{jb["label"]}" '
          f'data-imp="{jb["task_importance"]}" '
          f'data-obj="{esc(jb["supporting_objective_ids"])}" '
          f'data-chg="{"Y" if changed else "N"}" data-pos="{"Y" if pos else "N"}" '
          f'data-cond="B" '
          f'data-txt="{esc((jb["task_text"] + " " + jb["explanation"]).lower())}">')
        A(f'<h4><span class="id">task {jb["task_id"]}</span> · importance '
          f'{float(jb["task_importance"]):.2f} · relevance '
          f'{float(jb["task_relevance"]):.0f} · '
          f'A <span class="badge b-{ja["label"] if ja else ""}">'
          f'{ja["label"] if ja else "—"}</span> → '
          f'B <span class="badge b-{jb["label"]}">{jb["label"]}</span>'
          + (' <b class="quote">changed by the SOC description</b>'
             if changed else "") + "</h4>")
        A(f'<div>“{esc(jb["task_text"])}”</div>')
        if pos:
            A(f'<div class="muted">objective <span class=id>'
              f'{esc(jb["supporting_objective_ids"])}</span> — exact quote: '
              f'<span class="quote">“{esc(jb["evidence_quote"])}”</span></div>')
            A(f'<div class="muted">principal action: '
              f'{esc(jb["principal_occupational_action"])}<br>'
              f'supported competency: {esc(jb["supported_competency"])}'
              + (f'<br>missing competency: {esc(jb["missing_competency"])}'
                 if jb["missing_competency"] else "") + "</div>")
        A(f'<div class="muted">B explanation: {esc(jb["explanation"])}</div>')
        if ja and changed:
            A(f'<div class="muted">A explanation: {esc(ja["explanation"])}</div>')
        dlist = dwas.get(jb["task_id"], [])
        if dlist:
            ids = ", ".join(f'<span class=id>{esc(d["dwa_element_id"])}</span>'
                            for d in dlist)
            A(f'<details class="dwa"><summary>official DWAs ({len(dlist)}): '
              f"{ids}</summary>")
            for d in dlist:
                A(f'<div>DWA {esc(d["dwa_element_id"])} “{esc(d["dwa_name"])}”'
                  f'<div class=muted>IWA {esc(d["iwa_element_id"])} '
                  f'“{esc(d["iwa_name"])}” · GWA {esc(d["gwa_element_id"])} '
                  f'“{esc(d["gwa_name"])}” (context only, no credit)</div></div>')
            A("</details>")
        A("</div>")
    A("</div>")


# ==========================================================================
def _write_md(profile, order, title_by, sp_by, align_by, cov_by, obj_by, JAi,
              JBi, jc_by, sc_by, wcp_by, sorted_soc, comp, usage, rel,
              desc_stats, ctx_stats, changed_rows, cfg, r4, ctx):
    L = []
    A = L.append
    A("# Round 4 — Task-Centered Program-to-SOC Alignment")
    A("")
    A(f"- Program **{profile['program_title']}** ({profile['major_code']}), "
      f"{profile['objective_count']} verified learning objectives · run "
      f"`{r4['run_id']}` · prompt `{r4['prompt_version']}` · judge "
      f"`{cfg['models']['judge']}` · O*NET 31.0")
    A(f"- **Primary metric:** importance-weighted Core Task Coverage = "
      f"Σ(importance × credit) / Σ(importance). GWAs, IWAs, DWAs and Work "
      f"Context receive **no** matching credit.")
    A(f"- Program identity (COCI): **{profile['coci_match_status']}**; "
      f"TOP/CIP and course titles held out.")
    A("")
    A("## 1. Prompt-input audit")
    A("")
    A("| Field | Round 1 independent | Round 2 hierarchical | Round 4 |")
    A("|---|---|---|---|")
    r1, r2 = None, None
    import json as _json
    audit = _json.load(open(os.path.join(OUT, "prompt_input_audit.json"),
                            encoding="utf-8"))
    r1, r2 = audit["field_matrix"]
    r4m = {"program_title": "yes (A,B,C)", "all_four_objectives": "yes (A,B,C)",
           "soc_title": "yes (A,B,C)",
           "full_soc_description": "A: no · B: yes · C: yes",
           "core_tasks": "all eligible (A,B); judgments (C)",
           "dwa_descriptions": "yes (A,B,C)",
           "gwa_descriptions": "no (no credit in R4)",
           "iwa_descriptions": "yes (A,B,C)", "work_context": "C only",
           "course_titles": "no", "credentials_in_payload": "no (tested)"}
    for f, v in r4m.items():
        A(f"| {f.replace('_',' ')} | {r1.get(f,'')} | {r2.get(f,'')} | {v} |")
    A("")
    A("> Both earlier rounds **did** send the full official SOC description. "
      "Round 3 does not exist in this project, so the strict rubric was "
      "implemented directly with Round 2 as baseline.")
    A("")
    A("## 2. SOC comparison (sorted by Round 4 weighted Task Coverage)")
    A("")
    A("| R4 rank | SOC | Occupation | Retr | Tasks | ΣIM | **R4 weighted** | "
      "R4 unweighted | Obj align | A | B | C | Work ctx fit | R2 pooled | "
      "R2 score | rank Δ |")
    A("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    comp_by = {c["onetsoc_code"]: c for c in comp}
    for r in sorted_soc:
        c = comp_by[r["onetsoc_code"]]
        A(f'| {r["rank_round4_weighted"]} | {r["onetsoc_code"]} | '
          f'{r["occupation_title"]} | {r["retrieval_rank"]} | '
          f'{r["n_eligible_core_tasks"]} | {r["sum_task_importance"]} | '
          f'**{pc(r["task_coverage_weighted_condition_b"])}** | '
          f'{pc(r["task_coverage_unweighted_condition_b"])} | '
          f'{pc(r["program_objective_alignment"])} | '
          f'{r["llm_score_condition_a"]} | {r["llm_score_condition_b"]} | '
          f'{r["llm_score_condition_c"]} | {r["work_context_fit"]} | '
          f'{pc(c["round2_combined_coverage_gwa_based"])} | '
          f'{c["round2_llm_score"]} | {c["rank_change_vs_round2"]} |')
    A("")
    A("Condition A excludes the SOC description; B adds it; C adds Work "
      "Context without touching task judgments. Round 1/2 pooled values are "
      "GWA-based historical reference measures, **not** comparable in "
      "definition to Round 4 task coverage.")
    A("")
    A("## 3. Condition effects")
    A("")
    A(f"- **A → B (official description):** {desc_stats['total']} labels "
      f"changed — {desc_stats['pos_to_none']} positive→none, "
      f"{desc_stats['none_to_pos']} none→positive, {desc_stats['other']} "
      f"other.")
    A(f"- **B → C (Work Context):** score up for {ctx_stats['up']}, down for "
      f"{ctx_stats['down']}, unchanged for {ctx_stats['same']}; "
      f"{ctx_stats['justified_false']} flagged "
      f"`justified_by_program_evidence=false`. Task Coverage unchanged by "
      f"design.")
    if rel:
        for r in rel:
            A(f"- **Reliability ({r['condition']}, draw 2):** "
              f"{100*float(r['label_agreement']):.1f}% label agreement over "
              f"{r['items_compared']} items; scores draw1 "
              f"{r['scores_draw1']} vs draw2 {r['scores_draw2']} "
              f"({r['score_exact_matches']} exact, {r['score_within_1']} "
              f"within ±1).")
    A("")
    if changed_rows:
        A("### Tasks whose label changed when the description was added")
        A("")
        A("| SOC | Task | A | B | direction | B explanation |")
        A("|---|---|---|---|---|---|")
        for ch in sorted(changed_rows, key=lambda x: (x["soc"], x["task_id"])):
            A(f'| {ch["soc"]} | {ch["task_text"][:90]} | {ch["a"]} | '
              f'{ch["b"]} | {ch["kind"].replace("_"," → ")} | '
              f'{ch["expl_b"][:120]} |')
        A("")
    A("## 4. Evidence per SOC")
    A("")
    for _row in sorted_soc:
        soc = _row["onetsoc_code"]
        s, a = sp_by[soc], align_by[soc]
        A(f'### {soc} — {a["occupation_title"]}')
        A("")
        A(f'- Weighted Task Coverage **{pc(a["task_coverage_weighted_condition_b"])}** '
          f'(unweighted {pc(a["task_coverage_unweighted_condition_b"])}; '
          f'Condition A weighted {pc(a["task_coverage_weighted_condition_a"])}) '
          f'over {a["n_eligible_core_tasks"]} Core Tasks, '
          f'Σ importance {a["sum_task_importance"]}; Program Objective '
          f'Alignment {pc(a["program_objective_alignment"])}')
        A(f'- Scores A/B/C = {a["llm_score_condition_a"]} / '
          f'{a["llm_score_condition_b"]} / {a["llm_score_condition_c"]} · '
          f'Work Context fit = **{a["work_context_fit"]}** · labels changed '
          f'A→B: {a["label_changes_a_to_b"]} · R2 rank → R4 rank: '
          f'{a["rank_round2"]} → {a["rank_round4_weighted"]}')
        A(f'- SOC description: {s["occupation_description"]}')
        rows = [jb for (s2, t), jb in JBi.items() if s2 == soc]
        rows.sort(key=lambda r: -float(r["task_importance"]))
        pos = [r for r in rows if r["label"] in ("direct", "partial")]
        A("")
        A(f'**Supported Core Tasks ({len(pos)} of {len(rows)})**')
        A("")
        A("| Task | IM | A | B | Objective | Exact quote | Supported | Missing |")
        A("|---|---|---|---|---|---|---|---|")
        for r in pos:
            ja = JAi.get((soc, r["task_id"]))
            A(f'| {r["task_id"]} “{r["task_text"][:110]}” | '
              f'{float(r["task_importance"]):.2f} | '
              f'{ja["label"] if ja else "—"} | {r["label"]} | '
              f'{r["supporting_objective_ids"]} | '
              f'*{r["evidence_quote"][:90]}* | '
              f'{r["supported_competency"][:80]} | '
              f'{r["missing_competency"][:60] or "—"} |')
        A("")
        A(f"**Unsupported / uncertain Core Tasks "
          f"({len(rows) - len(pos)})** — sorted by importance")
        A("")
        A("| Task | IM | B | Why not supported |")
        A("|---|---|---|---|")
        for r in sorted([x for x in rows if x["label"] not in ("direct",
                                                                "partial")],
                        key=lambda x: -float(x["task_importance"])):
            A(f'| {r["task_id"]} “{r["task_text"][:110]}” | '
              f'{float(r["task_importance"]):.2f} | {r["label"]} | '
              f'{r["explanation"][:150]} |')
        A("")
        A("**Program objective alignment**")
        A("")
        A("| Objective | Best task credit | Task | Quote |")
        A("|---|---|---|---|")
        for oid, r in obj_by[soc].items():
            A(f'| {oid} | {r["best_task_credit_condition_b"]} | '
              f'{r["best_matching_task_id"] or "—"} | '
              f'*{(r["evidence_quote"] or "—")[:80]}* |')
        A("")
        if jc_by.get(soc):
            r0 = jc_by[soc][0]
            A(f'**Work Context (Condition C):** fit = '
              f'`{r0["overall_work_context_fit"]}` · score '
              f'{r0["score_condition_b"]} → {r0["score_condition_c"]} · '
              f'{r0["difference_from_condition_b"]}')
            A("")
            A("| Dimension | Classification | Explanation |")
            A("|---|---|---|")
            for r in jc_by[soc]:
                A(f'| {r["dimension"]} | {r["classification"]} | '
                  f'{r["explanation"][:170]} |')
            A("")
    A("## 5. Round 1–4 comparison")
    A("")
    A("| SOC | R1 task cov | R1 pooled (GWA) | R2 task cov | R2 combined | "
      "R3 | R4 unweighted | R4 weighted | POA | A/B/C scores | rank R2→R4 | "
      "judgment effect (pp) | weight effect (pp) |")
    A("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c in sorted(comp, key=lambda x: int(x["rank_round4_weighted"])):
        A(f'| {c["onetsoc_code"]} | {pc(c["round1_task_coverage_unweighted"])} | '
          f'{pc(c["round1_pooled_coverage_gwa_based"])} | '
          f'{pc(c["round2_task_coverage_unweighted"])} | '
          f'{pc(c["round2_combined_coverage_gwa_based"])} | n/a | '
          f'{pc(c["round4_unweighted_task_coverage"])} | '
          f'**{pc(c["round4_weighted_task_coverage"])}** | '
          f'{pc(c["round4_program_objective_alignment"])} | '
          f'{c["round4_score_condition_a"]}/{c["round4_score_condition_b"]}/'
          f'{c["round4_score_condition_c"]} | '
          f'{c["rank_round2"]}→{c["rank_round4_weighted"]} | '
          f'{c["judgment_effect_vs_round2_pp"]} | '
          f'{c["importance_weight_effect_pp"]} |')
    A("")
    A("`judgment effect` compares Round 4 unweighted with Round 2 task "
      "coverage — same denominator, so the difference is attributable to the "
      "LLM judgments. `weight effect` is the within-Round-4 difference between "
      "weighted and unweighted values — attributable to the importance "
      "weighting alone. GWA-based pooled/combined values are historical and "
      "not definitionally identical to any Round 4 measure.")
    A("")
    A("## 6. Why the task-centered approach changes the rankings")
    A("")
    A("- Round 1/2 coverage credited broad GWAs shared by hundreds of "
      "occupations, which rewarded topical similarity (a program about "
      "agriculture lifted *general agricultural* occupations).")
    A("- Round 4 scores only occupation-specific Core Tasks, weights them by "
      "O*NET importance, and demands a verbatim learning-objective phrase for "
      "every point of credit.")
    A("- Consequently an occupation now rises only when the program's "
      "objectives demonstrably cover its *defining tasks* — see section 4 for "
      "the exact tasks behind each score, and section 3 for tasks whose "
      "credit disappeared once the official description was supplied.")
    A("")
    A("## 7. API usage")
    A("")
    A(f"- {usage.get('calls',0)} calls, {usage.get('prompt_tokens',0):,} "
      f"prompt + {usage.get('completion_tokens',0):,} completion tokens "
      f"({usage.get('reasoning_tokens',0):,} reasoning) = "
      f"**${usage.get('cost_usd',0):.5f}** for Round 4")
    A(f"- Cumulative Rounds 1–4: ${usage.get('cumulative_all_runs_usd',0):.5f} "
      f"of ${usage.get('budget_cap_total_usd',2.0):.2f} cap")
    A("")
    A("## 8. Limitations")
    A("")
    A("1. No reference matches exist — consistency and stricter evidence are "
      "*not* accuracy. The manual-review worklist is required before any "
      "accuracy claim.")
    A("2. Objectives are largely conceptual, so physical-performance tasks "
      "structurally cannot earn `direct` credit; that is a property of the "
      "documented curriculum, not proof of a training gap.")
    A("3. Work Context is classified, never weighted — no percentage is "
      "reported, by design.")
    A("4. Only the same 10 SOCs; retrieval unchanged since Round 1.")
    A("5. Round 3 is absent, so no strict-rubric baseline exists before "
      "Round 4.")
    A("6. Program identity remains unverified; crosswalk comparison remains "
      "`pending`.")
    A("")
    path = os.path.join(REPORTS, "round_004_task_centered_alignment.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


# ==========================================================================
def _write_methodology(profile, r4, cfg, usage, audit):
    L = []
    A = L.append
    A("# Round 4 methodology — task-centered alignment with occupational context")
    A("")
    A(f"Run `{r4['run_id']}`, prompt `{r4['prompt_version']}`, generated "
      f"{time.strftime('%Y-%m-%d %H:%M %z')}.")
    A("")
    A("## 1. Research question")
    A("")
    A("> How well do a college program's learning objectives prepare students "
      "for an occupation's important tasks, considering the occupation's "
      "actual duties, description, and working context?")
    A("")
    A("Rounds 1–2 credited GWAs, which are shared by hundreds of occupations "
      "and therefore reward topical overlap. Round 4 makes **Core Tasks the "
      "only scored units**; DWAs interpret tasks, the SOC description "
      "validates relevance, and Work Context assesses suitability.")
    A("")
    A("## 2. Dataset")
    A("")
    A("| Component | Source | Rows |")
    A("|---|---|---|")
    A("| Occupation identity/description | `occupation_data` | 10 |")
    A("| Eligible Core Tasks (IM, RT, suppression) | `task_statements` + "
      "`task_ratings` | 174 across the 10 SOCs |")
    A("| Task → DWA → IWA → GWA | `tasks_to_dwas` + `gwas_to_iwas_to_dwas` | "
      "official many-to-many, context only |")
    A("| Work Context | `work_context` + `scales_reference` + "
      "`work_context_categories` | 9 predefined dimensions, 22 elements × 10 "
      "SOCs, all 3,380 records retained |")
    A("")
    A("### Work Context scales (interpreted, never conflated)")
    A("")
    A("| Scale | Meaning | Range | Use |")
    A("|---|---|---|---|")
    A("| `CX` | occupation **mean rating** on a context scale | 1–5 | profile "
      "value; NOT importance |")
    A("| `CXP` | **percentage of responses** per category | 0–100 | "
      "distribution; NOT importance |")
    A("| `CT` | categorical response (e.g. work schedule type) | code 1–3 | "
      "labelled with its category description |")
    A("| `CTP` | percentage of responses per category | 0–100 | distribution |")
    A("")
    A("Predefined dimensions (identical for all ten occupations): " +
      ", ".join(f"`{d}`" for d in r4["work_context_dimensions"]) + ".")
    A("")
    A("## 3. Conditions")
    A("")
    A("| Condition | Includes | Excludes | Output |")
    A("|---|---|---|---|")
    A("| **A** Task + DWA baseline | program title, 4 objectives, SOC title, "
      "all eligible Core Tasks, official DWAs/IWAs/GWAs as context, strict "
      "rubric | SOC description, Work Context | per-task labels + 0–10 |")
    A("| **B** + SOC description | everything in A **plus** the full official "
      "occupation description | Work Context | per-task labels + 0–10 |")
    A("| **C** Occupational context | program, SOC title/description, B's "
      "validated judgments, DWA relationships, selected Work Context | task "
      "rejudgment | suitability classification + 0–10 |")
    A("")
    A("Prompt-input audit (`prompt_input_audit.json`) rebuilt the actual "
      "Round 1/2 payloads from the original builders with no API call: both "
      "earlier rounds **did** include the full SOC description; DWA/IWA text "
      "only appeared from Round 2; Work Context never; no credentials in any "
      "payload. Sanitized packet samples for all three Round 4 conditions are "
      "saved alongside it.")
    A("")
    A("## 4. Strict rubric and evidence requirements")
    A("")
    A("| Label | Credit | Meaning |")
    A("|---|---|---|")
    A("| direct | 1.0 | objective establishes a competency substantially "
      "equivalent to the principal occupational action, or a clearly specified "
      "knowledge-based responsibility |")
    A("| partial | 0.5 | objective establishes a specific, meaningful "
      "component but not all essential components; subject familiarity is not "
      "enough |")
    A("| none | 0.0 | no substantive support |")
    A("| uncertain | 0.0 | ambiguous wording / insufficient evidence, kept "
      "distinct from none |")
    A("")
    A("Every `direct`/`partial` judgment must carry: supporting objective "
      "ID(s), an **exact verbatim substring** of that objective "
      "(`evidence_quote`, validated programmatically), the principal "
      "occupational action, the supported competency, the missing competency "
      "(if any), and an explanation. Evidence may never come from the "
      "occupation description, title, task text, DWA/IWA/GWA text, or a "
      "presumed license — Condition B's description can only *prevent* a "
      "topical match, never supply credit. Knowledge-oriented objectives are "
      "not downgraded for words like \"understand\"; what the task requires "
      "decides the label.")
    A("")
    A("## 5. Metrics (computed deterministically in Python)")
    A("")
    A("```")
    A("TaskCoverage (primary) = Σ(importance × credit) / Σ(importance)")
    A("UnweightedTaskCoverage = Σ(credit) / n_eligible_Core_Tasks")
    A("ProgramObjectiveAlignment = Σ(best task credit per objective) / 4")
    A("Work Context Fit ∈ {compatible, partially_compatible, incompatible,")
    A("                     insufficient_evidence}   -- no percentage")
    A("Overall Occupational Alignment: holistic 0–10 (A, B and C each)")
    A("```")
    A("")
    A("Denominator = eligible Core Tasks only. GWAs, IWAs, DWAs and Work "
      "Context are never denominator entries. Condition C cannot change "
      "Condition B's judgments or coverage values (enforced by validation).")
    A("")
    A("## 6. Reliability")
    A("")
    A("Independent per-SOC sessions only (no grouped prompt; Round 1 showed "
      "order sensitivity). After the primary run, Conditions A and B were "
      "repeated for a fixed sample with **byte-identical inputs** at "
      "temperature 0.3 using a local cache salt, so responses are independent "
      "draws rather than cache replays; label and score agreement are "
      "reported in `reliability_results.csv`.")
    A("")
    A("## 7. Controls")
    A("")
    A("- Credentials read from `.Renviron`, used only as an Authorization "
      "header; presence in payloads is asserted false by test.")
    A(f"- Budget cap ${cfg['budget']['max_run_cost_usd']:.2f} cumulative, "
      f"checked before every call; Round 4 spent ${usage.get('cost_usd',0):.5f} "
      f"({usage.get('calls',0)} calls).")
    A("- Responses cached by payload hash; retries only the affected "
      "evaluation; validation rejects missing/duplicate/fabricated task IDs, "
      "non-verbatim quotes, unknown objective IDs, and Condition C items.")
    A("- Round 1 and Round 2 outputs are untouched (their suites still pass).")
    A("")
    path = os.path.join(REPORTS, "round_004_methodology.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())