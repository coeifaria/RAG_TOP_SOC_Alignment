# RAG_TOP_SOC_Alignment — Program → O*NET-SOC alignment prototype

**Research objective:** map California community college COCI programs to
O*NET-SOC occupations using program learning objectives, embeddings,
occupation-specific tasks, and LLM-based evidence evaluation.

> New session? Start with **`docs/ROUND_005_HANDOFF.md`** (Round 5 handoff)
> and **`docs/RESEARCH_STATE.md`** (verified results + limitations).

Three experiments on the same program (**Pest Control Advisor**, `M.8281.CA`):
embed the program's title + learning objectives, retrieve candidate O*NET-SOC
occupations, have an LLM judge **every** eligible Core task and important
Generalized Work Activity of the top 10 candidates, then compute coverage
deterministically.

* **Round 1** (`run_001`) — tasks and GWAs judged as two flat lists, under
  three conditions (independent, grouped, grouped-reversed).
* **Round 2** (`run_002`) — the same items presented inside their official
  O*NET hierarchy **GWA → IWA → DWA → task**, one independent session per SOC,
  plus a hierarchy-constrained sensitivity metric and the reverse
  program-objective alignment measure.
* **Round 4** (`run_004`) — **task-centered**: Core Tasks are the only scored
  units (GWAs get no credit), importance-weighted coverage is the headline
  metric, every credit point must cite a verbatim learning-objective phrase,
  and three conditions isolate what the SOC description (B) and O*NET Work
  Context (C) add over a task+DWA baseline (A). There is **no Round 3** in
  this project; the strict rubric was implemented directly with Round 2 as
  baseline.
* **Round 5** (`run_005`) — **Tasks + Skills + Knowledge, each measured
  independently**: Round 4 Condition B task numbers are read unchanged, while
  occupation-specific O*NET **Skills** (essential `2.A.*` + transferable
  `2.B.*`) and **Knowledge** (`2.C.*`) are extracted, judged in two separate
  per-SOC prompts and reported as their own importance-weighted percentages.
  There is **no composite score**; a knowledge match is documented knowledge
  support, never evidence of task performance.
* **Round 6** (`run_006`) — **DWA granularity + course-level curriculum
  evidence**: two factors varied independently — evidence source (4 PLOs vs
  verified course records) and matching target (unique occupation DWAs vs
  Core Tasks) — giving conditions A/B/C alongside the Round 4 baseline.
  Program identity resolved to **Madera Community College control 43705**;
  course evidence = 21 official catalog descriptions (tier 4, tiers 1–3 and
  Course Outlines of Record recorded as unavailable). No DWA↔Task credit
  transfer, no native DWA importance, **no composite score**.
* **Round 6.1** (`run_006_1`) — **curriculum-expansion / occupational
  selectivity stress test**: a methodological stress test, not a new
  experiment. Four evidence conditions (A = the 4 PLOs, B = + 4 specialised
  required courses, C = + all 10 required courses, D = all 21 listed courses,
  labelled `stress_test_all_listed_courses`) against the **same** Core Task
  inventory, rubric (six labels; only direct 1.0 / partial 0.5 carry credit),
  judge and titles, with evidence per task capped identically by a fixed
  non-LLM lexical rule (max 2 excerpts x 500 chars, verbatim-validated).
  Two negative-control SOCs (Accountants, Software Developers) scored
  alongside. No scraping, no embedding rebuild, no change to Rounds 1-6.
* **Round 6.2** (`run_006_2`) — **positive-control validation + rubric
  calibration**: a second program (Environmental Horticulture Certificate
  `M.1061.CA`, COCI 39858, seven action-worded PLOs) is judged against the
  same 157 eligible Core Tasks as the Pest Control Advisor, under two rubrics
  — the **strict Round 6.1 rubric imported byte-for-byte** and a new
  **calibrated action-based rubric** that separates *documented intended
  competency* from *individual workplace performance*. PLOs only in the
  primary experiment (conditions A1/A2/B1/B2); course sensitivity (A3) and
  synthetic checks (SYN) reported separately. Calibration lifted EH from
  23 → 31 positives (7 → 10 SOCs credited) while PCA stayed at 0 → 1, but
  the strict rubric still leaked 2 positives onto a distant control.
  **No composite score, no accuracy claims (no human labels yet).**
* **Round 6.3** (`run_006_3`) — **occupational action–object–context
  validation**: corrects the cross-domain partial-credit leakage found in
  Round 6.2. Every judgment now runs a **two-stage** process (Stage 1
  extracts task action/object/purpose/essential requirements + PLO
  action/object/context with verbatim quotes, no credit; Stage 2 fills an
  alignment matrix) and a **deterministic validator** downgrades any
  positive whose structure shows only generic or cross-domain analogy to
  `uncertain` with credit 0.0 (`stage_conflict_routed_to_review`) — no
  occupation exclusion lists, no hard-coded expected labels. Full 157-task
  inventory × both programs, plus independent adjudication, reliability
  re-draws and a 36-pair synthetic counterfactual test. All three audited
  Accounting/Software matches lost credit; both negative controls went to
  **0.0% coverage with 0 positive rows**; EH positives 31 → 16 (15 baseline
  positives retained, 17 removed, 1 created).

## Layout

```
config.json                    Round 1 + shared knobs (models, budget cap, rubric)
config_run_002.json            Round 2 run identity, pilot SOCs, metric definitions
config_run_004.json            Round 4 conditions, metrics, WC dimensions, samples
config_run_005.json            Round 5 eligibility thresholds, pilot SOCs, no-composite rule
config_run_006.json            Round 6 conditions A/B/C, pilot SOCs, identity, evidence tiers
config_run_006_1.json          R6.1 evidence conditions A-D, fixed evidence rule, controls, caps
config_run_006_2.json          R6.2 programs, two rubrics, SOC set, reliability rule, budget
config_run_006_3.json          R6.3 AOC matrix, two-stage design, validator rule, sampling, budget
scripts/
  onet_sqlite.py               quote-aware O*NET MySQL dump loader
  openrouter_client.py         OpenRouter client: 2 keys, caching, budget ledger, run tags
  01_build_onet_db.py          db_31_0_mysql/*.sql  -> cache/onet31.sqlite
  02_extract_items.py          program_profile.json + outputs/onet_items.csv
  03_embed_retrieve.py         embeddings + candidate ranking (--dry-run supported)
  04_llm_evaluate.py           R1: calibration -> independent -> grouped -> reversed
  05_coverage_report.py        R1: coverage, A/B comparison, api usage, report, manifest
  10_build_hierarchy.py        R2: official SOC->GWA->IWA->DWA->task structure
  11_hier_evaluate.py          R2: integrated hierarchical judgment (--pilot / --dry-run)
  12_hier_coverage.py          R2: coverage, sensitivity, objective alignment, R1 comparison
  13_hier_report.py            R2: HTML + Markdown report + methodology
  20_prompt_audit.py           R4: audit of the payloads earlier rounds really sent
  21_build_task_dataset.py     R4: task/DWA export + SOC profiles + Work Context
  22_task_evaluate.py          R4: Conditions A/B/C (+ --pilot, --reliability)
  23_task_coverage.py          R4: coverage, objective alignment, comparison, worklist
  24_task_report.py            R4: task-centered HTML + Markdown + methodology
  30_build_skill_knowledge_dataset.py  R5: skills/knowledge elements + official relationships
  31_skill_knowledge_evaluate.py       R5: independent Skill and Knowledge judgments
  32_skill_knowledge_coverage.py       R5: three-component matrix, worklist, manifest
  33_skill_knowledge_report.py         R5: three-panel HTML + Markdown + methodology
  40_build_dwa_inventory.py     R6: official occupation->DWA inventory + link table
  41_dwa_evaluate.py            R6: Experiment A, PLO -> DWA (--pilot / --reliability)
  43_course_evidence.py         R6: identity audit + verified course evidence (no API)
  44_course_evaluate.py         R6: Experiments B/C, course -> DWA / Task
  45_round6_analysis.py         R6: four-condition comparison, consistency, worklist
  46_round6_report.py           R6: HTML (sections A-G, filters) + Markdown + methodology
  50_phase1_attribution.py      R6.1 Phase 1: attribution of SAVED R6 judgments (zero API)
  51_selectivity_evaluate.py    R6.1: conditions A-D x 6 SOCs (--dry-run / --reliability)
  52_selectivity_analysis.py    R6.1: selectivity metrics, new positives, manifest
  53_selectivity_report.py      R6.1: A-D comparison chart HTML report
  60_round62_extract.py         R6.2: certificate/degree boundary + COCI + task inventory + probes
  61_round62_evaluate.py        R6.2: A1/A2/B1/B2 (+ --sensitivity A3, --synthetic, --reliability)
  62_round62_analysis.py        R6.2: coverage, transitions, reliability, worklist, manifest
  63_round62_report.py          R6.2: HTML (15 sections, filters) + Markdown + methodology
  64_round63_extract.py         R6.3: baseline inventory + focused sampling (zero API)
  65_round63_evaluate.py        R6.3: two-stage AOC (--focused/--adjudicate/--reliability/--counterfactual)
  66_round63_analysis.py        R6.3: validator recompute, comparisons, audit, worklist, manifest
  67_round63_report.py          R6.3: HTML (14 sections, filters) + Markdown + methodology
  test_pipeline.py             R1 suite (66 checks)
  test_run_002.py              R2 suite (40 checks)
  test_run_004.py              R4 suite (49 checks)
  test_run_005.py              R5 suite (79 checks)
  test_run_006.py              R6 suite (78 checks)
  test_run_006_1.py            R6.1 suite (74 checks)
  test_run_006_2.py            R6.2 suite (129 checks)
  test_run_006_3.py            R6.3 suite (109 checks)
cache/                         onet31.sqlite, embeddings, chat responses, api_usage.jsonl
outputs/                       Round 1 results
outputs/run_002/               Round 2 results
outputs/run_004/               Round 4 results
outputs/run_005/               Round 5 results
outputs/run_006/               Round 6 results
outputs/run_006_1/             Round 6.1 stress-test results
outputs/run_006_2/             Round 6.2 positive-control + calibration results
outputs/run_006_3/             Round 6.3 action-object-context validation results
reports/                       experiment_report.md (R1), round_002_* (R2),
                               round_004_* (R4), round_005_* (R5),
                               round_006_* (R6), round_006_1_* (R6.1),
                               round_006_2_* (R6.2), round_006_3_* (R6.3)
```

Original inputs (`db_31_0_mysql/`, `COCI-Program-Export-2026-10-21.csv`,
`pca_program_extraction_csvs/`, the screenshot) are **never modified**.

## Reproduce

```bash
# one-time extraction (shared by both rounds)
uv run python scripts/01_build_onet_db.py
uv run python scripts/02_extract_items.py

# Round 1
uv run --with numpy --with requests python scripts/03_embed_retrieve.py --dry-run
uv run --with numpy --with requests python scripts/03_embed_retrieve.py
uv run --with numpy --with requests python scripts/04_llm_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/04_llm_evaluate.py
uv run --with numpy --with requests python scripts/05_coverage_report.py
uv run --with numpy --with requests python scripts/test_pipeline.py

# Round 2
uv run python scripts/10_build_hierarchy.py
uv run --with numpy --with requests python scripts/11_hier_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/11_hier_evaluate.py --pilot
uv run --with numpy --with requests python scripts/11_hier_evaluate.py
uv run --with numpy --with requests python scripts/12_hier_coverage.py
uv run --with numpy --with requests python scripts/13_hier_report.py
uv run --with numpy --with requests python scripts/test_run_002.py

# Round 4
uv run python scripts/01_build_onet_db.py --append --tables work_context_categories
uv run --with numpy --with requests python scripts/20_prompt_audit.py
uv run python scripts/21_build_task_dataset.py
uv run --with numpy --with requests python scripts/22_task_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/22_task_evaluate.py --pilot
uv run --with numpy --with requests python scripts/22_task_evaluate.py
uv run --with numpy --with requests python scripts/22_task_evaluate.py --reliability
uv run python scripts/23_task_coverage.py
uv run python scripts/24_task_report.py
uv run --with numpy --with requests python scripts/test_run_004.py

# Round 5 (Tasks + Skills + Knowledge, separate metrics)
uv run python scripts/01_build_onet_db.py --append --tables \
  knowledge essential_skills transferable_skills \
  essential_skills_to_work_activities transferable_skills_to_work_activities
uv run python scripts/30_build_skill_knowledge_dataset.py
uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py --pilot
uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py
uv run --with numpy --with requests python scripts/31_skill_knowledge_evaluate.py --reliability
uv run python scripts/32_skill_knowledge_coverage.py
uv run python scripts/33_skill_knowledge_report.py
uv run --with numpy --with requests python scripts/test_run_005.py

# Round 6 (DWA granularity + course-level evidence)
uv run python scripts/40_build_dwa_inventory.py
uv run --with numpy --with requests python scripts/41_dwa_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/41_dwa_evaluate.py --pilot
uv run --with numpy --with requests python scripts/41_dwa_evaluate.py
uv run --with numpy --with requests python scripts/41_dwa_evaluate.py --reliability
uv run python scripts/43_course_evidence.py                 # identity + curriculum, no API
uv run --with numpy --with requests python scripts/44_course_evaluate.py --target dwa --dry-run
uv run --with numpy --with requests python scripts/44_course_evaluate.py --target dwa
uv run --with numpy --with requests python scripts/44_course_evaluate.py --target task
uv run --with numpy --with requests python scripts/44_course_evaluate.py --target dwa --reliability
uv run --with numpy --with requests python scripts/44_course_evaluate.py --target task --reliability
uv run python scripts/45_round6_analysis.py
uv run python scripts/46_round6_report.py
uv run --with numpy --with requests python scripts/test_run_006.py

# Round 6.1 (curriculum expansion + occupational selectivity stress test)
uv run python scripts/50_phase1_attribution.py                # zero API
uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --condition A
uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --condition B
uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --condition C
uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --condition D
uv run --with numpy --with requests python scripts/51_selectivity_evaluate.py --reliability
uv run --with numpy --with requests python scripts/52_selectivity_analysis.py
uv run --with numpy --with requests python scripts/53_selectivity_report.py
uv run --with numpy --with requests python scripts/test_run_006_1.py

# Round 6.2 (positive-control validation + rubric calibration)
uv run --with numpy --with requests python scripts/60_round62_extract.py   # zero API
uv run --with numpy --with requests python scripts/61_round62_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/61_round62_evaluate.py --pilot
uv run --with numpy --with requests python scripts/61_round62_evaluate.py            # A1 A2 B1 B2
uv run --with numpy --with requests python scripts/61_round62_evaluate.py --reliability
uv run --with numpy --with requests python scripts/61_round62_evaluate.py --sensitivity   # A3
uv run --with numpy --with requests python scripts/61_round62_evaluate.py --synthetic     # SYN
uv run --with numpy --with requests python scripts/62_round62_analysis.py
uv run --with numpy --with requests python scripts/63_round62_report.py
uv run --with numpy --with requests python scripts/test_run_006_2.py

# Round 6.3 (occupational action-object-context validation)
uv run --with numpy --with requests python scripts/64_round63_extract.py    # zero API
uv run --with numpy --with requests python scripts/65_round63_evaluate.py --dry-run
uv run --with numpy --with requests python scripts/65_round63_evaluate.py --focused
uv run --with numpy --with requests python scripts/65_round63_evaluate.py            # full inventory
uv run --with numpy --with requests python scripts/66_round63_analysis.py
uv run --with numpy --with requests python scripts/65_round63_evaluate.py --adjudicate
uv run --with numpy --with requests python scripts/65_round63_evaluate.py --reliability
uv run --with numpy --with requests python scripts/65_round63_evaluate.py --counterfactual
uv run --with numpy --with requests python scripts/66_round63_analysis.py
uv run --with numpy --with requests python scripts/67_round63_report.py
uv run --with numpy --with requests python scripts/test_run_006_3.py
```

# Any program (turnkey pipeline — pick a program, then these four steps)
# optional picker UI over all COCI programs:
uv run python scripts/70_build_program_picker.py   # -> outputs/program_catalog_picker.html
uv run python scripts/71_program_profile.py \
    --college CLOVIS --control 37286 --transcript clovis_2026-2027 --page 129
uv run --with numpy --with requests python scripts/72_program_retrieve.py \
    --profile outputs/program_37286/program_profile.json
uv run --with numpy --with requests python scripts/65_round63_evaluate.py \
    --config config_program_run.json \
    --plos outputs/program_37286/program_learning_objectives.csv \
    --inventory outputs/program_37286/soc_task_inventory.csv \
    --out outputs/program_37286
uv run --with numpy --with requests python scripts/73_program_report.py \
    --dir outputs/program_37286
uv run --with numpy --with requests python scripts/test_program_run.py

# Round 7 — three-program PLO / description / curriculum comparison
uv run --with numpy --with requests python scripts/75_prepare_run_007.py   # sources, zero API
uv run --with numpy --with requests python scripts/76_run_007_judging.py --dry-run   # packets + call plan, zero API
uv run --with numpy --with requests python scripts/test_run_007.py          # 37 preflight checks
uv run --with numpy --with requests python scripts/77_round7_budget.py      # budget from actual usage
# paid judging (executed 2026-11-05; only after the preflight suite passes):
uv run --with numpy --with requests python scripts/76_run_007_judging.py --execute
# bounded, cleanly-checkpointed batches (stop issuing new calls, then exit):
uv run --with numpy --with requests python scripts/76_run_007_judging.py --execute --max-seconds 330
# independent reliability re-draws and the final outputs:
uv run --with numpy --with requests python scripts/78_round7_reliability.py --dry-run   # list groups, zero API
uv run --with numpy --with requests python scripts/78_round7_reliability.py --limit 5    # checkpointed batches
uv run --with numpy --with requests python scripts/79_round7_report.py     # CSVs + MD + interactive HTML

Every API-calling step is **resumable and cached**: embedding vectors are keyed
by `sha256(model + text)`, chat responses by `sha256(full payload)`. Re-running
a step spends $0. `--dry-run` prints request counts and estimated cost without
calling anything. `budget.max_run_cost_usd` is checked before every request
against `cache/api_usage.jsonl`; each ledger row carries a `run` tag so a run
can report its own spend. **Budget ceiling history:** Rounds 1-6.3 ran under
the original **$2.00** cumulative cap (project spend reached $0.838 under it);
on 2026-11-02 the user lifted the ceiling ("the ceiling is unlimited"), so
`config.json.budget.max_run_cost_usd` now holds a permissive guard value —
spend is still recorded and reported on every run, never hidden.

## Outputs → deliverable mapping

### Round 1 (`outputs/`)

| This run | `agents.md` name |
|---|---|
| `program_profile.json` | same |
| `onet_items.csv` | same |
| `embedding_retrieval_matches.csv` | `embedding_matches.csv` |
| `candidate_soc_rankings.csv` | `candidate_socs.csv` |
| `task_gwa_judgments.csv` | `llm_item_judgments.csv` |
| `llm_soc_scores.csv` | same (all conditions, long format) |
| `soc_alignment_independent.csv`, `soc_alignment_grouped.csv`, `soc_alignment_results.csv` | `soc_alignment_results.csv` |
| `evaluation_comparison.csv`, `api_usage.csv` | extra |
| `reports/experiment_report.md` | `alignment_report.md` (identical copy) |
| `run_manifest.json` | same |

### Round 2 (`outputs/run_002/`, `reports/`)

`onet_task_activity_hierarchy.csv` · `onet_task_activity_hierarchy.json` ·
`hierarchical_llm_judgments.csv` · `hierarchical_soc_alignment.csv` ·
`program_objective_alignment.csv` · `round_001_vs_002.csv` · `api_usage.csv` ·
`reports/round_002_hierarchical_alignment.html` (filterable) ·
`reports/round_002_hierarchical_alignment.md` · `reports/round_002_methodology.md`

### Round 4 (`outputs/run_004/`, `reports/`)

`onet_task_dwa_context.csv` · `soc_occupation_profiles.csv` ·
`work_context_profiles.csv` (+ `work_context_detailed.csv`) ·
`prompt_input_audit.json` (+ sanitized packets A/B/C) ·
`condition_a_task_judgments.csv` · `condition_b_task_judgments.csv` ·
`condition_c_context_evaluations.csv` · `condition_scores.csv` ·
`task_coverage_results.csv` · `program_objective_alignment.csv` ·
`round_004_soc_alignment.csv` · `round_comparison.csv` ·
`reliability_results.csv` · `manual_review_worklist.csv` · `api_usage.csv` ·
`run_manifest.json` · `reports/round_004_task_centered_alignment.html` (sortable
+ filterable) · `reports/round_004_task_centered_alignment.md` ·
`reports/round_004_methodology.md`

### Round 5 (`outputs/run_005/`, `reports/`)

`onet_skill_knowledge_items.csv` (680 rows) · `skill_work_activities_context.csv`
(2,320 official Skills→GWA→DWA→task paths) · `skill_knowledge_profiles.csv` ·
`prompt_packet_round5_{skill,knowledge}.txt` ·
`skill_knowledge_judgments.csv` (679) · `skill_knowledge_judgments_draw2.csv`
(135) · `skill_knowledge_scores.csv` (24) ·
`skill_knowledge_alignment.csv` · `round_005_soc_alignment.csv` (the
three-component matrix) ·
`program_objective_alignment_skill_knowledge.csv` (120) ·
`reliability_results.csv` · `manual_review_worklist.csv` (85) ·
`api_usage.csv` · `api_usage_summary.json` · `run_manifest.json` ·
`reports/round_005_integrated_alignment.html` (Tasks / Skills / Knowledge
panels) · `reports/round_005_integrated_alignment.md` ·
`reports/round_005_methodology.md`

### Round 6 (`outputs/run_006/`, `reports/`)

`onet_soc_dwa_inventory.csv` (150 unique units) ·
`onet_task_dwa_links.csv` (198 official links) ·
`plo_dwa_judgments.csv` / `_draw2` / `plo_dwa_scores.csv` / `plo_dwa_alignment.csv`
· `course_dwa_judgments.csv` + `course_task_judgments.csv` (with `_draw2` and
scores) · `dwa_task_consistency.csv` · `coci_program_identity_review.csv` ·
`program_course_requirements.csv` · `course_source_inventory.csv` ·
`course_objectives_verified.csv` · `curriculum_pathway_evidence.csv` ·
`round_006_soc_comparison.csv` · `method_comparison.csv` ·
`manual_review_worklist.csv` (149) · `reliability_results.csv` ·
`api_usage.csv` · `api_usage_summary.json` · `run_manifest.json` ·
`reports/round_006_dwa_course_alignment.html` (sections A–G, filters for
SOC / target / evidence / judgment / course / keyword) ·
`reports/round_006_dwa_course_alignment.md` · `reports/round_006_methodology.md`

### Round 6.1 (`outputs/run_006_1/`, `reports/`)

`course_soc_attribution.csv` + `phase1_summary.json` (Phase 1, zero API) ·
`evidence_condition_manifest.csv` (offered excerpts, rule recomputation) ·
`condition_task_judgments.csv` (+ `_draw2`) · `condition_task_scores.csv` ·
`selectivity_comparison.csv` · `new_positive_matches.csv` ·
`negative_control_results.csv` · `manual_review_worklist.csv` ·
`reliability_results.csv` · `api_usage.csv` · `phase1_summary.json` /
`phase2_summary.json` · `run_manifest.json` · sanitized packets
`prompt_packet_round6_1_{a,b,c,d}.txt` ·
`reports/round_006_1_selectivity_test.html` (A–D comparison chart,
provenance, controls, reliability, eight decision answers).

### Round 6.2 (`outputs/run_006_2/`, `reports/`)

`program_source_verification.csv` · `program_learning_objectives.csv` ·
`soc_task_inventory.csv` · `positive_control_candidates.csv` ·
`experimental_conditions.json` (both rubric texts + hashes) ·
`strict_rubric_judgments.csv` (A1+B1) ·
`calibrated_rubric_judgments.csv` (A2+B2) ·
`course_sensitivity_judgments.csv` (A3) · `synthetic_judgments.csv` (SYN) ·
`rubric_comparison.csv` · `program_soc_alignment.csv` ·
`judgment_transitions.csv` · `reliability_results.csv` ·
`positive_label_stability.csv` · `manual_review_worklist.csv` (158) ·
`api_usage.csv` · `analysis_summary.json` · `run_manifest.json` ·
sanitized packets `prompt_packet_round6_2_{a1,a2,b1,b2}.txt` ·
`reports/round_006_2_positive_control_validation.html` (15 sections,
program/SOC/rubric/classification/search filters) / `.md` ·
`reports/round_006_2_methodology.md`.

### Round 6.3 (`outputs/run_006_3/`, `reports/`)

`baseline_judgment_inventory.csv` · `focused_evaluation_sample.csv` +
`sampling_manifest.json` · `task_action_object_context.csv` ·
`plo_action_object_context.csv` · `structured_alignment_judgments.csv`
(+ `adjudication_judgments.csv`, `reliability_judgments.csv`,
`counterfactual_transfer_test.csv`) · `historical_comparison.csv` ·
`judgment_transitions.csv` · `negative_control_audit.csv` ·
`positive_control_preservation.csv` · `reliability_results.csv` ·
`program_soc_alignment.csv` · `manual_review_worklist.csv` (74) ·
`api_usage.csv` · `analysis_summary.json` · `run_manifest.json` ·
sanitized packets `prompt_packet_round6_3_{eh,pca,ctf_1}.txt` ·
`reports/round_006_3_occupational_context_validation.html` (14 sections,
program/SOC/classification/transition/search filters) / `.md` ·
`reports/round_006_3_methodology.md`.

`agents.md` deliverable-name mapping for Round 5: `llm_item_judgments.csv` →
`skill_knowledge_judgments.csv`, `soc_alignment_results.csv` →
`round_005_soc_alignment.csv`, `alignment_report.md` →
`reports/round_005_integrated_alignment.md`.

### Round 7 (`outputs/run_007/`, `reports/round_007/`)

Three-program comparison: Madera PCA (43705), Reedley PCA (19456), Clovis HCA
(37286). Two measures stay separate and are never combined: **Program–Occupation
Relevance** (ordinal, one call per program/SOC) and **Documented Core Task
Coverage** (importance-weighted, `Σ IM×credit / Σ IM` over the fixed complete
denominator). `composite` is `not_computed`.

`program_profiles.csv` · `program_learning_objectives.csv` (13 PLOs) ·
`program_descriptions.csv` · `program_requirements.csv` (89 rows, each with a
verbatim source excerpt) · `curriculum_requirement_audit.csv` (unit math,
boundaries, the PLS 6/PLS 7 determination) · `course_evidence.csv` (79 rows;
Condition-C eligible: Madera 0, Reedley 2, Clovis 7) · `fixed_soc_panels.csv`
(10 + 10 + 12 SOCs) · `task_denominators.csv` (543 rows) ·
`occupation_summaries.csv` · `retrieval_comparison.csv` ·
`task_packets/<program>/<soc>/condition_{A,B,C}.json` ·
`relevance_packets/` · `api_call_plan.csv` · `task_judgments_by_condition.csv` ·
`occupation_relevance_judgments.csv` · `task_coverage_by_condition.csv` ·
`judgment_transitions.csv` · `evidence_attribution.csv` ·
`negative_control_audit.csv` · `manual_review_worklist.csv` ·
`reliability_results.csv` · `api_usage.csv` · `sample_prompts/<program>_{A,B,C}.txt` ·
`run_manifest.json` (preparation manifest preserved under `preparation`) ·
`run_status.json` · `dryrun_estimate.json`.

Reports: `reports/round_007/source_and_scope_review.md` (authoritative gate —
verified source facts, reuse audit, what is still open),
`preparation_status.md`, `methodology.md`,
`api_budget_recalculation.{md,json}`.

Reuse audit result: 270 historical Condition-A Task rows reused (Madera 90 over
6 SOCs, Clovis 180 over 9 SOCs) after exact packet/protocol/cache proof; the
rest are judged fresh. **Madera Condition C is a deterministic alias of B**
because no Madera course row is established as required in every pathway — its
curriculum-augmentation effect is reported as *not evaluable*, not as a
measured zero.

**Executed 2026-11-05 (`status=completed`).** 96/96 program/SOC/condition
groups, 1,629 Task judgments (543 × A/B/C) and 33/33 relevance judgments.
Importance-weighted panel coverage — Madera A/B/C `0.0000 / 0.0000 / 0.0000`,
Reedley `0.0444 / 0.0257 / 0.0347`, Clovis `0.0000 / 0.0000 / 0.0000`; all 29
positives belong to Reedley (28 PLO-tier, 1 required-course). Relevance stays
separate: 1 high (`11-9111.00`), 7 moderate, 12 low, 12 not_relevant, with both
negative controls `not_relevant` for all three programs. Final outputs add
`relevance_comparison.csv`, `condition_comparison.csv`,
`positive_evidence_index.csv`, `reliability_pairs.csv`,
`round_007_alignment_report.{md,html}` (interactive) and
`reliability_task_judgments.csv`.
Reliability draw 2 covered 58 groups / 970 paired Tasks at `temperature 0.30`
with an independent salt: **73.5% exact label agreement, 98.6%
positive-vs-zero**. Verify the whole result set with
`scripts/80_verify_round7_results.py` (offline, exits non-zero on any failure).

### Any program (`outputs/program_<control>/`)

`program_profile.json` (identity + verbatim PLOs) ·
`program_learning_objectives.csv` (judge schema) ·
`program_source_verification.csv` (transcript SHA-256 + outcome texts) ·
`embedding_retrieval_matches.csv` · `candidate_soc_rankings.csv` ·
`soc_task_inventory.csv` (retrieved top-10 + protocol negative controls) ·
`structured_alignment_judgments.csv` · `structured_alignment_scores.csv` ·
`task_coverage_results.csv` · `matched_evidence.csv` ·
`manual_review_worklist.csv` · `alignment_report.html` ·
`run_manifest.json` · `metadata_normalization.json` (audited metadata-only
fix).  Reliability repeat lives in `outputs/program_<control>_reliability/`.

## Key definitions

* **Eligible Core tasks**: `task_statements.task_type = 'Core'` with an
  unsuppressed `IM` rating. In O*NET 31.0 `Core` already implies `IM ≥ 3.0`
  and `RT ≥ 67` (verified: min Core IM 3.00, min Core RT 67), so both candidate
  definitions select the same set.
* **Eligible important GWAs**: `work_activities.scale_id='IM'`,
  `data_value ≥ 3.0`, excluding `recommend_suppress='Y'` / `not_relevant='Y'`.
* **Hierarchy**: `tasks_to_dwas` (many-to-many) → `gwas_to_iwas_to_dwas`
  (`dwa_element_id` is the PK, so one GWA/IWA pair per DWA) → `gwas_to_iwas`.
  IWAs/DWAs carry **no** O*NET importance rating and never enter a denominator.
  GWAs below the threshold may still parent eligible tasks; they are marked
  contextual and excluded from GWA scoring.
* **Round 1 retrieval score**: mean over the four objectives of the maximum
  cosine similarity to any eligible Core task of the SOC; ties broken by
  objective breadth (≥ 0.50), title-only baseline, then SOC code. GWA
  similarity is recorded but never ranks candidates.
* **Round 2 primary metric**:
  `combined = (Σ unique task credits + Σ unique GWA credits) / (n_tasks + n_gwas)`,
  with a **hierarchy-constrained sensitivity** variant that caps each eligible
  GWA's credit at the mean credit of its eligible descendant tasks.
* **Program Objective Alignment** (reverse direction) = Σ over the 4 objectives
  of that objective's highest task credit ÷ 4; GWA-only evidence reported
  separately.
* **Round 4 primary metric**: `TaskCoverage = Σ(importance × credit) /
  Σ(importance)` over eligible Core Tasks only, with unweighted coverage
  reported alongside. GWAs, IWAs, DWAs and Work Context receive **no**
  matching credit; Work Context is classified
  (`compatible` / `partially_compatible` / `incompatible` /
  `insufficient_evidence`) and never turned into a percentage.
* **Round 5 metrics** (config_run_005.json): `SkillAlignment` and
  `KnowledgeAlignment` = `Σ(IM × credit) / Σ(IM)` over *important* elements
  (`IM ≥ 3.0`, unsuppressed), reported with unweighted and all-rated
  sensitivity variants. Importance (`IM`) is 1–5 and is the only weight;
  Level (`LV`) is 0–7, descriptive only. The task column is Round 4
  Condition B, copied unchanged. **No composite Task/Skill/Knowledge number
  exists** (`composite = not_computed`); a knowledge match never counts as
  task performance, and Skills are rated at occupation level — the official
  `*_skills_to_work_activities` tables map a skill to a **GWA**, never to a
  task, so path notes are interpretive context only. Empty denominators are
  `not_evaluable`, never 0% (45-2092.00 knowledge has no `IM ≥ 3.0` element).
* **Round 6 (DWA) metrics**: one evaluation unit = one unique
  `(onetsoc_code, dwa_element_id)` derived only from official O*NET links
  (150 units from 198 links; judged once per condition).
  `DWA alignment = Σ credit / n units` (unweighted — O*NET publishes no
  occupation-specific DWA importance); the optional
  `derived_weighted_sensitivity` splits each linked Core Task's IM equally
  across its DWA links so weights sum to that SOC's task-importance total.
  DWAs and Core Tasks are judged in separate prompts and **no credit ever
  transfers** between them (`dwa_task_consistency.csv` is diagnostic only).
  Course evidence tiers: 1 course objective > 2 content > 3 assessment >
  4 catalog description; only tier 4 was available, so Conditions B/C are
  tier-4-only and Condition C is provisional partial coverage. Four
  conditions A/B/C/R4 are reported side by side with
  `composite = not_computed`.
* **Round 6.1 (selectivity stress test) metrics**: the six-label rubric
  (direct 1.0 / partial 0.5 / `supporting_knowledge` / `topical_similarity` /
  `none` / `uncertain` = 0.0) replaces the four-label rubric **only inside
  this stress test**, so its numbers are not comparable to Round 4/6
  coverage; the coverage formula and eligibility rules are unchanged
  (`Σ(importance × credit) / Σ(importance)`). Evidence offered per task is
  capped identically in all four conditions by a fixed non-LLM lexical rule
  (max 2 excerpts × 500 chars, verbatim-validated), the four PLOs are always
  available, and condition D is always labelled
  `stress_test_all_listed_courses`. Negative controls are diagnostics: a
  non-zero control score is a specificity failure to review, never a
  recommended occupation.
* **Program identity**: **resolved for Round 6 only — Madera Community
  College, control number 43705, major M.8281.CA, catalog 2026-2027 p.182**
  (four independent anchors, 21/21 courses matched; Reedley 19456 and Merced
  16654 excluded). Through Round 5 it was unverified — three active COCI
  records are titled
  *Pest Control Advisor* (Merced 16654, Reedley 19456, Madera 43705), all
  42-unit Certificates of Achievement; college/control number left null and
  TOP/CIP held out of every prompt.
* **Round 6.2 rubric calibration**: two rubrics, one variable at a time.
  **Strict** = the Round 6.1 prompt record imported byte-for-byte; it is not
  uniformly insensitive (23 EH positives, 7/10 SOCs) but it never credits
  the knowledge-worded PCA program (0 positives, 58 knowledge/topical
  labels) and leaked 2 positives onto a distant control. **Calibrated**
  separates *does the curriculum document the intended competency* from
  *has an individual performed it*: EH 31 positives / 10 SOCs, PCA 1
  positive / 1 SOC, 95 labels changed (11 → positive, 2 ← positive).
  Direct requires action + object + context; partial must state what is
  missing; knowledge-only/topical/none/uncertain stay 0.0. Reliability on
  the re-drawn sample: 75.1% exact but **98.6% positive-vs-nonpositive**,
  positive retention 91.3% (21/23) — versus Round 6.1's 0/2.
* **Round 6.3 action–object–context rule**: two-stage judging plus a
  deterministic validator. A positive now requires action
  {exact, substantive_equivalent, component}, object
  {exact, occupationally_equivalent, meaningful_subcomponent}, compatible
  context, explicit-action (direct) or explicit-action/component (partial)
  specificity, non-empty supported requirement ids disjoint from missing
  ids, and cross-domain transfer only with an object match — otherwise the
  row is downgraded to `uncertain` with credit 0.0 and routed to review.
  One documented revision was made after the focused pass (partial may
  rest on explicit-action specificity) and re-applied deterministically to
  all rows. Results: EH 11.42% → **7.04%** pooled (31 → 16 positives; 15
  retained / 17 removed / 1 created), PCA 0.33% → **0.00%**, both negative
  controls **0.00% with zero positive rows**, all three audited
  Accounting/Software matches → `topical_similarity`.
* **Crosswalk**: `crosswalk_pending` — no TOP-to-SOC crosswalk file exists in
  this project. Nothing crosswalk-derived entered any prompt.

## Credentials

`.Renviron` holds two keys (`OPENROUTER_EMBEDDING_API_KEY`,
`OPENROUTER_CHAT_API_KEY`); Python does not read `.Renviron`, so
`openrouter_client.load_dotrenviron()` parses it. Keys are only ever passed as
an `Authorization` header — never printed, logged, or written to any output
(tested by both suites).

## Current status (updated 2026-11-05)

* Round 1: `reports/experiment_report.md`, `outputs/run_manifest.json`.
* Round 2: `reports/round_002_hierarchical_alignment.html` / `.md`,
  `reports/round_002_methodology.md`.
* Round 4: `reports/round_004_task_centered_alignment.html` / `.md`,
  `reports/round_004_methodology.md` — **Condition B is the current
  task-alignment baseline**; headline results and limitations in
  `docs/RESEARCH_STATE.md`.
* Round 5: `reports/round_005_integrated_alignment.html` (Tasks / Skills /
  Knowledge panels) / `.md`, `reports/round_005_methodology.md` — three
  independent percentages, **no composite score**; component rankings
  disagree strongly (e.g. 37-2021.00 is task #2 / knowledge #1 but skill #6;
  45-2091.00 scores 0.0% on both new components), and **0 of 61 positive
  knowledge matches** were flagged as establishing task performance.
* Round 3 does not exist in this project — its stricter rubric shipped inside
  Round 4 (documented in `outputs/run_004/prompt_input_audit.json`).
* Prompt-input audit finding: **Rounds 1 and 2 already included the full SOC
  description.**
* Round 6: `reports/round_006_dwa_course_alignment.html` / `.md`,
  `reports/round_006_methodology.md` — four conditions (A PLO→DWA 3/150,
  B course→DWA 17/150, C course→Task 29/174, R4 PLO→Task 44/174), no
  credit transfer, no composite; headless-rendered with live filters.
* Round 6.1: `reports/round_006_1_selectivity_test.html` — four evidence
  conditions x 6 SOCs (4 pilot + 2 negative controls). **Expanding the
  course pool raised zero-credit labels, not defensible task credit**: PLOs
  alone 0 positives, +4 specialised courses 0, +10 required 1 partial,
  all 21 listed 1 partial (a *different* task than C), while
  knowledge-only / topical-only labels rose from 34 → 39 → 41 → 41.
  Negative controls (Accountants, Software Developers) stayed at 0
  positives in every condition. Both new positives were
  `required_course`-sourced (no optional-only credit) and **neither
  reproduced** on the independent re-draw (`partial → supporting_knowledge`)
  — 85.5% label agreement over 69 repeated tasks.
* Round 6.2: `reports/round_006_2_positive_control_validation.html` /
  `.md`, `reports/round_006_2_methodology.md` — two programs × two rubrics
  × 10 occupations, 628 primary judgments + 157 A3 + 15 synthetic;
  strongest EH alignment on 37-3011.00 (24.9%), 37-1012.00 (19.8%),
  17-1012.00 (19.1%); PCA credited only 19-1013.00 (3.0%); the
  calibrated rubric still put 3 partials on the two distant controls (all
  from `eh_ca_lo03` cost-estimate/client wording), and A3's course
  evidence removed that control leakage while keeping the total at 31.
* Round 6.3: `reports/round_006_3_occupational_context_validation.html` /
  `.md`, `reports/round_006_3_methodology.md` — 314 structured judgments,
  128 adjudication rows, 64 reliability rows, 36 counterfactual pairs.
  Reliability on the corrected labels: 57.8% exact, 89.1%
  positive-vs-zero, 57.1% positive retention (8/14) over 64 repeated
  judgments — **lower stability than Round 6.2's 91.3%**, reported as a
  limitation. Counterfactual test: 11/11 same-object pairs kept credit,
  1/25 cross-object pairs leaked (a coordination→supervision partial).
* **Turnkey program pipeline (new, 2026-11-02)** — pick any program and run
  it end-to-end: `70_build_program_picker.py` (browser filter over all 3,135
  COCI programs by college / TOP / title / award, with per-program PLO-source
  availability), `71_program_profile.py` (transcript → verified profile,
  11 structural checks), `72_program_retrieve.py` (Round 1 retrieval formula
  generalised to N objectives + protocol negative controls), the parameterised
  `65_round63_evaluate.py --config/--plos/--inventory/--out`, then
  `73_program_report.py` + `74_program_reliability.py`. First executed on
  **Clovis Health Care Administration A.S.** (control 37286, major
  C.4501.AS, 2 PLOs from `clovis_2026-2027/page_129`): 10 retrieved SOCs +
  2 controls, 221 Core Tasks judged, **0 positive matches — Task Coverage
  0.0% on all 12 occupations** (labels: 178 topical, 23 knowledge-only,
  20 none), controls clean, and the zero result reproduced on an independent
  temperature-0.3 re-draw (**100% positive-vs-zero agreement**, 67.0% exact
  label agreement — all 73 disagreements were *within* zero credit). The two
  PLOs are one knowledge-worded and one broad ("manage and lead health care
  organizations"), so the AOC rubric finds topical/knowledge overlap but no
  documented task-level competency — an honest zero, not an absent program.
  Retrieval stage validated separately against the known-good Environmental
  Horticulture program: **5 of its 8 known SOCs land in the retrieved top-10**
  (ranks 2–6, plus 13 and 15), negative controls at ranks 546/661 of 910;
  for HCA the controls sit at 236/385. Report:
  `outputs/program_37286/alignment_report.html`.
* Tests: `test_pipeline.py` 66/66, `test_run_002.py` 40/40,
  `test_run_004.py` 49/49, `test_run_005.py` 79/79,
  `test_run_006.py` 78/78, `test_run_006_1.py` 74/74,
  `test_run_006_2.py` 129/129, `test_run_006_3.py` 109/109,
  `test_program_run.py` 64/64, `test_run_007.py` 36/36 (**724 checks
  total**). API spend **$0.8952**
  cumulative (Rounds 1–6.3 = $0.7627 under the original $2.00 cap; the
  Clovis pipeline added $0.1325 across 29 calls: primary judging $0.0752 /
  15 chat calls, reliability repeat $0.0573 / 12 calls, 2 embedding batches
  $0.00004). Provenance note: the 15 primary chat calls carry the stale
  `run_006_3` ledger tag because that process had loaded the pre-patch
  module — today's spend is identified by timestamp and by the audited
  `metadata_normalization.json`. The $2.00 ceiling was
  **lifted by user instruction on 2026-11-02 — unlimited from here**, with
  spend still recorded in `cache/api_usage.jsonl` and reported every run.
* **Round 7 (prepared 2026-11-05; paid judging not started)** — Madera PCA
  (43705) vs Reedley PCA (19456) vs Clovis HCA (37286), comparing PLO-only
  evidence (A), the same PLOs plus the official program description as context
  (B), and B plus verified all-pathway required-course excerpts (C).
  Program–Occupation Relevance and importance-weighted Documented Core Task
  Coverage stay separate; **no composite score**. Sources, panels and
  denominators were regenerated from the catalog PDFs and O*NET 31.0: 10-SOC
  shared PCA panel + 12-SOC HCA panel, 543 denominator rows, every one of the
  89 curriculum rows carrying a verbatim source excerpt. Reedley's PLS 6/PLS 7
  were determined required in every pathway from the published structure
  (fixed 6-unit group, no Select marker, 9+6+12+6+9 = 42.0, outside the final
  selection rule); Madera keeps all 21 rows `listed_not_proven_required`, so
  **its Condition C is a deterministic alias of B** and the
  curriculum-augmentation effect is reported as *not evaluable* there rather
  than as a measured zero. Reuse audit: **270** historical Condition-A rows
  reused (Madera 90 over 6 SOCs, Clovis 180 over 9 SOCs) only after exact
  packet + cache-payload + protocol proof; Reedley has none. The preflight
  suite caught four fatal runner defects — undefined `main()`, a task
  validator whose success return was read as an error list (every paid call
  would have been rejected), Madera reuse rows keyed by the legacy `PCA` id
  and silently dropped, and Condition C executed independently despite having
  no verified course evidence — all fixed. Budget is uncapped by user
  instruction; `reports/round_007/api_budget_recalculation.md` prices the plan
  at $0.18 (rate card) / **$0.51 (observed unit costs)** / $1.14
  (conservative ceiling). Start with
  `reports/round_007/source_and_scope_review.md`.