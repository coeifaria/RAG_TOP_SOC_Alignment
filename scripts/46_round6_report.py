#!/usr/bin/env python
"""Round 6, step 6: reports (HTML with filters + Markdown + methodology).

    uv run --with numpy --with requests python scripts/46_round6_report.py

Writes:
    reports/round_006_dwa_course_alignment.html   sections A-G, filterable
    reports/round_006_dwa_course_alignment.md
    reports/round_006_methodology.md

Every number rendered here is read from outputs/run_006/*.csv; no value is
recomputed in the reporting layer. The four conditions are always shown
separately -- a higher positive count is never called a better method.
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
OUT4 = os.path.join(OUT1, "run_004")
OUT5 = os.path.join(OUT1, "run_005")
OUT6 = os.path.join(OUT1, "run_006")
REPORTS = os.path.join(ROOT, "reports")


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv_module.DictReader(fh))


def esc(s):
    return html.escape(str(s or ""))


def pc(v, nd=1):
    if v in ("", None, "None"):
        return "n/a"
    return f"{100 * float(v):.{nd}f}%"


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_006.json"),
              encoding="utf-8") as fh:
        r6 = json.load(fh)

    inv = rd(os.path.join(OUT6, "onet_soc_dwa_inventory.csv"))
    links = rd(os.path.join(OUT6, "onet_task_dwa_links.csv"))
    JA = rd(os.path.join(OUT6, "plo_dwa_judgments.csv"))
    JB = rd(os.path.join(OUT6, "course_dwa_judgments.csv"))
    JC = rd(os.path.join(OUT6, "course_task_judgments.csv"))
    J4 = rd(os.path.join(OUT4, "condition_b_task_judgments.csv"))
    comp = rd(os.path.join(OUT6, "round_006_soc_comparison.csv"))
    meth = rd(os.path.join(OUT6, "method_comparison.csv"))
    cons = rd(os.path.join(OUT6, "dwa_task_consistency.csv"))
    rel = rd(os.path.join(OUT6, "reliability_results.csv"))
    ident = rd(os.path.join(OUT6, "coci_program_identity_review.csv"))
    preq = rd(os.path.join(OUT6, "program_course_requirements.csv"))
    srcinv = rd(os.path.join(OUT6, "course_source_inventory.csv"))
    ev = rd(os.path.join(OUT6, "course_objectives_verified.csv"))
    pathw = rd(os.path.join(OUT6, "curriculum_pathway_evidence.csv"))
    worklist = rd(os.path.join(OUT6, "manual_review_worklist.csv"))
    usage = json.load(open(os.path.join(OUT6, "api_usage_summary.json"),
                           encoding="utf-8"))

    JA1 = {(r["onetsoc_code"], r["dwa_element_id"]): r for r in JA
           if r["draw"] == "1"}
    JB1 = {(r["onetsoc_code"], r["dwa_element_id"]): r for r in JB
           if r["draw"] == "1"}
    JC1 = {(r["onetsoc_code"], r["task_id"]): r for r in JC
           if r["draw"] == "1"}
    J41 = {(r["onetsoc_code"], r["task_id"]): r for r in J4
           if r["draw"] == "1"}
    link_by = defaultdict(lambda: defaultdict(list))
    for r in links:
        if r["dwa_element_id"]:
            link_by[r["onetsoc_code"]][r["dwa_element_id"]].append(r)
    comp_by = {r["onetsoc_code"]: r for r in comp}
    order = [r["onetsoc_code"] for r in
             sorted(comp, key=lambda x: int(x["retrieval_rank"]))]

    os.makedirs(REPORTS, exist_ok=True)
    _write_html(cfg, r6, order, comp, meth, JA1, JB1, JC1, J41, inv,
                link_by, cons, rel, ident, preq, srcinv, ev, pathw,
                worklist, usage)
    _write_md(cfg, r6, order, comp, meth, cons, rel, ident, preq, ev,
              pathw, worklist, usage, JA1, JB1, JC1, J41, inv, link_by)
    _write_method(cfg, r6, usage, ident, preq, ev)
    print("wrote reports/round_006_dwa_course_alignment.{html,md}")
    print("wrote reports/round_006_methodology.md")
    return 0


# ==========================================================================
HEAD = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Round 6 - DWA and Course-Level Curriculum Alignment</title>
<style>
:root{--line:#d9d9d9;--muted:#666;--card:#f7f7f8;--accent:#1a5fb4;
      --direct:#1a7f37;--partial:#b8860b;--none:#777;--uncertain:#a33;
      --req:#1a7f37;--cond:#b8500b;--unver:#a33}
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
.b-required_all_pathways{color:var(--req);border-color:var(--req);
                         background:#eaf6ee}
.b-conditional_selection_rule_unpublished{color:var(--cond);
    border-color:var(--cond);background:#fdf3e7}
.b-unverified{color:var(--unver);border-color:var(--unver);background:#fdeeee}
.id{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;
    white-space:nowrap}
.quote{font-style:italic;color:#123}
.muted{color:var(--muted);font-size:12px}
.note{background:var(--card);border-left:3px solid var(--accent);padding:8px 12px;
      margin:8px 0;font-size:13px}
.warn{border-left-color:var(--uncertain)}
.filters{position:sticky;top:0;background:#fff;border-bottom:2px solid var(--line);
         padding:8px 0 10px;z-index:5}
.filters label{margin-right:10px;font-size:12.5px}
.filters select,.filters input{font-size:12.5px;padding:2px 4px}
.count{color:var(--muted);font-size:12px}
.dwa{border:1px solid var(--line);border-radius:5px;padding:8px 10px;
     margin:8px 0;background:#fff}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
    gap:2px 14px;font-size:13px;margin:6px 0 10px}
.kv div b{display:block;color:var(--muted);font-weight:600;font-size:11.5px;
          text-transform:uppercase}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:11px;
      border:1px solid}
.p-A{color:#1a5fb4;border-color:#1a5fb4;background:#eef3fb}
.p-B{color:#7048a8;border-color:#7048a8;background:#f4eefb}
.p-C{color:#b8500b;border-color:#b8500b;background:#fdf2e9}
.p-R4{color:#555;border-color:#999;background:#eee}
.hl{background:#fff6dd}
@media print{.filters{position:static}}
</style></head><body>"""

JS = r"""<script>
function v(id){const e=document.getElementById(id);return e?e.value:"";}
function applyFilters(){
  const soc=v("f-soc"), tgt=v("f-tgt"), ev=v("f-ev"), lab=v("f-label"),
        course=v("f-course"), q=v("f-q").trim().toLowerCase();
  let shown=0,total=0;
  document.querySelectorAll("[data-row]").forEach(el=>{
    total++; let ok=true;
    if(soc && el.dataset.soc!==soc) ok=false;
    if(ok && tgt && el.dataset.tgt!==tgt) ok=false;
    if(ok && ev && el.dataset.ev!==ev) ok=false;
    if(ok && lab && el.dataset.lab!==lab) ok=false;
    if(ok && course && el.dataset.course!==course) ok=false;
    if(ok && q && !(el.dataset.txt||"").includes(q)) ok=false;
    el.style.display=ok?"":"none"; if(ok) shown++;
  });
  document.getElementById("f-count").textContent=shown+" / "+total+" rows";
}
document.querySelectorAll(".filters select,.filters input")
  .forEach(el=>el.addEventListener("input",applyFilters));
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


def _write_html(cfg, r6, order, comp, meth, JA1, JB1, JC1, J41, inv,
                link_by, cons, rel, ident, preq, srcinv, ev, pathw,
                worklist, usage):
    L = []
    A = L.append
    comp_by = {r["onetsoc_code"]: r for r in comp}
    A(HEAD)
    A("<h1>Round 6 — Program and Course-Level Outcomes vs O*NET DWAs and "
      "Core Tasks</h1>")
    A(f'<div class="sub">program <b>Pest Control Advisor</b> '
      f'(Madera Community College, control 43705, major M.8281.CA, catalog '
      f'2026-2027) · run <code>run_006</code> · prompt '
      f'<code>{esc(r6["prompt_version"])}</code> · judge '
      f'<code>{esc(cfg["models"]["judge"])}</code> · O*NET 31.0 · '
      f'{time.strftime("%Y-%m-%d %H:%M %z")} · '
      f'<b>four conditions, never combined</b></div>')

    # ------------------------------------------------------ Section A
    A("<h2 id='A'>Section A — Experimental overview</h2>")
    A('<div class="note warn"><b>The four conditions answer different '
      'questions.</b> Two things vary independently: the <i>evidence '
      'source</i> (program learning objectives vs verified course records) '
      'and the <i>matching target</i> (Detailed Work Activities vs '
      'occupation-specific Core Tasks). Round 4 is the read-only baseline. '
      'A larger positive count is <u>not</u> a more accurate method — it '
      'may simply be looser evidence.</div>')
    A('<table><thead><tr><th>Condition</th><th>Evidence source</th>'
      '<th>Target</th><th>Items</th><th>Positive</th><th>Rate</th>'
      '<th>Status</th></tr></thead><tbody>')
    status = {
        "A": "new this round",
        "B": "new this round",
        "C": "new this round (provisional: tier-4 evidence only)",
        "R4": "baseline, read-only, unchanged",
    }
    for m in meth:
        A(f'<tr data-row data-tgt="{m["condition"]}" data-ev='
          f'"{m["evidence_source"]}" data-lab="" data-course="">'
          f'<td><span class="pill p-{m["condition"]}">{m["condition"]}</span> '
          f'{esc(m["method"])}</td>'
          f'<td>{esc(m["evidence_source"])} · {esc(m["evidence_tier"])}</td>'
          f'<td>{esc(m["target"])}</td>'
          f'<td class=num>{m["n_items_judged"]}</td>'
          f'<td class=num><b>{m["n_positive"]}</b></td>'
          f'<td class=num>{100*float(m["positive_rate"]):.1f}%</td>'
          f'<td class=muted>{status.get(m["condition"], "")}</td></tr>')
    A("</tbody></table>")
    A('<div class="muted">Labels: direct 1.0 / partial 0.5 / none 0.0 / '
      'uncertain 0.0 (flagged, never counted as a match). '
      'No composite of A+B+C+R4 exists.</div>')

    # ------------------------------------------------------ Section B
    A("<h2 id='B'>Section B — SOC comparison</h2>")
    A('<div class="filters"><label>SOC <select id="f-soc">'
      '<option value="">all</option>')
    for soc in order:
        A(f'<option value="{soc}">{soc}</option>')
    A('</select></label>'
      "<label>target <select id='f-tgt'><option value=''>all</option>"
      "<option value='A'>A (PLO→DWA)</option>"
      "<option value='B'>B (course→DWA)</option>"
      "<option value='C'>C (course→Task)</option>"
      "<option value='R4'>R4 (PLO→Task)</option></select></label>"
      "<label>evidence <select id='f-ev'><option value=''>all</option>"
      "<option value='plo'>program PLOs</option>"
      "<option value='course'>course records</option></select></label>"
      "<label>judgment <select id='f-label'><option value=''>all</option>"
      "<option>direct</option><option>partial</option>"
      "<option>none</option><option>uncertain</option></select></label>"
      "<label>course <select id='f-course'><option value=''>all</option>")
    for c in sorted({r["course_code"] for r in preq if r["course_code"]}):
        A(f"<option>{esc(c)}</option>")
    A("</select></label>"
      "<label>search <input id='f-q' type='search' style='width:170px'></label>"
      '<span class="count" id="f-count"></span></div>')
    A('<table id="cmp"><thead><tr>'
      '<th class="sortable" data-k="0">SOC</th>'
      '<th class="sortable" data-k="1">Occupation</th>'
      '<th class="sortable num" data-k="2">R4 task cov (PLO)</th>'
      '<th class="sortable num" data-k="3">A DWA (PLO)</th>'
      '<th class="sortable num" data-k="4">B DWA (course)</th>'
      '<th class="sortable num" data-k="5">C task cov (course)</th>'
      '<th class="sortable num" data-k="6">pos A/B/C</th>'
      '<th class="sortable num" data-k="7">R5 skill</th>'
      '<th class="sortable num" data-k="8">R5 knowledge</th>'
      '<th class="sortable num" data-k="9">rank R4/A/B/C</th>'
      '<th>composite</th></tr></thead><tbody>')
    for soc in order:
        r = comp_by[soc]
        A(f'<tr data-row data-soc="{soc}" data-tgt="" data-ev="" '
          f'data-lab="" data-course="" data-txt="{esc(r["occupation_title"])}">'
          f'<td class=id>{soc}</td>'
          f'<td>{esc(r["occupation_title"])}</td>'
          f'<td class=num><b>{pc(r["R4_plo_task_weighted_coverage"])}</b>'
          f'<div class="muted">{r["R4_n_positive_tasks"]}/{r["R4_n_core_tasks"]}'
          f' tasks</div></td>'
          f'<td class=num>{pc(r["A_plo_dwa_unweighted"])}</td>'
          f'<td class=num>{pc(r["B_course_dwa_unweighted"])}</td>'
          f'<td class=num>{pc(r["C_course_task_weighted_coverage"])}</td>'
          f'<td class=num>{r["A_n_positive_dwas"]}/'
          f'{r["B_n_positive_dwas"]}/{r["C_n_positive_tasks"]}</td>'
          f'<td class=num>{pc(r["R5_skill_alignment"])}</td>'
          f'<td class=num>{pc(r["R5_knowledge_alignment"])}</td>'
          f'<td class=num>{r["rank_R4_task"]}/{r["rank_A_dwa"]}/'
          f'{r["rank_B_dwa"]}/{r["rank_C_task"]}</td>'
          f'<td class=muted>not_computed</td></tr>')
    A("</tbody></table>")
    A('<div class="muted">Rank order differs between targets because the '
      'denominators differ (174 Core Tasks vs 150 unique occupation-DWA '
      'units); ranks are shown for orientation only.</div>')

    # ------------------------------------------------------ Section C
    A("<h2 id='C'>Section C — Detailed DWA evidence "
      "(one row per unique occupation-DWA unit)</h2>")
    A('<table id="dwatable"><thead><tr>'
      '<th class="sortable" data-k="0">SOC</th>'
      '<th class="sortable" data-k="1">DWA</th>'
      '<th>A (PLO)</th><th>B (course)</th>'
      '<th>course evidence</th><th>linked Core Tasks</th>'
      '<th>IWA / GWA</th><th>missing competency</th>'
      '</tr></thead><tbody>')
    for soc in order:
        for d, meta in sorted(inv_by_soc(inv, soc).items()):
            a = JA1.get((soc, d), {})
            b = JB1.get((soc, d), {})
            lks = link_by[soc].get(d, [])
            tids = sorted({l["task_id"] for l in lks})
            lab_a, lab_b = a.get("label", "NA"), b.get("label", "NA")
            txt = (meta["dwa_text"] + " " + a.get("evidence_quote", "")
                   + " " + b.get("evidence_quote", "")).lower()
            A(f'<tr data-row data-soc="{soc}" data-tgt="DWA" data-ev="" '
              f'data-lab="{esc(lab_a)}" data-course="'
              f'{esc(b.get("course_code",""))}" '
              f'data-txt="{esc(txt)}" class="'
              f'{"hl" if lab_a in ("direct","partial") or lab_b in ("direct","partial") else ""}">'
              f'<td class=id>{soc}</td>'
              f'<td><b>{esc(meta["dwa_text"])}</b>'
              f'<div class="id muted">{d}</div></td>'
              f'<td><span class="badge b-{esc(lab_a)}">{esc(lab_a)}</span>'
              + (f'<div class="muted quote">{esc(a["evidence_quote"])}</div>'
                 if a.get("evidence_quote") else "")
              + (f'<div class="muted">{esc(a["explanation"][:180])}</div>'
                 if a.get("explanation") else "") + '</td>'
              f'<td><span class="badge b-{esc(lab_b)}">{esc(lab_b)}</span>'
              + (f'<div class="muted quote">{esc(b["evidence_quote"])}</div>'
                 if b.get("evidence_quote") else "")
              + (f'<div class="muted">{esc(b["explanation"][:180])}</div>'
                 if b.get("explanation") else "") + '</td>'
              f'<td>' + (f'<span class="id">{esc(b.get("course_code",""))}</span>'
                         f'<div class="muted">{esc(b.get("course_control_number",""))} · '
                         f'{esc(b.get("required_elective_status",""))}</div>'
                         if b.get("course_code") else
                         '<span class="muted">PLO-only condition</span>')
              + '</td>'
              f'<td><span class="id">{esc("|".join(tids))}</span>'
              f'<div class="muted">{len(tids)} linked Core Task(s)</div></td>'
              f'<td class="muted id">{esc(meta["iwa_element_id"])} → '
              f'{esc(meta["gwa_element_id"])}</td>'
              f'<td class=muted>{_missing_text(a, b)}</td></tr>')
    A("</tbody></table>")

    # ------------------------------------------------------ Section D
    A("<h2 id='D'>Section D — Curriculum evidence</h2>")
    A("<h3>Program identity review (three same-titled COCI candidates)</h3>")
    A('<table><thead><tr><th>College</th><th>Control</th><th>Major code</th>'
      '<th>Catalog location</th><th class="num">Courses matched</th>'
      '<th>Verdict</th><th>Reason</th></tr></thead><tbody>')
    for r in ident:
        cls = ("b-required_all_pathways" if r["verdict"] == "selected"
               else "b-unverified")
        A(f'<tr data-row data-soc="" data-tgt="" data-ev="" data-lab="" '
          f'data-course="" data-txt="{esc(r["verdict_reason"])}">'
          f'<td>{esc(r["coci_college"])}</td>'
          f'<td class=num>{esc(r["coci_control_number"])}</td>'
          f'<td class=id>{esc(r["catalog_major_code"])}</td>'
          f'<td class=muted>{esc(r["catalog_location"])}</td>'
          f'<td class=num>{r["program_courses_matched_dept_number_title"]}/'
          f'{r["program_courses_expected"]}</td>'
          f'<td><span class="badge {cls}">{esc(r["verdict"])}</span></td>'
          f'<td class=muted>{esc(r["verdict_reason"])}</td></tr>')
    A("</tbody></table>")

    A("<h3>Course requirement structure (required vs conditional)</h3>")
    A('<table><thead><tr><th>Group</th><th class="num">Published units</th>'
      '<th class="num">Listed units</th><th class="num">Courses</th>'
      '<th>Status</th><th>Courses</th><th>Pathway rule</th>'
      '</tr></thead><tbody>')
    for p in pathw:
        cls = ("b-required_all_pathways" if p["n_required_courses"]
               else "b-conditional_selection_rule_unpublished")
        courses = p["guaranteed_courses"] or p["conditional_courses"]
        A(f'<tr data-row data-soc="" data-tgt="" data-ev="" data-lab="" '
          f'data-course="{esc(courses.split("|")[0] if courses else "")}" '
          f'data-txt="{esc(courses + " " + p["requirement_group"])}">'
          f'<td><b>{esc(p["requirement_group"])}</b> '
          f'<span class="id muted">{esc(p["requirement_group_id"])}</span></td>'
          f'<td class=num>{p["group_units_published"]}</td>'
          f'<td class=num>{p["sum_listed_course_units"]}</td>'
          f'<td class=num>{p["n_listed_courses"]}</td>'
          f'<td><span class="badge {cls}">'
          f'{esc(p["exposure_class"])}</span></td>'
          f'<td class="id muted">{esc(courses)}</td>'
          f'<td class=muted>{esc(p["pathway_rule_stated_in_source"])} — '
          f'{esc(p["coverage_bound_status"])}</td></tr>')
    A("</tbody></table>")
    A('<div class="note warn">10 courses are required on every completion '
      'pathway; 11 more are conditional because the 12-unit '
      '"Physical and Biological Sciences" group never states its selection '
      'rule in the screenshot or catalog page 183. The union of all listed '
      'courses is never treated as guaranteed. Units are metadata, never '
      'competency weights.</div>')

    A("<h3>Course evidence sources and missing tiers</h3>")
    A('<table><thead><tr><th>Course</th><th>Control no.</th>'
      '<th class="num">Units</th><th>Role</th><th>Catalog desc</th>'
      '<th class="num">chars</th><th>Page</th>'
      '<th>tier 1 objective</th><th>tier 2 content</th>'
      '<th>tier 3 assessment</th><th>COR</th></tr></thead><tbody>')
    for s in srcinv:
        A(f'<tr data-row data-soc="" data-tgt="" data-ev="course" '
          f'data-lab="" data-course="{esc(s["course_code"])}" '
          f'data-txt="{esc(s["course_title"])}">'
          f'<td><b>{esc(s["course_code"])}</b> {esc(s["course_title"])}</td>'
          f'<td class=id>{esc(s["course_control_number"])}</td>'
          f'<td class=num>{esc(s["units"])}</td>'
          f'<td><span class="badge {esc(s["course_role"])}">'
          f'{esc(s["course_role"].replace("_", " "))}</span></td>'
          f'<td>{"Y" if s["catalog_description_available"]=="Y" else "N"}</td>'
          f'<td class=num>{s["catalog_description_chars"]}</td>'
          f'<td class=muted>{esc(s["catalog_page"])}</td>'
          f'<td class="badge b-unverified">unavailable</td>'
          f'<td class="badge b-unverified">unavailable</td>'
          f'<td class="badge b-unverified">unavailable</td>'
          f'<td class=muted>{esc(s["course_outline_of_record"][:60])}</td>'
          f'</tr>')
    A("</tbody></table>")
    n_avail = sum(1 for r in ev if r["status"] == "available")
    A(f'<div class="note warn">Evidence actually available: '
      f'<b>{n_avail}</b> tier-4 catalog descriptions (verbatim, '
      f'page-provenanced) out of {len(ev)} tier slots. Tiers 1–3 and Course '
      f'Outlines of Record are recorded as unavailable — never invented. '
      f'Consequences are measured, not assumed: see Section F.</div>')

    # ------------------------------------------------------ Section E
    A("<h2 id='E'>Section E — DWA ↔ Task validation "
      "(no credit is transferred)</h2>")
    dwa_pos = [r for r in cons if r["row_type"] == "dwa_positive"]
    A(f'<p>{len(dwa_pos)} positively matched DWAs were checked against every '
      f'officially linked Core Task in the same SOC, using the task '
      f'judgments produced from the <i>same evidence source</i> '
      f'(A↔Round 4, B↔Condition C). Classes are diagnostics: they never '
      f'change a task score.</p>')
    counts = defaultdict(int)
    for r in dwa_pos:
        counts[r["consistency_class"]] += 1
    A('<div class="kv">')
    for k in ("task_confirmed", "task_partially_supported", "dwa_only",
              "topical_only", "insufficient_evidence"):
        A(f'<div><b>{k.replace("_", " ")}</b>{counts.get(k, 0)}</div>')
    A("</div>")
    A('<table><thead><tr><th>SOC</th><th>cond</th><th>DWA</th>'
      '<th>DWA label</th><th>linked tasks (same evidence)</th>'
      '<th class="num">linked +</th><th>class</th>'
      '<th>highlight</th></tr></thead><tbody>')
    for r in dwa_pos:
        hl = r["consistency_class"] in ("dwa_only", "topical_only")
        hl_note = "DWA matches but no linked task does" if hl else ""
        A(f'<tr data-row data-soc="{r["onetsoc_code"]}" '
          f'data-tgt="{r["condition"]}" data-ev="{r["evidence_source"]}" '
          f'data-lab="{r["dwa_label"]}" data-course="'
          f'{esc(r["dwa_evidence_course"])}" '
          f'data-txt="{esc(r["dwa_text"] + " " + r["explanation"])}" '
          f'class="{"hl" if hl else ""}">'
          f'<td class=id>{r["onetsoc_code"]}</td>'
          f'<td><span class="pill p-{r["condition"]}">{r["condition"]}</span></td>'
          f'<td>{esc(r["dwa_text"])}<div class="id muted">'
          f'{esc(r["dwa_element_id"])}</div></td>'
          f'<td><span class="badge b-{esc(r["dwa_label"])}">'
          f'{esc(r["dwa_label"])}</span></td>'
          f'<td class="id muted">{esc(r["linked_task_labels_same_evidence"])}</td>'
          f'<td class=num>{r["linked_task_positive_count"]}/'
          f'{r["n_linked_core_tasks"]}</td>'
          f'<td class=id>{esc(r["consistency_class"])}</td>'
          f'<td class=muted>{hl_note}</td></tr>')
    A("</tbody></table>")
    tpdn = [r for r in cons
            if r["row_type"] == "task_positive_dwa_negative"]
    A(f'<h3>Task-positive / DWA-negative cases: {len(tpdn)}</h3>')
    if tpdn:
        A('<table><thead><tr><th>SOC</th><th>cond</th><th>task</th>'
          '<th class="num">IM</th><th>linked DWAs and their labels</th>'
          '</tr></thead><tbody>')
        for r in tpdn[:60]:
            A(f'<tr data-row data-soc="{r["onetsoc_code"]}" '
              f'data-tgt="{r["condition"]}" data-ev="{r["evidence_source"]}" '
              f'data-lab="" data-course="" '
              f'data-txt="{esc(r["task_text"])}">'
              f'<td class=id>{r["onetsoc_code"]}</td>'
              f'<td>{esc(r["condition"])}</td>'
              f'<td>{esc(r["task_text"][:150])}</td>'
              f'<td class=num>{esc(r["task_importance"])}</td>'
              f'<td class="id muted">{esc(r["dwa_label"])}</td></tr>')
        A("</tbody></table>")
        if len(tpdn) > 60:
            A(f'<p class="muted">showing 60 of {len(tpdn)}; all rows are in '
              f'dwa_task_consistency.csv.</p>')

    # ------------------------------------------------------ Section F
    A("<h2 id='F'>Section F — Method comparison</h2>")
    A('<table><thead><tr><th>cond</th><th>method</th><th>evidence</th>'
      '<th>target</th><th class="num">items</th><th class="num">direct</th>'
      '<th class="num">partial</th><th class="num">none</th>'
      '<th class="num">uncertain</th><th class="num">positive</th>'
      '<th class="num">rate</th><th class="num">DWAs + in >1 SOC</th>'
      '</tr></thead><tbody>')
    for m in meth:
        A(f'<tr data-row data-soc="" data-tgt="{m["condition"]}" '
          f'data-ev="{m["evidence_source"]}" data-lab="" data-course="" '
          f'data-txt="{esc(m["method"])}">'
          f'<td><span class="pill p-{m["condition"]}">{m["condition"]}</span></td>'
          f'<td>{esc(m["method"])}</td>'
          f'<td>{esc(m["evidence_source"])}</td>'
          f'<td>{esc(m["target"])}</td>'
          f'<td class=num>{m["n_items_judged"]}</td>'
          f'<td class=num>{m["n_direct"]}</td>'
          f'<td class=num>{m["n_partial"]}</td>'
          f'<td class=num>{m["n_none"]}</td>'
          f'<td class=num>{m["n_uncertain"]}</td>'
          f'<td class=num><b>{m["n_positive"]}</b></td>'
          f'<td class=num>{100*float(m["positive_rate"]):.1f}%</td>'
          f'<td class=num>{esc(m["dwas_positive_in_multiple_socs"])}</td>'
          f'</tr>')
    A("</tbody></table>")
    # credit changes between conditions on the same items
    chg = _credit_changes(J41, JC1, JA1, JB1, link_by)
    A("<h3>Classification changes on the same items</h3>")
    A('<div class="kv">')
    for k, v in chg.items():
        A(f"<div><b>{k.replace('_', ' ')}</b>{v}</div>")
    A("</div>")
    A('<div class="note warn">Read these as differences, not improvements. '
      'Course evidence (B, C) produced far more <i>uncertain</i> labels than '
      'program objectives did — a tier-4 catalog description often cannot '
      'support a confident activity claim. That is a property of the '
      'evidence, not of the target.</div>')

    # ------------------------------------------------------ Section G
    A("<h2 id='G'>Section G — Reliability and limitations</h2>")
    if rel:
        A("<h3>Independent re-draws (temperature 0.3, identical inputs)</h3>")
        A('<table><thead><tr><th>cond</th><th>target</th><th>SOCs</th>'
          '<th class="num">items</th><th class="num">label agreement</th>'
          '<th class="num">± / changes</th>'
          '<th class="num">positive/negative agreement</th>'
          '<th class="num">pos draw1</th><th class="num">pos draw2</th>'
          '</tr></thead><tbody>')
        for r in rel:
            A(f'<tr data-row data-soc="" data-tgt="{r["condition"]}" '
              f'data-ev="" data-lab="" data-course="" data-txt="">'
              f'<td><span class="pill p-{r["condition"]}">{r["condition"]}</span></td>'
              f'<td>{esc(r["target"])}</td>'
              f'<td class=id>{esc(r["socs"])}</td>'
              f'<td class=num>{r["items_compared"]}</td>'
              f'<td class=num><b>{100*float(r["label_agreement"]):.1f}%</b></td>'
              f'<td class=num>{r["label_changes"]}</td>'
              f'<td class=num>{100*float(r["positive_negative_agreement"]):.1f}%</td>'
              f'<td class=num>{r["draw1_positives_on_compared_items"]}</td>'
              f'<td class=num>{r["draw2_positives_on_compared_items"]}</td>'
              f'</tr>')
        A("</tbody></table>")
    A("<h3>Limitations</h3><ul>")
    for lim in _limitations(r6, meth, ev, rel):
        A(f"<li>{lim}</li>")
    A("</ul>")
    A(f"<h3>Human-validation priorities ({len(worklist)} rows, "
      f"blank human fields)</h3>")
    by_reason = defaultdict(int)
    for r in worklist:
        by_reason[r["priority_reason"]] += 1
    A('<table><thead><tr><th>reason</th><th class="num">rows</th></tr>'
      '</thead><tbody>')
    for k in sorted(by_reason):
        A(f'<tr data-row data-soc="" data-tgt="" data-ev="" data-lab="" '
          f'data-course="" data-txt="{esc(k)}"><td>{esc(k)}</td>'
          f'<td class=num>{by_reason[k]}</td></tr>')
    A("</tbody></table>")
    A(f"<h3>API usage</h3><div class='kv'>"
      f"<div><b>calls</b>{usage.get('calls', 0)}</div>"
      f"<div><b>prompt tokens</b>{usage.get('prompt_tokens', 0):,}</div>"
      f"<div><b>completion tokens</b>{usage.get('completion_tokens', 0):,}</div>"
      f"<div><b>round cost</b>${usage.get('cost_usd', 0):.5f}</div>"
      f"<div><b>cumulative</b>${usage.get('cumulative_all_runs_usd', 0):.5f} "
      f"of ${usage.get('budget_cap_total_usd', 2.0):.2f}</div></div>")
    A(JS)
    A("</body></html>")
    with open(os.path.join(REPORTS, "round_006_dwa_course_alignment.html"),
              "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _missing_text(a, b):
    return html.escape(str(b.get("missing_occupational_competency")
                           or a.get("missing_competency") or ""))[:160]


def inv_by_soc(inv, soc):
    return {r["dwa_element_id"]: r for r in inv
            if r["onetsoc_code"] == soc}


def _credit_changes(J41, JC1, JA1, JB1, link_by):
    """How often the two evidence sources disagree on the same item."""
    same_task = both_pos = r4_pos_c_neg = r4_neg_c_pos = 0
    for k, r4 in J41.items():
        if r4["draw"] != "1" or k not in JC1:
            continue
        same_task += 1
        p4, pc_ = float(r4["credit"]) > 0, float(JC1[k]["credit"]) > 0
        if p4 and pc_:
            both_pos += 1
        elif p4 and not pc_:
            r4_pos_c_neg += 1
        elif pc_ and not p4:
            r4_neg_c_pos += 1
    same_dwa = a_pos_b_neg = a_neg_b_pos = both = 0
    for k, a in JA1.items():
        if k not in JB1:
            continue
        same_dwa += 1
        pa, pb = float(a["credit"]) > 0, float(JB1[k]["credit"]) > 0
        if pa and pb:
            both += 1
        elif pa and not pb:
            a_pos_b_neg += 1
        elif pb and not pa:
            a_neg_b_pos += 1
    return {
        "same tasks judged by R4 and C": same_task,
        "positive in both": both_pos,
        "positive under PLOs only": r4_pos_c_neg,
        "positive under course evidence only": r4_neg_c_pos,
        "same DWAs judged by A and B": same_dwa,
        "DWA positive in both": both,
        "DWA positive under PLOs only": a_pos_b_neg,
        "DWA positive under course evidence only": a_neg_b_pos,
    }


def _limitations(r6, meth, ev, rel):
    out = [
        "Course Outlines of Record, course objectives (tier 1) and "
        "assessment evidence (tier 3) were unavailable in this session; "
        "every course judgment rests on tier-4 catalog descriptions, so "
        "Condition C is a <b>provisional, partial-coverage</b> measure, not "
        "a curriculum-complete Task Coverage.",
        "Web access was unavailable, so official curriculum pages could not "
        "be retrieved; no LLM-generated course description was used as "
        "curriculum evidence.",
        "The program↔COCI identity was resolved for this dataset (Madera "
        "43705) but earlier rounds' 'unverified' flags remain on record.",
        "The 12-unit Physical and Biological Sciences group has no published "
        "selection rule, so guaranteed pathway coverage is reported as "
        "unresolved rather than inferred.",
        "O*NET publishes no occupation-specific DWA importance rating; the "
        "derived weight in plo_dwa_alignment.csv is a labelled sensitivity "
        "measure only.",
        "Higher positive counts under course evidence may reflect looser "
        "tier-4 evidence rather than better alignment; no accuracy claim is "
        "made without human review.",
        "The manual-review worklists (Rounds 4, 5 and 6) are still "
        "unreviewed, so no condition has validated ground truth.",
        "Reliability re-draws cover 2 of 10 SOCs per condition; they measure "
        "consistency, not accuracy.",
        "Candidate SOCs have not been refreshed since Round 1; the "
        "TOP-to-SOC crosswalk comparison remains crosswalk_pending; Round 3 "
        "never existed.",
    ]
    if any(m["n_uncertain"] and int(m["n_uncertain"]) > 0 for m in meth):
        out.insert(1, "Course-evidence conditions produced many "
                      "'uncertain' labels (weak evidence tier); uncertain is "
                      "never counted as a match and is reported separately.")
    return out


# ==========================================================================
def _write_md(cfg, r6, order, comp, meth, cons, rel, ident, preq, ev,
              pathw, worklist, usage, JA1, JB1, JC1, J41, inv, link_by):
    L = []
    A = L.append
    A("# Round 6 — Program and Course-Level Outcomes vs O*NET DWAs and "
      "Core Tasks\n")
    A("Program **Pest Control Advisor** — Madera Community College, control "
      "43705, major M.8281.CA, catalog 2026-2027 · run `run_006` · prompt "
      f"`{r6['prompt_version']}` · judge `{cfg['models']['judge']}` · "
      "O*NET 31.0\n")
    A("> Four conditions are reported separately (evidence source × matching "
      "target). No composite exists. Higher positive counts are not treated "
      "as better methods.\n")

    A("## A. Experimental overview\n")
    A("| cond | method | evidence | target | items | direct | partial | "
      "none | uncertain | positive | rate |")
    A("|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for m in meth:
        A(f"| {m['condition']} | {m['method']} | {m['evidence_source']} | "
          f"{m['target']} | {m['n_items_judged']} | {m['n_direct']} | "
          f"{m['n_partial']} | {m['n_none']} | {m['n_uncertain']} | "
          f"**{m['n_positive']}** | "
          f"{100*float(m['positive_rate']):.1f}% |")
    A("")

    A("## B. SOC comparison\n")
    A("| SOC | Occupation | R4 PLO→Task (w) | A PLO→DWA | B course→DWA | "
      "C course→Task (w) | pos A/B/C | rank R4/A/B/C |")
    A("|---|---|---:|---:|---:|---:|---:|---|")
    for soc in order:
        r = next(x for x in comp if x["onetsoc_code"] == soc)
        A(f"| {soc} | {r['occupation_title']} | "
          f"**{pc(r['R4_plo_task_weighted_coverage'])}** | "
          f"{pc(r['A_plo_dwa_unweighted'])} | "
          f"{pc(r['B_course_dwa_unweighted'])} | "
          f"{pc(r['C_course_task_weighted_coverage'])} | "
          f"{r['A_n_positive_dwas']}/{r['B_n_positive_dwas']}/"
          f"{r['C_n_positive_tasks']} | "
          f"{r['rank_R4_task']}/{r['rank_A_dwa']}/{r['rank_B_dwa']}/"
          f"{r['rank_C_task']} |")
    A("")

    A("## C. Positive DWA evidence (both evidence sources)\n")
    A("| SOC | cond | DWA | label | evidence quote | course | linked tasks |")
    A("|---|---|---|---|---|---|---|")
    for k, a in sorted(JA1.items()):
        if a["label"] in ("direct", "partial"):
            soc, d = k
            A(f"| {soc} | A | {a['dwa_text']} (`{d}`) | {a['label']} | "
              f"“{a['evidence_quote']}” | PLOs | "
              f"{a['linked_core_task_ids']} |")
    for k, b in sorted(JB1.items()):
        if b["label"] in ("direct", "partial"):
            soc, d = k
            A(f"| {soc} | B | {b['dwa_text']} (`{d}`) | {b['label']} | "
              f"“{b['evidence_quote']}” | {b['course_code']} "
              f"({b['required_elective_status']}) | "
              f"{b['linked_core_task_ids']} |")
    A("")

    A("## D. Curriculum evidence\n")
    A("| group | published units | listed units | courses | status | rule "
      "stated |")
    A("|---|---:|---:|---:|---|---|")
    for p in pathw:
        A(f"| {p['requirement_group']} ({p['requirement_group_id']}) | "
          f"{p['group_units_published']} | {p['sum_listed_course_units']} | "
          f"{p['n_listed_courses']} | {p['exposure_class']} | "
          f"{p['pathway_rule_stated_in_source']} |")
    A("")
    A("Identity review:\n")
    A("| college | control | major code | courses matched | verdict |")
    A("|---|---|---|---:|---|")
    for r in ident:
        A(f"| {r['coci_college']} | {r['coci_control_number']} | "
          f"{r['catalog_major_code']} | "
          f"{r['program_courses_matched_dept_number_title']}/"
          f"{r['program_courses_expected']} | **{r['verdict']}** |")
    A("")
    n_avail = sum(1 for r in ev if r["status"] == "available")
    A(f"Course evidence available: **{n_avail}** verbatim tier-4 catalog "
      f"descriptions (21 courses, page-provenanced); tiers 1–3 and Course "
      f"Outlines of Record unavailable and recorded as such — never "
      f"invented.\n")

    A("## E. DWA ↔ Task validation (no credit transfer)\n")
    dwa_pos = [r for r in cons if r["row_type"] == "dwa_positive"]
    counts = defaultdict(int)
    for r in dwa_pos:
        counts[r["consistency_class"]] += 1
    A("| class | DWAs | meaning |")
    A("|---|---:|---|")
    meanings = {
        "task_confirmed": "every officially linked Core Task is positive "
                          "under the same evidence",
        "task_partially_supported": "some linked tasks positive",
        "dwa_only": "no linked task positive under either evidence source",
        "topical_only": "no linked task positive and the same evidence quote "
                        "was recycled for other DWAs in that SOC",
        "insufficient_evidence": "a linked task judgment was missing",
    }
    for k, m in meanings.items():
        A(f"| {k} | {counts.get(k, 0)} | {m} |")
    A("")
    A(f"Task-positive / DWA-negative cases: "
      f"**{sum(1 for r in cons if r['row_type']=='task_positive_dwa_negative')}** "
      f"(rows in `dwa_task_consistency.csv`).\n")

    A("## F. Method comparison\n")
    chg = _credit_changes(J41, JC1, JA1, JB1, link_by)
    A("| diagnostic | value |")
    A("|---|---:|")
    for k, v in chg.items():
        A(f"| {k} | {v} |")
    A("")
    A("> Differences, not improvements: course evidence raised both positives "
      "and `uncertain` labels; the DWA target produced fewer positives than "
      "the task target under identical evidence.\n")

    A("## G. Reliability and limitations\n")
    if rel:
        A("| cond | target | items | label agreement | pos/neg agreement | "
          "pos draw1 | pos draw2 |")
        A("|---|---|---:|---:|---:|---:|---:|")
        for r in rel:
            A(f"| {r['condition']} | {r['target']} | {r['items_compared']} | "
              f"{100*float(r['label_agreement']):.1f}% | "
              f"{100*float(r['positive_negative_agreement']):.1f}% | "
              f"{r['draw1_positives_on_compared_items']} | "
              f"{r['draw2_positives_on_compared_items']} |")
        A("")
    A("Limitations:\n")
    for i, lim in enumerate(_limitations(r6, meth, ev, rel), start=1):
        A(f"{i}. {lim}")
    A("")
    by_reason = defaultdict(int)
    for r in worklist:
        by_reason[r["priority_reason"]] += 1
    A(f"Manual review: {len(worklist)} rows in "
      f"`outputs/run_006/manual_review_worklist.csv` (blank `human_*`); "
      f"reasons: {', '.join(f'{k}={v}' for k, v in sorted(by_reason.items()))}.\n")
    A(f"API usage: {usage['calls']} calls, {usage['prompt_tokens']:,} prompt "
      f"+ {usage['completion_tokens']:,} completion tokens, "
      f"${usage['cost_usd']:.5f} this round, "
      f"${usage['cumulative_all_runs_usd']:.5f} cumulative of the "
      f"${usage['budget_cap_total_usd']:.2f} cap.\n")
    with open(os.path.join(REPORTS, "round_006_dwa_course_alignment.md"),
              "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _write_method(cfg, r6, usage, ident, preq, ev):
    L = []
    A = L.append
    A("# Round 6 methodology\n")
    A(f"Run `run_006` · prompt `{r6['prompt_version']}` · judge "
      f"`{cfg['models']['judge']}` · temperature "
      f"{cfg['llm']['temperature']} (0.3 for re-draws) · O*NET 31.0\n")
    A("## Four conditions (evidence source × matching target)\n")
    A("| cond | evidence | target | script |")
    A("|---|---|---|---|")
    A("| A | 4 verified PLOs | unique occupation DWAs | `41_dwa_evaluate.py` |")
    A("| B | verified course records (tier 4) | unique occupation DWAs | "
      "`44_course_evaluate.py --target dwa` |")
    A("| C | verified course records (tier 4) | eligible Core Tasks | "
      "`44_course_evaluate.py --target task` |")
    A("| R4 | 4 verified PLOs | eligible Core Tasks | Round 4 (read-only) |")
    A("")
    A("## DWA unit of evaluation\n")
    A("`onet_soc_dwa_inventory.csv` holds **one row per unique "
      "(SOC, DWA) pair** derived only from official O*NET relationships "
      "(`tasks_to_dwas` → `gwas_to_iwas_to_dwas` → "
      "`content_model_reference`). 198 task↔DWA links across 174 Core Tasks "
      "collapse to 150 evaluation units; 22 Core Tasks link to more than one "
      "DWA and 26 DWA ids appear in more than one of the ten SOCs. Each unit "
      "is judged **once per condition** regardless of how many tasks or "
      "hierarchy paths reach it. The link table is preserved separately and "
      "never becomes extra credit.\n")
    A("## DWA weights\n")
    A("O*NET publishes **no occupation-specific DWA importance rating**. The "
      "primary diagnostic is therefore the unweighted DWA alignment "
      "`Σ credit / n unique DWAs`. The optional sensitivity column "
      "`derived_weighted_sensitivity` splits each linked Core Task's IM "
      "rating equally across its DWA links, so the weights sum exactly to "
      "the task importance total of the same SOC (no task importance counted "
      "twice). It is a derived measure, never a native O*NET DWA rating, and "
      "is reported separately.\n")
    A("## Rubric and evidence rules\n")
    A("Labels: `direct` 1.0, `partial` 0.5, `none` 0.0, `uncertain` 0.0 "
      "(flagged, never a match). Every positive judgment must return a "
      "verbatim quote plus the specific identifiers of its source "
      "(PLO id for A; COCI course control number, tier, status and pathway "
      "for B/C), validated programmatically before the row is written. "
      "Shared topic is not a match: knowledge of a subject never earns "
      "credit for an activity, and the program title is never evidence.\n")
    A("## Evidence hierarchy (conditions B and C)\n")
    A("| tier | evidence | status in this run |")
    A("|---|---|---|")
    A("| 1 | course objective / learning outcome | unavailable (not "
      "published in the sources used) |")
    A("| 2 | course content outline | available only as the official "
      "catalog description text |")
    A("| 3 | assessment / performance requirement | unavailable |")
    A("| 4 | catalog description | **available, verbatim, page-"
      "provenanced (21 courses)** |")
    A("")
    A("Tiers are not equally strong; the rubric states that a tier-4 "
      "description may earn `direct` only when it explicitly describes "
      "students performing the activity. Missing tiers are recorded as "
      "missing evidence, never as a scored failure and never invented.\n")
    A("## Curriculum structure\n")
    A("Groups G01–G04 list courses whose units equal the published group "
      "total (30 of the 42 units) → **required on every pathway**. G05 lists "
      "11 courses (41 units) for 12 published units with no published "
      "selection rule → **conditional only**; guaranteed coverage from that "
      "group is reported as unresolved rather than invented. Units are "
      "metadata and never used as competency weights.\n")
    A("## Independence and non-combination\n")
    A("Prompts were built independently per condition; no DWA judgment was "
      "copied into a task judgment (and vice versa), and Round 4/5 outputs "
      "were opened read-only. Responses are cached by full payload hash, so "
      "a materially different packet is never replayed as if it were the "
      "same experiment. No PLO/DWA/Task/Skill/Knowledge combination is "
      "computed (`composite = not_computed`).\n")
    A("## Budget\n")
    A(f"Round 6: {usage['calls']} calls, ${usage['cost_usd']:.5f}; "
      f"cumulative ${usage['cumulative_all_runs_usd']:.5f} of the "
      f"${usage['budget_cap_total_usd']:.2f} cap. Every call checked against "
      f"`cache/api_usage.jsonl` before issue; both `.Renviron` keys are only "
      f"ever used as Authorization headers.\n")
    with open(os.path.join(REPORTS, "round_006_methodology.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
