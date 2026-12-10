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

testthat::test_that("Run a new TOP tab is hidden unless APP_ALLOW_RUNS == 'true' and Run button gating works", {
  app_env <- extract_server_fn(file.path(APP_DIR, "app.R"))

  old_val <- Sys.getenv("APP_ALLOW_RUNS", unset = NA_character_)
  on.exit({
    if (is.na(old_val)) Sys.unsetenv("APP_ALLOW_RUNS") else Sys.setenv(APP_ALLOW_RUNS = old_val)
  }, add = TRUE)

  Sys.unsetenv("APP_ALLOW_RUNS")
  ui_off <- paste(as.character(app_env$ui(NULL)), collapse = "\n")
  testthat::expect_false(grepl("Run a new TOP", ui_off, fixed = TRUE))

  Sys.setenv(APP_ALLOW_RUNS = "true")
  ui_on <- paste(as.character(app_env$ui(NULL)), collapse = "\n")
  testthat::expect_true(grepl("Run a new TOP", ui_on, fixed = TRUE))

  # Mock spawn_pipeline_process so no real subprocess is launched during testServer
  mock_spawn <- function(repo_root, top_code, dry_run = FALSE, max_cost = 1.00, force_rerun = FALSE) {
    list(is_alive = function() FALSE, kill = function() NULL)
  }
  assign("spawn_pipeline_process", mock_spawn, envir = app_env)

  shiny::testServer(app_env$server, {
    session$setInputs(run_top_code = "0502.00", run_max_cost = 1.00, run_force_rerun = FALSE)
    # Before Estimate: Run button must be disabled
    btn_before <- as.character(output$run_button_ui$html)
    testthat::expect_true(grepl("disabled", btn_before, fixed = TRUE))

    # After valid Estimate under cap: Run button enabled (unless lock exists)
    estimate_result_rv(list(
      status = "dry_run_ok",
      preflight = list(programs_with_plos = 31L, unique_plos = 92L, colleges = 13L, pool_gate = "evaluable"),
      estimate = list(panel_size = 17L, panel_exact = FALSE, total_est_usd = 0.0885,
                      embedding_est_usd = 0.00041, draw1_est_usd = 0.0441, draw2_est_usd = 0.0441)
    ))
    session$flushReact()
    btn_after <- as.character(output$run_button_ui$html)
    testthat::expect_false(grepl('disabled="disabled"', btn_after, fixed = TRUE))

    # When outputs/.run_top.lock exists: Run button must be disabled
    lock_p <- file.path(REPO_ROOT, "outputs", ".run_top.lock")
    existed <- file.exists(lock_p)
    if (!existed) writeLines('{"top_code":"0502.00","pid":12345}', lock_p)
    on.exit({ if (!existed && file.exists(lock_p)) unlink(lock_p) }, add = TRUE)
    # Trigger reactive invalidation via run_max_cost
    session$setInputs(run_max_cost = 1.01)
    session$flushReact()
    btn_locked <- as.character(output$run_button_ui$html)
    testthat::expect_true(grepl('disabled="disabled"', btn_locked, fixed = TRUE))
  })
})

