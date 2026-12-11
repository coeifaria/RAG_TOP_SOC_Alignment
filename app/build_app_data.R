#!/usr/bin/env Rscript
# Pure read-only data build script for the TOP->SOC Suggestion Shiny App.
# Zero API or LLM calls. Reads existing v2 TOP outputs, COE TOP-CIP-SOC crosswalk,
# O*NET SQLite caches, and held-out LMA JSON, and writes app_data/<slug>.rds + app_data/index.rds.

suppressPackageStartupMessages({
  library(DBI)
  library(RSQLite)
  library(dplyr)
  library(readr)
  library(stringr)
  library(jsonlite)
  library(digest)
})

resolve_repo_root <- function() {
  args <- commandArgs(trailingOnly = FALSE)
  file_arg <- grep("^--file=", args, value = TRUE)
  if (length(file_arg) > 0) {
    script_dir <- dirname(normalizePath(sub("^--file=", "", file_arg[1]), winslash = "/"))
    cand <- normalizePath(file.path(script_dir, ".."), winslash = "/", mustWork = FALSE)
    if (file.exists(file.path(cand, "scripts", "aoc_validation_v2.py"))) {
      return(cand)
    }
  }
  wd <- normalizePath(getwd(), winslash = "/", mustWork = FALSE)
  if (file.exists(file.path(wd, "scripts", "aoc_validation_v2.py"))) {
    return(wd)
  }
  if (file.exists(file.path(wd, "..", "scripts", "aoc_validation_v2.py"))) {
    return(normalizePath(file.path(wd, ".."), winslash = "/"))
  }
  stop("Cannot locate repository root (expected scripts/aoc_validation_v2.py)")
}

read_knowledge_regex <- function(py_path) {
  lines <- readLines(py_path, encoding = "UTF-8", warn = FALSE)
  start_idx <- grep("^KNOWLEDGE_VERB_REGEX_STR\\s*=\\s*\\(", lines)
  if (length(start_idx) != 1) {
    stop("Cannot locate KNOWLEDGE_VERB_REGEX_STR in scripts/aoc_validation_v2.py")
  }
  parts <- character(0)
  for (i in seq(start_idx + 1, length(lines))) {
    ln <- trimws(lines[i])
    if (identical(ln, ")")) break
    m <- stringr::str_match(ln, '^r"([^"]*)"$')
    if (is.na(m[1, 2])) {
      stop("Unexpected line inside KNOWLEDGE_VERB_REGEX_STR: ", ln)
    }
    parts <- c(parts, m[1, 2])
  }
  paste0(parts, collapse = "")
}

norm_ws <- function(x) {
  stringr::str_squish(ifelse(is.na(x), "", as.character(x)))
}

sha256_or_na <- function(path) {
  if (!file.exists(path)) return(NA_character_)
  digest::digest(file = path, algo = "sha256")
}

parse_college_from_lma <- function(rec) {
  if (!is.null(rec$college) && nzchar(trimws(as.character(rec$college)))) {
    return(trimws(as.character(rec$college)))
  }
  fn <- basename(as.character(rec$pdf_url %||% ""))
  m <- stringr::str_match(fn, "^\\d{4}\\.\\d{2}_[^_]+_([A-Za-z-]+)_(?:[A-Za-z]+_?\\d{2,4}|\\d{4})")
  if (!is.na(m[1, 2])) {
    return(gsub("-", " ", m[1, 2]))
  }
  ""
}

`%||%` <- function(a, b) if (is.null(a) || length(a) == 0) b else a

ALL_OTHER_FLAG <- "All Other \u2014 LMA data only at 6-digit level"

build_flags_vec <- function(rank_suppressed, max_plo_share, n_pos_hub, n_pos,
                            soc6_all_other, soc6_education, job_zone, stable_pos) {
  vapply(seq_along(rank_suppressed), function(i) {
    f <- character(0)
    if (identical(rank_suppressed[i], "Y")) f <- c(f, "rank_suppressed")
    if (!is.na(max_plo_share[i]) && max_plo_share[i] >= 0.5) f <- c(f, "single-PLO")
    if (!is.na(n_pos[i]) && n_pos[i] > 0 && !is.na(n_pos_hub[i]) && n_pos_hub[i] == n_pos[i]) {
      f <- c(f, "hub-only positives")
    }
    if (identical(soc6_all_other[i], "Y")) f <- c(f, ALL_OTHER_FLAG)
    if (identical(soc6_education[i], "Y")) f <- c(f, "education")
    if (!is.na(job_zone[i]) && job_zone[i] >= 4L) f <- c(f, "bachelor's+ (Job Zone 4\u20135)")
    if (!is.na(n_pos[i]) && n_pos[i] > 0 && !is.na(stable_pos[i]) && stable_pos[i] < (n_pos[i] / 2)) {
      f <- c(f, "unstable")
    }
    paste(f, collapse = "; ")
  }, character(1))
}

build_all <- function(repo_root = resolve_repo_root(),
                      out_dir = file.path(repo_root, "app_data"),
                      target_top = NULL) {
  dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)

  onet_db <- file.path(repo_root, "cache", "onet31.sqlite")
  supp_db <- file.path(repo_root, "cache", "onet31_supplement.sqlite")
  lma_json_path <- normalizePath(file.path(repo_root, "..", "LMA_DB", "output", "coe_code_alignments.json"),
                                 winslash = "/", mustWork = FALSE)
  val_py_path <- file.path(repo_root, "scripts", "aoc_validation_v2.py")

  cw_dir <- file.path(repo_root, "data", "crosswalk")
  cw_top_soc_path <- file.path(cw_dir, "crosswalk_top_soc.csv")
  cw_soc_attr_path <- file.path(cw_dir, "crosswalk_soc_attributes.csv")
  cw_soc2onet_path <- file.path(cw_dir, "soc2018_to_onet.csv")
  cw_unmapped_path <- file.path(cw_dir, "unmapped_socs.csv")
  cw_manifest_path <- file.path(cw_dir, "crosswalk_manifest.json")

  if (!file.exists(onet_db)) stop("Missing ", onet_db)
  if (!file.exists(supp_db)) stop("Missing ", supp_db, " (run scripts/93_build_onet_supplement.py first)")
  if (!file.exists(lma_json_path)) stop("Missing LMA JSON: ", lma_json_path)
  if (!file.exists(cw_top_soc_path)) stop("Missing crosswalk CSV: ", cw_top_soc_path, " (run Rscript app/prepare_crosswalk.R)")
  if (!file.exists(cw_soc_attr_path)) stop("Missing crosswalk attributes CSV: ", cw_soc_attr_path)
  if (!file.exists(cw_soc2onet_path)) stop("Missing soc2018_to_onet CSV: ", cw_soc2onet_path)
  if (!file.exists(cw_manifest_path)) stop("Missing crosswalk manifest: ", cw_manifest_path)

  kv_regex <- read_knowledge_regex(val_py_path)

  con_onet <- DBI::dbConnect(RSQLite::SQLite(), onet_db)
  on.exit(DBI::dbDisconnect(con_onet), add = TRUE)
  occ_df <- DBI::dbGetQuery(con_onet, "SELECT onetsoc_code, title, description FROM occupation_data")

  con_supp <- DBI::dbConnect(RSQLite::SQLite(), supp_db)
  on.exit(DBI::dbDisconnect(con_supp), add = TRUE)
  if (!("job_zones" %in% DBI::dbListTables(con_supp))) {
    stop("job_zones table missing from ", supp_db)
  }
  jz_df <- DBI::dbGetQuery(con_supp, "SELECT onetsoc_code, CAST(job_zone AS INTEGER) AS job_zone FROM job_zones")
  jz_ref_df <- if ("job_zone_reference" %in% DBI::dbListTables(con_supp)) {
    DBI::dbGetQuery(con_supp, "SELECT CAST(job_zone AS INTEGER) AS job_zone, name, education, experience, job_training FROM job_zone_reference")
  } else {
    data.frame(job_zone = integer(0), name = character(0), education = character(0),
               experience = character(0), job_training = character(0), stringsAsFactors = FALSE)
  }

  occ_full <- occ_df %>%
    dplyr::left_join(jz_df, by = "onetsoc_code")
  jz_lookup <- stats::setNames(occ_full$job_zone, occ_full$onetsoc_code)
  title_lookup <- stats::setNames(occ_full$title, occ_full$onetsoc_code)
  desc_lookup <- stats::setNames(occ_full$description, occ_full$onetsoc_code)

  lma_raw <- jsonlite::fromJSON(lma_json_path, simplifyVector = FALSE)

  read_str_csv <- function(p) {
    readr::read_csv(p, col_types = readr::cols(.default = readr::col_character()),
                    show_col_types = FALSE, progress = FALSE)
  }

  cw_top_soc_all <- read_str_csv(cw_top_soc_path)
  cw_soc_attr_all <- read_str_csv(cw_soc_attr_path)
  cw_soc2onet_all <- read_str_csv(cw_soc2onet_path)
  cw_unmapped_all <- if (file.exists(cw_unmapped_path)) read_str_csv(cw_unmapped_path) else data.frame()
  cw_manifest <- jsonlite::fromJSON(cw_manifest_path, simplifyVector = TRUE)

  cw_attr_by_soc <- split(cw_soc_attr_all, cw_soc_attr_all$soc6)
  cw_tops_by_soc <- split(cw_top_soc_all$top, cw_top_soc_all$soc6)
  cw_onet_by_soc <- split(cw_soc2onet_all$onetsoc_code, cw_soc2onet_all$crosswalk_soc)

  v2_dirs <- sort(Sys.glob(file.path(repo_root, "outputs", "run_top_*_v2")))
  v2_dirs <- v2_dirs[file.exists(file.path(v2_dirs, "judged_soc_summary.csv"))]
  if (!is.null(target_top) && nzchar(target_top)) {
    target_slug <- gsub("\\.", "_", trimws(target_top))
    v2_dirs <- v2_dirs[basename(v2_dirs) == paste0("run_top_", target_slug, "_v2")]
    if (length(v2_dirs) == 0) {
      stop("Target TOP folder not found or missing judged_soc_summary.csv: outputs/run_top_", target_slug, "_v2")
    }
  }
  if (length(v2_dirs) == 0) stop("No outputs/run_top_*_v2/ folder with judged_soc_summary.csv found")

  build_ts <- format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
  index_rows <- list()
  if (!is.null(target_top) && nzchar(target_top) && file.exists(file.path(out_dir, "index.rds"))) {
    prev_idx <- readRDS(file.path(out_dir, "index.rds"))
    if (!is.null(prev_idx$tops)) {
      target_slug <- gsub("\\.", "_", trimws(target_top))
      for (entry in prev_idx$tops) {
        if (!identical(entry$slug, target_slug)) {
          index_rows[[length(index_rows) + 1L]] <- entry
        }
      }
    }
  }
  shared_hashes <- list(
    "cache/onet31.sqlite" = sha256_or_na(onet_db),
    "cache/onet31_supplement.sqlite" = sha256_or_na(supp_db),
    "../LMA_DB/output/coe_code_alignments.json" = sha256_or_na(lma_json_path),
    "scripts/aoc_validation_v2.py" = sha256_or_na(val_py_path),
    "data/crosswalk/crosswalk_top_soc.csv" = sha256_or_na(cw_top_soc_path),
    "data/crosswalk/crosswalk_soc_attributes.csv" = sha256_or_na(cw_soc_attr_path),
    "data/crosswalk/soc2018_to_onet.csv" = sha256_or_na(cw_soc2onet_path),
    "data/crosswalk/unmapped_socs.csv" = sha256_or_na(cw_unmapped_path),
    "crosswalk_workbook_sha256" = cw_manifest$workbook_sha256 %||% NA_character_
  )

  for (d in v2_dirs) {
    slug <- sub("^run_top_", "", sub("_v2$", "", basename(d)))
    v1_dir <- file.path(repo_root, "outputs", paste0("run_top_", slug))

    req_files <- c(
      "judged_soc_summary.csv",
      "suggested_socs.csv",
      "suggested_socs_retrieval_only.csv",
      "structured_alignment_judgments.csv",
      "reliability_v2_task_judgments.csv",
      "judged_soc_panel.csv",
      "lma_soc6_audit.csv",
      "run_manifest.json"
    )
    for (rf in req_files) {
      if (!file.exists(file.path(d, rf))) stop("Missing required input: ", file.path(d, rf))
    }

    plo_unique_path <- if (file.exists(file.path(d, "top_unique_plos.csv"))) {
      file.path(d, "top_unique_plos.csv")
    } else {
      file.path(v1_dir, "top_unique_plos.csv")
    }
    plo_prov_path <- if (file.exists(file.path(d, "top_plo_provenance.csv"))) {
      file.path(d, "top_plo_provenance.csv")
    } else {
      file.path(v1_dir, "top_plo_provenance.csv")
    }
    prog_path <- if (file.exists(file.path(d, "top_programs.csv"))) {
      file.path(d, "top_programs.csv")
    } else {
      file.path(v1_dir, "top_programs.csv")
    }

    manifest <- jsonlite::fromJSON(file.path(d, "run_manifest.json"), simplifyVector = TRUE)
    top_code <- as.character(manifest$top_code)
    top_title <- as.character(manifest$top_title)

    thr <- manifest$prototype_thresholds %||% list()
    min_unique_plos <- as.integer(thr$lma_min_unique_plos %||% 20L)
    max_kv_frac <- as.numeric(thr$lma_max_knowledge_frac %||% 0.50)
    lma_min_pos <- as.integer(thr$lma_min_pos %||% 2L)
    lma_min_cov <- as.numeric(thr$lma_min_cov %||% 0.10)
    low_sim_rank_thr <- as.integer(thr$crosswalk_low_sim_rank_threshold %||% 100L)

    summary_df <- read_str_csv(file.path(d, "judged_soc_summary.csv"))
    ret_df <- read_str_csv(file.path(d, "suggested_socs_retrieval_only.csv"))
    judg_df <- read_str_csv(file.path(d, "structured_alignment_judgments.csv"))
    rel_df <- read_str_csv(file.path(d, "reliability_v2_task_judgments.csv"))
    panel_df <- read_str_csv(file.path(d, "judged_soc_panel.csv"))
    lma_audit_df <- read_str_csv(file.path(d, "lma_soc6_audit.csv"))
    plos_df <- read_str_csv(plo_unique_path)
    prov_df <- read_str_csv(plo_prov_path)
    progs_df <- read_str_csv(prog_path)
    cov_path <- file.path(d, "soc_task_coverage_results.csv")
    cov_df <- if (file.exists(cov_path)) read_str_csv(cov_path) else data.frame()
    ranks_path <- file.path(d, "candidate_soc_rankings.csv")
    ranks_df <- if (file.exists(ranks_path)) read_str_csv(ranks_path) else data.frame()
    not_eval_path <- file.path(d, "not_evaluated_socs.csv")
    not_eval_df <- if (file.exists(not_eval_path)) read_str_csv(not_eval_path) else data.frame()
    pstatus_path <- file.path(d, "pipeline_status.json")
    pstatus <- if (file.exists(pstatus_path)) jsonlite::fromJSON(pstatus_path, simplifyVector = TRUE) else list()

    # Pool header
    n_programs <- nrow(progs_df)
    n_colleges <- length(unique(progs_df$college[nzchar(progs_df$college)]))
    n_unique_plos <- nrow(plos_df)
    kv_hits <- grepl(kv_regex, plos_df$text %||% character(0), ignore.case = TRUE, perl = TRUE)
    kv_share <- if (n_unique_plos > 0) mean(kv_hits) else 0
    pool_gate <- if (n_unique_plos < min_unique_plos || kv_share > max_kv_frac) "not_evaluable" else "evaluable"

    pool_header <- list(
      top_code = top_code,
      top_title = top_title,
      slug = slug,
      n_programs = n_programs,
      n_colleges = n_colleges,
      n_unique_plos = n_unique_plos,
      n_knowledge_verb_plos = sum(kv_hits),
      knowledge_verb_share = round(kv_share, 4),
      knowledge_verb_regex = kv_regex,
      min_unique_plos_threshold = min_unique_plos,
      max_knowledge_frac_threshold = max_kv_frac,
      lma_min_pos_threshold = lma_min_pos,
      lma_min_cov_threshold = lma_min_cov,
      low_sim_rank_threshold = low_sim_rank_thr,
      pool_gate = pool_gate
    )

    # PLO provenance lookup
    prov_by_pid <- split(prov_df, prov_df$objective_id)
    plo_text_by_pid <- stats::setNames(plos_df$text, plos_df$objective_id)

    # Draw-2 lookup
    rel_key <- paste(rel_df$onetsoc_code, rel_df$task_id, sep = "|")
    rel_v1v2 <- stats::setNames(rel_df$validated_V1V2, rel_key)

    # Full evidence table across all judged (SOC, task)
    POS_LABELS <- c("direct", "partial")
    n_ev <- nrow(judg_df)
    cited_full_plos <- character(n_ev)
    cited_colleges <- character(n_ev)
    cited_programs <- character(n_ev)
    stable_in_draw2 <- character(n_ev)
    pos_colleges_by_soc <- list()

    for (i in seq_len(n_ev)) {
      soc_i <- judg_df$onetsoc_code[i]
      tid_i <- judg_df$task_id[i]
      val_i <- judg_df$validated_classification[i]
      k_i <- paste(soc_i, tid_i, sep = "|")

      if (k_i %in% names(rel_v1v2)) {
        d2_val <- rel_v1v2[[k_i]]
        is_pos_1 <- val_i %in% POS_LABELS
        is_pos_2 <- d2_val %in% POS_LABELS
        stable_in_draw2[i] <- if (is_pos_1 && is_pos_2) "Y" else if (is_pos_1 || is_pos_2) "N" else "Y"
      } else {
        stable_in_draw2[i] <- "not_redrawn"
      }

      raw_pids <- judg_df$supporting_plo_ids[i]
      pids <- if (!is.na(raw_pids) && nzchar(trimws(raw_pids))) {
        trimws(unlist(strsplit(raw_pids, "\\|")))
      } else {
        character(0)
      }
      pids <- pids[nzchar(pids)]

      if (length(pids) > 0) {
        texts_i <- vapply(pids, function(pid) {
          txt <- if (pid %in% names(plo_text_by_pid)) plo_text_by_pid[[pid]] else ""
          paste0("[", pid, "] ", txt)
        }, character(1))
        cited_full_plos[i] <- paste(texts_i, collapse = " || ")

        sub_provs <- dplyr::bind_rows(lapply(pids, function(pid) prov_by_pid[[pid]]))
        if (nrow(sub_provs) > 0) {
          cols_i <- sort(unique(sub_provs$college[nzchar(sub_provs$college)]))
          prgs_i <- sort(unique(paste0(sub_provs$college, ": ", sub_provs$program_title)))
          cited_colleges[i] <- paste(cols_i, collapse = "; ")
          cited_programs[i] <- paste(prgs_i, collapse = " | ")
          if (val_i %in% POS_LABELS) {
            pos_colleges_by_soc[[soc_i]] <- unique(c(pos_colleges_by_soc[[soc_i]], cols_i))
          }
        }
      }
    }

    evidence_df <- data.frame(
      top_code = rep(top_code, n_ev),
      onetsoc_code = judg_df$onetsoc_code,
      soc6 = judg_df$soc6,
      occupation_title = judg_df$occupation_title,
      task_id = judg_df$task_id,
      task_text = judg_df$task_text,
      task_importance = as.numeric(judg_df$task_importance),
      validated_classification = judg_df$validated_classification,
      credit_V1V2 = as.numeric(judg_df$credit),
      credit_v1_saved = as.numeric(judg_df$credit_v1_saved),
      stable_in_draw2 = stable_in_draw2,
      hub_task = judg_df$hub_task,
      evidence_quote = ifelse(is.na(judg_df$evidence_quote), "", judg_df$evidence_quote),
      supporting_plo_ids = ifelse(is.na(judg_df$supporting_plo_ids), "", judg_df$supporting_plo_ids),
      cited_plo_texts = cited_full_plos,
      cited_colleges = cited_colleges,
      cited_programs = cited_programs,
      explanation = ifelse(is.na(judg_df$explanation), "", judg_df$explanation),
      stringsAsFactors = FALSE
    )

    # Enrich coverage table
    if (nrow(cov_df) > 0) {
      cov_df$weighted_task_coverage_V1V2 <- as.numeric(cov_df$weighted_task_coverage_V1V2)
      cov_df$n_positive <- as.integer(cov_df$n_positive)
      cov_df$n_direct <- as.integer(cov_df$n_direct)
      cov_df$n_distinct_programs_supporting <- as.integer(cov_df$n_distinct_programs_supporting)
      cov_df$n_distinct_colleges_supporting <- as.integer(cov_df$n_distinct_colleges_supporting)
      cov_df$max_single_plo_credit_share <- as.numeric(cov_df$max_single_plo_credit_share)
      cov_df$n_positive_hub_only <- as.integer(cov_df$n_positive_hub_only)
      cov_df$rank_task_best_im <- as.integer(cov_df$rank_task_best_im)
      cov_df$rank_rrf <- as.integer(cov_df$rank_rrf)
      cov_df$rank_mean_plo_max <- as.integer(cov_df$rank_mean_plo_max)
      cov_df$job_zone <- unname(jz_lookup[cov_df$onetsoc_code])
      cov_df$soc6_all_other <- ifelse(substr(cov_df$soc6, 7, 7) == "9", "Y", "N")
      cov_df$soc6_education <- ifelse(startsWith(cov_df$soc6, "25-"), "Y", "N")
      sp_map <- vapply(cov_df$onetsoc_code, function(s) {
        sub_ev <- evidence_df[evidence_df$onetsoc_code == s &
                                evidence_df$validated_classification %in% POS_LABELS &
                                evidence_df$stable_in_draw2 == "Y", , drop = FALSE]
        nrow(sub_ev)
      }, integer(1))
      cov_df$stable_positives <- unname(sp_map)
      cov_df$flags <- build_flags_vec(
        cov_df$rank_suppressed,
        cov_df$max_single_plo_credit_share,
        cov_df$n_positive_hub_only,
        cov_df$n_positive,
        cov_df$soc6_all_other,
        cov_df$soc6_education,
        cov_df$job_zone,
        cov_df$stable_positives
      )
    }

    if (nrow(ranks_df) > 0) {
      ranks_df$rank_task_best_im <- as.integer(ranks_df$rank_task_best_im)
      ranks_df$rank_task_best_im_nohub <- as.integer(ranks_df$rank_task_best_im_nohub)
      ranks_df$rank_rrf <- as.integer(ranks_df$rank_rrf)
      ranks_df$rank_mean_plo_max <- as.integer(ranks_df$rank_mean_plo_max)
      ranks_df$task_best_im <- as.numeric(ranks_df$task_best_im)
      ranks_df$rrf_score <- as.numeric(ranks_df$rrf_score)
      ranks_df$job_zone <- unname(jz_lookup[ranks_df$onetsoc_code])
    }

    # ---------------- Build Crosswalk table for this TOP ----------------
    cw_top_df <- cw_top_soc_all[cw_top_soc_all$top == top_code, , drop = FALSE]
    cw_soc6_set <- unique(cw_top_df$soc6)

    no_onet_set <- if (nrow(not_eval_df) > 0) {
      unique(not_eval_df$soc6[not_eval_df$coverage == "no_onet_tasks"])
    } else character(0)
    failed_codes <- if (nrow(not_eval_df) > 0) {
      unique(not_eval_df$onetsoc_code[not_eval_df$coverage == "failed"])
    } else character(0)

    state_rank_map <- c(
      "documented" = 1L,
      "weakly_documented" = 2L,
      "not_documented" = 3L,
      "not_evaluable" = 4L,
      "no_onet_tasks" = 5L,
      "failed" = 6L,
      "no_soc_in_crosswalk" = 7L
    )
    placeholder_socs <- c("55-9999", "99-9999")

    cw_rows <- lapply(seq_len(nrow(cw_top_df)), function(i) {
      r_cw <- cw_top_df[i, , drop = FALSE]
      s6 <- r_cw$soc6
      is_placeholder <- s6 %in% placeholder_socs
      mapped_o8 <- if (is_placeholder) character(0) else unique(cw_onet_by_soc[[s6]] %||% character(0))
      sub_cov <- if (!is_placeholder && nrow(cov_df) > 0 && length(mapped_o8) > 0) cov_df[cov_df$onetsoc_code %in% mapped_o8, , drop = FALSE] else data.frame()
      sub_rk <- if (!is_placeholder && nrow(ranks_df) > 0 && length(mapped_o8) > 0) ranks_df[ranks_df$onetsoc_code %in% mapped_o8, , drop = FALSE] else data.frame()

      best_rk <- if (nrow(sub_rk) > 0) {
        sub_rk[order(sub_rk$rank_task_best_im, sub_rk$onetsoc_code), , drop = FALSE][1, ]
      } else NULL
      best_rk_num <- if (!is.null(best_rk)) as.integer(best_rk$rank_task_best_im) else NA_integer_
      best_rk_code <- if (!is.null(best_rk)) best_rk$onetsoc_code else ""

      if (is_placeholder) {
        best_cov <- NA_real_
        best_cov_code <- ""
        pos_val <- NA_integer_
        dir_val <- NA_integer_
        sp_val <- NA_integer_
        jz_val <- NA_integer_
        best_rk_num <- NA_integer_
        best_rk_code <- ""
        st <- "no_soc_in_crosswalk"
      } else if (nrow(sub_cov) > 0) {
        best_c <- sub_cov[order(-sub_cov$weighted_task_coverage_V1V2, -sub_cov$n_positive, sub_cov$onetsoc_code), , drop = FALSE][1, ]
        best_cov <- as.numeric(best_c$weighted_task_coverage_V1V2)
        best_cov_code <- best_c$onetsoc_code
        pos_val <- as.integer(best_c$n_positive)
        dir_val <- as.integer(best_c$n_direct)
        sp_val <- as.integer(best_c$stable_positives)
        jz_val <- as.integer(best_c$job_zone)

        if (pos_val >= lma_min_pos && best_cov >= lma_min_cov) {
          st <- "documented"
        } else if (pos_val >= 1L) {
          st <- "weakly_documented"
        } else {
          st <- if (identical(pool_gate, "not_evaluable")) "not_evaluable" else "not_documented"
        }
      } else {
        best_cov <- NA_real_
        best_cov_code <- if (nzchar(best_rk_code)) best_rk_code else ""
        pos_val <- NA_integer_
        dir_val <- NA_integer_
        sp_val <- NA_integer_
        jz_val <- if (nzchar(best_rk_code) && best_rk_code %in% names(jz_lookup)) as.integer(jz_lookup[[best_rk_code]]) else NA_integer_

        if (s6 %in% no_onet_set || nrow(sub_rk) == 0) {
          st <- "no_onet_tasks"
        } else if (all(sub_rk$onetsoc_code %in% failed_codes)) {
          st <- "failed"
          best_cov_code <- sub_rk$onetsoc_code[1]
        } else {
          st <- "failed"
        }
      }

      is_all_other <- identical(substr(s6, 7, 7), "9") && !is_placeholder
      is_edu <- startsWith(s6, "25-")
      cw_flags <- character(0)
      if (!is.na(pos_val) && pos_val == 0L && !is.na(best_rk_num) && best_rk_num > low_sim_rank_thr) {
        cw_flags <- c(cw_flags, "low PLO similarity")
      }
      if (is_all_other) {
        cw_flags <- c(cw_flags, ALL_OTHER_FLAG)
      }
      if (is_edu) {
        cw_flags <- c(cw_flags, "education")
      }
      if (!is.na(jz_val) && jz_val >= 4L) {
        cw_flags <- c(cw_flags, "bachelor's+ (Job Zone 4\u20135)")
      }

      data.frame(
        soc6 = s6,
        soc_title = r_cw$soc_title,
        best_onetsoc_code = best_cov_code,
        job_zone = jz_val,
        cips = r_cw$cips,
        coe_skill_level = r_cw$coe_skill_level,
        entry_ed_bls = r_cw$entry_ed_bls,
        added_by_coe = r_cw$added_by_coe,
        coverage = best_cov,
        positives = pos_val,
        direct = dir_val,
        stable_positives = sp_val,
        best_retrieval_rank = best_rk_num,
        best_retrieval_code = best_rk_code,
        state = st,
        state_order = state_rank_map[[st]] %||% 99L,
        all_other = ifelse(is_all_other, "Y", "N"),
        education = ifelse(is_edu, "Y", "N"),
        flags = paste(cw_flags, collapse = "; "),
        stringsAsFactors = FALSE
      )
    })

    crosswalk_df <- if (length(cw_rows) > 0) {
      dplyr::bind_rows(cw_rows) %>%
        dplyr::arrange(.data$state_order, dplyr::desc(ifelse(is.na(.data$coverage), -1, .data$coverage)), .data$soc6)
    } else {
      data.frame(
        soc6 = character(0), soc_title = character(0), best_onetsoc_code = character(0),
        job_zone = integer(0), cips = character(0), coe_skill_level = character(0),
        entry_ed_bls = character(0), added_by_coe = character(0), coverage = numeric(0),
        positives = integer(0), direct = integer(0), stable_positives = integer(0),
        best_retrieval_rank = integer(0), best_retrieval_code = character(0),
        state = character(0), state_order = integer(0),
        all_other = character(0), education = character(0), flags = character(0),
        stringsAsFactors = FALSE
      )
    }

    # ---------------- Build Suggestions ("Not on the crosswalk") ----------------
    # Source from judged_soc_summary.csv with n_positive >= 1 whose soc6 is NOT in this TOP's crosswalk
    if (nrow(summary_df) > 0) {
      summary_df$weighted_coverage_V1V2 <- as.numeric(summary_df$weighted_coverage_V1V2)
      summary_df$n_positive <- as.integer(summary_df$n_positive)
      summary_df$n_direct <- as.integer(summary_df$n_direct)
      summary_df$n_distinct_programs_supporting <- as.integer(summary_df$n_distinct_programs_supporting)
      summary_df$max_single_plo_credit_share <- as.numeric(summary_df$max_single_plo_credit_share)
      summary_df$n_positive_hub_only <- as.integer(summary_df$n_positive_hub_only)
      summary_df$sk_share <- as.numeric(summary_df$sk_share)
      summary_df$rank_task_best_im <- as.integer(summary_df$rank_task_best_im)
      summary_df$rank_rrf <- as.integer(summary_df$rank_rrf)
      summary_df$rank_mean_plo_max <- as.integer(summary_df$rank_mean_plo_max)
      summary_df$stable_positives <- suppressWarnings(as.integer(summary_df$stable_positives))

      sug_df <- summary_df[summary_df$n_positive >= 1L & !(summary_df$soc6 %in% cw_soc6_set), , drop = FALSE]
    } else {
      sug_df <- summary_df
    }

    if (nrow(sug_df) > 0) {
      sug_df$job_zone <- unname(jz_lookup[sug_df$onetsoc_code])
      if (any(is.na(sug_df$job_zone))) {
        miss <- sug_df$onetsoc_code[is.na(sug_df$job_zone)]
        stop("Missing job_zone in cache/onet31_supplement.sqlite for: ", paste(miss, collapse = ", "))
      }
      sug_df$n_distinct_colleges_supporting <- vapply(sug_df$onetsoc_code, function(s) {
        length(pos_colleges_by_soc[[s]] %||% character(0))
      }, integer(1))
      sug_df$soc6_all_other <- ifelse(substr(sug_df$soc6, 7, 7) == "9", "Y", "N")
      sug_df$all_other <- sug_df$soc6_all_other
      sug_df$education <- ifelse(startsWith(sug_df$soc6, "25-"), "Y", "N")
      sug_df$onet_detail_only <- ifelse(!grepl("\\.00$", sug_df$onetsoc_code), "Y", "N")

      # Enrich from crosswalk_soc_attributes.csv + crosswalk_elsewhere
      n_s <- nrow(sug_df)
      entry_ed <- rep(NA_character_, n_s)
      skill_lvl <- rep(NA_character_, n_s)
      attr_src <- rep(NA_character_, n_s)
      cw_else <- rep("", n_s)

      for (i in seq_len(n_s)) {
        s6 <- sug_df$soc6[i]
        attr_row <- cw_attr_by_soc[[s6]]
        if (!is.null(attr_row) && nrow(attr_row) > 0) {
          entry_ed[i] <- attr_row$entry_ed_bls[1]
          skill_lvl[i] <- attr_row$coe_skill_level[1]
          attr_src[i] <- "crosswalk (other TOP)"
        }
        other_tops <- sort(unique(setdiff(cw_tops_by_soc[[s6]] %||% character(0), top_code)))
        if (length(other_tops) > 0) {
          shown <- utils::head(other_tops, 5)
          cw_else[i] <- if (length(other_tops) > 5) {
            sprintf("%s (+%d more; total %d)", paste(shown, collapse = ", "), length(other_tops) - 5L, length(other_tops))
          } else {
            sprintf("%s (total %d)", paste(shown, collapse = ", "), length(other_tops))
          }
        }
      }

      sug_df$entry_ed_bls <- entry_ed
      sug_df$coe_skill_level <- skill_lvl
      sug_df$attribute_source <- attr_src
      sug_df$crosswalk_elsewhere <- cw_else
      sug_df$flags <- build_flags_vec(
        sug_df$rank_suppressed,
        sug_df$max_single_plo_credit_share,
        sug_df$n_positive_hub_only,
        sug_df$n_positive,
        sug_df$all_other,
        sug_df$education,
        sug_df$job_zone,
        sug_df$stable_positives
      )
      sug_df <- sug_df %>% dplyr::arrange(dplyr::desc(.data$weighted_coverage_V1V2), dplyr::desc(.data$n_positive))
    } else if (ncol(sug_df) > 0) {
      sug_df$all_other <- character(0)
      sug_df$education <- character(0)
    }

    # Enrich retrieval-only table with Job Zone + all_other / education tags
    if (nrow(ret_df) > 0) {
      ret_df$rank_task_best_im <- as.integer(ret_df$rank_task_best_im)
      ret_df$rank_rrf <- as.integer(ret_df$rank_rrf)
      ret_df$rank_mean_plo_max <- as.integer(ret_df$rank_mean_plo_max)
      ret_df$task_best_im <- as.numeric(ret_df$task_best_im)
      ret_df$task_best_im_nohub <- as.numeric(ret_df$task_best_im_nohub)
      ret_df$rrf_score <- as.numeric(ret_df$rrf_score)
      ret_df$job_zone <- unname(jz_lookup[ret_df$onetsoc_code])
      ret_df$soc6_all_other <- ifelse(substr(ret_df$soc6, 7, 7) == "9", "Y", "N")
      ret_df$all_other <- ret_df$soc6_all_other
      ret_df$education <- ifelse(startsWith(ret_df$soc6, "25-"), "Y", "N")
      ret_df$onet_detail_only <- ifelse(!grepl("\\.00$", ret_df$onetsoc_code), "Y", "N")
      ret_df$flags <- vapply(seq_len(nrow(ret_df)), function(i) {
        f <- character(0)
        if (identical(ret_df$all_other[i], "Y")) f <- c(f, ALL_OTHER_FLAG)
        if (identical(ret_df$education[i], "Y")) f <- c(f, "education")
        if (!is.na(ret_df$job_zone[i]) && ret_df$job_zone[i] >= 4L) f <- c(f, "bachelor's+ (Job Zone 4\u20135)")
        paste(f, collapse = "; ")
      }, character(1))
    }

    # Other-regions LMA table using exact 86 is_primary_or_listed logic
    lma_rows <- list()
    soc_freq_counts <- list()
    for (reg_name in names(lma_raw$regions)) {
      recs <- lma_raw$regions[[reg_name]]
      for (rec in recs) {
        fn <- basename(as.character(rec$pdf_url %||% ""))
        m_fn <- stringr::str_match(fn, "^(\\d{4}\\.\\d{2})")
        tp <- rec$top_primary
        tcodes <- unlist(rec$top_codes %||% list())
        prim <- if (!is.null(tp) && nzchar(as.character(tp))) {
          as.character(tp)
        } else if (!is.na(m_fn[1, 2])) {
          m_fn[1, 2]
        } else if (length(tcodes) > 0) {
          as.character(tcodes[1])
        } else {
          ""
        }
        is_match <- identical(prim, top_code) || (top_code %in% as.character(tcodes))
        if (!is_match) next

        method <- if (!is.null(tp) && identical(as.character(tp), top_code)) {
          "top_primary"
        } else if (!is.na(m_fn[1, 2]) && identical(m_fn[1, 2], top_code)) {
          "filename_fallback"
        } else {
          "filename_fallback (top_codes)"
        }

        socs_r <- unique(as.character(unlist(rec$soc_codes %||% list())))
        for (sc in socs_r) {
          soc_freq_counts[[sc]] <- (soc_freq_counts[[sc]] %||% 0L) + 1L
        }

        lma_rows[[length(lma_rows) + 1L]] <- data.frame(
          region = reg_name,
          college = parse_college_from_lma(rec),
          program_title = as.character(rec$title %||% ""),
          post_date = as.character(rec$post_date %||% ""),
          soc_list = paste(socs_r, collapse = ", "),
          match_method = method,
          stringsAsFactors = FALSE
        )
      }
    }
    other_regions_df <- if (length(lma_rows) > 0) {
      dplyr::bind_rows(lma_rows) %>% dplyr::arrange(dplyr::desc(.data$post_date), .data$region, .data$program_title)
    } else {
      data.frame(region = character(0), college = character(0), program_title = character(0),
                 post_date = character(0), soc_list = character(0), match_method = character(0),
                 stringsAsFactors = FALSE)
    }
    other_regions_soc_freq <- if (length(soc_freq_counts) > 0) {
      data.frame(
        soc6 = names(soc_freq_counts),
        n_reports = as.integer(unlist(soc_freq_counts)),
        stringsAsFactors = FALSE
      ) %>% dplyr::arrange(dplyr::desc(.data$n_reports), .data$soc6)
    } else {
      data.frame(soc6 = character(0), n_reports = integer(0), stringsAsFactors = FALSE)
    }

    top_hashes <- list(
      judged_soc_summary = sha256_or_na(file.path(d, "judged_soc_summary.csv")),
      suggested_socs = sha256_or_na(file.path(d, "suggested_socs.csv")),
      suggested_socs_retrieval_only = sha256_or_na(file.path(d, "suggested_socs_retrieval_only.csv")),
      structured_alignment_judgments = sha256_or_na(file.path(d, "structured_alignment_judgments.csv")),
      reliability_v2_task_judgments = sha256_or_na(file.path(d, "reliability_v2_task_judgments.csv")),
      judged_soc_panel = sha256_or_na(file.path(d, "judged_soc_panel.csv")),
      lma_soc6_audit = sha256_or_na(file.path(d, "lma_soc6_audit.csv")),
      run_manifest = sha256_or_na(file.path(d, "run_manifest.json")),
      top_unique_plos = sha256_or_na(plo_unique_path),
      top_plo_provenance = sha256_or_na(plo_prov_path)
    )

    top_obj <- list(
      slug = slug,
      top_code = top_code,
      top_title = top_title,
      built_at_utc = build_ts,
      pool_header = pool_header,
      crosswalk = crosswalk_df,
      crosswalk_meta = list(
        workbook_file = cw_manifest$workbook_file,
        revision_date = cw_manifest$revision_date,
        workbook_sha256 = cw_manifest$workbook_sha256,
        n_crosswalk_soc6 = nrow(crosswalk_df),
        unmapped_socs = cw_unmapped_all
      ),
      suggestions = sug_df,
      retrieval_only = ret_df,
      evidence = evidence_df,
      coverage = cov_df,
      candidate_rankings = ranks_df,
      panel = panel_df,
      not_evaluated = not_eval_df,
      pipeline_status = pstatus,
      lma_audit = lma_audit_df,
      other_regions = other_regions_df,
      other_regions_soc_freq = other_regions_soc_freq,
      occupation_descriptions = desc_lookup,
      occupation_titles = title_lookup,
      job_zones = jz_lookup,
      job_zone_reference = jz_ref_df,
      manifest = manifest,
      source_sha256s = c(top_hashes, shared_hashes),
      meta = list(
        validator_version = "V1V2",
        prompt_version = as.character(manifest$prompt_version %||% "pca_aoc_v1.0_top_pool_val2"),
        draw_count = 2L,
        job_zone_source = "O*NET 31.0 21_job_zones.sql (cache/onet31_supplement.sqlite)",
        lma_comparison_file = "lma_soc6_audit.csv",
        crosswalk_file = cw_manifest$workbook_file,
        crosswalk_revision_date = cw_manifest$revision_date,
        crosswalk_sha256 = cw_manifest$workbook_sha256
      )
    )

    saveRDS(top_obj, file.path(out_dir, paste0(slug, ".rds")))

    index_rows[[length(index_rows) + 1L]] <- list(
      slug = slug,
      top_code = top_code,
      top_title = top_title,
      label = paste0(top_code, " \u2014 ", top_title),
      n_crosswalk = nrow(crosswalk_df),
      n_suggestions = nrow(sug_df),
      n_retrieval_only = nrow(ret_df),
      n_evidence_rows = nrow(evidence_df),
      pool_gate = pool_gate,
      built_at_utc = build_ts,
      source_sha256s = c(top_hashes, shared_hashes)
    )

    cat(sprintf(
      "Built %s (%s): crosswalk=%d | suggestions=%d | retrieval_only=%d | evidence=%d | pool_gate=%s\n",
      slug, top_code, nrow(crosswalk_df), nrow(sug_df), nrow(ret_df), nrow(evidence_df), pool_gate
    ))
  }

  if (length(index_rows) > 0) {
    ord <- order(vapply(index_rows, function(x) x$slug, character(1)))
    index_rows <- index_rows[ord]
  }

  index_obj <- list(
    built_at_utc = build_ts,
    tops = index_rows,
    crosswalk_meta = list(
      workbook_file = cw_manifest$workbook_file,
      revision_date = cw_manifest$revision_date,
      workbook_sha256 = cw_manifest$workbook_sha256
    ),
    shared_sha256s = shared_hashes
  )
  saveRDS(index_obj, file.path(out_dir, "index.rds"))
  cat("Wrote", file.path(out_dir, "index.rds"), "\n")
  invisible(index_obj)
}

if (sys.nframe() == 0L) {
  cli_args <- commandArgs(trailingOnly = TRUE)
  target_top <- NULL
  if (length(cli_args) >= 2 && identical(cli_args[1], "--top")) {
    target_top <- cli_args[2]
  } else if (length(cli_args) == 1 && startsWith(cli_args[1], "--top=")) {
    target_top <- sub("^--top=", "", cli_args[1])
  }
  build_all(target_top = target_top)
}
