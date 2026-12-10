# AGENTS.md — COCI Program-to-O*NET SOC Alignment Prototype

## Mission

Build a **small, reproducible proof of concept** to determine whether a community college program's **title and stated learning objectives** can identify appropriately aligned occupations in **O*NET 31.0** through semantic embeddings, followed by LLM assessment.

For each candidate O*NET-SOC occupation, identify which **important occupational task statements** and **important Generalized Work Activities (GWAs)** are supported by the program's documented learning objectives. Quantify occupational coverage, ask an LLM to evaluate alignment on a **0–10 rubric**, rank the SOCs, and eventually compare the recommendations with a conventional TOP-to-SOC crosswalk.

**This is an experiment to evaluate a methodology, not a production crosswalk.** Preserve enough evidence to independently inspect every proposed program-to-task/GWA connection.

### Research questions

1. **Occupational alignment:** How strongly does this program prepare a student for each candidate O*NET-SOC occupation? (LLM score, 0–10)
2. **Occupational coverage:** What proportion of the SOC's *important* tasks and GWAs does the program address? (separate percentages and combined percentage)
3. **Program objective alignment:** What proportion of the program's stated learning objectives supports each occupation? (exploratory measure, reported separately)
4. **Crosswalk comparison:** Do recommended SOCs agree with existing TOP-to-SOC mappings? Are apparent disagreements substantively defensible?
5. **LLM evaluation design:** Do one grouped, comparative prompt and multiple independent, per-SOC prompts produce different scores/rankings?

## Current research state (updated 2026-10-28, session close)

**Research objective:** Map California community college COCI programs to
O*NET-SOC occupations using program learning objectives, embeddings,
occupation-specific tasks, and LLM-based evidence evaluation.

Full handoff for the next session: **`docs/ROUND_005_HANDOFF.md`**; concise
state + results: **`docs/RESEARCH_STATE.md`**. Read those before writing code.

### Methodological evolution (do not re-derive this from scratch)

- **Round 1 — initial matching.** Voyage embeddings retrieved candidate SOCs
  from the four learning objectives; an LLM evaluated Core Tasks and GWAs
  **separately** (two flat lists) under independent and grouped conditions.
  The grouped condition showed **order sensitivity** (mean |Δ| 1.70 when
  candidate order was reversed) — grouped prompts were abandoned afterwards.
- **Round 2 — hierarchical O*NET matching.** Connected GWA → IWA → DWA → Task
  through official O*NET relationships. All **174 eligible Core Tasks** across
  the ten SOCs had complete hierarchy mappings (0 join disagreements); tasks
  with several DWA relationships were cross-referenced but **judged once**.
  Task and GWA coverage remained separate components of a pooled score.
- **Round 3 — not executed.** A stricter competency rubric was proposed and
  then incorporated directly into Round 4. **No Round 3 artifacts exist in
  this repository; never cite or invent Round 3 results.**
- **Round 4 — task-centered occupational alignment.** Removed GWA credit from
  the primary metric; O*NET Core Tasks are the only numerical coverage units
  (DWAs and the hierarchy retained for interpretation only). Three conditions:
  A = tasks + DWAs, B = A + full official SOC description, C = B's judgments +
  descriptive Work Context. Added **importance-weighted Task Coverage** and a
  **verbatim learning-objective evidence requirement** for every positive
  match. **Round 4 Condition B is the current task-alignment baseline.**
- **Round 5 — Tasks + Skills + Knowledge, measured separately (executed
  2026-10-28).** Round 4 Condition B task numbers read unchanged; O*NET
  Skills (`2.A.*` + `2.B.*`) and Knowledge (`2.C.*`) given their own
  importance-weighted (`IM ≥ 3.0`) percentages from two independent per-SOC
  prompts, with verbatim evidence required for every positive match,
  official Skills→Work-Activities paths used as context only, and **no
  composite score**. Component rankings diverge from the task ranking; 0 of
  61 positive knowledge matches were flagged as establishing task
  performance. Round 3 still never existed.

### Prompt-input audit (authoritative, Round 4)

`outputs/run_004/prompt_input_audit.json` rebuilt the actual earlier payloads
from the original builders with no API call:

- **Rounds 1 and 2 already included the full official SOC description.**
  Any earlier assumption that they omitted it is wrong — do not repeat it.
- DWA/IWA text only from Round 2; Work Context only from Round 4 Condition C;
  course titles never; credentials never.

### Verification at session close (2026-10-28, after Round 5)

`test_pipeline.py` 66/66 · `test_run_002.py` 40/40 · `test_run_004.py` 49/49
· `test_run_005.py` 79/79 · report/artifact validation 24/24 (234 checks in
the four suites). Ten SOCs; 174 Core Tasks per Round 4 condition; 679 Round 5
element judgments. Manual-review worklists: 81 rows (Round 4) + 85 rows
(Round 5), both unreviewed. Round 4 spend $0.079872 (38 calls), Round 5
$0.084228 (25 calls); cumulative **$0.293171 of the $2.00 cap**. Raw O*NET
SQL byte-identical to `cache/onet31_build.json`. Round 4 and Round 5 results
and limitations are tabulated in `docs/RESEARCH_STATE.md` — state coverage
percentages as *documented objective support*, never as measured graduate
competency or occupational readiness.

### Round 5 executed (2026-10-28): Tasks + Skills + Knowledge, separately

Round 5 is **complete**: Round 4 Condition B task numbers preserved unchanged,
new independent denominators for O*NET Skills (`2.A.*` + `2.B.*`) and
Knowledge (`2.C.*`) judged in two separate per-SOC prompts under
`pca_sk_v1.0`, importance-weighted Skill and Knowledge Alignment computed in
deterministic code, official Skills→Work-Activities paths kept as context
only, and **no composite score** (`composite = not_computed`). Work Context
stayed descriptive; the judge stayed `openai/gpt-6-luna`. Record, numbers and
pending items: **§15/§16 of `docs/ROUND_005_HANDOFF.md`**; results table in
`docs/RESEARCH_STATE.md`; entry points in `README.md` (scripts `30`–`33`,
`config_run_005.json`, outputs in `outputs/run_005/`, report in
`reports/round_005_integrated_alignment.html` with Tasks/Skills/Knowledge
panels).

Schema facts confirmed in this release (do not re-derive): knowledge element
IDs are **`2.C.*`** (33 rated leaves per SOC), essential `2.A.*` (10),
transferable `2.B.*` (25); `IM` = Importance 1–5 (the only weight), `LV` =
Level 0–7 (descriptive); the official skills→work-activities tables map to
**GWAs**, never to tasks, and O*NET 31.0 has no knowledge→work-activity
table.

## Local repository and authoritative input files

Project root on Windows:

`C:\Users\if001\Documents\CoE\codingspace\RAG_TOP_SOC_Alignment`

Expected current tree (use this layout; do not create another repository):

```text
RAG_TOP_SOC_Alignment/
├── agents.md
├── .Renviron
├── IDEA.md
├── db_31_0_mysql/                 # unpacked O*NET 31.0 MySQL SQL files
├── COCI-Program-Export-2026-10-21.csv
├── Screenshot 2026-10-23 122926.png
└── pca_program_extraction_csvs/  # prepared program transcription
    ├── pca_programs.csv
    ├── pca_learning_outcomes.csv
    └── pca_program_requirements.csv
```

At startup, verify these exact paths relative to the **project root**, and inspect `IDEA.md`. Work within this directory. Use the existing `pca_program_extraction_csvs` as the **first experiment's structured input**; do not spend another model call transcribing the screenshot when these CSVs already exist. Compare the objective texts and program details to the screenshot for fidelity. If files differ or a transcription is ambiguous, document the discrepancy and correct only a derived/working copy; do not fabricate missing words. The screenshot spans two visible catalog pages and shows program code `M.8281.CA` and four learning outcomes. It also includes courses, but **the initial embeddings should use only the title and learning outcomes**; course titles may be evaluated as a separate follow-up condition.

The CSVs' program key is `pca_m8281ca`; join `pca_learning_outcomes.csv` and `pca_program_requirements.csv` using `program_key`. Program-level `college` and `coci_control_number` were intentionally left blank until verified. Do **not** manufacture the college from the program code. The October COCI export has multiple records titled *Pest Control Advisor* (including Merced, Reedley, and Madera). Resolve the exact COCI record using independent college/catalog evidence plus award and other distinguishing fields; preserve uncertainty if evidence is insufficient. COCI TOP/CIP classification is retained for reporting and held out of candidate retrieval and initial LLM judging.

Never modify the original screenshot, raw O*NET SQL, COCI export, or prepared CSVs in place. Put scripts in `scripts/`, cached intermediate files under `cache/`, and results under `runs/<run_id>/`. Create a concise `README.md` documenting how to reproduce the run, what is pending, and the command-line entry points. Prefer implementing the pipeline in R, consistent with `.Renviron`, unless an existing project file or well-justified dependency makes another language materially simpler. Either way, use OpenRouter for every hosted model request.

## API credentials, model selection, and cost controls (OpenRouter only)

The project root `.Renviron` already contains **two independent credentials**:

- `OPENROUTER_EMBEDDING_API_KEY` — use only for OpenRouter embeddings.
- `OPENROUTER_CHAT_API_KEY` — use only for OpenRouter chat completions.

Never print, commit, transmit in logs, or write either credential to any generated output. Add `.Renviron` and any other secret-bearing environment files to `.gitignore`. In R, use `readRenviron(".Renviron")` if the variables are not already available; in Python, explicitly load compatible environment-file contents (Python does not automatically read `.Renviron`). Check whether each key exists by a boolean check, never by printing its value.

**Default, configurable models, using exact OpenRouter IDs:**

| Role | Model ID | Listed OpenRouter rate at setup (USD per million tokens) |
|---|---|---|
| Primary embeddings | `voyageai/voyage-4-large` | `$0.12` input |
| Optional embedding comparison | `google/gemini-embedding-2` | `$0.20` text input |
| Primary LLM judge | `openai/gpt-6-luna` | `$0.10` input / `$0.50` output |
| Optional second judge | `xiaomi/mimo-v2.6-pro` | `$0.435` input / `$0.87` output at standard list rate; promotions may vary |
| Optional adjudication judge (only for ambiguous results) | `openai/gpt-6-sol` | `$2.00` input / `$10.00` output |

Prices are **reference prices, not guaranteed billing rates**. Before a paid run, check currently available model IDs and pricing from OpenRouter (and the request's actual provider) and record them in the run manifest. Source model pages:

- https://openrouter.ai/voyageai/voyage-4-large
- https://openrouter.ai/google/gemini-embedding-2
- https://openrouter.ai/openai/gpt-6-luna
- https://openrouter.ai/xiaomi/mimo-v2.6-pro
- https://openrouter.ai/openai/gpt-6-sol

Use `https://openrouter.ai/api/v1/embeddings` for embeddings and `https://openrouter.ai/api/v1/chat/completions` for LLM judgments. Use the correct credential for each request. Do not route requests to Voyage, Google, Xiaomi, or OpenAI directly. Smoke-test both endpoints with inexpensive, non-sensitive input; confirm endpoint, model slug, vector dimensionality/format (and any query/document-specific parameters), structured-output support, and usage information. Do not assume a model supports provider-specific parameters until a request succeeds. **An embedding vector from Voyage and a vector from Gemini are not in the same vector space:** use matched model settings for both query and document embeddings within a comparison run. Voyage 4 family models may share a vector space, but do not assume cross-family compatibility.

**Mandatory cost discipline:**

1. Default to `DRY_RUN=true`, printing anticipated request counts, estimated input/output tokens, and an estimated dollar cost using the currently observed rates.
2. On the first paid experiment, run `voyageai/voyage-4-large` and `openai/gpt-6-luna` only. Keep the second embedding model and second judge **off** by default, each enabled by its own flag.
3. Set `MAX_RUN_API_COST_USD=2.00` initially. Track actual reported API usage/cost from responses where available, and estimated cost where not; stop initiating new requests before the projected cumulative spend crosses the cap. Never silently retry large batches or exceed the budget. A cap is best-effort because actual charges may be delayed.
4. Batch/collapse duplicate embeddings, cache O*NET item vectors, reuse saved scores, hash input payloads, and record model/prompt versions, dimensions, provider and generation settings. A cached item is never re-billed unnecessarily.
5. Start with retrieval of ~30 SOC candidates but judge **only the same top 10** in both evaluation conditions for the first end-to-end run, unless the approved spend estimate permits more. All important tasks/GWAs for those ten candidates must be covered by the full scoring denominator; never call a top-k retrieved item set the full denominator.
6. Keep output concise and structured. Store item-level judgments in JSON, compute coverage in local deterministic code, and avoid repeated long prose completions. Capture output/reasoning tokens where billed and flag any unsupported JSON or costly retry.

Make model IDs and cost settings configurable (e.g. `config.yaml` or `.env.example` **without credentials**). Do not automatically switch to a more expensive judge or turn on comparative-model runs because another model is available. An adjudication-only run for a small, explicitly selected set of ambiguous program/SOC pairs may use `openai/gpt-6-sol`, but only if explicitly enabled and within the cost cap.

## Authoritative source fields

### COCI Program Export

The **present** `COCI-Program-Export-2026-10-21.csv` has these columns:

`COLLEGE`, `CONTROL NUMBER`, `TITLE`, `TOP CODE`, `CIP CODE`, `GOAL`, `AWARD`, `SUB AWARD`, `APPROVED DATE`, `CERT UNITS`, `MAJOR UNITS`, `STATUS`.

Use `COLLEGE` plus `CONTROL NUMBER` as the verified program identifier. Preserve raw `TOP CODE`/`CIP CODE` and extract standardized code portions separately. **Do not use the TOP/CIP code to leak crosswalk occupations into initial model selection.** Use the title and actual objectives for primary retrieval.

### O*NET 31.0 MySQL release

These are real table names and fields verified against the supplied release:

| SQL file / table | Fields or purpose |
|---|---|
| `03_occupation_data.sql` / `occupation_data` | `onetsoc_code`, `title`, `description` |
| `26_task_statements.sql` / `task_statements` | `onetsoc_code`, `task_id`, `task`, `task_type` (`Core`/other) |
| `27_task_ratings.sql` / `task_ratings` | `onetsoc_code`, `task_id`, `scale_id`, `data_value`, `recommend_suppress` |
| `28_work_activities.sql` / `work_activities` | `onetsoc_code`, `element_id`, `scale_id`, `data_value`, `recommend_suppress`, `not_relevant` |
| `01_content_model_reference.sql` / `content_model_reference` | `element_id`, `element_name`, `description` (GWA text) |
| `04_scales_reference.sql` / `scales_reference` | scale identifiers and bounds |
| `31_gwas_to_iwas.sql`, `32_gwas_to_iwas_to_dwas.sql`, `33_tasks_to_dwas.sql` | Optional O*NET hierarchy checks; not required to run first matching pass |

**Important:** `task_ratings` and `work_activities` have multiple rows per item due to different scales, and some task frequency scales have multiple categories. Never count rating records as distinct tasks/GWAs. The scale `IM` means *Importance* (1–5); task ratings also have `RT` for task relevance. Join GWA text from `content_model_reference` on `element_id`.

Preserve full `onetsoc_code` values (e.g. `51-4121.00`) throughout retrieval and scoring. Create the base six-digit SOC code as a **separate** field only for comparisons with crosswalks. Do not silently collapse multiple O*NET extensions into one occupation.

Inspect the `CREATE TABLE` and `Read Me.txt` files before choosing a database-loading method. The package contains MySQL DDL and INSERTs; do not assume the SQL can be executed unmodified in SQLite. Prefer an available MySQL installation or a tested import/parser. Confirm row counts, uniqueness, and joins against raw SQL before scoring.

## Prototype implementation workflow

### Stage 1 — Create a faithful program profile

Make a structured program file containing:

- COCI college, control number, title, award, TOP and CIP (when identity is verified).
- Screenshot source path and a transcription/evidence note.
- Verbatim learning-objective texts, each with `objective_id` and optional screenshot-region notes.
- `objective_count`, `input_quality` (`verified`, `partial`, `title_only`), and any uncertainties.

**No inferred learning outcomes.** A course title, COCI TOP description, or program title may provide context, but cannot be substituted for a missing objective. Do not use occupation titles or O*NET task text to rewrite the program objectives.

### Stage 2 — Build an O*NET occupation/task/GWA dataset

Create an indexed record of occupations with their tasks and GWAs. Use these **initial, configurable** definitions of *important*:

- **Task denominator:** Distinct tasks labeled `task_type = 'Core'`, with a valid unsuppressed `IM` rating when available. Log separately core tasks lacking an importance rating. As a sensitivity analysis, compare with an alternative definition requiring `IM >= 3.0` and, when available, `RT >= 67` rather than silently assuming the definitions are identical.
- **GWA denominator:** Distinct `(onetsoc_code, element_id)` with `work_activities.scale_id = 'IM'` and `data_value >= 3.0`, excluding flagged/suppressed or non-relevant records where applicable.
- Do **not** use `LV` or `FT` as importance, and do not count a task/GWA more than once because multiple rating rows exist.
- Keep exact included/excluded IDs and counts by SOC. Flag zero or unavailable denominators as **not scorable**, not 0%.

The importance cutoffs above are **prototype design choices**, not proven optimal values. Make them configurable and record them in every run's metadata.

### Stage 3 — Embedding-based candidate retrieval

1. Embed **each learning objective separately**, with the program title as context. Also retain a title-only baseline.
2. Embed individual O*NET task texts and GWA texts (and optionally occupational titles/descriptions for recall). Cache item embeddings so another program does not trigger recomputation.
3. Find top semantic matches for each objective to tasks and GWAs; preserve similarity values, matched texts, IDs, and ranks.
4. Aggregate retrieval evidence to O*NET-SOCs. Avoid favoring occupations simply because they contain more tasks or repeated generic GWAs. Consider max/top-k average similarity and breadth of objective evidence; document the exact formula.
5. Generate a sufficiently broad candidate shortlist; start with **top 30** SOCs or **top 5% of eligible SOCs** (configurable) for retrieval analysis, then use the same top 10 for the two initial paid judging conditions; compare candidate recall. Make sure the crosswalk is *not* used as a retrieval filter.
6. Critically, when calculating coverage for a candidate SOC, evaluate against **all of its eligible important tasks and GWAs**, not only the few items retrieved by vector search. If cost requires truncation, mark results as estimates and report what was omitted.

Use a reproducible, configurable embedding model. Record model name/version, query/document formatting, normalization, batch size, and cache key. Do not claim cosine similarity itself proves competency alignment.

### Stage 4 — LLM task/GWA verification and two SOC-level scoring conditions

For every candidate SOC, supply: (a) the verbatim program title and objectives, (b) the exact occupational title/description, (c) candidate tasks and GWAs including importance information, and (d) a rubric that assesses **evidence of taught competency**, not just shared keywords.

Task- and GWA-level match labels:

- `direct` = explicit, substantive learning objective supports the principal occupational action (match credit **1.0**).
- `partial` = an objective supports a meaningful component, but not the full occupational task/activity (credit **0.5**).
- `none` = unsupported, generic wording only, or a capability inferred solely from title (credit **0.0**).
- `uncertain` = source wording is ambiguous or evidence is insufficient (no automatic match credit; flag for review).

Require IDs of supporting program objectives, the exact `task_id` or `element_id`, a short explanation, and structured JSON output. One task/GWA earns at most one match credit regardless of how many objectives refer to it. Never invent O*NET items.

**Run two explicitly different SOC assessment conditions using the same rubric:**

- **A. Grouped prompt:** Evaluate all shortlisted SOCs within one comparative context **if they fit safely within the model context window**, without omitting evidence. Randomize/reverse candidate order in at least one repeated test. If they do not fit, reduce shortlist or create clearly recorded comparison batches; do not claim it was one all-SOC prompt.
- **B. Independent per-SOC loop:** One SOC per prompt/session, without revealing other candidate occupations or prior SOC scores. Reset conversation state. Keep the program input, rubric, and output schema identical. Use consistent generation settings; repeat selected judgments to test score stability.

Suggested **0–10 SOC alignment rubric** (experimental anchors):

| Score | Meaning |
|---|---|
| 0–1 | No substantive occupational alignment shown |
| 2–3 | Small overlap, mostly general transferable activities |
| 4–5 | Partial technical overlap; major defining duties unaddressed |
| 6–7 | Meaningful training for several important occupational duties, with material gaps |
| 8–9 | Strong coverage of most defining duties, with documented evidence |
| 10 | Near-comprehensive evidence of preparation for the occupation's core responsibilities; rare |

Do not derive the LLM 0–10 score mechanically from the coverage percentage. The LLM should separately consider **specificity, importance, breadth, and critical gaps**. Save both the numeric judgment and its rationale. Return identical candidate IDs in conditions A and B.

### Stage 5 — Compute coverage transparently in deterministic code

Let `T_s` and `G_s` be the **complete eligible sets** of important tasks and GWAs for SOC `s`; let `m(p,i)` be the verified 0/0.5/1 match credit for program `p` and item `i`.

```text
TaskCoverage(p,s) = sum(m(p,t) for t in T_s) / |T_s|
GWACoverage(p,s)  = sum(m(p,g) for g in G_s) / |G_s|

OriginalPooledCoverage(p,s) =
    [sum(m(p,t) for t in T_s) + sum(m(p,g) for g in G_s)]
    / [|T_s| + |G_s|]

AlternativeBalancedCoverage(p,s) =
    0.75 * TaskCoverage(p,s) + 0.25 * GWACoverage(p,s)
```

The last two formulas are **alternative experimental measures**, not equivalent. Report **TaskCoverage, GWACoverage, OriginalPooledCoverage, and AlternativeBalancedCoverage** individually. The 75/25 weights are only a test setting, not a validated standard. GWAs are broader and overlap with task content; combined scores may double-count related competencies.

Also compute a **direct-only/binary sensitivity version** (`direct=1`, all other labels=0) alongside the partial-credit version. Optionally test importance-weighted coverage, but always label it separately and publish its weights.

For the optional program-side question, compute:

```text
ObjectiveAlignment(p,s) =
  count(distinct objectives with at least one verified direct/partial
        match to an important SOC task or GWA)
  / count(all usable documented program objectives)
```

This is an **objective-count metric**, not a measure of depth or instructional time. A single vague objective must not qualify merely because of generic similarity.

Final rank should report both the computed coverage metrics **and** the LLM score; do not hide disagreements. Select a configurable top percentage for review, but use an additional minimum-evidence rule so a weak program always does not appear to have strong matches just because some SOCs must rank first.

### Stage 6 — Compare with existing TOP-to-SOC mappings **only after inference**

If a crosswalk file exists, inspect its source/year/code systems and join rules. If none exists, leave comparison pending and create an explicit placeholder, **not fabricated ground truth**.

- Keep crosswalk records out of the embedding and LLM prompts during the initial experiment.
- Compare at an explicitly chosen code level (six-digit SOC where appropriate), preserving detailed O*NET-SOC results.
- Report crosswalk overlaps (e.g., top-1/top-5 overlap, candidate recall) and inspect high-scoring recommendations missing from the crosswalk.
- Crosswalk agreement is **not proof of correctness**; discrepancies can reflect shortcomings in either method. Seek manual/expert review to judge substantive occupational relevance.

## Required deliverables for the **first single-program run**

Prefer a small, inspectable codebase over a large application. Organize generated data under a dedicated `outputs/` or `runs/<run_id>/` folder. Suggested deliverables (adapt to the existing repository structure):

1. `program_profile.json` — raw transcribed objectives, program identity and source evidence.
2. `onet_items.csv` (or Parquet) — clean unique task/GWA records, importance flags and denominator eligibility.
3. `embedding_matches.csv` — `objective_id`, `item_type`, `item_id`, `onetsoc_code`, similarity, rank, embedding model.
4. `candidate_socs.csv` — retrieval rank, SOC/title, why it was retrieved.
5. `llm_item_judgments.csv` — per-SOC task/GWA judgments, linked objective IDs, direct/partial/none/uncertain label, supporting explanation, scoring condition.
6. `llm_soc_scores.csv` — grouped and independent 0–10 scores, explanations, exact model/prompt IDs, ordering, and generation settings.
7. `soc_alignment_results.csv` — counts/denominators, all separate coverage metrics, score variants, final rank, flags, and comparison columns if crosswalk available.
8. `alignment_report.md` — human-readable top SOCs, **matched and important unmatched tasks/GWAs**, grouped-vs-independent differences, limitations, and crosswalk assessment if available.
9. `run_manifest.json` — source filenames/hashes, O*NET release, COCI export date, transcription version, parameters, model names, prompts/hashes, software version, timestamp.

Always show **which exact learning objective matched which exact O*NET task/GWA**, not just a final percentage. Save machine-readable structured outputs before writing narrative summaries.

## Minimum validation/tests

- Program identity: no silent incorrect joins between same-titled certificate and degree records; preserve leading-zero control numbers.
- Task/GWA joins: validate SOC and item IDs, scale `IM` filtering, unique counts, and no duplicate denominator entries.
- Coverage arithmetic: fixtures for all-direct, all-none, partial-credit, zero denominator, and suppressed/missing data; values must stay between 0 and 1.
- Retrieval: inspect several high/low matches and check that task-level results are not dominated by generic GWAs.
- LLM: reject malformed JSON, impossible IDs, unsupported claimed objective evidence, missing candidates, and score explanations contradicting item-level evidence.
- Ranking sensitivity: compare pooled vs separated/balanced metrics, direct-only vs partial credit, grouped vs independent LLM, and at least two reasonable embedding retrieval settings.
- Crosswalk: never let crosswalk SOC labels into the prompts before judgments are saved.

## First-run execution checklist

1. Set the repository root above as working directory. Inspect the three prepared PCA CSVs, screenshot, 2026-10-21 COCI export, O*NET SQL files, and `IDEA.md`. Print **paths and row counts**, not API credentials.
2. Verify each of the four learning objectives against the image. Build `program_profile.json` from the prepared CSVs. Resolve the matching college/COCI control number only if evidence is strong; otherwise mark it `unverified` and continue the title/objectives proof of concept independently of program identity.
3. Import task statements, task importance/relevance ratings, work activity importance, and GWA descriptions from O*NET 31.0. Validate unique IDs, suppression flags, importance thresholds, and eligible denominators.
4. Run a *dry-run budget estimate*. Then index the O*NET items once using the configured embedding model, and retrieve ~30 candidate SOC occupations using title + individual learning objectives. Save a title-only baseline and objective-level evidence.
5. With the same 10 strongest retrieved candidates, obtain full important task/GWA judgments and scores under (A) one grouped prompt and (B) isolated per-SOC prompts. Use identical rubric and item set. Preserve the source objective IDs supporting each match.
6. Compute separate task coverage, GWA coverage, original pooled coverage, 75/25 sensitivity coverage, objective alignment, and the grouped/per-SOC 0–10 rubric scores. Output comparison files and a readable alignment report.
7. If a documented TOP-to-SOC crosswalk is not present, mark evaluation `crosswalk_pending` rather than inventing one. Inspect ambiguous alignments and note expert-review cases before expanding the test.

### Working rules

- **Source fidelity.** Do not rewrite objective meanings or invent occupational tasks, work activities, ratings, COCI identity, or crosswalk entries.
- **Reproducible and auditable.** Every proposed SOC should expose the exact objective ↔ task/GWA links, denominator counts, scores, parameters, and model/prompt versions.
- **Methodological separation.** Retrieval decides which SOCs reach assessment; the LLM checks evidence against **all important items** of shortlisted SOCs; deterministic code aggregates coverage; crosswalk inspection occurs only afterward.
- **Conservative claims.** Similarity is not demonstrated competency. A 0–10 LLM score is a judgment, not a calibrated probability. Missing coverage is `not_evaluable` when required source data are unavailable.
- **One program first.** Complete the Pest Control Advisor test and verify the outputs before broadening to other programs.
