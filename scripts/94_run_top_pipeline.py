#!/usr/bin/env python
"""On-demand TOP Pipeline Wrapper (Items A / 94).

Stages (in order, calling existing 88_top_soc_experiment_v2.py & app/build_app_data.R):
  1 preflight   — count Active COCI programs, programs with PLOs, raw/unique PLOs,
                  colleges, pool_gate. Exits 2 ("no_plos") if 0 programs with PLOs.
  2 retrieval   — 88 embed + panel selection (title-blind, raw-PLO queries, task_best_im + RRF,
                  TOP-specific controls). (NOTE: embeds new PLO queries if --execute; in --dry-run
                  only checks cache or prints query embedding cost without calling API!)
  3 estimate    — 88 dry-run cost estimate for draw 1 + draw 2. If est > --max-cost:
                  exit 3 ("over_cost_cap"), zero paid calls.
  4 judge       — 88 --execute (V1V2 validator, T=0.0).
  5 draw2       — 88 --reliability-v2 --execute (salt "draw2v2|top_<code>|<soc>", T=0.3).
  6 suggest     — regenerate suggested_socs.csv & suggested_socs_retrieval_only.csv
                  (Item 3.10 definitions, source_run = v2_title_blind, stable_positives from draw 2).
  7 app_data    — Rscript app/build_app_data.R --top <TOP>.

Wait on Stage 2 during --dry-run:
  Prompt rule: "--dry-run runs stages 1–3 only." and Test rule:
  "--dry-run on a not-yet-run TOP makes zero paid calls (ledger row count unchanged) and writes a cost estimate".
  So when --dry-run is passed, Stage 2 does NOT make paid query embedding API calls; instead it computes
  the embedding query token/cost estimate (or uses cached vectors if already present) and estimates
  Draw 1 + Draw 2 judge cost across the panel (or exact panel if cached, else estimated panel size ~17 SOCs
  * avg tasks), writing the full cost breakdown into pipeline_status.json and stdout!

Also supports `--availability-only` to scan all 249 Active COCI TOP codes and write
`app_data/top_availability.rds` (via Rscript helper) + `outputs/top_availability.json`.

Exit codes:
  0  success / already_complete
  1  unexpected error / stage failure
  2  no_plos (0 programs with PLOs)
  3  over_cost_cap (estimate > --max-cost)
  4  locked (another live PID holds outputs/.run_top.lock)
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import csv
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import aoc_validation_v2 as v2  # noqa: E402
import openrouter_client as orc  # noqa: E402

DEFAULT_LOCK_PATH = ROOT / "outputs" / ".run_top.lock"
LEDGER_PATH = ROOT / "cache" / "api_usage.jsonl"


def get_lock_path() -> Path:
    override = os.environ.get("RUN_TOP_LOCK_PATH", "").strip()
    if override:
        return Path(override)
    return DEFAULT_LOCK_PATH

_M88 = None


def get_m88():
    global _M88
    if _M88 is None:
        spec = importlib.util.spec_from_file_location("m88", SCRIPTS / "88_top_soc_experiment_v2.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _M88 = mod
    return _M88


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def find_rscript() -> str:
    found = shutil.which("Rscript")
    if found:
        return found
    for cand in (
        r"C:\Users\if001\AppData\Local\Programs\R\R-4.5.1\bin\Rscript.exe",
        r"C:\Program Files\R\R-4.5.1\bin\Rscript.exe",
    ):
        if Path(cand).is_file():
            return cand
    raise FileNotFoundError("Cannot find Rscript executable in PATH or standard R-4.5.1 path")


def is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not h:
                return False
            try:
                code = ctypes.c_ulong()
                ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
                return bool(ok and code.value == STILL_ACTIVE)
            finally:
                ctypes.windll.kernel32.CloseHandle(h)
        except Exception:
            return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def ledger_spend_for_top(slug: str) -> float:
    if not LEDGER_PATH.is_file():
        return 0.0
    tags = {f"top_{slug}_v2", f"top_{slug}_v2_rel_draw2"}
    total = 0.0
    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("run") in tags:
            total += float(d.get("cost_usd") or 0.0)
    return round(total, 6)


class PipelineLogger:
    def __init__(self, log_path: Path):
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, msg: str) -> None:
        line = f"[{utc_now()}] {msg}"
        print(line, flush=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def write_status(status_path: Path, data: dict) -> None:
    status_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = status_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, status_path)


def get_process_cmdline(pid: int) -> str | None:
    """Return process command line for a running PID, or None if unreadable."""
    if pid <= 0:
        return None
    if os.name == "nt":
        try:
            import ctypes

            class UNICODE_STRING(ctypes.Structure):
                _fields_ = [
                    ("Length", ctypes.c_ushort),
                    ("MaximumLength", ctypes.c_ushort),
                    ("Buffer", ctypes.c_void_p),
                ]

            ntdll = ctypes.windll.ntdll
            k32 = ctypes.windll.kernel32
            PROCESS_QUERY_INFORMATION = 0x0400
            PROCESS_VM_READ = 0x0010
            h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, int(pid))
            if h:
                try:
                    pbi = (ctypes.c_void_p * 6)()
                    ret_len = ctypes.c_ulong()
                    status = ntdll.NtQueryInformationProcess(h, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), ctypes.byref(ret_len))
                    if status == 0 and pbi[1]:
                        peb_addr = pbi[1]
                        proc_params_ptr = ctypes.c_void_p()
                        read = ctypes.c_size_t()
                        if k32.ReadProcessMemory(
                            h, ctypes.c_void_p(peb_addr + 0x20), ctypes.byref(proc_params_ptr), ctypes.sizeof(proc_params_ptr), ctypes.byref(read)
                        ) and proc_params_ptr.value:
                            us = UNICODE_STRING()
                            if k32.ReadProcessMemory(
                                h, ctypes.c_void_p(proc_params_ptr.value + 0x70), ctypes.byref(us), ctypes.sizeof(us), ctypes.byref(read)
                            ) and us.Length > 0 and us.Buffer:
                                buf = (ctypes.c_wchar * (us.Length // 2))()
                                if k32.ReadProcessMemory(h, ctypes.c_void_p(us.Buffer), ctypes.byref(buf), us.Length, ctypes.byref(read)):
                                    return buf.value
                finally:
                    k32.CloseHandle(h)
        except Exception:
            pass
        # PowerShell CIM fallback
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine"],
                text=True,
                timeout=8,
                stderr=subprocess.DEVNULL,
            ).strip()
            return out if out else None
        except Exception:
            return None
    else:
        proc_cmd = Path(f"/proc/{int(pid)}/cmdline")
        if proc_cmd.is_file():
            try:
                raw = proc_cmd.read_bytes()
                return raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
            except Exception:
                return None
        try:
            out = subprocess.check_output(["ps", "-p", str(int(pid)), "-o", "args="], text=True, timeout=5).strip()
            return out if out else None
        except Exception:
            return None


def _is_valid_iso_timestamp(val: object) -> bool:
    if not isinstance(val, str) or not val.strip():
        return False
    s = val.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        datetime.fromisoformat(s)
        return True
    except Exception:
        return False


def validate_lock_file(lock_path: Path) -> tuple[bool, str, dict]:
    """Validate an existing lock file.

    Returns (is_live, reason, parsed_info).
    A lock is live ONLY if all hold:
      1) valid JSON dict with top_code (non-empty str), pid (int > 0), and started (ISO timestamp)
      2) PID is running
      3) process command line contains '94_run_top_pipeline.py'
    Otherwise returns (False, reason, parsed_info) with reason in
      {'bad_schema', 'dead_pid', 'pid_not_pipeline'}.
    """
    try:
        raw = lock_path.read_text(encoding="utf-8")
        info = json.loads(raw)
    except Exception:
        return False, "bad_schema", {}

    if not isinstance(info, dict):
        return False, "bad_schema", {}

    top_code = info.get("top_code")
    pid_raw = info.get("pid")
    # Support 'started' (canonical) and reject missing/non-ISO
    started = info.get("started")
    if (
        not isinstance(top_code, str)
        or not top_code.strip()
        or isinstance(pid_raw, bool)
        or not isinstance(pid_raw, int)
        or pid_raw <= 0
        or not _is_valid_iso_timestamp(started)
    ):
        return False, "bad_schema", info

    if not is_pid_alive(pid_raw):
        return False, "dead_pid", info

    cmdline = get_process_cmdline(pid_raw)
    if cmdline is None or "94_run_top_pipeline.py" not in cmdline:
        return False, "pid_not_pipeline", info

    return True, "live", info


def acquire_lock(top_code: str, log_fn=None) -> tuple[bool, dict]:
    lock_path = get_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.is_file():
        is_live, reason, info = validate_lock_file(lock_path)
        if is_live:
            if log_fn:
                log_fn(
                    f"LOCKED: live PID {info.get('pid')} holds {lock_path} "
                    f"(top={info.get('top_code')}, started={info.get('started')})"
                )
            return False, info
        if log_fn:
            log_fn(
                f"Cleared stale lock {lock_path} (reason={reason}, "
                f"pid={info.get('pid')}, previous top={info.get('top_code')})"
            )
        lock_path.unlink(missing_ok=True)

    payload = {
        "top_code": top_code,
        "pid": os.getpid(),
        "started": utc_now(),
        "host": socket.gethostname(),
    }
    lock_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return True, payload


def release_lock() -> None:
    lock_path = get_lock_path()
    try:
        if lock_path.is_file():
            info = json.loads(lock_path.read_text(encoding="utf-8"))
            if isinstance(info, dict) and info.get("pid") == os.getpid():
                lock_path.unlink(missing_ok=True)
    except Exception:
        pass


def compute_pool_gate(unique_plos: list[dict], min_unique: int = 20, max_kv_frac: float = 0.50) -> tuple[str, float, int]:
    n_u = len(unique_plos)
    n_kv = sum(1 for u in unique_plos if v2.KNOWLEDGE_VERB_RE.match(u.get("text") or ""))
    kv_share = (n_kv / n_u) if n_u > 0 else 0.0
    gate = "not_evaluable" if (n_u < min_unique or kv_share > max_kv_frac) else "evaluable"
    return gate, round(kv_share, 4), n_kv


def build_availability(out_rds_dir: Path | None = None) -> list[dict]:
    """Scan all Active COCI TOP codes across the 4 catalog roots and write app_data/top_availability.rds."""
    m88 = get_m88()
    coci_all = m88.rd_csv(m88.COCI_CSV)
    coci_active_rows = [r for r in coci_all if r.get("STATUS") == "Active"]

    top_to_coci: dict[str, dict[tuple[str, str], dict]] = collections.defaultdict(dict)
    top_titles_raw: dict[str, list[str]] = collections.defaultdict(list)
    for r in coci_active_rows:
        tc_raw = (r.get("TOP CODE") or "").strip()
        m = re.match(r"^(\d{4}\.\d{2})\*?\s*(.*)$", tc_raw)
        if not m:
            continue
        tc = m.group(1)
        title = m.group(2).strip()
        if title:
            top_titles_raw[tc].append(title)
        top_to_coci[tc][(r["COLLEGE"], r["CONTROL NUMBER"])] = r

    # Preload catalog outcomes & programs once so scanning 249 TOPs takes <1s
    catalog_progs = []
    seen_pks = set()
    for src_name, base in m88.CATALOG_ROOTS:
        if not base.is_dir():
            continue
        for col_dir in sorted(os.listdir(base)):
            cp = base / col_dir
            if not cp.is_dir():
                continue
            pp = cp / "programs.csv"
            op = cp / "outcomes.csv"
            if not (pp.is_file() and op.is_file()):
                continue
            progs = m88.rd_csv(pp)
            outs = m88.rd_csv(op)
            by_pk = collections.defaultdict(list)
            for o in outs:
                txt = m88.norm_ws(o.get("text", ""))
                if txt:
                    by_pk[o["program_key"]].append(txt)
            for p in progs:
                pk = p["program_key"]
                if (col_dir, pk) in seen_pks:
                    continue
                seen_pks.add((col_dir, pk))
                col_name = p.get("coci_college_name", "")
                raw_cns = (p.get("coci_control_number") or "").strip()
                cns = [x.strip() for x in raw_cns.split(";") if x.strip()]
                plos = by_pk.get(pk, [])
                catalog_progs.append((col_name, cns, plos))

    rows = []
    for tc in sorted(top_to_coci.keys()):
        coci_map = top_to_coci[tc]
        title = collections.Counter(top_titles_raw[tc]).most_common(1)[0][0] if top_titles_raw[tc] else f"TOP {tc}"
        n_active = len(coci_map)
        prog_count = 0
        colleges = set()
        unique_texts = collections.OrderedDict()
        for col_name, cns, plos in catalog_progs:
            if not plos:
                continue
            if any((col_name, cn) in coci_map for cn in cns):
                prog_count += 1
                colleges.add(col_name)
                for txt in plos:
                    k = txt.lower()
                    if k not in unique_texts:
                        unique_texts[k] = txt
        u_plos = [{"text": t} for t in unique_texts.values()]
        gate, kv_share, n_kv = compute_pool_gate(u_plos)
        slug = tc.replace(".", "_")
        already_run = "Y" if (ROOT / "outputs" / f"run_top_{slug}_v2" / "suggested_socs.csv").is_file() else "N"
        rows.append({
            "top_code": tc,
            "slug": slug,
            "top_title": title,
            "n_active_programs": n_active,
            "n_programs_with_plos": prog_count,
            "n_unique_plos": len(u_plos),
            "n_colleges": len(colleges),
            "n_knowledge_verb_plos": n_kv,
            "knowledge_verb_share": kv_share,
            "pool_gate": gate,
            "already_run": already_run,
        })

    out_dir = out_rds_dir or (ROOT / "app_data")
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_tmp = out_dir / ".top_availability_tmp.csv"
    m88.wr_csv(csv_tmp, rows)
    rds_path = out_dir / "top_availability.rds"
    rscript = find_rscript()
    r_code = (
        f'df <- readr::read_csv("{csv_tmp.as_posix()}", '
        'col_types = readr::cols(top_code="c", slug="c", top_title="c", '
        'n_active_programs="i", n_programs_with_plos="i", n_unique_plos="i", '
        'n_colleges="i", n_knowledge_verb_plos="i", knowledge_verb_share="d", '
        'pool_gate="c", already_run="c"), show_col_types = FALSE); '
        f'saveRDS(as.data.frame(df), "{rds_path.as_posix()}")'
    )
    subprocess.run([rscript, "-e", r_code], check=True)
    csv_tmp.unlink(missing_ok=True)
    print(f"Wrote {rds_path} ({len(rows)} TOP codes; {sum(1 for r in rows if r['n_programs_with_plos'] >= 1)} with >=1 program with PLOs)")
    return rows


def compute_observed_cost_rates(exclude_slugs: set[str] | None = None) -> dict:
    """Compute observed median cost per judged task for Draw 1 (top_*_v2) and Draw 2 (*_rel_draw2)
    plus observed retry-call rate from cache/api_usage.jsonl over completed runs."""
    excl = set(exclude_slugs or set())
    if not LEDGER_PATH.is_file():
        return {
            "source": "fallback_empty_ledger",
            "completed_slugs": [],
            "excluded_slugs": sorted(excl),
            "n_draw1_socs": 0,
            "n_draw2_socs": 0,
            "draw1_median_per_task_usd": 0.000311,
            "draw2_median_per_task_usd": 0.000275,
            "retry_call_rate": 0.20,
            "n_retries": 0,
            "n_calls": 0,
        }

    ledger_rows = []
    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            ledger_rows.append(json.loads(line))
        except Exception:
            continue

    by_run = collections.defaultdict(list)
    for r in ledger_rows:
        by_run[r.get("run", "")].append(r)

    # Identify completed v2 TOP runs on disk
    outputs_dir = ROOT / "outputs"
    completed_slugs = []
    for d in sorted(outputs_dir.glob("run_top_*_v2")):
        if not d.is_dir():
            continue
        sl = d.name[len("run_top_"):-len("_v2")]
        if sl in excl:
            continue
        if (d / "structured_alignment_scores.csv").is_file() and (d / "reliability_v2_summary.csv").is_file():
            completed_slugs.append(sl)

    d1_rates = []
    d2_rates = []
    n_retries = 0
    n_calls = 0

    for sl in completed_slugs:
        sc_path = outputs_dir / f"run_top_{sl}_v2" / "structured_alignment_scores.csv"
        with sc_path.open(encoding="utf-8-sig", newline="") as fh:
            tasks_by_soc = {r["onetsoc_code"]: int(r["n_tasks"]) for r in csv.DictReader(fh) if int(r.get("n_tasks") or 0) > 0}
        # Include any failed SOCs from reliability_v2_summary or judged_soc_panel if needed; tasks_by_soc covers judged SOCs
        for r in by_run.get(f"top_{sl}_v2", []):
            soc = r.get("soc", "")
            if soc not in tasks_by_soc:
                continue
            n_calls += 1
            att = int(r.get("attempt") or 0)
            if att > 0:
                n_retries += 1
            if att == 0:
                d1_rates.append(float(r.get("cost_usd") or 0.0) / tasks_by_soc[soc])

        for r in by_run.get(f"top_{sl}_v2_rel_draw2", []):
            soc = r.get("soc", "")
            if soc not in tasks_by_soc:
                continue
            n_calls += 1
            att = int(r.get("attempt") or 0)
            if att > 0:
                n_retries += 1
            if att == 0:
                d2_rates.append(float(r.get("cost_usd") or 0.0) / tasks_by_soc[soc])

    med1 = statistics.median(d1_rates) if d1_rates else 0.000311
    med2 = statistics.median(d2_rates) if d2_rates else 0.000275
    retry_rate = (n_retries / n_calls) if n_calls > 0 else 0.20

    return {
        "source": "observed_ledger_medians",
        "completed_slugs": completed_slugs,
        "excluded_slugs": sorted(excl),
        "n_draw1_socs": len(d1_rates),
        "n_draw2_socs": len(d2_rates),
        "draw1_median_per_task_usd": round(med1, 8),
        "draw2_median_per_task_usd": round(med2, 8),
        "retry_call_rate": round(retry_rate, 6),
        "n_retries": n_retries,
        "n_calls": n_calls,
    }


def estimate_top_cost(
    top_data: dict,
    slug: str,
    outdir: Path,
    m88,
    budget: orc.Budget,
    exclude_slugs: set[str] | None = None,
) -> dict:
    """Zero-API cost estimate across Stages 2-5 using observed ledger medians + retry rate."""
    queries = m88.build_queries(top_data, "raw")
    keys, vecs, _ = m88.load_embedding_cache_ro(m88.EMBEDDING_MODEL)
    key_row = {k: i for i, k in enumerate(keys)}
    local_q = {}
    qcache_path = outdir / "query_embeddings_cache.json"
    if qcache_path.is_file():
        local_q.update(json.loads(qcache_path.read_text(encoding="utf-8")))
    legacy_qcache = ROOT / "outputs" / f"run_top_{slug}" / "query_embeddings_cache.json"
    if legacy_qcache.is_file():
        local_q.update(json.loads(legacy_qcache.read_text(encoding="utf-8")))

    missing_q = [q["text"] for q in queries if orc.text_key(m88.EMBEDDING_MODEL, q["text"]) not in key_row and orc.text_key(m88.EMBEDDING_MODEL, q["text"]) not in local_q]
    emb_tok = sum(orc._estimate_tokens(t) for t in missing_q)
    emb_cost = emb_tok / 1e6 * orc.price_for(m88.EMBEDDING_MODEL, "input")

    panel_path = outdir / "judged_soc_panel.csv"
    tasks = m88.load_eligible_tasks()
    tasks_by_soc = collections.defaultdict(list)
    for t in tasks:
        tasks_by_soc[t["soc"]].append(t)

    conn = sqlite3.connect(m88.ONET_SQLITE)
    titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
    conn.close()

    cw_soc6_list, _ = m88.load_crosswalk_soc6(top_data["top_code"])

    if panel_path.is_file():
        panel = m88.rd_csv(panel_path)
        panel_socs = [p["onetsoc_code"] for p in panel]
        panel_exact = True
    elif not missing_q:
        Q, D_task, tasks_loaded, _, _ = m88.ensure_query_vectors(queries, top_data["top_code"], outdir, budget, execute=False)
        hub_rows = m88.compute_hub_tasks(tasks_loaded, D_task, 0.90, 5)
        soc_rankings, _, _ = m88.compute_retrieval_rankings(Q, D_task, tasks_loaded, queries, hub_rows, titles)
        lma_bench = m88.load_lma_benchmark(top_data["top_code"])
        controls, _ = m88.resolve_controls(soc_rankings, lma_bench)
        panel = m88.select_judged_panel_v2(
            soc_rankings, 8, lma_bench, controls=controls, include_lma_in_panel=True, crosswalk_soc6=cw_soc6_list
        )
        panel_socs = [p["onetsoc_code"] for p in panel]
        panel_exact = True
    else:
        # Uncached new TOP: include known crosswalk detailed codes (via soc2018_to_onet) + representative 15 SOCs
        soc2onet_map = m88.load_soc2018_to_onet()
        cw_dets = []
        for s6 in cw_soc6_list:
            cands = sorted(o8 for o8 in soc2onet_map.get(s6, []) if o8 in tasks_by_soc)
            cw_dets.extend(cands[:6])
        other_socs = [s for s in sorted(tasks_by_soc.keys()) if s not in cw_dets][:15]
        panel_socs = cw_dets + other_socs
        panel_exact = False

    if panel_exact:
        total_tasks = sum(len(tasks_by_soc[s]) for s in panel_socs)
    else:
        avg_tasks_per_soc = len(tasks) / max(1, len(tasks_by_soc))
        total_tasks = round(avg_tasks_per_soc * len(panel_socs))

    rates = compute_observed_cost_rates(exclude_slugs=exclude_slugs)
    mult = 1.0 + rates["retry_call_rate"]
    draw1_cost = total_tasks * rates["draw1_median_per_task_usd"] * mult
    draw2_cost = total_tasks * rates["draw2_median_per_task_usd"] * mult
    total_est = emb_cost + draw1_cost + draw2_cost
    return {
        "n_queries_to_embed": len(missing_q),
        "embedding_est_usd": round(emb_cost, 6),
        "panel_size": len(panel_socs),
        "panel_exact": panel_exact,
        "estimated_tasks": total_tasks,
        "draw1_est_usd": round(draw1_cost, 6),
        "draw2_est_usd": round(draw2_cost, 6),
        "total_est_usd": round(total_est, 6),
        "estimator_inputs": rates,
    }


def run_pipeline(
    top_code: str,
    dry_run: bool = False,
    max_cost: float = 1.00,
    force_rerun: bool = False,
    workers: int = 8,
) -> int:
    m88 = get_m88()
    slug = top_code.replace(".", "_")
    outdir = ROOT / "outputs" / f"run_top_{slug}_v2"
    outdir.mkdir(parents=True, exist_ok=True)
    status_path = outdir / "pipeline_status.json"
    log_path = outdir / "pipeline_log.txt"
    logger = PipelineLogger(log_path)

    # Check idempotence BEFORE taking lock or doing paid work
    # Note: a prior --dry-run (or --force-rerun --dry-run) leaves state="dry_run_ok", NOT "done",
    # so only treat as already_complete if pipeline_status.json is "done" OR (no pipeline_status.json exists yet AND v2 outputs exist).
    # Wait: if someone ran `--force-rerun --dry-run` on an already-complete TOP, don't overwrite a "done" status with "dry_run_ok"!
    has_completed_outputs = (outdir / "suggested_socs.csv").is_file() and (outdir / "reliability_v2_summary.csv").is_file()
    if not force_rerun:
        if status_path.is_file():
            try:
                prev = json.loads(status_path.read_text(encoding="utf-8"))
                if prev.get("state") in ("done", "done_with_failures") and has_completed_outputs:
                    logger.log(f"already_complete: TOP {top_code} pipeline_status.json already state={prev.get('state')!r} (use --force-rerun to rerun)")
                    return 0
            except Exception:
                pass
        if has_completed_outputs:
            td_existing = m88.extract_top_programs_and_plos(top_code)
            gate_ex, kv_ex, n_kv_ex = compute_pool_gate(td_existing["unique_plos"])
            done_status = {
                "top": top_code,
                "slug": slug,
                "stage": "app_data",
                "state": "done",
                "status": "already_complete",
                "started_at": utc_now(),
                "finished_at": utc_now(),
                "spend_usd": ledger_spend_for_top(slug),
                "last_error": "",
                "preflight": {
                    "coci_active_count": td_existing["coci_active_count"],
                    "programs_with_plos": len(td_existing["programs"]),
                    "colleges": len({p["college"] for p in td_existing["programs"]}),
                    "raw_plos": len(td_existing["raw_plos"]),
                    "unique_plos": len(td_existing["unique_plos"]),
                    "knowledge_verb_share": kv_ex,
                    "pool_gate": gate_ex,
                },
            }
            write_status(status_path, done_status)
            logger.log(f"already_complete: TOP {top_code} outputs already complete on disk (use --force-rerun to rerun)")
            return 0

    acquired, lock_info = acquire_lock(top_code, logger.log)
    if not acquired:
        # Record locked info in status_path ONLY when status_path does not exist yet
        # (never overwrite an existing completed or running status file).
        lock_msg = (
            f"Another run is active: TOP {lock_info.get('top_code', '?')}, "
            f"PID {lock_info.get('pid', '?')}, started {lock_info.get('started', '?')}"
        )
        if not status_path.is_file():
            write_status(status_path, {
                "top": top_code,
                "slug": slug,
                "stage": "lock",
                "state": "failed",
                "status": "locked",
                "started_at": utc_now(),
                "finished_at": utc_now(),
                "spend_usd": ledger_spend_for_top(slug),
                "last_error": lock_msg,
                "lock_holder": lock_info,
            })
        return 4

    started_at = utc_now()
    prev_was_done = (
        force_rerun and dry_run and (outdir / "suggested_socs.csv").is_file() and (outdir / "reliability_v2_summary.csv").is_file()
    )
    prev_retry_counts = {}
    if status_path.is_file():
        try:
            _prev_st = json.loads(status_path.read_text(encoding="utf-8"))
            prev_retry_counts = dict(_prev_st.get("retry_counts_by_soc") or {})
        except Exception:
            prev_retry_counts = {}
    status_obj = {
        "top": top_code,
        "slug": slug,
        "stage": "preflight",
        "state": "running",
        "status": "running",
        "started_at": started_at,
        "finished_at": "",
        "spend_usd": ledger_spend_for_top(slug),
        "last_error": "",
        "stage_timings_s": {},
        "retry_counts_by_soc": prev_retry_counts,
    }
    if not prev_was_done:
        write_status(status_path, status_obj)

    def safe_write_status():
        if not prev_was_done:
            write_status(status_path, status_obj)

    try:
        if not m88.CROSSWALK_TOP_SOC_CSV.is_file():
            raise FileNotFoundError(
                f"Missing crosswalk CSV {m88.CROSSWALK_TOP_SOC_CSV}. Run `Rscript app/prepare_crosswalk.R` first."
            )
        orc.init_credentials(str(ROOT))
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        budget = orc.Budget(str(LEDGER_PATH), cfg["budget"]["max_run_cost_usd"])

        # ---------------- Stage 1: preflight ----------------
        t_s = time.time()
        logger.log(f"Stage 1/7 preflight: TOP {top_code}")
        top_data = m88.extract_top_programs_and_plos(top_code)
        n_progs = len(top_data["programs"])
        n_cols = len({p["college"] for p in top_data["programs"]})
        n_raw = len(top_data["raw_plos"])
        n_uniq = len(top_data["unique_plos"])
        gate, kv_share, n_kv = compute_pool_gate(top_data["unique_plos"])
        preflight_info = {
            "top_title": top_data["top_title"],
            "coci_active_count": top_data["coci_active_count"],
            "programs_with_plos": n_progs,
            "colleges": n_cols,
            "raw_plos": n_raw,
            "unique_plos": n_uniq,
            "n_knowledge_verb_plos": n_kv,
            "knowledge_verb_share": kv_share,
            "pool_gate": gate,
        }
        status_obj["preflight"] = preflight_info
        status_obj["stage_timings_s"]["preflight"] = round(time.time() - t_s, 3)

        if n_progs == 0:
            status_obj.update({
                "state": "failed",
                "status": "no_plos",
                "finished_at": utc_now(),
                "last_error": f"TOP {top_code} has 0 Active COCI programs with PLOs across the 4 catalog roots",
            })
            write_status(status_path, status_obj)
            logger.log(f"NO_PLOS: TOP {top_code} has 0 programs with PLOs (exit 2)")
            return 2

        safe_write_status()
        logger.log(
            f"  preflight OK: {top_data['top_title']} | active={top_data['coci_active_count']} | "
            f"progs_with_plos={n_progs} | colleges={n_cols} | unique_plos={n_uniq} | pool_gate={gate}"
        )

        # ---------------- Stage 2 & 3 (Dry-Run vs Execute) ----------------
        if dry_run:
            t_s = time.time()
            status_obj["stage"] = "retrieval"
            safe_write_status()
            logger.log("Stage 2/7 retrieval (dry-run: checking embedding cache without paid calls)")
            status_obj["stage_timings_s"]["retrieval"] = round(time.time() - t_s, 3)

            t_s = time.time()
            status_obj["stage"] = "estimate"
            est = estimate_top_cost(top_data, slug, outdir, m88, budget)
            status_obj["estimate"] = est
            status_obj["stage_timings_s"]["estimate"] = round(time.time() - t_s, 3)
            logger.log(
                f"Stage 3/7 estimate: panel={est['panel_size']} SOCs (exact={est['panel_exact']}), "
                f"tasks={est['estimated_tasks']}, emb=${est['embedding_est_usd']:.5f}, "
                f"draw1=${est['draw1_est_usd']:.4f}, draw2=${est['draw2_est_usd']:.4f}, "
                f"total=${est['total_est_usd']:.4f} (cap=${max_cost:.2f})"
            )
            if est["total_est_usd"] > max_cost:
                status_obj.update({
                    "state": "failed",
                    "status": "over_cost_cap",
                    "finished_at": utc_now(),
                    "spend_usd": ledger_spend_for_top(slug),
                    "last_error": f"Estimated cost ${est['total_est_usd']:.4f} exceeds max-cost ${max_cost:.2f}",
                })
                safe_write_status()
                logger.log("OVER_COST_CAP (exit 3)")
                return 3

            status_obj.update({
                "state": "dry_run_ok",
                "status": "dry_run_ok",
                "finished_at": utc_now(),
                "spend_usd": ledger_spend_for_top(slug),
            })
            if not (
                force_rerun
                and (outdir / "suggested_socs.csv").is_file()
                and (outdir / "reliability_v2_summary.csv").is_file()
            ):
                write_status(status_path, status_obj)
            return 0

        # Pre-check cost cap before ANY paid embedding/judging call
        est_pre = estimate_top_cost(top_data, slug, outdir, m88, budget)
        status_obj["estimate"] = est_pre
        if est_pre["total_est_usd"] > max_cost:
            status_obj.update({
                "stage": "estimate",
                "state": "failed",
                "status": "over_cost_cap",
                "finished_at": utc_now(),
                "spend_usd": ledger_spend_for_top(slug),
                "last_error": f"Estimated cost ${est_pre['total_est_usd']:.4f} exceeds max-cost ${max_cost:.2f}",
            })
            write_status(status_path, status_obj)
            logger.log("OVER_COST_CAP before Stage 2 (exit 3)")
            return 3

        # ---------------- Stage 2: retrieval (88 embed + panel) ----------------
        t_s = time.time()
        status_obj["stage"] = "retrieval"
        write_status(status_path, status_obj)
        logger.log(f"Stage 2/7 retrieval: embedding raw-PLO queries + building panel for {top_code}")

        m88.wr_csv(outdir / "top_programs.csv", top_data["programs"])
        m88.wr_csv(outdir / "top_unique_plos.csv", top_data["unique_plos"])
        m88.wr_csv(outdir / "top_plo_provenance.csv", top_data["plo_provenance"])
        m88.wr_csv(outdir / "top_missing_coci_programs.csv", top_data["missing_coci"])

        lma_bench = m88.load_lma_benchmark(top_code)
        queries = m88.build_queries(top_data, "raw")
        Q, D_task, tasks, _, _ = m88.ensure_query_vectors(queries, top_code, outdir, budget, execute=True)
        hub_rows = m88.compute_hub_tasks(tasks, D_task, 0.90, 5)
        m88.wr_csv(outdir / "hub_tasks.csv", hub_rows)
        hub_lookup = {(h["soc"], h["task_id"]): h["hub_task"] for h in hub_rows}

        conn = sqlite3.connect(m88.ONET_SQLITE)
        titles = dict(conn.execute("SELECT onetsoc_code, title FROM occupation_data"))
        conn.close()

        soc_rankings, plo_matches, _ = m88.compute_retrieval_rankings(Q, D_task, tasks, queries, hub_rows, titles)
        m88.wr_csv(outdir / "plo_task_embedding_matches.csv", plo_matches)
        m88.wr_csv(outdir / "candidate_soc_rankings.csv", soc_rankings)

        controls, control_log = m88.resolve_controls(soc_rankings, lma_bench)
        cw_soc6_list, _ = m88.load_crosswalk_soc6(top_code)
        _, no_onet_tasks = m88.map_crosswalk_to_onet_panel(cw_soc6_list, soc_rankings, max_per_soc6=6)
        panel = m88.select_judged_panel_v2(
            soc_rankings, 8, lma_bench, controls=controls, include_lma_in_panel=True, crosswalk_soc6=cw_soc6_list
        )
        m88.wr_csv(outdir / "judged_soc_panel.csv", panel)
        status_obj["stage_timings_s"]["retrieval"] = round(time.time() - t_s, 3)
        status_obj["spend_usd"] = ledger_spend_for_top(slug)
        write_status(status_path, status_obj)
        logger.log(f"  retrieval OK: panel={len(panel)} SOCs (cw_soc6={len(cw_soc6_list)}, no_onet_tasks={len(no_onet_tasks)}), controls={controls}")

        # ---------------- Stage 3: exact estimate on built panel ----------------
        t_s = time.time()
        status_obj["stage"] = "estimate"
        est_exact = estimate_top_cost(top_data, slug, outdir, m88, budget)
        status_obj["estimate"] = est_exact
        status_obj["stage_timings_s"]["estimate"] = round(time.time() - t_s, 3)
        if est_exact["total_est_usd"] > max_cost:
            status_obj.update({
                "state": "failed",
                "status": "over_cost_cap",
                "finished_at": utc_now(),
                "spend_usd": ledger_spend_for_top(slug),
                "last_error": f"Exact panel estimate ${est_exact['total_est_usd']:.4f} exceeds max-cost ${max_cost:.2f}",
            })
            write_status(status_path, status_obj)
            logger.log("OVER_COST_CAP at Stage 3 (exit 3)")
            return 3
        write_status(status_path, status_obj)

        # ---------------- Stage 4: judge (88 --execute) ----------------
        t_s = time.time()
        status_obj["stage"] = "judge"
        write_status(status_path, status_obj)
        retry_salts = m88.build_retry_salts(outdir)
        if retry_salts:
            for rs_soc, rs_suf in retry_salts.items():
                n_val = int(rs_suf.replace("|retry", ""))
                prev_retry_counts[rs_soc] = n_val
            status_obj["retry_counts_by_soc"] = prev_retry_counts
        logger.log(f"Stage 4/7 judge: judging {len(panel)} SOCs (workers={workers}, T=0.0, V1V2, retry_salts={retry_salts})")
        judgments, scores, d1_failures = m88.run_judging_v2(
            top_data, panel, tasks, controls, outdir, budget, execute=True, workers=workers, hub_lookup=hub_lookup,
            retry_salts_by_soc=retry_salts,
        )
        manifest = {
            "run_id": f"run_top_{slug}_v2",
            "top_code": top_code,
            "top_title": top_data["top_title"],
            "generated_utc": utc_now(),
            "models": {"embedding": m88.EMBEDDING_MODEL, "judge": m88.JUDGE_MODEL},
            "prompt_version": m88.PROMPT_VERSION,
            "top_code_in_judge_prompt": False,
            "top_title_in_queries": False,
            "query_template": "raw",
            "include_lma_in_panel": True,
            "controls": controls,
            "control_resolution_log": control_log,
            "prototype_thresholds": {
                "hub_cos_threshold": 0.90,
                "hub_min_other_socs": 5,
                "min_positive_gate": 2,
                "lma_min_pos": 2,
                "lma_min_cov": 0.10,
                "lma_min_unique_plos": 20,
                "lma_max_knowledge_frac": 0.50,
                "crosswalk_low_sim_rank_threshold": 100,
                "crosswalk_max_detail_per_soc6": 6,
            },
            "judged_executed": True,
        }
        (outdir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        status_obj["stage_timings_s"]["judge"] = round(time.time() - t_s, 3)
        status_obj["spend_usd"] = ledger_spend_for_top(slug)
        write_status(status_path, status_obj)
        logger.log(f"  judge OK: {len(judgments)} rows, d1_failures={len(d1_failures)}, spend=${status_obj['spend_usd']:.6f}")

        # ---------------- Stage 5 & 6: draw2 + suggest ----------------
        t_s = time.time()
        status_obj["stage"] = "draw2"
        write_status(status_path, status_obj)
        logger.log(f"Stage 5/7 draw2 + Stage 6/7 suggest: draw2v2 (T=0.3) and regenerating suggestion/crosswalk tables")
        m88.run_reliability_v2_draw2([slug], execute=True, workers=workers, budget=budget)
        dt56 = round(time.time() - t_s, 3)
        status_obj["stage_timings_s"]["draw2"] = dt56
        status_obj["stage"] = "suggest"
        status_obj["stage_timings_s"]["suggest"] = 0.0
        status_obj["spend_usd"] = ledger_spend_for_top(slug)
        write_status(status_path, status_obj)
        logger.log(f"  draw2 + suggest OK: cumulative run spend=${status_obj['spend_usd']:.6f}")

        # ---------------- Stage 7: app_data ----------------
        t_s = time.time()
        status_obj["stage"] = "app_data"
        write_status(status_path, status_obj)
        logger.log(f"Stage 7/7 app_data: rebuilding app_data/{slug}.rds and updating index.rds + top_availability.rds")
        rscript = find_rscript()
        rc_app = subprocess.run([rscript, str(ROOT / "app" / "build_app_data.R"), "--top", top_code])
        if rc_app.returncode != 0:
            logger.log(f"WARNING: build_app_data.R exited {rc_app.returncode} (continuing so pipeline_status.json updates)")
        build_availability()
        status_obj["stage_timings_s"]["app_data"] = round(time.time() - t_s, 3)

        failed_socs = list(d1_failures)
        final_state = "done_with_failures" if failed_socs else "done"
        status_obj.update({
            "stage": "app_data",
            "state": final_state,
            "status": final_state,
            "failed_socs": failed_socs,
            "finished_at": utc_now(),
            "spend_usd": ledger_spend_for_top(slug),
            "last_error": f"{len(failed_socs)} SOC(s) failed validation" if failed_socs else "",
        })
        write_status(status_path, status_obj)
        logger.log(f"DONE ({final_state}): TOP {top_code} complete, failed_socs={len(failed_socs)}, total spend=${status_obj['spend_usd']:.6f}")
        return 0

    except Exception as exc:
        status_obj.update({
            "state": "failed",
            "status": "failed",
            "finished_at": utc_now(),
            "spend_usd": ledger_spend_for_top(slug),
            "last_error": f"{type(exc).__name__}: {exc}",
        })
        write_status(status_path, status_obj)
        logger.log(f"FAILED at stage={status_obj['stage']}: {type(exc).__name__}: {exc}")
        return 1
    finally:
        release_lock()


def main() -> int:
    ap = argparse.ArgumentParser(description="On-demand v2 TOP alignment pipeline wrapper.")
    ap.add_argument("--top", default="", help="4+2 TOP code, e.g. 0956.50")
    ap.add_argument("--dry-run", action="store_true", help="Run stages 1-3 only (zero paid calls)")
    ap.add_argument("--max-cost", type=float, default=1.00, help="Cost cap USD for estimate gate (default 1.00)")
    ap.add_argument("--force-rerun", action="store_true", help="Re-run even if pipeline_status.json is done")
    ap.add_argument("--workers", type=int, default=8, help="Concurrent LLM judge workers (default 8)")
    ap.add_argument("--availability-only", action="store_true", help="Build app_data/top_availability.rds and exit")
    args = ap.parse_args()

    if args.availability_only:
        build_availability()
        return 0

    if not args.top:
        ap.error("--top is required unless --availability-only is passed")

    return run_pipeline(
        top_code=args.top.strip(),
        dry_run=bool(args.dry_run),
        max_cost=float(args.max_cost),
        force_rerun=bool(args.force_rerun),
        workers=int(args.workers),
    )


if __name__ == "__main__":
    raise SystemExit(main())
