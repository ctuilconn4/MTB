"""
Developer self-assessment workbook: ONE sheet, ONE table.
Compact list: only the red (non-compliance) / orange (observation) indicators, one line each,
grouped by test (a test with several indicators spans several lines). Nothing is shown for
values that are not suspect. The reason is in the value's cell comment.
A disclaimer closes the sheet.
"""
from __future__ import annotations

import datetime as _dt
import math
import os
from collections import defaultdict
from typing import Dict, List, Optional

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import catalogue as cat
from .key_summary import KEY_METRICS, STUDIES
from .metrics import METRIC_DEFS

RED = (PatternFill("solid", fgColor="FFC7CE"), Font(color="9C0006", bold=True))
ORANGE = (PatternFill("solid", fgColor="FCD5B4"), Font(color="974706", bold=True))
STYLE = {"Non-compliance": RED, "Observation": ORANGE}
ORDER = {"Non-compliance": 0, "Observation": 1}
HEAD_FILL = PatternFill("solid", fgColor="1F3864")
SUB_FILL = PatternFill("solid", fgColor="D9E1F2")
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

DISCLAIMER = (
    "DISCLAIMER: The results shown in this sheet are indicative only and do not ensure or certify compliance with "
    "the CEA Technical Standards for Connectivity to the Grid, the IEGC or any CTUIL requirement. This output is "
    "provided to help developers and consultants independently assess their simulation models before submission "
    "and to improve the accuracy of the models. Wherever a value is highlighted in red or orange, the "
    "developer/consultant should review and improve the model until no red or orange indicator remains. The "
    "results are generated automatically and may contain errors, omissions or limitations of the analysis method. "
    "The program and its output are provided \"as is\", without warranty of any kind, and no liability is accepted "
    "for any decision taken on the basis of them. CTUIL/RLDC retain the right to accept or reject any submission "
    "irrespective of the indicators shown here."
)

# extra columns for findings that sit outside the key metrics: metric -> (header, limit text, decimals)
EXTRA = {
    "P_max_steady": ("Max P at POI", "pu, ≤ 1.0 (quantum)", 3),
    "P_final_dev": ("Final ΔP after event", "pu, |ΔP| ≤ 0.03", 3),
    "osc_amp_end_P": ("P oscillation at end", "pu p-p", 3),
    "V_post_max": ("Post-fault V max", "pu, ≤ 1.2", 3),
    "blocking_ms": ("Current blocked", "ms, ≤ 20", 0),
    "K_factor": ("K-factor", "–", 2),
    "P_dev_max": ("Max |ΔP|", "pu", 3),
    "fr_settling_s": ("FR settling", "s", 1),
    "dP_deadband": ("ΔP in dead band", "pu, ≤ 0.01", 3),
    "ramp_overshoot_pct": ("Ramp overshoot", "%, ≤ 5", 1),
    "ramp_setpoint_err": ("Set-point error", "pu", 3),
    "pf_achieved": ("Power factor", "0.95 ± 0.01", 3),
    "CMP_MAE_P": ("RMS–EMT P error (MAE)", "pu, worst window", 3),
    "CMP_MAE_Q": ("RMS–EMT Q error (MAE)", "pu, worst window", 3),
    "CMP_P_recovery_s": ("RMS–EMT Δ P recovery", "s, ≤ ±0.2", 2),
    "CMP_Iq_response_ms": ("RMS–EMT Δ Iq response", "ms, ≤ ±200", 0),
}


# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: allow generic RMS–EMT signal and metric flags to appear in Indicators.
# Remove this block and its helper call below to restore the earlier CMP columns.
def _comparison_extra_columns():
    return {
        "CMP_MAE_V": ("RMS–EMT V error (MAE)", "pu, worst window", 3),
        "CMP_MAE_Iq": ("RMS–EMT Iq error (MAE)", "pu, worst window", 3),
        "CMP_MAE_Id": ("RMS–EMT Id error (MAE)", "pu, worst window", 3),
        "CMP_MAE_I2": ("RMS–EMT I2 error (MAE)", "pu, worst window", 3),
        "CMP_MAE_V2": ("RMS–EMT V2 error (MAE)", "pu, worst window", 3),
        "CMP_MAE_I_total": ("RMS–EMT total current error (MAE)", "pu, worst window", 3),
        "CMP_MAE_f": ("RMS–EMT frequency error (MAE)", "Hz, worst window", 3),
        "CMP_droop_pct": ("RMS–EMT droop difference", "percentage points", 2),
        "CMP_fr_delay_s": ("RMS–EMT FR delay difference", "s", 3),
        "CMP_fr_rise_s": ("RMS–EMT FR rise-time difference", "s", 3),
        "CMP_fr_settling_s": ("RMS–EMT FR settling difference", "s", 3),
    }


def _comparison_indicator_value(key, rows):
    if key.startswith("CMP_MAE_"):
        signal = key[len("CMP_MAE_"):]
        values = [r.mae for r in rows if r.signal == signal and r.window != "metric"]
        return max(values) if values else None
    metric = key[4:] if key.startswith("CMP_") else key
    row = next((r for r in rows if r.window == "metric" and r.signal == metric), None)
    if row is None:
        return None
    return row.me * 1000 if metric.endswith("_ms") else row.me


EXTRA.update(_comparison_extra_columns())
# END CODEX EXTENSION — 2026-12-03


def _num(v):
    return v if isinstance(v, float) and math.isfinite(v) else None


# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: suppress blank / non-finite metric rows in the Indicators outputs.
# Remove this helper and its two call-site checks below to restore prior display behavior.
def _indicator_display_value(value):
    if value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return value
    if math.isnan(numeric):
        return None
    if math.isinf(numeric):
        return "never" if numeric > 0 else None
    return value
# END CODEX EXTENSION — 2026-12-03


def build_rows(res):
    """returns (columns, rows). columns: list of (key, header, limit, decimals).
    rows: list of dict(test, platform, conditions, sort, cells{key: (value, label, comment)})"""
    by_case = defaultdict(list)
    for f in res.findings:
        if f.label in ORDER:
            by_case[f.case].append(f)
    cmp_by_rms = defaultdict(list)
    for r in res.cmp_rows:
        cmp_by_rms[r.rms_case].append(r)
    flagged = [c for c in res.cases if c.test and by_case.get(c.name)]
    if not flagged:
        return [], []
    # cols carry a 5th element (group) on return

    studies = [s for s in STUDIES if any(c.det.category == s for c in flagged)]
    cols, seen = [], set()
    group_of = {}
    for s in studies:
        g = {"LVRT": "LVRT / HVRT", "HVRT": "LVRT / HVRT", "FRANGE": "Freq. range", "RATED": "Rated output",
             "FR": "Freq. response", "IFR": "IFR", "RAMP": "Ramp", "QCAP": "Q capability"}[s]
        for k, h, u, d in KEY_METRICS[s]:
            if k not in seen:
                seen.add(k)
                cols.append((k, h, u, d))
                group_of[k] = g
    rows = []
    extra_needed = []
    for c in flagged:
        cells = {}
        fs = by_case[c.name]
        tripped = any(f.rule == "ride_through" for f in fs)
        own = {k for k, *_ in KEY_METRICS.get(c.det.category, [])}
        for k, h, u, d in cols:
            if k not in own:
                continue
            if k == "ride":
                if tripped:
                    cells[k] = ("TRIPPED", "Non-compliance", next(f.message for f in fs if f.rule == "ride_through"))
                continue
            m = c.metrics.get(k)
            if m is None or (tripped and k != "ride"):
                continue
            mf = [f for f in fs if f.metric == k and not f.rule.startswith("cmp")]
            lab = min((f.label for f in mf), key=lambda l: ORDER[l]) if mf else None
            if lab is None:
                continue                      # only values to be improved are shown
            # Added 2026-12-03: do not emit an indicator with no finite value.
            v = _indicator_display_value(m.value)
            if v is None:
                continue
            cells[k] = (v, lab, " | ".join(f.message for f in mf))
        # findings on metrics outside the key set -> extra columns
        for f in fs:
            if f.rule == "ride_through":
                continue
            key = f"CMP_{f.metric}" if f.rule.startswith("cmp") else f.metric
            if key in cells or key in [k for k, *_ in cols]:
                continue
            if key not in EXTRA:
                key = f.metric if f.metric in METRIC_DEFS else None
                if key is None:
                    continue
            if key.startswith("CMP_"):
                rr = cmp_by_rms.get(c.name, [])
                # Added 2026-12-03: resolve configured CMP metrics/signals through the helper above.
                v = _comparison_indicator_value(key, rr)
            else:
                m = c.metrics.get(key)
                v = _num(m.value) if m else _num(f.value)
            # Added 2026-12-03: skip uncalculable extra / RMS–EMT metrics too.
            v = _indicator_display_value(v)
            if v is None:
                continue
            same = [g for g in fs if (f"CMP_{g.metric}" if g.rule.startswith("cmp") else g.metric) == key]
            lab = min((g.label for g in same), key=lambda l: ORDER[l])
            cells[key] = (v, lab, " | ".join(g.message for g in same))
            if key not in extra_needed:
                extra_needed.append(key)
        # Keep non-metric findings in the main report, but omit empty rows
        # from the indicator table when no displayable indicator was found.
        if not cells:
            continue
        worst = min((f.label for f in fs), key=lambda l: ORDER[l])
        rows.append(dict(test=c.test.id, platform=c.sig.platform, case=c,
                         study=cat.CATEGORY_NAME.get(c.det.category, ""), conditions=c.test.describe(),
                         cells=cells, sort=(ORDER[worst], STUDIES.index(c.det.category), c.test.platform, c.test.no)))
    for k in extra_needed:
        group_of[k] = "RMS vs EMT" if k.startswith("CMP_") else "Other"
        if k in EXTRA:
            h, u, d = EXTRA[k]
        else:
            unit = METRIC_DEFS.get(k, ("", "", ""))[0]
            h, u, d = k, unit, 3
        cols.append((k, h, u, d))
    rows.sort(key=lambda r: r["sort"])
    flagged_cols = {k for r in rows for k, (_v, lab, _t) in r["cells"].items() if lab in ORDER}
    cols = [(k, h, u, d, group_of.get(k, "")) for k, h, u, d in cols if k in flagged_cols]
    return cols, rows


WIDTHS = [9, 22, 40, 26, 11, 22, 13, 13, 13]


def flagged_items(cols, row):
    """the red / orange values of one test, red first, in column order:
    list of (indicator, unit/target, decimals, value, label, reason)"""
    out = []
    for k, h, u, d, _g in cols:
        cell = row["cells"].get(k)
        if cell is None or cell[1] not in ORDER:
            continue
        v, lab, tip = cell
        out.append((ORDER[lab], h, u, d, v, lab, tip))
    out.sort(key=lambda x: x[0])
    return [x[1:] for x in out]


def _col_starts_px(ncols_total: int) -> List[int]:
    widths = WIDTHS + [13] * max(0, ncols_total - len(WIDTHS))
    xs, x = [], 0
    for w in widths:
        xs.append(x)
        x += int(w * 7 + 5)
    return xs


def _add_graphs(ws, res, rows, r, path, hr, table_end):
    from openpyxl.drawing.image import Image as XLImage
    from . import concern_plots as cp
    out_dir = os.path.splitext(path)[0] + "_graphs"
    by_name = {c.name: c for c in res.cases}
    pair_of = {x.rms_case: x.emt_case for x in res.cmp_rows}
    items = []
    for row in rows:
        c = row["case"]
        for kind in cp.concerns_for(row["cells"]):
            pair = (c, by_name[pair_of[c.name]]) if kind == "cmp" and c.name in pair_of else None
            png = cp.make(c, kind, res.criteria, out_dir, pair)
            if png:
                msgs = [tip for k, (_v, lab, tip) in row["cells"].items()
                        if lab and (("cmp" if k.startswith("CMP_") else cp.CONCERN.get(k)) == kind
                                    or (kind == "trip" and k == "ride"))]
                items.append((row, kind, png, (msgs[0] if msgs else "").split(" | ")[0]))
    if not items:
        return r
    ws._con4_tmp_dir = out_dir
    ws.cell(row=r, column=1, value="Graphs for debugging").font = Font(bold=True, size=12, color="1F3864")
    ws.cell(row=r + 1, column=1, value="Top: input applied by the test. Bottom: quantity concerned. Red dashed = limit; "
                                       "grey vertical = start of the disturbance. Click a test ID in the table to jump here.").font = Font(size=9, italic=True, color="595959")
    r += 3
    xs = _col_starts_px(len(WIDTHS))
    second_col = next((i for i, x in enumerate(xs) if x >= 520), len(xs) - 1) + 1
    first_link = {}
    IMG_ROWS = 16
    for i, (row, kind, png, msg) in enumerate(items):
        col = 1 if i % 2 == 0 else second_col
        if i % 2 == 0 and i > 0:
            r += IMG_ROWS + 2
        t = ws.cell(row=r, column=col, value=f"{row['test']} – {msg}" if msg else row["test"])
        t.font = Font(bold=True, size=9, color="9C0006" if any(lab == "Non-compliance" for _v, lab, _t in row["cells"].values()) else "974706")
        img = XLImage(png)
        img.anchor = f"{get_column_letter(col)}{r + 1}"
        ws.add_image(img)
        first_link.setdefault(row["test"], r)
    r += IMG_ROWS + 2
    # hyperlinks from the table's test cells to their first graph
    for rr in range(hr + 1, table_end):
        tc = ws.cell(row=rr, column=1)
        if tc.value in first_link:
            tc.hyperlink = f"#{ws.title}!A{first_link[tc.value]}"
            tc.font = Font(bold=True, color="1F4FBF", underline="single")
    return r


def write_dev_sheet(res, path: str, label: str = "", graphs: bool = True) -> str:
    cols, rows = build_rows(res)
    wb = Workbook()
    ws = wb.active
    ws.title = "Indicators"
    ws.sheet_view.showGridLines = False
    proj = res.project
    ncols = 3 + len(cols)

    ws.cell(row=1, column=1, value="CON-4 model self-assessment – tests with red / orange indicators").font = Font(bold=True, size=13, color="1F3864")
    ws.cell(row=2, column=1, value=(f"{proj.get('project_name', '')}{'  |  ' + label if label else ''}  |  "
                                    f"{proj.get('connectivity_quantum_mw')} MW, POI {proj.get('vbase_kv')} kV  |  "
                                    f"CTUIL List of Studies Rev.0 (09.03.2025)  |  {len(res.cases)} result files analysed  |  "
                                    f"generated {_dt.datetime.now():%d-%m-%Y %H:%M}")).font = Font(color="595959", size=9)
    leg = ws.cell(row=3, column=1, value="Red = beyond the limit    Orange = close to the limit / needs review    "
                                         "(only indicators to be improved are listed - a test with several appears on several lines; hover a value for the reason)")
    leg.font = Font(color="595959", size=9, italic=True)

    hr = 5
    heads = ["Test", "Study", "Conditions (CTUIL list)", "Indicator", "Value", "Unit / target"]
    for j, h in enumerate(heads, 1):
        c1 = ws.cell(row=hr, column=j, value=h)
        c1.fill, c1.font, c1.border = HEAD_FILL, Font(color="FFFFFF", bold=True, size=10), BOX
        c1.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[hr].height = 22

    r = hr + 1
    if not rows:
        ws.cell(row=r, column=1, value="No red or orange indicator in the analysed results.").font = Font(bold=True, color="375623")
        r += 1
    for row in rows:
        items = flagged_items(cols, row)
        r0 = r
        for i, (h, u, d, v, lab, tip) in enumerate(items):
            for j, val in enumerate([row["test"], row["study"], row["conditions"]] if i == 0 else [None] * 3, 1):
                c = ws.cell(row=r, column=j, value=val)
                c.border = BOX
                c.alignment = Alignment(vertical="top", wrap_text=(j >= 2))
                if j == 1:
                    c.font = Font(bold=True)
                elif j == 3:
                    c.font = Font(size=9, color="595959")
            ci = ws.cell(row=r, column=4, value=h)
            ci.border, ci.alignment = BOX, Alignment(vertical="top", wrap_text=True)
            cv = ws.cell(row=r, column=5, value=v)
            cv.border, cv.alignment = BOX, Alignment(horizontal="right", vertical="top")
            if isinstance(v, float) and d is not None:
                cv.number_format = "0" if d == 0 else "0." + "0" * d
            cv.fill, cv.font = STYLE[lab]
            if tip:
                cm = Comment(tip[:600], "CON-4 analyzer")
                cm.width, cm.height = 320, 90
                cv.comment = cm
            cu = ws.cell(row=r, column=6, value=u or None)
            cu.border, cu.alignment, cu.font = BOX, Alignment(vertical="top", wrap_text=True), Font(size=9, color="595959")
            r += 1
        # explicit heights (wrapped text): keeps the graphs below from overlapping the table
        need = max(1, math.ceil(len(row["study"]) / 21), math.ceil(len(row["conditions"]) / 46),
                   max(math.ceil(len(str(it[0])) / 25) for it in items))
        per = max(1, math.ceil(need / len(items)))
        for rr in range(r0, r):
            ws.row_dimensions[rr].height = 15 * per + 2
        if r - r0 > 1:
            for j in (1, 2, 3):
                ws.merge_cells(start_row=r0, start_column=j, end_row=r - 1, end_column=j)
        # thicker line between tests
        for j in range(1, 7):
            cc = ws.cell(row=r - 1, column=j)
            cc.border = Border(left=THIN, right=THIN, top=cc.border.top, bottom=Side(style="medium", color="8EA9DB"))
    table_end = r

    # graphs for debugging: one small graph per flagged metric type, two per row
    if graphs and rows:
        r = _add_graphs(ws, res, rows, r + 1, path, hr, table_end)

    # disclaimer
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(WIDTHS))
    d = ws.cell(row=r, column=1, value=DISCLAIMER)
    d.font = Font(size=9, italic=True, color="404040")
    d.alignment = Alignment(wrap_text=True, vertical="top")
    d.border = Border(top=Side(style="medium", color="1F3864"))
    width_chars = sum(WIDTHS)
    ws.row_dimensions[r].height = max(60, 15 * (len(DISCLAIMER) // max(60, int(width_chars * 1.1)) + 2))

    for j, w in enumerate(WIDTHS, 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = ws.cell(row=hr + 1, column=1)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f"{hr}:{hr}"
    wb.save(path)
    tmp = getattr(ws, "_con4_tmp_dir", None)      # images are embedded in the workbook; drop the PNGs
    if tmp and os.path.isdir(tmp):
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return path
