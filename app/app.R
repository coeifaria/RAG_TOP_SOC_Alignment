# Read-only TOP->SOC Suggestion Shiny App
# Zero API or LLM calls during normal browsing or app-data builds.

suppressPackageStartupMessages({
  library(shiny)
  library(bslib)
  library(DT)
  library(dplyr)
})

resolve_app_dir <- function() {
  if (file.exists("R/helpers.R") && dir.exists("app_data")) return(".")
  if (file.exists("app/R/helpers.R")) return("app")
  "."
}

APP_DIR <- resolve_app_dir()
REPO_ROOT <- if (APP_DIR == ".") normalizePath("..", winslash = "/", mustWork = FALSE) else normalizePath(".", winslash = "/", mustWork = FALSE)
APP_DATA_DIR <- file.path(REPO_ROOT, "app_data")
if (!dir.exists(APP_DATA_DIR) && dir.exists(file.path(APP_DIR, "..", "app_data"))) {
  APP_DATA_DIR <- normalizePath(file.path(APP_DIR, "..", "app_data"), winslash = "/")
}

source(file.path(APP_DIR, "R", "helpers.R"), local = FALSE)

INDEX_RDS <- readRDS(file.path(APP_DATA_DIR, "index.rds"))
TOP_CHOICES <- stats::setNames(
  vapply(INDEX_RDS$tops, function(x) x$slug, character(1)),
  vapply(INDEX_RDS$tops, function(x) x$label, character(1))
)

APP_DATA_BY_SLUG <- stats::setNames(
  lapply(INDEX_RDS$tops, function(x) readRDS(file.path(APP_DATA_DIR, paste0(x$slug, ".rds")))),
  vapply(INDEX_RDS$tops, function(x) x$slug, character(1))
)

AVAIL_PATH <- file.path(APP_DATA_DIR, "top_availability.rds")
TOP_AVAILABILITY <- if (file.exists(AVAIL_PATH)) readRDS(AVAIL_PATH) else data.frame(
  top_code = character(0), slug = character(0), top_title = character(0),
  n_active_programs = integer(0), n_programs_with_plos = integer(0),
  n_unique_plos = integer(0), n_colleges = integer(0),
  pool_gate = character(0), already_run = character(0), stringsAsFactors = FALSE
)

AVAIL_CHOICES <- if (nrow(TOP_AVAILABILITY) > 0) {
  stats::setNames(
    TOP_AVAILABILITY$top_code,
    sprintf("%s \u2014 %s (progs w/ PLOs=%d, uniq PLOs=%d, colleges=%d, run=%s)",
            TOP_AVAILABILITY$top_code, TOP_AVAILABILITY$top_title,
            TOP_AVAILABILITY$n_programs_with_plos, TOP_AVAILABILITY$n_unique_plos,
            TOP_AVAILABILITY$n_colleges, TOP_AVAILABILITY$already_run)
  )
} else {
  character(0)
}

build_ui <- function(allow_runs = app_runs_allowed()) {
  run_tab <- if (isTRUE(allow_runs)) {
    nav_panel(
      title = "Run a new TOP",
      value = "Run a new TOP",
      div(
        class = "container-fluid py-2",
        fluidRow(
          column(
            width = 5,
            selectInput(
              "run_top_code",
              "Choose TOP Code (from top_availability.rds)",
              choices = AVAIL_CHOICES,
              selected = if (length(AVAIL_CHOICES) > 0) unname(AVAIL_CHOICES[1]) else NULL,
              width = "100%"
            ),
            uiOutput("run_top_meta_ui"),
            numericInput("run_max_cost", "Cost cap (USD)", value = 1.00, min = 0.05, max = 10.0, step = 0.25),
            checkboxInput("run_force_rerun", "Force rerun if already complete (reuses LLM cache)", value = FALSE),
            div(
              class = "d-flex gap-2 mt-2",
              actionButton("estimate_top_btn", "Estimate", class = "btn-outline-primary"),
              uiOutput("run_button_ui")
            )
          ),
          column(
            width = 7,
            h5("Estimate & Run Status"),
            uiOutput("run_estimate_ui"),
            hr(),
            uiOutput("run_status_ui"),
            uiOutput("run_log_ui")
          )
        )
      )
    )
  } else {
    NULL
  }

  nav_args <- list(
    title = "TOP-to-SOC Alignment Suggestions (Read-Only)",
    id = "main_nav",
    selected = "Crosswalk",
    theme = bs_theme(version = 5, bootswatch = "flatly"),
    header = div(
      class = "container-fluid bg-light border-bottom py-2 px-3 mb-2",
      fluidRow(
        column(
          width = 4,
          selectInput(
            "top_slug",
            "Select TOP Code",
            choices = TOP_CHOICES,
            selected = unname(TOP_CHOICES[1]),
            width = "100%"
          )
        ),
        column(
          width = 8,
          uiOutput("pool_header_ui"),
          uiOutput("pool_gate_banner_ui")
        )
      )
    ),
    nav_panel(
      title = "Crosswalk",
      value = "Crosswalk",
      div(
        class = "container-fluid py-2",
        uiOutput("crosswalk_header_ui"),
        div(
          class = "d-flex gap-4 align-items-center mb-1",
          checkboxInput("cw_hide_all_other", "Hide All Other", value = FALSE),
          checkboxInput("cw_hide_education", "Hide education/teaching (25-xxxx)", value = FALSE)
        ),
        p(class = "text-muted small mb-2", "Click any row in Crosswalk to inspect the O*NET occupation description and task-level evidence below."),
        DTOutput("crosswalk_table"),
        hr(),
        uiOutput("crosswalk_evidence_section_ui")
      )
    ),
    nav_panel(
      title = "Not on the crosswalk",
      value = "Not on the crosswalk",
      div(
        class = "container-fluid py-2",
        fluidRow(
          column(
            width = 8,
            div(
              class = "d-flex flex-wrap gap-3 align-items-center",
              checkboxInput("show_suppressed", "Show rank_suppressed rows (n_positive < 2)", value = FALSE),
              checkboxInput("hide_job_zone_45", "Hide bachelor's+ (Job Zone 4\u20135)", value = FALSE),
              checkboxInput("sug_hide_all_other", "Hide All Other", value = FALSE),
              checkboxInput("sug_hide_education", "Hide education/teaching (25-xxxx)", value = FALSE)
            )
          ),
          column(
            width = 4,
            class = "text-end",
            downloadButton("dl_suggestions", "Download Suggestions CSV", class = "btn-sm btn-outline-primary me-2"),
            downloadButton("dl_evidence", "Download Evidence CSV", class = "btn-sm btn-outline-secondary")
          )
        ),
        p(class = "text-muted small mb-2", "PLO-supported SOCs not on this TOP's COE crosswalk. Click any row to inspect its O*NET description and task-level evidence below."),
        DTOutput("suggestions_table"),
        hr(),
        uiOutput("evidence_section_ui")
      )
    ),
    nav_panel(
      title = "Check my SOC list",
      value = "Check my SOC list",
      div(
        class = "container-fluid py-2",
        fluidRow(
          column(
            width = 4,
            textAreaInput(
              "soc_list_input",
              "Enter 6- or 8-digit SOC codes (comma or newline separated)",
              value = "",
              rows = 6,
              placeholder = "51-4121\n51-4192.00\n15-1299.05"
            ),
            actionButton("check_soc_btn", "Check SOCs", class = "btn-primary")
          ),
          column(
            width = 8,
            h5("Entered SOCs"),
            DTOutput("checked_socs_table"),
            hr(),
            h5("Not on your list (Not-on-crosswalk suggested SOCs not entered above)"),
            DTOutput("not_on_list_table")
          )
        )
      )
    ),
    nav_panel(
      title = "Retrieved, not judged",
      value = "Retrieved, not judged",
      div(
        class = "container-fluid py-2",
        div(
          class = "alert alert-info py-2",
          "Retrieval-only occupations (top 25 by task_best_im or RRF that were not judged by the LLM). Cosine similarity does not prove competency alignment."
        ),
        div(
          class = "d-flex gap-4 align-items-center mb-2",
          checkboxInput("ret_hide_all_other", "Hide All Other", value = FALSE),
          checkboxInput("ret_hide_education", "Hide education/teaching (25-xxxx)", value = FALSE)
        ),
        DTOutput("retrieval_only_table")
      )
    ),
    nav_panel(
      title = "Other regions",
      value = "Other regions",
      div(
        class = "container-fluid py-2",
        h5("Matched COE LMA Reports Across All Regions"),
        DTOutput("other_regions_table"),
        hr(),
        h5("SOC Frequency Across Matched Reports"),
        DTOutput("other_regions_freq_table")
      )
    )
  )

  if (!is.null(run_tab)) {
    nav_args[[length(nav_args) + 1L]] <- run_tab
  }

  nav_args[[length(nav_args) + 1L]] <- nav_panel(
    title = "About",
    value = "About",
    div(
      class = "container-fluid py-2",
      uiOutput("about_ui")
    )
  )

  do.call(page_navbar, nav_args)
}

ui <- function(req) {
  build_ui(allow_runs = app_runs_allowed())
}

server <- function(input, output, session) {
  app_data_rv <- reactiveVal(APP_DATA_BY_SLUG)
  index_rv <- reactiveVal(INDEX_RDS)
  avail_rv <- reactiveVal(TOP_AVAILABILITY)

  reload_app_data <- function(select_slug = NULL) {
    idx <- readRDS(file.path(APP_DATA_DIR, "index.rds"))
    data_map <- stats::setNames(
      lapply(idx$tops, function(x) readRDS(file.path(APP_DATA_DIR, paste0(x$slug, ".rds")))),
      vapply(idx$tops, function(x) x$slug, character(1))
    )
    index_rv(idx)
    app_data_rv(data_map)
    if (file.exists(AVAIL_PATH)) avail_rv(readRDS(AVAIL_PATH))
    choices <- stats::setNames(
      vapply(idx$tops, function(x) x$slug, character(1)),
      vapply(idx$tops, function(x) x$label, character(1))
    )
    sel <- if (!is.null(select_slug) && select_slug %in% unname(choices)) select_slug else input$top_slug
    updateSelectInput(session, "top_slug", choices = choices, selected = sel)
  }

  current_data <- reactive({
    req(input$top_slug)
    app_data_rv()[[input$top_slug]]
  })

  selected_soc <- reactiveVal(NULL)
  observeEvent(input$top_slug, {
    selected_soc(NULL)
  }, ignoreInit = TRUE)

  output$pool_header_ui <- renderUI({
    d <- current_data()
    ph <- d$pool_header
    div(
      class = "small",
      tags$strong(paste0(ph$top_code, " \u2014 ", ph$top_title)),
      HTML(sprintf(
        " | Programs: <b>%d</b> | Colleges: <b>%d</b> | Unique PLOs: <b>%d</b> | Knowledge-verb PLOs: <b>%.1f%%</b> (%d/%d) | Pool gate: <code>%s</code>",
        ph$n_programs, ph$n_colleges, ph$n_unique_plos,
        ph$knowledge_verb_share * 100, ph$n_knowledge_verb_plos, ph$n_unique_plos, ph$pool_gate
      ))
    )
  })

  output$pool_gate_banner_ui <- renderUI({
    d <- current_data()
    if (identical(d$pool_header$pool_gate, "not_evaluable")) {
      div(
        class = "alert alert-warning py-1 px-2 mt-1 mb-0 small fw-semibold",
        "Thin or knowledge-worded PLO pool \u2014 suggestions rest on very little documented evidence."
      )
    }
  })

  # ---------------- Crosswalk tab ----------------
  output$crosswalk_header_ui <- renderUI({
    d <- current_data()
    cw_meta <- d$crosswalk_meta %||% list()
    rev_date <- cw_meta$revision_date %||% "February 2025"
    div(
      class = "d-flex justify-content-between align-items-center mb-2",
      tags$h5(class = "mb-0", sprintf("COE TOP-CIP-SOC Crosswalk, revision %s (%d SOCs)", rev_date, nrow(d$crosswalk)))
    )
  })

  filtered_crosswalk <- reactive({
    d <- current_data()
    df <- d$crosswalk
    if (is.null(df) || nrow(df) == 0) return(df)
    if (isTRUE(input$cw_hide_all_other) && "all_other" %in% names(df)) {
      df <- df[df$all_other != "Y", , drop = FALSE]
    }
    if (isTRUE(input$cw_hide_education) && "education" %in% names(df)) {
      df <- df[df$education != "Y", , drop = FALSE]
    }
    df
  })

  output$crosswalk_table <- renderDT({
    df <- filtered_crosswalk()
    if (is.null(df) || nrow(df) == 0) {
      return(datatable(data.frame(Message = "No matching crosswalk entries under current filters."), options = list(dom = "t"), rownames = FALSE))
    }
    disp <- data.frame(
      `SOC-6` = df$soc6,
      Title = df$soc_title,
      CIPs = df$cips,
      `COE Skill Level` = df$coe_skill_level,
      `BLS Entry Ed.` = df$entry_ed_bls,
      `Added by COE` = df$added_by_coe,
      `Best O*NET Code` = df$best_onetsoc_code,
      `Job Zone` = df$job_zone,
      `Max Cov (%)` = ifelse(is.na(df$coverage), NA_real_, round(df$coverage * 100, 1)),
      Positives = df$positives,
      `Stable Positives` = df$stable_positives,
      `Best Retrieval Rank` = ifelse(
        is.na(df$best_retrieval_rank),
        "",
        sprintf("#%d (%s)", df$best_retrieval_rank, df$best_retrieval_code)
      ),
      State = df$state,
      Flags = df$flags,
      check.names = FALSE,
      stringsAsFactors = FALSE
    )
    datatable(disp, selection = "single", rownames = FALSE, options = list(pageLength = 25, scrollX = TRUE))
  })

  observeEvent(input$crosswalk_table_rows_selected, {
    idx <- input$crosswalk_table_rows_selected
    df <- filtered_crosswalk()
    if (!is.null(idx) && length(idx) == 1 && idx >= 1 && idx <= nrow(df)) {
      code <- df$best_onetsoc_code[idx]
      if (!is.null(code) && nzchar(code)) {
        selected_soc(code)
      }
    }
  })

  # ---------------- Not on the crosswalk (Suggestions) tab ----------------
  filtered_suggestions <- reactive({
    d <- current_data()
    df <- d$suggestions
    if (is.null(df) || nrow(df) == 0) return(df)
    if (!isTRUE(input$show_suppressed)) {
      df <- df[df$rank_suppressed != "Y", , drop = FALSE]
    }
    if (isTRUE(input$hide_job_zone_45)) {
      df <- df[is.na(df$job_zone) | df$job_zone < 4L, , drop = FALSE]
    }
    if (isTRUE(input$sug_hide_all_other) && "all_other" %in% names(df)) {
      df <- df[df$all_other != "Y", , drop = FALSE]
    }
    if (isTRUE(input$sug_hide_education) && "education" %in% names(df)) {
      df <- df[df$education != "Y", , drop = FALSE]
    }
    df
  })

  output$suggestions_table <- renderDT({
    df <- filtered_suggestions()
    if (is.null(df) || nrow(df) == 0) {
      return(datatable(data.frame(Message = "No matching non-crosswalk SOCs under current filters."),
                       options = list(dom = "t"), rownames = FALSE))
    }
    disp <- data.frame(
      SOC = df$onetsoc_code,
      Title = df$title,
      `Job Zone` = df$job_zone,
      `BLS Entry Ed.` = ifelse(is.na(df$entry_ed_bls), "", df$entry_ed_bls),
      `COE Skill Level` = ifelse(is.na(df$coe_skill_level), "", df$coe_skill_level),
      `Weighted Cov (%)` = round(df$weighted_coverage_V1V2 * 100, 1),
      `Positives (Direct)` = sprintf("%d (%d)", df$n_positive, df$n_direct),
      `Stable Positives` = df$stable_positives,
      Colleges = df$n_distinct_colleges_supporting,
      Programs = df$n_distinct_programs_supporting,
      `On Crosswalk Elsewhere` = ifelse(is.na(df$crosswalk_elsewhere), "", df$crosswalk_elsewhere),
      `In 2026 LMA` = df$in_cvml_2026_lma,
      Flags = df$flags,
      check.names = FALSE,
      stringsAsFactors = FALSE
    )
    datatable(
      disp,
      selection = "single",
      rownames = FALSE,
      options = list(pageLength = 25, scrollX = TRUE, order = list(list(5, "desc")))
    )
  })

  observeEvent(input$suggestions_table_rows_selected, {
    idx <- input$suggestions_table_rows_selected
    df <- filtered_suggestions()
    if (!is.null(idx) && length(idx) == 1 && idx >= 1 && idx <= nrow(df)) {
      selected_soc(df$onetsoc_code[idx])
    }
  })

  observeEvent(input$checked_socs_open, {
    soc <- input$checked_socs_open
    if (!is.null(soc) && nzchar(soc)) {
      selected_soc(soc)
    }
  })

  render_evidence_header <- function(soc, table_id, toggle_id) {
    if (is.null(soc) || !nzchar(soc)) {
      return(div(class = "text-muted", "Select a row above (or click View Evidence in 'Check my SOC list') to inspect its task evidence."))
    }
    d <- current_data()
    title <- d$occupation_titles[[soc]] %||% ""
    desc <- d$occupation_descriptions[[soc]] %||% "(No O*NET occupation description available.)"
    jz <- d$job_zones[[soc]] %||% NA
    tagList(
      h5(paste0("Evidence Detail \u2014 ", soc, " (", title, ") | Job Zone: ", ifelse(is.na(jz), "N/A", jz))),
      div(class = "card card-body bg-light py-2 px-3 mb-2 small", tags$strong("O*NET Occupation Description: "), desc),
      checkboxInput(toggle_id, "Show all judged tasks (including non-positive labels)", value = isTRUE(input$evidence_show_all)),
      DTOutput(table_id)
    )
  }

  observeEvent(input$cw_evidence_show_all, {
    if (!identical(input$cw_evidence_show_all, input$evidence_show_all)) {
      updateCheckboxInput(session, "evidence_show_all", value = isTRUE(input$cw_evidence_show_all))
    }
  }, ignoreInit = TRUE)

  observeEvent(input$evidence_show_all, {
    if (!identical(input$cw_evidence_show_all, input$evidence_show_all)) {
      updateCheckboxInput(session, "cw_evidence_show_all", value = isTRUE(input$evidence_show_all))
    }
  }, ignoreInit = TRUE)

  output$crosswalk_evidence_section_ui <- renderUI({
    render_evidence_header(selected_soc(), "cw_evidence_table", "cw_evidence_show_all")
  })

  output$evidence_section_ui <- renderUI({
    render_evidence_header(selected_soc(), "evidence_table", "evidence_show_all")
  })

  build_evidence_dt <- function(soc, show_all) {
    req(soc)
    d <- current_data()
    ev <- d$evidence[d$evidence$onetsoc_code == soc, , drop = FALSE]
    if (!isTRUE(show_all)) {
      ev <- ev[ev$validated_classification %in% c("direct", "partial"), , drop = FALSE]
    }
    if (nrow(ev) == 0) {
      return(datatable(data.frame(Message = "No matching tasks under current filter (or SOC was not judged / failed validation)."),
                       options = list(dom = "t"), rownames = FALSE))
    }
    disp <- data.frame(
      Task = ev$task_id,
      `Task Statement` = ev$task_text,
      IM = ev$task_importance,
      `V1V2 Label` = ev$validated_classification,
      `V1V2 Credit` = ev$credit_V1V2,
      `v1_saved Credit` = ev$credit_v1_saved,
      `Stable Draw 2` = ev$stable_in_draw2,
      `Hub Task` = ev$hub_task,
      `Verbatim Quote` = ev$evidence_quote,
      `Cited Full PLOs` = ev$cited_plo_texts,
      `Cited Colleges` = ev$cited_colleges,
      `Cited Programs` = ev$cited_programs,
      Explanation = ev$explanation,
      check.names = FALSE,
      stringsAsFactors = FALSE
    )
    datatable(disp, rownames = FALSE, options = list(pageLength = 25, scrollX = TRUE))
  }

  output$cw_evidence_table <- renderDT({
    build_evidence_dt(selected_soc(), input$cw_evidence_show_all)
  })

  output$evidence_table <- renderDT({
    build_evidence_dt(selected_soc(), input$evidence_show_all)
  })

  checked_result <- eventReactive(list(input$check_soc_btn, input$top_slug), {
    d <- current_data()
    codes <- parse_soc_input(input$soc_list_input %||% "")
    check_soc_list_rows(d, codes)
  }, ignoreNULL = FALSE)

  output$checked_socs_table <- renderDT({
    res <- checked_result()
    df <- res$checked
    if (is.null(df) || nrow(df) == 0) {
      return(datatable(data.frame(Message = "Enter one or more 6- or 8-digit SOC codes and click 'Check SOCs'."),
                       options = list(dom = "t"), rownames = FALSE))
    }
    disp <- data.frame(
      Entered = df$entered_code,
      `O*NET SOC` = df$resolved_onetsoc,
      Title = df$title,
      `Job Zone` = df$job_zone,
      `On Crosswalk` = df$on_crosswalk,
      `Crosswalk State` = df$crosswalk_state,
      Status = df$status,
      `Weighted Cov (%)` = df$weighted_coverage_pct,
      Positives = df$positives,
      `Stable Positives` = df$stable_positives,
      `Audit State` = df$audit_state,
      Flags = df$flags,
      `Retrieval Ranks` = df$retrieval_rank_summary,
      Evidence = ifelse(
        df$status == "judged",
        sprintf('<button type="button" class="btn btn-xs btn-outline-primary" onclick="Shiny.setInputValue(\'checked_socs_open\', \'%s\', {priority: \'event\'}); document.querySelector(\'a[data-value=Crosswalk]\').click();">View Evidence</button>',
                df$resolved_onetsoc),
        ""
      ),
      check.names = FALSE,
      stringsAsFactors = FALSE
    )
    datatable(disp, escape = FALSE, rownames = FALSE, options = list(pageLength = 25, scrollX = TRUE))
  })

  output$not_on_list_table <- renderDT({
    res <- checked_result()
    df <- res$not_on_list
    if (is.null(df) || nrow(df) == 0) {
      return(datatable(data.frame(Message = "None."), options = list(dom = "t"), rownames = FALSE))
    }
    disp <- data.frame(
      SOC = df$onetsoc_code,
      Title = df$title,
      `Job Zone` = df$job_zone,
      `Weighted Cov (%)` = round(df$weighted_coverage_V1V2 * 100, 1),
      `Positives (Direct)` = sprintf("%d (%d)", df$n_positive, df$n_direct),
      `Stable Positives` = df$stable_positives,
      Flags = df$flags,
      check.names = FALSE,
      stringsAsFactors = FALSE
    )
    datatable(disp, rownames = FALSE, options = list(pageLength = 25))
  })

  filtered_retrieval_only <- reactive({
    d <- current_data()
    df <- d$retrieval_only
    if (is.null(df) || nrow(df) == 0) return(df)
    if (isTRUE(input$ret_hide_all_other) && "all_other" %in% names(df)) {
      df <- df[df$all_other != "Y", , drop = FALSE]
    }
    if (isTRUE(input$ret_hide_education) && "education" %in% names(df)) {
      df <- df[df$education != "Y", , drop = FALSE]
    }
    df
  })

  output$retrieval_only_table <- renderDT({
    df <- filtered_retrieval_only()
    if (is.null(df) || nrow(df) == 0) {
      return(datatable(data.frame(Message = "None."), options = list(dom = "t"), rownames = FALSE))
    }
    disp <- data.frame(
      SOC = df$onetsoc_code,
      Title = df$title,
      `Job Zone` = df$job_zone,
      Status = df$status,
      `Rank task_best_im` = df$rank_task_best_im,
      `Rank RRF` = df$rank_rrf,
      `Rank plo_max` = df$rank_mean_plo_max,
      `task_best_im` = round(df$task_best_im, 4),
      `task_best_im_nohub` = round(df$task_best_im_nohub, 4),
      `RRF Score` = round(df$rrf_score, 4),
      Flags = if ("flags" %in% names(df)) df$flags else "",
      check.names = FALSE,
      stringsAsFactors = FALSE
    )
    datatable(disp, rownames = FALSE, options = list(pageLength = 25, scrollX = TRUE))
  })

  output$other_regions_table <- renderDT({
    d <- current_data()
    datatable(d$other_regions, rownames = FALSE, options = list(pageLength = 20, scrollX = TRUE))
  })

  output$other_regions_freq_table <- renderDT({
    d <- current_data()
    datatable(d$other_regions_soc_freq, rownames = FALSE, options = list(pageLength = 20))
  })

  output$about_ui <- renderUI({
    d <- current_data()
    man <- d$manifest
    thr <- man$prototype_thresholds
    cw_meta <- d$crosswalk_meta %||% list()
    hashes <- d$source_sha256s
    hash_items <- lapply(names(hashes), function(nm) {
      tags$li(tags$code(nm), ": ", tags$code(hashes[[nm]]))
    })
    tagList(
      div(
        class = "alert alert-secondary",
        "Coverage measures how much of an occupation's O*NET Core Tasks the pooled catalog program learning outcomes document. Zero means not documented in these outcomes, not that the program is unaligned. Crosswalk and suggestion views support analyst review; alignment decisions are made by COE staff."
      ),
      tags$h5("COE Crosswalk Reference"),
      tags$ul(
        tags$li("Workbook File: ", tags$code(cw_meta$workbook_file %||% d$meta$crosswalk_file %||% "")),
        tags$li("Revision Date: ", tags$code(cw_meta$revision_date %||% d$meta$crosswalk_revision_date %||% "")),
        tags$li("Workbook SHA-256: ", tags$code(cw_meta$workbook_sha256 %||% d$meta$crosswalk_sha256 %||% ""))
      ),
      tags$h5("Crosswalk State Definitions"),
      tags$ul(
        tags$li(tags$code("documented"), ": >= 2 positive tasks (V1V2) AND importance-weighted coverage >= 10.0% across >= 1 detailed O*NET code."),
        tags$li(tags$code("weakly_documented"), ": >= 1 positive task, below the documented thresholds (>= 2 positives and >= 10.0% coverage)."),
        tags$li(tags$code("not_documented"), ": judged with 0 positive tasks on an evaluable PLO pool."),
        tags$li(tags$code("not_evaluable"), ": 0 positive tasks on a thin or knowledge-worded PLO pool (unique PLOs < 20 or knowledge-verb share > 50%)."),
        tags$li(tags$code("no_onet_tasks"), ": no detailed O*NET-SOC code under that 6-digit SOC has eligible Core Tasks in O*NET 31.0."),
        tags$li(tags$code("failed"), ": all mapped detailed O*NET-SOC codes failed LLM JSON/evidence validation after retries."),
        tags$li(tags$code("no_soc_in_crosswalk"), ": placeholder code in the COE crosswalk (55-9999 Military-only or 99-9999 NO MATCH); never mapped or judged.")
      ),
      tags$h5("Display Tag Definitions"),
      tags$ul(
        tags$li(tags$code("All Other \u2014 LMA data only at 6-digit level"), " (", tags$code("all_other"), "): 6-digit SOC ends in 9 (BLS residual 'All Other' occupation; COE Labor Market Assessments evaluate these only at the 6-digit SOC level, never by detailed O*NET extension)."),
        tags$li(tags$code("education"), " (", tags$code("education"), "): 6-digit SOC starts with ", tags$code("25-"), " (Educational Instruction and Library Occupations; surfaced as a display/filter tag only, never excluded from judging or results)."),
        tags$li(tags$code("bachelor's+ (Job Zone 4\u20135)"), ": O*NET Job Zone 4 or 5 occupation (typically requires a bachelor's degree or higher)."),
        tags$li(tags$code("low PLO similarity"), ": Crosswalk SOC judged with 0 positive tasks whose best retrieval rank (", tags$code("rank_task_best_im"), ") is > 100.")
      ),
      tags$h5("Run & Methodology Metadata"),
      tags$ul(
        tags$li("Run ID: ", tags$code(man$run_id %||% "")),
        tags$li("Run Date (UTC): ", tags$code(man$generated_utc %||% "")),
        tags$li("App Data Build (UTC): ", tags$code(d$built_at_utc)),
        tags$li("Validator Version: ", tags$code(d$meta$validator_version)),
        tags$li("Prompt Version: ", tags$code(d$meta$prompt_version)),
        tags$li("Draw Count: ", tags$code(d$meta$draw_count)),
        tags$li("Job Zone Source: ", tags$code(d$meta$job_zone_source)),
        tags$li("LMA Comparison File: ", tags$code(d$meta$lma_comparison_file)),
        tags$li("Thresholds: ", tags$code(jsonlite::toJSON(thr, auto_unbox = TRUE)))
      ),
      tags$h5("Source File SHA-256 Hashes"),
      tags$ul(hash_items)
    )
  })

  output$dl_suggestions <- downloadHandler(
    filename = function() paste0("not_on_crosswalk_suggestions_", input$top_slug, ".csv"),
    content = function(file) {
      df <- current_data()$suggestions
      write.csv(df, file, row.names = FALSE, na = "")
    }
  )

  output$dl_evidence <- downloadHandler(
    filename = function() paste0("evidence_", input$top_slug, ".csv"),
    content = function(file) {
      df <- current_data()$evidence
      write.csv(df, file, row.names = FALSE, na = "")
    }
  )

  outputOptions(output, "dl_suggestions", suspendWhenHidden = FALSE)
  outputOptions(output, "dl_evidence", suspendWhenHidden = FALSE)

  # ---------------- "Run a new TOP" tab logic (gated by APP_ALLOW_RUNS == "true") ----------------
  active_proc <- reactiveVal(NULL)
  active_proc_mode <- reactiveVal(NULL)
  active_run_top <- reactiveVal(NULL)
  estimate_result_rv <- reactiveVal(NULL)
  run_status_rv <- reactiveVal(NULL)
  run_log_tail_rv <- reactiveVal(character(0))
  run_failure_rv <- reactiveVal(NULL)

  selected_avail_row <- reactive({
    req(input$run_top_code)
    df <- avail_rv()
    df[df$top_code == input$run_top_code, , drop = FALSE]
  })

  observeEvent(input$run_top_code, {
    estimate_result_rv(NULL)
    run_failure_rv(NULL)
  }, ignoreInit = TRUE)

  # Compact single-row labelled details table
  output$run_top_meta_ui <- renderUI({
    row <- selected_avail_row()
    if (nrow(row) == 0) return(NULL)
    cannot_run <- as.integer(row$n_programs_with_plos[1]) == 0L
    tagList(
      tags$div(class = "small fw-semibold mb-1", paste0(row$top_code[1], " \u2014 ", row$top_title[1])),
      tags$table(
        class = "table table-sm table-bordered bg-light small mb-2",
        tags$thead(tags$tr(
          tags$th("Active COCI"), tags$th("Progs w/ PLOs"), tags$th("Unique PLOs"),
          tags$th("Colleges"), tags$th("Pool gate"), tags$th("Already run")
        )),
        tags$tbody(tags$tr(
          tags$td(row$n_active_programs[1]),
          tags$td(tags$strong(row$n_programs_with_plos[1])),
          tags$td(tags$strong(row$n_unique_plos[1])),
          tags$td(tags$strong(row$n_colleges[1])),
          tags$td(tags$code(row$pool_gate[1])),
          tags$td(tags$strong(row$already_run[1]))
        ))
      ),
      if (cannot_run) {
        div(class = "alert alert-danger py-1 px-2 small", "This TOP has 0 programs with PLOs and cannot be run.")
      }
    )
  })

  output$run_button_ui <- renderUI({
    row <- selected_avail_row()
    est <- estimate_result_rv()
    cap <- as.numeric(input$run_max_cost %||% 1.00)
    enabled <- can_enable_run(row, est, max_cost = cap) && is.null(active_proc())
    if (enabled) {
      actionButton("run_top_btn", "Run", class = "btn-success")
    } else {
      tags$button(id = "run_top_btn", type = "button", class = "btn btn-success disabled", disabled = "disabled", "Run")
    }
  })

  launch_wrapper <- function(tc, dry_run, cap, force_flag, mode) {
    run_failure_rv(NULL)
    active_run_top(tc)
    active_proc_mode(mode)
    slug <- gsub("\\.", "_", tc)
    log_path <- file.path(REPO_ROOT, "outputs", paste0("run_top_", slug, "_v2"), "pipeline_log.txt")
    p <- tryCatch(
      spawn_pipeline_process(REPO_ROOT, tc, dry_run = dry_run, max_cost = cap, force_rerun = force_flag),
      error = function(e) {
        run_failure_rv(list(
          mode = mode,
          top_code = tc,
          exit_code = NA_integer_,
          exit_meaning = "process start failed",
          message = paste("Failed to start pipeline process:", conditionMessage(e)),
          log_path = log_path
        ))
        active_proc(NULL)
        active_proc_mode(NULL)
        NULL
      }
    )
    if (!is.null(p)) {
      active_proc(p)
    }
  }

  observeEvent(input$estimate_top_btn, {
    row <- selected_avail_row()
    req(nrow(row) > 0)
    if (!is.null(active_proc())) {
      run_failure_rv(list(
        mode = "estimate",
        top_code = row$top_code[1],
        exit_code = NA_integer_,
        exit_meaning = "active process",
        message = "An Estimate or Run process started by this app session is still running.",
        log_path = ""
      ))
      return()
    }
    if (as.integer(row$n_programs_with_plos[1]) <= 0L) {
      run_failure_rv(list(
        mode = "estimate",
        top_code = row$top_code[1],
        exit_code = 2L,
        exit_meaning = format_exit_meaning(2L),
        message = "Cannot estimate: TOP has 0 programs with PLOs.",
        log_path = ""
      ))
      return()
    }
    tc <- row$top_code[1]
    cap <- as.numeric(input$run_max_cost %||% 1.00)
    force_flag <- isTRUE(input$run_force_rerun)
    launch_wrapper(tc, dry_run = TRUE, cap = cap, force_flag = force_flag, mode = "estimate")
  })

  observeEvent(input$run_top_btn, {
    row <- selected_avail_row()
    est <- estimate_result_rv()
    cap <- as.numeric(input$run_max_cost %||% 1.00)
    if (!is.null(active_proc())) {
      run_failure_rv(list(
        mode = "run",
        top_code = row$top_code[1],
        exit_code = NA_integer_,
        exit_meaning = "active process",
        message = "A pipeline process started by this app session is still running.",
        log_path = ""
      ))
      return()
    }
    if (!can_enable_run(row, est, max_cost = cap)) {
      run_failure_rv(list(
        mode = "run",
        top_code = if (nrow(row) > 0) row$top_code[1] else "",
        exit_code = NA_integer_,
        exit_meaning = "precondition",
        message = "Run disabled: run Estimate first and confirm estimated cost is under the cost cap.",
        log_path = ""
      ))
      return()
    }
    tc <- row$top_code[1]
    force_flag <- isTRUE(input$run_force_rerun)
    launch_wrapper(tc, dry_run = FALSE, cap = cap, force_flag = force_flag, mode = "run")
  })

  observe({
    p <- active_proc()
    if (is.null(p)) return()
    invalidateLater(5000, session)
    tc <- active_run_top()
    slug <- gsub("\\.", "_", tc)
    st_path <- file.path(REPO_ROOT, "outputs", paste0("run_top_", slug, "_v2"), "pipeline_status.json")
    log_path <- file.path(REPO_ROOT, "outputs", paste0("run_top_", slug, "_v2"), "pipeline_log.txt")
    stderr_path <- file.path(REPO_ROOT, "outputs", paste0("run_top_", slug, "_v2"), "processx_stderr.log")

    st <- NULL
    if (file.exists(st_path)) {
      st <- tryCatch(jsonlite::fromJSON(st_path, simplifyVector = FALSE), error = function(e) NULL)
      if (!is.null(st)) run_status_rv(st)
    }
    lns <- character(0)
    if (file.exists(log_path)) {
      lns <- readLines(log_path, warn = FALSE, encoding = "UTF-8")
      run_log_tail_rv(utils::tail(lns, 20))
    }

    if (!p$is_alive()) {
      mode <- active_proc_mode()
      exit_rc <- tryCatch(p$get_exit_status(), error = function(e) NA_integer_)
      active_proc(NULL)
      active_proc_mode(NULL)

      if (identical(exit_rc, 0L) && !is.null(st)) {
        run_status_rv(st)
        if (identical(mode, "estimate")) {
          estimate_result_rv(st)
        } else if (st$state %in% c("done", "done_with_failures")) {
          reload_app_data(select_slug = slug)
        }
      } else {
        if (length(lns) == 0 && file.exists(log_path)) {
          lns <- readLines(log_path, warn = FALSE, encoding = "UTF-8")
          run_log_tail_rv(utils::tail(lns, 20))
        }
        if (identical(exit_rc, 4L)) {
          msg <- parse_lock_holder_message(REPO_ROOT, st = st, log_lines = lns)
        } else if (!is.null(st) && !is.null(st$last_error) && nzchar(st$last_error)) {
          msg <- st$last_error
        } else if (file.exists(stderr_path)) {
          err_lns <- readLines(stderr_path, warn = FALSE, encoding = "UTF-8")
          msg <- if (length(err_lns) > 0) paste(utils::tail(err_lns, 5), collapse = " | ") else "Process exited with no status message."
        } else {
          msg <- "Process exited with no status message."
        }
        run_failure_rv(list(
          mode = mode,
          top_code = tc,
          exit_code = exit_rc,
          exit_meaning = format_exit_meaning(exit_rc),
          message = msg,
          log_path = log_path
        ))
      }
    }
  })

  output$run_estimate_ui <- renderUI({
    est <- estimate_result_rv()
    fail <- run_failure_rv()
    est_box <- if (is.null(est)) {
      div(class = "text-muted small", "Click 'Estimate' to run dry-run stages 1\u20133 before starting a paid run.")
    } else {
      pf <- est$preflight %||% list()
      e <- est$estimate %||% list()
      gate <- pf$pool_gate %||% "unknown"
      tagList(
        div(
          class = "small",
          HTML(sprintf(
            "<b>Status:</b> <code>%s</code> | <b>Programs w/ PLOs:</b> %s | <b>Unique PLOs:</b> %s | <b>Colleges:</b> %s | <b>Pool gate:</b> <code>%s</code><br><b>Panel size:</b> %s SOCs (exact=%s) | <b>Est. cost:</b> <b>$%.4f</b> (emb $%.5f + draw1 $%.4f + draw2 $%.4f)",
            est$status %||% "", pf$programs_with_plos %||% "?", pf$unique_plos %||% "?",
            pf$colleges %||% "?", gate, e$panel_size %||% "?", as.character(e$panel_exact %||% "?"),
            as.numeric(e$total_est_usd %||% 0), as.numeric(e$embedding_est_usd %||% 0),
            as.numeric(e$draw1_est_usd %||% 0), as.numeric(e$draw2_est_usd %||% 0)
          ))
        ),
        if (identical(gate, "not_evaluable")) {
          div(class = "alert alert-warning py-1 px-2 mt-1 small", "Thin or knowledge-worded PLO pool \u2014 suggestions rest on very little documented evidence.")
        }
      )
    }
    fail_box <- if (!is.null(fail)) {
      div(
        class = "alert alert-danger py-2 px-3 mt-2 small",
        tags$strong(sprintf("Failure (%s | exit %s): ", fail$mode %||% "run", fail$exit_meaning %||% "unknown")),
        tags$span(fail$message %||% ""),
        if (!is.null(fail$log_path) && nzchar(fail$log_path)) {
          tagList(tags$br(), tags$span("Log: "), tags$code(fail$log_path))
        }
      )
    } else {
      NULL
    }
    tagList(est_box, fail_box)
  })

  observeEvent(input$open_new_top_suggestions, {
    tc <- active_run_top()
    if (!is.null(tc) && nzchar(tc)) {
      slug <- gsub("\\.", "_", tc)
      updateSelectInput(session, "top_slug", selected = slug)
    }
  })

  output$run_status_ui <- renderUI({
    st <- run_status_rv()
    if (is.null(st)) return(NULL)
    tc <- st$top %||% active_run_top() %||% ""
    slug <- gsub("\\.", "_", tc)
    log_path <- file.path(REPO_ROOT, "outputs", paste0("run_top_", slug, "_v2"), "pipeline_log.txt")
    fail <- run_failure_rv()
    failed_list <- st$failed_socs %||% list()
    failed_ui <- if (identical(st$state, "done_with_failures") && length(failed_list) > 0) {
      items <- lapply(failed_list, function(fs) {
        errs <- paste(unlist(fs$errors %||% list()), collapse = "; ")
        tags$li(tags$code(fs$soc %||% "?"), ": ", errs)
      })
      div(
        class = "alert alert-warning py-2 small",
        tags$strong("Run completed with failed SOCs (not evaluated):"),
        tags$ul(class = "mb-1", items),
        actionLink("open_new_top_suggestions", "Open Crosswalk / Not-on-crosswalk tabs for this TOP",
                   onclick = "document.querySelector('a[data-value=Crosswalk]').click();")
      )
    } else {
      NULL
    }
    tagList(
      div(
        class = "small mb-2",
        HTML(sprintf(
          "<b>TOP:</b> %s | <b>Stage:</b> <code>%s</code> | <b>State:</b> <code>%s</code> | <b>Spend so far:</b> $%.6f",
          tc, st$stage %||% "", st$state %||% "", as.numeric(st$spend_usd %||% 0)
        ))
      ),
      if (identical(st$state, "done") && is.null(fail)) {
        div(
          class = "alert alert-success py-2 small",
          "Run complete! ",
          actionLink("open_new_top_suggestions", "Open Crosswalk for this TOP",
                     onclick = "document.querySelector('a[data-value=Crosswalk]').click();")
        )
      } else if (identical(st$state, "done_with_failures") && is.null(fail)) {
        failed_ui
      } else if (identical(st$state, "failed") && is.null(fail)) {
        div(
          class = "alert alert-danger py-2 small",
          sprintf("Error: %s | Log: %s", st$last_error %||% "unknown error", log_path)
        )
      }
    )
  })

  output$run_log_ui <- renderUI({
    lns <- run_log_tail_rv()
    if (length(lns) == 0) return(NULL)
    tagList(
      tags$div(class = "small fw-semibold mb-1", "Last 20 lines of pipeline_log.txt:"),
      tags$pre(class = "bg-dark text-light p-2 small", style = "max-height: 260px; overflow-y: auto;", paste(lns, collapse = "\n"))
    )
  })
}

shinyApp(ui, server)
