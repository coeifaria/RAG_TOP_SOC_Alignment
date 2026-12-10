# TOP-to-SOC Alignment Suggestions Shiny App (Read-Only)

Read-only R Shiny explorer for reviewing possibly-overlooked O*NET-SOC occupations surfaced from v2 TOP-level PLO alignment runs, with full task-level evidence, O*NET Job Zones, draw-2 stability, and cross-regional COE LMA context. Zero API or LLM calls are made by the build step or the app.

## 1. Build the O*NET Job Zones Supplement (Python, zero API)

Loads `db_31_0_mysql/db_31_0_mysql/21_job_zones.sql` and `02_job_zone_reference.sql` into `cache/onet31_supplement.sqlite` without touching `cache/onet31.sqlite`:

```bash
uv run --with numpy --with requests python scripts/93_build_onet_supplement.py
```

## 2. Build App Data (R, zero API)

Reads `outputs/run_top_<slug>_v2/`, `cache/onet31.sqlite`, `cache/onet31_supplement.sqlite`, and `../LMA_DB/output/coe_code_alignments.json`, and writes `app_data/<slug>.rds` plus `app_data/index.rds`:

```bash
Rscript app/build_app_data.R
```

## 3. Launch the App

From the repository root:

```bash
Rscript -e "shiny::runApp('app', launch.browser = TRUE)"
```

## 4. Run App Tests

```bash
Rscript app/run_tests.R
```

## R Environment & Package Versions

Tested on **R 4.5.1** (`renv.lock` included in `app/renv.lock`, `renv 1.1.5`):

| Package | Version | Role |
|---|---:|---|
| `shiny` | `1.11.1` | Web UI & server |
| `bslib` | `0.12.0` | Bootstrap 5 navbar theme |
| `DT` | `0.34.0` | Interactive tables & row selection |
| `dplyr` | `1.2.1` | Data joins & sorting |
| `DBI` | `1.2.3` | SQLite interface |
| `RSQLite` | `3.54.1` | SQLite driver |
| `readr` | `2.1.5` | Strict string-preserving CSV reads |
| `stringr` | `1.5.1` | Regex & whitespace helpers |
| `jsonlite` | `2.0.0` | Manifest & LMA JSON parsing |
| `digest` | `0.6.37` | Source file SHA-256 verification |
| `testthat` | `3.3.2` | Automated build + `testServer` tests |
