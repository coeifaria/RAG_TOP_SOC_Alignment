# shiny::testServer smoke test for app/app.R

extract_server_fn <- function(app_r_path) {
  exprs <- parse(file = app_r_path)
  env <- new.env(parent = globalenv())
  # Evaluate non-shinyApp expressions (loads INDEX_RDS, APP_DATA_BY_SLUG, ui, server)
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
    # Load each TOP and confirm pool_header_ui, suggestions_table, and check_soc_list work
    for (sl in c("0956_50", "0708_10", "0113_00")) {
      session$setInputs(top_slug = sl, show_suppressed = FALSE)
      d <- current_data()
      testthat::expect_equal(d$slug, sl)
      hdr_html <- as.character(output$pool_header_ui$html)
      testthat::expect_true(grepl(d$top_code, hdr_html, fixed = TRUE))

      if (sl == "0113_00") {
        banner_html <- as.character(output$pool_gate_banner_ui$html)
        testthat::expect_true(grepl("Thin or knowledge-worded PLO pool", banner_html, fixed = TRUE))
      }

      # Row click / selected_soc -> evidence_section_ui renders
      sug_first <- d$suggestions$onetsoc_code[1]
      selected_soc(sug_first)
      session$flushReact()
      ev_html <- as.character(output$evidence_section_ui$html)
      testthat::expect_true(grepl(sug_first, ev_html, fixed = TRUE))
    }

    # Check my SOC list on 0956_50: 1 judged suggested, 1 judged LMA, 1 unjudged O*NET SOC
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
    # 51-4192.00 was entered, so it must NOT appear in not_on_list
    testthat::expect_false("51-4192.00" %in% res$not_on_list$onetsoc_code)
    testthat::expect_true("51-4061.00" %in% res$not_on_list$onetsoc_code)
  })
})
