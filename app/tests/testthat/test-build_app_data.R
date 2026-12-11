# Tests for COE TOP-CIP-SOC crosswalk preparation and pre-built app_data/*.rds outputs

norm_ws_r <- function(x) {
  stringr::str_squish(ifelse(is.na(x), "", as.character(x)))
}

testthat::test_that("crosswalk prep outputs exact counts and expected TOP SOC sets", {
  cw_dir <- file.path(REPO_ROOT, "data", "crosswalk")
  man <- jsonlite::fromJSON(file.path(cw_dir, "crosswalk_manifest.json"), simplifyVector = TRUE)
  testthat::expect_equal(man$revision_date, "February 2025")
  testthat::expect_equal(man$counts$source_rows, 2230L)
  testthat::expect_equal(man$counts$distinct_tops, 384L)
  testthat::expect_equal(man$counts$distinct_top_cip_pairs, 776L)
  testthat::expect_equal(man$counts$distinct_top_soc_pairs, 1685L)
  testthat::expect_equal(man$counts$rows_added_by_coe, 122L)
  testthat::expect_equal(man$conflicts_count, 0L)

  # Conflicts report no longer lists 29-2072 or 29-9021
  conf_socs <- if (length(man$conflicts) > 0) vapply(man$conflicts, function(x) x$soc6, character(1)) else character(0)
  testthat::expect_false(any(c("29-2072", "29-9021") %in% conf_socs))

  # 25-9045 maps to 25-9042, 25-9043, 25-9049 in soc2018_to_onet.csv
  s2o <- readr::read_csv(
    file.path(cw_dir, "soc2018_to_onet.csv"),
    col_types = readr::cols(.default = readr::col_character()),
    show_col_types = FALSE
  )
  m_259045 <- sort(unique(s2o$soc2018_code[s2o$crosswalk_soc == "25-9045"]))
  testthat::expect_equal(m_259045, c("25-9042", "25-9043", "25-9049"))

  # Five Lightcast aggregate codes map to all listed components present in O*NET-SOC 2019
  lc_expected <- list(
    "13-1028" = c("13-1021.00", "13-1022.00", "13-1023.00"),
    "13-2028" = c("13-2022.00", "13-2023.00"),
    "29-2018" = c("29-2011.00", "29-2011.01", "29-2011.02", "29-2011.04", "29-2012.00", "29-2012.01"),
    "31-1128" = c("31-1121.00", "31-1122.00"),
    "39-7018" = c("39-7011.00", "39-7012.00")
  )
  for (agg in names(lc_expected)) {
    sub_s2o <- s2o[s2o$crosswalk_soc == agg, , drop = FALSE]
    testthat::expect_equal(sort(unique(sub_s2o$onetsoc_code)), lc_expected[[agg]], info = agg)
    testthat::expect_true(all(sub_s2o$source == "Lightcast aggregate code; components specified by COE analyst"), info = agg)
  }

  # 55-9999 and 99-9999 placeholders are never mapped in soc2018_to_onet.csv, and unmapped_socs.csv is empty
  testthat::expect_false(any(c("55-9999", "99-9999") %in% s2o$crosswalk_soc))
  unm <- readr::read_csv(
    file.path(cw_dir, "unmapped_socs.csv"),
    col_types = readr::cols(.default = readr::col_character()),
    show_col_types = FALSE
  )
  testthat::expect_equal(nrow(unm), 0L)
  testthat::expect_equal(man$counts$unmapped_socs, 0L)

  cw_ts <- readr::read_csv(
    file.path(cw_dir, "crosswalk_top_soc.csv"),
    col_types = readr::cols(.default = readr::col_character()),
    show_col_types = FALSE
  )
  testthat::expect_equal(nrow(cw_ts), 1685L)
  testthat::expect_equal(length(unique(cw_ts$top)), 384L)

  expected_sets <- list(
    "0956.50" = c("17-3028", "17-3029", "51-4121", "51-4122"),
    "0708.10" = c("11-3021", "15-1211", "15-1212", "15-1231", "15-1241", "15-1242", "15-1243", "15-1244", "15-1251", "15-1252", "15-1253"),
    "0113.00" = c("19-1012", "19-4012", "19-4013", "45-1011", "45-2011", "51-3092", "51-9012"),
    "1305.00" = c("21-1099", "25-2011", "25-2012", "25-2021", "25-9045", "29-1129", "39-9011"),
    "0835.20" = c("29-9091", "39-9031")
  )
  for (tp in names(expected_sets)) {
    got <- sort(unique(cw_ts$soc6[cw_ts$top == tp]))
    testthat::expect_equal(got, expected_sets[[tp]], info = tp)
  }
})

testthat::test_that("build_app_data --top 0956.50 rebuilds only 0956_50.rds leaving other .rds mtimes unchanged", {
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

testthat::test_that("all 5 TOPs have crosswalk states != not judged and suggestions exclude TOP crosswalk soc6", {
  idx_path <- file.path(APP_DATA_DIR, "index.rds")
  testthat::expect_true(file.exists(idx_path))
  idx <- readRDS(idx_path)
  slugs <- vapply(idx$tops, function(x) x$slug, character(1))
  five <- c("0956_50", "0708_10", "0113_00", "1305_00", "0835_20")
  testthat::expect_true(all(five %in% slugs))

  valid_cw_states <- c("documented", "weakly_documented", "not_documented", "not_evaluable", "no_onet_tasks", "failed")
  for (sl in five) {
    d <- readRDS(file.path(APP_DATA_DIR, paste0(sl, ".rds")))
    testthat::expect_gt(nrow(d$crosswalk), 0L)
    testthat::expect_true(all(d$crosswalk$state %in% valid_cw_states), info = sl)
    testthat::expect_false(any(d$crosswalk$state == "not judged"), info = sl)

    # Suggestions never contain a soc6 on that TOP's crosswalk
    cw_socs <- unique(d$crosswalk$soc6)
    testthat::expect_false(any(d$suggestions$soc6 %in% cw_socs), info = sl)

    # Job zone present for every suggestion row and flag renamed
    testthat::expect_false(any(is.na(d$suggestions$job_zone)), info = sl)
    testthat::expect_true(all(d$suggestions$job_zone %in% 1:5), info = sl)
    testthat::expect_false(any(grepl("Job Zone >= 4", d$suggestions$flags, fixed = TRUE)), info = sl)
  }

  d0835 <- readRDS(file.path(APP_DATA_DIR, "0835_20.rds"))
  testthat::expect_false(any(d0835$suggestions$soc6 %in% c("29-9091", "39-9031")))

  d0708 <- readRDS(file.path(APP_DATA_DIR, "0708_10.rds"))
  testthat::expect_false(any(d0708$suggestions$soc6 == "15-1211"))

  d0113 <- readRDS(file.path(APP_DATA_DIR, "0113_00.rds"))
  testthat::expect_equal(d0113$pool_header$pool_gate, "not_evaluable")
  testthat::expect_true(any(d0113$crosswalk$state == "not_evaluable"))
  # 0113.00 crosswalk rows 19-4012 and 45-1011 carry "low PLO similarity"
  testthat::expect_true(grepl("low PLO similarity", d0113$crosswalk$flags[d0113$crosswalk$soc6 == "19-4012"], fixed = TRUE))
  testthat::expect_true(grepl("low PLO similarity", d0113$crosswalk$flags[d0113$crosswalk$soc6 == "45-1011"], fixed = TRUE))

  # 1305.00 crosswalk state for 25-9045 is no longer no_onet_tasks (25-9042.00 / 25-9043.00 judged)
  d1305 <- readRDS(file.path(APP_DATA_DIR, "1305_00.rds"))
  st_259045 <- d1305$crosswalk$state[d1305$crosswalk$soc6 == "25-9045"]
  testthat::expect_false(identical(st_259045, "no_onet_tasks"))
  testthat::expect_equal(st_259045, "documented")
  testthat::expect_equal(d1305$crosswalk$state[d1305$crosswalk$soc6 == "21-1099"], "no_onet_tasks")

  # 0956.50 crosswalk 17-3029 is evaluated through 17-3029.01 and carries the all_other tag
  d0956 <- readRDS(file.path(APP_DATA_DIR, "0956_50.rds"))
  cw_173029 <- d0956$crosswalk[d0956$crosswalk$soc6 == "17-3029", , drop = FALSE]
  testthat::expect_equal(cw_173029$best_onetsoc_code, "17-3029.01")
  testthat::expect_equal(cw_173029$all_other, "Y")
  testthat::expect_true(grepl("All Other — LMA data only at 6-digit level", cw_173029$flags, fixed = TRUE))
})

testthat::test_that("placeholder SOCs 55-9999 and 99-9999 get state no_soc_in_crosswalk and sort last", {
  # Synthetic build_all run in a temp dir copying an existing run_top folder and injecting 55-9999 + 99-9999
  tmp_root <- tempfile("cw_placeholder_test_")
  dir.create(tmp_root, recursive = TRUE)
  on.exit(unlink(tmp_root, recursive = TRUE), add = TRUE)

  # Symlink/copy minimal required tree into tmp_root
  dir.create(file.path(tmp_root, "scripts"), recursive = TRUE)
  dir.create(file.path(tmp_root, "cache"), recursive = TRUE)
  dir.create(file.path(tmp_root, "data", "crosswalk"), recursive = TRUE)
  dir.create(file.path(tmp_root, "outputs", "run_top_0835_20_v2"), recursive = TRUE)
  dir.create(file.path(tmp_root, "app_data"), recursive = TRUE)

  file.copy(file.path(REPO_ROOT, "scripts", "aoc_validation_v2.py"), file.path(tmp_root, "scripts", "aoc_validation_v2.py"))
  file.copy(file.path(REPO_ROOT, "cache", "onet31.sqlite"), file.path(tmp_root, "cache", "onet31.sqlite"))
  file.copy(file.path(REPO_ROOT, "cache", "onet31_supplement.sqlite"), file.path(tmp_root, "cache", "onet31_supplement.sqlite"))
  for (fn in c("crosswalk_soc_attributes.csv", "soc2018_to_onet.csv", "unmapped_socs.csv", "crosswalk_manifest.json")) {
    file.copy(file.path(REPO_ROOT, "data", "crosswalk", fn), file.path(tmp_root, "data", "crosswalk", fn))
  }
  cw_ts <- readr::read_csv(file.path(REPO_ROOT, "data", "crosswalk", "crosswalk_top_soc.csv"),
                           col_types = readr::cols(.default = readr::col_character()), show_col_types = FALSE)
  ph_rows <- data.frame(
    top = c("0835.20", "0835.20"),
    top_title = c("Fitness Trainer", "Fitness Trainer"),
    soc6 = c("99-9999", "55-9999"),
    soc_title = c("NO MATCH", "Military-only occupations"),
    cips = c("31.0507 - Physical Fitness Technician", "31.0507 - Physical Fitness Technician"),
    entry_ed_bls = c("", ""),
    work_experience = c("", ""),
    ojt = c("", ""),
    cte = c("Y", "Y"),
    sector = c("Education", "Public Services"),
    coe_skill_level = c("", ""),
    added_by_coe = c("N", "N"),
    stringsAsFactors = FALSE
  )
  readr::write_csv(dplyr::bind_rows(cw_ts, ph_rows), file.path(tmp_root, "data", "crosswalk", "crosswalk_top_soc.csv"), na = "")

  src_out <- file.path(REPO_ROOT, "outputs", "run_top_0835_20_v2")
  for (f in list.files(src_out, full.names = TRUE)) {
    if (file.info(f)$isdir == FALSE) {
      file.copy(f, file.path(tmp_root, "outputs", "run_top_0835_20_v2", basename(f)))
    }
  }
  # Also place LMA JSON where build_all looks (repo_root/../LMA_DB/output/coe_code_alignments.json) -> use real repo_root parent
  # Wait: build_all resolves file.path(repo_root, "..", "LMA_DB", "output", "coe_code_alignments.json"), so put tmp_root under dirname(REPO_ROOT)
  tmp_root2 <- tempfile("cw_placeholder_test_", tmpdir = dirname(REPO_ROOT))
  on.exit(unlink(tmp_root2, recursive = TRUE), add = TRUE)
  file.rename(tmp_root, tmp_root2)

  rscript_bin <- file.path(R.home("bin"), "Rscript.exe")
  if (!file.exists(rscript_bin)) rscript_bin <- Sys.which("Rscript")
  build_env <- new.env(parent = globalenv())
  suppressWarnings(sys.source(file.path(REPO_ROOT, "app", "build_app_data.R"), envir = build_env))
  build_env$build_all(repo_root = tmp_root2, out_dir = file.path(tmp_root2, "app_data"), target_top = "0835.20")

  d_ph <- readRDS(file.path(tmp_root2, "app_data", "0835_20.rds"))
  cw_ph <- d_ph$crosswalk
  testthat::expect_equal(nrow(cw_ph), 4L)
  testthat::expect_equal(cw_ph$state[cw_ph$soc6 == "55-9999"], "no_soc_in_crosswalk")
  testthat::expect_equal(cw_ph$state[cw_ph$soc6 == "99-9999"], "no_soc_in_crosswalk")
  testthat::expect_equal(cw_ph$soc_title[cw_ph$soc6 == "55-9999"], "Military-only occupations")
  testthat::expect_equal(cw_ph$soc_title[cw_ph$soc6 == "99-9999"], "NO MATCH")
  # Listed after all other states
  testthat::expect_equal(tail(cw_ph$state, 2), c("no_soc_in_crosswalk", "no_soc_in_crosswalk"))
  testthat::expect_equal(tail(cw_ph$soc6, 2), c("55-9999", "99-9999"))
  testthat::expect_equal(cw_ph$all_other[cw_ph$soc6 == "99-9999"], "N")
})

testthat::test_that("evidence rows equal judged task count and positive quotes match cited full PLOs", {
  for (sl in c("0956_50", "0708_10", "0113_00", "1305_00", "0835_20")) {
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
