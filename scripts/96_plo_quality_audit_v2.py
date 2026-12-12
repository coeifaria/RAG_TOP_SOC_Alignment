#!/usr/bin/env python3
"""Tightened read-only PLO quality audit v2 (pre-fix vs post-fix + MA embeddings).

Rules (compared to scripts/95_plo_quality_audit.py, which stays unchanged):
  T1 truncated_ending      -- unchanged
  T2 short_fragment        -- tightened: <= 2 words
  T3 prefix_of_source      -- unchanged
  B1 requirement_text      -- tightened: "select " and "catalog" removed
  B2 course_code           -- tightened: ignore leading numbering prefixes (PSLO/PLO/SLO n)
                              and standards/bill identifiers (NFPA \\d+, AB \\d+, SB \\d+)
  B3 heading_text          -- unchanged
  L1 overlong              -- unchanged (> 80 words)
  E1 encoding              -- unchanged
  M1 cross_program_reuse   -- informational only ("shared_across_programs"); NOT counted in flagged totals
  D1 duplicate_in_program  -- unchanged
  HY line_break_hyphen     -- NEW: \\b[a-z]{2,}- [a-z]{2,}\\b
  MA misattribution        -- NEW: voyageai/voyage-4-large embeddings (cache reused); for programs
                              with >= 3 outcomes, own_sim = mean cosine of an outcome to the
                              program's other outcomes; flag when own_sim < 0.30.

Outputs written under outputs/plo_quality_audit_v2/:
  pre_fix/{plo_quality_flags.csv, plo_quality_summary.csv, plo_quality_by_reason.csv,
           plo_quality_sample.csv, shared_across_programs.csv, ma_misattribution.csv}
  post_fix/{plo_quality_flags.csv, plo_quality_summary.csv, plo_quality_by_reason.csv,
            plo_quality_sample.csv, shared_across_programs.csv, ma_misattribution.csv}
  plo_quality_run_impact.csv
  top_plo_set_changes.csv
  manifest.json
"""

from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
AUDIT_V2_DIR = ROOT / "outputs" / "plo_quality_audit_v2"
sys.path.insert(0, str(SCRIPTS))
import openrouter_client as orc  # noqa: E402

_spec95 = importlib.util.spec_from_file_location("audit95", SCRIPTS / "95_plo_quality_audit.py")
audit95 = importlib.util.module_from_spec(_spec95)
_spec95.loader.exec_module(audit95)

CATALOG_ROOTS = audit95.CATALOG_ROOTS
COCI_CSV = audit95.COCI_CSV

EMBEDDING_MODEL = "voyageai/voyage-4-large"
MA_THRESHOLD = 0.30
MA_MIN_OUTCOMES = 3

# Tightened B1: remove "select " and "catalog"
B1_PHRASES_V2 = [p for p in audit95.B1_PHRASES if p not in ("select ", "catalog")]

# Tightened B2: strip leading PSLO/PLO/SLO numbering and ignore standards/bill IDs
RX_LEADING_PLO_NUM_PREFIX = re.compile(
    r"^(?:[•*]\s*)?(?:(?:PSLO|PLO|SLO)\s*#?\s*\d+\s*[:.\-–]?\s*)+",
    re.I,
)
RX_B2_IGNORE_STANDARDS = re.compile(
    r"\b(?:NFPA|AB|SB)\s*-?\s*\d{1,4}[A-Z]?\b",
    re.I,
)
RX_B2_CODE = audit95.RX_B2

# New HY: line-break hyphenation pattern
HY_REGEX = r"\b[a-z]{2,}- [a-z]{2,}\b"
RX_HY = re.compile(HY_REGEX)

REASON_ORDER_V2 = ["T1", "T2", "T3", "B1", "B2", "B3", "L1", "E1", "HY", "D1", "MA"]
REASON_LABELS_V2 = {
    **audit95.REASON_LABELS,
    "HY": "line_break_hyphen",
    "MA": "misattribution",
}


def sha256_file(path: Path) -> str:
    return audit95.sha256_file(path)


def rd_csv(path: Path) -> list[dict]:
    return audit95.rd_csv(path)


def wr_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    audit95.wr_csv(path, rows, fieldnames)


def norm_ws(s: str) -> str:
    return audit95.norm_ws(s)


def norm_plo_for_dup(s: str) -> str:
    return audit95.norm_plo_for_dup(s)


def load_active_plos_from_filename(outcomes_filename: str) -> tuple[list[dict], list[dict], dict[str, str]]:
    """Mirror audit95.load_all_active_plos(), reading outcomes_filename (with fallback to outcomes.csv)."""
    coci_all = rd_csv(COCI_CSV)
    coci_active = {
        (r["COLLEGE"].strip(), r["CONTROL NUMBER"].strip()): r
        for r in coci_all
        if (r.get("STATUS") or "").strip() == "Active"
    }
    input_hashes: dict[str, str] = {str(COCI_CSV): sha256_file(COCI_CSV)}
    html_cache: dict[Path, str] = {}
    seen_pks: set[tuple[str, str]] = set()
    programs: list[dict] = []
    plos: list[dict] = []

    for src_name, base in CATALOG_ROOTS:
        if not base.is_dir():
            continue
        repo_root = base.parent
        for col_dir in sorted(os.listdir(base)):
            cp = base / col_dir
            if not cp.is_dir():
                continue
            pp = cp / "programs.csv"
            op = cp / outcomes_filename
            if not op.is_file():
                op = cp / "outcomes.csv"
            if not (pp.is_file() and op.is_file()):
                continue
            progs = rd_csv(pp)
            outs = rd_csv(op)
            input_hashes[str(pp)] = sha256_file(pp)
            input_hashes[str(op)] = sha256_file(op)

            by_pk = collections.defaultdict(list)
            for o in outs:
                raw_txt = o.get("text", "")
                txt = norm_ws(raw_txt)
                if txt:
                    by_pk[o["program_key"]].append({
                        "raw_text": raw_txt,
                        "text": txt,
                        "page_or_section": (o.get("page_or_section") or "").strip(),
                    })

            for p in progs:
                col_name = (p.get("coci_college_name") or "").strip()
                raw_cns = (p.get("coci_control_number") or "").strip()
                cns = [x.strip() for x in raw_cns.split(";") if x.strip()]
                matched_cns = [cn for cn in cns if (col_name, cn) in coci_active]
                if not matched_cns:
                    continue
                pk = p["program_key"]
                if (col_dir, pk) in seen_pks:
                    continue
                seen_pks.add((col_dir, pk))

                top_codes = sorted({
                    re.sub(r"\*.*$", "", (coci_active[(col_name, cn)].get("TOP CODE") or "")).strip()[:7]
                    for cn in matched_cns
                    if (coci_active[(col_name, cn)].get("TOP CODE") or "").strip()
                })
                top_code_str = ";".join(top_codes)
                top2_set = {t[:2] for t in top_codes if len(t) >= 2}

                p_outs = by_pk.get(pk, [])
                if not p_outs:
                    continue

                prog_outcome_text = norm_ws(p.get("outcome_text", ""))
                programs.append({
                    "source_build": src_name,
                    "college_dir": col_dir,
                    "college": col_name,
                    "program_key": pk,
                    "catalog_title": p.get("catalog_title", ""),
                    "award": p.get("award", ""),
                    "top_code": top_code_str,
                    "top2_set": top2_set,
                    "coci_control_numbers": ";".join(matched_cns),
                    "n_plos": len(p_outs),
                })

                for seq, o_rec in enumerate(p_outs, 1):
                    source_texts = []
                    if prog_outcome_text:
                        source_texts.append(("programs.outcome_text", prog_outcome_text))
                    ps = o_rec["page_or_section"]
                    if ps:
                        hp = repo_root / ps
                        if hp.is_file() and hp.suffix.lower() in {".html", ".htm", ".txt"}:
                            if hp not in html_cache:
                                html_cache[hp] = audit95.strip_html(hp.read_text(encoding="utf-8", errors="ignore"))
                            source_texts.append((ps, html_cache[hp]))

                    plos.append({
                        "source_build": src_name,
                        "college_dir": col_dir,
                        "college": col_name,
                        "program_key": pk,
                        "catalog_title": p.get("catalog_title", ""),
                        "award": p.get("award", ""),
                        "top_code": top_code_str,
                        "top2_set": top2_set,
                        "coci_control_numbers": ";".join(matched_cns),
                        "plo_seq": seq,
                        "raw_text": o_rec["raw_text"],
                        "text": o_rec["text"],
                        "page_or_section": ps,
                        "source_texts": source_texts,
                        "norm_dup": norm_plo_for_dup(o_rec["text"]),
                        "word_count": len(o_rec["text"].split()),
                    })

    return programs, plos, input_hashes


def compute_ma_scores(plos: list[dict], dry_run: bool = False) -> tuple[dict[tuple, dict], dict]:
    """Compute own_sim for every PLO in a program with >= 3 outcomes using cached voyageai/voyage-4-large."""
    by_prog: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    for r in plos:
        by_prog[(r["source_build"], r["college"], r["program_key"])].append(r)

    ge3_texts: dict[str, str] = {}
    for items in by_prog.values():
        if len(items) < MA_MIN_OUTCOMES:
            continue
        for it in items:
            t = it["text"]
            if t:
                ge3_texts[orc.text_key(EMBEDDING_MODEL, t)] = t

    ec = orc.EmbeddingCache(str(ROOT / "cache"), EMBEDDING_MODEL)
    missing = ec.missing(list(ge3_texts.keys()))
    embed_meta = {
        "model": EMBEDDING_MODEL,
        "threshold": MA_THRESHOLD,
        "min_outcomes": MA_MIN_OUTCOMES,
        "ge3_programs": sum(1 for items in by_prog.values() if len(items) >= MA_MIN_OUTCOMES),
        "ge3_outcomes": sum(len(items) for items in by_prog.values() if len(items) >= MA_MIN_OUTCOMES),
        "unique_texts": len(ge3_texts),
        "missing_from_cache": len(missing),
        "dry_run": dry_run,
    }
    if missing:
        cred_info = orc.init_credentials(str(ROOT))
        embed_meta["embedding_key_present"] = cred_info.get("embedding_key_present", False)
        if not dry_run and not cred_info.get("embedding_key_present"):
            raise RuntimeError("OPENROUTER_EMBEDDING_API_KEY missing in .Renviron")
        budget = orc.Budget(
            cap_usd=100.0,
            ledger_path=str(ROOT / "cache" / "api_usage.jsonl"),
        )
        orc.RUN_LABEL = "plo_quality_audit_v2_ma"
        ec.embed_missing(
            {k: ge3_texts[k] for k in missing},
            budget=budget,
            batch_size=96,
            concurrency=4,
            dry_run=dry_run,
        )
        embed_meta["run_spend_usd"] = round(budget.spent, 6)

    if dry_run and missing:
        return {}, embed_meta

    vec_map = ec.lookup(list(ge3_texts.keys()))
    ma_scores: dict[tuple, dict] = {}
    for items in by_prog.values():
        if len(items) < MA_MIN_OUTCOMES:
            continue
        vecs = []
        ok = True
        for it in items:
            v = vec_map.get(orc.text_key(EMBEDDING_MODEL, it["text"]))
            if v is None:
                ok = False
                break
            nrm = float(np.linalg.norm(v))
            vecs.append(v / nrm if nrm > 0 else v)
        if not ok or len(vecs) < MA_MIN_OUTCOMES:
            continue
        mat = np.stack(vecs)
        sim_mat = mat @ mat.T
        n_items = len(items)
        for idx, it in enumerate(items):
            other_sims = [float(sim_mat[idx, j]) for j in range(n_items) if j != idx]
            own_sim = sum(other_sims) / len(other_sims)
            row_key = (it["source_build"], it["college"], it["program_key"], it["plo_seq"])
            ma_scores[row_key] = {
                "own_sim": round(own_sim, 6),
                "n_outcomes": n_items,
                "flagged_ma": own_sim < MA_THRESHOLD,
            }
    return ma_scores, embed_meta


def evaluate_plo_flags_v2(plos: list[dict], ma_scores: dict[tuple, dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Evaluate all v2 rules; M1 is informational only ('shared_across_programs') and excluded from flagged totals."""
    by_col_norm: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    by_prog_norm: dict[tuple[str, str], list[int]] = collections.defaultdict(list)

    for rec in plos:
        if rec["norm_dup"]:
            by_col_norm[(rec["college"], rec["norm_dup"])].append(rec)
            by_prog_norm[(rec["program_key"], rec["norm_dup"])].append(rec["plo_seq"])

    evaluated: list[dict] = []
    flagged: list[dict] = []
    shared_rows: list[dict] = []

    for rec in plos:
        txt = rec["text"]
        raw_txt = rec["raw_text"]
        low = txt.lower()
        wc = rec["word_count"]
        reasons: list[str] = []
        ev_parts: list[str] = []

        # T1 truncated_ending (unchanged)
        if txt and txt[-1] not in audit95.T1_TERMINAL_CHARS:
            tokens = txt.split()
            last_tok = re.sub(r"[^a-zA-Z]+$", "", tokens[-1]).lower() if tokens else ""
            if last_tok in audit95.T1_LAST_WORD_SET:
                reasons.append("T1")
                ev_parts.append(f"T1:last_word='{last_tok}',ends_with='{txt[-1]}'")

        # T2 short_fragment (tightened: <= 2 words)
        if wc <= 2:
            reasons.append("T2")
            ev_parts.append(f"T2:word_count={wc}")

        # T3 prefix_of_source (unchanged)
        t3_matches = []
        if rec["source_texts"] and txt and wc >= 2:
            for src_lbl, src_txt in rec["source_texts"]:
                for seg in src_txt.splitlines():
                    idx = seg.lower().find(low)
                    if idx == -1:
                        continue
                    if idx > 0 and seg[idx - 1].isalnum():
                        continue
                    after = seg[idx + len(txt):idx + len(txt) + 80]
                    if txt[-1] not in audit95.T1_TERMINAL_CHARS and after and re.match(r"^\s+[a-z0-9,(]", after):
                        t3_matches.append(f"{src_lbl}:'+{after[:40]}'")
                        break
        if t3_matches:
            reasons.append("T3")
            ev_parts.append("T3:" + "|".join(t3_matches))

        # B1 requirement_text (tightened: "select " and "catalog" removed)
        b1_hits = []
        for phr in B1_PHRASES_V2:
            if phr in low:
                b1_hits.append(phr.strip())
        if b1_hits:
            reasons.append("B1")
            ev_parts.append("B1:" + "|".join(sorted(set(b1_hits))))

        # B2 course_code (tightened: ignore leading PSLO/PLO/SLO numbering + NFPA/AB/SB standards/bills)
        b2_scan = RX_LEADING_PLO_NUM_PREFIX.sub("", txt)
        b2_scan = RX_B2_IGNORE_STANDARDS.sub(" ", b2_scan)
        b2_hits = RX_B2_CODE.findall(b2_scan)
        if b2_hits:
            reasons.append("B2")
            ev_parts.append("B2:" + "|".join(b2_hits))

        # B3 heading_text (unchanged)
        b3_hits = []
        for phr in ("program learning outcomes", "student learning outcomes", "career opportunities"):
            if phr in low:
                b3_hits.append(phr)
        if low.count("upon completion of this program") > 1:
            b3_hits.append(f"upon completion of this program (x{low.count('upon completion of this program')})")
        if b3_hits:
            reasons.append("B3")
            ev_parts.append("B3:" + "|".join(b3_hits))

        # L1 overlong (unchanged: > 80 words)
        if wc > 80:
            reasons.append("L1")
            ev_parts.append(f"L1:word_count={wc}")

        # E1 encoding (unchanged)
        e1_hits = []
        for m in audit95.RX_E1_AFTER.finditer(txt):
            w1 = m.group(0).split()[0].lower()
            if w1 not in audit95.E1_COMMON_FF_FI_FL_WORDS:
                e1_hits.append(f"split:'{m.group(0)}'")
        for m in audit95.RX_E1_BOTH.finditer(txt):
            toks = m.group(0).split()
            if len(toks) == 3 and toks[1] in {"ff", "fi", "fl", "ffi", "ffl"}:
                e1_hits.append(f"lig_both:'{m.group(0)}'")
        for tok in audit95.E1_MOJIBAKE_TOKENS:
            if tok in raw_txt:
                e1_hits.append(f"mojibake:{repr(tok)}")
        if audit95.RX_E1_DBL_SPACE.search(raw_txt):
            e1_hits.append("double_space_inside_text")
        if e1_hits:
            reasons.append("E1")
            ev_parts.append("E1:" + "|".join(sorted(set(e1_hits))))

        # HY new line-break hyphenation
        hy_hits = RX_HY.findall(txt)
        if hy_hits:
            reasons.append("HY")
            ev_parts.append("HY:" + "|".join(hy_hits[:5]))

        # D1 duplicate_in_program (unchanged)
        dup_seqs = by_prog_norm.get((rec["program_key"], rec["norm_dup"]), []) if rec["norm_dup"] else []
        if len(dup_seqs) > 1:
            reasons.append("D1")
            ev_parts.append(f"D1:seqs={','.join(str(x) for x in dup_seqs)}")

        # MA new misattribution (own_sim < 0.30 for programs with >= 3 outcomes)
        row_key = (rec["source_build"], rec["college"], rec["program_key"], rec["plo_seq"])
        ma_info = ma_scores.get(row_key)
        if ma_info and ma_info["flagged_ma"]:
            reasons.append("MA")
            ev_parts.append(f"MA:own_sim={ma_info['own_sim']:.4f}")

        # M1 informational only ("shared_across_programs"), NOT in flagged totals
        m1_others = []
        if rec["norm_dup"] and rec["top2_set"]:
            seen_other = set()
            for orec in by_col_norm[(rec["college"], rec["norm_dup"])]:
                if orec["program_key"] == rec["program_key"]:
                    continue
                if orec["top2_set"] and not (rec["top2_set"] & orec["top2_set"]):
                    if orec["program_key"] not in seen_other:
                        seen_other.add(orec["program_key"])
                        m1_others.append(f"{orec['program_key']}({orec['catalog_title']} [{orec['top_code']}])")
        shared_str = ""
        if m1_others:
            shared_str = "; ".join(m1_others[:5]) + (f" (+{len(m1_others)-5} more)" if len(m1_others) > 5 else "")
            shared_rows.append({
                "source_build": rec["source_build"],
                "college": rec["college"],
                "program_key": rec["program_key"],
                "catalog_title": rec["catalog_title"],
                "award": rec["award"],
                "top_code": rec["top_code"],
                "plo_seq": rec["plo_seq"],
                "text": txt,
                "shared_across_programs": shared_str,
            })

        out_rec = {
            **rec,
            "reasons": reasons,
            "reason_codes": ";".join(reasons),
            "matched_evidence": " || ".join(ev_parts),
            "own_sim": ma_info["own_sim"] if ma_info else "",
            "shared_across_programs": shared_str,
        }
        evaluated.append(out_rec)
        if reasons:
            flagged.append({
                "source_build": rec["source_build"],
                "college": rec["college"],
                "program_key": rec["program_key"],
                "catalog_title": rec["catalog_title"],
                "award": rec["award"],
                "top_code": rec["top_code"],
                "plo_seq": rec["plo_seq"],
                "word_count": wc,
                "own_sim": ma_info["own_sim"] if ma_info else "",
                "reason_codes": out_rec["reason_codes"],
                "text": txt,
                "matched_evidence": out_rec["matched_evidence"],
            })

    return evaluated, flagged, shared_rows


def build_summary_v2(evaluated: list[dict]) -> tuple[list[dict], list[dict]]:
    by_sc: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for r in evaluated:
        by_sc[(r["source_build"], r["college"])].append(r)

    summary_rows = []
    for (bname, col), items in sorted(by_sc.items()):
        by_prog: dict[str, list[dict]] = collections.defaultdict(list)
        for it in items:
            by_prog[it["program_key"]].append(it)
        n_prog = len(by_prog)
        n_plo = len(items)
        n_flagged = sum(1 for it in items if it["reasons"])
        rcounts = {rc: sum(1 for it in items if rc in it["reasons"]) for rc in REASON_ORDER_V2}
        p_ge1 = sum(1 for plist in by_prog.values() if any(it["reasons"] for it in plist))
        p_all = sum(1 for plist in by_prog.values() if plist and all(it["reasons"] for it in plist))
        n_shared = sum(1 for it in items if it["shared_across_programs"])
        summary_rows.append({
            "source_build": bname,
            "college": col,
            "programs": n_prog,
            "plos": n_plo,
            "flagged_plos": n_flagged,
            "pct_flagged": f"{(100.0 * n_flagged / n_plo):.2f}" if n_plo else "0.00",
            **rcounts,
            "shared_across_programs": n_shared,
            "programs_with_ge1_flagged": p_ge1,
            "programs_all_flagged": p_all,
        })

    by_build: dict[str, list[dict]] = collections.defaultdict(list)
    for r in evaluated:
        by_build[r["source_build"]].append(r)
    build_order = [b for b, _ in CATALOG_ROOTS]
    total_plos = len(evaluated)
    by_reason_rows = []
    for rc in REASON_ORDER_V2 + ["ANY", "SHARED_INFO"]:
        if rc == "ANY":
            tot = sum(1 for r in evaluated if r["reasons"])
            rname = "any_flag"
            bcounts = {b: sum(1 for r in by_build[b] if r["reasons"]) for b in build_order}
        elif rc == "SHARED_INFO":
            tot = sum(1 for r in evaluated if r["shared_across_programs"])
            rname = "shared_across_programs_info_only"
            bcounts = {b: sum(1 for r in by_build[b] if r["shared_across_programs"]) for b in build_order}
        else:
            tot = sum(1 for r in evaluated if rc in r["reasons"])
            rname = REASON_LABELS_V2[rc]
            bcounts = {b: sum(1 for r in by_build[b] if rc in r["reasons"]) for b in build_order}
        by_reason_rows.append({
            "reason_code": rc,
            "reason_name": rname,
            "overall_count": tot,
            "overall_pct_of_plos": f"{(100.0 * tot / total_plos):.2f}" if total_plos else "0.00",
            **{f"{b}_count": bcounts[b] for b in build_order},
        })
    return summary_rows, by_reason_rows


def build_sample_v2(flagged: list[dict]) -> list[dict]:
    sample_rows = []
    for rc in REASON_ORDER_V2:
        pool = [r for r in flagged if rc in r["reason_codes"].split(";")]
        pool.sort(key=lambda r: (r["college"], r["program_key"], int(r["plo_seq"])))
        if not pool:
            continue
        chosen = pool if len(pool) <= 10 else [pool[(i * len(pool)) // 10] for i in range(10)]
        for idx, r in enumerate(chosen, 1):
            sample_rows.append({
                "sample_reason": rc,
                "sample_reason_name": REASON_LABELS_V2[rc],
                "sample_idx": idx,
                "pool_size_for_reason": len(pool),
                "source_build": r["source_build"],
                "college": r["college"],
                "program_key": r["program_key"],
                "catalog_title": r["catalog_title"],
                "award": r["award"],
                "top_code": r["top_code"],
                "plo_seq": r["plo_seq"],
                "word_count": r["word_count"],
                "own_sim": r["own_sim"],
                "all_reason_codes": r["reason_codes"],
                "text": r["text"],
                "matched_evidence": r["matched_evidence"],
            })
    return sample_rows


def compute_run_top_plo_changes(pre_plos: list[dict], post_plos: list[dict]) -> list[dict]:
    """For each outputs/run_top_*_v2 TOP, report whether its pooled unique PLO text set changed."""
    def _split_tops(tc_str: str) -> list[str]:
        return [re.sub(r"\s+", "", x) for x in (tc_str or "").split(";") if x.strip()]

    pre_by_top: dict[str, set[str]] = collections.defaultdict(set)
    post_by_top: dict[str, set[str]] = collections.defaultdict(set)
    pks_by_top: dict[str, set[str]] = collections.defaultdict(set)

    for r in pre_plos:
        for tc in _split_tops(r.get("top_code", "")):
            if r.get("text"):
                pre_by_top[tc].add(r["text"])
                pks_by_top[tc].add(r["program_key"])
    for r in post_plos:
        for tc in _split_tops(r.get("top_code", "")):
            if r.get("text"):
                post_by_top[tc].add(r["text"])
                pks_by_top[tc].add(r["program_key"])

    fix_log_path = ROOT / "outputs" / "plo_quality_audit" / "fix_log.csv"
    fix_rows = rd_csv(fix_log_path) if fix_log_path.is_file() else []

    rows = []
    for run_dir in sorted((ROOT / "outputs").glob("run_top_*_v2")):
        uniq_path = run_dir / "top_unique_plos.csv"
        if not uniq_path.is_file():
            continue
        run_uniqs = rd_csv(uniq_path)
        top_code = run_dir.name.replace("run_top_", "").replace("_v2", "").replace("_", ".")
        run_set = {norm_ws(r.get("verbatim_text") or r.get("text") or "") for r in run_uniqs if (r.get("verbatim_text") or r.get("text") or "").strip()}
        pre_set = pre_by_top.get(top_code, set())
        post_set = post_by_top.get(top_code, set())
        removed_texts = pre_set - post_set
        added_texts = post_set - pre_set

        pk_only = pks_by_top.get(top_code, set())
        mod_cnt = rem_cnt = add_cnt = 0
        seen_mod = set()
        seen_add = set()
        for fr in fix_rows:
            if fr["program_key"] not in pk_only:
                continue
            act = fr["action"]
            tb = norm_ws(fr["text_before"])
            ta = norm_ws(fr["text_after"])
            if act == "modified" and tb != ta:
                if (tb, ta) not in seen_mod:
                    seen_mod.add((tb, ta))
                    mod_cnt += 1
            elif act == "removed":
                rem_cnt += 1
            elif act in ("added", "split"):
                if ta not in seen_add:
                    seen_add.add(ta)
                    add_cnt += 1

        rows.append({
            "run_dir": run_dir.name,
            "top_code": top_code,
            "run_unique_plos": len(run_set),
            "pre_fix_unique_plos": len(pre_set),
            "post_fix_unique_plos": len(post_set),
            "set_removed_count": len(removed_texts),
            "set_added_count": len(added_texts),
            "fix_log_modified_count": mod_cnt,
            "fix_log_removed_count": rem_cnt,
            "fix_log_added_or_split_count": add_cnt,
            "changed": "Y" if pre_set != post_set else "N",
        })
    return rows


def run_pass(label: str, filename: str, out_dir: Path, dry_run: bool = False) -> dict:
    progs, plos, input_hashes = load_active_plos_from_filename(filename)
    ma_scores, embed_meta = compute_ma_scores(plos, dry_run=dry_run)
    evaluated, flagged, shared_rows = evaluate_plo_flags_v2(plos, ma_scores)
    summary_rows, by_reason_rows = build_summary_v2(evaluated)
    sample_rows = build_sample_v2(flagged)

    out_dir.mkdir(parents=True, exist_ok=True)
    wr_csv(
        out_dir / "plo_quality_flags.csv",
        ["source_build", "college", "program_key", "catalog_title", "award", "top_code", "plo_seq", "word_count", "own_sim", "reason_codes", "text", "matched_evidence"],
        flagged,
    )
    wr_csv(
        out_dir / "plo_quality_summary.csv",
        ["source_build", "college", "programs", "plos", "flagged_plos", "pct_flagged"] + REASON_ORDER_V2 + ["shared_across_programs", "programs_with_ge1_flagged", "programs_all_flagged"],
        summary_rows,
    )
    build_order = [b for b, _ in CATALOG_ROOTS]
    wr_csv(
        out_dir / "plo_quality_by_reason.csv",
        ["reason_code", "reason_name", "overall_count", "overall_pct_of_plos"] + [f"{b}_count" for b in build_order],
        by_reason_rows,
    )
    wr_csv(
        out_dir / "plo_quality_sample.csv",
        ["sample_reason", "sample_reason_name", "sample_idx", "pool_size_for_reason", "source_build", "college", "program_key", "catalog_title", "award", "top_code", "plo_seq", "word_count", "own_sim", "all_reason_codes", "text", "matched_evidence"],
        sample_rows,
    )
    wr_csv(
        out_dir / "shared_across_programs.csv",
        ["source_build", "college", "program_key", "catalog_title", "award", "top_code", "plo_seq", "text", "shared_across_programs"],
        shared_rows,
    )
    ma_hits = [r for r in flagged if "MA" in r["reason_codes"].split(";")]
    wr_csv(
        out_dir / "ma_misattribution.csv",
        ["source_build", "college", "program_key", "catalog_title", "award", "top_code", "plo_seq", "word_count", "own_sim", "reason_codes", "text", "matched_evidence"],
        ma_hits,
    )
    return {
        "label": label,
        "filename": filename,
        "programs": len(progs),
        "plos": len(plos),
        "flagged": len(flagged),
        "ma_hits": len(ma_hits),
        "shared_info_rows": len(shared_rows),
        "embed_meta": embed_meta,
        "input_hashes": input_hashes,
        "evaluated": evaluated,
        "plos_list": plos,
        "summary_rows": summary_rows,
        "by_reason_rows": by_reason_rows,
        "ma_hit_rows": ma_hits,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="Estimate embedding cost without calling OpenRouter")
    args = ap.parse_args()

    pre_res = run_pass("pre_fix", "outcomes.pre_fix_20261211.csv", AUDIT_V2_DIR / "pre_fix", dry_run=args.dry_run)
    post_res = run_pass("post_fix", "outcomes.csv", AUDIT_V2_DIR / "post_fix", dry_run=args.dry_run)

    run_impact_rows, run_impact_summaries = audit95.build_run_impact(post_res["evaluated"])
    wr_csv(
        AUDIT_V2_DIR / "plo_quality_run_impact.csv",
        [
            "run_slug", "top_code", "record_type", "onetsoc_code", "soc6", "title",
            "task_id", "label", "supporting_plo_ids", "flagged_plo_ids", "flag_reasons",
            "all_cited_plos_flagged", "app_state", "n_positives_total",
            "n_positives_only_flagged", "state_or_suggestion_would_change",
        ],
        run_impact_rows,
    )

    top_changes = compute_run_top_plo_changes(pre_res["plos_list"], post_res["plos_list"])
    wr_csv(
        AUDIT_V2_DIR / "top_plo_set_changes.csv",
        [
            "run_dir", "top_code", "run_unique_plos", "pre_fix_unique_plos",
            "post_fix_unique_plos", "set_removed_count", "set_added_count",
            "fix_log_modified_count", "fix_log_removed_count",
            "fix_log_added_or_split_count", "changed",
        ],
        top_changes,
    )

    fc4332_pre_ma = [
        r for r in pre_res["ma_hit_rows"]
        if r["college"] == "FRESNO CITY" and r["program_key"] == "fresno_city|4332"
    ]

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dry_run": args.dry_run,
        "embedding_model": EMBEDDING_MODEL,
        "ma_threshold": MA_THRESHOLD,
        "ma_min_outcomes": MA_MIN_OUTCOMES,
        "rules_v2": {
            "T1_last_words": audit95.T1_LAST_WORDS,
            "T2_max_words": 2,
            "B1_phrases": B1_PHRASES_V2,
            "B2_course_code_regex": audit95.B2_COURSE_CODE_REGEX,
            "B2_ignored_standards_regex": RX_B2_IGNORE_STANDARDS.pattern,
            "B2_stripped_prefix_regex": RX_LEADING_PLO_NUM_PREFIX.pattern,
            "HY_regex": HY_REGEX,
            "M1_informational_only": True,
        },
        "pre_fix_summary": {
            "programs": pre_res["programs"],
            "plos": pre_res["plos"],
            "flagged": pre_res["flagged"],
            "ma_hits": pre_res["ma_hits"],
            "fc4332_ma_hits": len(fc4332_pre_ma),
            "embed_meta": pre_res["embed_meta"],
        },
        "post_fix_summary": {
            "programs": post_res["programs"],
            "plos": post_res["plos"],
            "flagged": post_res["flagged"],
            "ma_hits": post_res["ma_hits"],
            "embed_meta": post_res["embed_meta"],
        },
        "run_impact_summaries": run_impact_summaries,
        "top_plo_set_changes": top_changes,
        "input_file_sha256s": {**pre_res["input_hashes"], **post_res["input_hashes"]},
    }
    (AUDIT_V2_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(f"Audit v2 complete (dry_run={args.dry_run}):")
    print(f"  pre_fix:  programs={pre_res['programs']} plos={pre_res['plos']} flagged={pre_res['flagged']} ma_hits={pre_res['ma_hits']} fc4332_ma={len(fc4332_pre_ma)}")
    print(f"  post_fix: programs={post_res['programs']} plos={post_res['plos']} flagged={post_res['flagged']} ma_hits={post_res['ma_hits']}")


if __name__ == "__main__":
    main()
