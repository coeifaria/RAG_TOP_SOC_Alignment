#!/usr/bin/env Rscript
# Prepare normalized COE TOP-CIP-SOC Crosswalk reference files under data/crosswalk/ (zero API).

suppressPackageStartupMessages({
  library(readxl)
  library(readr)
  library(dplyr)
  library(stringr)
  library(jsonlite)
  library(digest)
})

resolve_repo_root <- function() {
  if (file.exists("COCI-Program-Export-2026-10-21.csv")) {
    return(normalizePath(".", winslash = "/", mustWork = FALSE))
  }
  if (file.exists("../COCI-Program-Export-2026-10-21.csv")) {
    return(normalizePath("..", winslash = "/", mustWork = FALSE))
  }
  stop("Cannot resolve repository root")
}

pick_mode <- function(vals) {
  vals <- trimws(ifelse(is.na(vals), "", as.character(vals)))
  vals_nz <- vals[nzchar(vals)]
  if (length(vals_nz) == 0L) return("")
  tb <- table(vals_nz)
  max_n <- max(as.integer(tb))
  cands <- sort(names(tb)[as.integer(tb) == max_n])
  cands[1]
}

pipe_join_unique <- function(vals) {
  vals <- trimws(ifelse(is.na(vals), "", as.character(vals)))
  vals <- unique(vals[nzchar(vals)])
  paste(vals, collapse = " | ")
}

prepare_crosswalk <- function(repo_root = resolve_repo_root()) {
  cw_dir <- file.path(repo_root, "data", "crosswalk")
  wb_path <- file.path(cw_dir, "TOP-CIP-SOC Crosswalk_2025-02.xlsx")
  if (!file.exists(wb_path)) {
    stop("Missing crosswalk workbook at: ", wb_path)
  }

  # Read revision date from Overview sheet
  ov <- suppressMessages(readxl::read_excel(wb_path, sheet = "Overview", col_names = FALSE, col_types = "text"))
  ov_vals <- trimws(unlist(ov, use.names = FALSE))
  ov_vals <- ov_vals[!is.na(ov_vals) & nzchar(ov_vals)]
  rev_hits <- grep("^Revision Date:", ov_vals, value = TRUE)
  if (length(rev_hits) == 0L) {
    stop("Could not find 'Revision Date:' cell in Overview sheet")
  }
  revision_date <- trimws(sub("^Revision Date:\\s*", "", rev_hits[1]))

  # Read TOP-CIP-SOC sheet with all columns as text
  raw_df <- readxl::read_excel(wb_path, sheet = "TOP-CIP-SOC", col_types = "text")
  expected_cols <- c(
    "Current TOP Code", "Current TOP Title", "2020 CIP Code", "2020 CIP Title",
    "2018 SOC Code", "2018 SOC Title", "Typical Entry-Level Education (BLS)",
    "Work Experience Required", "On the Job Training", "CTE", "Sector",
    "COE Skill Level", "Notes"
  )
  missing_cols <- setdiff(expected_cols, names(raw_df))
  if (length(missing_cols) > 0L) {
    stop("Missing expected columns in TOP-CIP-SOC sheet: ", paste(missing_cols, collapse = ", "))
  }

  # Clean whitespace on all text columns
  for (cn in expected_cols) {
    raw_df[[cn]] <- trimws(ifelse(is.na(raw_df[[cn]]), "", as.character(raw_df[[cn]])))
  }

  # Validate code formats strictly
  bad_top <- which(!grepl("^\\d{4}\\.\\d{2}$", raw_df$`Current TOP Code`))
  if (length(bad_top) > 0L) {
    stop("Invalid TOP Code(s) at row(s): ", paste(head(bad_top, 10), collapse = ", "))
  }
  bad_cip <- which(!grepl("^\\d{2}\\.\\d{4}$", raw_df$`2020 CIP Code`))
  if (length(bad_cip) > 0L) {
    stop("Invalid CIP Code(s) at row(s): ", paste(head(bad_cip, 10), collapse = ", "))
  }
  bad_soc <- which(!grepl("^\\d{2}-\\d{4}$", raw_df$`2018 SOC Code`))
  if (length(bad_soc) > 0L) {
    stop("Invalid SOC Code(s) at row(s): ", paste(head(bad_soc, 10), collapse = ", "))
  }

  # Add composite cip label
  raw_df$cip_label <- paste0(raw_df$`2020 CIP Code`, " - ", raw_df$`2020 CIP Title`)

  # Build crosswalk_top_soc.csv (one row per TOP, SOC)
  top_soc_df <- raw_df |>
    dplyr::group_by(top = `Current TOP Code`, soc6 = `2018 SOC Code`) |>
    dplyr::summarise(
      top_title = pick_mode(`Current TOP Title`),
      soc_title = pick_mode(`2018 SOC Title`),
      cips = pipe_join_unique(cip_label),
      entry_ed_bls = pick_mode(`Typical Entry-Level Education (BLS)`),
      work_experience = pick_mode(`Work Experience Required`),
      ojt = pick_mode(`On the Job Training`),
      cte = pipe_join_unique(CTE),
      sector = pipe_join_unique(Sector),
      coe_skill_level = pick_mode(`COE Skill Level`),
      added_by_coe = ifelse(any(Notes == "Added by COE"), "Y", "N"),
      .groups = "drop"
    ) |>
    dplyr::select(
      top, top_title, soc6, soc_title, cips,
      entry_ed_bls, work_experience, ojt, cte, sector, coe_skill_level, added_by_coe
    ) |>
    dplyr::arrange(top, soc6)

  # Build crosswalk_soc_attributes.csv (one row per SOC appearing anywhere) & conflicts
  attr_map <- list(
    entry_ed_bls = "Typical Entry-Level Education (BLS)",
    work_experience = "Work Experience Required",
    ojt = "On the Job Training",
    coe_skill_level = "COE Skill Level"
  )

  soc_groups <- split(raw_df, raw_df$`2018 SOC Code`)
  conflicts_list <- list()
  attr_rows <- lapply(sort(names(soc_groups)), function(s) {
    sub_df <- soc_groups[[s]]
    row_out <- list(soc6 = s, soc_title = pick_mode(sub_df$`2018 SOC Title`))
    for (out_col in names(attr_map)) {
      src_col <- attr_map[[out_col]]
      vals <- sub_df[[src_col]]
      vals_nz <- vals[nzchar(vals)]
      uniq_vals <- sort(unique(vals_nz))
      chosen <- pick_mode(vals)
      row_out[[out_col]] <- chosen
      if (length(uniq_vals) > 1L) {
        tb <- sort(table(vals_nz), decreasing = TRUE)
        conflicts_list[[length(conflicts_list) + 1L]] <<- list(
          soc6 = s,
          field = out_col,
          chosen = chosen,
          observed_counts = as.list(tb)
        )
      }
    }
    as.data.frame(row_out, stringsAsFactors = FALSE)
  })
  soc_attr_df <- dplyr::bind_rows(attr_rows) |>
    dplyr::select(soc6, soc_title, entry_ed_bls, work_experience, ojt, coe_skill_level)

  out_top_soc <- file.path(cw_dir, "crosswalk_top_soc.csv")
  out_soc_attr <- file.path(cw_dir, "crosswalk_soc_attributes.csv")
  out_manifest <- file.path(cw_dir, "crosswalk_manifest.json")

  readr::write_csv(top_soc_df, out_top_soc, na = "")
  readr::write_csv(soc_attr_df, out_soc_attr, na = "")

  n_distinct_tops <- length(unique(raw_df$`Current TOP Code`))
  n_distinct_top_cip <- nrow(unique(raw_df[, c("Current TOP Code", "2020 CIP Code")]))
  n_distinct_top_soc <- nrow(top_soc_df)
  n_distinct_socs <- nrow(soc_attr_df)
  n_added_by_coe_rows <- sum(raw_df$Notes == "Added by COE")

  wb_sha256 <- digest::digest(file = wb_path, algo = "sha256", serialize = FALSE)

  manifest <- list(
    workbook_file = basename(wb_path),
    workbook_rel_path = "data/crosswalk/TOP-CIP-SOC Crosswalk_2025-02.xlsx",
    workbook_sha256 = wb_sha256,
    revision_date = revision_date,
    generated_utc = format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC"),
    counts = list(
      source_rows = nrow(raw_df),
      distinct_tops = n_distinct_tops,
      distinct_top_cip_pairs = n_distinct_top_cip,
      distinct_top_soc_pairs = n_distinct_top_soc,
      distinct_socs = n_distinct_socs,
      rows_added_by_coe = n_added_by_coe_rows,
      top_soc_added_by_coe_Y = sum(top_soc_df$added_by_coe == "Y")
    ),
    conflicts_count = length(conflicts_list),
    conflicts = conflicts_list
  )

  jsonlite::write_json(manifest, out_manifest, auto_unbox = TRUE, pretty = TRUE)

  cat(sprintf(
    "Prepared crosswalk (%s): source_rows=%d, distinct_tops=%d, top_cip=%d, top_soc=%d, distinct_socs=%d, added_by_coe=%d, conflicts=%d\n",
    revision_date, nrow(raw_df), n_distinct_tops, n_distinct_top_cip,
    n_distinct_top_soc, n_distinct_socs, n_added_by_coe_rows, length(conflicts_list)
  ))
  invisible(manifest)
}

if (sys.nframe() == 0L) {
  prepare_crosswalk()
}
