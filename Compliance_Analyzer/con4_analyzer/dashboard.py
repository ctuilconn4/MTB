"""
One-page dashboard (self-contained HTML, inline SVG, no internet needed).

Single submission:   written automatically by every run  ->  <out>_dashboard.html
Portfolio / trend:   python -m con4_analyzer.dashboard run1_results.json run2_results.json --out portfolio.html
                     (each run writes <out>_results.json; pass several to compare projects or revisions)
"""
from __future__ import annotations

import argparse
import datetime as _dt
import html
import json
import math
import os
import sys
from collections import Counter, defaultdict
from typing import Dict, List

from . import catalogue as cat
from .rules import LIKELY_CAUSE

LABELS = ("Non-compliance", "Observation", "Data issue")
ICON = {"Non-compliance": "&#10006;", "Observation": "&#9650;", "Data issue": "&#9679;"}
KEY = {"Non-compliance": "nc", "Observation": "obs", "Data issue": "data"}
ORDER = {l: i for i, l in enumerate(LABELS)}
STUDY_ORDER = ["LVRT", "HVRT", "FRANGE", "RATED", "FR", "IFR", "RAMP", "QCAP"]
SHORT = {"LVRT": "LVRT", "HVRT": "HVRT", "FRANGE": "Operating freq. range", "RATED": "Rated output (V/f)",
         "FR": "Frequency response", "IFR": "Immediate freq. response", "RAMP": "Ramp / set-point",
         "QCAP": "Q capability"}
REQ_NAME = {
    "iq_response": "Iq response time", "delta_iq_required": "\u0394Iq vs required (K\u00b7\u0394V)", "p_recovery": "P recovery after fault", "fr_droop": "Droop",
    "ramp_rate": "Ramp rate", "ifr": "IFR: ΔP within 1 s", "qcap": "Q capability",
    "rated_output": "Rated output at V/f", "damping": "Post-event damping ζ",
    "p_held_hvrt": "P held during HVRT", "current_blocking": "Current blocking",
    "post_fault_overvoltage": "Post-fault overvoltage", "frange_p_constant": "P constant (freq. flag off)",
    "ramp_overshoot": "Ramp overshoot", "fr_settling": "FR settling time", "k_factor": "K-factor",
}


# =========================================================================== export
def _clean(v):
    if isinstance(v, float):
        if math.isnan(v):
            return None
        if math.isinf(v):
            return "inf" if v > 0 else "-inf"
    if isinstance(v, tuple):
        return list(v)
    return v


def export_run(res, label: str = "") -> dict:
    """compact, JSON-serialisable summary of one analysis run"""
    td = [r for r in res.coverage if r["status"] != "Not assessed by this tool (power quality)"]
    cov = defaultdict(lambda: [0, 0])
    for r in td:
        t = cat.BY_ID[r["test"]]
        cov[t.category][1] += 1
        if not r["status"].startswith("Not submitted"):
            cov[t.category][0] += 1
    return {
        "label": label or res.project.get("revision") or res.project.get("project_name", "run"),
        "project": res.project.get("project_name", ""),
        "revision": res.project.get("revision", ""),
        "generated": _dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "criteria": f"{res.criteria.get('profile')} v{res.criteria.get('version')}",
        "files": len(res.cases),
        "identified": sum(1 for c in res.cases if c.test),
        "coverage": {k: v for k, v in cov.items()},
        "tests_received": sorted({c.test.id for c in res.cases if c.test}),
        "findings": [{k: _clean(v) for k, v in f.__dict__.items()} for f in res.findings],
        "checks": [{k: _clean(v) for k, v in ch.items()} for c in res.cases for ch in c.checks],
        "case_study": {c.name: (c.det.category if c.det else None) for c in res.cases},
    }


def write_json(res, path: str, label: str = "") -> str:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(export_run(res, label), fh, indent=1)
    return path


# =========================================================================== svg helpers
def _e(s) -> str:
    return html.escape(str(s), quote=True)


def _f(v, d=3):
    if v is None:
        return "-"
    if isinstance(v, str):
        return v
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return "never" if math.isinf(v) else "-"
    return f"{v:.{d}g}" if abs(v) >= 1000 else f"{v:.{d}f}".rstrip("0").rstrip(".")


def bars_by_study(run: dict) -> str:
    """horizontal stacked bars: findings per study, NC / OBS / DATA"""
    cnt = defaultdict(Counter)
    for f in run["findings"]:
        if f["rule"].startswith("cmp"):
            cnt["CMP"][f["label"]] += 1
        else:
            cnt[f["category"]][f["label"]] += 1
    studies = [s for s in STUDY_ORDER if s in run["coverage"] or cnt.get(s)]
    if cnt.get("CMP"):
        studies.append("CMP")
    names = dict(SHORT, CMP="RMS vs EMT")
    mx = max([sum(cnt[s].values()) for s in studies] + [1])
    W, lw, rh, gap = 560, 170, 26, 8
    pw = W - lw - 40
    H = len(studies) * (rh + gap) + 8
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Findings by study">']
    for i, s in enumerate(studies):
        y = 4 + i * (rh + gap)
        o.append(f'<text x="{lw - 10}" y="{y + rh / 2 + 4}" class="lab" text-anchor="end">{_e(names.get(s, s))}</text>')
        o.append(f'<rect x="{lw}" y="{y}" width="{pw}" height="{rh}" class="track" rx="4"/>')
        x = lw
        tot = 0
        for lab in LABELS:
            n = cnt[s].get(lab, 0)
            if not n:
                continue
            w = max(6.0, n / mx * pw)
            tip = f"{names.get(s, s)}|{n} {lab}"
            o.append(f'<rect x="{x:.1f}" y="{y}" width="{w - 2:.1f}" height="{rh}" rx="3" class="seg {KEY[lab]}" '
                     f'data-tip="{_e(tip)}" tabindex="0"/>')
            if w > 22:
                o.append(f'<text x="{x + (w - 2) / 2:.1f}" y="{y + rh / 2 + 4}" class="inlab {KEY[lab]}" '
                         f'text-anchor="middle">{n}</text>')
            x += w
            tot += n
        if tot == 0:
            o.append(f'<text x="{lw + 8}" y="{y + rh / 2 + 4}" class="muted">no findings</text>')
        else:
            o.append(f'<text x="{x + 6:.1f}" y="{y + rh / 2 + 4}" class="val">{tot}</text>')
    o.append("</svg>")
    return "".join(o)


def coverage_bars(run: dict) -> str:
    cov = run["coverage"]
    studies = [s for s in STUDY_ORDER if s in cov]
    W, lw, rh, gap = 560, 170, 18, 12
    pw = W - lw - 70
    H = len(studies) * (rh + gap) + 8
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Coverage by study">']
    for i, s in enumerate(studies):
        got, req = cov[s]
        y = 4 + i * (rh + gap)
        o.append(f'<text x="{lw - 10}" y="{y + rh / 2 + 4}" class="lab" text-anchor="end">{_e(SHORT[s])}</text>')
        o.append(f'<rect x="{lw}" y="{y}" width="{pw}" height="{rh}" class="track" rx="4"/>')
        if got:
            o.append(f'<rect x="{lw}" y="{y}" width="{got / req * pw:.1f}" height="{rh}" class="cov" rx="4" '
                     f'data-tip="{_e(SHORT[s])}|{got} of {req} tests received" tabindex="0"/>')
        o.append(f'<text x="{lw + pw + 8}" y="{y + rh / 2 + 4}" class="val">{got}/{req}</text>')
    o.append("</svg>")
    return "".join(o)


def margin_chart(run: dict, cap: float = 2.0) -> str:
    """dot strip: every limit check as % of its limit (100% = at the limit)"""
    flag = {}
    for f in run["findings"]:
        k = (f["case"], f["rule"], f["metric"])
        if k not in flag or ORDER[f["label"]] < ORDER[flag[k]]:
            flag[k] = f["label"]
    by = defaultdict(list)
    for ch in run["checks"]:
        if ch["rule"] in REQ_NAME:
            by[ch["rule"]].append(ch)
    if not by:
        return '<p class="muted">No limit checks in this run.</p>'

    def u(ch):
        x = ch["util"]
        return float("inf") if x in ("inf", None) else float(x)

    rules = sorted(by, key=lambda r: -max(u(c) for c in by[r]))
    W, lw, rh = 1040, 200, 30
    pw = W - lw - 30
    H = len(rules) * rh + 40
    xs = lambda v: lw + min(v, cap) / cap * pw
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Margin to limit">']
    o.append(f'<rect x="{xs(0.85):.1f}" y="4" width="{xs(1.0) - xs(0.85):.1f}" height="{H - 34}" class="nearband"/>')
    o.append(f'<rect x="{xs(1.0):.1f}" y="4" width="{xs(cap) - xs(1.0):.1f}" height="{H - 34}" class="overband"/>')
    for t in (0, 0.5, 1.0, 1.5, 2.0):
        o.append(f'<line x1="{xs(t):.1f}" x2="{xs(t):.1f}" y1="4" y2="{H - 30}" class="{"limit" if t == 1 else "grid"}"/>')
        o.append(f'<text x="{xs(t):.1f}" y="{H - 14}" class="tick" text-anchor="middle">'
                 f'{"&ge;" if t == cap else ""}{int(t * 100)}%</text>')
    o.append(f'<text x="{xs(1.0) + 4:.1f}" y="16" class="limtxt">limit</text>')
    for i, r in enumerate(rules):
        y = 4 + i * rh + rh / 2
        prov = any(c.get("provisional") for c in by[r])
        o.append(f'<text x="{lw - 10}" y="{y + 4}" class="lab" text-anchor="end">{_e(REQ_NAME[r])}{" *" if prov else ""}</text>')
        o.append(f'<line x1="{lw}" x2="{lw + pw}" y1="{y}" y2="{y}" class="rowline"/>')
        pts = sorted(by[r], key=u)
        for k, c in enumerate(pts):
            v = u(c)
            lab = flag.get((c["case"], r, c["metric"]))
            cls = {"Non-compliance": "over", "Observation": "near"}.get(lab, "ok")
            jitter = ((k % 3) - 1) * 4
            lim = c["limit"]
            lim_t = (f"{lim[0]:g}-{lim[1]:g}" if isinstance(lim, list) else f"{lim:g}") + f" {c.get('unit') or ''}"
            kind = {"upper": "max", "lower": "min", "band": "range"}[c["kind"]]
            tip = (f"{c['test']}|{REQ_NAME[r]}: {_f(c['value'])} {c.get('unit') or ''} "
                   f"({kind} {lim_t.strip()})|{lab or 'no finding'}"
                   f" - {('>' + str(int(cap * 100))) if v > cap else int(round(v * 100))}% of limit")
            cx_ = xs(v)
            o.append(f'<g class="dot {cls}" data-tip="{_e(tip)}" tabindex="0">'
                     f'<circle cx="{cx_:.1f}" cy="{y + jitter:.1f}" r="12" class="hit"/>'
                     f'<circle cx="{cx_:.1f}" cy="{y + jitter:.1f}" r="5"/></g>')
            if v > cap:
                o.append(f'<text x="{cx_ + 8:.1f}" y="{y + jitter + 4:.1f}" class="tick">&rarr;</text>')
            if cls == "over":
                o.append(f'<text x="{cx_:.1f}" y="{y + jitter - 9:.1f}" class="dotlab" text-anchor="middle">{_e(c["test"])}</text>')
    o.append("</svg>")
    return "".join(o)


def trend_chart(runs: List[dict]) -> str:
    """grouped columns per run: NC / OBS / DATA counts"""
    W, H, lm, bm = 1040, 260, 40, 46
    top = 24
    n = len(runs)
    counts = [Counter(f["label"] for f in r["findings"]) for r in runs]
    mx = max([max(c.values(), default=0) for c in counts] + [1])
    step = (W - lm - 20) / n
    bw = min(34, step / 4)
    ph = H - bm - top
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Findings per submission">']
    for t in range(0, mx + 1, max(1, math.ceil(mx / 4))):
        y = top + ph - t / mx * ph
        o.append(f'<line x1="{lm}" x2="{W - 10}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>'
                 f'<text x="{lm - 6}" y="{y + 4:.1f}" class="tick" text-anchor="end">{t}</text>')
    for i, (r, c) in enumerate(zip(runs, counts)):
        x0 = lm + i * step + step / 2 - 1.5 * bw - 2
        for j, lab in enumerate(LABELS):
            v = c.get(lab, 0)
            h = v / mx * ph
            x = x0 + j * (bw + 2)
            o.append(f'<rect x="{x:.1f}" y="{top + ph - h:.1f}" width="{bw:.1f}" height="{max(h, 0.5):.1f}" rx="3" '
                     f'class="seg {KEY[lab]}" data-tip="{_e(r["label"])}|{v} {lab}" tabindex="0"/>')
            o.append(f'<text x="{x + bw / 2:.1f}" y="{top + ph - h - 5:.1f}" class="val" text-anchor="middle">{v}</text>')
        o.append(f'<text x="{lm + i * step + step / 2:.1f}" y="{H - 24}" class="lab" text-anchor="middle">'
                 f'{_e(r["label"][:28])}</text>')
        o.append(f'<text x="{lm + i * step + step / 2:.1f}" y="{H - 8}" class="tick" text-anchor="middle">'
                 f'{_e(r["generated"][:10])}</text>')
    o.append("</svg>")
    return "".join(o)


# =========================================================================== page
CSS = """
.viz-root{color-scheme:light;--surface:#fcfcfb;--page:#f3f3f1;--card:#ffffff;--ink:#0b0b0b;--ink2:#52514e;--muted:#8a8984;
--line:#e4e3df;--track:#efeeea;--grid:#e4e3df;--series:#2a78d6;--crit:#d03b3b;--warn:#fab219;--data:#8a8f98;
--crit-bg:#fbe4e3;--warn-bg:#fef1d3;--data-bg:#eceef1;--near:rgba(250,178,25,.12);--over:rgba(208,59,59,.08)}
@media (prefers-color-scheme: dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface:#1a1a19;
--page:#121211;--card:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--muted:#8f8e86;--line:#2e2e2b;--track:#262624;--grid:#2e2e2b;
--series:#3987e5;--data:#7d838c;--crit-bg:#3d1b1b;--warn-bg:#3a2e10;--data-bg:#2a2c30;--near:rgba(250,178,25,.10);--over:rgba(208,59,59,.14)}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface:#1a1a19;--page:#121211;--card:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;
--muted:#8f8e86;--line:#2e2e2b;--track:#262624;--grid:#2e2e2b;--series:#3987e5;--data:#7d838c;--crit-bg:#3d1b1b;--warn-bg:#3a2e10;
--data-bg:#2a2c30;--near:rgba(250,178,25,.10);--over:rgba(208,59,59,.14)}
*{box-sizing:border-box}html,body{margin:0}
body{font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.viz-root{background:var(--page);color:var(--ink);min-height:100vh;padding:20px}
.wrap{max-width:1120px;margin:0 auto}
.top{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:14px}
.top h1{font-size:20px;margin:0}.top .sub{color:var(--ink2);font-size:12.5px}
.kpis{display:grid;grid-template-columns:repeat(6,1fr);gap:10px;margin-bottom:12px}
@media(max-width:900px){.kpis{grid-template-columns:repeat(3,1fr)}}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.kpi .v{font-size:28px;font-weight:650;line-height:1.1}.kpi .k{color:var(--ink2);font-size:12px;margin-top:2px}
.kpi .s{color:var(--muted);font-size:11.5px}
.kpi.nc{border-left:4px solid var(--crit)}.kpi.obs{border-left:4px solid var(--warn)}.kpi.data{border-left:4px solid var(--data)}
.ic{font-size:12px;margin-right:4px}.ic.nc{color:var(--crit)}.ic.obs{color:var(--warn)}.ic.data{color:var(--data)}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px}@media(max-width:900px){.row{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:12px}
.card h2{font-size:14.5px;margin:0 0 2px}.card .d{color:var(--ink2);font-size:12px;margin-bottom:8px}
.legend{display:flex;gap:14px;font-size:12px;color:var(--ink2);margin:4px 0 6px;flex-wrap:wrap}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-2px;margin-right:5px}
.legend i.nc{background:var(--crit)}.legend i.obs{background:var(--warn)}.legend i.data{background:var(--data)}
.legend i.ok{background:var(--series);border-radius:50%}.legend i.cov{background:var(--series)}
svg text{font-family:inherit}.lab{font-size:12.5px;fill:var(--ink)}.val{font-size:12px;fill:var(--ink2);font-weight:600}
.tick{font-size:11px;fill:var(--muted)}.muted{fill:var(--muted);color:var(--muted);font-size:12px}
.track{fill:var(--track)}.cov{fill:var(--series)}
.seg.nc{fill:var(--crit)}.seg.obs{fill:var(--warn)}.seg.data{fill:var(--data)}
.inlab{font-size:11.5px;font-weight:650}.inlab.nc,.inlab.data{fill:#fff}.inlab.obs{fill:#0b0b0b}
.seg:hover,.seg:focus,.cov:hover{opacity:.82;outline:none}
.grid{stroke:var(--grid);stroke-width:1}.rowline{stroke:var(--grid);stroke-width:1;stroke-dasharray:2 3}
.limit{stroke:var(--crit);stroke-width:1.5;stroke-dasharray:5 3}.limtxt{font-size:11px;fill:var(--crit);font-weight:600}
.nearband{fill:var(--near)}.overband{fill:var(--over)}
.dot circle:not(.hit){stroke:var(--card);stroke-width:2}.dot .hit{fill:transparent;stroke:none}
.dot.ok circle:not(.hit){fill:var(--series)}.dot.near circle:not(.hit){fill:var(--warn)}.dot.over circle:not(.hit){fill:var(--crit)}
.dot:hover circle:not(.hit),.dot:focus circle:not(.hit){stroke:var(--ink);outline:none}
.dotlab{font-size:10.5px;fill:var(--ink);font-weight:600}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th{text-align:left;color:var(--ink2);font-weight:600;border-bottom:1px solid var(--line);padding:6px 6px}
td{border-bottom:1px solid var(--line);padding:6px;vertical-align:top}td.n{text-align:right;font-variant-numeric:tabular-nums}
td.where{color:var(--ink2);font-size:12px}
.pill{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11.5px;font-weight:600;white-space:nowrap}
.pill.nc{background:var(--crit-bg);color:var(--crit)}.pill.obs{background:var(--warn-bg);color:var(--ink)}.pill.data{background:var(--data-bg);color:var(--ink2)}
.note{color:var(--muted);font-size:11.5px;margin-top:6px}
.demo{background:var(--crit-bg);color:var(--crit);padding:7px 12px;border-radius:8px;font-weight:600;font-size:12.5px;margin-bottom:12px}
#tt{position:fixed;pointer-events:none;background:#1d2433;color:#ffffff;border:1px solid #4a5568;border-radius:7px;
padding:8px 11px;font:12.5px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;box-shadow:0 6px 20px rgba(0,0,0,.35);
display:none;max-width:360px;z-index:99}
#tt b{display:block;font-size:13.5px;font-weight:650;color:#ffffff;margin-bottom:2px}#tt span{color:#c9d1dc}
.foot{color:var(--muted);font-size:11.5px;text-align:center;margin-top:8px}
"""

JS = """
(function(){const tt=document.getElementById('tt');
function show(e,el){const p=(el.getAttribute('data-tip')||'').split('|');tt.textContent='';
const b=document.createElement('b');b.textContent=p.slice(1).join(' \\u00b7 ')||p[0];tt.appendChild(b);
const s=document.createElement('span');s.textContent=p[0];tt.appendChild(s);tt.style.display='block';move(e,el);}
function move(e,el){let x,y;if(e&&e.clientX!==undefined){x=e.clientX;y=e.clientY;}else{const r=el.getBoundingClientRect();x=r.right;y=r.top;}
tt.style.left=Math.min(x+14,window.innerWidth-tt.offsetWidth-8)+'px';tt.style.top=(y+14)+'px';}
document.querySelectorAll('[data-tip]').forEach(el=>{el.addEventListener('pointermove',e=>show(e,el));
el.addEventListener('pointerleave',()=>tt.style.display='none');el.addEventListener('focus',e=>show(e,el));
el.addEventListener('blur',()=>tt.style.display='none');});})();
"""


def _kpis(run: dict) -> str:
    n = Counter(f["label"] for f in run["findings"])
    got = sum(v[0] for v in run["coverage"].values())
    req = sum(v[1] for v in run["coverage"].values())
    flagged = {f["test_id"] for f in run["findings"]}
    clean = [t for t in run["tests_received"] if t not in flagged]
    nc_tests = len({f["test_id"] for f in run["findings"] if f["label"] == "Non-compliance"})
    cards = [
        ("", str(run["files"]), "Files analysed", f"{run['identified']} identified as CTUIL tests"),
        ("", f"{got}<span class='k'> / {req}</span>", "Tests submitted", f"{(got / req * 100 if req else 0):.0f}% of time-domain tests"),
        ("nc", str(n.get("Non-compliance", 0)), f"<span class='ic nc'>{ICON['Non-compliance']}</span>Non-compliance", f"in {nc_tests} test(s)"),
        ("obs", str(n.get("Observation", 0)), f"<span class='ic obs'>{ICON['Observation']}</span>Observation", "near limit / explain"),
        ("data", str(n.get("Data issue", 0)), f"<span class='ic data'>{ICON['Data issue']}</span>Data issue", "set-up, channels, id"),
        ("", str(len(clean)), "Tests with no flag", "received, nothing raised"),
    ]
    return "<div class='kpis'>" + "".join(
        f"<div class='kpi {c}'><div class='v'>{v}</div><div class='k'>{k}</div><div class='s'>{s}</div></div>"
        for c, v, k, s in cards) + "</div>"


def _issues_table(run: dict, n: int = 12) -> str:
    fs = sorted(run["findings"], key=lambda f: (ORDER.get(f["label"], 3), -(f["criticality"] or 0)))
    fs = [f for f in fs if f["label"] != "Data issue"][:n]
    if not fs:
        return "<p class='muted'>No non-compliance or observation raised.</p>"
    rows = []
    for f in fs:
        where = LIKELY_CAUSE.get(f["rule"], "")
        where = where.split(":", 1)[1].strip() if ":" in where else where
        t = cat.BY_ID.get(f["test_id"])
        rows.append(f"<tr><td><span class='pill {KEY[f['label']]}'>{ICON[f['label']]} {_e(f['label'])}</span></td>"
                    f"<td><b>{_e(f['test_id'])}</b><br><span class='muted'>{_e(t.describe() if t else f['case'])}</span></td>"
                    f"<td>{_e(f['message'])}{' *' if f.get('provisional') else ''}</td><td class='where'>{_e(where)}</td></tr>")
    return ("<table><tr><th>Status</th><th>Test</th><th>Issue</th><th>Where to look</th></tr>"
            + "".join(rows) + "</table>")


def _data_list(run: dict) -> str:
    fs = [f for f in run["findings"] if f["label"] == "Data issue"]
    if not fs:
        return "<p class='muted'>None.</p>"
    return ("<table><tr><th>Test</th><th>Issue</th></tr>" + "".join(
        f"<tr><td><b>{_e(f['test_id'])}</b></td><td>{_e(f['message'])}</td></tr>" for f in fs) + "</table>")


def _portfolio_table(runs: List[dict]) -> str:
    rows = []
    for r in runs:
        n = Counter(f["label"] for f in r["findings"])
        got = sum(v[0] for v in r["coverage"].values())
        req = sum(v[1] for v in r["coverage"].values())
        top = sorted([f for f in r["findings"] if f["label"] == "Non-compliance"], key=lambda f: -(f["criticality"] or 0))
        rows.append(f"<tr><td><b>{_e(r['label'])}</b><br><span class='muted'>{_e(r['project'])}</span></td>"
                    f"<td>{_e(r['generated'])}</td><td class='n'>{r['files']}</td><td class='n'>{got}/{req}</td>"
                    f"<td class='n'><span class='pill nc'>{n.get('Non-compliance', 0)}</span></td>"
                    f"<td class='n'><span class='pill obs'>{n.get('Observation', 0)}</span></td>"
                    f"<td class='n'><span class='pill data'>{n.get('Data issue', 0)}</span></td>"
                    f"<td class='where'>{_e(top[0]['test_id'] + ': ' + top[0]['message']) if top else '-'}</td></tr>")
    return ("<table><tr><th>Submission</th><th>Analysed</th><th>Files</th><th>Tests</th><th>NC</th><th>OBS</th>"
            "<th>DATA</th><th>Worst issue</th></tr>" + "".join(rows) + "</table>")


def _closed_opened(prev: dict, cur: dict) -> str:
    key = lambda f: (f["test_id"], f["rule"])
    a = {key(f): f for f in prev["findings"] if f["label"] != "Data issue"}
    b = {key(f): f for f in cur["findings"] if f["label"] != "Data issue"}
    closed = [a[k] for k in a if k not in b]
    new = [b[k] for k in b if k not in a]
    still = [b[k] for k in b if k in a]

    def lst(fs):
        return "".join(f"<li><b>{_e(f['test_id'])}</b> {_e(f['message'])}</li>" for f in fs[:10]) or "<li class='muted'>none</li>"
    return (f"<div class='row'><div><b>Resolved since {_e(prev['label'])}: {len(closed)}</b><ul>{lst(closed)}</ul></div>"
            f"<div><b>New in {_e(cur['label'])}: {len(new)}</b><ul>{lst(new)}</ul>"
            f"<b>Still open: {len(still)}</b></div></div>")


def render(runs: List[dict]) -> str:
    cur = runs[-1]
    portfolio = len(runs) > 1
    title = "CON-4 Portfolio Dashboard" if portfolio else "CON-4 Dashboard"
    o = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>{title}</title><style>{CSS}</style></head><body><div class='viz-root'><div class='wrap'>"]
    o.append(f"<div class='top'><div><h1>{_e(title)} &mdash; {_e(cur['project'])}</h1>"
             f"<div class='sub'>{'Latest: ' if portfolio else ''}{_e(cur['label'])} &middot; analysed {_e(cur['generated'])} "
             f"&middot; criteria: {_e(cur['criteria'])}</div></div></div>")
    if any("SYNTHETIC" in str(r["project"]).upper() for r in runs):
        o.append("<div class='demo'>DEMO DATA &mdash; synthetic files with deliberately planted problems, not plant results.</div>")
    if portfolio:
        o.append("<div class='card'><h2>Submissions compared</h2><div class='d'>Findings per submission / revision, in the order given</div>"
                 "<div class='legend'><span><i class='nc'></i>Non-compliance</span><span><i class='obs'></i>Observation</span>"
                 f"<span><i class='data'></i>Data issue</span></div>{trend_chart(runs)}{_portfolio_table(runs)}")
        if len(runs) >= 2 and runs[-1]["project"] == runs[-2]["project"]:
            o.append(_closed_opened(runs[-2], runs[-1]))
        o.append("</div><h2 style='font-size:15px;margin:16px 0 8px'>Latest submission: " + _e(cur["label"]) + "</h2>")
    o.append(_kpis(cur))
    o.append("<div class='row'><div class='card'><h2>Findings by study</h2><div class='d'>Count of findings, worst first in each bar</div>"
             "<div class='legend'><span><i class='nc'></i>Non-compliance</span><span><i class='obs'></i>Observation</span>"
             f"<span><i class='data'></i>Data issue</span></div>{bars_by_study(cur)}</div>"
             "<div class='card'><h2>Tests submitted vs CTUIL list</h2><div class='d'>Time-domain plant-level tests received per study</div>"
             f"<div class='legend'><span><i class='cov'></i>received</span></div>{coverage_bars(cur)}</div></div>")
    o.append("<div class='card'><h2>Margin to limit</h2><div class='d'>Every checked metric as % of its limit &mdash; "
             "right of the dashed line is beyond the limit, the light band is within 15% of it. Dot colour = finding raised. "
             "Hover a dot for the test and value. "
             "* provisional limit.</div><div class='legend'><span><i class='ok'></i>no finding</span>"
             "<span><i class='obs' style='border-radius:50%'></i>Observation</span>"
             f"<span><i class='nc' style='border-radius:50%'></i>Non-compliance</span></div>{margin_chart(cur)}</div>")
    o.append(f"<div class='card'><h2>Issues to resolve</h2><div class='d'>Worst first</div>{_issues_table(cur)}</div>")
    o.append(f"<div class='card'><h2>Data and set-up issues</h2>{_data_list(cur)}</div>")
    o.append("<div class='foot'>Flags only &mdash; not a compliance certificate. The final compliance decision rests with CTUIL.</div>")
    o.append(f"</div></div><div id='tt' role='tooltip'></div><script>{JS}</script></body></html>")
    return "".join(o)


def write_dashboard(runs: List[dict], path: str) -> str:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(render(runs))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="con4_analyzer.dashboard",
                                 description="Build a portfolio / revision dashboard from *_results.json files")
    ap.add_argument("results", nargs="+", help="*_results.json files written by con4_analyzer (oldest first)")
    ap.add_argument("--out", default="con4_portfolio_dashboard.html")
    a = ap.parse_args(argv)
    runs = []
    for p in a.results:
        with open(p, encoding="utf-8") as fh:
            runs.append(json.load(fh))
    write_dashboard(runs, a.out)
    print(f"dashboard: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
