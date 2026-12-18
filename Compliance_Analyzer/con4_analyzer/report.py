"""
Excel report (openpyxl). Colour-coded; never uses the word PASS.
"""
from __future__ import annotations

import datetime as _dt
import math
import os
from collections import Counter, defaultdict
from typing import List, Optional

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import catalogue as cat
from .metrics import METRIC_DEFS

FILL = {
    "Non-compliance": PatternFill("solid", fgColor="FFC7CE"),
    "Observation": PatternFill("solid", fgColor="FFEB9C"),
    "Data issue": PatternFill("solid", fgColor="D9D9D9"),
    "Not submitted": PatternFill("solid", fgColor="F2F2F2"),
    "head": PatternFill("solid", fgColor="1F3864"),
    "sub": PatternFill("solid", fgColor="D9E1F2"),
}
FONT_LABEL = {
    "Non-compliance": Font(color="9C0006", bold=True),
    "Observation": Font(color="7F6000", bold=True),
    "Data issue": Font(color="404040", bold=True),
}
HEAD_FONT = Font(color="FFFFFF", bold=True)
THIN = Border(bottom=Side(style="thin", color="BFBFBF"))
WRAP = Alignment(wrap_text=True, vertical="top")
ORDER = {"Non-compliance": 0, "Observation": 1, "Data issue": 2}

DISCLAIMER = ("This report flags non-compliances, observations and data issues only. It does not certify "
              "compliance: a test without findings is simply reported without a label. The final "
              "compliance decision rests with CTUIL.")


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        if math.isnan(v):
            return ""
        if math.isinf(v):
            return "never"
        return round(v, 4)
    return v


def _table(ws, headers: List[str], rows: List[list], widths: Optional[List[int]] = None, start_row: int = 1,
           label_col: Optional[int] = None, freeze=True):
    for j, h in enumerate(headers, 1):
        c = ws.cell(row=start_row, column=j, value=h)
        c.fill, c.font, c.alignment = FILL["head"], HEAD_FONT, Alignment(wrap_text=True, vertical="center")
    for i, r in enumerate(rows, start_row + 1):
        for j, v in enumerate(r, 1):
            c = ws.cell(row=i, column=j, value=_fmt(v))
            c.alignment = WRAP
            c.border = THIN
        if label_col is not None:
            lab = r[label_col - 1]
            if lab in FILL:
                ws.cell(row=i, column=label_col).fill = FILL[lab]
                if lab in FONT_LABEL:
                    ws.cell(row=i, column=label_col).font = FONT_LABEL[lab]
    if widths:
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w
    if freeze:
        ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
    if rows:
        ws.auto_filter.ref = f"A{start_row}:{get_column_letter(len(headers))}{start_row + len(rows)}"


MATRIX_GROUPS = [
    ("Identification / data", {"data_identification", "data_init_drift", "data_dispatch", "data_applied_v",
                               "data_applied_f", "data_channels"}),
    ("Quantum (K.1)", {"data_quantum"}),
    ("Ride-through / trip", {"ride_through", "current_blocking"}),
    ("Reactive current", {"iq_response", "iq_support_present", "k_factor", "delta_iq_required"}),
    ("P recovery / held", {"p_recovery", "p_held_hvrt", "final_deviation", "post_fault_overvoltage"}),
    ("Damping", {"damping", "undamped"}),
    ("Frequency response", {"fr_droop", "fr_deadband", "fr_settling", "ifr", "frange_p_constant"}),
    ("Rated output", {"rated_output", "rated_pf"}),
    ("Ramp", {"ramp_rate", "ramp_setpoint", "ramp_overshoot"}),
    ("Q capability", {"qcap"}),
    ("RMS vs EMT", {"cmp_window", "cmp_timing"}),
]
# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: place generic configured model-deviation findings in the RMS–EMT group.
MATRIX_GROUPS.append(("RMS vs EMT response deviations", {"cmp_response"}))
# END CODEX EXTENSION — 2026-12-03
ABBR = {"Non-compliance": "NC", "Observation": "OBS", "Data issue": "DATA"}


def write_report(res, path: str, plot_dir: Optional[str] = None) -> str:
    wb = Workbook()
    proj = res.project
    crit = res.criteria
    cases = res.cases
    finds = sorted(res.findings, key=lambda f: (ORDER.get(f.label, 3), -f.criticality))
    labels = Counter(f.label for f in finds)

    # ------------------------------------------------------------ Read Me
    ws = wb.active
    ws.title = "Read Me"
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 110
    lines = [
        ("CON-4 Results Analyzer - CTUIL plant-level studies", None),
        ("Project", proj.get("project_name", "")),
        ("Connectivity quantum", f"{proj.get('connectivity_quantum_mw')} MW (P, Q in pu on this base)"),
        ("POI nominal voltage", f"{proj.get('vbase_kv')} kV"),
        ("Run on", _dt.datetime.now().strftime("%d-%m-%Y %H:%M")),
        ("Files analysed", len(cases)),
        ("Test list", "CTUIL List of studies/tests to be conducted by RE Generators/Parks, Rev.0 dated 09.03.2025 "
                      "(Sections F and G: 77 EMT + 40 RMS plant-level tests)"),
        ("Criteria profile", f"{crit.get('profile')} - version {crit.get('version')}"),
        ("", None),
        ("Labels", None),
        ("Non-compliance", "A criterion is breached (limit and clause shown with each finding)"),
        ("Observation", "Within the limit but close to it, or behaviour needing explanation (damping, RMS-EMT mismatch ...)"),
        ("Data issue", "Test set-up or data problem: initialisation, dispatch, applied disturbance, missing channels, "
                       "uncertain identification"),
        ("(no label)", "No finding raised for that metric"),
        ("", None),
        ("Important", DISCLAIMER),
        ("Provisional limits", "Rules marked 'provisional' use placeholder limits (e.g. 30 ms Iq response, 90% P in 1 s "
                               "from the Draft CEA TSCG 2026) that must be confirmed against the gazetted CEA text. "
                               "See the Criteria sheet."),
        ("Not assessed", "Power-quality tests EMT 1-12 (harmonics, DC injection, flicker) and unit-level "
                         "benchmarking (Sections D, E) are outside this version."),
        ("", None),
        ("Sheets", "NC & OBS Summary (max. 5 metrics per test) | Summary | Focus Areas | Findings | Case Matrix | Events | Metrics | RMS vs EMT | Coverage | "
                   "Metric Dictionary | Criteria | Plots"),
    ]
    for i, (a, b) in enumerate(lines, 1):
        ca = ws.cell(row=i, column=1, value=a)
        cb = ws.cell(row=i, column=2, value=b)
        cb.alignment = WRAP
        if i == 1:
            ca.font = Font(size=14, bold=True, color="1F3864")
        elif b is None and a:
            ca.font = Font(bold=True, color="1F3864")
        else:
            ca.font = Font(bold=True)
        if a in FILL:
            ca.fill = FILL[a]
            ca.font = FONT_LABEL.get(a, Font(bold=True))
    if "SYNTHETIC" in str(proj.get("project_name", "")).upper():
        r = len(lines) + 2
        c = ws.cell(row=r, column=1, value="DEMO DATA")
        c.font = Font(bold=True, color="C00000")
        ws.cell(row=r, column=2, value="Results in this workbook come from SYNTHETIC files generated to test the "
                                       "tool (with deliberately planted problems). They are not plant results.").font = Font(color="C00000")

    # ------------------------------------------------------------ Summary
    ws = wb.create_sheet("Summary")
    ws.column_dimensions["A"].width = 42
    for col in "BCDEFG":
        ws.column_dimensions[col].width = 16
    td = [t for t in cat.CATALOGUE if t.category in cat.TIME_DOMAIN]
    received = {c.test.id for c in cases if c.test}
    kpis = [
        ("Files analysed", len(cases)),
        ("Files identified as a CTUIL test", sum(1 for c in cases if c.test)),
        ("  ... with low identification confidence", sum(1 for c in cases if c.det and c.det.match and c.det.match.confidence == "low")),
        ("Files that could not be read", sum(1 for c in cases if c.error)),
        ("CTUIL time-domain tests covered", f"{len(received & {t.id for t in td})} of {len(td)}"),
        ("Non-compliance findings", labels.get("Non-compliance", 0)),
        ("Observation findings", labels.get("Observation", 0)),
        ("Data issue findings", labels.get("Data issue", 0)),
        ("Cases with at least one Non-compliance", len({f.case for f in finds if f.label == "Non-compliance"})),
    ]
    ws.cell(row=1, column=1, value="Summary").font = Font(size=13, bold=True, color="1F3864")
    for i, (a, b) in enumerate(kpis, 3):
        ws.cell(row=i, column=1, value=a).font = Font(bold=True)
        c = ws.cell(row=i, column=2, value=b)
        for lab in ("Non-compliance", "Observation", "Data issue"):
            if a.startswith(lab):
                c.fill = FILL[lab]
                c.font = FONT_LABEL[lab]
    r0 = len(kpis) + 5
    ws.cell(row=r0 - 1, column=1, value="By study").font = Font(bold=True, color="1F3864")
    by = defaultdict(lambda: [0, 0, 0, 0])
    for c in cases:
        key = cat.CATEGORY_NAME.get(c.det.category, "Unidentified") if c.det and c.det.category else "Unidentified"
        by[key][0] += 1
    for f in finds:
        key = cat.CATEGORY_NAME.get(f.category, "Unidentified") if f.category != "-" else "Unidentified"
        by[key][1 + ORDER.get(f.label, 2)] += 1
    rows = [[k, v[0], v[1], v[2], v[3]] for k, v in sorted(by.items())]
    _table(ws, ["Study", "Files", "Non-compliance", "Observation", "Data issue"], rows, start_row=r0, freeze=False)
    for i, r in enumerate(rows, r0 + 1):
        for j, lab in ((3, "Non-compliance"), (4, "Observation"), (5, "Data issue")):
            if r[j - 1]:
                ws.cell(row=i, column=j).fill = FILL[lab]
    r1 = r0 + len(rows) + 3
    ws.cell(row=r1 - 1, column=1, value="Top focus areas (ranked by total criticality)").font = Font(bold=True, color="1F3864")
    top = [x for x in res.focus if x["label"] != "Data issue"][:8]
    _table(ws, ["Rule", "Label", "Cases", "Tests", "Worst finding", "Likely cause"],
           [[x["rule"], x["label"], x["n_cases"], x["tests"], x["worst"], x["likely_cause"]] for x in top],
           start_row=r1, label_col=2, freeze=False)
    for col, w in zip("ABCDEF", (24, 16, 8, 26, 60, 60)):
        ws.column_dimensions[col].width = max(ws.column_dimensions[col].width or 0, w)
    ws.cell(row=r1 + len(top) + 2, column=1, value=DISCLAIMER).font = Font(italic=True, color="595959")

    # ------------------------------------------------------------ Focus Areas
    ws = wb.create_sheet("Focus Areas")
    _table(ws, ["Rule", "Label", "Findings", "Cases", "Tests", "Studies", "Total criticality", "Max criticality",
                "Worst finding", "Likely cause / where to look", "Clause", "Provisional limit"],
           [[x["rule"], x["label"], x["n_findings"], x["n_cases"], x["tests"], x["categories"],
             x["total_criticality"], x["max_criticality"], x["worst"], x["likely_cause"], x["clause"],
             "yes" if x["provisional"] else ""] for x in res.focus],
           widths=[20, 15, 9, 8, 22, 22, 11, 11, 55, 55, 35, 10], label_col=2)

    # ------------------------------------------------------------ Findings
    ws = wb.create_sheet("Findings")
    _table(ws, ["Label", "Criticality", "File", "Test", "Study", "Rule", "Metric", "Window", "Value", "Limit",
                "Severity", "Finding", "Clause", "Provisional"],
           [[f.label, f.criticality, f.case, f.test_id, cat.CATEGORY_NAME.get(f.category, f.category), f.rule,
             f.metric, f.window, f.value, f.limit, f.severity, f.message, f.clause, "yes" if f.provisional else ""]
            for f in finds],
           widths=[15, 10, 28, 9, 20, 18, 18, 10, 10, 18, 9, 70, 40, 10], label_col=1)

    # ------------------------------------------------------------ Case Matrix
    ws = wb.create_sheet("Case Matrix")
    heads = ["File", "Test", "Study", "Conditions"] + [g for g, _ in MATRIX_GROUPS]
    per_case = defaultdict(list)
    for f in finds:
        per_case[f.case].append(f)
    mrows = []
    for c in sorted(cases, key=lambda c: (c.test.platform, c.test.no) if c.test else ("Z", 0)):
        row = [c.name, c.test.id if c.test else "-",
               cat.CATEGORY_NAME.get(c.det.category, "-") if c.det and c.det.category else "-",
               c.test.describe() if c.test else ""]
        for _g, rules in MATRIX_GROUPS:
            labs = [f.label for f in per_case[c.name] if f.rule in rules]
            row.append(ABBR[min(labs, key=lambda l: ORDER[l])] if labs else "")
        mrows.append(row)
    _table(ws, heads, mrows, widths=[28, 9, 20, 42] + [12] * len(MATRIX_GROUPS))
    inv = {v: k for k, v in ABBR.items()}
    for i, r in enumerate(mrows, 2):
        for j in range(5, 5 + len(MATRIX_GROUPS)):
            v = r[j - 1]
            if v:
                cc = ws.cell(row=i, column=j)
                cc.fill = FILL[inv[v]]
                cc.font = FONT_LABEL[inv[v]]
                cc.alignment = Alignment(horizontal="center")

    # ------------------------------------------------------------ Events
    ws = wb.create_sheet("Events")
    erows = []
    for c in cases:
        d = c.det
        if d is None:
            erows.append([c.name, "", "ERROR", "", "", "", c.error[:200]] + [""] * 9)
            continue
        m = d.match
        fe = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.features.items()}
        erows.append([
            c.name, c.sig.platform, d.category or "none", m.test.id if m and m.test else "-",
            ", ".join(m.alternatives) if m else "", m.confidence if m else "", (m.note if m else "") + ("; " if m and m.note and d.flags else "") + "; ".join(d.flags),
            d.driver, round(d.t_settle, 3), _fmt(d.times.get("t0")), _fmt(d.times.get("tc")), _fmt(d.times.get("tr")),
            _fmt(d.times.get("t_main")),
            "; ".join(f"{k} {a:.3f}-{b:.3f}" for k, (a, b) in d.windows.items()),
            ", ".join(f"{k}={v}" for k, v in fe.items()),
            "; ".join(f"{k}<-{v}" for k, v in c.sig.mapping.items()) + (" | " + "; ".join(c.sig.notes) if c.sig.notes else ""),
        ])
    _table(ws, ["File", "Platform", "Detected study", "CTUIL test", "Alternatives", "Confidence", "Notes / flags",
                "Driver signal", "t settle (s)", "t0 start (s)", "tc clear (s)", "tr V recov. (s)", "t freq step (s)",
                "Windows (s)", "Detected features", "Channel mapping / unit notes"],
           erows, widths=[28, 9, 12, 10, 14, 11, 45, 10, 9, 9, 9, 9, 9, 45, 50, 70])

    # ------------------------------------------------------------ Metrics
    ws = wb.create_sheet("Metrics")
    mrows = []
    for c in cases:
        for m in c.metric_list:
            mrows.append([c.name, c.test.id if c.test else "-",
                          cat.CATEGORY_NAME.get(c.det.category, "-") if c.det and c.det.category else "-",
                          m.window, m.name, m.value, m.unit, m.note, METRIC_DEFS.get(m.name, ("", "", ""))[2]])
    _table(ws, ["File", "Test", "Study", "Window", "Metric", "Value", "Unit", "Note", "Definition"], mrows,
           widths=[28, 9, 20, 11, 22, 11, 8, 38, 70])

    # ------------------------------------------------------------ RMS vs EMT
    ws = wb.create_sheet("RMS vs EMT")
    _table(ws, ["RMS file", "EMT file", "RMS test", "EMT test", "Window", "Signal / metric", "ME (RMS-EMT)",
                "MAE", "Max |error|", "Note"],
           [[r.rms_case, r.emt_case, r.rms_test, r.emt_test, r.window, r.signal, r.me, r.mae, r.mxe, r.note]
            for r in res.cmp_rows],
           widths=[26, 26, 9, 9, 10, 15, 12, 10, 11, 60])
    note_row = len(res.cmp_rows) + 3
    for k, txt in enumerate(cat.KNOWN_LIST_ISSUES):
        ws.cell(row=note_row + k, column=1, value=f"Note: {txt}").font = Font(italic=True, color="595959")

    # ------------------------------------------------------------ Coverage
    ws = wb.create_sheet("Coverage")
    crow = [[r["test"], r["platform"], r["no"], r["category"], r["conditions"], r["clause"], r["pair"], r["status"],
             r["files"], r["non_compliance"] or "", r["observation"] or "", r["data_issue"] or ""] for r in res.coverage]
    _table(ws, ["Test", "Platform", "No.", "Study", "Conditions (CTUIL list)", "Clause", "RMS/EMT pair", "Status",
                "Files", "NC", "OBS", "DATA"], crow, widths=[9, 9, 5, 26, 48, 34, 10, 30, 30, 5, 5, 6])
    for i, r in enumerate(crow, 2):
        st = r[7]
        if st.startswith("Not submitted"):
            ws.cell(row=i, column=8).fill = FILL["Not submitted"]
        elif "uncertain" in st:
            ws.cell(row=i, column=8).fill = FILL["Data issue"]
        for j, lab in ((10, "Non-compliance"), (11, "Observation"), (12, "Data issue")):
            if r[j - 1]:
                ws.cell(row=i, column=j).fill = FILL[lab]

    # ------------------------------------------------------------ Metric Dictionary
    ws = wb.create_sheet("Metric Dictionary")
    _table(ws, ["Metric", "Unit", "Window", "Definition"],
           [[k, u, w, d] for k, (u, w, d) in METRIC_DEFS.items()], widths=[24, 9, 14, 100])

    # ------------------------------------------------------------ Criteria
    ws = wb.create_sheet("Criteria")
    rrows = []
    for k, r in crit["rules"].items():
        params = ", ".join(f"{a}={b}" for a, b in r.items()
                           if a not in ("label", "weight", "clause", "text", "provisional", "source", "enabled"))
        rrows.append([k, r.get("text", ""), r.get("label"), r.get("weight"), params, r.get("clause", ""),
                      "yes" if r.get("provisional") else "", r.get("source", ""),
                      "no" if r.get("enabled", True) is False else "yes"])
    _table(ws, ["Rule", "Requirement", "Label", "Weight", "Parameters", "Clause / basis", "Provisional", "Source",
                "Enabled"], rrows, widths=[22, 45, 15, 7, 45, 55, 10, 18, 8], label_col=3)
    r = len(rrows) + 3
    for k, n in enumerate(crit.get("notes", [])):
        ws.cell(row=r + k, column=1, value=n).font = Font(italic=True, color="595959")

    # ------------------------------------------------------------ Plots
    if plot_dir:
        ws = wb.create_sheet("Plots")
        ws.column_dimensions["A"].width = 3
        row = 1
        for c in sorted(cases, key=lambda c: (c.test.platform, c.test.no) if c.test else ("Z", 0)):
            p = os.path.join(plot_dir, os.path.splitext(c.name)[0] + ".png")
            if not os.path.exists(p):
                continue
            ws.cell(row=row, column=2, value=f"{c.name} - {c.test.id if c.test else '?'}").font = Font(bold=True)
            img = XLImage(p)
            img.width, img.height = img.width * 0.8, img.height * 0.8
            ws.add_image(img, f"B{row + 1}")
            row += int(img.height / 20) + 3

    from .key_summary import add_key_sheet
    add_key_sheet(wb, res, index=1)
    for w in wb.worksheets:
        w.page_setup.orientation = "landscape"
        w.page_setup.paperSize = w.PAPERSIZE_A4
        w.sheet_properties.pageSetUpPr.fitToPage = True
        w.page_setup.fitToWidth = 1
        w.page_setup.fitToHeight = 0
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)
    return path
