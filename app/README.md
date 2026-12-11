# TOP-to-SOC Alignment Suggestions Shiny App (Read-Only)

Read-only R Shiny explorer for reviewing possibly-overlooked O*NET-SOC occupations surfaced from v2 TOP-level PLO alignment runs, with full task-level evidence, O*NET Job Zones, draw-2 stability, and cross-regional COE LMA context. Zero API or LLM calls are made during normal read-only browsing or app-data builds; on-demand TOP runs are strictly gated behind `APP_ALLOW_RUNS=true`.

## 1. Build the O*NET Job Zones Supplement (Python, zero API)

Loads `db_31_0_mysql/db_31_0_mysql/21_job_zones.sql` and `02_job_zone_reference.sql` into `cache/onet31_supplement.sqlite` without touching `cache/onet31.sqlite`:

```bash
uv run --with numpy --with requests python scripts/93_build_onet_supplement.py
```

## 2. Build App Data & TOP Availability (R/Python, zero API)

Build all existing v2 TOP `.rds` files + `app_data/index.rds` (or pass `--top <TOP>` to rebuild one TOP):

```bash
Rscript app/build_app_data.R
Rscript app/build_app_data.R --top 0956.50
```

Rebuild `app_data/top_availability.rds` (all Active COCI TOP codes):

```bash
uv run --with numpy --with requests --with pandas python scripts/94_run_top_pipeline.py --availability-only
```

## 3. On-Demand TOP Pipeline Wrapper (`scripts/94_run_top_pipeline.py`)

Runs the full 7-stage v2 pipeline (`preflight -> retrieval -> estimate -> judge -> draw2 -> suggest -> app_data`) for a single TOP code:

```bash
# Dry-run estimate only (stages 1-3, zero paid API calls)
uv run --with numpy --with requests --with pandas python scripts/94_run_top_pipeline.py --top 1305.00 --dry-run --max-cost 1.00

# Full execution (default --max-cost 1.00)
uv run --with numpy --with requests --with pandas python scripts/94_run_top_pipeline.py --top 1305.00 --max-cost 1.00
```

- **Exit codes:**
  - `0`: Success (or `already_complete` when `outputs/run_top_<slug>_v2/pipeline_status.json` is already `done`; pass `--force-rerun` to override while reusing matching cached LLM calls).
  - `1`: Unexpected error / stage failure (details recorded in `pipeline_status.json` and `pipeline_log.txt`).
  - `2`: `no_plos` — TOP has 0 Active COCI programs with PLOs across the 4 catalog roots.
  - `3`: `over_cost_cap` — dry-run/pre-run estimate exceeds `--max-cost` (no paid calls made).
  - `4`: `locked` — another live PID holds `outputs/.run_top.lock`.
- **Lock behavior:** Acquires `outputs/.run_top.lock` (or `RUN_TOP_LOCK_PATH` if set), writing `top_code`, `pid`, `started`, and `host`. A lock is considered live only if it is valid JSON with `top_code`/`pid`/`started`, the PID is running, and its command line contains `94_run_top_pipeline.py`; otherwise (`bad_schema`, `dead_pid`, `pid_not_pipeline`) it is cleared with a log entry and the run proceeds. Live locks return exit code `4`.

## 4. Launch the App

Read-only mode (default — "Run a new TOP" tab hidden):

```bash
Rscript -e "shiny::runApp('app', launch.browser = TRUE)"
```

Enable the "Run a new TOP" tab (`APP_ALLOW_RUNS=true`):

```powershell
$env:APP_ALLOW_RUNS = "true"
& "C:\Users\if001\AppData\Local\Programs\R\R-4.5.1\bin\Rscript.exe" -e "shiny::runApp('app', launch.browser = TRUE)"
```

*(Note: when `APP_ALLOW_RUNS=true`, the app spawns `scripts/94_run_top_pipeline.py` in the background via `processx`, polls `pipeline_status.json` every 5 seconds, and automatically reloads `app_data/index.rds` on completion. API keys are never read or displayed by the Shiny app — the wrapper reads `.Renviron` directly.)*

## 5. Run App Tests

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
