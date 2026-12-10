#!/usr/bin/env Rscript
# Test runner for app/tests/testthat/

suppressPackageStartupMessages({
  library(shiny)
  library(bslib)
  library(DT)
  library(dplyr)
  library(jsonlite)
  library(readr)
  library(stringr)
  library(testthat)
})

args <- commandArgs(trailingOnly = FALSE)
file_arg <- grep("^--file=", args, value = TRUE)
app_dir <- if (length(file_arg) > 0) {
  dirname(normalizePath(sub("^--file=", "", file_arg[1]), winslash = "/"))
} else {
  normalizePath(".", winslash = "/")
}

setwd(app_dir)
REPO_ROOT <- normalizePath("..", winslash = "/")
APP_DIR <- app_dir
APP_DATA_DIR <- file.path(REPO_ROOT, "app_data")

source(file.path(APP_DIR, "R", "helpers.R"), local = FALSE)

# Parse app.R syntax without launching
invisible(parse(file = file.path(APP_DIR, "app.R")))

res <- testthat::test_dir(
  file.path(APP_DIR, "tests", "testthat"),
  env = globalenv(),
  load_package = "none",
  stop_on_failure = TRUE
)
cat(sprintf("Passed %d test assertions across %d test cases (0 failures).\n", sum(as.data.frame(res)$passed), nrow(as.data.frame(res))))
