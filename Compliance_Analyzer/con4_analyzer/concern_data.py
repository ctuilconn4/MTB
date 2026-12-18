"""
Backend data for the interactive developer page: for each flagged metric type of a test,
a small CSV with time + the input signal (top panel) + the concerned signal(s) (bottom panel),
plus limit lines. Mirrors concern_plots.py, but returns numbers instead of a picture.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

import numpy as np

from .concern_plots import CONCERN, TITLE, concerns_for  # noqa: F401  (re-exported)

MAX_POINTS = 5000


def _seg(sig, key, a, b):
    t = sig.t
    i, j = int(np.searchsorted(t, a)), int(np.searchsorted(t, b))
    return t[i:j], sig.get(key)[i:j]


def _thin(t: np.ndarray, cols: List[np.ndarray]):
    """keep <= MAX_POINTS rows; min/max of each block kept for the first column so peaks survive"""
    n = t.size
    if n <= MAX_POINTS:
        return t, cols
    k = int(np.ceil(n / (MAX_POINTS / 2)))
    idx = []
    ref = cols[-1]
    for s in range(0, n, k):
        blk = ref[s:s + k]
        if blk.size == 0:
            continue
        a, b = s + int(np.argmin(blk)), s + int(np.argmax(blk))
        idx += sorted({a, b})
    idx = np.array(sorted(set(idx)))
    return t[idx], [c[idx] for c in cols]


def build(case, kind: str, criteria: dict, pair=None) -> Optional[dict]:
    """returns dict(title, x_label, columns:[names], data: 2-D array (rows x cols),
    top:{label, series:[(col, name, colour)]}, bottom:{...}, hlines:[(panel, value, label)], vlines:[(t, label)])"""
    R = criteria["rules"]
    sig, det = case.sig, case.det
    t0 = det.times.get("t0") or det.times.get("t_main") or det.t_settle
    tc, tr, tm = det.times.get("tc"), det.times.get("tr"), det.times.get("t_main")
    end = float(sig.t[-1])
    p0 = det.baseline.get("P", 1.0)
    fkey = "fsrc" if sig.has("fsrc") else "f"
    hl, vl = [], []
    top_key, bot = None, []
    top_lab, bot_lab = "", ""

    if kind in ("trip", "iq", "precov", "pheld", "osc", "vpost"):
        a, b = {"iq": (t0 - 0.1, t0 + 0.35), "trip": (t0 - 0.5, min(end, (tc or end) + 1.0)),
                "precov": (t0 - 0.5, min(end, (tr or tc or t0) + 2.5)),
                "pheld": (t0 - 0.5, min(end, (tr or tc or t0) + 2.5))}.get(kind, (t0 - 0.5, end))
        top_key, top_lab = "V", "V at POI (pu)"
        if kind == "iq":
            bot, bot_lab = [("Iq", "Iq (pu)")], "Iq (pu)"
            vl.append((t0 + R["iq_response"]["max_ms"] / 1000.0, f"{R['iq_response']['max_ms']:g} ms limit"))
            rq = case.metrics.get("delta_Iq_required")
            if rq is not None and np.isfinite(rq.value) and abs(rq.value) > 0.01:
                hl.append(("bottom", det.baseline.get("Iq", 0) + rq.value, f"required ΔIq {rq.value:+.2f} pu"))
        elif kind == "trip":
            bot, bot_lab = [("P", "P (pu)"), ("Iq", "Iq (pu)")], "P, Iq (pu)"
        else:
            bot, bot_lab = [("P", "P (pu)")], "P (pu)"
            if kind == "precov":
                hl.append(("bottom", R["p_recovery"]["pct"] / 100 * p0, f"{R['p_recovery']['pct']:g}% of P0"))
                if tr is not None:
                    vl.append((tr, "voltage recovered"))
                    vl.append((tr + R["p_recovery"]["within_s"], f"+{R['p_recovery']['within_s']:g} s limit"))
            elif kind == "pheld":
                hl.append(("bottom", R["p_held_hvrt"]["min_frac"] * p0, f"{R['p_held_hvrt']['min_frac'] * 100:g}% of P0"))
            elif kind == "osc":
                tol = R["final_deviation"]["tol_pu"]
                hl += [("bottom", p0 + tol, f"P0 +{tol:g}"), ("bottom", p0 - tol, f"P0 -{tol:g}")]
        if kind == "vpost":
            hl.append(("top", R["post_fault_overvoltage"]["max_pu"], "limit"))
    elif kind == "itotal":
        from .metrics import current_mag
        a, b = t0 - 0.5, min(end, (tc or end) + 0.2)
        top_key, top_lab = "V", "V at POI (pu)"
        bot, bot_lab = [("__I_total", "I total (pu)")], "I total (pu)"
        I = current_mag(sig)
        pre = det.windows.get("pre")
        average_s = R["lvrt_current_retention"]["average_ms"] / 1000.0
        pre = pre or (max(float(sig.t[0]), t0 - 0.5), t0 - max(0.02, average_s))
        if I is not None:
            ip, jp = np.searchsorted(sig.t, pre[0]), np.searchsorted(sig.t, pre[1])
            if jp > ip:
                baseline = float(np.median(I[ip:jp]))
                hl += [("bottom", baseline, "pre-fault current"),
                       ("bottom", baseline * R["lvrt_current_retention"]["min_pct"] / 100.0,
                        f"{R['lvrt_current_retention']['min_pct']:g}% current floor")]
        vl.append((t0 + R["lvrt_current_retention"]["assessment_delay_ms"] / 1000.0, "assessment starts"))
    elif kind == "pmax":
        a, b = det.t_settle, end
        top_key, top_lab = "V", "V at POI (pu)"
        bot, bot_lab = [("P", "P (pu)")], "P (pu)"
        hl.append(("bottom", 1.0, "connectivity quantum"))
    elif kind in ("rated", "frange", "droop"):
        a, b = (tm or t0) - 2.0, end
        top_key, top_lab = fkey, "f (Hz)"
        bot, bot_lab = [("P", "P (pu)")], "P (pu)"
        if kind == "rated":
            hl.append(("bottom", R["rated_output"]["min_pu"], f"{R['rated_output']['min_pu']:g} pu"))
        elif kind == "frange":
            tol = R["frange_p_constant"]["tol_pu"]
            hl += [("bottom", p0 + tol, f"P0 +{tol:g}"), ("bottom", p0 - tol, f"P0 -{tol:g}")]
        else:
            fr = R["fr_droop"]
            df = det.features.get("f_final", 50.0) - 50.0
            dfe = max(0.0, abs(df) - fr["deadband_hz"])
            for d in (fr["min_pct"], fr["max_pct"]):
                exp = p0 - np.sign(df) * (dfe / 50.0) / (d / 100.0)
                if 0 <= exp <= 1.05:
                    hl.append(("bottom", float(exp), f"expected at {d:g}% droop"))
    elif kind == "ifr":
        a, b = (tm or t0) - 0.5, min(end, (tm or t0) + 3.0)
        top_key, top_lab = fkey, "f (Hz)"
        bot, bot_lab = [("__ifr", "ΔP (% Pmax)")], "ΔP (% Pmax)"
        hl.append(("bottom", R["ifr"]["min_pct"], f"{R['ifr']['min_pct']:g}%"))
        vl.append(((tm or t0) + R["ifr"]["within_s"], f"+{R['ifr']['within_s']:g} s"))
    elif kind == "ramp":
        a, b = det.t_settle, end
        top_key, top_lab = ("Pref" if sig.has("Pref") else "P"), "P (pu)"
        bot, bot_lab = [("__ramp", "ramp (%/min)")], "ramp rate (%/min)"
        lim = R["ramp_rate"]["max_pct_per_min"]
        hl += [("bottom", lim, f"+{lim:g} %/min"), ("bottom", -lim, f"-{lim:g} %/min")]
    elif kind == "qcap":
        a, b = det.t_settle, end
        top_key, top_lab = "V", "V at POI (pu)"
        bot, bot_lab = [("Q", "Q (pu)")], "Q (pu)"
        req = case.metrics.get("Q_required")
        if req is not None:
            hl += [("bottom", req.value, "Q required (cap.)"), ("bottom", -req.value, "Q required (ind.)")]
    elif kind == "cmp" and pair is not None:
        return _build_cmp(pair, criteria)
    else:
        return None

    if not sig.has(top_key):
        return None
    t, top = _seg(sig, top_key, a, b)
    cols, names, bot_series = [top], [top_key], []
    for key, name in bot:
        if key == "__ifr":
            _, p = _seg(sig, "P", a, b)
            sign = -1.0 if det.features.get("f_final", 50) > 50 else 1.0
            y = sign * (p - p0) * 100
        elif key == "__ramp":
            _, p = _seg(sig, "P", a, b)
            step = max(1, int(round(1.0 / sig.dt)))
            rate = np.gradient(p[::step], t[::step]) * 60 * 100
            kk = max(1, int(round(5.0 / (sig.dt * step))))
            rate = np.convolve(rate, np.ones(kk) / kk, mode="same")
            y = np.interp(t, t[::step], rate)
        elif key == "__I_total":
            from .metrics import current_mag
            I = current_mag(sig)
            if I is None:
                continue
            i, j = np.searchsorted(sig.t, a), np.searchsorted(sig.t, b)
            y = I[i:j]
        elif sig.has(key):
            _, y = _seg(sig, key, a, b)
        else:
            continue
        cols.append(y)
        names.append(name.split(" (")[0].replace(" ", "_"))
        bot_series.append(name)
    t, cols = _thin(t, cols)
    vl = [(v, l) for v, l in vl] + [(t0, "disturbance")] if kind not in ("ramp", "qcap", "pmax") else vl
    return dict(title=TITLE.get(kind, kind), x_label="time (s)", columns=["time_s"] + names,
                data=np.column_stack([t] + cols), top_label=top_lab, bottom_label=bot_lab,
                top=[names[0]], bottom=names[1:], bottom_names=bot_series, hlines=hl, vlines=vl, overlay=False)


# Retained 2026-12-03 for rollback: the previous event-relative comparison data.
def _build_cmp_event_relative(pair, criteria) -> Optional[dict]:
    from .compare import _ref_time
    rms, emt = pair
    trr, tee = _ref_time(rms), _ref_time(emt)
    if trr is None or tee is None:
        return None
    vrt = emt.det.category in ("LVRT", "HVRT")
    span = min(rms.sig.t[-1] - trr, emt.sig.t[-1] - tee, 4.0 if vrt else 1e9)
    top = "V" if emt.det.category in ("LVRT", "HVRT", "QCAP", "RAMP") else ("fsrc" if emt.sig.has("fsrc") else "f")
    # Show a useful pre-event baseline on both RMS and EMT traces. The event
    # remains at t=0 for both runs; a delayed response stays visible as a real
    # timing difference instead of being shifted away by the overlay.
    grid = np.arange(-2.0, span, max(rms.sig.dt, 1e-3))

    def res(case, key, tref):
        k = key if case.sig.has(key) else {"fsrc": "f", "f": "fsrc"}.get(key, key)
        if not case.sig.has(k):
            return np.full(grid.size, np.nan)
        return np.interp(grid + tref, case.sig.t, case.sig.get(k))

    cols = [res(rms, top, trr), res(emt, top, tee), res(rms, "P", trr), res(emt, "P", tee)]
    t, cols = _thin(grid, cols)
    lab = "V at POI (pu)" if top == "V" else "f (Hz)"
    return dict(title=TITLE["cmp"], x_label="time from event (s)",
                columns=["time_s", f"{top}_RMS", f"{top}_EMT", "P_RMS", "P_EMT"],
                data=np.column_stack([t] + cols), top_label=lab, bottom_label="P (pu)",
                top=[f"{top}_RMS", f"{top}_EMT"], bottom=["P_RMS", "P_EMT"], bottom_names=["P RMS", "P EMT"],
                hlines=[], vlines=[(0.0, "event")], overlay=True)


# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: expose corrected absolute timestamps in interactive RMS–EMT comparison data.
def _build_cmp(pair, criteria) -> Optional[dict]:
    from .compare import _ref_time
    rms, emt = pair
    tr, te = _ref_time(rms), _ref_time(emt)
    if tr is None or te is None:
        return None
    vrt = emt.det.category in ("LVRT", "HVRT")
    top = "V" if vrt or emt.det.category in ("QCAP", "RAMP") else (
        "fsrc" if emt.sig.has("fsrc") else "f")
    start = max(float(rms.sig.t[0]), float(emt.sig.t[0]), min(tr, te) - 2.0)
    end = min(float(rms.sig.t[-1]), float(emt.sig.t[-1]))
    if end <= start:
        return None
    grid = np.arange(start, end, max(rms.sig.dt, 1e-3))

    def res(case, key):
        k = key if case.sig.has(key) else {"fsrc": "f", "f": "fsrc"}.get(key, key)
        if not case.sig.has(k):
            return np.full(grid.size, np.nan)
        return np.interp(grid, case.sig.t, case.sig.get(k))

    cols = [res(rms, top), res(emt, top), res(rms, "P"), res(emt, "P")]
    t, cols = _thin(grid, cols)
    events = [(tr, "RMS event"), (te, "EMT event")]
    lab = "V at POI (pu)" if top == "V" else "f (Hz)"
    return dict(title=TITLE["cmp"], x_label="simulation time (s), corrected by project offsets",
                columns=["time_s", f"{top}_RMS", f"{top}_EMT", "P_RMS", "P_EMT"],
                data=np.column_stack([t] + cols), top_label=lab, bottom_label="P (pu)",
                top=[f"{top}_RMS", f"{top}_EMT"], bottom=["P_RMS", "P_EMT"],
                bottom_names=["P RMS", "P EMT"], hlines=[], vlines=events, overlay=True)
# END CODEX EXTENSION — 2026-12-03


def write_csv(d: dict, path: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(",".join(d["columns"]) + "\n")
        for row in d["data"]:
            fh.write(",".join("" if not np.isfinite(v) else f"{v:.6g}" for v in row) + "\n")
    return path


def csv_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()
