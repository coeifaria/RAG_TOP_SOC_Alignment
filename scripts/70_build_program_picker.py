#!/usr/bin/env python
"""Build the interactive program picker (zero API).

    uv run python scripts/70_build_program_picker.py

Sources (read-only):
  COCI-Program-Export-2026-10-21.csv                 3,135 program records
  PerkinsVDashboard/parallel_catalogs/vlm_pilot/
      transcripts_full/<college>_2026-2027/          catalog transcripts

Output:
  outputs/program_catalog_picker.html   self-contained, embedded data

For every COCI program the picker reports whether its learning outcomes
can be extracted WITHOUT the user supplying them:
  plo_source values
    transcript_title_found_with_plos  program title appears in a local
                                      catalog transcript and a Learning
                                      Outcome block is near it
    transcript_title_found            title appears, no LO marker nearby
    college_catalog_on_disk           transcript for that college exists,
                                      title not found (extraction may
                                      still be possible with a search)
    no_local_catalog                  that college's catalog is not here
No PLO text is extracted or invented by this script -- it only reports
availability and where to look.
"""

from __future__ import annotations

import csv
import html
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COCI = os.path.join(ROOT, "COCI-Program-Export-2026-10-21.csv")
CAT = os.path.normpath(os.path.join(
    ROOT, "..", "PerkinsVDashboard", "parallel_catalogs", "vlm_pilot",
    "transcripts_full"))
OUT = os.path.join(ROOT, "outputs", "program_catalog_picker.html")

# COCI COLLEGE -> transcript directory on disk
COLLEGE_DIR = {
    "Madera": "madera_2026-2027",
    "MERCED": "merced_2026-2027",
    "REEDLEY": "reedley_2026-2027",
    "SEQUOIAS": "sequoias_2026-2027",
    "CLOVIS": "clovis_2026-2027",
    "COALINGA COLLEGE": "coalinga_2026-2027",
    "CERRO COSO": "cerro_coso_2026-2027",
}


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def award_kind(award):
    a = (award or "").lower()
    if "degree" in a or a.startswith(("a.s", "a.a", "baccalaureate")):
        return "Degree"
    if "certificate" in a:
        return "Certificate"
    return "Other / blank"


def load_transcripts():
    """college_dir -> list of (page_file, lowercase text, has LO marker)"""
    out = {}
    if not os.path.isdir(CAT):
        return out
    for d in sorted(os.listdir(CAT)):
        dd = os.path.join(CAT, d)
        if not os.path.isdir(dd) or not d.endswith(tuple("0123456789")):
            continue
        pages = []
        for fn in sorted(os.listdir(dd)):
            if not fn.endswith(".txt"):
                continue
            txt = open(os.path.join(dd, fn), encoding="utf-8",
                       errors="ignore").read()
            lo = "learning outcome" in txt.lower()
            # major-code headings, where a college uses them
            majors = re.findall(r"Major #([A-Za-z]\.?\d{3,5}\.[A-Za-z]{1,3})",
                                txt)
            pages.append({"f": fn, "t": txt.lower(), "lo": lo,
                          "majors": majors})
        if pages:
            out[d] = pages
    return out


def main() -> int:
    rows = list(csv.DictReader(open(COCI, encoding="utf-8-sig")))
    tr = load_transcripts()

    # invert title -> pages, per college (case-insensitive substring)
    data = []
    for r in rows:
        college = r["COLLEGE"]
        d = COLLEGE_DIR.get(college)
        title_n = norm(r["TITLE"])
        kind = award_kind(r["AWARD"])
        src = "no_local_catalog"
        pages, major = [], ""
        if d and d in tr:
            src = "college_catalog_on_disk"
            hits = []
            for p in tr[d]:
                if title_n and title_n in p["t"]:
                    hits.append(p["f"].replace("page_", "").replace(".txt", ""))
                    if p["lo"]:
                        src = "transcript_title_found_with_plos"
                    elif src != "transcript_title_found_with_plos":
                        src = "transcript_title_found"
                    if not major:
                        for m in p["majors"]:
                            major = m
            pages = hits[:12]
        data.append({
            "college": college,
            "control": r["CONTROL NUMBER"],
            "title": r["TITLE"],
            "kind": kind,
            "award": r["AWARD"],
            "top": r["TOP CODE"],
            "cip": r["CIP CODE"],
            "goal": r["GOAL"],
            "cert_units": r["CERT UNITS"],
            "major_units": r["MAJOR UNITS"],
            "status": r["STATUS"],
            "src": src,
            "dir": d or "",
            "pages": pages,
            "major": major,
        })

    tops = sorted({x["top"] for x in data if x["top"]})
    colleges = sorted({x["college"] for x in data})
    counts = {}
    for x in data:
        counts[x["src"]] = counts.get(x["src"], 0) + 1
    summary = {
        "total": len(data),
        "colleges": len(colleges),
        "tops": len(tops),
        "src": counts,
        "catalogs_on_disk": sorted(COLLEGE_DIR),
    }

    js_data = json.dumps(data, ensure_ascii=False)
    js_tops = json.dumps(tops, ensure_ascii=False)
    js_col = json.dumps(colleges, ensure_ascii=False)

    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>COCI Program Picker — colleges, TOP codes, awards, PLO availability</title>
<style>
body{{font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;margin:20px auto;max-width:1320px;color:#1c2430;background:#fff}}
h1{{font-size:22px;margin:0 0 6px}}
.meta{{color:#5b6472;font-size:12.5px;margin-bottom:10px}}
.filters{{position:sticky;top:0;background:#fff;padding:10px 0;border-bottom:1px solid #d7dbe0;z-index:5;display:flex;flex-wrap:wrap;gap:8px;align-items:center}}
.filters select,.filters input{{font-size:13px;padding:5px 7px;border:1px solid #c8cdd4;border-radius:4px}}
.filters input[type=search]{{width:280px}}
#count{{font-size:13px;color:#5b6472}}
table{{border-collapse:collapse;width:100%;font-size:12.5px;margin-top:10px}}
th,td{{border:1px solid #d7dbe0;padding:5px 7px;text-align:left;vertical-align:top}}
th{{background:#eef2f7;position:sticky;top:66px;cursor:pointer}}
tr.row{{cursor:pointer}}
tr.row:hover{{background:#f2f7ff}}
tr.sel{{background:#e3edff}}
.src-ok{{color:#1e6b3a;font-weight:600}}
.src-mid{{color:#8a5a00}}
.src-no{{color:#8b1a1a}}
#detail{{border:1px solid #c8cdd4;background:#f8fafd;padding:12px 14px;margin-top:14px;display:none}}
#detail h3{{margin:0 0 6px;font-size:15px}}
#detail .kv{{font-size:13px}}
#detail .kv b{{display:inline-block;width:170px}}
.copybtn{{background:#2b6cb0;color:#fff;border:0;border-radius:4px;padding:5px 10px;cursor:pointer;font-size:12.5px;margin-top:8px}}
.legend{{font-size:12.5px;color:#5b6472;margin-top:8px}}
code{{background:#eef2f7;padding:1px 4px;border-radius:3px}}
</style></head><body>
<h1>COCI Program Picker</h1>
<div class="meta">Source: <code>COCI-Program-Export-2026-10-21.csv</code> ({summary['total']} program records,
{summary['colleges']} colleges, {summary['tops']} distinct TOP codes) plus local catalog transcripts for
{', '.join(summary['catalogs_on_disk'])}. <b>Zero API calls.</b> TOP/CIP codes are display-only — they are never
used as retrieval or judging inputs in this project.</div>
<div class="filters">
 <select id="f_col"><option value="">college: all</option></select>
 <select id="f_kind"><option value="">award: all</option><option>Certificate</option><option>Degree</option><option>Other / blank</option></select>
 <select id="f_top"><option value="">TOP: all</option></select>
 <select id="f_src"><option value="">PLO source: all</option>
   <option value="transcript_title_found_with_plos">PLOs extractable now (title + learning-outcome block found)</option>
   <option value="transcript_title_found">title found in local catalog</option>
   <option value="college_catalog_on_disk">college catalog on disk (title not located)</option>
   <option value="no_local_catalog">no local catalog for that college</option></select>
 <select id="f_stat"><option value="">status: all</option></select>
 <input id="f_q" type="search" placeholder="search program title…">
 <button class="copybtn" style="margin-top:0" onclick="clearF()">reset</button>
 <span id="count"></span>
</div>
<table><thead><tr>
 <th data-k="college">College</th><th data-k="control">Control #</th>
 <th data-k="title">Program</th><th data-k="kind">Award</th>
 <th data-k="top">TOP</th><th data-k="cip">CIP</th>
 <th data-k="status">Status</th><th data-k="src">PLO source</th>
</tr></thead><tbody id="tbody"></tbody></table>
<div id="detail"></div>
<div class="legend">
 <span class="src-ok">PLOs extractable now</span> = the program title appears in a local catalog transcript and a
 Learning Outcome block is near it, so I can extract the outcomes myself (as done for Environmental Horticulture).
 <span class="src-mid">title found / catalog on disk</span> = likely extractable with a page-level search.
 <span class="src-no">no local catalog</span> = you would need to supply the program's learning outcomes or its
 catalog PDF for that college.
</div>
<script>
const DATA = {js_data};
const TOPS = {js_tops};
const COLS = {js_col};
const SRC_LABEL = {{
 "transcript_title_found_with_plos": "PLOs extractable now",
 "transcript_title_found": "title in local catalog",
 "college_catalog_on_disk": "college catalog on disk",
 "no_local_catalog": "no local catalog"}};
const SRC_CLASS = {{"transcript_title_found_with_plos":"src-ok",
 "transcript_title_found":"src-ok","college_catalog_on_disk":"src-mid",
 "no_local_catalog":"src-no"}};
let SORT_K = "college", SORT_DIR = 1, SEL = null;
function fill(id, arr, prefix){{ const s=document.getElementById(id);
  arr.forEach(v=>{{const o=document.createElement('option');o.value=v;
    o.textContent=(prefix||'')+v; s.appendChild(o);}});}}
function statuses(){{return [...new Set(DATA.map(d=>d.status))].sort();}}
function clearF(){{ ['f_col','f_kind','f_top','f_src','f_stat','f_q'].forEach(
  i=>document.getElementById(i).value=''); SEL=null; apply();}}
function rows(){{ const c=document.getElementById('f_col').value,
  k=document.getElementById('f_kind').value,
  t=document.getElementById('f_top').value,
  s=document.getElementById('f_src').value,
  st=document.getElementById('f_stat').value,
  q=document.getElementById('f_q').value.toLowerCase().trim();
  return DATA.filter(d=>
    (!c||d.college===c)&&(!k||d.kind===k)&&(!t||d.top===t)&&
    (!s||d.src===s)&&(!st||d.status===st)&&
    (!q||d.title.toLowerCase().includes(q)));}}
function apply(){{
  let rs=rows();
  rs.sort((a,b)=>{{ const x=(a[SORT_K]||'').toString(),
    y=(b[SORT_K]||'').toString();
    return SORT_DIR*(x<y?-1:x>y?1:0);}});
  document.getElementById('count').textContent=
    rs.length+' / '+DATA.length+' programs';
  document.getElementById('tbody').innerHTML=rs.slice(0,800).map(d=>{{
    const key=d.college+'|'+d.control;
    return '<tr class="row'+(SEL===key?' sel':'')+'" onclick="sel(\\''+key+'\\')">'+
     '<td>'+esc(d.college)+'</td><td>'+esc(d.control)+'</td>'+
     '<td>'+esc(d.title)+'</td><td>'+esc(d.kind)+'</td>'+
     '<td>'+esc(d.top)+'</td><td>'+esc(d.cip)+'</td>'+
     '<td>'+esc(d.status)+'</td>'+
     '<td class="'+SRC_CLASS[d.src]+'">'+SRC_LABEL[d.src]+'</td></tr>';}}
    ).join('')+(rs.length>800?'<tr><td colspan="8">…'+(rs.length-800)+
     ' more rows — narrow the filters to see them</td></tr>':'');
  if(rs.length>800) document.getElementById('count').textContent=
    rs.length+' / '+DATA.length+' programs (showing first 800)';
  if(SEL) sel(SEL,true); }}
function esc(s){{return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}}
function sel(key,keep){{
  SEL=key;
  const d=DATA.find(x=>(x.college+'|'+x.control)===key); if(!d)return;
  const el=document.getElementById('detail'); el.style.display='block';
  const lines=[
   ['College',d.college],['Control number',d.control],['Title',d.title],
   ['Award',d.award],['TOP code',d.top],['CIP code',d.cip],
   ['Goal',d.goal],['Cert units',d.cert_units],['Major units',d.major_units],
   ['Status',d.status],
   ['PLO source',SRC_LABEL[d.src]],
   ['Transcript',d.dir||'—'],
   ['Major code (catalog)',d.major||'—'],
   ['Pages containing the title',d.pages.length?d.pages.join(', '):'—']];
  el.innerHTML='<h3>'+esc(d.title)+' — '+esc(d.college)+' ('+esc(d.control)+')</h3>'+
   '<div class="kv">'+lines.map(([k,v])=>'<div><b>'+k+'</b> '+esc(v)+'</div>').join('')+'</div>'+
   '<button class="copybtn" onclick="copySel()">copy selector for the agent</button>'+
   '<div id="copied" style="font-size:12.5px;color:#1e6b3a"></div>';
  if(!keep) apply();
  el.scrollIntoView({{behavior:'smooth',block:'nearest'}});}}
function copySel(){{
  const d=DATA.find(x=>(x.college+'|'+x.control)===SEL); if(!d)return;
  const txt=['college: '+d.college,'control number: '+d.control,
   'title: '+d.title,'award: '+d.award,'TOP: '+d.top,'CIP: '+d.cip,
   'plo_source: '+d.src,'transcript: '+(d.dir||'none'),
   'pages: '+(d.pages.join(', ')||'none'),'catalog_major: '+(d.major||'—')
  ].join('\\n');
  navigator.clipboard.writeText(txt).then(()=>document.getElementById('copied')
   .textContent='copied — paste it to the agent').catch(()=>{{
     document.getElementById('copied').textContent=txt;}});}}
document.querySelectorAll('th[data-k]').forEach(th=>th.addEventListener('click',()=>{{
  const k=th.dataset.k; SORT_DIR=(SORT_K===k)?-SORT_DIR:1; SORT_K=k; apply();}}));
['f_col','f_kind','f_top','f_src','f_stat'].forEach(i=>
  document.getElementById(i).addEventListener('change',apply));
document.getElementById('f_q').addEventListener('input',apply);
fill('f_col',COLS); fill('f_top',TOPS,''); fill('f_stat',statuses());
apply();
</script>
</body></html>"""
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(page)

    # ---------------------------------------------------------- console
    print(f"WROTE {OUT} ({os.path.getsize(OUT):,} bytes)")
    print(f"programs {summary['total']} | colleges {summary['colleges']} | "
          f"TOP codes {summary['tops']}")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {k:38} {v}")
    ok = [x for x in data
          if x["src"] == "transcript_title_found_with_plos"]
    print(f"\nready-to-extract programs (title + learning-outcome block "
          f"found locally): {len(ok)}")
    for x in ok[:15]:
        print(f"  {x['college']:<16} {x['control']:<7} {x['title'][:44]:<46} "
              f"{x['kind']:<11} pages {x['pages'][:4]}")
    if len(ok) > 15:
        print(f"  … {len(ok) - 15} more in the picker")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
