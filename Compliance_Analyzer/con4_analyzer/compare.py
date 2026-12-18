"""
RMS (PSS/E) vs EMT (PSCAD) comparison for paired CTUIL tests.
Per-window mean error (ME), mean absolute error (MAE) and max error (MXE),
following the IEC 61400-27-2 windowing idea, with a short transient
exclusion after each window boundary.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

from .rules import Finding

SIGS = ("P", "Q", "V", "Iq")


@dataclass
class CmpRow:
    rms_case: str
    emt_case: str
    rms_test: str
    emt_test: str
    window: str
    signal: str
    me: float
    mae: float
    mxe: float
    note: str = ""


def _ref_time(case) -> Optional[float]:
    d = case.det
    return d.times.get("t_main") if d.category in ("FR", "IFR", "FRANGE", "RATED") else d.times.get("t0")


def _rel_windows(case) -> Dict[str, tuple]:
    d, t_ref = case.det, _ref_time(case)
    return {k: (a - t_ref, b - t_ref) for k, (a, b) in d.windows.items()
            if k in ("pre", "during", "recovery", "settling", "response", "settled", "ramp")}


def compare_pair(rms, emt, criteria) -> (List[CmpRow], List[Finding]):
    rows: List[CmpRow] = []
    finds: List[Finding] = []
    tr, te = _ref_time(rms), _ref_time(emt)
    if tr is None or te is None:
        return rows, finds
    R = criteria["rules"]["cmp_window"]
    excl = R["transient_exclusion_s"]
    note = ""
    if rms.test and emt.test and rms.test.params.get("p0") != emt.test.params.get("p0"):
        note = f"Dispatch differs in the CTUIL list (RMS P0={rms.test.params.get('p0')}, EMT P0={emt.test.params.get('p0')})"
    p_r, p_e = rms.det.baseline.get("P"), emt.det.baseline.get("P")
    if not note and p_r is not None and p_e is not None and abs(p_r - p_e) > 0.03:
        note = f"Pre-event P differs between the runs (RMS {p_r:.3f}, EMT {p_e:.3f} pu); no findings raised"
    wins = _rel_windows(emt)
    t_rel_end = min(rms.sig.t[-1] - tr, emt.sig.t[-1] - te)
    for wname, (a, b) in wins.items():
        b = min(b, t_rel_end)
        a2 = a + (excl if wname in ("during", "recovery") else 0.0)
        if b - a2 < 0.05:
            continue
        dt = max(rms.sig.dt, 1e-3)
        grid = np.arange(a2, b, dt)
        for s in SIGS:
            if not (rms.sig.has(s) and emt.sig.has(s)):
                continue
            xr = np.interp(grid + tr, rms.sig.t, rms.sig.get(s))
            xe = np.interp(grid + te, emt.sig.t, emt.sig.get(s))
            e = xr - xe
            rows.append(CmpRow(rms.name, emt.name, rms.test.id, emt.test.id, wname, s,
                               float(e.mean()), float(np.abs(e).mean()), float(np.abs(e).max()), note))
            lim = R.get(f"mae_{wname}")
            mae = float(np.abs(e).mean())
            if lim and s in ("P", "Q") and mae > lim and not note:
                finds.append(Finding(rms.name, rms.test.id, rms.det.category, "cmp_window", f"MAE_{s}", wname,
                                     mae, f"<= {lim:g} pu", "Observation", round((mae - lim) / lim, 3),
                                     round(R["weight"] * (1 + min((mae - lim) / lim, 2.0)), 2), R["clause"],
                                     f"{s} differs between RMS ({rms.test.id}) and EMT ({emt.test.id}) in the "
                                     f"{wname} window: MAE {mae:.3f} pu, max {np.abs(e).max():.3f} pu"))
    # timing comparison
    Rt = criteria["rules"]["cmp_timing"]
    for m in ("P_recovery_s", "Iq_response_ms"):
        a, b = rms.metrics.get(m), emt.metrics.get(m)
        if a and b and all(math.isfinite(x) for x in (a.value, b.value)):
            diff = a.value - b.value
            if m == "Iq_response_ms":
                diff /= 1000.0
            rows.append(CmpRow(rms.name, emt.name, rms.test.id, emt.test.id, "metric", m,
                               diff, abs(diff), abs(diff), note))
            if abs(diff) > Rt["max_diff_s"] and not note:
                finds.append(Finding(rms.name, rms.test.id, rms.det.category, "cmp_timing", m, "metric",
                                     diff, f"|diff| <= {Rt['max_diff_s']} s", "Observation",
                                     round(abs(diff) / Rt["max_diff_s"] - 1, 3), Rt["weight"] * 2, Rt["clause"],
                                     f"{m}: RMS {a.value:.3g} vs EMT {b.value:.3g} "
                                     f"({'s' if m.endswith('_s') else 'ms'})"))
    # Added 2026-12-03: isolated extension for configured cross-model response thresholds.
    _append_configured_response_comparisons(rms, emt, criteria, rows, finds, note)
    return rows, finds


# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: flag configured RMS–EMT waveform and response-metric deviations while
# preserving the existing P/Q and recovery/Iq timing checks above. Remove this
# block and its call above to restore the earlier comparison behavior.
def _append_configured_response_comparisons(rms, emt, criteria, rows, findings, note=""):
    rules = criteria.get("rules", {})
    cfg = rules.get("cmp_response", {})
    if not cfg or note:
        return

    # Reuse existing per-window pu limits unless an individual signal overrides them.
    window_cfg = rules.get("cmp_window", {})
    signal_specs = cfg.get("signal_mae", {})
    signals = list(dict.fromkeys(cfg.get("signals", []) + list(signal_specs)))
    signal_limits = cfg.get("signal_mae_pu", {})
    tr, te = _ref_time(rms), _ref_time(emt)
    if tr is None or te is None:
        return
    wins = _rel_windows(emt)
    t_rel_end = min(rms.sig.t[-1] - tr, emt.sig.t[-1] - te)
    excl = float(window_cfg.get("transient_exclusion_s", 0.0))
    weight = float(cfg.get("weight", 4))
    label = cfg.get("label", "Observation")
    clause = cfg.get("clause", "Project-defined RMS-EMT model comparison tolerance")
    provisional = bool(cfg.get("provisional", True))

    def series(case, key):
        if key == "I_total":
            from .metrics import current_mag
            return current_mag(case.sig)
        if key == "f" and not case.sig.has("f") and case.sig.has("fsrc"):
            return case.sig.get("fsrc")
        return case.sig.get(key) if case.sig.has(key) else None

    rows_by_key = {(r.window, r.signal): r for r in rows}
    flagged_signal_windows = {(f.metric, f.window) for f in findings}
    for key in signals:
        xr_all, xe_all = series(rms, key), series(emt, key)
        if xr_all is None or xe_all is None:
            continue
        overrides = signal_limits.get(key, {})
        spec = signal_specs.get(key, {})
        unit = spec.get("unit", "pu")
        per_window = spec.get("windows", {})
        for window, (a, b) in wins.items():
            b = min(b, t_rel_end)
            a2 = a + (excl if window in ("during", "recovery") else 0.0)
            if b - a2 < 0.05:
                continue
            limit = per_window.get(window, spec.get("max_mae"))
            if limit is None:
                limit = overrides.get(window, window_cfg.get(f"mae_{window}"))
            if limit is None:
                continue
            row = rows_by_key.get((window, key))
            if row is None:
                dt = max(rms.sig.dt, 1e-3)
                grid = np.arange(a2, b, dt)
                if grid.size < 2:
                    continue
                xr = np.interp(grid + tr, rms.sig.t, xr_all)
                xe = np.interp(grid + te, emt.sig.t, xe_all)
                err = xr - xe
                row = CmpRow(rms.name, emt.name, rms.test.id, emt.test.id, window, key,
                             float(err.mean()), float(np.abs(err).mean()), float(np.abs(err).max()), note)
                rows.append(row)
                rows_by_key[(window, key)] = row
            if row.mae <= float(limit) or (f"MAE_{key}", window) in flagged_signal_windows:
                continue
            excess = (row.mae - float(limit)) / float(limit) if float(limit) else 1.0
            findings.append(Finding(
                rms.name, rms.test.id, rms.det.category, "cmp_response", f"MAE_{key}", window,
                row.mae, f"<= {float(limit):g} {unit}", label, round(excess, 3),
                round(weight * (1 + min(excess, 2.0)), 2), clause,
                f"{key} differs between RMS ({rms.test.id}) and EMT ({emt.test.id}) in {window}: "
                f"MAE {row.mae:.3f} {unit} exceeds {float(limit):g} {unit}; "
                f"max difference {row.mxe:.3f} {unit}",
                provisional))
            flagged_signal_windows.add((f"MAE_{key}", window))

    # Scalar response tolerances are independently configurable in the JSON.
    metric_limits = cfg.get("metric_max_abs_diff", {})
    existing_metric_rows = {r.signal for r in rows if r.window == "metric"}
    existing_metric_flags = {f.metric for f in findings if f.window == "metric"}
    for metric, spec in metric_limits.items():
        left, right = rms.metrics.get(metric), emt.metrics.get(metric)
        if not left or not right or not all(math.isfinite(x) for x in (left.value, right.value)):
            continue
        diff = left.value - right.value
        adiff = abs(diff)
        limit = float(spec["max_diff"])
        unit = spec.get("unit", left.unit or "")
        if metric not in existing_metric_rows:
            rows.append(CmpRow(rms.name, emt.name, rms.test.id, emt.test.id, "metric", metric,
                               diff, adiff, adiff, note))
            existing_metric_rows.add(metric)
        if adiff <= limit or metric in existing_metric_flags:
            continue
        excess = (adiff - limit) / limit if limit else 1.0
        findings.append(Finding(
            rms.name, rms.test.id, rms.det.category, "cmp_response", metric, "metric", diff,
            f"|difference| <= {limit:g} {unit}", label, round(excess, 3),
            round(weight * (1 + min(excess, 2.0)), 2), clause,
                f"{metric}: RMS {rms.test.id} {left.value:.3g} vs EMT {emt.test.id} {right.value:.3g}; "
            f"difference {adiff:.3g} {unit} exceeds {limit:g} {unit}", provisional))
# END CODEX EXTENSION — 2026-12-03
