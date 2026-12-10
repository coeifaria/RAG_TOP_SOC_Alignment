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

ui <- page_navbar(
  title = "TOP-to-SOC Alignment Suggestions (Read-Only)",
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
    div(
      class = "container-fluid py-2",
      h5("Matched COE LMA Reports Across All Regions"),
      DTOutput("other_regions_table"),
      hr(),
      h5("SOC Frequency Across Matched Reports"),
      DTOutput("other_regions_freq_table")
    )
  ),
  nav_panel(
    title = "About",
    div(
      class = "container-fluid py-2",
      uiOutput("about_ui")
    )
  )
)

server <- function(input, output, session) {
  current_data <- reactive({
    req(input$top_slug)
    APP_DATA_BY_SLUG[[input$top_slug]]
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
}

shinyApp(ui, server)
