# Pure helper functions for the read-only TOP->SOC Suggestion Shiny App.
# Loaded by app/app.R and app/tests/testthat/

parse_soc_input <- function(raw_text) {
  if (is.null(raw_text) || !nzchar(trimws(raw_text))) {
    return(character(0))
  }
  toks <- unlist(strsplit(raw_text, "[,;\r\n]+"))
  toks <- trimws(toks)
  toks <- toks[nzchar(toks)]
  unique(toks)
}

compute_soc_audit_state <- function(pool_gate, n_pos, cov, min_pos = 2L, min_cov = 0.10) {
  if (identical(pool_gate, "not_evaluable")) {
    return("not_evaluable")
  }
  if (!is.na(n_pos) && !is.na(cov) && n_pos >= min_pos && cov >= min_cov) {
    return("supported")
  }
  "unsupported"
}

check_soc_list_rows <- function(top_data, entered_codes) {
  codes <- unique(trimws(as.character(entered_codes)))
  codes <- codes[nzchar(codes)]

  sug <- top_data$suggestions
  cov_df <- top_data$coverage
  ranks_df <- top_data$candidate_rankings
  panel_df <- top_data$panel
  lma_df <- top_data$lma_audit
  ph <- top_data$pool_header
  titles <- top_data$occupation_titles
  jzs <- top_data$job_zones

  cw_df <- top_data$crosswalk
  cw_soc6_set <- if (!is.null(cw_df) && nrow(cw_df) > 0) unique(cw_df$soc6) else character(0)
  cw_state_by_soc6 <- if (!is.null(cw_df) && nrow(cw_df) > 0) stats::setNames(cw_df$state, cw_df$soc6) else character(0)

  min_pos <- ph$lma_min_pos_threshold %||% 2L
  min_cov <- ph$lma_min_cov_threshold %||% 0.10
  pool_gate <- ph$pool_gate %||% "evaluable"

  out_rows <- lapply(codes, function(code) {
    is_six <- grepl("^\\d{2}-\\d{4}$", code)
    soc6_val <- substr(code, 1, 7)
    on_cw <- if (soc6_val %in% cw_soc6_set) "Y" else "N"
    cw_state_val <- if (on_cw == "Y") unname(cw_state_by_soc6[[soc6_val]]) else ""

    matches_cov <- if (!is.null(cov_df) && nrow(cov_df) > 0) {
      if (is_six) cov_df[cov_df$soc6 == code, , drop = FALSE] else cov_df[cov_df$onetsoc_code == code, , drop = FALSE]
    } else {
      data.frame()
    }

    if (nrow(matches_cov) > 0) {
      best <- matches_cov[order(-matches_cov$weighted_task_coverage_V1V2, -matches_cov$n_positive), , drop = FALSE][1, ]
      det_code <- best$onetsoc_code
      audit_st <- compute_soc_audit_state(pool_gate, best$n_positive, best$weighted_task_coverage_V1V2, min_pos, min_cov)
      return(data.frame(
        entered_code = code,
        resolved_onetsoc = det_code,
        title = best$occupation_title,
        job_zone = as.integer(best$job_zone),
        on_crosswalk = on_cw,
        crosswalk_state = cw_state_val,
        status = "judged",
        weighted_coverage_pct = round(best$weighted_task_coverage_V1V2 * 100, 1),
        positives = as.integer(best$n_positive),
        stable_positives = as.integer(best$stable_positives),
        audit_state = audit_st,
        flags = ifelse(is.na(best$flags), "", best$flags),
        retrieval_rank_summary = paste0("tb_im=#", best$rank_task_best_im, ", RRF=#", best$rank_rrf),
        stringsAsFactors = FALSE
      ))
    }

    matches_rk <- if (!is.null(ranks_df) && nrow(ranks_df) > 0) {
      if (is_six) ranks_df[ranks_df$soc6 == code, , drop = FALSE] else ranks_df[ranks_df$onetsoc_code == code, , drop = FALSE]
    } else {
      data.frame()
    }

    if (nrow(matches_rk) > 0) {
      best_r <- matches_rk[order(matches_rk$rank_task_best_im), , drop = FALSE][1, ]
      return(data.frame(
        entered_code = code,
        resolved_onetsoc = best_r$onetsoc_code,
        title = best_r$title,
        job_zone = as.integer(best_r$job_zone),
        on_crosswalk = on_cw,
        crosswalk_state = cw_state_val,
        status = "not judged",
        weighted_coverage_pct = NA_real_,
        positives = NA_integer_,
        stable_positives = NA_integer_,
        audit_state = if (identical(pool_gate, "not_evaluable")) "not_evaluable" else "not_judged",
        flags = if (!is.na(best_r$job_zone) && best_r$job_zone >= 4L) "bachelor's+ (Job Zone 4\u20135)" else "",
        retrieval_rank_summary = paste0(
          "tb_im=#", best_r$rank_task_best_im,
          ", tb_im_nohub=#", best_r$rank_task_best_im_nohub,
          ", RRF=#", best_r$rank_rrf,
          ", plo_max=#", best_r$rank_mean_plo_max
        ),
        stringsAsFactors = FALSE
      ))
    }

    t_val <- if (code %in% names(titles)) titles[[code]] else "Unknown / not in O*NET 31.0 Core Task set"
    jz_val <- if (code %in% names(jzs)) as.integer(jzs[[code]]) else NA_integer_
    data.frame(
      entered_code = code,
      resolved_onetsoc = code,
      title = t_val,
      job_zone = jz_val,
      on_crosswalk = on_cw,
      crosswalk_state = cw_state_val,
      status = "not judged",
      weighted_coverage_pct = NA_real_,
      positives = NA_integer_,
      stable_positives = NA_integer_,
      audit_state = "not_in_inventory",
      flags = "",
      retrieval_rank_summary = "",
      stringsAsFactors = FALSE
    )
  })

  checked_df <- if (length(out_rows) > 0) dplyr::bind_rows(out_rows) else {
    data.frame(
      entered_code = character(0), resolved_onetsoc = character(0), title = character(0),
      job_zone = integer(0), on_crosswalk = character(0), crosswalk_state = character(0),
      status = character(0), weighted_coverage_pct = numeric(0),
      positives = integer(0), stable_positives = integer(0), audit_state = character(0),
      flags = character(0), retrieval_rank_summary = character(0), stringsAsFactors = FALSE
    )
  }

  # Suggested SOCs NOT in the entered list (match either 8-digit or 6-digit)
  entered_upper <- toupper(codes)
  not_on_list <- if (!is.null(sug) && nrow(sug) > 0) {
    keep <- !(toupper(sug$onetsoc_code) %in% entered_upper | toupper(sug$soc6) %in% entered_upper)
    sug[keep, , drop = FALSE]
  } else {
    sug
  }

  list(checked = checked_df, not_on_list = not_on_list)
}

`%||%` <- function(a, b) if (is.null(a) || length(a) == 0) b else a

app_runs_allowed <- function() {
  identical(tolower(trimws(Sys.getenv("APP_ALLOW_RUNS", unset = ""))), "true")
}

can_enable_run <- function(avail_row, est_result, max_cost = 1.00) {
  if (is.null(avail_row) || nrow(avail_row) == 0) return(FALSE)
  if (as.integer(avail_row$n_programs_with_plos[1]) <= 0L) return(FALSE)
  if (is.null(est_result) || !identical(est_result$status, "dry_run_ok")) return(FALSE)
  est_cost <- as.numeric(est_result$estimate$total_est_usd %||% Inf)
  !is.na(est_cost) && est_cost <= max_cost
}

format_exit_meaning <- function(exit_code) {
  code <- suppressWarnings(as.integer(exit_code))
  if (is.na(code)) return("unknown")
  switch(
    as.character(code),
    "0" = "0 (success)",
    "1" = "1 (unexpected error / stage failure)",
    "2" = "2 (no_plos: 0 Active COCI programs with PLOs)",
    "3" = "3 (over_cost_cap: estimate exceeds max-cost)",
    "4" = "4 (locked: another pipeline run is active)",
    sprintf("%d (pipeline error)", code)
  )
}

parse_lock_holder_message <- function(repo_root, st = NULL, log_lines = character(0)) {
  if (!is.null(st) && !is.null(st$lock_holder) && is.list(st$lock_holder)) {
    lh <- st$lock_holder
    return(sprintf(
      "Another run is active: TOP %s, PID %s, started %s",
      lh$top_code %||% "?", lh$pid %||% "?", lh$started %||% "?"
    ))
  }
  lock_path <- Sys.getenv("RUN_TOP_LOCK_PATH", unset = "")
  if (!nzchar(trimws(lock_path))) {
    lock_path <- file.path(repo_root, "outputs", ".run_top.lock")
  }
  if (file.exists(lock_path)) {
    info <- tryCatch(jsonlite::fromJSON(lock_path, simplifyVector = TRUE), error = function(e) NULL)
    if (is.list(info) && !is.null(info$top_code) && !is.null(info$pid)) {
      return(sprintf(
        "Another run is active: TOP %s, PID %s, started %s",
        info$top_code %||% "?", info$pid %||% "?", info$started %||% info$started_at %||% "?"
      ))
    }
  }
  if (!is.null(st) && !is.null(st$last_error) && nzchar(st$last_error) && grepl("^Another run is active:", st$last_error)) {
    return(st$last_error)
  }
  # Fallback: parse LOCKED log line from pipeline_log.txt
  locked_lines <- grep("LOCKED: live PID", log_lines, value = TRUE)
  if (length(locked_lines) > 0) {
    ln <- utils::tail(locked_lines, 1)
    m <- regexec("live PID ([0-9]+).*\\(top=([^,]+), started=([^)]+)\\)", ln)
    parts <- regmatches(ln, m)[[1]]
    if (length(parts) >= 4) {
      return(sprintf("Another run is active: TOP %s, PID %s, started %s", parts[3], parts[2], parts[4]))
    }
  }
  "Another run is active (locked)"
}

build_uv_run_args <- function(repo_root, top_code, dry_run = FALSE, max_cost = 1.00, force_rerun = FALSE) {
  args <- c(
    "run", "--with", "numpy", "--with", "requests", "--with", "pandas",
    "python", file.path(repo_root, "scripts", "94_run_top_pipeline.py"),
    "--top", top_code,
    "--max-cost", sprintf("%.2f", max_cost)
  )
  if (isTRUE(dry_run)) args <- c(args, "--dry-run")
  if (isTRUE(force_rerun)) args <- c(args, "--force-rerun")
  args
}

spawn_pipeline_process <- function(repo_root, top_code, dry_run = FALSE, max_cost = 1.00, force_rerun = FALSE) {
  uv_bin <- Sys.which("uv")
  if (!nzchar(uv_bin)) {
    cand <- file.path(Sys.getenv("LOCALAPPDATA"), "hermes", "bin", "uv.exe")
    if (file.exists(cand)) uv_bin <- cand else uv_bin <- "uv"
  }
  slug <- gsub("\\.", "_", top_code)
  out_dir <- file.path(repo_root, "outputs", paste0("run_top_", slug, "_v2"))
  dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
  stdout_log <- file.path(out_dir, "processx_stdout.log")
  stderr_log <- file.path(out_dir, "processx_stderr.log")
  args <- build_uv_run_args(repo_root, top_code, dry_run = dry_run, max_cost = max_cost, force_rerun = force_rerun)
  processx::process$new(
    command = uv_bin,
    args = args,
    wd = repo_root,
    stdout = stdout_log,
    stderr = stderr_log
  )
}

