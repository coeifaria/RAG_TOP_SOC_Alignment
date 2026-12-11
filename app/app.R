# Read-only TOP->SOC Suggestion Shiny App
# Zero API or LLM calls. Reads pre-built RDS files under app_data/ only.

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
    sprintf("%s — %s (progs w/ PLOs=%d, uniq PLOs=%d, colleges=%d, run=%s)",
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
      title = "Suggestions",
      value = "Suggestions",
      div(
        class = "container-fluid py-2",
        fluidRow(
          column(
            width = 6,
            checkboxInput("show_suppressed", "Show rank_suppressed rows (n_positive < 2)", value = FALSE)
          ),
          column(
            width = 6,
            class = "text-end",
            downloadButton("dl_suggestions", "Download Suggestions CSV", class = "btn-sm btn-outline-primary me-2"),
            downloadButton("dl_evidence", "Download Evidence CSV", class = "btn-sm btn-outline-secondary")
          )
        ),
        p(class = "text-muted small mb-2", "Click any row in Suggestions to inspect its O*NET description and task-level evidence below."),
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
            h5("Not on your list (Suggested SOCs not entered above)"),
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
      tags$strong(paste0(ph$top_code, " — ", ph$top_title)),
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
        "Thin or knowledge-worded PLO pool — suggestions rest on very little documented evidence."
      )
    }
  })

  filtered_suggestions <- reactive({
    d <- current_data()
    df <- d$suggestions
    if (is.null(df) || nrow(df) == 0) return(df)
    if (!isTRUE(input$show_suppressed)) {
      df <- df[df$rank_suppressed != "Y", , drop = FALSE]
    }
    df
  })

  output$suggestions_table <- renderDT({
    df <- filtered_suggestions()
    if (is.null(df) || nrow(df) == 0) {
      return(datatable(data.frame(Message = "No non-suppressed suggested SOCs for this TOP. Toggle 'Show rank_suppressed rows' to view suppressed items."),
                       options = list(dom = "t"), rownames = FALSE))
    }
    disp <- data.frame(
      SOC = df$onetsoc_code,
      Title = df$title,
      `Job Zone` = df$job_zone,
      `Weighted Cov (%)` = round(df$weighted_coverage_V1V2 * 100, 1),
      `Positives (Direct)` = sprintf("%d (%d)", df$n_positive, df$n_direct),
      `Stable Positives` = df$stable_positives,
      Colleges = df$n_distinct_colleges_supporting,
      Programs = df$n_distinct_programs_supporting,
      Flags = df$flags,
      check.names = FALSE,
      stringsAsFactors = FALSE
    )
    datatable(
      disp,
      selection = "single",
      rownames = FALSE,
      options = list(pageLength = 25, order = list(list(3, "desc")))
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

  output$evidence_section_ui <- renderUI({
    soc <- selected_soc()
    if (is.null(soc) || !nzchar(soc)) {
      return(div(class = "text-muted", "Select a suggested SOC row (or click View Evidence in 'Check my SOC list') to inspect its task evidence."))
    }
    d <- current_data()
    title <- d$occupation_titles[[soc]] %||% ""
    desc <- d$occupation_descriptions[[soc]] %||% "(No O*NET occupation description available.)"
    jz <- d$job_zones[[soc]] %||% NA
    tagList(
      h5(paste0("Evidence Detail — ", soc, " (", title, ") | Job Zone: ", ifelse(is.na(jz), "N/A", jz))),
      div(class = "card card-body bg-light py-2 px-3 mb-2 small", tags$strong("O*NET Occupation Description: "), desc),
      checkboxInput("evidence_show_all", "Show all judged tasks (including non-positive labels)", value = FALSE),
      DTOutput("evidence_table")
    )
  })

  output$evidence_table <- renderDT({
    soc <- selected_soc()
    req(soc)
    d <- current_data()
    ev <- d$evidence[d$evidence$onetsoc_code == soc, , drop = FALSE]
    if (!isTRUE(input$evidence_show_all)) {
      ev <- ev[ev$validated_classification %in% c("direct", "partial"), , drop = FALSE]
    }
    if (nrow(ev) == 0) {
      return(datatable(data.frame(Message = "No matching tasks under current filter."), options = list(dom = "t"), rownames = FALSE))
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
      Status = df$status,
      `Weighted Cov (%)` = df$weighted_coverage_pct,
      Positives = df$positives,
      `Stable Positives` = df$stable_positives,
      `Audit State` = df$audit_state,
      Flags = df$flags,
      `Retrieval Ranks` = df$retrieval_rank_summary,
      Evidence = ifelse(
        df$status == "judged",
        sprintf('<button type="button" class="btn btn-xs btn-outline-primary" onclick="Shiny.setInputValue(\'checked_socs_open\', \'%s\', {priority: \'event\'}); document.querySelector(\'a[data-value=Suggestions]\').click();">View Evidence</button>',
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

  output$retrieval_only_table <- renderDT({
    d <- current_data()
    df <- d$retrieval_only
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
    hashes <- d$source_sha256s
    hash_items <- lapply(names(hashes), function(nm) {
      tags$li(tags$code(nm), ": ", tags$code(hashes[[nm]]))
    })
    tagList(
      div(
        class = "alert alert-secondary",
        "Coverage measures how much of an occupation's O*NET Core Tasks the pooled catalog program learning outcomes document. Zero means not documented in these outcomes, not that the program is unaligned. Suggestions are for analyst review; alignment decisions are made by COE staff."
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
    filename = function() paste0("suggested_socs_", input$top_slug, ".csv"),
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
  active_proc_mode <- reactiveVal(NULL)  # "estimate" or "run"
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

  output$run_top_meta_ui <- renderUI({
    row <- selected_avail_row()
    if (nrow(row) == 0) return(NULL)
    cannot_run <- as.integer(row$n_programs_with_plos[1]) == 0L
    tagList(
      div(
        class = "card card-body bg-light py-2 px-3 mb-2 small",
        HTML(sprintf(
          "<b>%s — %s</b><br>Active COCI: %d | Programs w/ PLOs: <b>%d</b> | Unique PLOs: <b>%d</b> | Colleges: <b>%d</b> | Pool gate: <code>%s</code> | Already run: <b>%s</b>",
          row$top_code[1], row$top_title[1], row$n_active_programs[1],
          row$n_programs_with_plos[1], row$n_unique_plos[1], row$n_colleges[1],
          row$pool_gate[1], row$already_run[1]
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
      st <- tryCatch(jsonlite::fromJSON(st_path, simplifyVector = TRUE), error = function(e) NULL)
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
        } else if (identical(st$state, "done")) {
          reload_app_data(select_slug = slug)
        }
      } else {
        # Non-zero exit (or missing status): show failure in Estimate & Run Status panel
        # If pipeline_log.txt didn't get updated on this error, still surface tail if it exists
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
      div(class = "text-muted small", "Click 'Estimate' to run dry-run stages 1–3 before starting a paid run.")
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
          div(class = "alert alert-warning py-1 px-2 mt-1 small", "Thin or knowledge-worded PLO pool — suggestions rest on very little documented evidence.")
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
          actionLink("open_new_top_suggestions", "Open Suggestions for this TOP",
                     onclick = "document.querySelector('a[data-value=Suggestions]').click();")
        )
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
