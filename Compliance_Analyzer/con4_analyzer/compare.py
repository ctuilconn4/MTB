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
    return rows, finds
