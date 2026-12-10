# Research state after Round 6.3

Status: **Rounds 1, 2, 4, 5, 6, 6.1, 6.2 and 6.3 executed; Round 3 never ran.**
Experiments ran 2026-10-23 (Rounds 1/2/4) and 2026-10-28 (Rounds 5 and 6).
All results re-verified against saved artifacts (see §Verification).

## Research objective

Map California community college COCI programs to O*NET-SOC occupations using
program learning objectives, embeddings, occupation-specific tasks, and
LLM-based evidence evaluation.

The current program under test is **Pest Control Advisor — Certificate of
Achievement, major `M.8281.CA`**, with four verified learning objectives
(`pca_m8281ca_lo01`–`lo04`).

> Coverage percentages are **not** measured graduate competency or occupational
> readiness. They describe how much of an occupation's documented task set the
> program's written objectives can be shown to support.

## Methodological evolution

| Round | What changed |
|---|---|
| **1 — initial matching** | Voyage embeddings retrieved candidate SOCs from the four objectives. An LLM judged Core Tasks and GWAs **separately**, as two flat lists, under independent and grouped conditions. The grouped condition showed clear **order sensitivity** (mean \|Δ\| 1.70 when candidate order was reversed), so all later rounds use independent per-SOC sessions only. |
| **2 — hierarchical O*NET matching** | GWA → IWA → DWA → Task connected through official O*NET relationships (`tasks_to_dwas`, `gwas_to_iwas_to_dwas`, `gwas_to_iwas`). All **174 eligible Core Tasks** across the ten SOCs had complete hierarchy mappings (0 join disagreements); 22 tasks had multiple DWA paths and were cross-referenced but **judged once**. Task and GWA coverage remained separate components of a pooled score, with a hierarchy-constrained sensitivity variant. |
| **3 — not executed** | A stricter competency rubric was proposed for Round 3 but was **incorporated directly into Round 4**. No Round 3 artifacts exist anywhere in this repository; do not cite Round 3 results. |
| **4 — task-centered occupational alignment** | **GWA credit removed from the primary metric.** O*NET Core Tasks are the only numerical coverage units; DWAs/IWAs/GWAs retained as interpretive context only. Three conditions: **A** = tasks + DWAs, **B** = A + full SOC description (the task-alignment **baseline**), **C** = B's judgments + Work Context (descriptive only). Importance-weighted Task Coverage added. Every positive match must cite a **verbatim learning-objective phrase**, plus principal action, supported competency and missing competency. |
| **5 — Tasks + Skills + Knowledge, separately** | Round 4 Condition B task numbers **read unchanged**; new independent denominators for O*NET **Skills** (essential `2.A.*` + transferable `2.B.*`, 35/SOC) and **Knowledge** (`2.C.*`, 32–33/SOC) judged in two separate per-SOC prompts. Importance (`IM` ≥ 3.0) weights the new percentages; Level (`LV`, 0–7) stays descriptive. Official `*_skills_to_work_activities` tables supply element→GWA→DWA→task paths as **context only**; O*NET 31.0 has no knowledge→work-activity table. **No composite score** (`composite = not_computed`). |
| **6 — DWA granularity + course-level evidence (2026-10-28)** | Two factors varied independently: evidence source (4 PLOs vs verified course records) and matching target (unique occupation DWAs vs Core Tasks). Conditions **A** = PLO→DWA, **B** = course→DWA, **C** = course→Task, **R4** = PLO→Task (read-only baseline). 150 unique (SOC, DWA) evaluation units deduplicated from 198 official links (22 multi-DWA tasks, 26 DWA ids in >1 SOC), each judged **once per condition**; no credit ever transfers between a DWA and its linked tasks; O*NET publishes no native DWA importance, so unweighted DWA alignment is primary and a task-derived weight is a labelled sensitivity measure only. Program identity resolved to **Madera 43705**; course evidence = 21 official catalog descriptions (tier 4) with tiers 1–3 and Course Outlines of Record recorded as unavailable. **No composite score.** |
| **6.1 — Curriculum-expansion selectivity stress test** (`run_006_1`, 2026-10-28). Same six SOCs (4 pilot + Accountants and Software Developers as negative controls), same eligible Core Tasks, same judge, same scoring formula, **six-label rubric** (direct 1.0 / partial 0.5 carry credit; knowledge-only, topical, none, uncertain = 0.0), four evidence conditions (A = 4 PLOs, B = +4 specialised required courses, C = +10 required, D = all 21 listed = `stress_test_all_listed_courses`) with per-task evidence capped identically by a fixed non-LLM lexical rule (max 2 excerpts × 500 chars, verbatim-validated) and the four PLOs always available. $0.15 incremental cap, no scraping, no embedding rebuild, Rounds 1–6 untouched. |
| **6.2 — Positive-control validation + rubric calibration** (`run_006_2`, 2026-10-29). Second program: **Environmental Horticulture Certificate** (M.1061.CA, COCI **39858**, 7 action-worded PLOs from catalog pp. 154–155; the adjacent A.S. M.1061.AS / COCI 39794 with 8 outcomes and a 28-unit agriculture core was structurally excluded — its only extra outcome is plant propagation). Same 157 eligible Core Tasks for both programs; two rubrics (A1/B1 = strict Round 6.1 rubric **byte-for-byte**, A2/B2 = calibrated action-based rubric separating *documented intended competency* from *individual workplace performance*); **PLOs only** in the primary experiment, with a separately reported course condition (A3) and synthetic checks (SYN); 10 occupations incl. 2 distant negative controls; $0.30 incremental cap. |

| **Turnkey program pipeline (2026-11-02)** | The Round 1–6.3 method becomes a *one-program command chain*: `70_build_program_picker.py` builds a browser filter over all **3,135 COCI programs** (college / TOP / title / award + per-program PLO-source availability: 456 PLOs extractable now, 403 title-found, 386 catalog-on-disk, 1,890 no local catalog); `71_program_profile.py` parses one transcript block into a verified profile (11 structural checks, boundary by own major code); `72_program_retrieve.py` re-runs Round 1 retrieval generalised from four objectives to N and adds the two standing negative controls **by protocol, not by retrieval**; `65_round63_evaluate.py` gains `--config/--plos/--inventory/--out` so the Round 6.3 two-stage rubric runs on any program; `73_program_report.py` computes weighted Task Coverage, evidence, controls and manifest; `74_program_reliability.py` measures draw-to-draw stability. First execution: **Clovis Health Care Administration A.S.** |
| **6.3 — Occupational action–object–context validation** (`run_006_3`, 2026-10-29). Corrects the cross-domain partial-credit leakage found in Round 6.2 with a **two-stage** process (Stage 1 extracts task action/object/purpose + essential requirements with ids/kinds and the PLO's action/object/context/verbatim quote, no credit; Stage 2 fills an alignment matrix) and a **deterministic validator** (`apply_validation`) that downgrades any positive whose structure shows generic/cross-domain analogy to `uncertain`, credit 0.0, `stage_conflict_routed_to_review` — no occupation exclusion lists, no hard-coded expected labels. Focused sample first (74 judgments, 16 pairs), then the full 157-task inventory × both programs; independent adjudication (128 rows), reliability re-draws (64 rows) and a 36-pair synthetic counterfactual test. $0.20 incremental cap. |
## Prompt-input audit (Round 4)

The audit rebuilt the actual API payloads from the original builders with no
API call and substring-tested them
(`outputs/run_004/prompt_input_audit.json`, sample packets alongside it):

- **Rounds 1 and 2 already included the full official SOC description.**
  Earlier assumptions that they omitted it are wrong — do not repeat them.
- DWA/IWA text appeared only from Round 2; Round 1 had GWA text only.
- Work Context appeared in neither earlier round (Round 4 Condition C only).
- No credentials and no course titles ever entered a payload.

## Round 4 results — importance-weighted Task Coverage (Condition B baseline)

| SOC | Occupation | Round 4 Task Coverage |
|---|---|---:|
| 19-1013.00 | Soil and Plant Scientists | 21.3% |
| 37-2021.00 | Pest Control Workers | 21.0% |
| 17-2021.00 | Agricultural Engineers | 16.8% |
| 19-1031.00 | Conservation Scientists | 14.3% |
| 45-2092.00 | Farmworkers and Laborers | 12.3% |
| 19-4012.01 | Precision Agriculture Technicians | 11.2% |
| 37-1012.00 | Landscaping/Groundskeeping Supervisors | 10.9% |
| 45-1011.00 | Farming/Fishing/Forestry Supervisors | 9.4% |
| 45-2091.00 | Agricultural Equipment Operators | 6.4% |
| 37-3012.00 | Pesticide Handlers and Applicators | 5.0% |

Verified against `outputs/run_004/round_004_soc_alignment.csv` (rank order and
values match exactly). Unweighted coverage and Program Objective Alignment are
in the same file; Condition A/B/C LLM scores are in
`outputs/run_004/condition_scores.csv`.

Supporting evidence: 44 of 174 tasks were positive (1 `direct`, 43 `partial`,
130 `none`). Program Objective Alignment ranges 12.5%–62.5%.

## Round 5 results — Task / Skill / Knowledge, three separate percentages

Denominators: eligible Core Tasks (unchanged), skill elements with
`IM ≥ 3.0` (of 35 rated per SOC), knowledge elements with `IM ≥ 3.0` (of
32–33 rated). `n/a` = empty important-element denominator → `not_evaluable`,
never 0%.

| SOC | Task coverage (R4 B) | Skill alignment (w) | Knowledge alignment (w) | important skill/know elements | score T/S/K | rank task / skill / knowledge |
|---|---:|---:|---:|---:|---|---|
| 45-2092.00 Farmworkers | 12.3% | 25.0% | n/a | 2 / 0 | 2 / 2 / 3 | 5 / 1 / n/a |
| 19-1013.00 Soil & Plant Scientists | 21.3% | 16.8% | 9.7% | 19 / 12 | 3 / 2.5 / 4 | 1 / 3 / 6 |
| 19-1031.00 Conservation Scientists | 14.3% | 15.9% | 19.8% | 19 / 13 | 3 / 2.0 / 4 | 4 / 4 / 2 |
| 37-3012.00 Pesticide Handlers | 5.0% | 0.0% | 13.8% | 2 / 12 | 1 / 3 / 4 | 10 / 9 / 4 |
| 37-2021.00 Pest Control Workers | 21.0% | 11.6% | 33.4% | 18 / 6 | 2 / 2.5 / 3 | 2 / 6 / 1 |
| 37-1012.00 Landscaping Supervisors | 10.9% | 8.0% | 3.9% | 20 / 12 | 2 / 2 / 2 | 7 / 7 / 8 |
| 19-4012.01 Precision Agriculture Techs | 11.2% | 17.1% | 12.2% | 15 / 13 | 2 / 2 / 4 | 6 / 2 / 5 |
| 45-2091.00 Agricultural Equipment Operators | 6.4% | 0.0% | 0.0% | 7 / 1 | 1 / 0.8 / 2 | 9 / 10 / 9 |
| 17-2021.00 Agricultural Engineers | 16.8% | 13.8% | 8.9% | 20 / 17 | 1.5 / 2 / 2 | 3 / 5 / 7 |
| 45-1011.00 Farming/Fishing/Forestry Supervisors | 9.4% | 6.9% | 16.3% | 22 / 9 | 2 / 2 / 4 | 8 / 8 / 3 |

Verified against `outputs/run_005/round_005_soc_alignment.csv`; the task
column is byte-identical to `outputs/run_004/round_004_soc_alignment.csv`
(tested). **No composite score exists** — the three rankings disagree
materially (e.g. 37-2021.00 is task #2 and knowledge #1 but skill #6;
45-2092.00 is skill #1 with a `not_evaluable` knowledge panel; 37-3012.00 is
task #10 but knowledge #4).

Evidence: 679 element judgments (350 skill + 329 knowledge; one knowledge
element excluded because `recommend_suppress='Y'`). Positives — **skill 44**
(0 `direct`, 44 `partial`, all citing `lo03` IPM wording) and **knowledge 61**
(3 `direct`, 58 `partial`, spread over `lo01` 10, `lo02` 22, `lo03` 26,
`lo04` 4). Among positive knowledge matches **0 of 61** were flagged
`establishes_task_performance = true`, versus 5 of 44 for skills — the judge
itself kept knowledge support separate from task performance. All 44 skill
positives sit on elements that have an official O*NET
Skills→Work-Activities link; 2,320 official element→GWA context rows were
exported (knowledge has no such table in O*NET 31.0).

Reliability re-draws (same two SOCs as Round 4, temperature 0.3, identical
inputs): skill label agreement **100.0%** (70 items), knowledge **95.4%**
(65 items); component scores identical for skill, one SOC moved 3 → 4 for
knowledge. Manual review: 85-row worklist in
`outputs/run_005/manual_review_worklist.csv`.

## Round 6 results — four conditions (evidence source × matching target)

| SOC | R4 PLO→Task (w) | A PLO→DWA | B course→DWA | C course→Task (w) | pos A/B/C |
|---|---:|---:|---:|---:|---:|
| 45-2092.00 Farmworkers | 12.3% | 0.0% | 8.3% | 21.1% | 0/2/5 |
| 19-1013.00 Soil & Plant Scientists | 21.3% | 0.0% | 0.0% | 15.7% | 0/0/6 |
| 19-1031.00 Conservation Scientists | 14.3% | 0.0% | 2.1% | 9.1% | 0/1/5 |
| 37-3012.00 Pesticide Handlers | 5.0% | 0.0% | 11.1% | 10.2% | 0/2/2 |
| 37-2021.00 Pest Control Workers | 21.0% | 0.0% | 5.6% | 16.8% | 0/1/3 |
| 37-1012.00 Landscaping Supervisors | 10.9% | 0.0% | 9.1% | 9.5% | 0/4/5 |
| 19-4012.01 Precision Agriculture Techs | 11.2% | 0.0% | 11.8% | 4.3% | 0/4/2 |
| 45-2091.00 Agricultural Equipment Operators | 6.4% | 12.5% | 18.8% | 6.4% | 2/3/1 |
| 17-2021.00 Agricultural Engineers | 16.8% | 0.0% | 0.0% | 0.0% | 0/0/0 |
| 45-1011.00 Farming/Fishing/Forestry Supervisors | 9.4% | 2.6% | 0.0% | 0.0% | 1/0/0 |

Condition totals (verified against `method_comparison.csv`):

| cond | evidence → target | items | positive | rate | uncertain |
|---|---|---:|---:|---:|---:|
| A | PLOs → DWAs | 150 | **3** (0 direct, 3 partial) | 2.0% | 0 |
| B | course records → DWAs | 150 | **17** (0 direct, 17 partial) | 11.3% | 32 |
| C | course records → Core Tasks | 174 | **29** (0 direct, 29 partial) | 16.7% | 29 |
| R4 | PLOs → Core Tasks (baseline) | 174 | **44** (1 direct, 43 partial) | 25.3% | 0 |

Key findings:

- **The three A positives are all `partial`** ("Apply chemical solutions to
  plants…" once, "Confer with managers to make operational decisions" twice,
  in the two supervisor SOCs). Under the strict activity rubric, four
  knowledge-style PLOs do not reach generalized work activities — the
  "shared topic is not a match" rule the brief specified.
- **Evidence source matters more than target granularity on DWAs**:
  A → B raises positives from 3 to 17 on the *same* 150 units (16 units are
  positive only under course evidence, 2 only under PLOs, 1 both).
- **Target granularity matters in the opposite direction under identical
  evidence**: course→DWA 11.3% vs course→Task 16.7%; and on tasks,
  PLO→Task 25.3% vs PLO→DWA 2.0%. The broader DWA wording did **not**
  generate more false positives here — the DWA target was *more* restrictive.
- **Course evidence changes task classifications both ways** on the same 174
  tasks: 21 positive in both, 23 positive only under PLOs, 8 positive only
  under course evidence (Condition C also produced 29 `uncertain`).
- **All 29 Condition-C positives come from required courses** (10 courses in
  groups G01–G04); no conditional/elective course produced a positive, so
  nothing in the change is pathway-dependent.
- **DWA↔Task consistency (diagnostic, no credit transfer):** of the 20
  positively matched DWAs, 11 are `task_confirmed`, 3
  `task_partially_supported`, 6 `dwa_only` (DWA positive while no linked
  Core Task is positive under the same evidence), 0 `topical_only`, 0
  `insufficient_evidence`; 59 rows are the reverse case (task positive, all
  linked DWAs negative).
- **Ranks disagree across conditions** (e.g. 45-2091.00 is task #9 but DWA
  #1 under A; 17-2021.00 is task #3 but scores 0% in B and C), so no single
  ordering can be defended — and none is computed.

Reliability (temperature 0.3, identical inputs, 2 SOCs):
A label agreement **100.0%** (23 items, zero positives in both draws),
B **91.3%** (23 items, positive/negative agreement 95.7%),
C **53.6%** (28 items, positive/negative agreement 78.6%; 9 vs 5 positives) —
Condition C is the least stable, consistent with weak tier-4 evidence.

## Round 6.1 results (2026-10-28) — does more curriculum mean more matches?

| Condition | positives | direct | partial | knowledge-only | topical-only | labels changed vs A | SOCs credited | control positives |
|---|---|---|---|---|---|---|---|---|
| A PLO only | **0** | 0 | 0 | 16 | 18 | 0 | 0 | 0 |
| B + 4 specialised required | **0** | 0 | 0 | 27 | 12 | 19 | 0 | 0 |
| C + 10 required | **1** | 0 | 1 | 28 | 13 | 23 | 1 | 0 |
| D all 21 listed (stress) | **1** | 0 | 1 | 26 | 15 | 22 | 1 | 0 |

- **Expansion raised zero-credit labels, not defensible task credit.**
  Knowledge/topical totals went 34 → 39 → 41 → 41 while positives went
  0 → 0 → 1 → 1. Pooled weighted coverage across the six occupations
  stayed at 0.0% (A/B), 0.62% (C) and 0.52% (D); the only per-SOC
  coverages above zero are C/45-2091.00 6.1% and D/45-2092.00 4.0%.
- The two positives are *different* tasks: C credits 45-2091.00 task 13359
  ("Operate or tend equipment…") via required EH 43 ("maintenance of common
  tools and equipment"), D credits 45-2092.00 task 23380 ("Identify plants,
  pests, and weeds…") via required PLS 6 ("safe and economical application
  in California Agriculture"). Both `partial`, both with
  `missing_competency` naming the unestablished principal action; **no
  optional-course-only positive exists**.
- **Negative controls held at 0 positives in all four conditions**
  (Accountants still attracted 0–3 knowledge + 1–5 topical labels — related
  wording, never credit).
- **Reliability: 85.5% label agreement** over 69 re-drawn tasks (4 pairs,
  temp 0.3). All 10 disagreements sit among zero-credit labels, and **both
  new positives regressed to `supporting_knowledge`** — 0/2 reproduction of
  exactly the changes the experiment asks about.
- Phase 1 (zero API): of Round 6's 29 saved course→Task positives, PLS 6 was
  credited in 6 SOCs, PLS 2 in 4, PLS 7 in 5; 20 of 29 quotes had token
  overlap < 0.15 with their task — the topical-dependence flag that Phase 2
  then tested by rerunning the model.

## Round 6.2 results (2026-10-29) — is the strict rubric too strict?

| Program | Rubric | Weighted coverage | Positive (direct/partial) | Knowledge-only | Topical-only | SOCs credited |
|---|---|---|---|---|---|---|
| Environmental Horticulture | strict | **8.48%** | 23 (3/20) | 9 | 72 | 7/10 |
| Environmental Horticulture | calibrated | **11.42%** | 31 (4/27) | 5 | 44 | 10/10 |
| Pest Control Advisor | strict | **0.00%** | 0 (0/0) | 38 | 20 | 0/10 |
| Pest Control Advisor | calibrated | **0.33%** | 1 (0/1) | 30 | 23 | 1/10 |

- **The strict rubric is not uniformly insensitive** — it already credited
  the action-worded certificate with 23 positives (e.g. direct matches for
  "Plant or maintain vegetation…", "Install or maintain landscaped areas…",
  "Prepare site plans, specifications, or cost estimates…") — but it never
  credited the knowledge-worded PCA program at all.
- **Calibration moved 11 judgments into positive labels and 2 out** (95
  label changes: EH 10↑/2↓ plus 48 zero-credit relabels; PCA 1↑ plus 34
  relabels). Both losses were partial→topical on component-only evidence.
- **Discrimination is real**: under the calibrated rubric EH alone holds
  credit in 9 of 10 occupations, `PCA_only = 0` everywhere, `both = 1` task
  (19-1013.00 / "Provide information or recommendations to farmers…").
- **Control leakage persists**: EH earned 2 (strict) / 3 (calibrated)
  partial positives on the distant controls — all from `eh_ca_lo03`
  (client contact, site measuring, cost estimates) matching "analyze user
  needs", "consult with customers", "costs and revenues". PCA: 0.
- **Reliability** (11 pairs re-drawn, 217 judgments, byte-identical inputs,
  separate API calls, temp 0.3): exact agreement **75.1%**, but
  positive-vs-nonpositive **98.6%**, positive-label retention **91.3%**
  (21/23; EH/strict 9/10, EH/calibrated 12/12, PCA/calibrated 0/1) — a
  large improvement on Round 6.1's 0/2. Exact agreement is low mainly
  because zero-credit labels (topical vs none) shuffle; those are reported
  per label, never collapsed.
- **Positive-control probes**: 34 `candidate_positive_control` + 6
  `candidate_boundary_case` + 5 `both`, selected by regex before any call;
  15 (strict) / 14 (calibrated) probes earned EH credit, one boundary probe
  ("Communicate research or project results…") earned a calibrated partial
  on cost-estimate wording — flagged for review, not counted as success.
- **Synthetic checks (separate)**: 2 direct + 3 partial positives on the
  obviously-aligned synthetic statements, 4 knowledge-only + 1 topical on
  the topic-only synthetic statement — the calibrated implementation
  recognizes obvious positives and rejects obvious topical matches.
- **Course sensitivity A3 (separate)**: PLOs + the four required courses
  kept the total at **31 positives** while changing where they land — 3
  course-sourced partials (EH 43: "fertilizing", "maintenance of common
  tools and equipment") and **0 control positives** (vs 3 in A2).

## Round 6.3 results (2026-10-29) — action, object, context

| Program | Round 6.2 calibrated | Round 6.3 (AOC) | positives before → after |
|---|---|---|---|
| Environmental Horticulture | **11.42%** | **7.04%** | 31 → 16 (15 retained, 17 removed, 1 created) |
| Pest Control Advisor | 0.33% | **0.00%** | 1 → 0 |
| EH control 13-2011.00 | 1.59% | **0.00%** | control rows 0 |
| EH control 15-1252.00 | 9.28% | **0.00%** | control rows 0 |

- **All three identified false positives lost credit** through the general
  structural rule (21662, 21665, 21519 → `topical_similarity`; object
  `different_domain`, context `conflicting`/`unspecified`). No occupation
  was excluded and no expected label was coded.
- **Both negative controls ended at 0.00% with zero positive rows**, in
  both draws, with all 82 control Task rows still in the denominators.
- **Retained positives are the real ones**: pruning (direct), mowing
  (partial), landscape installation and vegetation maintenance (direct),
  site plans/specs/cost estimates (direct), service estimates, records and
  administrative components (partial), plant identification and grounds
  cleaning (partial). 15 of 32 baseline positives retained.
- **Stage conflicts routed to review:** 2 rows (both validator
  downgrades); one documented rubric revision after the focused pass (a
  `partial` proposal may rest on `explicit_action` specificity) restored 3
  legitimate matches and was re-applied deterministically to every row.
- **Positive-control probes:** 10 preserved, 6 removed, 1 gained, 22 never
  positive.
- **Reliability (64 re-drawn judgments, byte-identical packets):** exact
  **57.8%**, positive-vs-zero **89.1%**, positive retention **57.1%
  (8/14)** — lower than Round 6.2's 91.3%; distant-control positives
  0 → 0. Stability of the corrected labels is the main open weakness.
- **Independent adjudication** (6 pairs, 128 rows, fresh calls, no access
  to prior labels): **64.1%** agreement with the recorded labels.
- **Counterfactual test (36 synthetic pairs):** 11/11 same-object pairs
  kept credit; **1/25** cross-object pair leaked
  (coordination → supervision partial). Synthetic rows never enter
  coverage.

## Turnkey pipeline + first new-program run (2026-11-02)

Program: **Health Care Administration A.S.**, CLOVIS, control **37286**,
major `C.4501.AS`, TOP `1202.00*`, CIP `51.0702`, COCI major units
40.00–41.00 (matches the transcript's "Total Units for the Major: 40-41").
Two PLOs verbatim from `clovis_2026-2027/page_129`; the adjacent **Health
Care Interpreter certificate (`C.4501.CN`, page 130)** shares the numeric
stem and was structurally excluded (page 130's interpreter outcome never
appears — asserted in `test_program_run.py`). Profile checks 11/11.

| Stage | Script | Result |
|---|---|---|
| Picker UI | `70_build_program_picker.py` | 3,135 programs / 15 colleges / 286 TOPs, PLO-source tiers 456 / 403 / 386 / 1,890 |
| Profile | `71_program_profile.py` | 11/11 checks, 2 PLOs, SHA-256 of the source page |
| Retrieval | `72_program_retrieve.py` | 3 new query texts (corpus already cached), top-10 = 11-9111.00, 21-1091.00, 29-1218.00, 29-1215.00, 15-1211.01, 29-1229.05, 29-1031.00, 29-1141.04, 29-1161.00, 29-1141.03; controls at rank **236** / **385** of 910 |
| Judging | `65_round63_evaluate.py --config config_program_run.json` | 12 SOCs (10 retrieved + 2 controls) × 221 eligible Core Tasks, temp 0.0 |
| Report | `73_program_report.py` | 7/7 checks, coverage + evidence + control audit + manifest |
| Reliability | `74_program_reliability.py` | independent temp-0.3 re-draw, 221 paired tasks |

**Result — 0 positive matches anywhere.** Weighted Task Coverage is **0.0%
on all 12 occupations**, including the retrieved leader 11-9111.00 Medical
and Health Services Managers (17 tasks). Labels: 178 `topical_similarity`,
23 `supporting_knowledge`, 20 `none`; 0 `direct`, 0 `partial`, 0
`uncertain`; no validator downgrades. Negative controls clean (0 positives,
41 control tasks), so nothing was excluded to force that.

**Stability:** the independent temperature-0.3 repeat reproduced the
headline exactly — **100% positive-vs-zero agreement (0 vs 0 positives)**
and 67.0% exact label agreement; all 73 disagreements were *within* zero
credit (`topical → none` 46, `topical → knowledge` 11, `knowledge →
topical` 7, `none → topical` 9). Agreement is stability, not accuracy.

**Why zero, read honestly:** both PLOs are broad — one knowledge-worded
("demonstrate knowledge of the fundamentals of business theories and
practices"), one action-worded but with the object "health care
organizations" rather than any specific occupational object. Under the
Round 6.3 action–object–context rule that is topical/knowledge overlap,
which earns no Task credit. The judge's own reasoning is consistent
(e.g. "broad organizational management is related in theme but does not
document scheduling or assigning personnel, the task's occupational
object"). This is a *documented-support* zero about two sentences of source
text, not a claim that the degree fails to prepare graduates.

**Retrieval stage validated on a known-good program:** re-running `72` on
Environmental Horticulture (7 PLOs, frozen Round 6.2 text) puts **5 of the
8 known-strong/related SOCs in the retrieved top-10** (17-1012.00 r2,
37-1012.00 r3, 45-2092.00 r4, 19-1013.00 r5, 37-3011.00 r6), with
37-3013.00 at r13, 37-3012.00 at r15, 37-2021.00 at r39, and the negative
controls at **546 / 661** of 910. Rounds 6.2–6.3 had used a *fixed*
inventory, so this is the first evidence that the retrieval stage itself
generalises.

**Spend:** $0.132511 over 29 calls (primary judging $0.0752 / 15 chat
calls, reliability $0.0573 / 12 calls, embeddings $0.00004 / 2 batches);
cumulative **$0.895236**. The original $2.00 ceiling was **lifted by user
instruction on 2026-11-02 (unlimited)**; spend is still recorded in
`cache/api_usage.jsonl` and reported every run. Provenance caveat: the 15
primary chat calls carry a stale `run_006_3` ledger tag (the in-flight
process had loaded the pre-patch module), corrected for `run_id` /
`program_key` in the judgments file with an audited
`outputs/program_37286/metadata_normalization.json` — no judgment content
was altered.

## Round 7 — three-program A/B/C comparison (executed 2026-11-05)

**Question.** Do short, generalized Program Learning Outcomes underrepresent a
program's occupational preparation, and does documented curriculum evidence
close the gap? Two measures stay separate and are never combined: **Program–
Occupation Relevance** (ordinal, one call per program/SOC) and **Documented
Core Task Coverage** (importance-weighted `Σ IM×credit / Σ IM` over the fixed
complete denominator). `composite = not_computed`.

**Programs.** Madera PCA (`43705`, M.8281.CA, 4 PLOs), Reedley PCA (`19456`,
R.1075.CA, 7 PLOs incl. the catalog's own "breath"), Clovis HCA (`37286`,
C.4501.AS, 2 PLOs).

**Conditions.** A = PLOs only. B = A + the official program description as
explicitly-labelled context that can never establish Task credit. C = B + at
most two deterministic ≤500-character excerpts per Task drawn from verified
`required_all_pathways` course descriptions; course titles are never evidence.

**Source findings (all verified against the catalog PDFs this session).**

- Madera's PCA block starts after the CSU Fresno Plant Science transfer block
  (its `Total: 36.0` is excluded) and closes at `Total: 42.0`. **No Madera
  course row carries Required/Select/OR wording**, so all 21 rows stay
  `listed_not_proven_required`: Madera has **no verified supplementary course
  source**, so its Condition C is a deterministic alias of B and the
  curriculum-augmentation effect there is reported as **not evaluable**, never
  as a measured zero. Unit arithmetic (9=9, 6=6, 6=6, 9=9, sum 42.0) is
  recorded as evidence only. Correction: Madera's Crop Health reconciles
  9=9 — the 9-vs-10 mismatch belongs to Reedley, which also lists PLS 2L.
- Reedley's preceding **R.1073.CA** 17-unit table (where PLS 6/PLS 7 sit under
  `Select one course 3.0`) and the following **R.1074.AS** block are both
  excluded. **PLS 6 and PLS 7 are required in every pathway**: their group
  heading has no Select marker while both sibling headings do, the two rows
  sum exactly to the 6.0 heading, the structure closes 9+6+12+6+9 = 42.0, and
  the final rule selects nine units only from Crop Health and/or Production
  Systems. The 9-vs-10 Crop Health mismatch is preserved.
- Clovis contributes its **seven fixed Required Core courses** to Condition C;
  the nine OR alternatives are excluded and never summed (`40-41` total).
- Every one of the 89 curriculum rows and 79 course descriptions now carries
  institution, COCI control, major, source file/page, a **verbatim source
  excerpt located inside that program's own bounded text window**, requirement
  group, required-in-every-pathway flag, evidence confidence and ambiguity
  note. All 89 excerpts were located; none crosses a program boundary.

**Panels and denominators.** Shared PCA panel = **10** SOCs (8 substantive +
`13-2011.00` / `15-1252.00` controls); HCA keeps its historical 12-SOC panel
headed by `11-9111.00`. Config, CSV and manifest agree; all resolve in O*NET
31.0. 543 denominator rows across 32 program/SOC pairs, each with a valid `IM`
rating, identical across A/B/C. Retrieval ranks `45-1011.00` #7 for both PCA
programs but it stays **relevance-only** (the panel is frozen by
specification); `13-1081.00` remains in the panel at retrieval ranks
#301/#371 — recorded as a discrepancy, not silently "fixed".

**Historical reuse audit.** Reuse required identical PLO IDs/texts, an exact
complete per-SOC denominator with matching Task text and `IM`, matching model,
rubric version and temperature, a reconstructed payload that **byte-matches the
historical response-cache key with the same `response_id`**, and a re-run of
the frozen Round 6.3 validator over that cached response. Result: **270 rows
reused** — Madera 90 over 6 SOCs, Clovis 180 over 9 SOCs; Reedley has no
prior judgment; 4 Madera and 3 Clovis SOCs are judged fresh.

**Runner defects found and fixed by the preflight suite** (all would have
corrupted or blocked paid judging): `main()` was undefined; `validate_task()`
returned its item list on success while `call_one()` reads a non-empty return
as errors — **every paid call would have been rejected**; Madera reuse rows
were keyed by the legacy `PCA` id and silently dropped; Condition C was
executed as an independent condition despite having no verified course
evidence; transient Windows `PermissionError` on atomic replace could abort a
run.

**Budget.** Uncapped by user instruction (2026-11-05). Recorded spend:
**$0.89548278 over 438 ledger rows**, of which Round 7 owns one retrieval
embedding ($0.0002472). Plan: **104 calls** (71 task, 33 relevance), 1,198
Task items. Recalculated from actual usage (`scripts/77_round7_budget.py`):
**$0.1818** rate-card / **$0.5087** observed like-for-like unit costs /
$1.1387 whole-ledger ceiling / $1.0427 max_tokens arithmetic ceiling. The
pre-runner `dryrun_estimate.json` now reports **$0.6523** on the same
observed-unit-cost method but over a deliberate superset (80 task calls /
1,378 items) because it cannot verify the 9 Clovis Condition-A reuse SOCs
that the runner does; `runner-only` pending keys are empty and relevance is
33 calls in both views, so the two agree in kind and differ only in that
superset plus a 1.2x safety factor and a $0.01 reliability reserve. Still open:
the Clovis HCA score file reports $0.061770865 (46,309/113,407 tokens) for the
12 calls the ledger reports at $0.057254190 (26,845/113,965) — a **+$0.0045**
delta; the ledger remains the spend of record.

**Status: paid judging executed and completed 2026-11-05.**

**Execution (2026-11-05).** The complete fixed-panel experiment ran to
completion: **96/96** program/SOC/condition groups, **1,629 Task judgments**
(543 denominator rows × A, B, C) and **33/33** relevance judgments, ending
`status=completed` with zero outstanding validation failures. Round 7 owns
**114 ledger rows / $0.388181**; the project ledger stands at **551 rows /
$1.283417** — informational metadata only, since the spending caps were
lifted by user instruction. Every surviving defect from earlier batches was
fixed at the validator/repair layer rather than by relaxing the rubric: the
frozen schema's `"program_id": "<EH|PCA>"` placeholder made the model answer
`PCA` for Reedley (accepted as a formatting variant only, exact SOC still
required, row identity taken from the packet we sent); invented
`essential_requirements[].kind` values are projected onto the round-6.3 enum,
which the credit gate never reads; and up to two explicit corrective turns
are allowed per call, each a distinct billed request quoting the exact
validator error back to the model.

**Headline result.** Documented Core Task Coverage is near zero for every
program and condition, and it never merges with Program–Occupation Relevance
(`composite = not_computed`):

| Program | A (PLOs) | B (A + description) | C (B + verified courses) | positives A/B/C |
|---|---|---|---|---|
| Madera PCA `43705` | 0.0000 | 0.0000 | 0.0000 *(alias of B)* | 0 / 0 / 0 |
| Reedley PCA `19456` | 0.0444 | 0.0257 | 0.0347 | 12 / 7 / 10 |
| Clovis HCA `37286` | 0.0000 | 0.0000 | 0.0000 | 0 / 0 / 0 |

Panel totals are 161 Tasks per PCA program and 221 for HCA (543 rows per
condition); coverage is importance-weighted `Σ IM×credit / Σ IM`. All 29
positive judgments belong to Reedley — **28 PLO-tier and 1 required-course**
(`PLS 6` → `45-2091.00` Task 13363, the only course-evidenced positive in
the round). Madera's Condition C is a documented byte-identical alias of B,
so its curriculum effect stays `not_evaluable_from_verified_supplementary_evidence`,
never a measured zero.

Adding the official program description as context **did not raise** Reedley's
coverage — it fell from 0.0444 to 0.0257, because the description is
prohibited from earning credit and its presence shifted several borderline
judgments to zero. Verified course evidence recovered part of the gap
(0.0347). This is the round's central comparison: extra context does not
substitute for documented competencies, and curriculum evidence adds a
small, auditable amount.

**Relevance is reported separately.** Across 32 program/SOC pairs:
**1 high** (`11-9111.00` Medical and Health Services Managers), **7 moderate**,
**12 low**, **12 not_relevant**. The negative controls behave correctly —
`13-2011.00` and `15-1252.00` are `not_relevant` for **all three** programs
and were never promoted. The measures visibly diverge: `11-9111.00` scores
`high_relevance` for Clovis while its documented Task coverage is **0.0000 in
all three conditions**. Two relevance calls are flagged for expert review
rather than silently corrected: `37-2021.00` *Pest Control Workers* was rated
`low_relevance` for both PCA programs while `19-1013.00` *Soil and Plant
Scientists* rated `moderate`, and both are retained as issued.

**Condition transitions (A → B → C).** 302 labels changed between adjacent
conditions (164 A→B, 138 B→C), but almost all of them move *between*
zero-credit labels — `topical_similarity ↔ supporting_knowledge ↔ none`.
Only **6 positive→zero** and **4 zero→positive** changes occurred across the
whole experiment, which is exactly the net path behind Reedley's
12 → 7 → 10 positives. Extra context reshuffles the zero band; it does not
create documented competency.

**Independent reliability re-draws (draw 2).** All **58 groups / 970 paired
Task judgments** re-issued with an independent cache salt and
`temperature = 0.30`, selected as 22 label-difference groups, 17 also carrying
a positive or uncertain judgment, 10 also carrying a negative control, 6
control-only, and 3 HCA management-occupation groups. **Exact label agreement
73.5% (713/970); positive-vs-zero agreement 98.6% (956/970)**. One group
(`REEDLEY_19456 / 11-9013.00 / A`) was rejected twice by the validator for a
positive without a quote and was recovered with a fresh salt rather than
dropped, so final failures = 0. Results: `reliability_results.csv`,
`reliability_pairs.csv`, `reliability_task_judgments.csv` (draw-2 rows are
kept in their own files so coverage is never double-counted).

**Regression and integrity.** All suites pass — the ten historical suites
(`724+` checks), `scripts/test_run_007.py` 37/37 (including a mocked
end-to-end `--execute`) and the new `scripts/80_verify_round7_results.py`
result audit — and **all 160 protected historical files are sha256-verified
unchanged**. Recorded spend is informational only: Round 7 **$0.702787**,
project **$1.598022 over 617 ledger rows**.

## Limitations

1. **Task judgments have not been independently validated** — no reference
   matches exist. Consistency and stricter evidence are not accuracy.
2. **Only one Core Task was classified `direct`** across all ten occupations.
3. **Partial credit sometimes reflects supporting knowledge rather than
   demonstrated task competency** (conceptual objectives: "understand",
   "articulate", "summarize").
4. **Work Context did not discriminate between these ten occupations at the
   overall level** — all ten classified `partially_compatible`; dimension-level
   rows mostly recorded `suppressed_to_insufficient_evidence` (the objectives
   say nothing about physical demands, schedule or proximity).
5. **The candidate SOC set has not been refreshed since Round 1.**
6. **Program-to-COCI identity was unverified through Round 5** — three
   active COCI records are titled *Pest Control Advisor* (Merced 16654,
   Reedley 19456, Madera 43705), all 42-unit Certificates of Achievement.
   **Round 6 resolved it for this dataset only**: Madera 43705 (major
   `M.8281.CA`, catalog p.182, 21/21 courses matched); earlier rounds'
   `unverified` flags remain on record and were not rewritten.
7. **The TOP-to-SOC crosswalk comparison remains `crosswalk_pending`** — no
   crosswalk file exists in the project; none was consulted in any round.
8. **Four program learning objectives cannot be assumed to represent the
   entire curriculum** (course titles are held out of all rounds so far).
9. One judge (`openai/gpt-6-luna`), temperature 0, 10 fixed SOCs; reliability
   re-draws covered only 2 SOCs (label agreement 85.7% / 90.5% for
   Conditions A / B; 100.0% / 95.4% for Round 5 skill / knowledge).
10. **Skill, Knowledge and Round 6.1 judgments are also unvalidated** —
    reliability re-draws measure consistency, not accuracy, and cover 2 SOCs
    (Rounds 4/5), 2 SOCs (Round 6), 4 pairs (Round 6.1).
11. **The `IM ≥ 3.0` "important element" threshold is a prototype choice.**
    Two SOCs have only 1–2 important skill elements (45-2092.00, 37-3012.00),
    so their skill percentages rest on tiny denominators; 45-2092.00 knowledge
    has none at all (`not_evaluable`). All-rated sensitivity columns are
    reported alongside.
12. **Every positive skill match cites a single objective (`lo03`, IPM)** —
    skill breadth is an artifact of one objective's wording, not of broad
    curricular coverage.
13. **Skill ratings are occupation-level**, and the official
    Skills→Work-Activities tables stop at the GWA; the derived
    GWA→DWA→task paths are structural, never evidence that the program
    covers a task.
14. **No Course Outline of Record, course objectives (tier 1) or assessment
    evidence (tier 3) was available** — web access was down in the Round 6
    session and the project holds no COR files, so Rounds 6 and 6.1 rest
    entirely on 21 tier-4 catalog descriptions. Missing tiers are recorded as
    missing evidence, never invented and never scored as zero.
15. **Round 6 condition C is the least reliable** (53.6% label agreement on
    re-draw; positive/negative agreement 78.6%) and produced 29 `uncertain`
    labels — weak evidence produces unstable labels, not just fewer matches.
16. **Round 6 and Round 6.1 are not numerically comparable**: Round 6 used
    the four-label rubric with all allowed course text inline; Round 6.1 used
    the six-label rubric (knowledge-only and topical are explicit zero-credit
    labels) with per-task evidence capped at 2 excerpts × 500 chars by a
    fixed non-LLM rule. Each round's numbers describe its own protocol.
    Within Round 6, higher course-evidence counts were evidence looseness,
    not accuracy; no accuracy claim exists anywhere without human review of
    the four worklists (81 Round 4 + 85 Round 5 + 149 Round 6 + 2 Round 6.1).
17. **Guaranteed curriculum coverage is only partially resolvable**: groups
    G01–G04 (10 courses, 30 units) are required for every pathway, but the
    12-unit G05 group publishes no selection rule, so its 11 courses are
    conditional and the union of listed courses is never treated as required.
18. **Round 6.1's negative result rests on one program and six occupations.**
    Zero positives under conditions A/B and one each under C/D could mean the
    six-label rubric is stricter than the evidence allows, not that course
    evidence never helps; two SOCs were re-drawn, not all six.
19. **Both Round 6.1 new positives failed to reproduce** (`partial →
    supporting_knowledge` on the independent re-draw). They are review
    candidates, not findings, until a human confirms them — the worklist has
    exactly those 2 rows.
20. **Phase 1 attribution is descriptive only**: it reuses saved Round 6
    judgments and cannot predict what removing a course would have produced;
    only Phase 2's rerun supports comparison across conditions.
21. **No human reference labels exist.** Round 6.2 measures sensitivity,
    specificity and stability *relative to its own rubric*, not accuracy;
    the 158-row worklist is unreviewed and no precision/recall claim is
    made anywhere.
22. **The calibrated rubric was written for this round** from a
    specification, not validated; its control leakage (3 partials from one
    cost-estimate/client outcome) shows it can still be gamed by generic
    component wording, and the reliability sample covers 11 of 40 pairs.
23. **Two programs from one college, chosen at opposite ends of the
    action/knowledge wording spectrum.** The contrast is deliberately
    extreme; generalisation to hundreds of COCI programs is untested, and
    Round 6.1 already showed that adding course text destabilises positive
    labels.
24. **Round 6.3 positive labels are the least stable measured so far**
    (57.8% exact, 57.1% positive retention over 64 judgments; adjudication
    agreement 64.1%). Tightening the rubric moved borderline cases across
    the threshold, so several positives need a second draw before anyone
    treats them as findings.
25. **The deterministic validator only checks structure the model
    reports.** The counterfactual test's single leak (coordination →
    supervision partial) shows the model can still assert
    `object_alignment = occupationally_equivalent` where a human might
    disagree; requirement ids and alignments are model-generated and
    locally consistent, not externally verified.
26. **One documented rubric revision was made mid-experiment** (partial
    may rest on `explicit_action` specificity) after diagnosing three
    wrongly-downgraded tree-trimming matches; it was applied
    deterministically to every row rather than to selected occupations,
    and it is the only post-hoc change in Round 6.3.

## Verification record (Rounds 1/2/4/5/6/6.1/6.2/6.3 run 2026-10-28/29)

| Check | Result |
|---|---|
| `scripts/test_pipeline.py` (Round 1) | 66/66 |
| `scripts/test_run_002.py` (Round 2) | 40/40 |
| `scripts/test_run_004.py` | 49/49 |
| `scripts/test_run_005.py` (Round 5) | 79/79 |
| `scripts/test_run_006.py` (Round 6) | 78/78 |
| `scripts/test_run_006_1.py` (Round 6.1) | 74/74 |
| `scripts/test_run_006_2.py` (Round 6.2) | 129/129 |
| `scripts/test_run_006_3.py` (Round 6.3) | 109/109 |
| `scripts/test_program_run.py` (turnkey pipeline) | 64/64 |
| **Total (nine suites)** | **688/688** |
| Report/artifact validation (Round 4) | 24/24 |
| Round 4 API spend | $0.079872 over 38 calls |
| Round 5 API spend | $0.084228 over 25 calls |
| Round 6 API spend | $0.089824 over 44 calls |
| Round 6.1 API spend | $0.059099 over 33 calls (cap $0.15) |
| Round 6.2 API spend | $0.138646 over 66 calls (cap $0.30) |
| Round 6.3 API spend | $0.181984 over 40 calls (cap $0.20) |
| Cumulative API spend (Rounds 1–6.3) | $0.762725 under the original $2.00 cap |
| Clovis program run (2026-11-02) | $0.132511 over 29 calls (primary 15 + reliability 12 + embeddings 2) |
| Cumulative API spend (all runs, 2026-11-02) | $0.895236 — **ceiling lifted to unlimited by user instruction** |
| Round 6.2 extraction checks (`60_round62_extract.py`) | 42/42 |
| Raw O*NET SQL | byte-identical to `cache/onet31_build.json` hashes |
| Round 6 HTML rendered headlessly (Edge) | sections A–G, JS filters live (288/288 rows) |
| Round 6.1 HTML rendered headlessly (Edge) | A–D chart, per-row axes, controls band clean |
| Round 6.2 HTML rendered headlessly (Edge) | chart + filters live, 800/800 judgment rows |
| Round 6.3 HTML rendered headlessly (Edge) | chart + filters live, 314/314 judgment rows |
| Program report rendered headlessly (Edge) | `outputs/program_37286/alignment_report.html` — 9 sections, 31 table rows, 7/7 checks, 0 FAIL |
| Round 7 source/panel/denominator/condition preflight | `scripts/test_run_007.py` 36/36 (23 required checks + sample prompts + mocked `--execute`) — **paid judging not started** |
| Round 7 regeneration | `scripts/75_prepare_run_007.py` + `--dry-run` + `scripts/77_round7_budget.py` all exit 0; 89 curriculum rows, 79 course descriptions, 543 denominator rows, 104 planned calls |
| Cumulative API spend (all runs, 2026-11-05) | $0.89548278 over 438 ledger rows; Round 7 = 1 retrieval embedding ($0.0002472), no judge calls |

Next: human review of the worklists — `outputs/run_004/` (81),
`outputs/run_005/` (85), `outputs/run_006/` (149), `outputs/run_006_1/` (2),
`outputs/run_006_2/` (158), `outputs/run_006_3/` (74) — starting with the
Round 6.3 priority-1 rows (control cases, removed and created positives,
stage conflicts, cross-domain transfers, draw disagreements) and the three
audited false positives (tasks 21662 / 21665 / 21519, now zero-credit).
Standing decisions: **do not build mass catalog extraction on the strength
of higher match counts**; PLOs stay the primary evidence with restricted
required courses behind the 2-excerpt rule; verbatim-quotation validation
and negative-control SOCs stay in every run; the Round 6.3 action–object–
context validator is the current matching rule but its positives are the
least stable measured (57.1% retention) and require human confirmation
before any widened pilot. The Round 6.3 recommendation to the next phase:
annotate the 74-row worklist to create the project's first reference
sample, then re-measure agreement against human labels.
