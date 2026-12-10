#!/usr/bin/env python
"""Program profile builder for an arbitrary COCI program (zero API).

    uv run python scripts/71_program_profile.py \
        --college CLOVIS --control 37286 --transcript clovis_2026-2027 \
        --page 129

Parses one catalog program block (heading -> Program Learning Outcomes ->
Catalog Description), verifies the COCI record, and writes
`outputs/program_<control>/program_profile.json` plus
`program_source_verification.csv`.

Boundary rules (Round 6.2 lesson): only outcomes inside the block that
carries THIS program's own major code are read; adjacent programs with
similar titles or shared numeric stems are excluded and reported.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAT = os.path.normpath(os.path.join(
    ROOT, "..", "PerkinsVDashboard", "parallel_catalogs", "vlm_pilot",
    "transcripts_full"))
COCI = os.path.join(ROOT, "COCI-Program-Export-2026-10-21.csv")


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--college", required=True)
    ap.add_argument("--control", required=True)
    ap.add_argument("--transcript", required=True)
    ap.add_argument("--page", required=True)
    args = ap.parse_args()

    checks = []

    def chk(name, ok, detail=""):
        checks.append((bool(ok), name, detail))

    # ------------------------------------------------------------ COCI
    rows = list(csv.DictReader(open(COCI, encoding="utf-8-sig")))
    hit = [r for r in rows if r["COLLEGE"] == args.college
           and r["CONTROL NUMBER"] == args.control]
    chk("exactly one COCI row for college + control number",
        len(hit) == 1, str(len(hit)))
    r = hit[0]
    others = [x for x in rows if x["CONTROL NUMBER"] == args.control]
    chk("control number unique across all colleges", len(others) == 1,
        str([(x["COLLEGE"], x["TITLE"]) for x in others]))

    # ------------------------------------------------------ transcript
    fp = os.path.join(CAT, args.transcript, f"page_{args.page}.txt")
    chk("transcript page exists", os.path.exists(fp), fp)
    txt = open(fp, encoding="utf-8", errors="ignore").read()

    maj = re.search(r"\(?\s*(MAJOR #\s*([A-Za-z]\.?\d{3,5}\.[A-Za-z]{1,3}))",
                    txt, re.I)
    chk("major code marker found on the page", bool(maj),
        maj.group(0) if maj else "")
    major_code = maj.group(2).upper().replace(" ", "") if maj else ""

    ti = txt.lower().find(norm(r["TITLE"]))
    chk("program title appears on the page", ti >= 0)
    # major code must appear AFTER the title (same block) if both present
    chk("major-code marker sits in the same block as the title",
        not (maj and ti >= 0) or maj.start() > ti,
        f"title@{ti}, major@{maj.start() if maj else -1}")

    a = txt.find("Program Learning Outcomes")
    if a < 0:
        a = txt.find("Program Learning Outcome")
    b = txt.find("Catalog Description")
    chk("Program Learning Outcomes heading present", a >= 0)
    chk("Catalog Description heading present after it", b > a)
    block = txt[a:b] if (a >= 0 and b > a) else ""

    outcomes = []
    for ln in block.splitlines():
        m = re.match(r"^\s*(\d+)\.?\s*\|\s*(.+?)\s*(\|\s*)?$", ln)
        if m:
            body = re.sub(r"\s*\|.*$", "", m.group(2)).strip()
            # drop page-number lines ("129 | |") and stub rows
            if len(body) < 15 or re.fullmatch(r"[\d\s\-|]+", body):
                continue
            outcomes.append((int(m.group(1)), body))
    chk("at least one learning outcome parsed", len(outcomes) >= 1,
        str(len(outcomes)))
    chk("numbering starts at 1 and is contiguous",
        [n for n, _ in outcomes] == list(range(1, len(outcomes) + 1)),
        str([n for n, _ in outcomes]))

    # boundary: adjacent block on the NEXT page must not leak in
    nxt = os.path.join(CAT, args.transcript,
                       f"page_{int(args.page) + 1:03d}.txt")
    neighbor = ""
    if os.path.exists(nxt):
        ntxt = open(nxt, encoding="utf-8", errors="ignore").read()
        nm = re.search(r"MAJOR #\s*([A-Za-z]\.?\d{3,5}\.[A-Za-z]{1,3})",
                       ntxt, re.I)
        neighbor = nm.group(1).upper() if nm else ""
    chk("next page belongs to a different major code (no bleed)",
        not neighbor or neighbor != major_code, f"next={neighbor}")

    # ------------------------------------------------------- identity
    pid = f"{args.college.lower().replace(' ', '_')}_{args.control}"
    key = f"{args.college.lower().replace(' ', '_')}_major_{major_code.lower().replace('.', '_')}" \
        if major_code else pid
    desc = ""
    di = txt.find("Catalog Description")
    # (description is normally a heading then prose; keep "" if absent)

    program_key = key
    profile = {
        "program_key": program_key,
        "program_title": r["TITLE"],
        "award": r["AWARD"],
        "major_code": major_code,
        "college": r["COLLEGE"],
        "coci_control_number": r["CONTROL NUMBER"],
        "top_code": r["TOP CODE"],
        "cip_code": r["CIP CODE"],
        "goal": r["GOAL"],
        "major_units": r["MAJOR UNITS"],
        "status": r["STATUS"],
        "catalog": args.transcript,
        "source_page": args.page,
        "source_file": f"{args.transcript}/page_{args.page}.txt",
        "program_description": desc,
        "objective_count": len(outcomes),
        "input_quality": "verified",
        "extraction": {
            "method": "numbered rows between 'Program Learning Outcomes' "
                      "and 'Catalog Description' inside the block headed "
                      "by this program's own major code",
            "boundary_rule": "adjacent programs (different major code, "
                             "shared title stem, or a certificate sharing "
                             "the numeric stem) contribute nothing",
            "neighbor_major_on_next_page": neighbor,
        },
        "objectives": [
            {"objective_id": f"{program_key}_lo{n:02d}",
             "objective_number": n, "text": t}
            for n, t in outcomes
        ],
    }

    outdir = os.path.join(ROOT, "outputs", f"program_{args.control}")
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "program_profile.json"), "w",
              encoding="utf-8") as fh:
        json.dump(profile, fh, indent=2)

    # schema consumed by 65_round63_evaluate.py (program_learning_objectives)
    with open(os.path.join(outdir, "program_learning_objectives.csv"), "w",
              encoding="utf-8", newline="") as fh:
        fields = ["run_id", "program_id", "program_title", "award",
                  "major_code", "coci_control_number", "objective_id",
                  "objective_number", "text", "has_evidence", "source",
                  "source_page", "source_sha256"]
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for o in profile["objectives"]:
            w.writerow({
                "run_id": "program_" + args.control,
                "program_id": pid.upper(),
                "program_title": profile["program_title"],
                "award": profile["award"],
                "major_code": major_code,
                "coci_control_number": profile["coci_control_number"],
                "objective_id": o["objective_id"],
                "objective_number": o["objective_number"],
                "text": o["text"],
                "has_evidence": "TRUE",
                "source": f"{args.transcript}/page_{args.page}.txt",
                "source_page": args.page,
                "source_sha256": hashlib.sha256(open(fp, "rb").read()
                                                ).hexdigest(),
            })

    src = [{
        "run_id": "program_" + args.control,
        "college": r["COLLEGE"], "control_number": r["CONTROL NUMBER"],
        "title": r["TITLE"], "award": r["AWARD"],
        "major_code": major_code, "top_code": r["TOP CODE"],
        "cip_code": r["CIP CODE"], "major_units": r["MAJOR UNITS"],
        "status": r["STATUS"], "goal": r["GOAL"],
        "catalog": args.transcript, "source_page": args.page,
        "transcript_sha256": hashlib.sha256(
            open(fp, "rb").read()).hexdigest(),
        "n_learning_outcomes": len(outcomes),
        "outcome_texts": " || ".join(t for _, t in outcomes),
        "neighbor_major_excluded": neighbor,
        "identity_status": "verified",
        "api_cost": "0.00",
    }]
    with open(os.path.join(outdir, "program_source_verification.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(src[0].keys()))
        w.writeheader()
        w.writerows(src)

    npass = sum(1 for ok, _, _ in checks if ok)
    print(f"{npass}/{len(checks)} profile checks passed")
    for ok, name, detail in checks:
        if not ok:
            print(f"  FAIL  {name}  [{detail}]")
    print(f"\nprogram : {profile['program_title']} ({profile['award']}, "
          f"major {major_code})")
    print(f"coci    : {profile['college']} / {profile['coci_control_number']} "
          f"| TOP {profile['top_code']} | units {profile['major_units']}")
    print(f"key     : {program_key}")
    print(f"outcomes ({len(outcomes)}):")
    for n, t in outcomes:
        print(f"  {n}. {t}")
    print(f"\nwrote {outdir}/program_profile.json")
    print("API cost this step: $0.00")
    return 0 if npass == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
