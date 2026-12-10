# Tests for pre-built app_data/*.rds outputs from app/build_app_data.R

norm_ws_r <- function(x) {
  stringr::str_squish(ifelse(is.na(x), "", as.character(x)))
}

testthat::test_that("build_app_data --top 0956.50 rebuilds only 0956_50.rds leaving other .rds mtimes unchanged", {
  # Record mtimes of other RDS files before targeted build
  p_0708 <- file.path(APP_DATA_DIR, "0708_10.rds")
  p_0113 <- file.path(APP_DATA_DIR, "0113_00.rds")
  p_0956 <- file.path(APP_DATA_DIR, "0956_50.rds")
  mt_0708_before <- file.info(p_0708)$mtime
  mt_0113_before <- file.info(p_0113)$mtime

  rscript_bin <- file.path(R.home("bin"), "Rscript.exe")
  if (!file.exists(rscript_bin)) rscript_bin <- Sys.which("Rscript")
  rc <- system2(rscript_bin, c(file.path(REPO_ROOT, "app", "build_app_data.R"), "--top", "0956.50"))
  testthat::expect_equal(rc, 0L)
  testthat::expect_equal(file.info(p_0708)$mtime, mt_0708_before)
  testthat::expect_equal(file.info(p_0113)$mtime, mt_0113_before)
  testthat::expect_true(file.exists(p_0956))
})

testthat::test_that("index and per-TOP RDS files exist with exact suggestion counts", {
  idx_path <- file.path(APP_DATA_DIR, "index.rds")
  testthat::expect_true(file.exists(idx_path))
  idx <- readRDS(idx_path)
  slugs <- vapply(idx$tops, function(x) x$slug, character(1))
  testthat::expect_true(all(c("0956_50", "0708_10", "0113_00") %in% slugs))

  expected_counts <- c("0956_50" = 9L, "0708_10" = 4L, "0113_00" = 1L)
  for (sl in names(expected_counts)) {
    obj <- readRDS(file.path(APP_DATA_DIR, paste0(sl, ".rds")))
    src_csv <- readr::read_csv(
      file.path(REPO_ROOT, "outputs", paste0("run_top_", sl, "_v2"), "suggested_socs.csv"),
      col_types = readr::cols(.default = readr::col_character()),
      show_col_types = FALSE
    )
    testthat::expect_equal(nrow(obj$suggestions), expected_counts[[sl]], info = sl)
    testthat::expect_equal(nrow(obj$suggestions), nrow(src_csv), info = sl)
  }
})

testthat::test_that("job_zone, soc6_all_other, pool_gate, and rank_suppressed flags match spec", {
  d0956 <- readRDS(file.path(APP_DATA_DIR, "0956_50.rds"))
  d0708 <- readRDS(file.path(APP_DATA_DIR, "0708_10.rds"))
  d0113 <- readRDS(file.path(APP_DATA_DIR, "0113_00.rds"))

  for (d in list(d0956, d0708, d0113)) {
    testthat::expect_false(any(is.na(d$suggestions$job_zone)), info = d$slug)
    testthat::expect_true(all(d$suggestions$job_zone %in% 1:5), info = d$slug)
  }

  s0708 <- d0708$suggestions
  testthat::expect_equal(s0708$soc6_all_other[s0708$onetsoc_code == "15-1299.05"], "Y")
  testthat::expect_equal(s0708$soc6_all_other[s0708$onetsoc_code == "15-1299.08"], "Y")

  testthat::expect_equal(d0113$pool_header$pool_gate, "not_evaluable")
  testthat::expect_equal(d0956$pool_header$pool_gate, "evaluable")
  testthat::expect_equal(d0708$pool_header$pool_gate, "evaluable")

  s0113 <- d0113$suggestions
  s0956 <- d0956$suggestions
  testthat::expect_true(grepl("rank_suppressed", s0113$flags[s0113$onetsoc_code == "17-3024.00"], fixed = TRUE))
  testthat::expect_true(grepl("rank_suppressed", s0956$flags[s0956$onetsoc_code == "17-3011.00"], fixed = TRUE))
})

testthat::test_that("evidence rows equal judged task count and positive quotes match cited full PLOs", {
  for (sl in c("0956_50", "0708_10", "0113_00")) {
    d <- readRDS(file.path(APP_DATA_DIR, paste0(sl, ".rds")))
    judg_raw <- readr::read_csv(
      file.path(REPO_ROOT, "outputs", paste0("run_top_", sl, "_v2"), "structured_alignment_judgments.csv"),
      col_types = readr::cols(.default = readr::col_character()),
      show_col_types = FALSE
    )
    plos_raw <- readr::read_csv(
      file.path(REPO_ROOT, "outputs", paste0("run_top_", sl, "_v2"), "top_unique_plos.csv"),
      col_types = readr::cols(.default = readr::col_character()),
      show_col_types = FALSE
    )
    plo_map <- stats::setNames(plos_raw$text, plos_raw$objective_id)

    for (soc in d$suggestions$onetsoc_code) {
      n_ev <- sum(d$evidence$onetsoc_code == soc)
      n_j <- sum(judg_raw$onetsoc_code == soc)
      testthat::expect_equal(n_ev, n_j, info = paste(sl, soc))
    }

    pos_ev <- d$evidence[d$evidence$validated_classification %in% c("direct", "partial"), , drop = FALSE]
    testthat::expect_gt(nrow(pos_ev), 0L)
    for (i in seq_len(nrow(pos_ev))) {
      q <- norm_ws_r(pos_ev$evidence_quote[i])
      testthat::expect_true(nzchar(q), info = paste(sl, pos_ev$onetsoc_code[i], pos_ev$task_id[i]))
      pids <- trimws(unlist(strsplit(pos_ev$supporting_plo_ids[i], "\\|")))
      pids <- pids[nzchar(pids)]
      testthat::expect_true(length(pids) > 0L, info = paste(sl, pos_ev$task_id[i]))
      matched <- any(vapply(pids, function(pid) {
        txt <- norm_ws_r(plo_map[[pid]])
        grepl(q, txt, fixed = TRUE) || (nchar(q) >= 20 && grepl(sub("[.…]+$", "", q), txt, fixed = TRUE))
      }, logical(1)))
      testthat::expect_true(matched, info = paste(sl, pos_ev$onetsoc_code[i], pos_ev$task_id[i], q))
    }
  }
})
