#!/usr/bin/env python
"""Round 5, step 4: integrated reports (HTML with three panels + Markdown).

    uv run --with numpy --with requests python scripts/33_skill_knowledge_report.py

Reports:
    reports/round_005_integrated_alignment.html   Tasks / Skills / Knowledge panels
    reports/round_005_integrated_alignment.md
    reports/round_005_methodology.md

The three components are always shown side by side and NEVER combined into a
single number; Work Context stays descriptive; knowledge support is labelled
as knowledge support, never as task performance.
"""

from __future__ import annotations

import csv as csv_module
import html
import json
import os
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_004")
OUT5 = os.path.join(OUT1, "run_005")
REPORTS = os.path.join(ROOT, "reports")


def rd(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv_module.DictReader(fh))


def pc(v, nd=1):
    if v in ("", None, "None"):
        return "n/a"
    return f"{100 * float(v):.{nd}f}%"


def esc(s):
    return html.escape(str(s or ""))


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_005.json"), encoding="utf-8") as fh:
        r5 = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"),
              encoding="utf-8") as fh:
        profile = json.load(fh)

    matrix = rd(os.path.join(OUT5, "round_005_soc_alignment.csv"))
    comp_rows = rd(os.path.join(OUT5, "skill_knowledge_alignment.csv"))
    judg = rd(os.path.join(OUT5, "skill_knowledge_judgments.csv"))
    obj = rd(os.path.join(OUT5,
                          "program_objective_alignment_skill_knowledge.csv"))
    prof = rd(os.path.join(OUT5, "skill_knowledge_profiles.csv"))
    ctx = rd(os.path.join(OUT5, "skill_work_activities_context.csv"))
    worklist = rd(os.path.join(OUT5, "manual_review_worklist.csv"))
    rel = (rd(os.path.join(OUT5, "reliability_results.csv"))
           if os.path.exists(os.path.join(OUT5, "reliability_results.csv"))
           else [])
    usage = (json.load(open(os.path.join(OUT5, "api_usage_summary.json"),
                            encoding="utf-8"))
             if os.path.exists(os.path.join(OUT5, "api_usage_summary.json"))
             else {})
    JB4 = rd(os.path.join(OUT, "condition_b_task_judgments.csv"))
    align4 = rd(os.path.join(OUT, "round_004_soc_alignment.csv"))

    comp_by = {(r["onetsoc_code"], r["component"]): r for r in comp_rows}
    align4_by = {r["onetsoc_code"]: r for r in align4}
    order = [r["onetsoc_code"] for r in
             sorted(matrix, key=lambda x: int(x["retrieval_rank"]))]
    title_by = {r["onetsoc_code"]: r["occupation_title"] for r in matrix}

    task_counts = defaultdict(lambda: defaultdict(int))
    for r in JB4:
        if r["draw"] == "1":
            task_counts[r["onetsoc_code"]][r["label"]] += 1
    n_task_pos = sum(1 for r in JB4
                     if r["draw"] == "1"
                     and r["label"] in ("direct", "partial"))

    comp_by_soc = defaultdict(dict)
    for r in comp_rows:
        comp_by_soc[r["onetsoc_code"]][r["component"]] = r
    judg_by = defaultdict(list)
    for r in judg:
        if r["draw"] == "1":
            judg_by[(r["onetsoc_code"], r["component"])].append(r)

    pos_skill = [r for r in judg if r["draw"] == "1"
                 and r["component"] == "skill"
                 and r["label"] in ("direct", "partial")]
    pos_know = [r for r in judg if r["draw"] == "1"
                and r["component"] == "knowledge"
                and r["label"] in ("direct", "partial")]
    n_tp_know = sum(1 for r in pos_know
                    if str(r["establishes_task_performance"]).lower() == "true")

    os.makedirs(REPORTS, exist_ok=True)
    _write_html(profile, r5, cfg, matrix, comp_rows, comp_by_soc, judg_by,
                obj, prof, ctx, worklist, rel, usage, order, title_by,
                align4_by, task_counts, n_task_pos, pos_skill, pos_know,
                n_tp_know)
    _write_md(profile, r5, cfg, matrix, comp_rows, judg, obj, ctx, worklist,
              rel, usage, order, title_by, align4_by, task_counts,
              n_task_pos, pos_skill, pos_know, n_tp_know)
    _write_methodology(profile, r5, cfg, usage, prof)
    print("wrote reports/round_005_integrated_alignment.{html,md}")
    print("wrote reports/round_005_methodology.md")
    return 0


# ==========================================================================
HEAD = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Round 5 - Tasks + Skills + Knowledge (measured separately)</title>
<style>
:root{--line:#d9d9d9;--muted:#666;--card:#f7f7f8;--accent:#1a5fb4;
      --direct:#1a7f37;--partial:#b8860b;--none:#777;--uncertain:#a33;
      --task:#1a5fb4;--skill:#7048a8;--knowledge:#b8500b}
*{box-sizing:border-box}
body{font:14px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;
     margin:0;padding:22px;color:#111}
h1{font-size:21px;margin:0 0 4px} h2{font-size:18px;margin:24px 0 8px}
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
.b-uncertain{color:var(--uncertain);border-color:var(--uncertain);
             background:#fdeeee}
.id{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;
    white-space:nowrap}
.quote{font-style:italic;color:#123}
.muted{color:var(--muted);font-size:12px}
.note{background:var(--card);border-left:3px solid var(--accent);padding:8px 12px;
      margin:8px 0;font-size:13px}
.warn{border-left-color:var(--uncertain)}
.know{border-left-color:var(--knowledge)}
.filters{background:#fff;border-bottom:2px solid var(--line);
         padding:8px 0 10px}
.filters label{margin-right:11px;font-size:12.5px}
.filters select,.filters input{font-size:12.5px;padding:2px 4px}
.count{color:var(--muted);font-size:12px}
.tabs{display:flex;gap:6px;margin:14px 0 4px;flex-wrap:wrap}
.tabs button{font:inherit;font-size:13px;padding:6px 14px;border:1px solid var(--line);
  background:var(--card);border-radius:6px 6px 0 0;cursor:pointer}
.tabs button.on{background:#fff;border-bottom-color:#fff;font-weight:600;
  box-shadow:0 2px 0 var(--accent)}
.panel{display:none;background:#fff;border:1px solid var(--line);padding:4px 14px 14px}
.panel.on{display:block}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:11px;
  border:1px solid}
.p-task{color:var(--task);border-color:var(--task);background:#eef3fb}
.p-skill{color:var(--skill);border-color:var(--skill);background:#f4eefb}
.p-knowledge{color:var(--knowledge);border-color:var(--knowledge);
             background:#fdf2e9}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
    gap:2px 14px;font-size:13px;margin:6px 0 10px}
.kv div b{display:block;color:var(--muted);font-weight:600;font-size:11.5px;
          text-transform:uppercase}
@media print{.tabs button{display:none}.panel{display:block}}
</style></head><body>"""

TABS_JS = r"""<script>
document.querySelectorAll(".tabs button").forEach(b=>{
  b.addEventListener("click",()=>{
    document.querySelectorAll(".tabs button").forEach(x=>x.classList.remove("on"));
    document.querySelectorAll(".panel").forEach(x=>x.classList.remove("on"));
    b.classList.add("on");
    document.getElementById(b.dataset.target).classList.add("on");
  });
});
function v(id){const e=document.getElementById(id);return e?e.value:"";}
function applyFilters(){
  const soc=v("f-soc"), lab=v("f-label"), comp=v("f-comp"),
        pos=document.getElementById("f-pos").checked,
        q=v("f-q").trim().toLowerCase();
  let shown=0,total=0;
  document.querySelectorAll("tr.el").forEach(el=>{
    total++; let ok=true;
    if(soc && el.dataset.soc!==soc) ok=false;
    if(ok && lab && el.dataset.label!==lab) ok=false;
    if(ok && comp && el.dataset.comp!==comp) ok=false;
    if(ok && pos && el.dataset.pos!=="Y") ok=false;
    if(ok && q && !(el.dataset.txt||"").includes(q)) ok=false;
    el.style.display=ok?"":"none"; if(ok) shown++;
  });
  document.getElementById("f-count").textContent=shown+" / "+total+" element rows";
}
document.querySelectorAll(".filters select,.filters input")
  .forEach(el=>el.addEventListener("input",applyFilters));
document.getElementById("f-pos").addEventListener("change",applyFilters);
document.querySelectorAll("th.sortable").forEach(th=>{
  th.addEventListener("click",()=>{
    const k=parseInt(th.dataset.k,10), tb=th.closest("table").tBodies[0];
    const rows=[...tb.rows], asc=th.dataset.dir!=="asc";
    rows.sort((a,b)=>{
      const x=(a.cells[k].textContent||"").trim(), y=(b.cells[k].textContent||"").trim();
      const nx=parseFloat(x.replace(/[^0-9.\-]/g,"")), ny=parseFloat(y.replace(/[^0-9.\-]/g,""));
      let r; if(!isNaN(nx)&&!isNaN(ny)) r=nx-ny; else r=x.localeCompare(y);
      return asc?r:-r;
    });
    [...th.parentNode.children].forEach(h=>delete h.dataset.dir);
    th.dataset.dir=asc?"asc":"desc";
    rows.forEach(r=>tb.appendChild(r));
  });
});
applyFilters();
</script>"""


def _write_html(profile, r5, cfg, matrix, comp_rows, comp_by_soc, judg_by,
                obj, prof, ctx, worklist, rel, usage, order, title_by,
                align4_by, task_counts, n_task_pos, pos_skill, pos_know,
                n_tp_know):
    L = []
    A = L.append
    A(HEAD)
    A("<h1>Round 5 — Tasks + Skills + Knowledge (measured separately)</h1>")
    A(f'<div class="sub">Program <b>{esc(profile["program_title"])}</b> '
      f'({esc(profile["major_code"])}) · run <code>{r5["run_id"]}</code> · '
      f'prompt <code>{r5["prompt_version"]}</code> · judge '
      f'<code>{esc(cfg["models"]["judge"])}</code> · O*NET 31.0 · '
      f'{time.strftime("%Y-%m-%d %H:%M %z")} · '
      f'<b>no composite score</b> — Task, Skill and Knowledge are reported '
      f'side by side, never merged</div>')

    A('<div class="note warn"><b>Read this first.</b> These are three '
      'different denominators over different O*NET content: eligible Core '
      'Tasks (Round 4 Condition B, unchanged), important Skill elements '
      '(2.A./2.B.) and important Knowledge elements (2.C.). A knowledge match '
      'documents support for the occupation\'s <i>knowledge base</i> — it is '
      '<b>never</b> evidence that a graduate can perform an occupational '
      'task. Skill ratings are occupation-level and are not task-level '
      'requirements. Percentages describe documented objective support, not '
      'measured competency.</div>')

    # ------------------------------------------------ comparison matrix
    A("<h2>Comparison matrix (three separate measures)</h2>")
    A('<table id="cmp"><thead><tr>'
      '<th class="sortable" data-k="0">SOC</th>'
      '<th class="sortable" data-k="1">Occupation</th>'
      '<th class="sortable num" data-k="2">Tasks</th>'
      '<th class="sortable num" data-k="3">Σ IM tasks</th>'
      '<th class="sortable num" data-k="4">Task coverage (w, R4 B)</th>'
      '<th class="sortable num" data-k="5">Skill elems</th>'
      '<th class="sortable num" data-k="6">Skill alignment (w)</th>'
      '<th class="sortable num" data-k="7">Skill unweighted</th>'
      '<th class="sortable num" data-k="8">Know elems</th>'
      '<th class="sortable num" data-k="9">Knowledge alignment (w)</th>'
      '<th class="sortable num" data-k="10">Know unweighted</th>'
      '<th class="sortable num" data-k="11">score task</th>'
      '<th class="sortable num" data-k="12">score skill</th>'
      '<th class="sortable num" data-k="13">score knowledge</th>'
      '<th class="sortable num" data-k="14">POA task</th>'
      '<th class="sortable num" data-k="15">POA skill</th>'
      '<th class="sortable num" data-k="16">POA knowledge</th>'
      '<th>composite</th>'
      '</tr></thead><tbody>')
    for r in matrix:
        A(f'<tr data-soc="{r["onetsoc_code"]}">'
          f'<td class=id>{r["onetsoc_code"]}</td>'
          f'<td>{esc(r["occupation_title"])}'
          f'<div class="muted">retrieval rank {r["retrieval_rank"]}</div></td>'
          f'<td class=num>{r["n_eligible_core_tasks"]}</td>'
          f'<td class=num>{r["sum_task_importance"] if "sum_task_importance" in r else ""}</td>'
          f'<td class=num><b>{pc(r["task_coverage_weighted_condition_b"])}</b>'
          f'<div class="muted">unweighted '
          f'{pc(r["task_coverage_unweighted_condition_b"])}</div></td>'
          f'<td class=num>{r["n_skill_elements_important"]}</td>'
          f'<td class=num><b>{pc(r["skill_alignment_weighted"])}</b></td>'
          f'<td class=num>{pc(r["skill_alignment_unweighted"])}</td>'
          f'<td class=num>{r["n_knowledge_elements_important"]}</td>'
          f'<td class=num><b>{pc(r["knowledge_alignment_weighted"])}</b>'
          + ("" if r["knowledge_denominator_status"] == "scorable"
             else '<div class="muted">not_evaluable</div>') + '</td>'
          f'<td class=num>{pc(r["knowledge_alignment_unweighted"])}</td>'
          f'<td class=num>{r["llm_score_task_condition_b"]}</td>'
          f'<td class=num>{r["llm_score_skill"]}</td>'
          f'<td class=num>{r["llm_score_knowledge"]}</td>'
          f'<td class=num>{pc(r["task_program_objective_alignment"])}</td>'
          f'<td class=num>{pc(r["skill_program_objective_alignment"])}</td>'
          f'<td class=num>{pc(r["knowledge_program_objective_alignment"])}</td>'
          f'<td class=muted>not_computed</td></tr>')
    A("</tbody></table>")
    A('<div class="note">Every column is its own metric with its own '
      'denominator. <code>composite = not_computed</code> is deliberate '
      '(config_run_005.json): combining task performance, skill support and '
      'knowledge support into one number is exactly the conflation this round '
      'exists to avoid. POA = program objective alignment (Σ best element '
      'credit per objective ÷ 4). The 0–10 scores are holistic component '
      'judgments over <i>every rated element shown to the judge</i>, so a '
      'score can exist where the important-element percentage is '
      '<code>not_evaluable</code> (45-2092.00 knowledge: IM ≥ 3.0 set is '
      'empty, but the judge still saw and rated all 33 rated elements).</div>')

    # ------------------------------------------------ tabs
    A('<div class="tabs">'
      '<button class="on" data-target="p-task">Tasks '
      '<span class="pill p-task">Round 4 B, unchanged</span></button>'
      '<button data-target="p-skill">Skills '
      '<span class="pill p-skill">new</span></button>'
      '<button data-target="p-knowledge">Knowledge '
      '<span class="pill p-knowledge">new</span></button>'
      '<button data-target="p-rel">Official relationships</button>'
      '<button data-target="p-review">Reliability &amp; review</button>'
      '</div>')

    # ------------------------------------------------ panel: tasks
    A('<div class="panel on" id="p-task">')
    A("<h3>Task component — Round 4 Condition B, read unchanged</h3>")
    A(f'<p>{sum(sum(v.values()) for v in task_counts.values())} task '
      f'judgments, of which <b>{n_task_pos}</b> positive '
      f'(1 direct / 43 partial in Round 4). No task judgment was re-run, '
      f're-weighted or altered in Round 5; the values below are copied from '
      f'<code>outputs/run_004/round_004_soc_alignment.csv</code>.</p>')
    A('<table><thead><tr><th>SOC</th><th>Occupation</th>'
      '<th class="num">Eligible tasks</th><th class="num">Σ importance</th>'
      '<th class="num">Weighted coverage</th><th class="num">Unweighted</th>'
      '<th class="num">direct</th><th class="num">partial</th>'
      '<th class="num">none</th><th class="num">uncertain</th>'
      '<th class="num">score B</th></tr></thead><tbody>')
    for soc in order:
        a = align4_by[soc]
        tc = task_counts[soc]
        A(f'<tr data-soc="{soc}"><td class=id>{soc}</td>'
          f'<td>{esc(title_by[soc])}</td>'
          f'<td class=num>{a["n_eligible_core_tasks"]}</td>'
          f'<td class=num>{a["sum_task_importance"]}</td>'
          f'<td class=num><b>{pc(a["task_coverage_weighted_condition_b"])}</b></td>'
          f'<td class=num>{pc(a["task_coverage_unweighted_condition_b"])}</td>'
          f'<td class=num>{tc.get("direct",0)}</td>'
          f'<td class=num>{tc.get("partial",0)}</td>'
          f'<td class=num>{tc.get("none",0)}</td>'
          f'<td class=num>{tc.get("uncertain",0)}</td>'
          f'<td class=num>{a["llm_score_condition_b"]}</td></tr>')
    A("</tbody></table>")
    A('<div class="note">Objective ↔ task evidence lives in the Round 4 '
      'report (<code>reports/round_004_task_centered_alignment.html</code>, '
      '174 task cards) and is reproduced byte-for-byte there.</div></div>')

    # ------------------------------------------------ panel: skills
    A('<div class="panel" id="p-skill">')
    A("<h3>Skill component — essential (2.A.*) + transferable (2.B.*) "
      "elements, judged independently</h3>")
    A(_component_table(order, comp_by_soc, "skill", obj))
    A('<div class="filters"><label>SOC <select id="f-soc">'
      '<option value="">all</option>')
    for soc in order:
        A(f'<option value="{soc}">{soc} {esc(title_by[soc][:30])}</option>')
    A('</select></label>'
      "<label>component <select id='f-comp'>"
      "<option value=''>all</option>"
      "<option value='skill'>skill</option>"
      "<option value='knowledge'>knowledge</option></select></label>"
      "<label>label <select id='f-label'><option value=''>any</option>"
      "<option>direct</option><option>partial</option>"
      "<option>none</option><option>uncertain</option></select></label>"
      "<label><input type='checkbox' id='f-pos'> only matched "
      "(direct/partial)</label>"
      "<label>search <input id='f-q' type='search' "
      "style='width:170px'></label>"
      '<span class="count" id="f-count"></span></div>')
    A(_element_table(judg_by, order, title_by, component="skill"))
    A("</div>")

    # ------------------------------------------------ panel: knowledge
    A('<div class="panel" id="p-knowledge">')
    A("<h3>Knowledge component — 2.C.* elements, judged in a separate "
      "session</h3>")
    A('<div class="note know"><b>Foundational knowledge ≠ occupational task '
      'competency.</b> Across all ten occupations, '
      f'<b>{n_tp_know}</b> of {len(pos_know)} positive knowledge matches were '
      'flagged by the judge as establishing actual task performance '
      '(<code>establishes_task_performance = true</code>). Everything else '
      'means "the objectives support what the occupation needs to <i>know</i>'
      '" — never that a graduate can <i>do</i> the occupation\'s tasks. O*NET '
      '31.0 provides no official knowledge-to-work-activity relationship, so '
      'no path notes exist for this component.</div>')
    A(_component_table(order, comp_by_soc, "knowledge", obj))
    A(_element_table(judg_by, order, title_by, component="knowledge"))
    A("</div>")

    # ------------------------------------------------ panel: relationships
    A('<div class="panel" id="p-rel">')
    A("<h3>Official O*NET Skills → Work Activities relationships "
      "(interpretive context only)</h3>")
    prof_by = {(r["onetsoc_code"], r["component"]): r for r in prof}
    n_link = sum(1 for r in ctx)
    A(f'<p>Round 5 loads <code>40_essential_skills_to_work_activities</code> '
      f'and <code>42_transferable_skills_to_work_activities</code>: '
      f'<b>{n_link}</b> element × work-activity rows across the ten SOCs. '
      f'These tables map a skill element to a <b>GWA</b> (e.g. '
      f'<code>4.A.1.a.1</code>) — <u>not</u> to tasks. Task reachability is '
      f'obtained only by continuing through the official '
      f'GWA → IWA → DWA → task tables, and even then a path is structural '
      f'context, never a claim that the program covers that task.</p>')
    A('<table><thead><tr><th>SOC</th><th>component</th>'
      '<th class="num">elements</th><th class="num">with official links</th>'
      '<th class="num">without</th><th>note</th></tr></thead><tbody>')
    for soc in order:
        for comp in ("skill", "knowledge"):
            p = prof_by.get((soc, comp))
            if not p:
                continue
            A(f'<tr data-soc="{soc}"><td class=id>{soc}</td>'
              f'<td><span class="pill p-{comp}">{comp}</span></td>'
              f'<td class=num>{p["n_elements_all_rated"]}</td>'
              f'<td class=num>{p["n_with_official_relationship"]}</td>'
              f'<td class=num>{p["n_without_official_relationship"]}</td>'
              f'<td class=muted>{esc(p["official_relationship_note"])}</td>'
              f'</tr>')
    A("</tbody></table>")
    A('<div class="note warn">Skills with <b>no</b> official relationship in '
      'O*NET 31.0 are still rated and still judged — the relationship table '
      'governs only the interpretive path notes, never eligibility and never '
      'credit. Knowledge elements have no such table at all.</div></div>')

    # ------------------------------------------------ panel: reliability/review
    A('<div class="panel" id="p-review">')
    A("<h3>Judgment reliability (independent re-draws, identical inputs)</h3>")
    if rel:
        A('<table><thead><tr><th>component</th><th>SOCs</th>'
          '<th class="num">items</th><th class="num">label agreement</th>'
          '<th class="num">positive/negative agreement</th>'
          '<th>score draw 1</th><th>score draw 2</th>'
          '<th class="num">exact</th><th class="num">±1</th>'
          '</tr></thead><tbody>')
        for r in rel:
            A(f'<tr><td><span class="pill p-{r["component"]}">'
              f'{r["component"]}</span></td>'
              f'<td class=id>{r["socs"]}</td>'
              f'<td class=num>{r["items_compared"]}</td>'
              f'<td class=num>{100*float(r["label_agreement"]):.1f}%</td>'
              f'<td class=num>'
              f'{100*float(r["positive_label_agreement"]):.1f}%</td>'
              f'<td>{esc(r["scores_draw1"])}</td>'
              f'<td>{esc(r["scores_draw2"])}</td>'
              f'<td class=num>{r["score_exact_matches"]}</td>'
              f'<td class=num>{r["score_within_1"]}</td></tr>')
        A("</tbody></table>")
    else:
        A('<p class="muted">No reliability re-draws recorded yet '
          '(<code>--reliability</code> not run).</p>')

    A("<h3>Manual review worklist</h3>")
    A(f'<p>{len(worklist)} rows in '
      f'<code>outputs/run_005/manual_review_worklist.csv</code>, blank '
      f'<code>human_*</code> fields, spanning all ten occupations. Priority '
      f'reasons: {esc(", ".join(sorted({r["priority_reason"] for r in worklist})))}.'
      f'</p>')
    A('<table><thead><tr><th>id</th><th>reason</th><th>SOC</th>'
      '<th>component</th><th>element</th><th class="num">IM</th>'
      '<th>label</th><th>evidence</th></tr></thead><tbody>')
    for r in worklist[:40]:
        A(f'<tr><td class=id>{r["review_id"]}</td>'
          f'<td>{esc(r["priority_reason"])}</td>'
          f'<td class=id>{r["onetsoc_code"]}</td>'
          f'<td>{r["component"]}</td>'
          f'<td>{esc(r["element_name"])} <span class="muted">'
          f'{r["element_id"]}</span></td>'
          f'<td class=num>{r["importance_im"]}</td>'
          f'<td><span class="badge b-{r["label"]}">{r["label"]}</span></td>'
          f'<td class="muted quote">{esc((r["evidence_quote"] or "")[:90])}'
          f'</td></tr>')
    A("</tbody></table>")
    if len(worklist) > 40:
        A(f'<p class="muted">showing the first 40 of {len(worklist)} rows; '
          f'the CSV holds all of them.</p>')

    if usage:
        A("<h3>API usage (this round)</h3>")
        A(f'<div class="kv"><div><b>calls</b>{usage.get("calls", 0)}</div>'
          f'<div><b>prompt tokens</b>{usage.get("prompt_tokens", 0):,}</div>'
          f'<div><b>completion tokens</b>{usage.get("completion_tokens", 0):,}</div>'
          f'<div><b>reasoning tokens</b>{usage.get("reasoning_tokens", 0):,}</div>'
          f'<div><b>round cost</b>${usage.get("cost_usd", 0):.5f}</div>'
          f'<div><b>cumulative</b>${usage.get("cumulative_all_runs_usd", 0):.5f} '
          f'of ${usage.get("budget_cap_total_usd", 2.0):.2f}</div></div>')
    A("</div>")

    A(TABS_JS)
    A("</body></html>")
    with open(os.path.join(REPORTS, "round_005_integrated_alignment.html"),
              "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _poa_index(obj, comp):
    """{soc: '12.5%'} program objective alignment for one component."""
    out = {}
    for soc in {r["onetsoc_code"] for r in obj}:
        sel = [r for r in obj if r["onetsoc_code"] == soc
               and r["component"] == comp]
        if sel:
            out[soc] = pc(sum(float(r["best_element_credit"]) for r in sel)
                          / 4)
    return out


def _component_table(order, comp_by_soc, comp, obj):
    poa = _poa_index(obj, comp)
    L = ['<table><thead><tr><th>SOC</th><th>Occupation</th>'
         '<th class="num">important elements</th>'
         '<th class="num">Σ importance</th>'
         '<th class="num">weighted alignment</th>'
         '<th class="num">unweighted</th>'
         '<th class="num">all-rated weighted (sens.)</th>'
         '<th class="num">direct</th><th class="num">partial</th>'
         '<th class="num">none</th><th class="num">uncertain</th>'
         '<th class="num">POA</th><th class="num">score</th>'
         '</tr></thead><tbody>']
    for soc in order:
        r = comp_by_soc[soc].get(comp, {})
        L.append(
            f'<tr data-soc="{soc}"><td class=id>{soc}</td>'
            f'<td>{esc(r.get("occupation_title", ""))}</td>'
            f'<td class=num>{r.get("n_elements_important", "")}</td>'
            f'<td class=num>{r.get("sum_importance_important", "")}</td>'
            f'<td class=num><b>{pc(r.get("weighted_alignment_important"))}'
            f'</b>'
            + ("" if r.get("denominator_status") == "scorable"
               else '<div class="muted">not_evaluable</div>') + '</td>'
            f'<td class=num>{pc(r.get("unweighted_alignment_important"))}</td>'
            f'<td class=num>{pc(r.get("weighted_alignment_all_rated"))}</td>'
            f'<td class=num>{r.get("n_direct", "")}</td>'
            f'<td class=num>{r.get("n_partial", "")}</td>'
            f'<td class=num>{r.get("n_none", "")}</td>'
            f'<td class=num>{r.get("n_uncertain", "")}</td>'
            f'<td class=num>{poa.get(soc, "n/a")}</td>'
            f'<td class=num>{r.get("llm_score_component", "")}</td></tr>')
    L.append("</tbody></table>")
    return "\n".join(L)


def _element_table(judg_by, order, title_by, component=None):
    comps = (component,) if component else ("skill", "knowledge")
    L = ['<table><thead><tr><th class="sortable" data-k="0">SOC</th>'
         '<th class="sortable" data-k="1">component</th>'
         '<th class="sortable" data-k="2">element</th>'
         '<th class="sortable num" data-k="3">IM</th>'
         '<th class="sortable num" data-k="4">LV</th>'
         '<th>denominator</th>'
         '<th class="sortable" data-k="6">label</th>'
         '<th>objective evidence</th><th>explanation</th>'
         '</tr></thead><tbody>']
    for soc in order:
        for comp in comps:
            for r in sorted(judg_by[(soc, comp)],
                            key=lambda x: -float(x["importance_im"])):
                pos = r["label"] in ("direct", "partial")
                txt = (r["element_name"] + " " + r["element_description"]
                       + " " + (r["evidence_quote"] or "")).lower()
                L.append(
                    f'<tr class="el" data-soc="{soc}" data-comp="{comp}" '
                    f'data-label="{r["label"]}" '
                    f'data-pos="{"Y" if pos else "N"}" '
                    f'data-txt="{esc(txt)}">'
                    f'<td class=id>{soc}</td>'
                    f'<td><span class="pill p-{comp}">{comp}</span></td>'
                    f'<td><b>{esc(r["element_name"])}</b> '
                    f'<span class="id">{r["element_id"]}</span>'
                    f'<div class="muted">{esc((r["element_description"] or "")[:150])}</div></td>'
                    f'<td class=num>{r["importance_im"]}</td>'
                    f'<td class=num>{r["level_lv"]}</td>'
                    f'<td>{"important" if r["in_denominator_important"]=="Y" else "sensitivity only"}</td>'
                    f'<td><span class="badge b-{r["label"]}">{r["label"]}</span>'
                    + (f'<div class="muted">task performance: '
                       f'{r["establishes_task_performance"]}</div>'
                       if comp == "knowledge" else "") + '</td>'
                    f'<td>'
                    + (f'<span class="id">{esc(r["supporting_objective_ids"])}</span>'
                       f'<div class="muted quote">'
                       f'{esc(r["evidence_quote"])}</div>'
                       f'<div class="muted">{esc(r["supported_competency"])}</div>'
                       if pos else '<span class="muted">—</span>') + '</td>'
                    f'<td class=muted>{esc((r["explanation"] or "")[:260])}</td>'
                    f'</tr>')
    L.append("</tbody></table>")
    return "\n".join(L)


# ==========================================================================
def _write_md(profile, r5, cfg, matrix, comp_rows, judg, obj, ctx, worklist,
              rel, usage, order, title_by, align4_by, task_counts, n_task_pos,
              pos_skill, pos_know, n_tp_know):
    L = []
    A = L.append
    A("# Round 5 — Tasks + Skills + Knowledge (measured separately)\n")
    A(f"Program **{profile['program_title']}** ({profile['major_code']}) · "
      f"run `{r5['run_id']}` · prompt `{r5['prompt_version']}` · judge "
      f"`{cfg['models']['judge']}` · O*NET 31.0 · "
      f"{time.strftime('%Y-%m-%d %H:%M %z')}\n")
    A("> **No composite score.** Task, Skill and Knowledge use different "
      "denominators over different O*NET content and are reported side by "
      "side. A knowledge match is *documented knowledge support*, never "
      "evidence that a graduate can perform an occupational task.\n")

    A("## 1. Comparison matrix\n")
    A("| SOC | Occupation | Tasks | Task coverage (w) | Skill elems | "
      "Skill alignment (w) | Know elems | Knowledge alignment (w) | "
      "score T/S/K | POA T/S/K | composite |")
    A("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in matrix:
        A(f"| {r['onetsoc_code']} | {r['occupation_title']} | "
          f"{r['n_eligible_core_tasks']} | "
          f"**{pc(r['task_coverage_weighted_condition_b'])}** | "
          f"{r['n_skill_elements_important']} | "
          f"**{pc(r['skill_alignment_weighted'])}** | "
          f"{r['n_knowledge_elements_important']} | "
          f"**{pc(r['knowledge_alignment_weighted'])}** | "
          f"{r['llm_score_task_condition_b']} / {r['llm_score_skill']} / "
          f"{r['llm_score_knowledge']} | "
          f"{pc(r['task_program_objective_alignment'])} / "
          f"{pc(r['skill_program_objective_alignment'])} / "
          f"{pc(r['knowledge_program_objective_alignment'])} | "
          f"{r['composite_task_skill_knowledge']} |")
    A("")
    A("Ranking each component separately (never jointly): "
      + "; ".join(
          f"`{r['onetsoc_code']}` task #{r['rank_task_round4']}, "
          f"skill #{r['rank_skill_alignment']}, "
          f"knowledge "
          + (f"#{r['rank_knowledge_alignment']}" if r["rank_knowledge_alignment"]
             else "n/a (not_evaluable)")
          for r in sorted(matrix, key=lambda x: int(x["retrieval_rank"])))
      + "\n")
    A("Program Objective Alignment (POA) counts each objective's best match "
      "across **every judged (rated) element**, so it can be non-zero even "
      "where the important-element percentage is `not_evaluable`; the "
      "percentage columns use only the IM ≥ 3.0 denominator.\n")

    A("## 2. Task component (Round 4 Condition B, unchanged)\n")
    A(f"174 eligible Core Tasks, {n_task_pos} positive judgments "
      "(1 direct, 43 partial). No task judgment, weight or denominator was "
      "modified in Round 5; the values are copied from "
      "`outputs/run_004/round_004_soc_alignment.csv`.\n")
    A("| SOC | Occupation | Σ IM | weighted | unweighted | direct/partial/none/uncertain | score |")
    A("|---|---|---:|---:|---:|---|---:|")
    for soc in order:
        a = align4_by[soc]
        tc = task_counts[soc]
        A(f"| {soc} | {a['occupation_title']} | {a['sum_task_importance']} | "
          f"{pc(a['task_coverage_weighted_condition_b'])} | "
          f"{pc(a['task_coverage_unweighted_condition_b'])} | "
          f"{tc.get('direct',0)}/{tc.get('partial',0)}/{tc.get('none',0)}/"
          f"{tc.get('uncertain',0)} | {a['llm_score_condition_b']} |")
    A("")

    for comp, rows, label in (
            ("skill", pos_skill,
             "Skill component (essential 2.A.* + transferable 2.B.*)"),
            ("knowledge", pos_know, "Knowledge component (2.C.*)")):
        A(f"## {3 if comp == 'skill' else 4}. {label}\n")
        comp_rows_c = [r for r in comp_rows if r["component"] == comp]
        A("| SOC | important elements | Σ IM | weighted | unweighted | "
          "all-rated weighted | direct/partial/none/uncertain | POA | score |")
        A("|---|---:|---:|---:|---:|---:|---|---:|---:|")
        for r in sorted(comp_rows_c, key=lambda x: int(x["retrieval_rank"])):
            A(f"| {r['onetsoc_code']} | {r['n_elements_important']} | "
              f"{r['sum_importance_important']} | "
              f"**{pc(r['weighted_alignment_important'])}"
              f"**{' ' if r['denominator_status']=='scorable' else ' (not_evaluable)'} | "
              f"{pc(r['unweighted_alignment_important'])} | "
              f"{pc(r['weighted_alignment_all_rated'])} | "
              f"{r['n_direct']}/{r['n_partial']}/{r['n_none']}/"
              f"{r['n_uncertain']} | "
              f"{_poa(obj, r['onetsoc_code'], comp)} | "
              f"{r['llm_score_component']} |")
        A("")
        if comp == "knowledge":
            A(f"> Foundational knowledge, not task performance: only "
              f"**{n_tp_know} of {len(rows)}** positive knowledge matches "
              f"were flagged `establishes_task_performance = true`.\n")
        A(f"### Positive {comp} matches (element ↔ objective evidence)\n")
        A("| SOC | element | IM | label | objective | verbatim evidence | "
          "task performance? |")
        A("|---|---|---:|---|---|---|---|")
        for r in sorted(rows, key=lambda x: (x["onetsoc_code"],
                                             -float(x["importance_im"]))):
            A(f"| {r['onetsoc_code']} | {r['element_name']} "
              f"(`{r['element_id']}`) | {r['importance_im']} | {r['label']} | "
              f"{r['supporting_objective_ids']} | “{r['evidence_quote']}” | "
              f"{r['establishes_task_performance']} |")
        A("")

    A("## 5. Official Skills → Work Activities relationships (context only)\n")
    A(f"{len(ctx)} element × work-activity rows come from the official "
      "`essential_skills_to_work_activities` / "
      "`transferable_skills_to_work_activities` tables. They map a skill to a "
      "**GWA**, never to a task; task reachability is derived only through "
      "the official GWA → IWA → DWA → task chain and is recorded as "
      "structural context, never as credit. O*NET 31.0 has **no** "
      "knowledge-to-work-activity table, so knowledge receives no such path.\n")
    A("| SOC | component | elements | with official links | without |")
    A("|---|---|---:|---:|---:|")
    prof = rd(os.path.join(OUT5, "skill_knowledge_profiles.csv"))
    for soc in order:
        for comp in ("skill", "knowledge"):
            p = next((x for x in prof if x["onetsoc_code"] == soc
                      and x["component"] == comp), None)
            if p:
                A(f"| {soc} | {comp} | {p['n_elements_all_rated']} | "
                  f"{p['n_with_official_relationship']} | "
                  f"{p['n_without_official_relationship']} |")
    A("")

    A("## 6. Reliability and manual review\n")
    if rel:
        A("| component | SOCs | items | label agreement | positive/negative "
          "agreement | scores draw 1 | scores draw 2 |")
        A("|---|---|---:|---:|---:|---|---|")
        for r in rel:
            A(f"| {r['component']} | {r['socs']} | {r['items_compared']} | "
              f"{100*float(r['label_agreement']):.1f}% | "
              f"{100*float(r['positive_label_agreement']):.1f}% | "
              f"{r['scores_draw1']} | {r['scores_draw2']} |")
        A("")
    else:
        A("_No reliability re-draws recorded._\n")
    A(f"Manual-review worklist: `{len(worklist)}` rows in "
      f"`outputs/run_005/manual_review_worklist.csv` (blank `human_*` "
      f"fields; reasons: "
      f"{', '.join(sorted({r['priority_reason'] for r in worklist}))}).\n")

    if usage:
        A("## 7. API usage\n")
        A(f"{usage['calls']} calls · {usage['prompt_tokens']:,} prompt + "
          f"{usage['completion_tokens']:,} completion tokens "
          f"({usage['reasoning_tokens']:,} reasoning) · "
          f"${usage['cost_usd']:.5f} this round · "
          f"${usage['cumulative_all_runs_usd']:.5f} cumulative of the "
          f"${usage['budget_cap_total_usd']:.2f} cap.\n")

    A("## 8. Limitations\n")
    A("1. Skill and Knowledge judgments have not been independently "
      "validated — reliability re-draws measure consistency, not accuracy.\n"
      "2. The primary denominator (IM ≥ 3.0) is a prototype choice; the "
      "all-rated sensitivity columns are reported alongside. One SOC × "
      "component (45-2092.00 knowledge) has an empty important-element "
      "denominator and is **not_evaluable**, not 0%.\n"
      "3. Skill importance ratings are occupation-level and were not designed "
      "to certify task performance; official relationships are element-level.\n"
      "4. The candidate SOC set has not changed since Round 1; program ↔ COCI "
      "identity remains unverified; the TOP-to-SOC crosswalk comparison "
      "remains `crosswalk_pending`; four objectives ≠ whole curriculum.\n"
      "5. No composite Task/Skill/Knowledge number is produced — by design.\n")
    with open(os.path.join(REPORTS, "round_005_integrated_alignment.md"),
              "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _poa(obj, soc, comp):
    sel = [r for r in obj if r["onetsoc_code"] == soc
           and r["component"] == comp]
    if not sel:
        return "n/a"
    return pc(sum(float(r["best_element_credit"]) for r in sel) / 4)


def _write_methodology(profile, r5, cfg, usage, prof):
    L = []
    A = L.append
    A("# Round 5 methodology — Tasks + Skills + Knowledge\n")
    A(f"Run `{r5['run_id']}` · prompt `{r5['prompt_version']}` · judge "
      f"`{cfg['models']['judge']}` · temperature "
      f"{cfg['llm']['temperature']} · O*NET 31.0\n")
    A("## Components and denominators\n")
    A("| component | O*NET source | denominator | weight |")
    A("|---|---|---|---|")
    A("| Task | `task_statements` + `task_ratings` (Round 4 Condition B) | "
      "eligible Core Tasks (unchanged) | task importance (IM) |")
    A("| Skill | `essential_skills` (2.A.*) + `transferable_skills` "
      "(2.B.*) | unsuppressed elements with IM ≥ "
      f"{r5['eligibility']['im_min']} | element importance (IM, 1–5) |")
    A("| Knowledge | `knowledge` (2.C.*) | unsuppressed elements with "
      f"IM ≥ {r5['eligibility']['im_min']} | element importance (IM, 1–5) |")
    A("")
    A("Level (`LV`, 0–7) is displayed as descriptive context and is **never** "
      "used as a weight. Elements with `recommend_suppress='Y'` or "
      "`not_relevant='Y'` are excluded with the reason recorded; in this run "
      "exactly one element was excluded "
      "(`37-2021.00 / knowledge / 2.C.7.c`, suppressed). Every unsuppressed "
      "IM-rated element is judged, so the all-rated sensitivity denominator "
      "needs no extra API call.\n")
    A("## Prompts\n")
    A("Two independent, per-SOC prompts per occupation (no grouped prompt, no "
      "shared session): one for Skills, one for Knowledge. Both carry the "
      "program title, the four verbatim learning objectives, the official SOC "
      "title and full description (Round 4 Condition B parity), each "
      "element's original O*NET description, IM and LV with explicit scale "
      "notes. Skills prompts additionally carry official "
      "Skills→Work-Activities path notes labelled *context only*. Knowledge "
      "prompts state that O*NET 31.0 has no knowledge→work-activity "
      "relationship.\n")
    A("Labels and evidence rules are identical to Round 4 (`direct` 1.0, "
      "`partial` 0.5, `none`/`uncertain` 0.0) with one addition: every item "
      "returns `establishes_task_performance`, validated as a boolean and "
      "checked to be `false` unless the label is positive.\n")
    A("## Metrics\n")
    A("```text")
    A("SkillAlignment(p,s)     = Σ(importance × credit) / Σ(importance)")
    A("KnowledgeAlignment(p,s)  = Σ(importance × credit) / Σ(importance)")
    A("TaskCoverage(p,s)       = Round 4 Condition B, copied unchanged")
    A("POA(component)          = Σ(best element credit per objective) / 4 "
      "(over every judged rated element, not just the IM ≥ 3.0 set)")
    A("composite               = not_computed (forbidden this round)")
    A("```")
    A("Zero denominators → `not_evaluable` (empty cell), never 0%. Every "
      "positive label must quote a verbatim substring of a cited objective, "
      "programmatically validated before a judgment row is written.\n")
    A("The 0–10 component scores are separate holistic judgments made over "
      "every rated element sent to the judge; they are not derived from the "
      "percentage and can exist where the important-element denominator is "
      "empty (45-2092.00 knowledge → `not_evaluable` percentage, score 3).\n")
    A("## Official relationships\n")
    A("`40_essential_skills_to_work_activities` and "
      "`42_transferable_skills_to_work_activities` map skill elements to "
      "**GWAs**. Continuing GWA → IWA → DWA (`gwas_to_iwas_to_dwas`) and DWA "
      "→ task (`tasks_to_dwas`) yields a structural path count per element, "
      "recorded in `skill_work_activities_context.csv`. These paths are "
      "interpretive only: no skill is ever credited against a task, and "
      "knowledge has no official path at all.\n")
    A("## Budget and reproducibility\n")
    A(f"Every call is cached by payload hash (`cache/llm_responses_run_005/`) "
      f"and recorded in `cache/api_usage.jsonl` under run tag `run_005`, "
      f"checked against the "
      f"${cfg['budget']['max_run_cost_usd']:.2f} cumulative cap before "
      f"issuing. This round: {usage.get('calls', 0)} calls, "
      f"${usage.get('cost_usd', 0):.5f}; cumulative "
      f"${usage.get('cumulative_all_runs_usd', 0):.5f}.\n")
    with open(os.path.join(REPORTS, "round_005_methodology.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
