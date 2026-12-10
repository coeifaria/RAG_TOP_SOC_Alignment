#!/usr/bin/env python
"""Round 2, step 4: human-readable reports.

    uv run --with numpy --with requests python scripts/13_hier_report.py

Writes:
    reports/round_002_hierarchical_alignment.html   (filterable)
    reports/round_002_hierarchical_alignment.md
    reports/round_002_methodology.md
"""

from __future__ import annotations

import csv
import html
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT1 = os.path.join(ROOT, "outputs")
OUT = os.path.join(OUT1, "run_002")
REPORTS = os.path.join(ROOT, "reports")
CREDIT = {"direct": 1.0, "partial": 0.5, "none": 0.0, "uncertain": 0.0}


def read_csv(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def pct(x, nd=1):
    if x in (None, "", "None"):
        return "n/a"
    return f"{100 * float(x):.{nd}f}%"


def num(x, nd=4):
    if x in (None, "", "None"):
        return "n/a"
    return f"{float(x):.{nd}f}"


def main() -> int:
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(ROOT, "config_run_002.json"), encoding="utf-8") as fh:
        r2cfg = json.load(fh)
    with open(os.path.join(OUT1, "program_profile.json"), encoding="utf-8") as fh:
        profile = json.load(fh)
    with open(os.path.join(OUT, "onet_task_activity_hierarchy.json"),
              encoding="utf-8") as fh:
        hier = json.load(fh)
    hier_stats = json.load(open(os.path.join(OUT, "hierarchy_stats.json"),
                                encoding="utf-8"))
    align = read_csv(os.path.join(OUT, "hierarchical_soc_alignment.csv"))
    obj_align = read_csv(os.path.join(OUT, "program_objective_alignment.csv"))
    comp = read_csv(os.path.join(OUT, "round_001_vs_002.csv"))
    judg = read_csv(os.path.join(OUT, "hierarchical_llm_judgments.csv"))
    scores = read_csv(os.path.join(OUT, "hierarchical_llm_scores.csv"))
    r1_rows = [r for r in read_csv(os.path.join(OUT1,
                                                "soc_alignment_results.csv"))
               if r["condition"] == "independent"]
    api = (json.load(open(os.path.join(OUT, "api_usage_summary.json"),
                          encoding="utf-8"))
           if os.path.exists(os.path.join(OUT, "api_usage_summary.json"))
           else {})

    soc_meta = {s["onetsoc_code"]: s for s in hier["socs"]}
    align_by = {r["onetsoc_code"]: r for r in align}
    comp_by = {r["onetsoc_code"]: r for r in comp}
    score_by = {r["onetsoc_code"]: r for r in scores}
    r1_by = {r["onetsoc_code"]: r for r in r1_rows}
    judg_by = {}
    for j in judg:
        judg_by.setdefault(j["onetsoc_code"], {})[
            (j["item_type"], j["item_id"])] = j
    obj_by = {}
    for r in obj_align:
        obj_by.setdefault(r["onetsoc_code"], {})[r["objective_id"]] = r

    order = sorted(align_by, key=lambda s: int(align_by[s][
        "rank_by_combined_coverage"]))

    # ---------------- aggregate Round1/Round2 comparison ------------------
    tot_items = sum(int(c["items_compared"] or 0) for c in comp)
    tot_agree = sum(round(float(c["label_agreement_rate"])
                          * int(c["items_compared"])) for c in comp
                    if c["label_agreement_rate"] != "")
    task_chg = sum(int(c["task_label_changes"] or 0) for c in comp)
    gwa_chg = sum(int(c["gwa_label_changes"] or 0) for c in comp)
    r1_gwa_direct = sum(sum(1 for k, v in r1_judg_items(soc).items()
                            if k[0] == "gwa" and v["label"] == "direct")
                        for soc in order)
    r2_gwa_direct = sum(int(a["n_direct_gwas"] or 0) for a in align)
    r1_gwa_partial = sum(sum(1 for k, v in r1_judg_items(soc).items()
                             if k[0] == "gwa" and v["label"] == "partial")
                         for soc in order)
    r1_task_items = sum(sum(1 for k in r1_judg_items(soc) if k[0] == "task")
                        for soc in order)
    r1_gwa_items = sum(sum(1 for k in r1_judg_items(soc) if k[0] == "gwa")
                       for soc in order)
    r2_gwa_partial = sum(int(a["n_partial_gwas"] or 0) for a in align)
    cap_removed = sum(float(a["gwa_credit_removed_by_cap"] or 0) for a in align)
    n_capped = sum(int(a["n_gwas_capped"] or 0) for a in align)
    n_standalone = sum(int(a["n_gwas_standalone"] or 0) for a in align)
    n_inconsist = sum(int(s["n_inconsistencies"] or 0) for s in scores)
    score_moves = [float(a["llm_score"]) - float(r1_by[a["onetsoc_code"]]
                                                 ["llm_score"])
                   for a in align if a["llm_score"] != ""
                   and a["onetsoc_code"] in r1_by]

    totals = {
        "tot_items": tot_items, "tot_agree": tot_agree,
        "task_chg": task_chg, "gwa_chg": gwa_chg,
        "r1_gwa_direct": r1_gwa_direct, "r2_gwa_direct": r2_gwa_direct,
        "r1_gwa_partial": r1_gwa_partial, "r2_gwa_partial": r2_gwa_partial,
        "cap_removed": cap_removed, "n_capped": n_capped,
        "n_standalone": n_standalone, "n_inconsist": n_inconsist,
        "score_moves": score_moves,
        "r1_task_items": r1_task_items, "r1_gwa_items": r1_gwa_items,
        "r1_uncertain": sum(sum(1 for v in r1_judg_items(soc).values()
                                if v["label"] == "uncertain")
                            for soc in order),
        "r2_uncertain": sum(int(a["n_uncertain"] or 0) for a in align),
        "task_agree": 1 - task_chg / max(1, r1_task_items),
        "gwa_agree": 1 - gwa_chg / max(1, r1_gwa_items),
    }

    os.makedirs(REPORTS, exist_ok=True)
    write_html(profile, soc_meta, align_by, comp_by, score_by, r1_by,
               judg_by, obj_by, order, hier_stats, api, totals, cfg, r2cfg)
    write_markdown(profile, soc_meta, align_by, comp_by, score_by, r1_by,
                   judg_by, obj_by, order, hier_stats, api, totals, cfg, r2cfg)
    write_methodology(profile, hier, hier_stats, api, totals, cfg, r2cfg)
    print("wrote reports/round_002_hierarchical_alignment.{html,md}")
    print("wrote reports/round_002_methodology.md")
    return 0


# --------------------------------------------------------------------------
# Round 1 judgments, loaded lazily for the aggregate comparison
# --------------------------------------------------------------------------
_r1_cache = {}
r1_judg_cache = _r1_cache


def r1_judg_items(soc):
    if soc not in _r1_cache:
        p = os.path.join(OUT1, "task_gwa_judgments.csv")
        _r1_cache[soc] = {
            (r["item_type"], r["item_id"]): r
            for r in read_csv(p)
            if r["condition"] == "independent" and r["onetsoc_code"] == soc}
    return _r1_cache[soc]


# ==========================================================================
HTML_HEAD = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Round 2 - Hierarchical Program-to-SOC Alignment (Pest Control Advisor)</title>
<style>
 :root{--line:#d8d8d8;--muted:#666;--bg:#fff;--card:#f7f7f8;--accent:#1a5fb4;
       --direct:#1a7f37;--partial:#b8860b;--none:#888;--uncertain:#a33}
 *{box-sizing:border-box}
 body{font:14px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;
      margin:0;padding:24px;color:#111;background:var(--bg)}
 h1{font-size:22px;margin:0 0 4px} h2{font-size:18px;margin:28px 0 8px}
 h3{font-size:15px;margin:18px 0 6px}
 .sub{color:var(--muted);margin-bottom:18px}
 table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:13px}
 th,td{border:1px solid var(--line);padding:5px 7px;text-align:left;
       vertical-align:top}
 th{background:var(--card);position:sticky;top:0;cursor:default}
 tr:hover td{background:#fbfbfd}
 .num{text-align:right;font-variant-numeric:tabular-nums}
 .badge{display:inline-block;padding:1px 6px;border-radius:9px;font-size:11px;
        border:1px solid;white-space:nowrap}
 .b-direct{color:var(--direct);border-color:var(--direct);background:#eaf6ee}
 .b-partial{color:var(--partial);border-color:var(--partial);background:#fdf6e3}
 .b-none{color:var(--none);border-color:#ccc;background:#f2f2f2}
 .b-uncertain{color:var(--uncertain);border-color:var(--uncertain);background:#fdeeee}
 .b-ctx{color:#555;border-color:#bbb;background:#eee;font-style:italic}
 .lvl0{font-weight:600} .lvl1{padding-left:18px} .lvl2{padding-left:36px}
 .lvl3{padding-left:54px} .lvl4{padding-left:74px}
 .id{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;
     color:#333;white-space:nowrap}
 .xref{color:var(--muted);font-style:italic;font-size:12px}
 .expl{color:#333;font-size:12.5px}
 .obj{font-family:ui-monospace,Consolas,monospace;font-size:11px;color:var(--accent)}
 .filters{position:sticky;top:0;background:var(--bg);border-bottom:2px solid
          var(--line);padding:10px 0 12px;z-index:5;margin-bottom:10px}
 .filters label{margin-right:12px;font-size:12.5px}
 .filters select,.filters input{font-size:12.5px;padding:2px 4px}
 .chips span{display:inline-block;margin:0 6px 6px 0;padding:3px 9px;
   border:1px solid var(--line);border-radius:12px;cursor:pointer;font-size:12px;
   background:var(--card)}
 .chips span.on{background:var(--accent);color:#fff;border-color:var(--accent)}
 .soc{border:1px solid var(--line);border-radius:6px;padding:12px 14px;
      margin:14px 0;background:#fff}
 .kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
     gap:2px 14px;font-size:13px;margin:6px 0 10px}
 .kv div b{display:block;color:var(--muted);font-weight:600;font-size:11.5px;
           text-transform:uppercase;letter-spacing:.02em}
 .note{background:var(--card);border-left:3px solid var(--accent);padding:8px 12px;
       margin:8px 0;font-size:13px}
 .warn{border-left-color:var(--uncertain)}
 .count{color:var(--muted);font-size:12px}
 @media print{.filters{position:static} .soc{break-inside:avoid}}
</style></head><body>"""


def write_html(profile, soc_meta, align_by, comp_by, score_by, r1_by, judg_by,
               obj_by, order, hier_stats, api, totals, cfg, r2cfg):
    L = []
    A = L.append
    A(HTML_HEAD)
    A(f"<h1>Round 2 — Hierarchical Program-to-SOC Alignment</h1>")
    A(f'<div class="sub">Program: <b>{html.escape(profile["program_title"])}</b> '
      f'({html.escape(profile["major_code"])}, {html.escape(profile["award"])}) · '
      f'run <code>{r2cfg["run_id"]}</code> · prompt '
      f'<code>{r2cfg["prompt_version"]}</code> · judge '
      f'<code>{cfg["models"]["judge"]}</code> · O*NET 31.0 · '
      f'generated {time.strftime("%Y-%m-%d %H:%M %z")}</div>')

    # ---------------- compact comparison table ----------------
    A("<h2>1. SOC comparison (sorted by Round 2 combined coverage)</h2>")
    A("<table><thead><tr>"
      "<th>R2 rank</th><th>SOC</th><th>Occupation</th><th>Retr. rank</th>"
      "<th class=num>R1 combined</th><th class=num>R2 combined</th>"
      "<th class=num>R2 hierarchy-constrained</th><th class=num>Task cov</th>"
      "<th class=num>GWA cov</th><th class=num>75/25</th>"
      "<th class=num>Objective alignment</th>"
      "<th class=num>R1 score</th><th class=num>R2 score</th>"
      "<th class=num>Tasks</th><th class=num>GWAs</th>"
      "<th>D/P/N/U</th></tr></thead><tbody>")
    for soc in order:
        a = align_by[soc]
        m = soc_meta[soc]
        r1 = r1_by.get(soc, {})
        A(f"<tr><td class=num>{a['rank_by_combined_coverage']}</td>"
          f"<td class=id>{soc}</td>"
          f"<td>{html.escape(a['occupation_title'])}</td>"
          f"<td class=num>{a['retrieval_rank']}</td>"
          f"<td class=num>{pct(r1.get('pooled_coverage'))}</td>"
          f"<td class=num><b>{pct(a['combined_coverage'])}</b></td>"
          f"<td class=num>{pct(a['combined_coverage_hierarchy_constrained'])}</td>"
          f"<td class=num>{pct(a['task_coverage'])}</td>"
          f"<td class=num>{pct(a['gwa_coverage'])}</td>"
          f"<td class=num>{pct(a['combined_coverage_75_25'])}</td>"
          f"<td class=num>{pct(a['program_objective_alignment'])}</td>"
          f"<td class=num>{r1.get('llm_score','n/a')}</td>"
          f"<td class=num><b>{a['llm_score']}</b></td>"
          f"<td class=num>{a['n_eligible_tasks']}</td>"
          f"<td class=num>{a['n_eligible_gwas']}</td>"
          f"<td>{a['n_direct']}/{a['n_partial']}/{a['n_none']}/"
          f"{a['n_uncertain']}</td></tr>")
    A("</tbody></table>")

    # ---------------- filters ----------------
    A('<div class="filters"><b>Filters:</b> '
      '<label>SOC <select id="f-soc"><option value="">all</option>')
    for soc in order:
        A(f'<option value="{soc}">{soc}</option>')
    A("</select></label>"
      "<label>type <select id='f-type'><option value=''>all</option>"
      "<option value='task'>task</option><option value='gwa'>GWA</option>"
      "<option value='iwa'>IWA</option><option value='dwa'>DWA</option></select></label>"
      "<label>eligibility <select id='f-elig'><option value=''>all</option>"
      "<option value='Y'>in denominator</option>"
      "<option value='N'>contextual only</option></select></label>"
      "<label>min importance <input id='f-imp' type='number' step='0.5' "
      "min='0' max='5' style='width:64px'></label>"
      "<label>learning objective <select id='f-obj'><option value=''>any</option>")
    for o in profile["objectives"]:
        A(f'<option value="{o["objective_id"]}">{o["objective_id"]}</option>')
    A("</select></label>"
      "<label>search <input id='f-txt' type='search' style='width:170px'></label>"
      '<span class="count" id="f-count"></span><br>'
      '<span class="chips" id="f-labels">')
    for lab in ("direct", "partial", "none", "uncertain"):
        A(f'<span class="on" data-l="{lab}">{lab}</span>')
    A("</span></div>")

    # ---------------- per SOC detail ----------------
    A("<h2>2. Detailed hierarchy (GWA → IWA → DWA → task)</h2>")
    A('<div class="note">Each row shows the exact O*NET text, its identifier, '
      'the occupation-specific importance where one exists, the LLM judgment '
      'and the supporting learning objective. Items marked '
      '<i>contextual</i> sit below the GWA importance threshold: they are shown '
      'to interpret their tasks but are excluded from the GWA denominator. '
      'Tasks that appear under several branches are cross-referenced '
      '(<span class="xref">italic grey</span>) and are never counted twice.</div>')

    for soc in order:
        m, a = soc_meta[soc], align_by[soc]
        sc = score_by.get(soc, {})
        c = comp_by.get(soc, {})
        r1 = r1_by.get(soc, {})
        jmap = judg_by.get(soc, {})
        A(f'<div class="soc" id="soc-{soc}">')
        A(f'<h3>{soc} — {html.escape(m["occupation_title"])}</h3>')
        A('<div class="kv">')
        for label, val in (
            ("Retrieval rank", a["retrieval_rank"]),
            ("Round 1 combined", pct(r1.get("pooled_coverage"))),
            ("Round 2 combined (primary)", f'<b>{pct(a["combined_coverage"])}</b>'),
            ("Hierarchy-constrained", pct(a["combined_coverage_hierarchy_constrained"])),
            ("Task coverage", pct(a["task_coverage"])),
            ("GWA coverage", pct(a["gwa_coverage"])),
            ("75/25 (R1 measure)", pct(a["combined_coverage_75_25"])),
            ("Program objective alignment", pct(a["program_objective_alignment"])),
            ("Objective alignment, GWA-only measure", pct(a["program_objective_alignment_gwa_only_measure"])),
            ("LLM score (R1 → R2)", f'{r1.get("llm_score","n/a")} → <b>{a["llm_score"]}</b>'),
            ("Eligible tasks / GWAs", f'{a["n_eligible_tasks"]} / {a["n_eligible_gwas"]}'),
            ("Direct / partial / none / uncertain",
             f'{a["n_direct"]} / {a["n_partial"]} / {a["n_none"]} / {a["n_uncertain"]}'),
            ("GWA credits capped / standalone",
             f'{a["n_gwas_capped"]} / {a["n_gwas_standalone"]}'),
            ("Label agreement vs Round 1",
             f'{pct(c.get("label_agreement_rate"))} '
             f'({c.get("task_label_changes","0")} task, '
             f'{c.get("gwa_label_changes","0")} GWA changes)'),
            ("Cross-level inconsistencies reported", sc.get("n_inconsistencies", "")),
            ("Cost / tokens",
             f'${float(a["cost_usd"] or 0):.4f} · '
             f'{a["prompt_tokens"]}/{a["completion_tokens"]}'),
        ):
            A(f"<div><b>{label}</b>{val}</div>")
        A("</div>")
        A(f'<div class="note"><b>LLM rationale:</b> '
          f'{html.escape(a["llm_rationale"] or "")}</div>')
        if c.get("label_changes_json") and c["label_changes_json"] != "[]":
            A(f'<div class="note warn"><b>Judgments that changed vs Round 1:</b> '
              f'{html.escape(c["difference_notes"])} — '
              f'{html.escape(c["label_changes_json"])}</div>')

        A('<table class="hier"><thead><tr>'
          "<th>Level</th><th>O*NET id</th><th>Exact O*NET text</th>"
          "<th class=num>Imp.</th><th>Denominator</th><th>Judgment</th>"
          "<th class=num>Credit</th><th>Objective(s)</th>"
          "<th>LLM explanation</th></tr></thead><tbody>")

        seen_tasks = set()
        for g in m["branches"]:
            gj = jmap.get(("gwa", g["gwa_element_id"]))
            in_den = "Y" if g["in_gwa_denominator"] else "N"
            den_cell = ("in GWA denominator" if in_den == "Y"
                        else '<span class="badge b-ctx">contextual</span>')
            if in_den == "Y" and not g["iwas"]:
                den_cell += (' <span class="xref">(standalone: no eligible '
                             'descendant Core task)</span>')
            A(f'<tr class="row lvl0" data-type="gwa" data-soc="{soc}" '
              f'data-elig="{in_den}" '
              f'data-label="{gj["label"] if gj else ""}" '
              f'data-imp="{g["gwa_importance"] if g["gwa_importance"] is not None else ""}" '
              f'data-obj="{html.escape(gj["supporting_objective_ids"] if gj else "")}" '
              f'data-txt="{html.escape((g["gwa_name"] + " " + g["gwa_description"]).lower())}">'
              f"<td>GWA</td><td class=id>{g['gwa_element_id']}</td>"
              f"<td><b>{html.escape(g['gwa_name'])}</b> — "
              f"{html.escape(g['gwa_description'])}</td>"
              f'<td class=num>{g["gwa_importance"] if g["gwa_importance"] is not None else "n/a"}</td>'
              f"<td>{den_cell}</td>"
              + _judgment_cells(gj) + "</tr>")
            for i in g["iwas"]:
                A(f'<tr class="row lvl1" data-type="iwa" data-soc="{soc}" '
                  f'data-elig="" data-label="" data-imp="" data-obj="" '
                  f'data-txt="{html.escape((i["iwa_name"] + " " + i["iwa_description"]).lower())}">'
                  f"<td>IWA</td><td class=id>{i['iwa_element_id']}</td>"
                  f"<td>{html.escape(i['iwa_name'])} — "
                  f"{html.escape(i['iwa_description'])}</td>"
                  f"<td class=num>n/a</td><td>organizes evidence</td>"
                  f"<td colspan=3 class=xref>IWAs carry no O*NET importance "
                  f"rating; they organize the evidence and are not scored.</td>"
                  f"</tr>")
                for d in i["dwas"]:
                    A(f'<tr class="row lvl2" data-type="dwa" data-soc="{soc}" '
                      f'data-elig="" data-label="" data-imp="" data-obj="" '
                      f'data-txt="{html.escape((d["dwa_name"] + " " + d["dwa_description"]).lower())}">'
                      f"<td>DWA</td><td class=id>{d['dwa_element_id']}</td>"
                      f"<td>{html.escape(d['dwa_name'])}"
                      + (f" — {html.escape(d['dwa_description'])}"
                         if d["dwa_description"] and
                         d["dwa_description"] != d["dwa_name"] else "")
                      + "</td><td class=num>n/a</td>"
                      "<td>organizes evidence</td>"
                      f"<td colspan=3 class=xref>DWAs carry no O*NET importance "
                      f"rating.</td></tr>")
                    for t in d["tasks"]:
                        tid = str(t["task_id"])
                        tj = jmap.get(("task", tid))
                        dup = tid in seen_tasks
                        seen_tasks.add(tid)
                        cls = "lvl4 xref" if dup else "lvl4"
                        note = ("cross-reference: judged once under its primary "
                                "branch" if dup else "")
                        A(f'<tr class="row {cls}" data-type="task" data-soc="{soc}" '
                          f'data-elig="{"N" if dup else "Y"}" '
                          f'data-label="{tj["label"] if tj and not dup else ""}" '
                          f'data-imp="{t["task_importance"] if t["task_importance"] is not None else ""}" '
                          f'data-obj="{html.escape((tj["supporting_objective_ids"] if tj else ""))}" '
                          f'data-txt="{html.escape(t["task_text"].lower())}">'
                          f"<td>TASK</td><td class=id>{tid}</td>"
                          f"<td>“{html.escape(t['task_text'])}” "
                          + (f'<span class="xref">({note})</span>' if note else "")
                          + "</td>"
                          f'<td class=num>{t["task_importance"] if t["task_importance"] is not None else "n/a"}</td>'
                          f'<td>{"in task denominator" if not dup else "already counted"}</td>'
                          + (_judgment_cells(tj) if not dup else
                             f'<td colspan=3 class=xref>judged once</td>')
                          + "</tr>")
        for u in m["unmapped_tasks"]:
            tj = jmap.get(("task", str(u["task_id"])))
            A(f'<tr class="row lvl1" data-type="task" data-soc="{soc}" '
              f'data-elig="Y" data-label="{tj["label"] if tj else ""}" '
              f'data-imp="{u["im"]}" '
              f'data-obj="{html.escape(tj["supporting_objective_ids"] if tj else "")}" '
              f'data-txt="{html.escape(u["task_text"].lower())}">'
              f"<td>TASK</td><td class=id>{u['task_id']}</td>"
              f"<td>“{html.escape(u['task_text'])}” "
              f'<span class="xref">(unmapped: {html.escape(u["reason"])})</span></td>'
              f'<td class=num>{u["im"]}</td><td>in task denominator</td>'
              + _judgment_cells(tj) + "</tr>")
        A("</tbody></table>")

        # objective table for this SOC
        A("<h4>Program → SOC objective alignment (reverse direction)</h4>")
        A("<table><thead><tr><th>Objective</th><th>Highest task credit</th>"
          "<th>Best task</th><th>Highest GWA credit (separate)</th>"
          "<th>Best GWA</th><th>GWA-only evidence</th>"
          "<th>Counts toward alignment</th></tr></thead><tbody>")
        for o in profile["objectives"]:
            r = obj_by.get(soc, {}).get(o["objective_id"], {})
            txt = r.get("best_matching_task_text", "")
            A(f'<tr><td class=obj>{o["objective_id"]}</td>'
              f'<td class=num>{r.get("max_task_credit","")}</td>'
              f"<td>{html.escape((txt[:150] + '…') if len(txt) > 150 else txt) or '—'}"
              f" {('<span class=id>' + r.get('best_matching_task_id','') + '</span>') if r.get('best_matching_task_id') else ''}</td>"
              f'<td class=num>{r.get("max_gwa_credit_separate","")}</td>'
              f'<td class=id>{r.get("best_matching_gwa_id") or "—"}</td>'
              f'<td>{"yes" if r.get("gwa_only_evidence") == "Y" else "no"}</td>'
              f'<td>{"yes" if r.get("objective_counts_in_alignment") == "Y" else "no"}</td></tr>')
        A("</tbody></table>")
        A("</div>")

    # ---------------- footers ----------------
    t = hier_stats["totals"]
    A("<h2>3. Hierarchy and API summary</h2>")
    A("<table><tbody>")
    A(f"<tr><th>Eligible Core tasks across the 10 SOCs</th>"
      f"<td>{t['eligible_tasks']}</td></tr>")
    A(f"<tr><th>Tasks with a complete GWA→IWA→DWA chain</th>"
      f"<td>{t['tasks_mapped']} ({100*t['tasks_mapped']/t['eligible_tasks']:.1f}%)</td></tr>")
    A(f"<tr><th>Unmapped eligible tasks</th><td>{t['unmapped_tasks']}</td></tr>")
    A(f"<tr><th>Tasks with more than one hierarchy path</th>"
      f"<td>{t['multi_path_tasks']}</td></tr>")
    A(f"<tr><th>Eligible GWA rows</th><td>{t['eligible_gwas']}</td></tr>")
    A(f"<tr><th>GWA→IWA→DWA vs gwas_to_iwas join disagreements</th>"
      f"<td>{t['dwa_gwa_join_disagreements']}</td></tr>")
    A(f"<tr><th>Round 2 API spend</th>"
      f"<td>${api.get('cost_usd',0):.5f} over {api.get('calls',0)} calls, "
      f"{api.get('prompt_tokens',0):,} prompt + "
      f"{api.get('completion_tokens',0):,} completion tokens "
      f"(of ${cfg['budget']['max_run_cost_usd']:.2f} cap, all runs "
      f"${api.get('cumulative_all_runs_usd',0):.5f})</td></tr>")
    A("</tbody></table>")

    A('<div class="note warn"><b>Interpretation caution.</b> '
      'Consistency between levels is not accuracy: Round 2 makes the evidence '
      'structure explicit and easier to audit, but only independently reviewed '
      'reference matches could establish that any judgment is correct. '
      'Coverage percentages and the 0–10 score are different measures '
      'with different denominators and must not be interchanged.</div>')

    A("<script>\nconst SOC_LIST = " + json.dumps(order) + ";\n")
    A("""
function applyFilters(){
  const soc=document.getElementById('f-soc').value;
  const type=document.getElementById('f-type').value;
  const elig=document.getElementById('f-elig').value;
  const imp=parseFloat(document.getElementById('f-imp').value);
  const obj=document.getElementById('f-obj').value;
  const txt=document.getElementById('f-txt').value.trim().toLowerCase();
  const labels=[...document.querySelectorAll('#f-labels span.on')]
      .map(s=>s.dataset.l);
  let shown=0,total=0;
  document.querySelectorAll('tr.row').forEach(r=>{
    total++;
    const li=r.dataset.label||'';
    let ok=true;
    if(soc && r.dataset.soc!==soc) ok=false;
    if(ok && type && r.dataset.type!==type) ok=false;
    if(ok && elig && r.dataset.elig!==elig) ok=false;
    if(ok && !isNaN(imp) && imp>0){
      const v=parseFloat(r.dataset.imp);
      if(isNaN(v) || v<imp) ok=false;
    }
    if(ok && obj){
      const ids=(r.dataset.obj||'').split('|').filter(Boolean);
      if(!ids.includes(obj)) ok=false;
    }
    if(ok && txt && !(r.dataset.txt||'').includes(txt)) ok=false;
    if(ok && li && !labels.includes(li)) ok=false;
    if(ok && !li && labels.length<4 && (type==='task'||type==='gwa')
       && r.dataset.type!=='iwa' && r.dataset.type!=='dwa'
       && r.dataset.elig==='Y' && li==='') ok=false;
    r.style.display=ok?'':'none';
    if(ok) shown++;
  });
  document.querySelectorAll('.soc').forEach(div=>{
    const any=[...div.querySelectorAll('tr.row')].some(r=>r.style.display!=='none');
    div.style.display=any?'':'none';
  });
  document.getElementById('f-count').textContent=shown+' / '+total+' rows';
}
document.querySelectorAll('.filters select,.filters input')
  .forEach(el=>el.addEventListener('input',applyFilters));
document.querySelectorAll('#f-labels span').forEach(s=>{
  s.addEventListener('click',()=>{s.classList.toggle('on');applyFilters();});
});
applyFilters();
</script>""")
    A("</body></html>")
    path = os.path.join(REPORTS, "round_002_hierarchical_alignment.html")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _judgment_cells(j):
    if not j:
        return ("<td>—</td><td class=num>—</td>"
                "<td colspan=3 class=xref>not judged</td>")
    lab = j["label"]
    objs = j["supporting_objective_ids"].replace("|", ", ")
    return (f'<td><span class="badge b-{lab}">{lab}</span></td>'
            f'<td class=num>{j["credit"]}</td>'
            f'<td class=obj>{html.escape(objs) or "—"}</td>'
            f'<td class=expl colspan=2>{html.escape(j["explanation"])}</td>')


# ==========================================================================
def write_markdown(profile, soc_meta, align_by, comp_by, score_by, r1_by,
                   judg_by, obj_by, order, hier_stats, api, totals, cfg, r2cfg):
    L = []
    A = L.append
    A("# Round 2 — Hierarchical Program-to-SOC Alignment")
    A("")
    A(f"- Program: **{profile['program_title']}** ({profile['major_code']}, "
      f"{profile['award']}), {profile['objective_count']} verified learning objectives")
    A(f"- Run `{r2cfg['run_id']}` · prompt `{r2cfg['prompt_version']}` · "
      f"judge `{cfg['models']['judge']}` · O*NET 31.0 · "
      f"generated {time.strftime('%Y-%m-%d %H:%M %z')}")
    A(f"- Program identity (COCI): **{profile['coci_match_status']}** — "
      f"{len(profile['coci_candidates'])} same-titled candidate records; TOP/CIP "
      f"held out of all prompts")
    A("")
    A("## 1. What changed from Round 1")
    A("")
    A("Round 1 presented two flat lists (Core tasks, important GWAs). Round 2 "
      "presents the **same items inside their official O*NET hierarchy** "
      "(GWA → IWA → DWA → task), one independent session per SOC, same rubric "
      "and same eligibility rules. IWAs and DWAs organize evidence only; they "
      "are never denominator entries.")
    A("")
    A("| Question | Evidence from this run |")
    A("|---|---|")
    A(f"| 1. Does the hierarchy change **task** judgments? | "
      f"{totals['task_chg']} of {totals['r1_task_items']} task labels changed "
      f"({pct(totals['task_agree'])} task agreement) |")
    A(f"| 2. Does it change **GWA** judgments? | "
      f"{totals['gwa_chg']} of {totals['r1_gwa_items']} GWA labels changed "
      f"({pct(totals['gwa_agree'])} GWA agreement); GWA `direct` matches moved "
      f"{totals['r1_gwa_direct']} → {totals['r2_gwa_direct']} and `partial` "
      f"{totals['r1_gwa_partial']} → {totals['r2_gwa_partial']} |")
    A(f"| 3. Does it reduce unsupported broad-activity matches? | "
      f"Hierarchy-constrained scoring removed {totals['cap_removed']:.2f} "
      f"points of GWA credit by capping {totals['n_capped']} GWA(s) at their "
      f"descendant-task mean; {totals['n_standalone']} GWAs have no eligible "
      f"descendant task and stay standalone |")
    A(f"| 4. More internally consistent assessments? | The model reported "
      f"{totals['n_inconsist']} cross-level inconsistencies in total; "
      f"label agreement vs Round 1 = "
      f"{pct(totals['tot_agree']/max(1,totals['tot_items']))} over "
      f"{totals['tot_items']} items |")
    A(f"| 5. More interpretable? | Every judgment now carries its parent "
      f"GWA/IWA/DWA path, importance and exact O*NET text in the HTML report "
      f"(qualitative; see the filterable table) |")
    A("")
    A("**Not claimed:** higher consistency is *not* higher accuracy. Accuracy "
      "would require independently reviewed reference matches, which this "
      "experiment does not have.")
    A("")

    A("## 2. SOC summary (sorted by Round 2 combined coverage)")
    A("")
    A("| R2 rank | SOC | Occupation | Retr. | R1 combined | **R2 combined** | "
      "Hierarchy-constrained | Task cov | GWA cov | 75/25 | Objective align | "
      "R1 → R2 score | Tasks | GWAs | D/P/N/U |")
    A("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for soc in order:
        a, r1 = align_by[soc], r1_by.get(soc, {})
        A(f"| {a['rank_by_combined_coverage']} | {soc} | "
          f"{a['occupation_title']} | {a['retrieval_rank']} | "
          f"{pct(r1.get('pooled_coverage'))} | **{pct(a['combined_coverage'])}** | "
          f"{pct(a['combined_coverage_hierarchy_constrained'])} | "
          f"{pct(a['task_coverage'])} | {pct(a['gwa_coverage'])} | "
          f"{pct(a['combined_coverage_75_25'])} | "
          f"{pct(a['program_objective_alignment'])} | "
          f"{r1.get('llm_score','n/a')} → {a['llm_score']} | "
          f"{a['n_eligible_tasks']} | {a['n_eligible_gwas']} | "
          f"{a['n_direct']}/{a['n_partial']}/{a['n_none']}/{a['n_uncertain']} |")
    A("")
    A("Primary metric = **Combined Coverage** = (unique task credits + unique "
      "GWA credits) / (eligible Core tasks + eligible GWAs). Every task counts "
      "once no matter how many branches display it.")
    A("")

    A("## 3. Evidence per SOC — exact matched and unmatched O*NET items")
    A("")
    for soc in order:
        a, sc, c = align_by[soc], score_by.get(soc, {}), comp_by.get(soc, {})
        m = soc_meta[soc]
        jmap = judg_by.get(soc, {})
        A(f"### {soc} — {a['occupation_title']}")
        A("")
        A(f"- Combined coverage **{pct(a['combined_coverage'])}** "
          f"(hierarchy-constrained {pct(a['combined_coverage_hierarchy_constrained'])}, "
          f"75/25 {pct(a['combined_coverage_75_25'])}); task "
          f"{pct(a['task_coverage'])}, GWA {pct(a['gwa_coverage'])}; "
          f"retrieval rank {a['retrieval_rank']}")
        A(f"- LLM score {r1_by.get(soc,{}).get('llm_score','n/a')} → "
          f"**{a['llm_score']}**; objective alignment "
          f"{pct(a['program_objective_alignment'])} "
          f"(GWA-only measure {pct(a['program_objective_alignment_gwa_only_measure'])}, "
          f"{a['n_objectives_gwa_only_evidence']} objective(s) with GWA-only evidence)")
        A(f"- Labels: {a['n_direct']} direct / {a['n_partial']} partial / "
          f"{a['n_none']} none / {a['n_uncertain']} uncertain over "
          f"{a['n_eligible_tasks']} tasks + {a['n_eligible_gwas']} GWAs; "
          f"{a['n_gwas_capped']} GWA(s) capped at descendant-task mean")
        A(f"- Rationale: {a['llm_rationale']}")
        A("")
        matched = [(k, v) for k, v in sorted(jmap.items())
                   if v["label"] in ("direct", "partial")]
        unmatched = [(k, v) for k, v in sorted(jmap.items())
                     if v["label"] in ("none", "uncertain")]
        A(f"**Matched ({len(matched)} of {len(jmap)})**")
        A("")
        A("| Type | O*NET id | Exact text | Imp | Label | Credit | Objective(s) | Explanation |")
        A("|---|---|---|---|---|---|---|---|")
        for k, v in matched:
            A(f"| {k[0]} | {k[1]} | {_short(v['item_text'])} | "
              f"{v['item_importance']} | {v['label']} | {v['credit']} | "
              f"{v['supporting_objective_ids'].replace('|', ', ') or '—'} | "
              f"{_short(v['explanation'], 180)} |")
        A("")
        A(f"**Not matched ({len(unmatched)})** — sorted by importance")
        A("")
        A("| Type | O*NET id | Exact text | Imp | Label | Why not matched |")
        A("|---|---|---|---|---|---|")
        for k, v in sorted(unmatched,
                           key=lambda kv: -float(kv[1]["item_importance"] or 0)):
            A(f"| {k[0]} | {k[1]} | {_short(v['item_text'])} | "
              f"{v['item_importance']} | {v['label']} | "
              f"{_short(v['explanation'], 180)} |")
        A("")

    A("## 4. Round 1 vs Round 2 per SOC")
    A("")
    A("| SOC | R1 task | R2 task | R1 GWA | R2 GWA | R1 pooled | R2 combined | "
      "R2 hier-constrained | Δ score | Items | Agreement | Task Δ | GWA Δ | Notes |")
    A("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for soc in order:
        c, a = comp_by[soc], align_by[soc]
        A(f"| {soc} | {pct(c['round1_task_coverage'])} | "
          f"{pct(c['round2_task_coverage'])} | {pct(c['round1_gwa_coverage'])} | "
          f"{pct(c['round2_gwa_coverage'])} | {pct(c['round1_pooled_coverage'])} | "
          f"**{pct(c['round2_combined_coverage'])}** | "
          f"{pct(c['round2_hierarchy_constrained'])} | "
          f"{c['delta_llm_score']} | {c['items_compared']} | "
          f"{pct(c['label_agreement_rate'])} | {c['task_label_changes']} | "
          f"{c['gwa_label_changes']} | {c['difference_notes']} |")
    A("")
    moves = totals["score_moves"]
    if moves:
        A(f"- LLM score movement Round 1 → Round 2: mean "
          f"{sum(moves)/len(moves):+.2f} points "
          f"({sum(1 for m in moves if m > 0)} up, "
          f"{sum(1 for m in moves if m < 0)} down, "
          f"{sum(1 for m in moves if m == 0)} unchanged). A rising score is "
          f"an observation, **not** evidence of improved accuracy.")
        A("")
    A("## 5. Hierarchy construction and coverage arithmetic")
    A("")
    t = hier_stats["totals"]
    A(f"- {t['eligible_tasks']} eligible Core tasks across the 10 SOCs; "
      f"**{t['tasks_mapped']} ({100*t['tasks_mapped']/t['eligible_tasks']:.1f}%)** "
      f"resolve to a complete GWA→IWA→DWA chain; "
      f"{t['unmapped_tasks']} unmapped.")
    A(f"- {t['multi_path_tasks']} tasks appear under more than one branch "
      f"(preserved as cross-references, judged once).")
    A(f"- {t['eligible_gwas']} eligible GWA rows: "
      f"{totals['n_capped']} have ≥1 eligible descendant Core task "
      f"(these are the ones capped in the sensitivity metric), "
      f"{totals['n_standalone']} are standalone.")
    A(f"- DWA→IWA→GWA vs `gwas_to_iwas` join disagreements: "
      f"{t['dwa_gwa_join_disagreements']}.")
    A("")
    A("### API usage (Round 2)")
    A("")
    A(f"- {api.get('calls',0)} calls, {api.get('prompt_tokens',0):,} prompt "
      f"tokens, {api.get('completion_tokens',0):,} completion tokens "
      f"({api.get('reasoning_tokens',0):,} reasoning), "
      f"**${api.get('cost_usd',0):.5f}**")
    A(f"- Cumulative across Round 1 + Round 2: "
      f"${api.get('cumulative_all_runs_usd',0):.5f} of "
      f"${cfg['budget']['max_run_cost_usd']:.2f} cap")
    A("")
    A("## 6. Limitations")
    A("")
    A("1. Consistency ≠ accuracy — no reference matches exist to check against.")
    A("2. Conceptual objectives (e.g. *\"Articulate the principles of …\"*) cap "
      "achievable task credit; field competence cannot be established from "
      "written objectives alone.")
    A("3. GWA credit and descendant task credit are conceptually overlapping "
      "even after de-duplicating IDs — hence the experimental "
      "hierarchy-constrained metric, reported alongside, never replacing, the "
      "primary score.")
    A("4. Only 10 pre-selected SOCs were judged; this round tests evidence "
      "**organization**, not candidate retrieval.")
    A("5. No grouped prompt this round (Round 1 showed strong order "
      "sensitivity); condition comparison is therefore Round 1 independent vs "
      "Round 2 independent.")
    A("6. Program identity remains unverified (3 same-titled COCI records).")
    A("")
    A("## 7. Files")
    A("")
    A("| File | Contents |")
    A("|---|---|")
    for f, d in [
        ("outputs/run_002/onet_task_activity_hierarchy.csv",
         "one row per task hierarchy path, plus standalone GWAs and unmapped tasks"),
        ("outputs/run_002/onet_task_activity_hierarchy.json",
         "nested SOC→GWA→IWA→DWA→task structure that drives the prompts"),
        ("outputs/run_002/hierarchical_llm_judgments.csv",
         "every task/GWA judgment with objective ids and explanations"),
        ("outputs/run_002/hierarchical_soc_alignment.csv",
         "coverage metrics, sensitivity metric, scores, Round 1 reference columns"),
        ("outputs/run_002/program_objective_alignment.csv",
         "per SOC × objective highest task credit (+ separate GWA evidence)"),
        ("outputs/run_002/round_001_vs_002.csv",
         "one row per SOC: both rounds, deltas, per-item label changes"),
        ("outputs/run_002/api_usage.csv", "Round 2 calls with token/cost detail"),
        ("reports/round_002_methodology.md", "methodology specification"),
    ]:
        A(f"| `{f}` | {d} |")
    A("")
    path = os.path.join(REPORTS, "round_002_hierarchical_alignment.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _short(s, n=160):
    s = (s or "").replace("|", "/").replace("\n", " ")
    return (s[:n] + "…") if len(s) > n else s


# ==========================================================================
def write_methodology(profile, hier, hier_stats, api, totals, cfg, r2cfg):
    L = []
    A = L.append
    A("# Round 2 methodology — hierarchical task/GWA alignment")
    A("")
    A(f"Run `{r2cfg['run_id']}`, prompt `{r2cfg['prompt_version']}`, "
      f"generated {time.strftime('%Y-%m-%d %H:%M %z')}.")
    A("")
    A("## 1. Research question")
    A("")
    A("> What proportion of an occupation's important work activities and tasks "
      "is supported by a college program's documented learning objectives?")
    A("")
    A("Round 1 scored tasks and GWAs as two independent lists. Round 2 keeps "
      "the same items, same SOCs, same rubric and same eligibility rules, and "
      "presents them inside the official O*NET hierarchy so that each judgment "
      "is made in the context of its parent work activities.")
    A("")
    A("## 2. Hierarchy construction")
    A("")
    A("| Edge | Source table | Cardinality |")
    A("|---|---|---|")
    A("| task → DWA | `tasks_to_dwas(onetsoc_code, task_id, dwa_element_id)` | "
      "many-to-many: one task may map to several DWAs |")
    A("| DWA → (IWA, GWA) | `gwas_to_iwas_to_dwas` | `dwa_element_id` is the "
      "PRIMARY KEY → exactly one (GWA, IWA) pair per DWA |")
    A("| IWA → GWA | `gwas_to_iwas(gwa_element_id, iwa_element_id)` | one GWA "
      "per IWA; used to cross-check the row above |")
    A("| GWA importance | `work_activities(onetsoc_code, element_id, "
      "scale_id='IM')` | occupation-specific 1–5 rating |")
    A("| task text / importance / relevance | `task_statements` + "
      "`task_ratings(scale_id in ('IM','RT'))` | per task |")
    A("| element text | `content_model_reference(element_id, element_name, "
      "description)` | original O*NET wording, never rewritten |")
    A("")
    A(f"Validated on the supplied O*NET 31.0 release: "
      f"{hier_stats['totals']['dwa_gwa_join_disagreements']} disagreements "
      f"between the DWA→IWA→GWA rows and `gwas_to_iwas`; "
      f"{hier_stats['totals']['tasks_mapped']} of "
      f"{hier_stats['totals']['eligible_tasks']} eligible tasks "
      f"(100%) resolve to a complete chain. "
      f"{hier_stats['totals']['multi_path_tasks']} tasks have more than one "
      f"path. No relationship is inferred from embeddings.")
    A("")
    A("## 3. Eligibility and denominators")
    A("")
    A("- **Tasks**: `task_type='Core'` with an unsuppressed importance rating "
      "(in O*NET 31.0 this implies IM ≥ 3.0 and RT ≥ 67 — the two candidate "
      "definitions from Round 1 select identical sets).")
    A("- **GWAs**: `scale_id='IM'` and `data_value ≥ 3.0`, excluding "
      "`recommend_suppress='Y'` and `not_relevant='Y'`.")
    A("- **GWAs below the threshold** may still appear as parents of eligible "
      "tasks; they are labelled `[CONTEXTUAL]`, are not judged, and are "
      "excluded from the GWA denominator.")
    A("- **IWAs and DWAs never enter any denominator.** They organize evidence "
      "only, and carry no O*NET importance rating — none is invented.")
    A("- A task counts **once** regardless of how many branches display it; "
      "repeat appearances are cross-references in the prompt and in the report.")
    A("- Eligible GWAs with no eligible descendant task are preserved as "
      "**standalone** and keep their independent judgment.")
    A("- Eligible tasks with no resolvable chain are preserved under "
      f"`unmapped_tasks` and stay in the task denominator "
      f"({hier_stats['totals']['unmapped_tasks']} in this run).")
    A("")
    A("## 4. Matching rubric (unchanged from Round 1)")
    A("")
    A("| Label | Credit | Meaning |")
    A("|---|---|---|")
    A("| direct | 1.0 | objectives directly establish the relevant "
      "occupational competency |")
    A("| partial | 0.5 | objectives support a meaningful part of the "
      "competency |")
    A("| none | 0.0 | no substantive alignment |")
    A("| uncertain | 0.0 | insufficient evidence; flagged, never credited |")
    A("")
    A("Round 2 additions to the instructions (hierarchy rules 8–13): judge each "
      "unique task once; judge only `[JUDGE]` GWAs; never copy a label between "
      "levels; a broad GWA is `direct` only when the objectives support the "
      "whole activity; record material cross-level conflicts in an "
      "`inconsistencies` array. The 0–10 score remains a holistic judgment and "
      "is never derived from the coverage percentage.")
    A("")
    A("## 5. Coverage formulas")
    A("")
    A("```")
    A("TaskCoverage        = Σ task credits / |eligible Core tasks|")
    A("GWACoverage         = Σ GWA credits  / |eligible important GWAs|")
    A("CombinedCoverage    = (Σ task credits + Σ GWA credits)")
    A("                        / (|tasks| + |GWAs|)          <-- PRIMARY")
    A("75/25               = 0.75·TaskCoverage + 0.25·GWACoverage  (from R1)")
    A("")
    A("Hierarchy-constrained (SENSITIVITY):")
    A("  for eligible GWA g with eligible descendant core tasks T_g:")
    A("      gwa_credit'(g) = mean(credit(t) for t in T_g)")
    A("  for eligible GWA g with no eligible descendant task:")
    A("      gwa_credit'(g) = its own LLM judgment, flagged standalone")
    A("  CombinedConstrained = (Σ task credits + Σ gwa_credit')")
    A("                        / (|tasks| + |GWAs|)")
    A("```")
    A("")
    A("Credits are summed over unique IDs; the hierarchy cannot create "
      "duplicate denominator entries by construction, but it does not remove "
      "the conceptual overlap between a GWA and its tasks — which is exactly "
      "what the constrained variant probes. It is experimental, reported "
      "alongside the primary score, never in place of it.")
    A("")
    A("## 6. Reverse direction — Program Objective Alignment")
    A("")
    A("```")
    A("ProgramObjectiveAlignment(p, s) =")
    A("    Σ over the 4 objectives of  max credit among that SOC's eligible")
    A("    Core Tasks citing the objective   / 4")
    A("```")
    A("")
    A("Partial evidence yields 0.5, so an objective with only partial support "
      "is not treated as fully aligned. GWA-only evidence is reported "
      "separately (`program_objective_alignment_gwa_only_measure` plus a "
      "per-objective `gwa_only_evidence` flag) because broad GWA similarity "
      "alone does not establish specific occupational preparation.")
    A("")
    A("## 7. Execution and controls")
    A("")
    A("- One independent session per SOC (temperature 0, JSON output); no "
      "grouped prompt this round, because Round 1's grouped scores were "
      "strongly order-sensitive.")
    A("- Pilot first: `37-2021.00` and `37-3012.00` — validated ID "
      "completeness, denominators, arithmetic, R1 comparison and cost before "
      "the remaining eight ran.")
    A("- Validation rejects: missing/fabricated/duplicate item ids, unknown "
      "objective ids, labels without supporting objectives, contextual GWAs "
      "being judged, scores outside 0–10, malformed JSON, and inconsistency "
      "entries citing ids that are not in the packet.")
    A("- Credentials read from `.Renviron`, used only as an Authorization "
      "header; budget capped at "
      f"${cfg['budget']['max_run_cost_usd']:.2f} cumulative, checked before "
      "every call; responses cached by payload hash so reruns cost $0.")
    A(f"- Round 2 spend: ${api.get('cost_usd',0):.5f} over "
      f"{api.get('calls',0)} calls; cumulative "
      f"${api.get('cumulative_all_runs_usd',0):.5f}.")
    A("")
    A("## 8. Known limitations")
    A("")
    A("1. Consistency between levels is not accuracy; no reference matches exist.")
    A("2. The objectives are largely conceptual, capping achievable task credit.")
    A("3. GWA and descendant-task evidence overlap conceptually even after "
      "ID-level de-duplication.")
    A("4. Only the same 10 SOCs are judged — retrieval is not retested.")
    A("5. Program identity remains unverified (three same-titled COCI records).")
    A("")
    path = os.path.join(REPORTS, "round_002_methodology.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())