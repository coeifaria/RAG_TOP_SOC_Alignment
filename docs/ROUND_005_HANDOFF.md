# ROUND_005_HANDOFF — RAG_TOP_SOC_Alignment

Handoff written 2026-10-28 at session end (the Round 1/2/4 experiments
ran 2026-10-23; verification below was re-run 2026-10-28). Every path below was verified to
exist at writing time; no API key values appear in this document. Read this
file plus `docs/RESEARCH_STATE.md`, `README.md` and `agents.md` before writing
any code. Nothing here requires conversation history.

> **UPDATE 2026-10-28, later session: Round 5 has been executed.** §14 below
> is the specification as written *before* the run; the actual record,
> results, file inventory and remaining work are in **§15** and **§16** at the
> end of this file. Read §15/§16 first.

---

## 1. Project purpose and research questions

**Objective.** Map California community college COCI programs to O*NET-SOC
occupations using program learning objectives, embeddings, occupation-specific
tasks, and LLM-based evidence evaluation — as a reproducible, auditable
experiment, not a production crosswalk.

Research questions carried through the rounds:

1. How strongly does the program prepare a student for each candidate O*NET-SOC
   occupation? (LLM 0–10 judgment)
2. What proportion of the occupation's important tasks/work activities do the
   documented learning objectives support? (deterministic coverage %)
3. What proportion of the program's learning objectives supports each
   occupation? (reverse-direction Program Objective Alignment)
4. Do the recommendations agree with an existing TOP-to-SOC crosswalk?
   (**pending** — no crosswalk file exists in this project)
5. How do evaluation designs (independent vs grouped prompts; flat vs
   hierarchical evidence; with vs without the SOC description) change results?

Standing rules from `agents.md` that still bind Round 5:

- Never modify `db_31_0_mysql/`, `COCI-Program-Export-2026-10-21.csv`,
  `pca_program_extraction_csvs/` or the screenshot.
- Never print, log, or write credential values into any output.
- Keep COCI TOP/CIP codes out of retrieval and judging prompts.
- Coverage % ≠ demonstrated competency; report `not_evaluable` rather than 0%
  for missing denominators.

## 2. Project directory structure (actual, verified)

```text
C:\Users\if001\Documents\CoE\codingspace\RAG_TOP_SOC_Alignment\
├── agents.md                    # standing project instructions (read first)
├── README.md                    # reproduce steps, deliverable-name mapping
├── IDEA.md                      # one-line original idea
├── config.json                  # shared knobs: models, $2.00 cap, retrieval
├── config_run_002.json          # Round 2 identity/metrics
├── config_run_004.json          # Round 4 conditions/metrics/WC dimensions
├── .gitignore                   # ignores .Renviron, cache/, outputs/, reports/
├── .Renviron                    # TWO OpenRouter keys (never print; not in git)
├── COCI-Program-Export-2026-10-21.csv
├── Screenshot 2026-10-23 122926.png
├── db_31_0_mysql/db_31_0_mysql/ # 45 raw O*NET SQL files + Read Me.txt
├── pca_program_extraction_csvs/ # 3 prepared CSVs (program/lo/requirements)
├── cache/                       # sqlite, embeddings, chat caches, spend ledger
├── scripts/                     # 20 Python files (14 pipeline + 3 tests + 3 helpers)
├── outputs/                     # Round 1 (+ run_002/, run_004/)
├── reports/                     # Round 1, 2 and 4 reports (canonical location)
└── docs/                        # this handoff + research state summary
```

Pipeline scripts (numbered by round):

| Round | Scripts |
|---|---|
| shared | `scripts/onet_sqlite.py`, `scripts/openrouter_client.py` |
| setup | `01_build_onet_db.py`, `02_extract_items.py` |
| 1 | `03_embed_retrieve.py`, `04_llm_evaluate.py`, `05_coverage_report.py` |
| 2 | `10_build_hierarchy.py`, `11_hier_evaluate.py`, `12_hier_coverage.py`, `13_hier_report.py` |
| 4 | `20_prompt_audit.py`, `21_build_task_dataset.py`, `22_task_evaluate.py`, `23_task_coverage.py`, `24_task_report.py` |
| tests | `test_pipeline.py`, `test_run_002.py`, `test_run_004.py` |

Documentation-only note: `outputs/run_manifest.json` records SHA-256 hashes of
`agents.md` and `config.json` **as they were when Round 1 executed**. `agents.md`
and `README.md` were updated at session close, so the recorded `agents.md` hash
no longer matches the current file. That is expected — the change is prose
only; no calculation, output or parameter changed.

Known non-issue: three Round 2 report files also sit **byte-identical** in the
project root (`round_002_hierarchical_alignment.html/.md`,
`round_002_methodology.md`). Canonical copies are in `reports/`; scripts only
ever write to `reports/`. Left in place deliberately — no destructive cleanup
was performed.

## 3. Python environment and execution

- Host: Windows 11; shell is **git-bash/MSYS** (POSIX syntax; pass native
  tools `C:/Users/...` style paths — MSYS path translation is disabled).
- Python: system `python` is 3.11.15; `uv run python` uses a uv-managed
  interpreter. **All documented commands use `uv`.**
- `uv` is installed at `%LOCALAPPDATA%\hermes\bin\uv`. R 4.5.1 exists but the
  pipeline is **Python** — keep it that way for comparability.
- Only two third-party dependencies, injected per run (no requirements file):
  `numpy` and `requests`.

```bash
cd "C:/Users/if001/Documents/CoE/codingspace/RAG_TOP_SOC_Alignment"

# one-time / rarely needed
uv run python scripts/01_build_onet_db.py                      # full rebuild
uv run python scripts/01_build_onet_db.py --append --tables work_context_categories
uv run python scripts/02_extract_items.py

# Round 5 will need (NOT yet done — see §14):
#   uv run python scripts/01_build_onet_db.py --append --tables <new tables>

# API-calling steps always take --dry-run first
uv run --with numpy --with requests python scripts/<script>.py --dry-run
```

Conventions: outputs are deterministic and re-runnable; every API step is
cached by payload hash, so a rerun of a completed step costs $0.

## 4. Data source inventory — authoritative O*NET 31.0 files

Directory: `db_31_0_mysql/db_31_0_mysql/` (O*NET 31.0, August 2026 release,
45 `.sql` files + `Read Me.txt`). Their SHA-256 hashes are recorded in
`cache/onet31_build.json`; all still match at handoff.

Loaded into `cache/onet31.sqlite` (verify before assuming):

| Table | Rows | Round used |
|---|---:|---|
| `occupation_data` | 1,016 | all |
| `task_statements` | 18,838 | all |
| `task_ratings` | 165,780 | all |
| `work_activities` | 74,702 | 1, 2 |
| `content_model_reference` | 3,006 | all |
| `scales_reference` | 33 | all |
| `tasks_to_dwas` | 24,087 | 2, 4 |
| `gwas_to_iwas` | 332 | 2, 4 |
| `gwas_to_iwas_to_dwas` | 2,087 | 2, 4 |
| `work_context` | 305,389 | 4 |
| `work_context_categories` | 281 | 4 |

**Not yet loaded (needed for Round 5):**

| Raw file | Table | Rows | Elements | Scales |
|---|---|---:|---|---|
| `22_knowledge.sql` | `knowledge` | 60,060 (30,030 IM + 30,030 LV) | **33, `2.C.*`** | `IM` (1–5), `LV` (0–7) |
| `24_essential_skills.sql` | `essential_skills` | 18,200 (9,100 IM + 9,100 LV) | 10, `2.A.*` | `IM`, `LV` |
| `25_transferable_skills.sql` | `transferable_skills` | 45,500 (22,750 IM + 22,750 LV) | 25, `2.B.*` | `IM`, `LV` |

All three share the same column shape as the other rating tables
(`onetsoc_code, element_id, scale_id, data_value, n, standard_error,
lower/upper_ci_bound, recommend_suppress, not_relevant, date_updated,
domain_source`).

> **Schema traps, verified in this release:**
> 1. **Knowledge element IDs are `2.C.*`, not the classic `3.*`.** The
>    `content_model_reference` domain prefixes are: `1.` abilities (152),
>    `2.` skills **and knowledge** (260; `2.A`=13, `2.B`=31, `2.C`=42, `2.D`=21,
>    `2.E`=152), `3.` (20 leftover nodes), `4.` work activities (2,559),
>    `5.` (10), `6.` (5). Join names/descriptions on `element_id`.
> 2. `scripts/onet_sqlite.py` `TABLE_TO_FILE` has **no mapping yet** for
>    `knowledge`, `essential_skills`, `transferable_skills` — add the three
>    mappings (file numbers above), then use `--append --tables ...`. Nothing
>    has been loaded for Round 5.
> 3. `IM` = Importance (1–5), `LV` = Level (0–7), `RT` = Relevance of Task
>    (0–100). Never count rating rows as distinct items: one row per
>    `(onetsoc_code, element_id, scale_id)`.

Other verified facts: `task_type='Core'` already implies IM ≥ 3.0 and RT ≥ 67
in 31.0; `dwa_element_id` is the primary key of `gwas_to_iwas_to_dwas`; 174/174
eligible Core Tasks across the ten SOCs resolve to a complete
GWA→IWA→DWA chain.

## 5. Program and learning-objective files

| Purpose | Path |
|---|---|
| Program record (title, major `M.8281.CA`, award, description, units) | `pca_program_extraction_csvs/pca_programs.csv` |
| **Four learning objectives** (`pca_m8281ca_lo01`–`lo04`) | `pca_program_extraction_csvs/pca_learning_outcomes.csv` |
| Course requirements (held out of all rounds so far) | `pca_program_extraction_csvs/pca_program_requirements.csv` |
| Source catalog screenshot | `Screenshot 2026-10-23 122926.png` |
| COCI inventory (3 same-titled records; identity unverified) | `COCI-Program-Export-2026-10-21.csv` |
| Built program profile used by every script | `outputs/program_profile.json` |

Join key: `program_key = pca_m8281ca`. Objectives were re-read against the
screenshot and match verbatim (`input_quality = verified`). Program `college`
and `coci_control_number` are intentionally null — do not manufacture them.

## 6. Embedding model and cache

- Model: **`voyageai/voyage-4-large`** (`config.json` → `models.embedding`),
  1024-dim, endpoint `POST https://openrouter.ai/api/v1/embeddings`, uses the
  **embedding** credential, listed rate $0.12/M input.
- Cache: `cache/embeddings/voyageai_voyage-4-large/`
  - `keys.json` — 13,152 keys = `sha256(model + "\x00" + text)`
  - `vectors.npy` — (13152, 1024) float32, all unit-norm
- Content: 14,071 eligible Core Task texts + 41 GWA texts + 5 program queries.
- Cache is keyed by **model + text**, so Round 5 reuses it for any re-run of
  Round 1/2 retrieval. Skills/Knowledge texts would be new text and would cost
  embedding money (≈ $0.01–0.03 for ~45 short element texts — negligible).
- Client: `scripts/openrouter_client.py` → `EmbeddingCache`.

## 7. OpenRouter API configuration (names only)

`.Renviron` at the project root contains exactly two variables:

- `OPENROUTER_EMBEDDING_API_KEY` — embeddings endpoint only.
- `OPENROUTER_CHAT_API_KEY` — chat completions only.

Python does **not** read `.Renviron`; `openrouter_client.load_dotrenviron()`
parses it. Keys are only ever attached as an `Authorization` header. Never
print them, never write them into prompts, logs, reports or this handoff —
all three test suites assert that no key value appears in any output.

Endpoints: `https://openrouter.ai/api/v1/embeddings`,
`https://openrouter.ai/api/v1/chat/completions`.

Budget: `config.json` → `budget.max_run_cost_usd = 2.00`, checked against
`cache/api_usage.jsonl` **before every call**. Ledger rows are tagged with
`run` (`run_001`/`run_002`/`run_004`); rows written before tagging are
attributed to `run_001`. Cumulative at handoff: **$0.208944** (Round 4:
$0.079872 / 38 calls).

## 8. LLM judge configuration

- Judge: **`openai/gpt-6-luna`** (`config.json` → `models.judge`), $0.10/M
  input, $0.50/M output, 1.05M context.
- Endpoints: chat completions only; `response_format: json_object`;
  temperature **0** for primary runs, **0.3** only for reliability re-draws;
  `max_tokens` 16,000–64,000 depending on round.
- Prompt versions: `pca_eval_v1.0` (R1), `pca_hier_v1.0` (R2),
  `pca_task_v1.0` (R4) — recorded per row in every judgment file and in the
  manifests.
- **Changing coding agents must not change the judge.** `openai/gpt-6-luna` is
  the experimental constant; a different judge would break comparability with
  Rounds 1/2/4 and must be an explicit, separate decision.
- Optional second judge / adjudication judge remain **off** (see `agents.md`).
- Chat caches: `cache/llm_responses` (24 files, R1),
  `cache/llm_responses_run_002` (13), `cache/llm_responses_run_004` (38).
  Cached responses are keyed by the full payload hash (plus a local salt for
  reliability draws), so re-running a completed call spends $0.

## 9. Experiment history and completed results

| Round | Status | Notes |
|---|---|---|
| **1 — initial matching** | complete, 66/66 tests | Voyage retrieval → top 10 SOCs; Core Tasks + GWAs judged as two flat lists; independent (10) + grouped (10) + grouped-reversed (10) conditions. **Grouped evaluation was order-sensitive** (mean \|Δ\| 1.70, max 4.0) → grouped prompts abandoned afterwards. |
| **2 — hierarchical matching** | complete, 40/40 tests | Official GWA→IWA→DWA→Task structure; 174/174 eligible Core Tasks fully mapped, 0 join disagreements, 22 multi-path tasks judged once; tasks+GWAs still separate components of a pooled score plus a hierarchy-constrained sensitivity metric. |
| **3 — stricter rubric** | **never executed** | Proposed, then folded into Round 4. **No Round 3 artifacts exist. Do not invent results.** |
| **4 — task-centered** | complete, 49/49 tests | GWA credit removed from the primary metric; Conditions A/B/C on the same 10 SOCs; 174/174 tasks judged in A and B; 90 Work Context dimension rows; 81-row manual-review worklist; reliability re-draws on 2 SOCs. |

Round 4 headline (Condition B baseline), verified against
`outputs/run_004/round_004_soc_alignment.csv`:

| Rank | SOC | Occupation | Weighted Task Coverage |
|---|---|---|---:|
| 1 | 19-1013.00 | Soil and Plant Scientists | 21.3% |
| 2 | 37-2021.00 | Pest Control Workers | 21.0% |
| 3 | 17-2021.00 | Agricultural Engineers | 16.8% |
| 4 | 19-1031.00 | Conservation Scientists | 14.3% |
| 5 | 45-2092.00 | Farmworkers and Laborers | 12.3% |
| 6 | 19-4012.01 | Precision Agriculture Technicians | 11.2% |
| 7 | 37-1012.00 | Landscaping/Groundskeeping Supervisors | 10.9% |
| 8 | 45-1011.00 | Farming/Fishing/Forestry Supervisors | 9.4% |
| 9 | 45-2091.00 | Agricultural Equipment Operators | 6.4% |
| 10 | 37-3012.00 | Pesticide Handlers and Applicators | 5.0% |

Key findings: 44/174 tasks positive (1 `direct`, 43 `partial`, 130 `none`);
Round 1/2 already sent the full SOC description (prompt-input audit); adding
the description in Round 4 changed 20/174 labels (12 positive→none, 7
none→positive); Work Context gave all ten SOCs the same overall fit
(`partially_compatible`); rankings changed because of judgments, not weighting
(weight effect stayed within ±1.2 pp).

**Limitations to keep stating:** judgments not independently validated; only
one `direct` task; partial credit often reflects supporting knowledge rather
than demonstrated performance; Work Context non-discriminating overall; SOC
set frozen since Round 1; program↔COCI identity unverified (3 same-titled
records); crosswalk comparison pending; four objectives ≠ whole curriculum.

## 10. Round 4 task-scoring formula and rubric (the current baseline)

**Formula** (deterministic, in `scripts/23_task_coverage.py`; never ask the LLM
to do arithmetic):

```text
TaskCoverage (headline) = Σ(importance × credit) / Σ(importance)   # Condition B
UnweightedTaskCoverage  = Σ(credit) / n_eligible_Core_Tasks
ProgramObjectiveAlignment = Σ(best task credit per learning objective) / 4
credits: direct = 1.0, partial = 0.5, none = 0.0, uncertain = 0.0
denominator = eligible Core Tasks ONLY (no GWA/IWA/DWA/Work Context column exists)
```

**Rubric** (verbatim text lives in `scripts/22_task_evaluate.py` → `RUBRIC`):

- `direct` 1.0 — objective establishes a competency substantially equivalent
  to the principal occupational action, or a clearly specified
  knowledge-based responsibility the task genuinely requires.
- `partial` 0.5 — a specific, meaningful *component* only; subject familiarity
  is insufficient.
- `none` 0.0 — no substantive support.
- `uncertain` 0.0 — ambiguous wording, kept distinct from `none`.

Every `direct`/`partial` must return: `supporting_objective_ids`,
`evidence_quote` (**validated programmatically as an exact verbatim substring
of a cited objective**), `principal_occupational_action`,
`supported_competency`, `missing_competency`, `explanation`. Evidence may
never come from the occupation description, title, task text, DWA/IWA/GWA
text, or a presumed license. Knowledge-oriented objectives are not downgraded
for words like "understand" — what the *task* requires decides the label.

**Conditions:** A = program + tasks + DWAs (no description); **B = A + full
SOC description = current baseline**; C = B's judgments + Work Context →
suitability classification only, may not touch task judgments or coverage.

## 11. Existing test commands

```bash
cd "C:/Users/if001/Documents/CoE/codingspace/RAG_TOP_SOC_Alignment"
uv run --with numpy --with requests python scripts/test_pipeline.py   # Round 1: 66/66
uv run --with numpy --with requests python scripts/test_run_002.py    # Round 2: 40/40
uv run --with numpy --with requests python scripts/test_run_004.py    # Round 4: 49/49
```

All three passed at handoff (155 checks total) and must stay green — they
assert Round 1/2 artifacts are untouched as well. Round 4's suite also
recomputes coverage from the judgments, re-verifies DWA joins against the
database, checks Work Context scale bounds/units, and asserts no report number
disagrees with its CSV.

## 12. Reports and output files

**Reports (canonical location `reports/`):**

| File | Round |
|---|---|
| `experiment_report.md` (= `alignment_report.md`, identical copy) | 1 |
| `round_002_hierarchical_alignment.html` / `.md`, `round_002_methodology.md` | 2 |
| `round_004_task_centered_alignment.html` (sortable + filterable, task-centered), `round_004_task_centered_alignment.md`, `round_004_methodology.md` | 4 |

**Round 1 outputs (`outputs/`):** `program_profile.json`, `onet_items.csv`
(51,422 rows), `candidate_soc_rankings.csv` (910 SOCs),
`embedding_retrieval_matches.csv`, `task_gwa_judgments.csv` (1,383),
`soc_alignment_results.csv`, `llm_soc_scores.csv`, `evaluation_comparison.csv`,
`api_usage.csv`, `run_manifest.json`.

**Round 2 outputs (`outputs/run_002/`):** `onet_task_activity_hierarchy.csv`
/ `.json`, `hierarchical_llm_judgments.csv` (461),
`hierarchical_soc_alignment.csv`, `program_objective_alignment.csv`,
`round_001_vs_002.csv`, `api_usage.csv`, `hierarchy_stats.json`.

**Round 4 outputs (`outputs/run_004/`, 25 files):** the 14 required deliverables
(`onet_task_dwa_context.csv`, `soc_occupation_profiles.csv`,
`work_context_profiles.csv`, `prompt_input_audit.json`,
`condition_a_task_judgments.csv`, `condition_b_task_judgments.csv`,
`condition_c_context_evaluations.csv`, `task_coverage_results.csv`,
`program_objective_alignment.csv`, `round_004_soc_alignment.csv`,
`round_comparison.csv`, `manual_review_worklist.csv`, `api_usage.csv`,
`run_manifest.json`) plus `work_context_detailed.csv`,
`condition_scores.csv`, `reliability_results.csv`,
`condition_{a,b}_task_judgments_draw2.csv`, `api_usage_summary.json` and five
sanitized prompt-packet samples.

## 13. Pending research issues

1. **Manual review** of `outputs/run_004/manual_review_worklist.csv` (81 rows,
   blank `human_*` fields) — required before any accuracy claim.
2. **TOP-to-SOC crosswalk** — no file in the project; comparison stays
   `crosswalk_pending`. Never let crosswalk codes into prompts before
   judgments are saved.
3. **Program ↔ COCI identity** — 3 same-titled records (Merced 16654,
   Reedley 19456, Madera 43705); left unverified by design.
4. **Candidate recall** — retrieval ran once in Round 1 (top 30 → judged 10);
   Agricultural Inspectors (45-2011.00, retrieval rank 13) and other near
   misses were never judged.
5. **Course-title enrichment** — held out of every round; can be tested as a
   separately labelled condition.
6. **Reliability depth** — re-draws covered 2 of 10 SOCs at temperature 0.3.
7. **Round 3** — if a strict-rubric "Round 3" label is ever needed, document
   that its rubric already shipped as Round 4 rather than back-filling results.
8. **No Git repository** — `git status` reports *not a repository*; all files
   are uncommitted by definition. `.gitignore` is ready if version control is
   initialized later (it excludes `.Renviron`, `cache/`, `outputs/`,
   `reports/`).

## 14. Round 5 objective and implementation boundaries

**Objective.** Integrate **Tasks + Skills + Knowledge**, each measured
**independently**, to separate "the program teaches knowledge about an
industry" from "the program prepares students for the occupation's tasks".

Round 5 should:

1. **Preserve Round 4 Condition B task judgments unchanged** — read
   `outputs/run_004/condition_b_task_judgments.csv`; do not re-run task
   judging, do not re-weight existing task credit, and keep Condition B as the
   task component of any comparison.
2. **Extract occupation-specific O*NET Skills and Knowledge**, including both
   Importance (`IM`) and Level (`LV`) ratings, for the same ten SOCs —
   load `22_knowledge.sql`, `24_essential_skills.sql`,
   `25_transferable_skills.sql` first (see §4 schema traps and the missing
   `TABLE_TO_FILE` mappings).
3. **Evaluate learning objectives against Skills** and, **separately**,
   **against Knowledge** — two independent judgments/pipelines, not one merged
   prompt or one merged metric.
4. **Require verbatim evidence** for positive matches (reuse the Round 4 rule
   and its programmatic substring validation).
5. **Calculate importance-weighted Skill Alignment and Knowledge Alignment**
   with their own denominators (weighted and unweighted, like Round 4), and
   report Task / Skill / Knowledge evidence side by side for the same ten SOCs.
6. **Distinguish supporting knowledge from task-performance competencies** —
   a Knowledge match must not be presented as proof the student can perform an
   occupational task.
7. **Preserve the official Task → DWA → IWA → GWA relationships** as
   interpretive context (they already exist in
   `outputs/run_004/onet_task_dwa_context.csv`).
8. **Do not treat general O*NET Skills as verified requirements for individual
   tasks** unless an official O*NET relationship supports it and the claim is
   appropriately qualified — occupation-level skill ratings are not task-level
   links.
9. **Do not combine Task, Skill and Knowledge scores into one arbitrary
   composite.** Report them separately; if a joint view is needed, present a
   comparison matrix, not a single number.
10. **Keep Work Context descriptive** — it must not influence any new numeric
    measure (Round 4 already showed it does not discriminate here).
11. **Keep the judge `openai/gpt-6-luna`**, same prompt-version discipline,
    same validation-then-write flow, same budget ledger and `--dry-run` habit.

Boundaries: no new candidate discovery; no grouped prompt; no modification of
Round 1/2/4 outputs or reports; no credential values in any artifact; stay
under the remaining budget ($2.00 cap − $0.208944 used = **$1.791056 left**);
`--dry-run` and a 1–3 SOC pilot before any full run, exactly as Rounds 2 and 4
did; extend `scripts/test_run_004.py`'s style with a `test_run_005.py` and
keep all three existing suites green.

**Suggested first command for the next agent:**

```bash
cd "C:/Users/if001/Documents/CoE/codingspace/RAG_TOP_SOC_Alignment" \
 && uv run --with numpy --with requests python scripts/test_run_004.py
```

…then read `docs/RESEARCH_STATE.md`, `README.md`, `agents.md`, and
`outputs/run_004/prompt_input_audit.json` before writing Round 5 code.

---

## 15. Round 5 execution record (2026-10-28, second session)

Executed in the order §14 prescribed: inspect → load tables → validate
ratings → 4-SOC pilot → pilot gate → remaining six SOCs → reliability →
coverage → report. Judge stayed `openai/gpt-6-luna`; temperature 0 for the
primary run, 0.3 for the reliability re-draw; prompt version `pca_sk_v1.0`.

**Data pipeline additions**

- `scripts/onet_sqlite.py` `TABLE_TO_FILE` now maps five more tables:
  `knowledge` → `22_knowledge.sql`, `essential_skills` → `24_essential_skills.sql`,
  `transferable_skills` → `25_transferable_skills.sql`,
  `essential_skills_to_work_activities` → `40_…`,
  `transferable_skills_to_work_activities` → `42_…`.
- Loaded with `uv run python scripts/01_build_onet_db.py --append --tables
  knowledge essential_skills transferable_skills
  essential_skills_to_work_activities transferable_skills_to_work_activities`
  → 60,060 / 18,200 / 45,500 / 110 / 122 rows, hashes recorded in
  `cache/onet31_build.json`. The five pre-existing tables are untouched.

**Verified schema facts (do not re-derive)**

- Knowledge element ids are `2.C.*` (33 rated leaves/SOC), essential `2.A.*`
  (10), transferable `2.B.*` (25). No `3.*` ids exist; no rated element has a
  rated child, so parent/child double counting is impossible.
- `IM` = Importance 1–5, `LV` = Level 0–7 (`scales_reference`); one row per
  `(onetsoc_code, element_id, scale_id)`; all ids join
  `content_model_reference`; descriptions used verbatim.
- Suppression: 66 suppressed `IM` rows exist globally in `knowledge`, exactly
  **1** inside the ten SOCs (`37-2021.00` / `2.C.7.c`) → excluded with reason,
  leaving 679 judged elements of 680 extracted.
- The official `*_skills_to_work_activities` targets are **GWA** ids (e.g.
  `4.A.1.a.1`, 110 essential + 122 transferable rows) — they resolve in
  `gwas_to_iwas_to_dwas.gwa_element_id`, never in `dwa_element_id`. There is
  **no** knowledge→work-activity table in this release.

**Scripts added**

| Script | Role |
|---|---|
| `scripts/30_build_skill_knowledge_dataset.py` | elements + official relationship export |
| `scripts/31_skill_knowledge_evaluate.py` | `--dry-run` / `--pilot` / full / `--reliability` |
| `scripts/32_skill_knowledge_coverage.py` | three-component matrix, POA, worklist, manifest |
| `scripts/33_skill_knowledge_report.py` | three-panel HTML + Markdown + methodology |
| `scripts/test_run_005.py` | 79 checks |
| `config_run_005.json` | thresholds, pilot SOCs, no-composite rule |

**Outputs** — all in `outputs/run_005/` (16 files) and `reports/`
(`round_005_integrated_alignment.html`, `.md`, `round_005_methodology.md`);
inventory and the `agents.md` deliverable-name mapping are in `README.md`.

**Numbers to cite** (verified against the CSVs; full table in
`docs/RESEARCH_STATE.md`)

- 679 element judgments (350 skill, 329 knowledge) + 135 reliability rows;
  24 component score rows.
- Skill positives 44 (all `partial`, all citing `lo03`); knowledge positives
  61 (`3 direct`, `58 partial`); **0 of 61** knowledge positives flagged
  `establishes_task_performance = true` (5 of 44 for skills).
- Component rankings diverge from the task ranking — no composite was built
  (`composite = not_computed`, asserted by the test suite).
- `45-2092.00` knowledge: empty `IM ≥ 3.0` denominator → `not_evaluable`
  (never 0%); its holistic knowledge score (3) still exists because the judge
  saw all 33 rated elements.
- Reliability: skill 100.0% label agreement (70 items), knowledge 95.4%
  (65 items); one knowledge score moved 3 → 4 for `37-2021.00`.
- Worklist: 85 rows, blank `human_*`, five priority reasons.

**Cost** — Round 5: 25 calls, $0.084228. Cumulative **$0.293171 of $2.00**
(remaining $1.706829).

**Verification at close** — `test_pipeline.py` 66/66 · `test_run_002.py`
40/40 · `test_run_004.py` 49/49 · `test_run_005.py` 79/79 (234 checks total).
Round 1/2/4 artifacts re-checked as unchanged; Round 4's
`condition_b_task_judgments.csv` was read only (mtime assertion in the R5
suite). One known gap: the HTML report was validated structurally (tag
balance, panel/row counts, CSV↔report number agreement) but **not visually**
in a browser in that session.

## 16. Pending research issues after Round 5

1. **Manual review** of `outputs/run_005/manual_review_worklist.csv`
   (85 rows) — same status as the Round 4 81-row worklist; neither has been
   reviewed, so no accuracy claim exists for any round.
2. **Composite question deliberately left open.** If a joint view is ever
   needed, present the comparison matrix, not a single number; any weighting
   scheme would be a new, explicitly justified experiment.
3. **Threshold sensitivity** — `IM ≥ 3.0` leaves tiny denominators for
   45-2092.00 and 37-3012.00 skills; the all-rated columns exist for this, but
   an alternative cutoff (e.g. median IM per SOC) is untested.
4. **Objective breadth** — every skill positive rests on `lo03`; consider
   whether that is a rubric artifact before interpreting skill alignment.
5. **TOP-to-SOC crosswalk** — still no file in the project
   (`crosswalk_pending`); never let crosswalk codes into prompts before
   judgments are saved.
6. **Program ↔ COCI identity** — still unverified (Merced 16654, Reedley
   19456, Madera 43705).
7. **Candidate recall / course titles** — unchanged since Round 1; both are
   separately labelable future conditions.
8. **Reliability depth** — 2 of 10 SOCs per component; extend before any
   stability claim.
9. **Budget** — $1.706829 remains of the $2.00 cumulative cap; another
   round of ~20 calls at current sizes costs ≈ $0.09.