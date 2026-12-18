"""
Self-contained HTML metrics report, grouped by study (LVRT, HVRT, operating
frequency, rated output, frequency response, IFR, ramp, Q capability).
Deviating metrics are colour-highlighted; nothing is labelled as compliant.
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
from .metrics import METRIC_DEFS
from .rules import LIKELY_CAUSE

ORDER = {"Non-compliance": 0, "Observation": 1, "Data issue": 2}
CLS = {"Non-compliance": "nc", "Observation": "obs", "Data issue": "data"}

DISCLAIMER = ("This report flags non-compliances, observations and data issues only. It does not certify "
              "compliance: a metric without a highlight is simply reported. The final compliance decision "
              "rests with CTUIL.")


def _lim(R, rule, key, fmt="{:g}"):
    try:
        return fmt.format(R[rule][key])
    except KeyError:
        return "?"


def groups(R) -> List[dict]:
    """Study sections: (metric, header, limit text, decimals)."""
    iq = f"&le; {_lim(R, 'iq_response', 'max_ms')} ms"
    prec = f"&le; {_lim(R, 'p_recovery', 'within_s')} s"
    return [
        dict(key="LVRT", title="Low Voltage Ride Through (LVRT)", clause=cat.CLAUSE["LVRT"],
             graphs="V at POI &rarr; Iq &rarr; P",
             cols=[("ride", "Ride-through", "no trip", None), ("V_event", "Retained V", "pu (target)", 3),
                   ("event_duration", "Dip duration", "s (target)", 3), ("delta_Iq", "&Delta;Iq", "pu, &gt; 0", 3),
                   ("Iq_response_ms", "Iq response", iq, 0), ("blocking_ms", "Current blocked", "ms", 0),
                   ("P_recovery_s", "P recovery 90%", prec, 2), ("Iq_release_s", "Iq release", "s", 2),
                   ("damping_ratio_P", "Damping &zeta;", f"&ge; {_lim(R, 'damping', 'min_zeta')}", 3),
                   ("P_final_dev", "Final &Delta;P", "pu", 3), ("I2_during", "I2 (unbal.)", "pu", 3)]),
        dict(key="HVRT", title="High Voltage Ride Through (HVRT)", clause=cat.CLAUSE["HVRT"],
             graphs="V at POI &rarr; Iq &rarr; P",
             cols=[("ride", "Ride-through", "no trip", None), ("V_event", "Applied V", "pu (target)", 3),
                   ("event_duration", "Duration", "s (blank = continuous)", 3),
                   ("delta_Iq", "&Delta;Iq", "pu, &lt; 0 (absorb)", 3), ("Iq_response_ms", "Iq response", iq, 0),
                   ("P_during_pct", "P held", f"&ge; {float(R['p_held_hvrt']['min_frac']) * 100:g} %", 1),
                   ("P_recovery_s", "P recovery 90%", prec, 2),
                   ("damping_ratio_P", "Damping &zeta;", f"&ge; {_lim(R, 'damping', 'min_zeta')}", 3),
                   ("PQ_drift_last5s", "P/Q drift (cont.)", "&le; 0.02 pu", 3)]),
        dict(key="FRANGE", title="Operating frequency range (47.5&ndash;52 Hz)", clause=cat.CLAUSE["FRANGE"],
             graphs="f &rarr; P &rarr; Q",
             cols=[("ride", "Stayed connected", "no trip", None), ("f_applied", "Frequency", "Hz", 2),
                   ("P0", "P0", "pu", 3), ("P_dev_max", "Max |&Delta;P|",
                                           f"&le; {_lim(R, 'frange_p_constant', 'tol_pu')} pu (flag off)", 3),
                   ("time_at_f", "Time at f", "s", 1)]),
        dict(key="RATED", title="Rated output at 49.5&ndash;50.5 Hz, 0.95&ndash;1.05 pu", clause=cat.CLAUSE["RATED"],
             graphs="f &rarr; P &rarr; Q",
             cols=[("ride", "Stayed connected", "no trip", None), ("f_applied", "Frequency", "Hz", 2),
                   ("V0", "V POI", "pu", 3), ("P_rated", "P at new f", f"&ge; {_lim(R, 'rated_output', 'min_pu')} pu", 3),
                   ("pf_achieved", "Power factor", "0.95 &plusmn; 0.01", 3)]),
        dict(key="FR", title="Frequency response (droop 3&ndash;6%)", clause=cat.CLAUSE["FR"],
             graphs="f &rarr; P &rarr; &Delta;P vs &Delta;f",
             cols=[("f_applied", "Step to", "Hz", 3), ("P0", "P0", "pu", 2),
                   ("dP_deadband", "&Delta;P in dead band", f"&le; {_lim(R, 'fr_deadband', 'max_dp_pu')} pu", 3),
                   ("dP_final", "&Delta;P final", "pu", 3),
                   ("droop_pct", "Droop", f"{_lim(R, 'fr_droop', 'min_pct')}&ndash;{_lim(R, 'fr_droop', 'max_pct')} %", 2),
                   ("fr_delay_s", "Delay", "s", 2), ("fr_rise_s", "Rise 10&ndash;90%", "s", 2),
                   ("fr_settling_s", "Settling", f"&le; {_lim(R, 'fr_settling', 'max_s')} s", 1)]),
        dict(key="IFR", title="Immediate frequency response (&ge;10% within 1 s)", clause=cat.CLAUSE["IFR"],
             graphs="f &rarr; P &rarr; &Delta;P% first 3 s",
             cols=[("f_applied", "Step to", "Hz", 3), ("P0", "P0", "pu", 2), ("headroom_pu", "Headroom", "pu", 3),
                   ("dP_1s_pct", "&Delta;P at 1 s", f"&ge; {_lim(R, 'ifr', 'min_pct')} % Pmax", 2),
                   ("t_10pct_s", "Time to 10%", "&le; 1 s", 2)]),
        dict(key="RAMP", title="Active power set-point &amp; ramp (&lt;10%/min)", clause=cat.CLAUSE["RAMP"],
             graphs="P set-point &rarr; P &rarr; ramp rate",
             cols=[("ramp_dP", "&Delta;P", "pu", 3),
                   ("ramp_rate_pct_min", "Ramp rate", f"&le; {_lim(R, 'ramp_rate', 'max_pct_per_min')} %/min", 2),
                   ("ramp_rate_max_pct_min", "Max 5 s rate", "%/min", 2), ("ramp_linearity_r2", "Linearity R&sup2;", "", 3),
                   ("ramp_overshoot_pct", "Overshoot", f"&le; {_lim(R, 'ramp_overshoot', 'max_pct')} %", 1),
                   ("ramp_setpoint_err", "Set-point error", "pu", 3)]),
        dict(key="QCAP", title="Reactive power capability", clause=cat.CLAUSE["QCAP"],
             graphs="V at POI &rarr; Q &rarr; P&ndash;Q diagram",
             cols=[("V0", "V POI", "pu", 3), ("P_during_qcap", "P", "pu", 3), ("Q_max", "Q max (cap.)", "&ge; +Q req.", 3),
                   ("Q_min", "Q min (ind.)", "&le; &minus;Q req.", 3), ("Q_required", "Q required", "pu at 0.95 pf", 3),
                   ("V_at_Qmax", "V at Q max", "pu", 3), ("V_at_Qmin", "V at Q min", "pu", 3)]),
    ]


def _fmt(v, d):
    if v is None:
        return ""
    if isinstance(v, float):
        if math.isnan(v):
            return ""
        if math.isinf(v):
            return "never"
        if d is None:
            return f"{v:.3g}"
        return f"{v:.{d}f}"
    return html.escape(str(v))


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


CSS = """
:root{--bg:#f6f7f9;--card:#ffffff;--ink:#1d2433;--muted:#5d6678;--line:#e3e6ec;--head:#1f3864;--headink:#fff;
--nc-bg:#fde2e1;--nc-ink:#a3160c;--obs-bg:#fef0c7;--obs-ink:#8a4b05;--data-bg:#e7e9ee;--data-ink:#3b4252;
--ok-bg:transparent;--chip:#eef1f6;--link:#1f4fbf;--tile:#ffffff;--tile-empty:#f0f1f4}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#12151b;--card:#1b1f27;--ink:#e6e9ef;--muted:#9aa3b2;
--line:#2c323d;--head:#26324d;--headink:#e6e9ef;--nc-bg:#4a1b1b;--nc-ink:#ffb4ab;--obs-bg:#4a3a12;--obs-ink:#ffd27a;
--data-bg:#30353f;--data-ink:#cfd4dc;--chip:#262b35;--link:#8ab4ff;--tile:#1b1f27;--tile-empty:#23272f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{background:var(--head);color:var(--headink);padding:18px 24px}header h1{margin:0 0 4px;font-size:20px}
header .sub{opacity:.85;font-size:13px}
nav{position:sticky;top:0;z-index:5;background:var(--card);border-bottom:1px solid var(--line);padding:8px 16px;
display:flex;flex-wrap:wrap;gap:6px;align-items:center}
nav a{color:var(--link);text-decoration:none;padding:3px 9px;border-radius:12px;background:var(--chip);font-size:12.5px}
nav label{margin-left:auto;font-size:12.5px;color:var(--muted)}
main{max-width:1500px;margin:0 auto;padding:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:0 0 16px}
h2{font-size:17px;margin:0 0 4px}h3{font-size:14px;margin:14px 0 6px}
.meta{color:var(--muted);font-size:12.5px;margin-bottom:10px}
.kpis{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0}
.kpi{border:1px solid var(--line);border-radius:8px;padding:8px 14px;min-width:120px}
.kpi b{display:block;font-size:20px}.kpi span{color:var(--muted);font-size:12px}
.kpi.nc{background:var(--nc-bg);color:var(--nc-ink)}.kpi.obs{background:var(--obs-bg);color:var(--obs-ink)}
.kpi.data{background:var(--data-bg);color:var(--data-ink)}
.legend span{display:inline-block;padding:2px 8px;border-radius:4px;margin-right:6px;font-size:12px}
.tbl{width:100%;border-collapse:collapse;font-size:12.5px}
.tblwrap{overflow-x:auto}
.tbl th{background:var(--head);color:var(--headink);text-align:left;padding:6px 8px;font-weight:600;vertical-align:bottom;white-space:nowrap}
.tbl th small{display:block;font-weight:400;opacity:.85}
.tbl td{padding:5px 8px;border-bottom:1px solid var(--line);vertical-align:top}
.tbl td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.nc{background:var(--nc-bg);color:var(--nc-ink);font-weight:600}
.obs{background:var(--obs-bg);color:var(--obs-ink);font-weight:600}
.data{background:var(--data-bg);color:var(--data-ink);font-weight:600}
td.nc,td.obs,td.data{cursor:help}
.tag{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11.5px;font-weight:600}
.small{font-size:11.5px;color:var(--muted)}
.cond{max-width:280px}
.flist{list-style:none;padding:0;margin:6px 0}.flist li{padding:4px 0;border-bottom:1px dashed var(--line)}
details{border:1px solid var(--line);border-radius:8px;margin:8px 0;background:var(--card)}
summary{cursor:pointer;padding:8px 12px;font-weight:600}
details .body{padding:0 12px 12px}
img.graph{max-width:100%;border:1px solid var(--line);border-radius:6px;background:#fff}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(54px,1fr));gap:4px}
.tile{border:1px solid var(--line);border-radius:5px;padding:4px 2px;text-align:center;font-size:11px;background:var(--tile)}
.tile.nc{background:var(--nc-bg)}.tile.obs{background:var(--obs-bg)}.tile.data{background:var(--data-bg)}
.tile.empty{background:var(--tile-empty);color:var(--muted);border-style:dashed}
.tile.pq{background:repeating-linear-gradient(45deg,var(--tile-empty),var(--tile-empty) 4px,var(--tile) 4px,var(--tile) 8px);color:var(--muted)}
.cols2{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:900px){.cols2{grid-template-columns:1fr}}
.hide-clean tr.clean{display:none}
.demo{background:var(--nc-bg);color:var(--nc-ink);padding:8px 12px;border-radius:8px;margin-bottom:12px;font-weight:600}
footer{color:var(--muted);font-size:12px;text-align:center;padding:16px}
@media print{nav{display:none}details{page-break-inside:avoid}details[open] summary~*{display:block}}
"""

JS = """
function toggleClean(cb){document.querySelectorAll('.studytbl').forEach(t=>t.classList.toggle('hide-clean',cb.checked));}
function openAll(open){document.querySelectorAll('details').forEach(d=>d.open=open);}
"""


def write_html(res, path: str, plot_paths: Optional[Dict[str, str]] = None, images: str = "link") -> str:
    IMAGE_MODE.update(mode=images, html_dir=os.path.dirname(os.path.abspath(path)))
    proj, crit = res.project, res.criteria
    R = crit["rules"]
    plot_paths = plot_paths or {}
    finds = sorted(res.findings, key=lambda f: (ORDER.get(f.label, 3), -f.criticality))
    labels = Counter(f.label for f in finds)
    by_case_metric: Dict[tuple, list] = defaultdict(list)
    by_case: Dict[str, list] = defaultdict(list)
    for f in finds:
        if not f.rule.startswith("cmp"):           # RMS-vs-EMT findings live in their own section
            by_case_metric[(f.case, f.metric)].append(f)
            by_case[f.case].append(f)
    cases_by_cat = defaultdict(list)
    for c in res.cases:
        k = c.det.category if (c.det and c.det.category) else "UNIDENTIFIED"
        cases_by_cat[k].append(c)
    for k in cases_by_cat:
        cases_by_cat[k].sort(key=lambda c: (c.test.platform, c.test.no) if c.test else ("Z", 0))
    G = groups(R)
    td_tests = [t for t in cat.CATALOGUE if t.category in cat.TIME_DOMAIN]
    received = {c.test.id for c in res.cases if c.test}

    out: List[str] = []
    w = out.append
    w("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
      "<meta name='viewport' content='width=device-width,initial-scale=1'>"
      f"<title>CON-4 Metrics Report</title><style>{CSS}</style><script>{JS}</script></head><body>")
    w(f"<header><h1>CON-4 Metrics Report &mdash; {html.escape(str(proj.get('project_name', '')))}</h1>"
      f"<div class='sub'>Connectivity quantum {proj.get('connectivity_quantum_mw')} MW &middot; POI {proj.get('vbase_kv')} kV "
      f"&middot; CTUIL List of Studies Rev.0 (09.03.2025) &middot; criteria: {html.escape(str(crit.get('profile')))} "
      f"(v {html.escape(str(crit.get('version')))}) &middot; generated {_dt.datetime.now():%d-%m-%Y %H:%M}</div></header>")
    # nav
    w("<nav><a href='#overview'>Overview</a>")
    for g in G:
        if cases_by_cat.get(g["key"]):
            n = Counter(f.label for c in cases_by_cat[g["key"]] for f in by_case[c.name])
            mark = " &#9679;" if n.get("Non-compliance") else ""
            w(f"<a href='#{g['key']}'>{g['title'].split('(')[0].strip()}{mark}</a>")
    w("<a href='#cmp'>RMS vs EMT</a><a href='#data'>Data issues</a><a href='#coverage'>Coverage</a>"
      "<label><input type='checkbox' onchange='toggleClean(this)'> only rows with highlights</label>"
      "<a href='#' onclick='openAll(true);return false'>expand all</a></nav><main>")

    if "SYNTHETIC" in str(proj.get("project_name", "")).upper():
        w("<div class='demo'>DEMO DATA &mdash; generated synthetic files with deliberately planted problems; "
          "not plant results.</div>")

    # ---------------------------------------------------------------- overview
    w("<section class='card' id='overview'><h2>Overview</h2>")
    w("<div class='kpis'>"
      f"<div class='kpi'><b>{len(res.cases)}</b><span>files analysed</span></div>"
      f"<div class='kpi'><b>{len(received & {t.id for t in td_tests})} / {len(td_tests)}</b><span>CTUIL time-domain tests covered</span></div>"
      f"<div class='kpi nc'><b>{labels.get('Non-compliance', 0)}</b><span>Non-compliance</span></div>"
      f"<div class='kpi obs'><b>{labels.get('Observation', 0)}</b><span>Observation</span></div>"
      f"<div class='kpi data'><b>{labels.get('Data issue', 0)}</b><span>Data issue</span></div></div>")
    w("<div class='legend small'><span class='nc'>Non-compliance</span> limit breached "
      "<span class='obs'>Observation</span> close to the limit / needs explanation "
      "<span class='data'>Data issue</span> set-up or data problem &nbsp; Hover a highlighted cell for the finding.</div>")
    w(f"<p class='small'>{DISCLAIMER}</p>")
    w("<div class='cols2'><div><h3>By study</h3><table class='tbl'><tr><th>Study</th><th>Files</th>"
      "<th>Non-compl.</th><th>Observ.</th><th>Data</th></tr>")
    for g in G:
        cs = cases_by_cat.get(g["key"], [])
        if not cs:
            continue
        n = Counter(f.label for c in cs for f in by_case[c.name])
        cell = lambda lab: (f"<td class='num {CLS[lab]}'>{n[lab]}</td>" if n.get(lab) else "<td class='num'>&ndash;</td>")
        w(f"<tr><td><a href='#{g['key']}'>{g['title']}</a></td><td class='num'>{len(cs)}</td>"
          f"{cell('Non-compliance')}{cell('Observation')}{cell('Data issue')}</tr>")
    w("</table></div><div><h3>Top focus areas</h3><ul class='flist'>")
    for x in [x for x in res.focus if x["label"] != "Data issue"][:7]:
        w(f"<li><span class='tag {CLS[x['label']]}'>{x['label']}</span> <b>{html.escape(x['tests'])}</b> &mdash; "
          f"{html.escape(x['worst'])}<br><span class='small'>Where to look: {html.escape(x['likely_cause'])}</span></li>")
    w("</ul></div></div></section>")

    # ---------------------------------------------------------------- study sections
    for g in G:
        cs = cases_by_cat.get(g["key"], [])
        if not cs:
            continue
        n = Counter(f.label for c in cs for f in by_case[c.name])
        w(f"<section class='card' id='{g['key']}'><h2>{g['title']}</h2>"
          f"<div class='meta'>{html.escape(g['clause'])} &middot; graphs: {g['graphs']} &middot; {len(cs)} file(s) &middot; "
          f"<span class='tag nc'>{n.get('Non-compliance', 0)} NC</span> "
          f"<span class='tag obs'>{n.get('Observation', 0)} OBS</span> "
          f"<span class='tag data'>{n.get('Data issue', 0)} DATA</span></div>")
        w("<div class='tblwrap'><table class='tbl studytbl'><tr><th>Test</th><th>Conditions (CTUIL list)<small>file</small></th>")
        for _k, h, lim, _d in g["cols"]:
            w(f"<th>{h}<small>{lim}</small></th>")
        w("<th>Other findings<small>set-up, data, K.1</small></th></tr>")
        for c in cs:
            row_labels = [f.label for f in by_case[c.name]]
            cls = "" if row_labels else " class='clean'"
            tid = c.test.id if c.test else "?"
            conf = c.det.match.confidence if c.det and c.det.match else ""
            w(f"<tr{cls}><td><b>{tid}</b><br><span class='small'>{c.sig.platform} &middot; id {conf}</span></td>"
              f"<td class='cond'>{html.escape(c.test.describe() if c.test else '')}<br>"
              f"<span class='small'>{html.escape(c.name)}</span></td>")
            for k, _h, _lim, d in g["cols"]:
                if k == "ride":
                    fs = [f for f in by_case[c.name] if f.rule == "ride_through"]
                    if fs:
                        w(f"<td class='nc' title='{html.escape(fs[0].message)}'>TRIPPED</td>")
                    else:
                        w("<td class='num'>&ndash;</td>")
                    continue
                m = c.metrics.get(k)
                v = m.value if m else None
                fs = by_case_metric.get((c.name, k), [])
                note = m.note if m else ""
                if fs:
                    top = min(fs, key=lambda f: ORDER[f.label])
                    tip = " | ".join(f"{f.label}: {f.message}" for f in fs)
                    w(f"<td class='num {CLS[top.label]}' title='{html.escape(tip)}'>{_fmt(v, d) or '&#9888;'}</td>")
                else:
                    t = f" title='{html.escape(note)}'" if note else ""
                    w(f"<td class='num'{t}>{_fmt(v, d) if m else '<span class=small>&ndash;</span>'}"
                      f"{' <span class=small>*</span>' if note else ''}</td>")
            shown = {k for k, *_ in g["cols"]}
            ofs = [f for f in by_case[c.name] if f.metric not in shown and f.rule != "ride_through"]
            if ofs:
                top = min(ofs, key=lambda f: ORDER[f.label])
                tip = " | ".join(f"{f.label}: {f.message}" for f in ofs)
                w(f"<td class='{CLS[top.label]}' title='{html.escape(tip)}'>{len(ofs)} finding(s)</td>")
            else:
                w("<td class='num'>&ndash;</td>")
            w("</tr>")
        w("</table></div><p class='small'>* note on the value (hover). Blank = not applicable / not measurable.</p>")
        # findings of this study
        sfs = [f for c in cs for f in by_case[c.name]]
        if sfs:
            w("<h3>Findings</h3><ul class='flist'>")
            for f in sorted(sfs, key=lambda f: (ORDER[f.label], -f.criticality)):
                prov = " <span class='small'>(provisional limit)</span>" if f.provisional else ""
                w(f"<li><span class='tag {CLS[f.label]}'>{f.label}</span> <b>{f.test_id}</b> &mdash; "
                  f"{html.escape(f.message)}{prov}<br><span class='small'>{html.escape(f.clause)}"
                  f"{' &middot; where to look: ' + html.escape(LIKELY_CAUSE.get(f.rule, '')) if LIKELY_CAUSE.get(f.rule) else ''}"
                  f"</span></li>")
            w("</ul>")
        # per-case details
        w("<h3>Graphs and all metrics per test</h3>")
        for c in cs:
            labs = Counter(f.label for f in by_case[c.name])
            tags = "".join(f" <span class='tag {CLS[l]}'>{labs[l]} {('NC' if l == 'Non-compliance' else 'OBS' if l == 'Observation' else 'DATA')}</span>"
                           for l in ("Non-compliance", "Observation", "Data issue") if labs.get(l))
            w(f"<details><summary>{c.test.id if c.test else '?'} &mdash; {html.escape(c.name)}{tags}</summary><div class='body'>")
            w(_img(plot_paths.get(c.name)))
            d = c.det
            times = ", ".join(f"{k} = {v:.3f} s" for k, v in d.times.items() if v is not None)
            w(f"<p class='small'>Detected: {d.category}, {times}. Windows: "
              + "; ".join(f"{k} {a:.2f}&ndash;{b:.2f} s" for k, (a, b) in d.windows.items())
              + f". Match confidence: {d.match.confidence if d.match else '-'}"
              + (f" ({html.escape(d.match.note)})" if d.match and d.match.note else "") + "</p>")
            w("<div class='tblwrap'><table class='tbl'><tr><th>Window</th><th>Metric</th><th>Value</th><th>Unit</th>"
              "<th>Definition / note</th></tr>")
            for m in c.metric_list:
                fs = by_case_metric.get((c.name, m.name), [])
                cl = f" {CLS[min(fs, key=lambda f: ORDER[f.label]).label]}" if fs else ""
                tip = f" title='{html.escape(' | '.join(f.message for f in fs))}'" if fs else ""
                defin = METRIC_DEFS.get(m.name, ("", "", ""))[2]
                w(f"<tr><td>{m.window}</td><td>{m.name}</td><td class='num{cl}'{tip}>{_fmt(m.value, None)}</td>"
                  f"<td>{html.escape(m.unit)}</td><td class='small'>{html.escape(defin)}"
                  f"{' &mdash; <i>' + html.escape(m.note) + '</i>' if m.note else ''}</td></tr>")
            w("</table></div></div></details>")
        w("</section>")

    # ---------------------------------------------------------------- unidentified
    if cases_by_cat.get("UNIDENTIFIED"):
        w("<section class='card'><h2>Files not identified</h2><ul class='flist'>")
        for c in cases_by_cat["UNIDENTIFIED"]:
            msg = "; ".join(f.message for f in by_case[c.name]) or c.error
            w(f"<li><span class='tag data'>Data issue</span> {html.escape(c.name)} &mdash; {html.escape(msg)}</li>")
        w("</ul></section>")

    # ---------------------------------------------------------------- RMS vs EMT
    w("<section class='card' id='cmp'><h2>RMS (PSS/E) vs EMT (PSCAD)</h2>"
      "<div class='meta'>Paired CTUIL tests aligned at the event instant; mean absolute error per window "
      f"(limits: pre {R['cmp_window']['mae_pre']}, during {R['cmp_window']['mae_during']}, recovery "
      f"{R['cmp_window']['mae_recovery']}, settling {R['cmp_window']['mae_settling']} pu). Timing difference "
      f"limit {R['cmp_timing']['max_diff_s']} s.</div>")
    pairs = defaultdict(list)
    for r in res.cmp_rows:
        pairs[(r.rms_test, r.emt_test)].append(r)
    if not pairs:
        w("<p class='small'>No RMS/EMT pairs in this submission.</p>")
    else:
        w("<div class='tblwrap'><table class='tbl'><tr><th>Pair</th><th>Window</th><th>MAE P<small>pu</small></th>"
          "<th>MAE Q<small>pu</small></th><th>MAE V<small>pu</small></th><th>MAE Iq<small>pu</small></th>"
          "<th>Max |&Delta;P|<small>pu</small></th><th>Note</th></tr>")
        cmp_find = {(f.test_id, f.window, f.metric): f for f in res.findings if f.rule.startswith("cmp")}
        for (rt, et), rows in pairs.items():
            byw = defaultdict(dict)
            for r in rows:
                byw[r.window][r.signal] = r
            for wn, sigs in byw.items():
                if wn == "metric":
                    for s, r in sigs.items():
                        f = cmp_find.get((rt, "metric", s))
                        cl = f" class='num {CLS[f.label]}' title='{html.escape(f.message)}'" if f else " class='num'"
                        w(f"<tr><td>{rt} &harr; {et}</td><td>timing</td><td colspan='5'>{s}: RMS &minus; EMT = "
                          f"<span{cl}>{r.me:+.3f} s</span></td><td class='small'>{html.escape(r.note)}</td></tr>")
                    continue
                cells = []
                for s in ("P", "Q", "V", "Iq"):
                    r = sigs.get(s)
                    f = cmp_find.get((rt, wn, f"MAE_{s}"))
                    if r is None:
                        cells.append("<td class='num'>&ndash;</td>")
                    elif f:
                        cells.append(f"<td class='num {CLS[f.label]}' title='{html.escape(f.message)}'>{r.mae:.3f}</td>")
                    else:
                        cells.append(f"<td class='num'>{r.mae:.3f}</td>")
                mx = sigs.get("P").mxe if sigs.get("P") else float("nan")
                note = next((r.note for r in sigs.values() if r.note), "")
                w(f"<tr><td>{rt} &harr; {et}</td><td>{wn}</td>{''.join(cells)}<td class='num'>{_fmt(mx, 3)}</td>"
                  f"<td class='small'>{html.escape(note)}</td></tr>")
        w("</table></div>")
    for txt in cat.KNOWN_LIST_ISSUES:
        w(f"<p class='small'>Note: {html.escape(txt)}</p>")
    w("</section>")

    # ---------------------------------------------------------------- data issues
    dfs = [f for f in finds if f.label == "Data issue"]
    w("<section class='card' id='data'><h2>Data and set-up issues</h2>")
    if dfs:
        w("<ul class='flist'>")
        for f in dfs:
            w(f"<li><span class='tag data'>Data issue</span> <b>{f.test_id}</b> {html.escape(f.case)} &mdash; "
              f"{html.escape(f.message)}</li>")
        w("</ul>")
    else:
        w("<p class='small'>None.</p>")
    w("</section>")

    # ---------------------------------------------------------------- coverage
    w("<section class='card' id='coverage'><h2>Coverage of the CTUIL list (117 plant-level tests)</h2>"
      "<div class='legend small'><span class='nc'>has Non-compliance</span><span class='obs'>has Observation</span>"
      "<span class='data'>Data issue only</span><span style='border:1px solid var(--line)'>received, no highlight</span>"
      "<span style='border:1px dashed var(--line)'>not submitted</span><span>hatched = power quality (not assessed here)</span></div>")
    cov = {r["test"]: r for r in res.coverage}
    for pl, title in (("EMT", "Section F &mdash; EMT (PSCAD), 77 tests"), ("RMS", "Section G &mdash; RMS (PSS/E), 40 tests")):
        w(f"<h3>{title}</h3><div class='grid'>")
        for t in [t for t in cat.CATALOGUE if t.platform == pl]:
            r = cov[t.id]
            tip = html.escape(f"{t.id}: {t.describe()} | {r['status']}" + (f" | {r['files']}" if r['files'] else ""))
            if t.category not in cat.TIME_DOMAIN:
                cl = "tile pq"
            elif r["status"].startswith("Not submitted"):
                cl = "tile empty"
            elif r["non_compliance"]:
                cl = "tile nc"
            elif r["observation"]:
                cl = "tile obs"
            elif r["data_issue"]:
                cl = "tile data"
            else:
                cl = "tile"
            w(f"<div class='{cl}' title='{tip}'>{t.no}<br><span class='small'>{t.category}</span></div>")
        w("</div>")
    w("</section></main>")
    w(f"<footer>{DISCLAIMER}</footer></body></html>")

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(out))
    return path
