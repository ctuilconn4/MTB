"""
Automatic event detection - no event times are needed from the user.

1. find end of initialisation (all of P, Q, V steady for 0.5 s)
2. baseline + noise from the first steady 0.5 s
3. look for a change in the *driving* quantity:
     voltage (source V if exported, else POI V)  -> LVRT / HVRT
     frequency (source f if exported, else f)    -> FR / IFR / FRANGE / RATED
     neither: Q swept both ways                  -> QCAP
              P moves                            -> RAMP
4. derive window boundaries and features, then match against the CTUIL catalogue
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from .signals import Signals
from . import catalogue as cat

DEFAULTS = {
    "settle_window_s": 0.5,
    "settle_tol_p": 0.005,
    "settle_tol_q": 0.01,
    "settle_tol_v": 0.003,
    "v_event_thr_pu": 0.05,
    "v_event_noise_mult": 5.0,
    "min_event_s": 0.02,
    "f_step_thr_hz": 0.01,
    "f_steady_range_hz": 0.002,
    "f_steady_window_s": 0.2,
    "v_recovery_pu": 0.9,
    "hv_recovery_pu": 1.1,
    "ramp_slope_pu_per_s": 0.0005,
    "qcap_min_range_pu": 0.15,
    "fr_deadband_hz": 0.035,
    "recovery_window_s": 2.0,
}


@dataclass
class Event:
    kind: str                       # "V" or "F" or "P"
    t0: float
    t1: Optional[float]             # end (None = to end of run)
    level_from: float
    level_to: float


@dataclass
class Detection:
    category: Optional[str]
    t_settle: float
    windows: Dict[str, Tuple[float, float]]
    times: Dict[str, Optional[float]]       # t0, tc, tr, t_db, t_main ...
    baseline: Dict[str, float]
    features: Dict
    events: List[Event] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)
    driver: str = ""
    match: Optional[cat.Match] = None
    hints: Dict = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers
def _first_run(mask: np.ndarray, n: int, start: int = 0) -> Optional[int]:
    """first index >= start where mask is True for n consecutive samples"""
    if n <= 1:
        idx = np.flatnonzero(mask[start:])
        return int(idx[0]) + start if idx.size else None
    m = mask[start:].astype(np.int32)
    if m.size < n:
        return None
    c = np.convolve(m, np.ones(n, dtype=np.int32), mode="valid")
    idx = np.flatnonzero(c == n)
    return int(idx[0]) + start if idx.size else None


def _rolling_range(x: np.ndarray, n: int) -> np.ndarray:
    if x.size < n:
        return np.array([np.ptp(x)]) if x.size else np.array([])
    w = np.lib.stride_tricks.sliding_window_view(x, n)
    return w.max(axis=1) - w.min(axis=1)


def _idx(t: np.ndarray, tv: float) -> int:
    return int(np.clip(np.searchsorted(t, tv), 0, len(t) - 1))


def _med(x: np.ndarray, t: np.ndarray, a: float, b: float) -> float:
    i, j = _idx(t, a), _idx(t, b)
    seg = x[i:max(j, i + 1)]
    return float(np.median(seg)) if seg.size else float("nan")


def file_hints(name: str) -> Dict:
    n = os.path.splitext(name)[0].lower()
    h: Dict = {}
    # only explicit CTUIL test numbering counts (T25, test25, test_25, ctu25); generic run numbers
    # such as case_11 / run_017 are ignored, otherwise they would contradict the detected test
    m = re.search(r"(?:^|[_\-\s])(?:t|test|ctu|ctuil)[_\-]?(\d{1,3})(?=[_\-\s.]|$)", n)
    if m:
        h["test_no"] = int(m.group(1))
    m = re.search(r"(?:^|[_\-])(3ph|3p|abc|bal|ll|bc|lg|slg|1ph|1p)(?=[_\-.]|$)", n)
    if m:
        h["fault"] = {"3ph": "3PH", "3p": "3PH", "abc": "3PH", "bal": "3PH", "ll": "LL", "bc": "LL",
                      "lg": "LG", "slg": "LG", "1ph": "1PH", "1p": "1PH"}[m.group(1)]
    m = re.search(r"svg[_\-]?(on|in|off|out)", n)
    if m:
        h["svg"] = "in" if m.group(1) in ("on", "in") else "out"
    return h


# --------------------------------------------------------------------------- settle
def find_settle(sig: Signals, cfg: dict) -> Tuple[float, List[str]]:
    t = sig.t
    step = max(1, int(round(0.01 / sig.dt)))
    n = max(2, int(round(cfg["settle_window_s"] / (sig.dt * step))))
    ok = None
    for key, tol in (("P", cfg["settle_tol_p"]), ("Q", cfg["settle_tol_q"]), ("V", cfg["settle_tol_v"])):
        if not sig.has(key):
            continue
        xs = sig.get(key)[::step]
        noise = 1.4826 * float(np.median(np.abs(np.diff(sig.get(key))))) / np.sqrt(2) if sig.get(key).size > 2 else 0.0
        r = _rolling_range(xs, n) <= max(tol, 8 * noise)
        ok = r if ok is None else ok[: min(len(ok), len(r))] & r[: min(len(ok), len(r))]
    if ok is None or not ok.any():
        return float(t[0]), ["No steady initial window found (P/Q/V never steady for "
                             f"{cfg['settle_window_s']} s); initialisation may be poor"]
    i = int(np.flatnonzero(ok)[0]) * step
    return float(t[i]), []


# --------------------------------------------------------------------------- voltage
def voltage_events(t, v, i0, cfg) -> Tuple[List[Event], float, float]:
    base_seg = v[i0: i0 + max(2, int(round(0.5 / (t[1] - t[0]))))]
    vb = float(np.median(base_seg))
    noise = float(1.4826 * np.median(np.abs(base_seg - vb)))
    thr = max(cfg["v_event_thr_pu"], cfg["v_event_noise_mult"] * noise)
    dt = t[1] - t[0]
    nmin = max(1, int(round(cfg["min_event_s"] / dt)))
    dev = v - vb
    events: List[Event] = []
    k = i0 + len(base_seg)
    while k < len(t) - 1:
        s = _first_run(np.abs(dev) > thr, nmin, k)
        if s is None:
            break
        sign = np.sign(dev[s])
        # walk back to the departure point
        j = s
        lim = max(k, s - int(round(0.1 / dt)))
        while j > lim and abs(dev[j - 1]) > max(0.01, 3 * noise):
            j -= 1
        t0 = float(t[j])
        level = float(np.median(v[s: min(len(v), s + max(2, nmin * 3))]))
        e = _first_run(np.abs(dev) < thr, nmin, s)
        if e is None:
            events.append(Event("V", t0, None, vb, level))
            break
        # refine clearance at max |dV/dt| of opposite sign around the return crossing
        a, b = max(s, e - int(round(0.1 / dt))), min(len(v) - 1, e + int(round(0.02 / dt)))
        dv = np.diff(v[a: b + 1]) * (-sign)
        tc = float(t[a + int(np.argmax(dv)) + 1]) if dv.size else float(t[e])
        core_a, core_b = _idx(t, t0 + 0.04), _idx(t, tc - 0.04)
        if core_b > core_a:
            level = float(np.median(v[core_a:core_b]))
        events.append(Event("V", t0, tc, vb, level))
        k = e + nmin
    return events, vb, noise


# --------------------------------------------------------------------------- frequency
def frequency_steps(t, f, i0, cfg) -> Tuple[List[Event], float]:
    dt = t[1] - t[0]
    base_seg = f[i0: i0 + max(2, int(round(0.5 / dt)))]
    fb = float(np.median(base_seg))
    noise = float(1.4826 * np.median(np.abs(base_seg - fb)))
    thr = max(cfg["f_step_thr_hz"], 6 * noise)
    nmin = max(1, int(round(cfg["min_event_s"] / dt)))
    nw = max(2, int(round(cfg["f_steady_window_s"] / dt)))
    steady_tol = max(cfg["f_steady_range_hz"], 4 * noise)
    rr = _rolling_range(f, nw)
    steps: List[Event] = []
    level = fb
    k = i0 + len(base_seg)
    while k < len(t) - nw:
        s = _first_run(np.abs(f - level) > thr, nmin, k)
        if s is None:
            break
        j = s
        while j > k and abs(f[j - 1] - level) > max(0.002, 3 * noise):
            j -= 1
        st = np.flatnonzero(rr[s:] <= steady_tol)
        if st.size == 0:
            steps.append(Event("F", float(t[j]), None, level, float(f[-1])))
            break
        e = s + int(st[0])
        new = float(np.median(f[e: e + nw]))
        steps.append(Event("F", float(t[j]), float(t[e]), level, new))
        level = new
        k = e + nw
    return steps, fb


# --------------------------------------------------------------------------- ramp
def ramp_event(t, p, i0, cfg) -> Optional[Event]:
    dt = t[1] - t[0]
    step = max(1, int(round(0.1 / dt)))
    tt, pp = t[::step], p[::step]
    n = max(3, int(round(5.0 / (dt * step))))
    if pp.size < n + 2:
        return None
    w = np.lib.stride_tricks.sliding_window_view(pp, n)
    x = np.arange(n) * (dt * step)
    x = x - x.mean()
    slope = (w - w.mean(axis=1, keepdims=True)) @ x / (x @ x)
    tc = tt[n // 2: n // 2 + len(slope)]
    ia = max(0, (i0 // step))
    moving = np.abs(slope) > cfg["ramp_slope_pu_per_s"]
    moving[:ia] = False
    step_jump = np.abs(np.diff(pp)) > 0.02
    if not moving.any() and not step_jump[ia:].any():
        return None
    idx = np.flatnonzero(moving)
    if idx.size:
        a, b = idx[0], idx[-1]
        t0, t1 = float(tc[a]) - 2.5, float(tc[b]) + 2.5
    else:
        j = ia + int(np.flatnonzero(step_jump[ia:])[0])
        t0, t1 = float(tt[j]), float(tt[j + 1])
    t0 = max(t0, float(t[i0]))
    t1 = min(t1, float(t[-1]))
    return Event("P", t0, t1, _med(p, t, t0 - 1, t0), _med(p, t, t1, t1 + 1))


# --------------------------------------------------------------------------- waveform onset
def refine_onset(raw_abc, t_guess: float, fnom: float, lo: float = 1.0) -> float:
    """Refine an event instant on the instantaneous waveforms: first sample (from one cycle
    before the RMS-based estimate) where any phase departs from its value one cycle earlier."""
    tr, va, vb, vc, _f = raw_abc
    dt = float(tr[1] - tr[0])
    n = int(round(1.0 / (fnom * dt)))
    i0 = int(np.searchsorted(tr, t_guess - lo / fnom))
    i1 = int(np.searchsorted(tr, t_guess + 1.0 / fnom))
    if i0 - n < 0 or i1 <= i0:
        return t_guess
    d = np.zeros(i1 - i0)
    for x in (va, vb, vc):
        d = np.maximum(d, np.abs(x[i0:i1] - x[i0 - n:i1 - n]))
    ref = np.abs(np.concatenate([va[i0 - n:i0], vb[i0 - n:i0], vc[i0 - n:i0]])).max()
    k = np.flatnonzero(d > 0.03 * max(ref, 1e-6))
    return float(tr[i0 + k[0]]) if k.size else t_guess


# --------------------------------------------------------------------------- main
def detect(sig: Signals, cfg_overrides: Optional[dict] = None) -> Detection:
    cfg = dict(DEFAULTS)
    cfg.update(cfg_overrides or {})
    t = sig.t
    flags: List[str] = []
    hints = file_hints(sig.name)
    t_settle, fl = find_settle(sig, cfg)
    flags += fl
    i0 = _idx(t, t_settle)
    end = float(t[-1])

    # ---------------- drivers
    vkey = "Vsrc" if sig.has("Vsrc") else "V"
    fkey = "fsrc" if sig.has("fsrc") else ("f" if sig.has("f") else None)
    drivers = {}
    if sig.has(vkey):
        drivers[vkey] = sig.get(vkey)
    if sig.has("V") and sig.has("V2") and float(np.max(sig.get("V2")[i0:])) > 0.03:
        # unbalanced dips/rises hardly move V1; V1-V2 / V1+2V2 track the faulted phase(s)
        drivers["V1-V2"] = sig.get("V") - sig.get("V2")
        drivers["V1+2V2"] = sig.get("V") + 2 * sig.get("V2")
    vev, best_dev, vdrv = [], 0.0, None
    for dname, arr in drivers.items():
        ev_, _vb, _ = voltage_events(t, arr, i0, cfg)
        dev_ = max((abs(e.level_to - e.level_from) for e in ev_), default=0.0)
        if dev_ > best_dev + 0.02 or (vdrv is None and ev_):
            vev, best_dev, vdrv = ev_, dev_, dname
    if vdrv:
        vkey = vdrv if vdrv in ("V", "Vsrc") else vkey
    fev, fb = frequency_steps(t, sig.get(fkey), i0, cfg) if fkey else ([], 50.0)
    big_v = [e for e in vev if abs(e.level_to - e.level_from) >= 0.08]

    category = None
    times: Dict[str, Optional[float]] = {}
    windows: Dict[str, Tuple[float, float]] = {}
    feat: Dict = {}
    events: List[Event] = []
    P = sig.get("P") if sig.has("P") else None

    def pre_window(t0):
        return (max(t_settle, t0 - 1.0), t0 - 0.02)

    if big_v:
        e = big_v[0]
        events = big_v
        if len(big_v) > 1:
            flags.append(f"{len(big_v)} voltage disturbances detected; the first one is analysed")
        category = "LVRT" if e.level_to < e.level_from else "HVRT"
        t0, tc = e.t0, e.t1
        if sig.raw_abc is not None:
            t0 = refine_onset(sig.raw_abc, t0, float(sig.raw_abc[4]))
            if tc is not None:
                tc = refine_onset(sig.raw_abc, tc, float(sig.raw_abc[4]), lo=0.5)
        times["t0"], times["tc"] = t0, tc
        windows["pre"] = pre_window(t0)
        if tc is None:
            windows["during"] = (t0, end)
            times["tr"] = None
        else:
            windows["during"] = (t0, tc)
            vd = drivers[vdrv]
            ic = _idx(t, tc)
            if category == "LVRT":
                thr = min(cfg["v_recovery_pu"], e.level_from - 0.05)
                k = np.flatnonzero(vd[ic:] >= thr)
            else:
                thr = max(cfg["hv_recovery_pu"], e.level_from + 0.05)
                k = np.flatnonzero(vd[ic:] <= thr)
            times["tr"] = float(t[ic + k[0]]) if k.size else None
            rw = cfg["recovery_window_s"]
            windows["recovery"] = (tc, min(end, tc + rw))
            if end - tc > rw + 0.5:
                windows["settling"] = (tc + rw, end)
            elif end - tc > 1.0:
                windows["settling"] = (tc + 0.5 * (end - tc), end)
        # ---- features
        feat["p0"] = _med(P, t, *windows["pre"]) if P is not None else float("nan")
        feat["continuous"] = tc is None
        feat["duration"] = (tc - t0) if tc is not None else end - t0
        fault = None
        a, b = t0 + 0.04, (tc if tc is not None else end) - 0.04
        if sig.phase:
            ph = {k: sig.phase[k] for k in ("Va", "Vb", "Vc")}
            pre = {k: _med(v, t, *windows["pre"]) for k, v in ph.items()}
            dur = {k: _med(v, t, a, b) for k, v in ph.items()}
            ch = {k: abs(dur[k] - pre[k]) for k in ph}
            mx = max(ch.values())
            n_aff = sum(c > 0.5 * mx for c in ch.values())
            v1 = _med(sig.get("V"), t, a, b)
            v2 = _med(sig.get("V2"), t, a, b) if sig.has("V2") else 0.0
            if v2 / max(v1, 1e-3) < 0.05 or n_aff == 3:
                fault = "3PH"
                feat["v_event"] = _med(sig.get("V"), t, a, b)
            elif category == "HVRT":
                fault = "1PH"
                feat["v_event"] = max(dur.values())
            elif n_aff == 1:
                fault = "LG"
                feat["v_event"] = min(dur.values())
            else:
                fault = "LL"
                feat["v_event"] = min(_med(sig.phase[k], t, a, b) for k in ("Vab", "Vbc", "Vca"))
        elif sig.has("V2"):
            v1 = _med(sig.get("V"), t, a, b)
            v2 = _med(sig.get("V2"), t, a, b)
            if v2 / max(v1, 1e-3) < 0.05:
                fault = "3PH"
                feat["v_event"] = _med(sig.get("V"), t, a, b)
            else:
                fault = "1PH" if category == "HVRT" else "UNBAL"
                feat["v_event"] = v1 - v2 if category == "LVRT" else v1 + 2 * v2
        else:
            feat["v_event"] = _med(sig.get("V"), t, a, b)
            if sig.platform == "RMS":
                fault = "3PH"
            elif hints.get("fault") not in (None, "3PH"):
                # unbalanced case without V2 / phase data: faulted-phase voltage unknown
                feat["v_event_reliable"] = False
                flags.append("Unbalanced case without negative-sequence or phase channels: "
                             "retained faulted-phase voltage cannot be measured")
        feat["fault"] = fault

    elif fev:
        events = fev
        devs = [abs(e.level_to - 50.0) for e in fev]
        main = fev[int(np.argmax(devs))]
        fmax = max(devs)
        first = fev[0]
        t_main = main.t0
        v_pre = _med(sig.get("V"), t, max(t_settle, first.t0 - 1.0), first.t0)
        p0 = _med(P, t, max(t_settle, first.t0 - 1.0), first.t0) if P is not None else float("nan")
        dP = (_med(P, t, end - 1.0, end) - p0) if P is not None else 0.0
        if fmax >= 1.5:
            category = "FRANGE"
        elif fmax > 0.3:
            if abs(v_pre - 1.0) >= 0.03:
                category = "RATED"
            elif 0.82 <= p0 <= 0.97 or abs(dP) > 0.03:
                category = "IFR"
            else:
                category = "RATED"
        else:
            category = "FR"
        times["t0"] = first.t0
        times["t_main"] = t_main
        times["t_main_end"] = main.t1
        windows["pre"] = (max(t_settle, first.t0 - 1.0), first.t0 - 0.02)
        db = [e for e in fev if e is not main and abs(e.level_to - 50.0) <= cfg["fr_deadband_hz"]
              and e.t0 < t_main]
        if category == "FR" and db:
            times["t_db"] = db[-1].t0
            windows["deadband"] = (db[-1].t0, t_main)
        windows["response"] = (t_main, end)
        if category == "IFR":
            windows["first_1s"] = (t_main, min(end, t_main + 1.0))
        windows["settled"] = (max(t_main, end - 2.0), end)
        feat.update({"f_final": main.level_to, "p0": p0, "v_pre": v_pre,
                     "direction": "up" if main.level_to > main.level_from else "down"})
        if category == "RATED" and sig.has("Q"):
            q0 = _med(sig.get("Q"), t, *windows["pre"])
            feat["pf"] = "lag" if q0 > 0 else "lead"
    else:
        Q = sig.get("Q") if sig.has("Q") else None
        if Q is not None and Q[i0:].max() > cfg["qcap_min_range_pu"] and Q[i0:].min() < -cfg["qcap_min_range_pu"]:
            category = "QCAP"
            windows["capability"] = (t_settle, end)
            feat["v_pre"] = _med(sig.get("V"), t, t_settle, t_settle + 0.5)
        elif P is not None:
            ev = ramp_event(t, P, i0, cfg)
            if ev is not None:
                category = "RAMP"
                events = [ev]
                times["t0"], times["t1"] = ev.t0, ev.t1
                windows["pre"] = (max(t_settle, ev.t0 - 1.0), ev.t0 - 0.02)
                windows["ramp"] = (ev.t0, ev.t1)
                windows["settled"] = (ev.t1, end)
                feat["direction"] = "up" if ev.level_to > ev.level_from else "down"
                feat["p0"] = ev.level_from
        if category is None:
            flags.append("No disturbance detected in voltage, frequency, P or Q (flat run?)")

    # ---------------- baseline from pre-window (or settle window)
    pw = windows.get("pre", (t_settle, min(end, t_settle + 0.5)))
    baseline = {}
    for k in ("P", "Q", "V", "Vsrc", "f", "Iq", "Id", "V2", "I2"):
        if sig.has(k):
            baseline[k] = _med(sig.get(k), t, *pw)

    det = Detection(category, t_settle, windows, times, baseline, feat, events, flags,
                    driver=(vdrv or vkey) if category in ("LVRT", "HVRT") else (fkey or "P"), hints=hints)
    if category:
        det.match = cat.match(sig.platform, category, feat, hints)
    return det
