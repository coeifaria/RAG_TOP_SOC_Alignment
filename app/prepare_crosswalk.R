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

normalize_ed_cmp <- function(vals) {
  v <- tolower(trimws(ifelse(is.na(vals), "", as.character(vals))))
  gsub("[-\\s]+", "", v, perl = TRUE)
}

pipe_join_unique <- function(vals) {
  vals <- trimws(ifelse(is.na(vals), "", as.character(vals)))
  vals <- unique(vals[nzchar(vals)])
  paste(vals, collapse = " | ")
}

# Placeholder SOC codes in TOP-CIP-SOC crosswalk (never mapped, never judged; state no_soc_in_crosswalk)
PLACEHOLDER_SOCS <- c("55-9999", "99-9999")

# Lightcast aggregate -> 2018 SOC component mappings specified by COE analyst (not BLS)
LIGHTCAST_AGGREGATE_MAP <- list(
  "13-1028" = list(
    soc2018_codes = c("13-1021", "13-1022", "13-1023"),
    source = "Lightcast aggregate code; components specified by COE analyst"
  ),
  "13-2028" = list(
    soc2018_codes = c("13-2022", "13-2023"),
    source = "Lightcast aggregate code; components specified by COE analyst"
  ),
  "29-2018" = list(
    soc2018_codes = c("29-2011", "29-2012"),
    source = "Lightcast aggregate code; components specified by COE analyst"
  ),
  "31-1128" = list(
    soc2018_codes = c("31-1121", "31-1122"),
    source = "Lightcast aggregate code; components specified by COE analyst"
  ),
  "39-7018" = list(
    soc2018_codes = c("39-7011", "39-7012"),
    source = "Lightcast aggregate code; components specified by COE analyst"
  )
)

# Official BLS OEWS / Employment Projections aggregate-to-2018-SOC mappings
# Verified from:
#   - BLS OEWS 2019 Hybrid Structure: https://www.bls.gov/oes/oes_2019_hybrid_structure.xlsx
#   - BLS OEWS May 2021 Definitions: https://www.bls.gov/oes/occupation_definitions_m2021.xlsx
#   - BLS EP NEM-to-O*NET Crosswalk: https://www.bls.gov/emp/classifications-crosswalks/nem-onet-to-soc-crosswalk.xlsx
BLS_AGGREGATE_MAP <- list(
  "21-1018" = list(
    soc2018_codes = c("21-1011", "21-1014"),
    source_url = "https://www.bls.gov/oes/oes_2019_hybrid_structure.xlsx",
    source_note = "BLS OEWS 2019 Hybrid Structure & EMP NEM Crosswalk: 21-1018 aggregates 2018 SOC 21-1011 and 21-1014"
  ),
  "25-2052" = list(
    soc2018_codes = c("25-2055", "25-2056"),
    source_url = "https://www.bls.gov/oes/oes_2019_hybrid_structure.xlsx",
    source_note = "BLS OEWS 2019 Hybrid Structure & EMP NEM Crosswalk: 25-2052 aggregates 2018 SOC 25-2055 and 25-2056"
  ),
  "25-9045" = list(
    soc2018_codes = c("25-9042", "25-9043", "25-9049"),
    source_url = "https://www.bls.gov/emp/classifications-crosswalks/nem-onet-to-soc-crosswalk.xlsx",
    source_note = "BLS EP NEM-to-O*NET Crosswalk & OEWS 2019 Hybrid Structure (https://www.bls.gov/oes/oes_2019_hybrid_structure.xlsx): 25-9045 aggregates 2018 SOC 25-9042, 25-9043, and 25-9049"
  ),
  "51-2028" = list(
    soc2018_codes = c("51-2022", "51-2023"),
    source_url = "https://www.bls.gov/oes/oes_2019_hybrid_structure.xlsx",
    source_note = "BLS OEWS 2019 Hybrid Structure & EMP NEM Crosswalk: 51-2028 aggregates 2018 SOC 51-2022 and 51-2023"
  ),
  "53-1047" = list(
    soc2018_codes = c("53-1042", "53-1043", "53-1044", "53-1049"),
    source_url = "https://www.bls.gov/oes/oes_2019_hybrid_structure.xlsx",
    source_note = "BLS OEWS 2019 Hybrid Structure & EMP NEM Crosswalk: 53-1047 aggregates 2018 SOC 53-1042, 53-1043, 53-1044, and 53-1049"
  )
)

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

  for (cn in expected_cols) {
    raw_df[[cn]] <- trimws(ifelse(is.na(raw_df[[cn]]), "", as.character(raw_df[[cn]])))
  }

  bad_top <- which(!grepl("^\\d{4}\\.\\d{2}$", raw_df$`Current TOP Code`))
  if (length(bad_top) > 0L) stop("Invalid TOP Code(s) at row(s): ", paste(head(bad_top, 10), collapse = ", "))
  bad_cip <- which(!grepl("^\\d{2}\\.\\d{4}$", raw_df$`2020 CIP Code`))
  if (length(bad_cip) > 0L) stop("Invalid CIP Code(s) at row(s): ", paste(head(bad_cip, 10), collapse = ", "))
  bad_soc <- which(!grepl("^\\d{2}-\\d{4}$", raw_df$`2018 SOC Code`))
  if (length(bad_soc) > 0L) stop("Invalid SOC Code(s) at row(s): ", paste(head(bad_soc, 10), collapse = ", "))

  raw_df$cip_label <- paste0(raw_df$`2020 CIP Code`, " - ", raw_df$`2020 CIP Title`)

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

  # Build crosswalk_soc_attributes.csv & conflicts (normalize entry_ed_bls for comparison, display most frequent original spelling)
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
      chosen <- pick_mode(vals)
      row_out[[out_col]] <- chosen
      cmp_vals <- if (identical(out_col, "entry_ed_bls")) normalize_ed_cmp(vals_nz) else vals_nz
      uniq_cmp <- sort(unique(cmp_vals[nzchar(cmp_vals)]))
      if (length(uniq_cmp) > 1L) {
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

  # ---------------- Step 1: soc2018_to_onet.csv + unmapped_socs.csv ----------------
  onet_sheet <- suppressMessages(
    readxl::read_excel(wb_path, sheet = "O-NET-SOC 2019 Occupation List", col_types = "text")
  )
  req_onet_cols <- c("O*NET-SOC 2019 Code", "O*NET-SOC 2019 Title", "2018 SOC Code", "2018 SOC Title")
  miss_onet <- setdiff(req_onet_cols, names(onet_sheet))
  if (length(miss_onet) > 0L) {
    stop("Missing columns in O-NET-SOC 2019 Occupation List: ", paste(miss_onet, collapse = ", "))
  }
  onet_base <- onet_sheet[, req_onet_cols, drop = FALSE]
  for (cn in req_onet_cols) {
    onet_base[[cn]] <- trimws(ifelse(is.na(onet_base[[cn]]), "", as.character(onet_base[[cn]])))
  }
  onet_base <- onet_base[
    grepl("^\\d{2}-\\d{4}\\.\\d{2}$", onet_base$`O*NET-SOC 2019 Code`) &
      grepl("^\\d{2}-\\d{4}$", onet_base$`2018 SOC Code`),
    ,
    drop = FALSE
  ]

  direct_map_df <- data.frame(
    crosswalk_soc = onet_base$`2018 SOC Code`,
    soc2018_code = onet_base$`2018 SOC Code`,
    soc2018_title = onet_base$`2018 SOC Title`,
    onetsoc_code = onet_base$`O*NET-SOC 2019 Code`,
    onetsoc_title = onet_base$`O*NET-SOC 2019 Title`,
    mapping_type = rep("direct_onet_2019_sheet", nrow(onet_base)),
    source = rep("O-NET-SOC 2019 Occupation List (TOP-CIP-SOC Crosswalk workbook)", nrow(onet_base)),
    source_url = rep("TOP-CIP-SOC Crosswalk_2025-02.xlsx#O-NET-SOC 2019 Occupation List", nrow(onet_base)),
    stringsAsFactors = FALSE
  )

  # Add official BLS OEWS / EP aggregate mappings and COE-specified Lightcast aggregate mappings
  agg_rows <- list()
  for (agg_code in names(BLS_AGGREGATE_MAP)) {
    spec <- BLS_AGGREGATE_MAP[[agg_code]]
    sub_direct <- direct_map_df[direct_map_df$soc2018_code %in% spec$soc2018_codes, , drop = FALSE]
    if (nrow(sub_direct) > 0L) {
      sub_direct$crosswalk_soc <- agg_code
      sub_direct$mapping_type <- "bls_aggregate"
      sub_direct$source <- spec$source_note
      sub_direct$source_url <- spec$source_url
      agg_rows[[length(agg_rows) + 1L]] <- sub_direct
    }
  }
  for (lc_code in names(LIGHTCAST_AGGREGATE_MAP)) {
    spec <- LIGHTCAST_AGGREGATE_MAP[[lc_code]]
    sub_direct <- direct_map_df[direct_map_df$soc2018_code %in% spec$soc2018_codes, , drop = FALSE]
    if (nrow(sub_direct) > 0L) {
      sub_direct$crosswalk_soc <- lc_code
      sub_direct$mapping_type <- "lightcast_aggregate_coe_analyst"
      sub_direct$source <- spec$source
      sub_direct$source_url <- ""
      agg_rows[[length(agg_rows) + 1L]] <- sub_direct
    }
  }
  soc2onet_df <- dplyr::bind_rows(c(list(direct_map_df), agg_rows)) %>%
    dplyr::distinct(.data$crosswalk_soc, .data$onetsoc_code, .keep_all = TRUE) %>%
    dplyr::arrange(.data$crosswalk_soc, .data$onetsoc_code)

  # Identify any remaining unmapped crosswalk soc6 values (excluding placeholders 55-9999 and 99-9999)
  mapped_socs <- unique(soc2onet_df$crosswalk_soc)
  unmapped_codes <- sort(setdiff(unique(top_soc_df$soc6), c(mapped_socs, PLACEHOLDER_SOCS)))
  tops_by_soc <- split(top_soc_df$top, top_soc_df$soc6)
  title_by_soc <- stats::setNames(soc_attr_df$soc_title, soc_attr_df$soc6)

  unmapped_rows <- lapply(unmapped_codes, function(sc) {
    tops_sc <- sort(unique(tops_by_soc[[sc]] %||% character(0)))
    data.frame(
      soc6 = sc,
      soc_title = title_by_soc[[sc]] %||% "",
      n_tops = length(tops_sc),
      example_tops = paste(utils::head(tops_sc, 5), collapse = "; "),
      reason = "Absent from O-NET-SOC 2019 Occupation List, BLS OEWS/EP aggregate mappings, Lightcast aggregate mappings, and placeholder list",
      source_url = "https://www.bls.gov/emp/classifications-crosswalks/nem-onet-to-soc-crosswalk.xlsx",
      stringsAsFactors = FALSE
    )
  })
  unmapped_df <- if (length(unmapped_rows) > 0L) {
    dplyr::bind_rows(unmapped_rows)
  } else {
    data.frame(soc6 = character(0), soc_title = character(0), n_tops = integer(0),
               example_tops = character(0), reason = character(0), source_url = character(0),
               stringsAsFactors = FALSE)
  }

  out_top_soc <- file.path(cw_dir, "crosswalk_top_soc.csv")
  out_soc_attr <- file.path(cw_dir, "crosswalk_soc_attributes.csv")
  out_soc2onet <- file.path(cw_dir, "soc2018_to_onet.csv")
  out_unmapped <- file.path(cw_dir, "unmapped_socs.csv")
  out_manifest <- file.path(cw_dir, "crosswalk_manifest.json")

  readr::write_csv(top_soc_df, out_top_soc, na = "")
  readr::write_csv(soc_attr_df, out_soc_attr, na = "")
  readr::write_csv(soc2onet_df, out_soc2onet, na = "")
  readr::write_csv(unmapped_df, out_unmapped, na = "")

  if (nrow(unmapped_df) > 0L) {
    stop("Unexpected unmapped crosswalk SOC codes remain in unmapped_socs.csv: ",
         paste(unmapped_df$soc6, collapse = ", "))
  }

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
      top_soc_added_by_coe_Y = sum(top_soc_df$added_by_coe == "Y"),
      soc2018_to_onet_rows = nrow(soc2onet_df),
      bls_aggregate_codes_mapped = length(BLS_AGGREGATE_MAP),
      lightcast_aggregate_codes_mapped = length(LIGHTCAST_AGGREGATE_MAP),
      placeholder_socs = length(PLACEHOLDER_SOCS),
      unmapped_socs = nrow(unmapped_df)
    ),
    bls_aggregate_mappings = BLS_AGGREGATE_MAP,
    lightcast_aggregate_mappings = LIGHTCAST_AGGREGATE_MAP,
    placeholder_socs = PLACEHOLDER_SOCS,
    conflicts_count = length(conflicts_list),
    conflicts = conflicts_list
  )

  jsonlite::write_json(manifest, out_manifest, auto_unbox = TRUE, pretty = TRUE)

  cat(sprintf(
    "Prepared crosswalk (%s): source_rows=%d, distinct_tops=%d, top_cip=%d, top_soc=%d, distinct_socs=%d, soc2onet=%d, unmapped=%d, conflicts=%d\n",
    revision_date, nrow(raw_df), n_distinct_tops, n_distinct_top_cip,
    n_distinct_top_soc, n_distinct_socs, nrow(soc2onet_df), nrow(unmapped_df), length(conflicts_list)
  ))
  invisible(manifest)
}

`%||%` <- function(a, b) if (is.null(a) || length(a) == 0) b else a

if (sys.nframe() == 0L) {
  prepare_crosswalk()
}
