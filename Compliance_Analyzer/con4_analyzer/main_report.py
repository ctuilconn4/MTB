"""
Main report (one HTML page), in reading order:
  1. Non-compliance summary - only tests with a non-compliance, max. 5 key metrics each
  2. Dashboard              - KPIs, findings by study, coverage, margin to limit
  3. RMS vs EMT benchmarking - paired tests: error per window, timing, overlay graphs
  4. Test details (on demand) - observations / data issues, then every test with its
                               three graphs, key metrics, findings and all metrics
Self-contained (images embedded, no internet needed).
"""
from __future__ import annotations

import base64
import datetime as _dt
import html
import math
import os
from collections import Counter, defaultdict
from typing import Dict, List, Optional

from . import catalogue as cat
from . import dashboard as db
from .key_summary import KEY_METRICS, STUDIES, rows as key_rows
from .metrics import METRIC_DEFS
from . import overview_charts as ov
from .rules import LIKELY_CAUSE

ORDER = {"Non-compliance": 0, "Observation": 1, "Data issue": 2}
CLS = {"Non-compliance": "nc", "Observation": "obs", "Data issue": "data"}
ABBR = {"Non-compliance": "NC", "Observation": "OBS", "Data issue": "DATA"}
e = lambda s: html.escape(str(s), quote=True)

CSS = db.CSS + ov.CSS + """
.viz-root{--head:#1f3864;--headink:#fff;--link:#1f4fbf}
:root[data-theme="dark"] .viz-root{--head:#26324d;--headink:#e6e9ef;--link:#8ab4ff}
@media (prefers-color-scheme: dark){:root:where(:not([data-theme="light"])) .viz-root{--head:#26324d;--headink:#e6e9ef;--link:#8ab4ff}}
a{color:var(--link)}
nav.toc{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px}
nav.toc a{text-decoration:none;font-size:12.5px;padding:3px 10px;border-radius:12px;background:var(--card);border:1px solid var(--line)}
h2.sec{font-size:16px;margin:22px 0 8px;display:flex;align-items:baseline;gap:10px}
h2.sec .num{color:var(--muted);font-weight:500}
.kt{width:100%;border-collapse:collapse;font-size:12.5px}
.kt th{background:var(--head);color:var(--headink);text-align:left;padding:6px 8px;font-weight:600;white-space:nowrap;vertical-align:bottom}
.kt th small{display:block;font-weight:400;opacity:.85}
.kt td{padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
.kt td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.kt td.c{color:var(--ink2);font-size:12px;max-width:230px}
.kt td.msg{font-size:12px;max-width:330px}
td.nc{background:var(--crit-bg);color:var(--crit);font-weight:650}
td.obs{background:var(--warn-bg);color:var(--ink);font-weight:650}
td.data{background:var(--data-bg);color:var(--ink2);font-weight:650}
td.nc,td.obs,td.data{cursor:help}
.tblwrap{overflow-x:auto}
.study{font-size:13.5px;font-weight:650;margin:14px 0 6px}
.ok{color:var(--muted)}
details{border:1px solid var(--line);border-radius:8px;margin:6px 0;background:var(--card)}
details>summary{cursor:pointer;padding:8px 12px;list-style:revert}
details .body{padding:4px 12px 12px}
details.inner{border:none;margin:6px 0 0}details.inner>summary{padding:4px 0;color:var(--ink2);font-size:12.5px}
img.graph{max-width:100%;border:1px solid var(--line);border-radius:6px;background:#fff;margin:6px 0}
.flist{list-style:none;padding:0;margin:6px 0}.flist li{padding:4px 0;border-bottom:1px dashed var(--line);font-size:12.5px}
.where{color:var(--ink2);font-size:12px}
.lead{font-size:13.5px;margin:0 0 10px}
.good{padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--card)}
"""

JS_OPEN = """
function openTest(id){const d=document.getElementById(id);if(!d)return true;d.open=true;
let p=d.parentElement;while(p){if(p.tagName==='DETAILS')p.open=true;p=p.parentElement;}
d.scrollIntoView({behavior:'smooth',block:'start'});return false;}
function openAll(v){document.querySelectorAll('details').forEach(d=>d.open=v);return false;}
"""


# images: "link" (default) = <img> pointing at the _plots folder, loaded only when a test is opened;
#         "embed" = PNG inside the HTML (one self-contained file, larger)
IMAGE_MODE = {"mode": "link", "html_dir": "."}


def _img(path: Optional[str]) -> str:
    if not path or not os.path.exists(path):
        return ""
    if IMAGE_MODE["mode"] == "embed":
        with open(path, "rb") as fh:
            return f'<img class="graph" alt="graphs" src="data:image/png;base64,{base64.b64encode(fh.read()).decode()}">'
    from urllib.parse import quote
    rel = quote(os.path.relpath(path, IMAGE_MODE["html_dir"]).replace(os.sep, "/"))
    return (f'<a href="{rel}" target="_blank" title="open full size"><img class="graph" alt="graph: {html.escape(os.path.basename(path))}" '
            f'loading="lazy" src="{rel}" onerror="this.outerHTML=\'<p class=note>Graph not found ({html.escape(rel)}). '
            f'Keep the _plots folder next to this report.</p>\'"></a>')


def _fmt(v, d=3):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    if isinstance(v, float) and math.isinf(v):
        return "never"
    t = f"{v:.{d}f}"
    return t[1:] if t.startswith("-") and float(t) == 0 else t


def _anchor(test_id: str, file: str) -> str:
    return "t-" + "".join(ch if ch.isalnum() else "-" for ch in f"{test_id}-{file}")


def _key_cells(row: dict) -> str:
    out = []
    for txt, lab, tip, _raw, _d in row["cells"]:
        if lab:
            out.append(f"<td class='n {CLS[lab]}' title='{e(tip)}'>{e(txt)}</td>")
        else:
            t = f" title='{e(tip)}'" if tip else ""
            cls = " ok" if txt == "ok" else ""
            out.append(f"<td class='n{cls}'{t}>{e(txt)}</td>")
    return "".join(out)


def _key_header(study: str) -> str:
    return "".join(f"<th>{e(h)}<small>{e(u)}</small></th>" for _k, h, u, _d in KEY_METRICS[study])


# ------------------------------------------------------------------ 1. NC + observation summary
SUMMARY_LABELS = ("Non-compliance", "Observation")


def section_nc(res, krows) -> str:
    by_case = defaultdict(list)
    for f in res.findings:
        if not f.rule.startswith("cmp"):          # RMS-vs-EMT findings live in section 3
            by_case[f.case].append(f)
    flagged = {c for c, fs in by_case.items() if any(f.label in SUMMARY_LABELS for f in fs)}
    test_fs = [f for fs in by_case.values() for f in fs]
    n_nc = sum(f.label == "Non-compliance" for f in test_fs)
    n_obs = sum(f.label == "Observation" for f in test_fs)
    n_data = sum(f.label == "Data issue" for f in test_fs)
    n_cmp = sum(1 for f in res.findings if f.rule.startswith("cmp"))
    nc_tests = len({f.case for f in test_fs if f.label == "Non-compliance"})
    o = ["<h2 class='sec' id='nc'><span class='num'>1</span>Non-compliance &amp; observation summary</h2>"]
    if not flagged:
        o.append("<div class='good'>No non-compliance or observation raised in the submitted tests. "
                 f"{n_data} data issue(s) are listed under Test details.</div>")
        return "".join(o)
    o.append(f"<p class='lead'><span class='pill nc'>{n_nc} non-compliance</span> in {nc_tests} test(s) and "
             f"<span class='pill obs'>{n_obs} observation</span> in {len(flagged) - nc_tests if n_obs else 0} further test(s), "
             f"out of {len(res.cases)} analysed. Red cells breach a limit, amber cells are close to it or need an explanation "
             "(hover for the finding). Non-compliances are listed first in each study. "
             f"{n_cmp} RMS-vs-EMT finding(s) are in <a href='#bench'>section 3</a>; "
             f"{n_data} data issue(s) in <a href='#details'>Test details</a>.</p>")
    for s in STUDIES:
        rs = [r for r in krows.get(s, []) if r["file"] in flagged]
        if not rs:
            continue
        rs.sort(key=lambda r: (ORDER.get(r["status"], 3), r["sort"]))
        o.append(f"<div class='study'>{e(cat.CATEGORY_NAME[s])}</div><div class='card' style='padding:0;overflow:hidden'>"
                 f"<div class='tblwrap'><table class='kt'><tr><th>Status</th><th>Test</th><th>Conditions</th>{_key_header(s)}"
                 "<th>Finding</th><th></th></tr>")
        for r in rs:
            fs = sorted([f for f in by_case[r["file"]] if f.label in SUMMARY_LABELS],
                        key=lambda f: (ORDER[f.label], -f.criticality))
            top = fs[0].label
            msg = "<br>".join(f"<span class='pill {CLS[f.label]}'>{ABBR[f.label]}</span> " + e(f.message)
                              + (" *" if f.provisional else "") for f in fs)
            a = _anchor(r["test"], r["file"])
            o.append(f"<tr><td><span class='pill {CLS[top]}' title='{e(top)}'>{ABBR[top]}</span></td>"
                     f"<td style='white-space:nowrap'><b>{e(r['test'])}</b></td>"
                     f"<td class='c'>{e(r['conditions'])}</td>{_key_cells(r)}"
                     f"<td class='msg'>{msg}</td><td><a href='#{a}' onclick=\"return openTest('{a}')\">details</a></td></tr>")
        o.append("</table></div></div>")
    o.append("<p class='note'>* provisional limit &mdash; to be confirmed against the gazetted CEA text.</p>")
    return "".join(o)


# ------------------------------------------------------------------ 2. dashboard
def section_dashboard(run: dict, res=None) -> str:
    o = ["<h2 class='sec' id='dash'><span class='num'>2</span>Dashboard</h2>", db._kpis(run)]
    o.append("<div class='row'><div class='card'><h2>Findings by study</h2><div class='d'>Count of findings per study</div>"
             "<div class='legend'><span><i class='nc'></i>Non-compliance</span><span><i class='obs'></i>Observation</span>"
             f"<span><i class='data'></i>Data issue</span></div>{db.bars_by_study(run)}</div>"
             "<div class='card'><h2>Tests submitted vs CTUIL list</h2><div class='d'>Time-domain plant-level tests received</div>"
             f"<div class='legend'><span><i class='cov'></i>received</span></div>{db.coverage_bars(run)}</div></div>")
    if res is not None:
        o.append(ov.section(res, res.criteria))
    o.append("<div class='card'><h2>Margin to limit</h2><div class='d'>Every checked metric as % of its limit &mdash; "
             "right of the dashed line is beyond the limit. Dot colour = finding raised. Hover for test and value. "
             "* provisional limit.</div><div class='legend'><span><i class='ok'></i>no finding</span>"
             "<span><i class='obs' style='border-radius:50%'></i>Observation</span>"
             f"<span><i class='nc' style='border-radius:50%'></i>Non-compliance</span></div>{db.margin_chart(run)}</div>")
    return "".join(o)


# ------------------------------------------------------------------ 3. RMS vs EMT
# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: expose every configured model-to-model response deviation in HTML.
# Remove this function and its call below to restore the previous benchmark view.
def _render_configured_cmp_findings(findings) -> str:
    fs = [f for f in findings if f.rule == "cmp_response"]
    if not fs:
        return ""
    fs.sort(key=lambda f: (f.test_id, f.window, f.metric))
    e = html.escape
    out = ["<div class='study'>Response deviations beyond configured thresholds</div>"
           "<div class='card' style='padding:0;overflow:hidden'><div class='tblwrap'><table class='kt'>"
           "<tr><th>Test pair</th><th>Response / metric</th><th>Window</th><th>Finding</th></tr>"]
    for f in fs:
        out.append(f"<tr><td><b>{e(f.test_id)}</b></td><td>{e(f.metric)}</td><td>{e(f.window)}</td>"
                   f"<td class='obs' title='{e(f.limit, quote=True)}'>{e(f.message)}</td></tr>")
    out.append("</table></div></div>")
    return "".join(out)
# END CODEX EXTENSION — 2026-12-03


def section_benchmark(res, pair_plots: Dict[tuple, str]) -> str:
    R = res.criteria["rules"]
    cw, ct = R["cmp_window"], R["cmp_timing"]
    by_name = {c.name: c for c in res.cases}
    pairs = defaultdict(list)
    for r in res.cmp_rows:
        pairs[(r.rms_case, r.emt_case)].append(r)
    fnd = defaultdict(list)
    for f in res.findings:
        if f.rule.startswith("cmp"):
            fnd[(f.case, f.metric)].append(f)
    o = ["<h2 class='sec' id='bench'><span class='num'>3</span>RMS (PSS/E) vs EMT (PSCAD) benchmarking</h2>"]
    o.append("<p class='lead'>Paired CTUIL tests are aligned at the event instant and compared window by window "
             "(IEC 61400-27-2 approach). Worst mean absolute error (MAE) across windows is shown; limits: "
             f"pre {cw['mae_pre']}, during {cw['mae_during']}, recovery {cw['mae_recovery']}, settling/steady "
             f"{cw['mae_settling']} pu; timing difference &le; {ct['max_diff_s']} s.</p>")
    total_pairs = sum(1 for t in cat.CATALOGUE if t.platform == "RMS" and t.pair)
    if not pairs:
        o.append(f"<div class='good'>No RMS/EMT pairs in this submission (the CTUIL list has {total_pairs} paired tests).</div>")
        return "".join(o)
    o.append("<div class='card' style='padding:0;overflow:hidden'><div class='tblwrap'><table class='kt'><tr>"
             "<th>Study</th><th>RMS &harr; EMT</th><th>Conditions</th><th>MAE P<small>pu, worst window</small></th>"
             "<th>MAE Q<small>pu, worst window</small></th><th>Max |&Delta;P|<small>pu</small></th>"
             "<th>&Delta; P recovery<small>s, RMS &minus; EMT</small></th><th>&Delta; Iq response<small>ms, RMS &minus; EMT</small></th>"
             "<th>Note</th><th></th></tr>")
    det_blocks = []
    for (rn, en), rows in sorted(pairs.items(), key=lambda kv: (cat.BY_ID[kv[1][0].rms_test].no)):
        rms, emt = by_name[rn], by_name[en]
        note = next((r.note for r in rows if r.note), "")

        def worst(sig):
            rr = [r for r in rows if r.signal == sig and r.window != "metric"]
            return max(rr, key=lambda r: r.mae) if rr else None

        cells = []
        for sig in ("P", "Q"):
            w = worst(sig)
            fs = [f for f in fnd[(rn, f"MAE_{sig}")]]
            if w is None:
                cells.append("<td class='n'>–</td>")
            elif fs:
                cells.append(f"<td class='n obs' title='{e(' | '.join(f.message for f in fs))}'>{w.mae:.3f} "
                             f"<span style='font-weight:400'>({e(w.window)})</span></td>")
            else:
                cells.append(f"<td class='n'>{w.mae:.3f} <span class='ok'>({e(w.window)})</span></td>")
        wp = [r for r in rows if r.signal == "P" and r.window != "metric"]
        cells.append(f"<td class='n'>{max(r.mxe for r in wp):.3f}</td>" if wp else "<td class='n'>–</td>")
        for m, scale in (("P_recovery_s", 1.0), ("Iq_response_ms", 1000.0)):
            r = next((x for x in rows if x.window == "metric" and x.signal == m), None)
            fs = fnd[(rn, m)]
            if r is None:
                cells.append("<td class='n'>–</td>")
            else:
                val = r.me * scale
                txt = f"{val:+.0f}" if scale > 1 else f"{val:+.2f}"
                cells.append(f"<td class='n obs' title='{e(' | '.join(f.message for f in fs))}'>{txt}</td>" if fs
                             else f"<td class='n'>{txt}</td>")
        a = f"p-{rms.test.id}-{emt.test.id}"
        o.append(f"<tr><td>{e(cat.CATEGORY_NAME[emt.test.category])}</td><td><b>{e(rms.test.id)} &harr; {e(emt.test.id)}</b></td>"
                 f"<td class='c'>{e(emt.test.describe())}</td>{''.join(cells)}<td class='c'>{e(note)}</td>"
                 f"<td><a href='#{a}' onclick=\"return openTest('{a}')\">graphs</a></td></tr>")
        det_blocks.append(f"<details id='{a}'><summary><b>{e(rms.test.id)} &harr; {e(emt.test.id)}</b> &mdash; "
                          f"{e(emt.test.describe())}</summary><div class='body'>{_img(pair_plots.get((rn, en)))}"
                          f"<p class='note'>Blue = RMS (PSS/E) {e(rn)}; orange = EMT (PSCAD) {e(en)}. "
                          "Shaded = EMT analysis windows.</p></div></details>")
    o.append("</table></div></div>")
    # Added 2026-12-03: display generic configured response-deviation findings.
    o.append(_render_configured_cmp_findings(res.findings))
    received = {c.test.id for c in res.cases if c.test}
    missing = [t for t in cat.CATALOGUE if t.platform == "RMS" and t.pair and
               ((t.id in received) != (t.pair in received))]
    if missing:
        o.append("<p class='note'>Pairs with only one side submitted: "
                 + ", ".join(f"{t.id}&harr;{t.pair}" for t in missing) + ".</p>")
    for txt in cat.KNOWN_LIST_ISSUES:
        o.append(f"<p class='note'>Note: {e(txt)}</p>")
    o.append("<div class='study'>Overlay graphs</div>" + "".join(det_blocks))
    return "".join(o)


# ------------------------------------------------------------------ 4. details
def section_details(res, krows, plot_paths: Dict[str, str]) -> str:
    by_case = defaultdict(list)
    for f in res.findings:
        if not f.rule.startswith("cmp"):
            by_case[f.case].append(f)
    krow_by_file = {r["file"]: (s, r) for s, rs in krows.items() for r in rs}
    o = ["<h2 class='sec' id='details'><span class='num'>4</span>Test details "
         "<a href='#' style='font-size:12px;font-weight:400' onclick='return openAll(true)'>expand all</a> "
         "<a href='#' style='font-size:12px;font-weight:400' onclick='return openAll(false)'>collapse all</a></h2>"]
    other = sorted([f for f in res.findings if f.label == "Data issue" and not f.rule.startswith("cmp")],
                   key=lambda f: (ORDER[f.label], -f.criticality))
    o.append("<details open><summary><b>Data and set-up issues</b> "
             f"<span class='pill data'>{sum(f.label == 'Data issue' for f in other)} DATA</span></summary><div class='body'>")
    if other:
        o.append("<ul class='flist'>")
        for f in other:
            o.append(f"<li><span class='pill {CLS[f.label]}'>{e(f.label)}</span> <b>{e(f.test_id)}</b> &mdash; {e(f.message)}"
                     f"{'<br><span class=where>Where to look: ' + e(LIKELY_CAUSE.get(f.rule, '')) + '</span>' if f.label == 'Observation' and LIKELY_CAUSE.get(f.rule) else ''}</li>")
        o.append("</ul>")
    else:
        o.append("<p class='note'>None.</p>")
    o.append("</div></details>")

    groups = defaultdict(list)
    for c in res.cases:
        groups[c.det.category if c.det and c.det.category else "UNIDENTIFIED"].append(c)
    for s in STUDIES + ["UNIDENTIFIED"]:
        cs = sorted(groups.get(s, []), key=lambda c: (c.test.platform, c.test.no) if c.test else ("Z", 0))
        if not cs:
            continue
        cnt = Counter(f.label for c in cs for f in by_case[c.name])
        badges = " ".join(f"<span class='pill {CLS[l]}'>{cnt[l]} {ABBR[l]}</span>" for l in ORDER if cnt.get(l))
        name = cat.CATEGORY_NAME.get(s, "Not identified")
        o.append(f"<details><summary><b>{e(name)}</b> <span class='note'>({len(cs)} tests)</span> {badges}</summary><div class='body'>")
        for c in cs:
            fs = sorted(by_case[c.name], key=lambda f: (ORDER[f.label], -f.criticality))
            tid = c.test.id if c.test else "?"
            a = _anchor(tid, c.name)
            labs = Counter(f.label for f in fs)
            pills = " ".join(f"<span class='pill {CLS[l]}'>{labs[l]} {ABBR[l]}</span>" for l in ORDER if labs.get(l))
            o.append(f"<details id='{a}'><summary><b>{e(tid)}</b> &mdash; {e(c.test.describe() if c.test else '')} "
                     f"<span class='note'>{e(c.name)}</span> {pills}</summary><div class='body'>")
            if c.error:
                o.append(f"<p>{e(c.error.splitlines()[0])}</p></div></details>")
                continue
            o.append(_img(plot_paths.get(c.name)))
            if c.name in krow_by_file:
                ks, kr = krow_by_file[c.name]
                o.append(f"<div class='tblwrap'><table class='kt'><tr>{_key_header(ks)}</tr><tr>{_key_cells(kr)}</tr></table></div>")
            if fs:
                o.append("<ul class='flist'>" + "".join(
                    f"<li><span class='pill {CLS[f.label]}'>{e(f.label)}</span> {e(f.message)}"
                    f"{' *' if f.provisional else ''} <span class='where'>&middot; {e(f.clause)}</span></li>" for f in fs) + "</ul>")
            d = c.det
            times = ", ".join(f"{k} = {v:.3f} s" for k, v in d.times.items() if v is not None)
            o.append(f"<p class='note'>Detected {e(d.category)}; {e(times)}. Windows: "
                     + "; ".join(f"{e(k)} {a_:.2f}&ndash;{b_:.2f} s" for k, (a_, b_) in d.windows.items())
                     + f". Identification confidence: {e(d.match.confidence if d.match else '-')}"
                     + (f" ({e(d.match.note)})" if d.match and d.match.note else "") + ".</p>")
            o.append("<details class='inner'><summary>All metrics</summary><div class='tblwrap'><table class='kt'>"
                     "<tr><th>Window</th><th>Metric</th><th>Value</th><th>Unit</th><th>Definition / note</th></tr>")
            fm = defaultdict(list)
            for f in fs:
                fm[f.metric].append(f)
            for m in c.metric_list:
                cl = ""
                if fm.get(m.name):
                    top = min(fm[m.name], key=lambda f: ORDER[f.label])
                    cl = f" {CLS[top.label]}"
                o.append(f"<tr><td>{e(m.window)}</td><td>{e(m.name)}</td><td class='n{cl}'>{_fmt(m.value, 4)}</td>"
                         f"<td>{e(m.unit)}</td><td class='c' style='max-width:none'>{e(METRIC_DEFS.get(m.name, ('', '', ''))[2])}"
                         f"{' &mdash; <i>' + e(m.note) + '</i>' if m.note else ''}</td></tr>")
            o.append("</table></div></details></div></details>")
        o.append("</div></details>")
    return "".join(o)


def write_main_report(res, path: str, plot_paths: Optional[Dict[str, str]] = None,
                      pair_plots: Optional[Dict[tuple, str]] = None, label: str = "", images: str = "link") -> str:
    IMAGE_MODE.update(mode=images, html_dir=os.path.dirname(os.path.abspath(path)))
    run = db.export_run(res, label)
    krows = key_rows(res)
    proj = res.project
    o = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>CON-4 Review Report</title><style>{CSS}</style><script>{JS_OPEN}</script></head>"
         "<body><div class='viz-root'><div class='wrap'>"]
    o.append(f"<div class='top'><div><h1>CON-4 Review &mdash; {e(proj.get('project_name', ''))}</h1>"
             f"<div class='sub'>{e(label + ' · ') if label else ''}{proj.get('connectivity_quantum_mw')} MW &middot; POI "
             f"{proj.get('vbase_kv')} kV &middot; CTUIL List of Studies Rev.0 (09.03.2025) &middot; criteria v"
             f"{e(res.criteria.get('version'))} &middot; generated {_dt.datetime.now():%d-%m-%Y %H:%M}</div></div></div>")
    if "SYNTHETIC" in str(proj.get("project_name", "")).upper():
        o.append("<div class='demo'>DEMO DATA &mdash; synthetic files with deliberately planted problems, not plant results.</div>")
    o.append("<nav class='toc'><a href='#nc'>1 Non-compliance &amp; observation summary</a><a href='#dash'>2 Dashboard</a>"
             "<a href='#bench'>3 RMS vs EMT benchmarking</a><a href='#details'>4 Test details</a></nav>")
    o.append(section_nc(res, krows))
    o.append(section_dashboard(run, res))
    o.append(section_benchmark(res, pair_plots or {}))
    o.append(section_details(res, krows, plot_paths or {}))
    o.append("<div class='foot'>Flags only &mdash; not a compliance certificate. The final compliance decision rests with CTUIL.</div>")
    o.append(f"</div></div><div id='tt' role='tooltip'></div><script>{db.JS}</script></body></html>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(o))
    return path
