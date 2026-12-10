# Round 2 methodology — hierarchical task/GWA alignment

Run `run_002`, prompt `pca_hier_v1.0`, generated 2026-10-23 16:44 -0700.

## 1. Research question

> What proportion of an occupation's important work activities and tasks is supported by a college program's documented learning objectives?

Round 1 scored tasks and GWAs as two independent lists. Round 2 keeps the same items, same SOCs, same rubric and same eligibility rules, and presents them inside the official O*NET hierarchy so that each judgment is made in the context of its parent work activities.

## 2. Hierarchy construction

| Edge | Source table | Cardinality |
|---|---|---|
| task → DWA | `tasks_to_dwas(onetsoc_code, task_id, dwa_element_id)` | many-to-many: one task may map to several DWAs |
| DWA → (IWA, GWA) | `gwas_to_iwas_to_dwas` | `dwa_element_id` is the PRIMARY KEY → exactly one (GWA, IWA) pair per DWA |
| IWA → GWA | `gwas_to_iwas(gwa_element_id, iwa_element_id)` | one GWA per IWA; used to cross-check the row above |
| GWA importance | `work_activities(onetsoc_code, element_id, scale_id='IM')` | occupation-specific 1–5 rating |
| task text / importance / relevance | `task_statements` + `task_ratings(scale_id in ('IM','RT'))` | per task |
| element text | `content_model_reference(element_id, element_name, description)` | original O*NET wording, never rewritten |

Validated on the supplied O*NET 31.0 release: 0 disagreements between the DWA→IWA→GWA rows and `gwas_to_iwas`; 174 of 174 eligible tasks (100%) resolve to a complete chain. 22 tasks have more than one path. No relationship is inferred from embeddings.

## 3. Eligibility and denominators

- **Tasks**: `task_type='Core'` with an unsuppressed importance rating (in O*NET 31.0 this implies IM ≥ 3.0 and RT ≥ 67 — the two candidate definitions from Round 1 select identical sets).
- **GWAs**: `scale_id='IM'` and `data_value ≥ 3.0`, excluding `recommend_suppress='Y'` and `not_relevant='Y'`.
- **GWAs below the threshold** may still appear as parents of eligible tasks; they are labelled `[CONTEXTUAL]`, are not judged, and are excluded from the GWA denominator.
- **IWAs and DWAs never enter any denominator.** They organize evidence only, and carry no O*NET importance rating — none is invented.
- A task counts **once** regardless of how many branches display it; repeat appearances are cross-references in the prompt and in the report.
- Eligible GWAs with no eligible descendant task are preserved as **standalone** and keep their independent judgment.
- Eligible tasks with no resolvable chain are preserved under `unmapped_tasks` and stay in the task denominator (0 in this run).

## 4. Matching rubric (unchanged from Round 1)

| Label | Credit | Meaning |
|---|---|---|
| direct | 1.0 | objectives directly establish the relevant occupational competency |
| partial | 0.5 | objectives support a meaningful part of the competency |
| none | 0.0 | no substantive alignment |
| uncertain | 0.0 | insufficient evidence; flagged, never credited |

Round 2 additions to the instructions (hierarchy rules 8–13): judge each unique task once; judge only `[JUDGE]` GWAs; never copy a label between levels; a broad GWA is `direct` only when the objectives support the whole activity; record material cross-level conflicts in an `inconsistencies` array. The 0–10 score remains a holistic judgment and is never derived from the coverage percentage.

## 5. Coverage formulas

```
TaskCoverage        = Σ task credits / |eligible Core tasks|
GWACoverage         = Σ GWA credits  / |eligible important GWAs|
CombinedCoverage    = (Σ task credits + Σ GWA credits)
                        / (|tasks| + |GWAs|)          <-- PRIMARY
75/25               = 0.75·TaskCoverage + 0.25·GWACoverage  (from R1)

Hierarchy-constrained (SENSITIVITY):
  for eligible GWA g with eligible descendant core tasks T_g:
      gwa_credit'(g) = mean(credit(t) for t in T_g)
  for eligible GWA g with no eligible descendant task:
      gwa_credit'(g) = its own LLM judgment, flagged standalone
  CombinedConstrained = (Σ task credits + Σ gwa_credit')
                        / (|tasks| + |GWAs|)
```

Credits are summed over unique IDs; the hierarchy cannot create duplicate denominator entries by construction, but it does not remove the conceptual overlap between a GWA and its tasks — which is exactly what the constrained variant probes. It is experimental, reported alongside the primary score, never in place of it.

## 6. Reverse direction — Program Objective Alignment

```
ProgramObjectiveAlignment(p, s) =
    Σ over the 4 objectives of  max credit among that SOC's eligible
    Core Tasks citing the objective   / 4
```

Partial evidence yields 0.5, so an objective with only partial support is not treated as fully aligned. GWA-only evidence is reported separately (`program_objective_alignment_gwa_only_measure` plus a per-objective `gwa_only_evidence` flag) because broad GWA similarity alone does not establish specific occupational preparation.

## 7. Execution and controls

- One independent session per SOC (temperature 0, JSON output); no grouped prompt this round, because Round 1's grouped scores were strongly order-sensitive.
- Pilot first: `37-2021.00` and `37-3012.00` — validated ID completeness, denominators, arithmetic, R1 comparison and cost before the remaining eight ran.
- Validation rejects: missing/fabricated/duplicate item ids, unknown objective ids, labels without supporting objectives, contextual GWAs being judged, scores outside 0–10, malformed JSON, and inconsistency entries citing ids that are not in the packet.
- Credentials read from `.Renviron`, used only as an Authorization header; budget capped at $2.00 cumulative, checked before every call; responses cached by payload hash so reruns cost $0.
- Round 2 spend: $0.04557 over 13 calls; cumulative $0.12907.

## 8. Known limitations

1. Consistency between levels is not accuracy; no reference matches exist.
2. The objectives are largely conceptual, capping achievable task credit.
3. GWA and descendant-task evidence overlap conceptually even after ID-level de-duplication.
4. Only the same 10 SOCs are judged — retrieval is not retested.
5. Program identity remains unverified (three same-titled COCI records).
