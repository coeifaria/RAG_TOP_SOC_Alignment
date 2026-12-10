# ROUND_006_HANDOFF — RAG_TOP_SOC_Alignment

Round 6 (**DWA granularity + course-level curriculum evidence**) was executed
2026-10-28 in a single session, following the brief issued for it. This file
is the record and the starting point for the next session; the standing
results table lives in `docs/RESEARCH_STATE.md`, reproduce steps in
`README.md`. No API key values appear anywhere in this document.

---

## 1. What ran, in order

| stage | action | artifact |
|---|---|---|
| 0 | baseline re-run: 66/66 · 40/40 · 49/49 · 79/79 before any edit | — |
| 1 | `scripts/40_build_dwa_inventory.py` | `onet_soc_dwa_inventory.csv`, `onet_task_dwa_links.csv` |
| 2 | `scripts/41_dwa_evaluate.py --dry-run → --pilot → full → --reliability` | `plo_dwa_judgments.csv` (+`_draw2`), `plo_dwa_scores.csv`, packet A |
| 3 | `scripts/43_course_evidence.py` (identity + curriculum, no API) | identity review, requirements, source inventory, evidence rows, pathways |
| 4 | `scripts/44_course_evaluate.py --target dwa` and `--target task` (+ pilots, + `--reliability`) | `course_{dwa,task}_judgments.csv` (+`_draw2`), scores, packets B/C |
| 5 | `scripts/45_round6_analysis.py` | alignment, consistency, comparison, method table, worklist, reliability, usage, manifest |
| 6 | `scripts/46_round6_report.py` | `reports/round_006_dwa_course_alignment.{html,md}`, `round_006_methodology.md` |
| 7 | `scripts/test_run_006.py` + all four earlier suites | 78/78, 66/66, 40/40, 49/49, 79/79 (312 checks total) |
| 8 | headless render test (Edge `--headless --screenshot`) | sections A–G render, JS filters live ("288 / 288 rows") |

Config: `config_run_006.json`. Judge `openai/gpt-6-luna`, prompt version
`pca_dwa_v1.0`, temperature 0 primary / 0.3 for re-draws, independent
per-SOC calls, response cache `cache/llm_responses_run_006/`, ledger tag
`run_006`.

## 2. Data facts established (do not re-derive)

* The ten SOCs' 174 eligible Core Tasks map to **198 official task↔DWA
  links** → **150 unique (SOC, DWA) evaluation units** (124 distinct DWA
  ids; 26 ids occur in more than one of the ten SOCs; 22 Core Tasks have
  more than one DWA; **0** eligible Core Task lacks a DWA mapping).
* DWA text comes from `content_model_reference.element_name`, cross-checked
  against `gwas_to_iwas_to_dwas.dwa_element_name` — **0 disagreements**.
* One DWA unit = one judgment per condition, no matter how many tasks or
  hierarchy paths reach it (asserted in `test_run_006.py`).
* O*NET publishes **no occupation-specific DWA importance**. Primary metric
  = unweighted `Σ credit / n units`. The optional
  `derived_weighted_sensitivity` splits each linked Core Task's IM equally
  across its DWA links, so the weights sum exactly to that SOC's linked-task
  importance total (verified per SOC in the test suite). It is never called a
  native O*NET rating.

## 3. Program identity — resolved for this dataset

**Selected: Madera Community College, COCI control number `43705`**, major
`M.8281.CA`, catalog **2026-2027**, program on **PDF p.182**.

Four independent anchors (all in `coci_program_identity_review.csv`):

1. catalog program index (p.85) lists `M.8281.CA | Pest Control Advisor` —
   the same major code as the screenshot;
2. catalog p.182–183 requirement table matches the screenshot's five groups,
   course codes and units exactly (9/6/6/9/12 = 42 units);
3. all four PLOs appear verbatim at PDF p.182 in an independent extraction
   (`PerkinsVDashboard/out/madera/outcomes.csv`);
4. the screenshot's `source_page = 182` equals the catalog page that carries
   the program, and 21/21 program courses match dept+number+title in the
   official COCI course registry.

Excluded: **Reedley 19456** (major `R.1075.CA`, catalog p.262, 20/21
courses, its Crop Health group also lists PLS 2L) and **Merced 16654**
(major `01052.CT`, catalog p.086, entirely AGPS/AGAS structure, **0/21**
courses). Earlier rounds' `unverified` flags were **not** rewritten — the
resolution applies to Round 6 only.

## 4. Course evidence actually obtained (and what is missing)

Available: **21 official catalog course descriptions** (Madera 2026-2027,
verbatim, page-provenanced, extracted field `description`) + 21 COCI course
registry records (control numbers, units, status, TOP/CIP).

Missing and recorded as missing, never invented:

* Course Outlines of Record — **not in the project, not retrievable**
  (`web_search`/`web_extract` backends were unreachable in this session);
* tier-1 course objectives / learning outcomes — none published in the
  available official pages (23 catalog pages carry "Learning Outcome", all
  at *program* level);
* tier-3 assessment evidence — none.

Consequence: Conditions B and C are explicitly **tier-4-only** and Condition
C is labelled *provisional partial coverage* wherever it is reported.

Curriculum structure: groups **G01–G04 (10 courses, 30 units) required on
every pathway** (listed units equal the published group total);
**G05 (11 courses, 41 listed units for 12 published) conditional only** —
the selection rule is not published in the screenshot or catalog p.183, so
guaranteed coverage from that group is **unresolved**, not inferred. Units
are never used as competency weights.

## 5. Results (verified against the CSVs; full table in RESEARCH_STATE)

| cond | evidence → target | items | positives | rate | uncertain |
|---|---|---:|---:|---:|---:|
| A | PLOs → DWAs | 150 | 3 (0 direct, 3 partial) | 2.0% | 0 |
| B | course records → DWAs | 150 | 17 (0 direct, 17 partial) | 11.3% | 32 |
| C | course records → Core Tasks | 174 | 29 (0 direct, 29 partial) | 16.7% | 29 |
| R4 | PLOs → Core Tasks (baseline) | 174 | 44 (1 direct, 43 partial) | 25.3% | 0 |

* RQ1: under identical evidence the **DWA target yielded fewer positives
  than the task target** (11.3% vs 16.7% course evidence; 2.0% vs 25.3% PLO
  evidence). Broader DWA wording did not produce broader matches under the
  "shared topic is not a match" rubric.
* RQ2: occupational discrimination still holds — 45-2091.00 and 45-1011.00
  are the only SOCs positive under A; 17-2021.00 is 0% in A, B and C while
  scoring 16.8% in R4.
* RQ3: course evidence **raised** DWA positives (3 → 17) but **lowered**
  task positives (44 → 29) and added 29 `uncertain` — tier-4 descriptions
  support activity-level claims better than they support task-level ones,
  and they destabilise judgments (Condition C re-draw agreement 53.6%).
* RQ4: of the 20 positively matched DWAs → 11 `task_confirmed`, 3
  `task_partially_supported`, 6 `dwa_only`, 0 `topical_only`, 0
  `insufficient_evidence`; the reverse case (task positive, all linked DWAs
  negative) has **59** rows. No credit was transferred in either direction.
* Pathway: **all 29** Condition-C positives come from required courses; no
  conditional course produced a positive match.

Reliability (2 SOCs, temperature 0.3, identical inputs): A 100.0% (23
items), B 91.3% (23 items, pos/neg 95.7%), C 53.6% (28 items, pos/neg
78.6%).

Spend: **Round 6 = 44 calls / $0.089824**; cumulative **$0.382995 of the
$2.00 cap** (remaining $1.617005).

## 6. Output inventory (`outputs/run_006/`, 28 files: 25 data files + 3 sanitized prompt packets)

`onet_soc_dwa_inventory.csv` (150) · `onet_task_dwa_links.csv` (198) ·
`plo_dwa_judgments.csv` (150) · `plo_dwa_judgments_draw2.csv` (23) ·
`plo_dwa_scores.csv` (12) · `plo_dwa_alignment.csv` (20) ·
`dwa_task_consistency.csv` (79) · `coci_program_identity_review.csv` (3) ·
`program_course_requirements.csv` (21) · `course_source_inventory.csv` (21) ·
`course_objectives_verified.csv` (84) · `curriculum_pathway_evidence.csv`
(5) · `course_dwa_judgments.csv` (150) + draw2 (23) + scores (12) ·
`course_task_judgments.csv` (174) + draw2 (28) + scores (12) ·
`round_006_soc_comparison.csv` (10) · `method_comparison.csv` (4) ·
`manual_review_worklist.csv` (149) · `reliability_results.csv` (3) ·
`api_usage.csv` (44) · `api_usage_summary.json` · `run_manifest.json`.
Reports: `reports/round_006_dwa_course_alignment.html` (sections A–G,
filters for SOC / target / evidence / judgment / course / keyword),
`.md`, `round_006_methodology.md`.

## 7. Standing rules confirmed in this round

* Rounds 1, 2, 4, 5 artifacts untouched (counts, values and mtimes asserted
  in `test_run_006.py`); Round 4 Condition B remains the task baseline.
* No grouped prompt; no new candidate discovery; no crosswalk consulted
  (`crosswalk_pending`); Round 3 still never executed.
* No composite PLO/DWA/Task/Skill/Knowledge number anywhere
  (`composite = not_computed`, asserted).
* Both `.Renviron` keys appear in no output (scanned across every file in
  `outputs/run_006/` and the three reports).

## 8. Pending for the next session

1. **Human review** of the three worklists: 81 (R4) + 85 (R5) + 149 (R6)
   rows, all with blank `human_*` fields. Until then no accuracy claim is
   available for any condition.
2. **Course Outlines of Record** — retry when a web backend is available;
   Conditions B/C should be re-run if tier-1/tier-3 evidence becomes
   available (new prompt packet ⇒ new payload hash ⇒ no stale cache reuse).
3. **Condition C instability** (53.6% label agreement) — re-draw or widen
   the reliability sample before quoting Condition C numbers.
4. **G05 selection rule** — the 12-unit group's pathway rule could be
   resolved from an official program page or counselor sheet; until then
   guaranteed coverage stays unresolved.
5. **TOP-to-SOC crosswalk** — still no file in the project.
6. **Candidate recall / course titles as retrieval input** — unchanged since
   Round 1, still untested as a retrieval condition.
7. **Recommended architecture for future COCI programs** (see
   `reports/round_006_methodology.md` + RESEARCH_STATE §Round 6): retrieve
   with PLO/title embeddings → judge **Core Tasks** (stable, 25% positive,
   agreement 85–90%) as the primary coverage metric → report **Skills and
   Knowledge** as separate panels → use **DWAs only as an interpretive
   bridge** to tasks (11/20 confirmed, 6 task-negative) → treat **course
   evidence as a second, independent condition** that needs at least
   tier-2/3 material before it can carry a task-level claim.
