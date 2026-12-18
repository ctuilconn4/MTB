"""
Key-metrics summary: at most FIVE headline metrics per test, one compact table per study.
Written as <out>_summary.html and as the 'Key Metrics' sheet (first data sheet) of the workbook.
Cells are coloured only where a finding was raised; nothing is labelled as compliant.
"""
from __future__ import annotations

import datetime as _dt
import html
import math
from collections import Counter, defaultdict
from typing import Dict, List

from . import catalogue as cat

ORDER = {"Non-compliance": 0, "Observation": 1, "Data issue": 2}
CLS = {"Non-compliance": "nc", "Observation": "obs", "Data issue": "data"}
ABBR = {"Non-compliance": "NC", "Observation": "OBS", "Data issue": "DATA"}

# study -> list of (metric, header, unit/limit text, decimals); max 5 each.
# "ride" = ride-through / stayed connected (from the trip check)
KEY_METRICS: Dict[str, List[tuple]] = {
    "LVRT": [("ride", "Ride-through", "no trip", None), ("delta_Iq", "ΔIq", "pu, ≥ K·(0.9−V)", 3),
             ("Iq_response_ms", "Iq response", "ms, ≤ 30", 0), ("P_recovery_s", "P recovery 90%", "s, ≤ 1", 2),
             ("I_total_min_pct", "Min current", "% pre-fault; configured floor", 0)],
    "HVRT": [("ride", "Ride-through", "no trip", None), ("delta_Iq", "ΔIq", "pu, ≤ −K·(V−1.1)", 3),
             ("Iq_response_ms", "Iq response", "ms, ≤ 30", 0), ("P_during_pct", "P held", "%, ≥ 90", 0),
             ("P_recovery_s", "P recovery 90%", "s, ≤ 1", 2)],
    "FRANGE": [("ride", "Stayed connected", "no trip", None), ("f_applied", "Frequency", "Hz", 2),
               ("P_dev_max", "Max |ΔP|", "pu, ≤ 0.03", 3), ("time_at_f", "Time at f", "s", 1)],
    "RATED": [("ride", "Stayed connected", "no trip", None), ("f_applied", "Frequency", "Hz", 2),
              ("V0", "V at POI", "pu", 3), ("P_rated", "P at new f", "pu, ≥ 0.98", 3),
              ("pf_achieved", "Power factor", "0.95", 3)],
    "FR": [("dP_deadband", "ΔP in dead band", "pu, ≤ 0.01", 3), ("dP_final", "ΔP final", "pu", 3),
           ("droop_pct", "Droop", "%, 3–6", 2), ("fr_delay_s", "Delay", "s", 2),
           ("fr_settling_s", "Settling", "s", 1)],
    "IFR": [("ride", "Stayed connected", "no trip", None), ("headroom_pu", "Headroom", "pu", 2),
            ("dP_1s_pct", "ΔP at 1 s", "% Pmax, ≥ 10", 2), ("t_10pct_s", "Time to 10%", "s, ≤ 1", 2)],
    "RAMP": [("ramp_dP", "ΔP", "pu", 2), ("ramp_rate_pct_min", "Ramp rate", "%/min, ≤ 10", 2),
             ("ramp_rate_max_pct_min", "Max 5 s rate", "%/min", 2), ("ramp_overshoot_pct", "Overshoot", "%", 1),
             ("ramp_setpoint_err", "Set-point error", "pu", 3)],
    "QCAP": [("P_during_qcap", "P", "pu", 2), ("Q_max", "Q max (cap.)", "pu", 3),
             ("Q_min", "Q min (ind.)", "pu", 3), ("Q_required", "Q required", "pu at 0.95 pf", 3),
             ("V_at_Qmin", "V at Q min", "pu", 3)],
}
assert all(len(v) <= 5 for v in KEY_METRICS.values())

STUDIES = ["LVRT", "HVRT", "FRANGE", "RATED", "FR", "IFR", "RAMP", "QCAP"]


def _fmt(v, d):
    if v is None:
        return ""
    if isinstance(v, float):
        if math.isnan(v):
            return ""
        if math.isinf(v):
            return "never"
        txt = f"{v:.{d}f}" if d is not None else f"{v:.3g}"
        return txt[1:] if txt.startswith("-") and float(txt) == 0 else txt
    return str(v)


def rows(res) -> Dict[str, List[dict]]:
    """study -> rows of {test, conditions, file, cells:[(text, label, tip)], status, other}"""
    by_case = defaultdict(list)
    for f in res.findings:
        if not f.rule.startswith("cmp"):
            by_case[f.case].append(f)
    out = defaultdict(list)
    for c in res.cases:
        cat_ = c.det.category if c.det else None
        if cat_ not in KEY_METRICS:
            continue
        fs = by_case[c.name]
        cells, shown = [], set()
        tripped = any(f.rule == "ride_through" for f in fs)
        for k, _h, _u, d in KEY_METRICS[cat_]:
            if tripped and k != "ride":
                cells.append(("\u2013", None, "not meaningful - plant tripped", None, d))
                shown.add(k)
                continue
            if k == "ride":
                tf = [f for f in fs if f.rule == "ride_through"]
                cells.append(("TRIPPED", "Non-compliance", tf[0].message, None, None) if tf else ("ok", None, "", None, None))
                shown.add("trip_detected")
                continue
            shown.add(k)
            m = c.metrics.get(k)
            mf = [f for f in fs if f.metric == k]
            txt = _fmt(m.value, d) if m else ""
            raw = m.value if (m and isinstance(m.value, float) and math.isfinite(m.value)) else None
            if mf:
                top = min(mf, key=lambda f: ORDER[f.label])
                cells.append((txt or "!", top.label, " | ".join(f.message for f in mf), raw, d))
            else:
                cells.append((txt or "–", None, m.note if m else "", raw, d))
        other = [f for f in fs if f.metric not in shown and f.rule != "ride_through"]
        labs = [f.label for f in fs]
        status = min(labs, key=lambda l: ORDER[l]) if labs else None
        out[cat_].append(dict(test=c.test.id if c.test else "?", platform=c.sig.platform,
                              conditions=c.test.describe() if c.test else "", file=c.name, cells=cells,
                              status=status, other=other,
                              sort=(c.test.platform, c.test.no) if c.test else ("Z", 0)))
    for k in out:
        out[k].sort(key=lambda r: r["sort"])
    return out


CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1d2433;--muted:#667085;--line:#e3e6ec;--head:#1f3864;--headink:#fff;
--nc-bg:#fde2e1;--nc-ink:#a3160c;--obs-bg:#fef0c7;--obs-ink:#7a4305;--data-bg:#e7e9ee;--data-ink:#3b4252}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#12151b;--card:#1b1f27;--ink:#e6e9ef;--muted:#9aa3b2;
--line:#2c323d;--head:#26324d;--headink:#e6e9ef;--nc-bg:#4a1b1b;--nc-ink:#ffb4ab;--obs-bg:#4a3a12;--obs-ink:#ffd27a;
--data-bg:#30353f;--data-ink:#cfd4dc}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:13.5px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1180px;margin:0 auto;padding:18px}
h1{font-size:19px;margin:0 0 2px}.sub{color:var(--muted);font-size:12.5px;margin-bottom:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:12px}
h2{font-size:14.5px;margin:0 0 8px;display:flex;gap:8px;align-items:center}
.tblwrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th{background:var(--head);color:var(--headink);text-align:left;padding:5px 8px;font-weight:600;white-space:nowrap}
th small{display:block;font-weight:400;opacity:.85}
td{padding:5px 8px;border-bottom:1px solid var(--line);vertical-align:top}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td.c{color:var(--muted);font-size:12px;max-width:260px}
.nc{background:var(--nc-bg);color:var(--nc-ink);font-weight:650}.obs{background:var(--obs-bg);color:var(--obs-ink);font-weight:650}
.data{background:var(--data-bg);color:var(--data-ink);font-weight:650}
td.nc,td.obs,td.data{cursor:help}
.pill{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11.5px;font-weight:650;white-space:nowrap}
.legend span{display:inline-block;padding:1px 8px;border-radius:4px;margin-right:6px;font-size:12px}
.note{color:var(--muted);font-size:11.5px}
.demo{background:var(--nc-bg);color:var(--nc-ink);padding:6px 10px;border-radius:8px;font-weight:600;font-size:12.5px;margin-bottom:10px}
"""


def write_summary_html(res, path: str) -> str:
    R = rows(res)
    n = Counter(f.label for f in res.findings)
    e = html.escape
    o = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>CON-4 Key Metrics</title><style>{CSS}</style></head><body><main>"]
    o.append(f"<h1>CON-4 Key Metrics &mdash; {e(str(res.project.get('project_name', '')))}</h1>"
             f"<div class='sub'>Max. 5 headline metrics per test &middot; {len(res.cases)} files &middot; "
             f"<span class='pill nc'>{n.get('Non-compliance', 0)} NC</span> <span class='pill obs'>{n.get('Observation', 0)} OBS</span> "
             f"<span class='pill data'>{n.get('Data issue', 0)} DATA</span> &middot; generated {_dt.datetime.now():%d-%m-%Y %H:%M}</div>")
    if "SYNTHETIC" in str(res.project.get("project_name", "")).upper():
        o.append("<div class='demo'>DEMO DATA &mdash; synthetic files, not plant results.</div>")
    o.append("<p class='legend note'><span class='nc'>Non-compliance</span><span class='obs'>Observation</span>"
             "<span class='data'>Data issue</span> Hover a coloured cell for the finding. Uncoloured = no finding raised "
             "(not a compliance statement). &ldquo;Other&rdquo; = findings on metrics not shown here (set-up, data, quantum).</p>")
    for s in STUDIES:
        rs = R.get(s)
        if not rs:
            continue
        cnt = Counter(r["status"] for r in rs if r["status"])
        badges = " ".join(f"<span class='pill {CLS[l]}'>{cnt[l]} {ABBR[l]}</span>" for l in ORDER if cnt.get(l))
        o.append(f"<section class='card'><h2>{e(cat.CATEGORY_NAME[s])} <span class='note'>({len(rs)} tests)</span> {badges}</h2>"
                 "<div class='tblwrap'><table><tr><th>Test</th><th>Conditions</th>")
        for _k, h, u, _d in KEY_METRICS[s]:
            o.append(f"<th>{e(h)}<small>{e(u)}</small></th>")
        o.append("<th>Other</th></tr>")
        for r in rs:
            o.append(f"<tr><td><b>{e(r['test'])}</b></td><td class='c'>{e(r['conditions'])}</td>")
            for txt, lab, tip, _raw, _d in r["cells"]:
                if lab:
                    o.append(f"<td class='n {CLS[lab]}' title='{e(tip, quote=True)}'>{e(txt)}</td>")
                else:
                    t = f" title='{e(tip, quote=True)}'" if tip else ""
                    o.append(f"<td class='n'{t}>{e(txt)}</td>")
            if r["other"]:
                top = min(r["other"], key=lambda f: ORDER[f.label])
                tip = " | ".join(f"{f.label}: {f.message}" for f in r["other"])
                o.append(f"<td class='{CLS[top.label]}' title='{e(tip, quote=True)}'>{len(r['other'])}</td>")
            else:
                o.append("<td class='n'>–</td>")
            o.append("</tr>")
        o.append("</table></div></section>")
    o.append("<p class='note'>Flags only &mdash; not a compliance certificate. The final compliance decision rests with CTUIL. "
             "Full metrics, graphs and RMS-vs-EMT comparison are in the HTML/Excel report.</p></main></body></html>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(o))
    return path


def add_key_sheet(wb, res, index: int = 1, only_nc: bool = True):
    """Excel 'Key Metrics' sheet - one block per study, max 5 metrics."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.comments import Comment
    FILL = {"Non-compliance": PatternFill("solid", fgColor="FFC7CE"), "Observation": PatternFill("solid", fgColor="FFEB9C"),
            "Data issue": PatternFill("solid", fgColor="D9D9D9")}
    FONT = {"Non-compliance": Font(color="9C0006", bold=True), "Observation": Font(color="7F6000", bold=True),
            "Data issue": Font(color="404040", bold=True)}
    head = PatternFill("solid", fgColor="1F3864")
    thin = Border(bottom=Side(style="thin", color="BFBFBF"))
    ws = wb.create_sheet("NC & OBS Summary" if only_nc else "Key Metrics", index)
    nc_files = {f.case for f in res.findings if f.label in ("Non-compliance", "Observation")
                and not f.rule.startswith("cmp")}
    ws.sheet_view.showGridLines = False
    widths = [10, 44, 15, 15, 15, 15, 15, 10]
    for j, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + j)].width = w
    ws.cell(row=1, column=1, value=("Non-compliance & observation summary - tests with a non-compliance (red) or observation (amber), "
                                    "max. 5 key metrics each; finding in the cell comment. Data issues and RMS-vs-EMT: other sheets."
                                    if only_nc else "Key metrics - max. 5 per test (coloured = finding raised)")).font = Font(bold=True, size=12, color="1F3864")
    r = 3
    R = rows(res)
    if only_nc and not nc_files:
        ws.cell(row=r, column=1, value="No non-compliance or observation raised.")
        r += 2
    for s in STUDIES:
        rs = [x for x in R.get(s, []) if not only_nc or x["file"] in nc_files]
        rs.sort(key=lambda x: (ORDER.get(x["status"], 3), x["sort"]))
        if not rs:
            continue
        ws.cell(row=r, column=1, value=cat.CATEGORY_NAME[s]).font = Font(bold=True, size=11, color="1F3864")
        r += 1
        hdr = ["Test", "Conditions"] + [f"{h}\n{u}" for _k, h, u, _d in KEY_METRICS[s]] + ["Other"]
        for j in range(1, 9):
            ws.cell(row=r, column=j).fill = head
        for j, h in enumerate(hdr, 1):
            c = ws.cell(row=r, column=j if j <= len(hdr) - 1 else 8, value=h)
            c.fill, c.font = head, Font(color="FFFFFF", bold=True)
            c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[r].height = 42
        r += 1
        for row in rs:
            ws.cell(row=r, column=1, value=row["test"]).font = Font(bold=True)
            ws.cell(row=r, column=2, value=row["conditions"]).alignment = Alignment(wrap_text=True)
            for j, (txt, lab, tip, raw, d) in enumerate(row["cells"], 3):
                c = ws.cell(row=r, column=j, value=raw if raw is not None else txt)
                if raw is not None and d is not None:
                    c.number_format = "0" if d == 0 else "0." + "0" * d
                c.alignment = Alignment(horizontal="right")
                if lab:
                    c.fill, c.font = FILL[lab], FONT[lab]
                    c.comment = Comment(tip[:500], "CON-4 analyzer")
            oc = ws.cell(row=r, column=8, value=len(row["other"]) if row["other"] else "")
            if row["other"]:
                top = min(row["other"], key=lambda f: ORDER[f.label])
                oc.fill, oc.font = FILL[top.label], FONT[top.label]
                oc.comment = Comment(" | ".join(f.message for f in row["other"])[:500], "CON-4 analyzer")
            for j in range(1, 9):
                ws.cell(row=r, column=j).border = thin
            r += 1
        r += 1
    ws.cell(row=r, column=1, value="Flags only - not a compliance certificate. Final decision rests with CTUIL.").font = Font(italic=True, color="595959")
    return ws
