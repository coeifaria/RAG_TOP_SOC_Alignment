# shiny::testServer smoke test for app/app.R

extract_server_fn <- function(app_r_path) {
  exprs <- parse(file = app_r_path)
  env <- new.env(parent = globalenv())
  old_wd <- getwd()
  on.exit(setwd(old_wd), add = TRUE)
  setwd(dirname(app_r_path))
  for (e in exprs) {
    if (is.call(e) && identical(e[[1]], as.name("shinyApp"))) next
    eval(e, envir = env)
  }
  env
}

testthat::test_that("testServer loads every TOP and checks entered SOCs including an unjudged code", {
  app_env <- extract_server_fn(file.path(APP_DIR, "app.R"))
  server_fn <- app_env$server

  shiny::testServer(server_fn, {
    idx <- app_env$INDEX_RDS
    for (entry in idx$tops) {
      sl <- entry$slug
      session$setInputs(top_slug = sl, show_suppressed = FALSE)
      d <- current_data()
      testthat::expect_equal(d$slug, sl)
      hdr_html <- as.character(output$pool_header_ui$html)
      testthat::expect_true(grepl(d$top_code, hdr_html, fixed = TRUE))

      if (identical(d$pool_header$pool_gate, "not_evaluable")) {
        banner_html <- as.character(output$pool_gate_banner_ui$html)
        testthat::expect_true(grepl("Thin or knowledge-worded PLO pool", banner_html, fixed = TRUE))
      }

      if (nrow(d$suggestions) > 0) {
        sug_first <- d$suggestions$onetsoc_code[1]
        selected_soc(sug_first)
        session$flushReact()
        ev_html <- as.character(output$evidence_section_ui$html)
        testthat::expect_true(grepl(sug_first, ev_html, fixed = TRUE))
      }
    }

    session$setInputs(
      top_slug = "0956_50",
      soc_list_input = "51-4121.00\n51-4192.00, 11-1011.00",
      check_soc_btn = 1
    )
    res <- checked_result()
    testthat::expect_equal(nrow(res$checked), 3L)
    testthat::expect_equal(res$checked$entered_code, c("51-4121.00", "51-4192.00", "11-1011.00"))
    testthat::expect_equal(res$checked$status, c("judged", "judged", "not judged"))
    testthat::expect_equal(res$checked$audit_state[res$checked$entered_code == "51-4121.00"], "supported")
    testthat::expect_true(grepl("tb_im=#", res$checked$retrieval_rank_summary[res$checked$entered_code == "11-1011.00"], fixed = TRUE))
    testthat::expect_false("51-4192.00" %in% res$not_on_list$onetsoc_code)
    testthat::expect_true("51-4061.00" %in% res$not_on_list$onetsoc_code)
  })
})

testthat::test_that("Run tab: gating, exit 4 locked holder display, start failure display, and no real lock touched", {
  real_lock <- file.path(REPO_ROOT, "outputs", ".run_top.lock")
  had_real_lock <- file.exists(real_lock)

  tmp_dir <- tempfile("r_lock_test_")
  dir.create(tmp_dir, recursive = TRUE)
  tmp_lock <- file.path(tmp_dir, ".run_top.lock")

  old_allow <- Sys.getenv("APP_ALLOW_RUNS", unset = NA_character_)
  old_lock_env <- Sys.getenv("RUN_TOP_LOCK_PATH", unset = NA_character_)
  Sys.setenv(RUN_TOP_LOCK_PATH = tmp_lock)
  on.exit({
    if (is.na(old_allow)) Sys.unsetenv("APP_ALLOW_RUNS") else Sys.setenv(APP_ALLOW_RUNS = old_allow)
    if (is.na(old_lock_env)) Sys.unsetenv("RUN_TOP_LOCK_PATH") else Sys.setenv(RUN_TOP_LOCK_PATH = old_lock_env)
    unlink(tmp_dir, recursive = TRUE)
    testthat::expect_equal(file.exists(real_lock), had_real_lock)
  }, add = TRUE)

  app_env <- extract_server_fn(file.path(APP_DIR, "app.R"))

  # Tab hidden when APP_ALLOW_RUNS unset
  Sys.unsetenv("APP_ALLOW_RUNS")
  ui_off <- paste(as.character(app_env$ui(NULL)), collapse = "\n")
  testthat::expect_false(grepl("Run a new TOP", ui_off, fixed = TRUE))

  # Tab visible when APP_ALLOW_RUNS == 'true'
  Sys.setenv(APP_ALLOW_RUNS = "true")
  ui_on <- paste(as.character(app_env$ui(NULL)), collapse = "\n")
  testthat::expect_true(grepl("Run a new TOP", ui_on, fixed = TRUE))

  # 1) Exit 4 (locked) -> wrapper runs (even if tmp_lock exists), returns exit 4 -> panel shows TOP, PID, start time
  writeLines('{"top_code":"1305.00","pid":42424,"started":"2026-12-10T23:00:00Z","host":"mybox"}', tmp_lock)
  assign("spawn_pipeline_process", function(repo_root, top_code, dry_run = FALSE, max_cost = 1.00, force_rerun = FALSE) {
    list(is_alive = function() FALSE, get_exit_status = function() 4L, kill = function() NULL)
  }, envir = app_env)

  shiny::testServer(app_env$server, {
    session$setInputs(run_top_code = "0502.00", run_max_cost = 1.00, run_force_rerun = FALSE)
    # Run button disabled before Estimate
    btn_before <- as.character(output$run_button_ui$html)
    testthat::expect_true(grepl('disabled="disabled"', btn_before, fixed = TRUE))

    # Clicking Estimate does NOT block on lock file; it launches wrapper and surfaces exit 4 lock holder in panel
    session$setInputs(estimate_top_btn = 1)
    session$flushReact()
    est_html <- as.character(output$run_estimate_ui$html)
    testthat::expect_true(grepl("Another run is active: TOP 1305.00, PID 42424, started 2026-12-10T23:00:00Z", est_html, fixed = TRUE))
    testthat::expect_true(grepl("4 (locked:", est_html, fixed = TRUE))

    # After successful Estimate under cap: Run button enabled (no pre-check lock block)
    estimate_result_rv(list(
      status = "dry_run_ok",
      preflight = list(programs_with_plos = 31L, unique_plos = 92L, colleges = 13L, pool_gate = "evaluable"),
      estimate = list(panel_size = 17L, panel_exact = FALSE, total_est_usd = 0.0885,
                      embedding_est_usd = 0.00041, draw1_est_usd = 0.0441, draw2_est_usd = 0.0441)
    ))
    run_failure_rv(NULL)
    session$flushReact()
    btn_after <- as.character(output$run_button_ui$html)
    testthat::expect_false(grepl('disabled="disabled"', btn_after, fixed = TRUE))
  })

  # 2) Process start failure (e.g. executable not found) -> error text shown in Estimate & Run Status panel
  assign("spawn_pipeline_process", function(repo_root, top_code, dry_run = FALSE, max_cost = 1.00, force_rerun = FALSE) {
    stop("cannot spawn 'uv': No such file or directory")
  }, envir = app_env)

  shiny::testServer(app_env$server, {
    session$setInputs(run_top_code = "0502.00", run_max_cost = 1.00, run_force_rerun = FALSE, estimate_top_btn = 1)
    session$flushReact()
    est_html <- as.character(output$run_estimate_ui$html)
    testthat::expect_true(grepl("Failed to start pipeline process", est_html, fixed = TRUE))
    testthat::expect_true(grepl("No such file or directory", est_html, fixed = TRUE))
  })
})
