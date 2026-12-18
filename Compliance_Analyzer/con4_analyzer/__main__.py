"""
Command line:

    python -m con4_analyzer <results folder or files ...> --project project.json --out report.xlsx
    (writes report.html - the main review report -, report.xlsx, report_quick_review.txt,
     report_results.json and report_plots/)

Options:
    --criteria FILE   criteria profile JSON (default: config/criteria_ctuil_2025.json)
    --no-plots        skip PNG plots (faster)
    --template FILE   write an example project.json and exit
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from .analysis import PROJECT_DEFAULTS, run
from .dashboard import export_run, write_dashboard, write_json
from .dev_sheet import write_dev_sheet
from .dev_html import write_dev_html
from .html_report import write_html
from .key_summary import write_summary_html
from .main_report import write_main_report
from .plots import plot_case, plot_pair
from .quick_review import build as build_quick, write_quick
from .report import write_report

TEMPLATE = {
    "project_name": "XYZ 500 MW Solar - CON-4 studies",
    "connectivity_quantum_mw": 500.0,
    "vbase_kv": 400.0,
    "f_nom_hz": 50.0,
    "scr_actual": 4.2,
    "plant_type": "Solar",
    "psse_sbase_mva": 100.0,
    "q_sign_rms": 1.0,
    "q_sign_emt": 1.0,
    "abc_units": "auto",
    "time_offset_emt_s": 0.0,
    "time_offset_rms_s": 0.0,
    "channels": {"_comment": "optional explicit mapping, e.g. 'V': 'VOLT 4001 [POI 400.00]'"},
    "platform_by_file": {"_comment": "optional, e.g. 'case12.csv': 'EMT'"},
    "detection": {"_comment": "optional overrides of detection thresholds, e.g. 'v_recovery_pu': 0.9"},
}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="con4_analyzer", description="CTUIL CON-4 PSS/E + PSCAD results analyzer")
    ap.add_argument("inputs", nargs="*", help="result files or folders (.csv/.txt/.out/.psout)")
    ap.add_argument("--project", help="project.json (quantum, kV base, channel overrides)")
    ap.add_argument("--criteria", help="criteria profile JSON")
    ap.add_argument("--out", default=None,
                    help="output Excel path; the HTML, text and plots are written next to it "
                         "(default: <first input folder>/CON4_Review/CON4_Review.xlsx)")
    ap.add_argument("--no-plots", action="store_true")
    ap.add_argument("--no-html", action="store_true", help="skip the HTML main report")
    ap.add_argument("--images", choices=["link", "embed"], default="link",
                    help="link (default): graphs stay in <out>_plots/ and load when a test is opened - keep the "
                         "folder next to the report; embed: graphs inside the HTML (single larger file)")
    ap.add_argument("--full-html", action="store_true",
                    help="also write the separate all-metrics, key-metrics and dashboard pages")
    ap.add_argument("--no-excel", action="store_true", help="skip the Excel report")
    ap.add_argument("--quick", action="store_true", help="only the one-screen text review (fastest)")
    ap.add_argument("--label", default="", help="submission / revision label shown on the dashboard, e.g. 'Rev-1 (Oct 2026)'")
    ap.add_argument("--dev-data", choices=["embed", "link"], default="embed",
                    help="Indicators HTML graphs: embed = CSV also stored in the page (works when opened from disk, default); "
                         "link = page only reads the CSV files (smaller, must be served over http/intranet)")
    ap.add_argument("--template", help="write an example project.json to this path and exit")
    a = ap.parse_args(argv)
    if a.template:
        with open(a.template, "w", encoding="utf-8") as fh:
            json.dump(TEMPLATE, fh, indent=2)
        print(f"wrote {a.template}")
        return 0
    if not a.inputs:
        ap.error("give at least one result file or folder")
    if not a.out:
        first = a.inputs[0]
        root = first if os.path.isdir(first) else os.path.dirname(os.path.abspath(first))
        a.out = os.path.join(root, "CON4_Review", "CON4_Review.xlsx")
    if a.project is None:
        for cand in [os.path.join(x if os.path.isdir(x) else os.path.dirname(x), "project.json") for x in a.inputs]:
            if os.path.isfile(cand):
                a.project = cand
                print(f"Using project settings: {cand}")
                break
        else:
            print("Note: no project.json given - using defaults (100 MW quantum, 400 kV). "
                  "Create one with --template project.json")
    t0 = time.time()
    res = run(a.inputs, a.project, a.criteria)
    qp = os.path.splitext(a.out)[0] + "_quick_review.txt"
    write_quick(res, qp)
    print("\n" + build_quick(res))
    print(f"Quick review: {qp}")
    base = os.path.splitext(a.out)[0]
    write_json(res, base + "_results.json", a.label)
    write_dev_sheet(res, base + "_Indicators.xlsx", a.label)
    print(f"Indicators:   {base}_Indicators.xlsx   (one sheet: red/orange tests, metric values, disclaimer)")
    write_dev_html(res, base + "_Indicators.html", a.label, a.dev_data)
    print(f"Indicators:   {base}_Indicators.html   (same table + zoomable graphs fed from {os.path.basename(base)}_Indicators_data/*.csv)")
    if a.quick:
        print(f"Results JSON: {base}_results.json")
        return 0
    plot_dir, plot_paths, pair_plots = None, {}, {}
    if not a.no_plots:
        plot_dir = base + "_plots"
        for c in res.cases:
            p = plot_case(c, plot_dir, res.criteria)
            if p:
                plot_paths[c.name] = p
        by_name = {c.name: c for c in res.cases}
        for key in sorted({(r.rms_case, r.emt_case) for r in res.cmp_rows}):
            p = plot_pair(by_name[key[0]], by_name[key[1]], plot_dir)
            if p:
                pair_plots[key] = p
    if not a.no_html:
        write_main_report(res, base + ".html", plot_paths, pair_plots, a.label, a.images)
        print(f"Main report:  {base}.html   (1 NC summary > 2 dashboard > 3 RMS vs EMT > 4 test details)")
        if a.images == "link" and plot_paths:
            print(f"              graphs linked from {os.path.basename(base)}_plots/ - share the report together with that folder")
    if a.full_html:
        write_html(res, base + "_all_metrics.html", plot_paths, a.images)
        write_summary_html(res, base + "_summary.html")
        write_dashboard([export_run(res, a.label)], base + "_dashboard.html")
        print(f"Extra pages:  {base}_all_metrics.html, _summary.html, _dashboard.html")
    if not a.no_excel:
        write_report(res, a.out, plot_dir)
        print(f"Excel report: {a.out}")
    print(f"Results JSON: {base}_results.json   (for the portfolio dashboard)")
    nc = sum(f.label == "Non-compliance" for f in res.findings)
    ob = sum(f.label == "Observation" for f in res.findings)
    di = sum(f.label == "Data issue" for f in res.findings)
    print(f"\n{len(res.cases)} files | Non-compliance {nc} | Observation {ob} | Data issue {di}")
    print(f"done in {time.time() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
