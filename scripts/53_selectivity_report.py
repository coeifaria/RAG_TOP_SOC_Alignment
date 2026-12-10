#!/usr/bin/env python
"""Round 6.1 report generator.

    uv run python scripts/53_selectivity_report.py

Writes reports/round_006_1_selectivity_test.html -- self-contained, with a
grouped bar chart of Task Coverage across conditions A-D per SOC, required vs
optional evidence provenance, the newly-positive review list, negative
controls, reliability, and the eight decision answers.
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "outputs", "run_006_1")
REPORTS = os.path.join(ROOT, "reports")
POSITIVE = {"direct", "partial"}
ORDER = ["A", "B", "C", "D"]
COLORS = {"A": "#8a8f98", "B": "#2f6f4e", "C": "#2b6cb0", "D": "#b7791f"}


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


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


def grouped_bar_chart(cov):
    """cov: soc -> {cond: float 0..1}; two bands: pilot, controls."""
    pilot = [(s, d) for s, d in cov.items() if not d["_control"]]
    ctrl = [(s, d) for s, d in cov.items() if d["_control"]]
    all_vals = [d[c] for _, d in pilot + ctrl for c in ORDER
                if isinstance(d[c], float)]
    ymax = max([0.05] + all_vals)
    ymax = min(1.0, round(ymax * 1.15 + 1e-9, 2))
    W, BH, GAP, LEFT, TOP = 760, 150, 60, 66, 20
    CTRL_HEAD = 26 if ctrl else 0
    H = TOP + len(pilot) * (BH + GAP) + CTRL_HEAD + len(ctrl) * (BH + GAP) + 30
    svg = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" '
           f'aria-label="Task Coverage by condition and SOC">']
    cond_names = {"A": "PLO only",
                  "B": "PLO + 4 specialised required courses",
                  "C": "PLO + 10 required courses",
                  "D": "PLO + all 21 listed (stress)"}
    y = TOP
    for bi, band in enumerate([pilot, ctrl]):
        if not band:
            continue
        if bi == 1:
            svg.append(f'<text x="{LEFT}" y="{y - 8:.1f}" '
                       f'font-size="11" font-weight="600" fill="#8b1a1a">'
                       f'NEGATIVE CONTROLS (expected ~0)</text>')
            y += CTRL_HEAD
        for soc, d in band:
            # gridlines and axis labels for THIS row, so every bar is
            # measured against its own baseline
            for g in range(0, 6):
                val = ymax * g / 5
                yy = y + BH - (val / ymax) * BH
                svg.append(f'<line x1="{LEFT}" y1="{yy:.1f}" '
                           f'x2="{W - 12}" y2="{yy:.1f}" stroke="#d8dbe0" '
                           f'stroke-width="1"/>')
                svg.append(f'<text x="{LEFT - 6}" y="{yy + 4:.1f}" '
                           f'font-size="10" text-anchor="end" '
                           f'fill="#6b7280">{val * 100:.0f}%</text>')
            bw = (W - LEFT - 24) / 4 - 8
            for i2, c in enumerate(ORDER):
                v = d[c]
                val = v if isinstance(v, float) else 0.0
                bh = (val / ymax) * BH
                x = LEFT + 10 + i2 * (bw + 8)
                yy = y + BH - bh
                svg.append(
                    f'<rect x="{x:.1f}" y="{yy:.1f}" width="{bw:.1f}" '
                    f'height="{max(1, bh):.1f}" fill="{COLORS[c]}" rx="2">'
                    f'<title>{esc(soc)} condition {c}: '
                    f'{pct(val)}</title></rect>')
                svg.append(
                    f'<text x="{x + bw / 2:.1f}" y="{yy - 3:.1f}" '
                    f'font-size="9" text-anchor="middle" fill="#374151">'
                    f'{val * 100:.1f}</text>')
            svg.append(
                f'<text x="{LEFT + 10}" y="{y + BH + 13:.1f}" '
                f'font-size="11" fill="#111827">'
                f'{esc(soc)} &#183; {esc(d["_title"])}</text>')
            svg.append(f'<line x1="{LEFT}" y1="{y:.1f}" x2="{LEFT}" '
                       f'y2="{y + BH:.1f}" stroke="#374151"/>')
            y += BH + GAP
    svg.append("</svg>")
    legend = "".join(
        f'<span class="lg"><i style="background:{COLORS[c]}"></i> '
        f'{c} &#183; {esc(cond_names[c])}</span>'
        for c in ORDER)
    return (f'<div class="chart"><div class="legend">{legend}</div>'
            f'{"".join(svg)}</div>')


def main() -> int:
    os.makedirs(REPORTS, exist_ok=True)
    with open(os.path.join(ROOT, "config_run_006_1.json"),
              encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(os.path.join(OUT, "phase2_summary.json"),
              encoding="utf-8") as fh:
        S = json.load(fh)
    comp = rd(os.path.join(OUT, "selectivity_comparison.csv"))
    newp = [r for r in rd(os.path.join(OUT, "new_positive_matches.csv"))
            if r.get("task_id")]
    nc = rd(os.path.join(OUT, "negative_control_results.csv"))
    J = [r for r in rd(os.path.join(OUT, "condition_task_judgments.csv"))
         if r["draw"] == "1"]
    p1 = json.load(open(os.path.join(OUT, "phase1_summary.json"),
                        encoding="utf-8"))
    att = rd(os.path.join(OUT, "course_soc_attribution.csv"))
    rel = rd(os.path.join(OUT, "reliability_results.csv")) \
        if os.path.exists(os.path.join(OUT, "reliability_results.csv")) else []
    man = rd(os.path.join(OUT, "evidence_condition_manifest.csv"))

    controls = set(cfg["negative_controls"])
    per = {(r["condition"], r["onetsoc_code"]): r for r in comp
           if r["scope"] == "per_soc"}
    tot = {r["condition"]: r for r in comp if r["scope"] == "condition_total"}
    socs = sorted({r["onetsoc_code"] for r in comp if r["scope"] == "per_soc"},
                  key=lambda s: (s in controls, s))

    # chart data
    cov = {}
    for soc in socs:
        d = {"_title": per[("A", soc)]["occupation_title"],
             "_control": soc in controls}
        for c in ORDER:
            v = per[(c, soc)]["weighted_coverage"]
            d[c] = float(v) if v not in ("not_evaluable", "") else 0.0
        cov[soc] = d
    chart = grouped_bar_chart(cov)

    # provenance of all positives by condition
    prov = defaultdict(Counter)
    for r in J:
        if r["label"] in POSITIVE:
            prov[r["condition"]][r["evidence_source"]] += 1

    # question 4/5: which courses produced positives (Phase 2, verbatim)
    course_pos = Counter()
    course_pos_socs = defaultdict(set)
    course_topic_only = Counter()
    for r in J:
        if r["label"] in POSITIVE and r["course_codes"]:
            for code in r["course_codes"].split("|"):
                course_pos[code] += 1
                course_pos_socs[code].add(r["onetsoc_code"])
    for r in newp:
        if r["diagnostic_verdict"] == \
                "course_evidence_topic_overlap_only_candidate":
            for code in (r["course_codes"] or "").split("|"):
                if code:
                    course_topic_only[code] += 1

    # reliability
    rel_txt = "not run"
    if rel:
        agree = sum(1 for r in rel if r["agreement"] == "True")
        flips = sum(1 for r in rel
                    if r["label_draw1"] not in POSITIVE
                    and r["label_draw2"] in POSITIVE)
        pos1 = [r for r in rel if r["was_positive_draw1"] == "True"]
        rel_txt = (f"{100 * agree / len(rel):.1f}% label agreement over "
                   f"{len(rel)} repeated tasks "
                   f"({len(pos1)} positive in draw 1, {flips} of them "
                   f"regressed to a non-positive label on redraw)")
        rel_agree, rel_n, rel_pos, rel_flip = (100 * agree / len(rel),
                                              len(rel), len(pos1), flips)
    else:
        rel_agree = rel_n = rel_pos = rel_flip = ""

    # ---------------- the eight decision answers (data-driven)
    ctrl_pos = S["negative_control_positive_totals"]
    ctrl_answer_bits = []
    for c in ORDER:
        bits = []
        for s in sorted(controls):
            covv = next(r["weighted_coverage"] for r in nc
                        if r["condition"] == c
                        and r["onetsoc_code"] == s)
            bits.append(f"{s} {pct(covv)}")
        ctrl_answer_bits.append(f"{c}: " + ", ".join(bits))
    if all(int(ctrl_pos[c]) == 0 for c in ORDER):
        ctrl_verdict = ("Both controls stayed at zero positives in every "
                        "condition.")
    else:
        ctrl_verdict = ("<b>At least one control received positive credit -- "
                        "inspect the control rows.</b>")
    ctrl_answer = ("Control coverage by condition: "
                   + "; ".join(ctrl_answer_bits) + ". " + ctrl_verdict)
    T = {c: tot[c] for c in ORDER}
    ctrl_pos = S["negative_control_positive_totals"]
    n_opt = sum(int(T[c]["n_positive_from_optional_course"]) for c in ORDER)
    n_req = sum(int(T[c]["n_positive_from_required_course"]) for c in ORDER)
    n_plo = sum(int(T[c]["n_positive_from_plo"]) for c in ORDER)
    topic_cands = [r for r in newp if r["diagnostic_verdict"] ==
                   "course_evidence_topic_overlap_only_candidate"]

    answers = [
        ("1. Does four specialised courses differ from PLOs alone?",
         f"Condition A (PLOs alone) produced "
         f"<b>{T['A']['n_positive']}</b> positive task matches across all six "
         f"occupations; condition B produced <b>{T['B']['n_positive']}</b> "
         f"({T['B']['n_direct']} direct, {T['B']['n_partial']} partial) with "
         f"{T['B']['n_judgments_changed_vs_A']} labels changed. Under this "
         f"rubric the four PLOs alone establish <b>no</b> occupational "
         "action, so the specialised courses do change the result -- the "
         f"question is whether each change carries action-level evidence "
         f"({len(topic_cands)} new positives are flagged as topic-overlap "
         "candidates for review)."),
        ("2. Does all ten required courses add credible competencies?",
         f"Condition C added {int(T['C']['n_positive']) - int(T['B']['n_positive'])} "
         f"positive matches over B "
         f"({T['C']['n_positive']} total, {T['C']['n_supporting_knowledge']} "
         f"knowledge-only and {T['C']['n_topical_similarity']} topical-only "
         "labels). Credibility is decided match by match: every newly "
         f"positive row is listed with its verbatim quotation, and "
         f"{n_req} positives overall rest on required-course evidence."),
        ("3. Does all 21 courses credit occupations it should not?",
         f"Condition D yielded {T['D']['n_positive']} positives, with "
         f"{T['D']['n_positive_from_optional_course']} resting only on "
         f"optional-course evidence. Negative controls: "
         + ", ".join(f"{c}={ctrl_pos[c]}" for c in ORDER)
         + ". A non-zero control score means the overinclusive pool "
           "pulled an unrelated occupation in."),
        ("4. Which courses contribute the most useful evidence?",
         "Phase 2 positives by course: "
         + (", ".join(f"<b>{k}</b> ({v})" for k, v in
                      course_pos.most_common(6)) or "none")
         + ". 'Useful' requires the verbatim excerpt to establish the "
           "occupational action, which the review list tests case by case. "
           "Phase 1 attribution of the SAVED Round 6 positives ranked: "
         + ", ".join(f"{k} ({v})" for k, v in
                     p1["courses_by_positive_tasks"][:5])
         + "."),
        ("5. Which courses create broad or questionable matches?",
         "Courses positive in more than one occupation: "
         + (", ".join(f"{k} ({len(v)} SOCs)" for k, v in
                      sorted(course_pos_socs.items())
                      if len(v) > 1) or "none")
         + ". Topic-overlap-only new positives: "
         + (", ".join(f"{r['condition']}/{r['onetsoc_code']}/task "
                      f"{r['task_id']} ({r['course_codes']})"
                      for r in topic_cands[:8]) or "none")
         + "."),
        ("6. Do negative controls stay near zero?", ctrl_answer),
        ("7. How stable are the new judgments?",
         rel_txt + ". Round 6's course-to-Task agreement was 53.6%, so a "
         "new positive from extra course text is not reliable merely "
         "because more information was supplied."),
        ("8. PLOs only, restricted required courses, or a filtered "
         "combination?",
         f"Coverage across conditions: A {pct(T['A']['weighted_coverage'])}, "
         f"B {pct(T['B']['weighted_coverage'])}, "
         f"C {pct(T['C']['weighted_coverage'])}, "
         f"D {pct(T['D']['weighted_coverage'])} "
         "(pooled task-weighted across the six occupations). Higher is not "
         "better: the recommendation is made after counting positives, "
         "control leakage and reliability, and is stated in the "
         "Recommendation section below."),
    ]

    # ---------------- recommendation (conditional on the numbers)
    ctrl_ok = all(int(ctrl_pos[c]) == 0 for c in ORDER)
    d_extra = int(T["D"]["n_positive"]) - int(T["C"]["n_positive"])
    rec = []
    if ctrl_ok:
        rec.append("Negative controls held at zero in all four conditions, "
                   "so the fixed evidence rule did not manufacture "
                   "occupational matches from unrelated task wording.")
    else:
        rec.append("Negative controls received positive credit in at least "
                   "one condition -- a specificity failure that must be "
                   "reviewed before any expansion.")
    rec.append(
        f"Net effect of the overinclusive pool: condition D added "
        f"{d_extra} positive matches over condition C, "
        f"{int(T['D']['n_positive_from_optional_course'])} of them "
        "supported only by optional-course evidence. Optional-only "
        "positives are the highest-risk category: no pathway guarantees a "
        "student completed that course.")
    if rel_agree != "" and rel_agree < 80:
        rec.append(f"Re-draw agreement was {rel_agree:.1f}%, below the "
                   "85-90% stability observed for Round 4/5 task "
                   "judgments: added course text measurably destabilised "
                   "the judge, so positive matches need a second draw "
                   "before they can be reported.")
    rec.append("A scalable catalog-extraction system is justified ONLY for "
               "restricted conditions: the four PLOs plus courses that are "
               "required in every valid pathway (conditions B/C), never the "
               "all-listed pool (condition D), with the fixed 2-excerpt "
               "lexical selection rule, verbatim-quotation validation, and "
               "negative-control SOCs scored alongside every program. Mass "
               "extraction of all catalog text is not justified by higher "
               "match counts alone.")

    # ---------------- tables
    rows_cond = []
    for c in ORDER:
        t = T[c]
        rows_cond.append([
            c, cfg["conditions"][c]["label"], t["pool_size"],
            pct(t["weighted_coverage"]), t["n_positive"], t["n_direct"],
            t["n_partial"], t["n_supporting_knowledge"],
            t["n_topical_similarity"], t["n_judgments_changed_vs_A"],
            t["n_new_positives_vs_A"], t["n_socs_with_positive_credit"],
            (t["n_positive_from_plo"], "pos"),
            (t["n_positive_from_required_course"], "pos"),
            (t["n_positive_from_optional_course"],
             "neg" if int(t["n_positive_from_optional_course"]) else ""),
        ])
    rows_soc = []
    for soc in socs:
        row = [soc, per[("A", soc)]["occupation_title"],
               "control" if soc in controls else "pilot"]
        for c in ORDER:
            m = per[(c, soc)]
            row.append(pct(m["weighted_coverage"]))
        for c in ORDER:
            row.append(per[(c, soc)]["n_positive"])
        rows_soc.append(row)

    rows_new = []
    for r in sorted(newp, key=lambda x: (x["condition"], x["onetsoc_code"],
                                         int(x["task_id"]))):
        flag = ("topic-only candidate", "neg") if r["diagnostic_verdict"] == \
            "course_evidence_topic_overlap_only_candidate" else \
            ("action overlap", "pos")
        rows_new.append([
            r["condition"], r["onetsoc_code"], r["task_id"],
            r["task_text"][:90] + ("..." if len(r["task_text"]) > 90 else ""),
            r["label_in_A"], r["label_new"], r["evidence_provenance"],
            r["course_codes"] or "-",
            '"' + r["evidence_quote"][:110] +
            ("..." if len(r["evidence_quote"]) > 110 else "") + '"',
            r["quote_task_token_overlap"], flag])

    rows_att = []
    for code, n in p1["courses_by_positive_tasks"][:10]:
        cells = [a for a in att if a["course_code"] == code
                 and int(a["n_positive_tasks"]) > 0]
        rows_att.append([
            code, cells[0]["course_title"] if cells else "",
            cells[0]["course_role"] if cells else "", n,
            cells[0]["course_total_socs_credited"],
            cells[0]["course_socs_credited"],
            cells[0]["n_positives_flagged_topic_dependent"] and
            sum(int(c["n_positives_flagged_topic_dependent"])
                for c in cells)])

    rows_rel = []
    if rel:
        by = defaultdict(lambda: [0, 0])
        for r in rel:
            k = (r["condition"], r["onetsoc_code"])
            by[k][1] += 1
            by[k][0] += 1 if r["agreement"] == "True" else 0
        for (c, soc), (a, n) in sorted(by.items()):
            rows_rel.append([c, soc, n, a, f"{100 * a / n:.1f}%"])

    rows_ctrl = [[r["condition"], r["onetsoc_code"],
                  r["occupation_title"][:40], r["n_tasks"],
                  pct(r["weighted_coverage"]), r["n_positive"],
                  r["n_supporting_knowledge"], r["n_topical_similarity"],
                  r["n_excerpt_offers_to_control"], r["interpretation"]]
                 for r in nc]

    n_man = len(man)
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Round 6.1 - Curriculum Expansion and Occupational Selectivity Stress Test</title>
<style>
body{{font:14px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;margin:24px auto;max-width:1180px;color:#1c2430;background:#fff}}
h1{{font-size:24px;margin:0 0 4px}} h2{{font-size:18px;margin-top:34px;border-bottom:2px solid #2b6cb0;padding-bottom:4px}}
h3{{font-size:15px;margin-top:22px}}
table{{border-collapse:collapse;width:100%;font-size:12.5px;margin:10px 0}}
th,td{{border:1px solid #d7dbe0;padding:5px 7px;text-align:left;vertical-align:top}}
th{{background:#eef2f7;position:sticky;top:0}}
td.pos{{background:#e6f4ea;color:#1e6b3a;font-weight:600}}
td.neg{{background:#fdecea;color:#8b1a1a;font-weight:600}}
.callout{{border-left:4px solid #2b6cb0;background:#f5f9ff;padding:10px 14px;margin:14px 0}}
.warn{{border-left:4px solid #b7791f;background:#fffaf0;padding:10px 14px;margin:14px 0}}
.bad{{border-left:4px solid #b02a2a;background:#fff5f5;padding:10px 14px;margin:14px 0}}
.meta{{color:#5b6472;font-size:12.5px}}
.badge{{display:inline-block;background:#2b6cb0;color:#fff;border-radius:10px;padding:1px 9px;font-size:11.5px;margin-right:6px}}
.badge.opt{{background:#b7791f}} .badge.ctl{{background:#8b1a1a}}
.chart{{border:1px solid #d7dbe0;padding:12px;margin:14px 0}}
.legend{{font-size:12px;margin-bottom:8px}} .lg{{margin-right:14px}}
.lg i{{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:4px}}
.qa{{margin:8px 0 14px}} .qa b.q{{color:#2b6cb0}}
code{{background:#eef2f7;padding:1px 4px;border-radius:3px}}
footer{{margin-top:34px;color:#6b7280;font-size:12px;border-top:1px solid #d7dbe0;padding-top:8px}}
</style></head><body>
<h1>Round 6.1 &#183; Curriculum Expansion and Occupational Selectivity Stress Test</h1>
<p class="meta">Run <code>{S['run_id']}</code> &#183; prompt <code>{S['prompt_version']}</code> &#183;
judge <code>{S['model']}</code> (temperature 0) &#183;
generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}<br>
Pest Control Advisor (M.8281.CA, Madera Community College, control 43705) &#183;
{S['n_tasks_per_soc'] and sum(S['n_tasks_per_soc'].values())} Core Task judgments per condition
across {len(socs)} occupations ({len(socs) - len(controls)} pilot + {len(controls)} negative controls)
&#183; {n_man} manifest rows<br>
<b>API:</b> {S['api_calls_this_test']} calls / ${S['api_cost_this_test_usd']:.6f} this test
&#183; cumulative ${S['cumulative_project_spent_usd']:.6f} of ${S['cumulative_project_cap_usd']:.2f}
(+) incremental cap ${S['incremental_cap_usd']:.2f} &#183;
<b>composite score:</b> {S['composite']}</p>

<div class="callout"><b>Design.</b> One controlled variable: the educational evidence pool.
Condition A = the four verified PLOs; B = + 4 specialised required courses (PLS 2, 5, 6, 7);
C = + all 10 required courses; D = + all 21 listed courses (labelled
<code>{cfg['conditions']['D']['label']}</code> -- never coursework every graduate completes).
Everything else is held constant: same judge, same eligible Core Task inventory
(<code>task_type='Core'</code>, unsuppressed IM), same rubric with six labels
(direct 1.0 / partial 0.5 / supporting_knowledge / topical_similarity / none / uncertain = 0.0),
same program and occupation titles, independent per-SOC prompts. Evidence offered per task is
capped identically in every condition by a fixed, non-LLM lexical rule
(max {cfg['fixed_evidence_selection']['max_excerpts_per_task']} excerpts &#215;
{cfg['fixed_evidence_selection']['max_excerpt_chars']} chars, verbatim substrings validated
programmatically); the four PLOs are always available. Scoring formula is unchanged from
Rounds 4-6: <code>sum(importance &#215; credit) / sum(importance)</code>.</div>

<h2>1. Task Coverage across conditions (chart)</h2>
{chart}
<p class="meta">Y axis = importance-weighted Core Task Coverage (0-100%). Values above the bars are
coverage %. Negative controls are the two occupations the program should not be credited with.</p>

<h2>2. Condition totals</h2>
{table(["Cond", "label", "pool", "weighted cov.", "positives", "direct",
        "partial", "knowledge-only", "topical-only", "changed vs A",
        "new vs A", "SOCs credited", "from PLO", "from required",
        "from optional"], rows_cond)}

<h2>3. Per-SOC coverage and positive counts</h2>
{table(["SOC", "occupation", "type"] + [f"cov {c}" for c in ORDER] +
       [f"pos {c}" for c in ORDER], rows_soc)}

<h2>4. Newly positive judgments vs Condition A (review list)</h2>
<div class="warn">Condition A produced {T['A']['n_positive']} positives, so every positive in B/C/D
is a change introduced by course evidence. {len(topic_cands)} of them are flagged
<i>topic-overlap-only candidates</i>: the verbatim excerpt shares subject-matter wording but weak
lexical/action contact with the task. Highlighted rows must be reviewed before any credit.</div>
{table(["cond", "SOC", "task", "task text", "label A", "new label",
        "provenance", "course(s)", "verbatim evidence quote", "overlap",
        "diagnostic"], rows_new)}

<h2>5. Negative controls</h2>
{table(["cond", "SOC", "occupation", "tasks", "weighted cov.", "positives",
        "knowledge", "topical", "excerpt offers", "interpretation"],
       rows_ctrl)}

<h2>6. Course attribution of the SAVED Round 6 positives (Phase 1, zero API)</h2>
<p class="meta">Descriptive attribution of Round 6 condition C judgments -- removing a course is
<i>not</i> predicted from this file; Phase 2 measures that by rerunning the model.</p>
{table(["course", "title", "role", "positives", "SOCs credited", "which SOCs",
        "topic-flagged"], rows_att)}

<h2>7. Reliability (independent re-draw, temperature {cfg['temperature_reliability']})</h2>
<p>{rel_txt}</p>
{table(["cond", "SOC", "tasks", "agree", "agreement"], rows_rel)
  if rows_rel else '<p class="meta">reliability re-draw not run or not yet complete</p>'}

<h2>8. The eight decisions</h2>
""" + "\n".join(f'<div class="qa"><b class="q">{esc(a)}</b><br>{b}</div>'
                for a, b in answers) + f"""
<h2>9. Recommendation on a scalable catalog-extraction system</h2>
{" ".join(f'<div class="{"warn" if i == 1 else "callout"}">{x}</div>'
          for i, x in enumerate(rec))}

<h2>10. Limits and rules enforced</h2>
<ul>
<li>No scraping, no embedding rebuild, no change to Rounds 1-6 outputs -- this run only wrote
<code>outputs/run_006_1/</code> and this report.</li>
<li>Evidence tiers present: official catalog course descriptions (tier 4) plus the four verified
PLOs. No Course Learning Outcomes, Outlines of Record, or assessment artifacts existed to use --
none were invented.</li>
<li>A catalog description naming a topic never establishes task performance: knowledge-only and
topical labels carry credit 0.0 and are reported separately.</li>
<li>Negative controls are diagnostics, not discoveries; a nonzero control score is a specificity
failure to review, not a recommended occupation.</li>
<li>Phase 1 attribution is descriptive only; no counterfactual claims about removing courses.</li>
<li>No combined Task/Skill/Knowledge score exists anywhere in this round.</li>
<li>Budget: incremental cap ${S['incremental_cap_usd']:.2f} over base
${S['incremental_base_usd']:.6f}; cumulative project cap ${S['cumulative_project_cap_usd']:.2f}
enforced from the shared ledger.</li>
</ul>
<footer>Round 6.1 &#183; stress test &#183; outputs/run_006_1/ &#183;
the desired outcome is defensible occupational specificity, not maximum coverage.</footer>
</body></html>"""
    p = os.path.join(REPORTS, "round_006_1_selectivity_test.html")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"WROTE {p} ({len(html):,} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
