# shiny::testServer smoke tests for app/app.R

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

testthat::test_that("Crosswalk tab loads for each TOP, hide JZ 4-5 toggle works, and Check my SOC list has on crosswalk", {
  app_env <- extract_server_fn(file.path(APP_DIR, "app.R"))
  server_fn <- app_env$server

  shiny::testServer(server_fn, {
    idx <- app_env$INDEX_RDS
    for (entry in idx$tops) {
      sl <- entry$slug
      session$setInputs(
        top_slug = sl,
        show_suppressed = FALSE,
        hide_job_zone_45 = FALSE,
        cw_hide_all_other = FALSE,
        cw_hide_education = FALSE,
        sug_hide_all_other = FALSE,
        sug_hide_education = FALSE,
        ret_hide_all_other = FALSE,
        ret_hide_education = FALSE,
        cw_evidence_show_all = FALSE,
        evidence_show_all = FALSE
      )
      d <- current_data()
      testthat::expect_equal(d$slug, sl)
      cw_hdr <- as.character(output$crosswalk_header_ui$html)
      testthat::expect_true(grepl("COE TOP-CIP-SOC Crosswalk, revision February 2025", cw_hdr, fixed = TRUE))
      testthat::expect_gt(nrow(d$crosswalk), 0L)
      # Both toggles off -> exact row counts match untagged build
      testthat::expect_equal(nrow(filtered_crosswalk()), nrow(d$crosswalk))
      testthat::expect_equal(nrow(filtered_retrieval_only()), nrow(d$retrieval_only))

      # Crosswalk row click / selected_soc -> evidence view works
      cw_with_code <- d$crosswalk[nzchar(d$crosswalk$best_onetsoc_code), , drop = FALSE]
      if (nrow(cw_with_code) > 0) {
        selected_soc(cw_with_code$best_onetsoc_code[1])
        session$flushReact()
        ev_html <- as.character(output$crosswalk_evidence_section_ui$html)
        testthat::expect_true(grepl(cw_with_code$best_onetsoc_code[1], ev_html, fixed = TRUE))
      }
    }

    # Test Job Zone 4-5 hide toggle on 0708_10 (which has Job Zone 4-5 suggestions)
    session$setInputs(top_slug = "0708_10", show_suppressed = TRUE, hide_job_zone_45 = FALSE,
                      sug_hide_all_other = FALSE, sug_hide_education = FALSE)
    s_all <- filtered_suggestions()
    testthat::expect_true(any(s_all$job_zone >= 4L))
    session$setInputs(hide_job_zone_45 = TRUE)
    s_no45 <- filtered_suggestions()
    testthat::expect_false(any(!is.na(s_no45$job_zone) & s_no45$job_zone >= 4L))
    expected_kept <- s_all[is.na(s_all$job_zone) | s_all$job_zone < 4L, , drop = FALSE]
    testthat::expect_equal(nrow(s_no45), nrow(expected_kept))

    # Test Hide All Other and Hide education/teaching (25-xxxx) toggles on 1305_00 (has both tags)
    session$setInputs(
      top_slug = "1305_00",
      show_suppressed = TRUE,
      hide_job_zone_45 = FALSE,
      cw_hide_all_other = FALSE,
      cw_hide_education = FALSE,
      sug_hide_all_other = FALSE,
      sug_hide_education = FALSE,
      ret_hide_all_other = FALSE,
      ret_hide_education = FALSE
    )
    d13 <- current_data()
    testthat::expect_equal(nrow(filtered_crosswalk()), nrow(d13$crosswalk))
    testthat::expect_equal(nrow(filtered_suggestions()), nrow(d13$suggestions))
    testthat::expect_equal(nrow(filtered_retrieval_only()), nrow(d13$retrieval_only))

    # Crosswalk: Hide All Other hides only all_other == "Y"
    session$setInputs(cw_hide_all_other = TRUE)
    cw_no_ao <- filtered_crosswalk()
    testthat::expect_false(any(cw_no_ao$all_other == "Y"))
    testthat::expect_equal(nrow(cw_no_ao), sum(d13$crosswalk$all_other != "Y"))
    session$setInputs(cw_hide_all_other = FALSE, cw_hide_education = TRUE)
    cw_no_edu <- filtered_crosswalk()
    testthat::expect_false(any(cw_no_edu$education == "Y"))
    testthat::expect_equal(nrow(cw_no_edu), sum(d13$crosswalk$education != "Y"))

    # Suggestions: Hide education hides only 25-xxxx
    session$setInputs(sug_hide_education = TRUE)
    sug_no_edu <- filtered_suggestions()
    testthat::expect_false(any(sug_no_edu$education == "Y"))
    testthat::expect_equal(nrow(sug_no_edu), sum(d13$suggestions$education != "Y"))
    # Suggestions on 0708_10: Hide All Other hides only all_other == "Y"
    session$setInputs(top_slug = "0708_10", show_suppressed = TRUE, sug_hide_all_other = TRUE, sug_hide_education = FALSE)
    d07 <- current_data()
    sug07_no_ao <- filtered_suggestions()
    testthat::expect_false(any(sug07_no_ao$all_other == "Y"))
    testthat::expect_equal(nrow(sug07_no_ao), sum(d07$suggestions$all_other != "Y"))

    # Retrieved, not judged: Hide All Other + Hide education
    session$setInputs(top_slug = "1305_00", ret_hide_all_other = TRUE, ret_hide_education = FALSE)
    ret_no_ao <- filtered_retrieval_only()
    testthat::expect_false(any(ret_no_ao$all_other == "Y"))
    testthat::expect_equal(nrow(ret_no_ao), sum(d13$retrieval_only$all_other != "Y"))
    session$setInputs(ret_hide_all_other = FALSE, ret_hide_education = TRUE)
    ret_no_edu <- filtered_retrieval_only()
    testthat::expect_false(any(ret_no_edu$education == "Y"))
    testthat::expect_equal(nrow(ret_no_edu), sum(d13$retrieval_only$education != "Y"))

    # Check my SOC list: 51-4121 (on crosswalk) and 51-4192 (not on crosswalk) on 0956.50
    session$setInputs(
      top_slug = "0956_50",
      soc_list_input = "51-4121\n51-4192, 11-1011.00",
      check_soc_btn = 1
    )
    res <- checked_result()
    testthat::expect_equal(nrow(res$checked), 3L)
    testthat::expect_equal(res$checked$on_crosswalk[res$checked$entered_code == "51-4121"], "Y")
    testthat::expect_equal(res$checked$crosswalk_state[res$checked$entered_code == "51-4121"], "documented")
    testthat::expect_equal(res$checked$on_crosswalk[res$checked$entered_code == "51-4192"], "N")
    testthat::expect_equal(res$checked$crosswalk_state[res$checked$entered_code == "51-4192"], "")
    testthat::expect_equal(res$checked$on_crosswalk[res$checked$entered_code == "11-1011.00"], "N")
  })
})

testthat::test_that("Run tab: gating, exit 4 locked holder display, start failure, done_with_failures, and no real lock touched", {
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

  Sys.unsetenv("APP_ALLOW_RUNS")
  ui_off <- paste(as.character(app_env$ui(NULL)), collapse = "\n")
  testthat::expect_false(grepl("Run a new TOP", ui_off, fixed = TRUE))

  Sys.setenv(APP_ALLOW_RUNS = "true")
  ui_on <- paste(as.character(app_env$ui(NULL)), collapse = "\n")
  testthat::expect_true(grepl("Run a new TOP", ui_on, fixed = TRUE))

  writeLines('{"top_code":"1305.00","pid":42424,"started":"2026-12-10T23:00:00Z","host":"mybox"}', tmp_lock)
  assign("spawn_pipeline_process", function(repo_root, top_code, dry_run = FALSE, max_cost = 1.00, force_rerun = FALSE) {
    list(is_alive = function() FALSE, get_exit_status = function() 4L, kill = function() NULL)
  }, envir = app_env)

  shiny::testServer(app_env$server, {
    session$setInputs(run_top_code = "0502.00", run_max_cost = 1.00, run_force_rerun = FALSE)
    btn_before <- as.character(output$run_button_ui$html)
    testthat::expect_true(grepl('disabled="disabled"', btn_before, fixed = TRUE))

    meta_html <- as.character(output$run_top_meta_ui$html)
    testthat::expect_true(grepl("<table", meta_html, fixed = TRUE))

    session$setInputs(estimate_top_btn = 1)
    session$flushReact()
    est_html <- as.character(output$run_estimate_ui$html)
    testthat::expect_true(grepl("Another run is active: TOP 1305.00, PID 42424, started 2026-12-10T23:00:00Z", est_html, fixed = TRUE))

    # done_with_failures renders failed SOC list
    run_failure_rv(NULL)
    run_status_rv(list(
      top = "0835.20",
      stage = "app_data",
      state = "done_with_failures",
      spend_usd = 0.157704,
      failed_socs = list(list(soc = "29-1229.06", errors = list("1 task(s) not judged, first 17260")))
    ))
    session$flushReact()
    st_html <- as.character(output$run_status_ui$html)
    testthat::expect_true(grepl("29-1229.06", st_html, fixed = TRUE))
    testthat::expect_true(grepl("1 task(s) not judged", st_html, fixed = TRUE))
  })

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
