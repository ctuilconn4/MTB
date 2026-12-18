"""
Metric calculations per study category. Every metric is a MetricValue with a
name from METRIC_DEFS, the window it was computed on, its value and unit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from .detection import Detection, _idx, _med
from .signals import Signals


@dataclass
class MetricValue:
    name: str
    window: str
    value: float
    unit: str
    note: str = ""


# name: (unit, window, definition)
METRIC_DEFS: Dict[str, Tuple[str, str, str]] = {
    # ---- common
    "P0": ("pu", "pre", "Median P over the last 1 s before the event"),
    "Q0": ("pu", "pre", "Median Q over the last 1 s before the event"),
    "V0": ("pu", "pre", "Median POI positive-sequence voltage before the event"),
    "init_drift_P": ("pu", "pre", "max-min of 50 ms-averaged P in the pre-event window"),
    "init_drift_Q": ("pu", "pre", "max-min of 50 ms-averaged Q in the pre-event window"),
    "init_drift_V": ("pu", "pre", "max-min of 50 ms-averaged V in the pre-event window"),
    "P_max_steady": ("pu", "pre+settled", "Max of 50 ms-averaged P in steady windows (connectivity-quantum check)"),
    "trip_detected": ("0/1", "whole run", "1 if current and P collapse to ~0 and stay there (or trip flag set)"),
    "t_trip": ("s", "whole run", "Time at which the trip/cessation started"),
    # ---- LVRT / HVRT
    "V_event": ("pu", "during", "Applied voltage: median of driving voltage in the core of the event (faulted phase/line for unbalanced)"),
    "event_duration": ("s", "during", "t_clear - t_start of the detected disturbance"),
    "V_min": ("pu", "during", "Minimum POI positive-sequence voltage"),
    "V_max": ("pu", "during", "Maximum POI positive-sequence voltage"),
    "delta_Iq": ("pu", "during", "Median Iq in the event core minus pre-event Iq (+ = injection)"),
    "delta_Iq_required": ("pu", "during", "Required reactive current change: K x (0.9 - V) for LVRT, -K x (V - 1.1) for HVRT, limited to rated current"),
    "delta_Iq_pct": ("%", "during", "Achieved delta Iq as % of the required delta Iq (negative = wrong direction)"),
    "K_factor": ("-", "during", "delta Iq / (0.9 - V) for LVRT or (V - 1.1) for HVRT; not meaningful when current-limited"),
    "Iq_response_ms": ("ms", "during", "t_start -> Iq first reaches 90% of delta_Iq"),
    "Iq_settling_ms": ("ms", "during", "t_start -> Iq stays within +/-10% of its fault value"),
    "Id_during_pct": ("%", "during", "Median Id in event core as % of pre-event Id"),
    "I_total_max": ("pu", "during", "Maximum RMS-equivalent total current during the event"),
    "I_total_min_pct": ("%", "during", "Minimum 20 ms-averaged RMS-equivalent total current after the configured LVRT response delay, as % of pre-fault current"),
    "blocking_ms": ("ms", "during", "Longest interval with |I| < 0.02 pu during the event"),
    "I2_during": ("pu", "during", "Median negative-sequence current (unbalanced cases)"),
    "V2_during": ("pu", "during", "Median negative-sequence voltage (unbalanced cases)"),
    "P_during_pct": ("%", "during", "Median P during the event as % of P0"),
    "t_V_recovery": ("s", "recovery", "Voltage recovery instant (V back above 0.9 pu, or below 1.1 pu for HVRT)"),
    "P_recovery_s": ("s", "recovery", "Voltage recovery -> P first reaches 90% of P0 (sustained 20 ms)"),
    "P_recovery_rate": ("pu/s", "recovery", "Mean dP/dt between 10% and 90% of the recovery"),
    "Iq_release_s": ("s", "recovery", "Clearance -> Iq back within +/-0.05 pu of pre-event Iq"),
    "V_post_max": ("pu", "recovery", "Maximum POI voltage after clearance"),
    "P_final_dev": ("pu", "settling", "Median P over the last 1 s minus P0"),
    "Q_final_dev": ("pu", "settling", "Median Q over the last 1 s minus Q0"),
    "damping_ratio_P": ("-", "settling", "Log-decrement damping ratio of post-event P oscillation (blank = no oscillation)"),
    "osc_freq_P": ("Hz", "settling", "Dominant post-event oscillation frequency in P"),
    "damping_ratio_Q": ("-", "settling", "Log-decrement damping ratio of post-event Q oscillation"),
    "osc_freq_Q": ("Hz", "settling", "Dominant post-event oscillation frequency in Q"),
    "osc_amp_end_P": ("pu", "settling", "Peak-to-peak of 20 ms-averaged P in the last 1 s (sustained oscillation indicator)"),
    "PQ_drift_last5s": ("pu", "during", "max-min of P and Q in the last 5 s (continuous HVRT)"),
    # ---- frequency tests
    "f_applied": ("Hz", "response", "Frequency reached in the main step"),
    "dP_deadband": ("pu", "deadband", "P change while frequency is within the dead band"),
    "dP_final": ("pu", "settled", "Median P (last 2 s) minus P0"),
    "droop_pct": ("%", "settled", "(df_eff/fn) / (dP/Pmax) x 100, df_eff excludes the dead band"),
    "fr_delay_s": ("s", "response", "Frequency step -> 10% of dP_final"),
    "fr_rise_s": ("s", "response", "10% -> 90% of dP_final"),
    "fr_settling_s": ("s", "response", "Frequency step -> P within +/-2% band of final value (band >= 0.002 pu)"),
    "fr_overshoot_pct": ("%", "response", "Overshoot beyond dP_final"),
    "headroom_pu": ("pu", "pre", "Available upward headroom (Pmax - P0) for under-frequency tests"),
    "dP_1s_pct": ("% Pmax", "first_1s", "P change 1 s after the frequency step, in the required direction"),
    "t_10pct_s": ("s", "first_1s", "Step -> |dP| first reaches 10% of Pmax"),
    "P_dev_max": ("pu", "response", "Max |P - P0| after the frequency change (frequency flag off)"),
    "time_at_f": ("s", "response", "Simulated time at the new frequency"),
    "P_rated": ("pu", "settled", "Median P at the new frequency/voltage"),
    "pf_achieved": ("-", "settled", "P / sqrt(P^2+Q^2) at the new frequency"),
    # ---- ramp
    "ramp_rate_pct_min": ("%/min", "ramp", "Slope of linear fit between 10% and 90% of dP, % of Pmax per minute"),
    "ramp_rate_max_pct_min": ("%/min", "ramp", "Max slope over any 5 s window, % of Pmax per minute"),
    "ramp_linearity_r2": ("-", "ramp", "R^2 of the linear fit"),
    "ramp_dP": ("pu", "ramp", "Total P change"),
    "ramp_setpoint_err": ("pu", "settled", "Final P minus final set-point (needs Pref channel)"),
    "ramp_overshoot_pct": ("%", "settled", "Overshoot beyond the final value, % of dP"),
    # ---- Q capability
    "Q_max": ("pu", "capability", "Max Q at POI (capacitive)"),
    "Q_min": ("pu", "capability", "Min Q at POI (inductive)"),
    "Q_required": ("pu", "capability", "Required |Q| = P x tan(acos(0.95)) at max P"),
    "V_at_Qmax": ("pu", "capability", "POI voltage when Q_max reached"),
    "V_at_Qmin": ("pu", "capability", "POI voltage when Q_min reached"),
    "P_during_qcap": ("pu", "capability", "Max P during the capability test"),
}


def mv(name, window, value, note="") -> MetricValue:
    unit = METRIC_DEFS.get(name, ("", "", ""))[0]
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = float("nan")
    return MetricValue(name, window, v, unit, note)


# --------------------------------------------------------------------------- primitives
def seg(sig: Signals, key: str, a: float, b: float):
    t = sig.t
    i, j = _idx(t, a), _idx(t, b)
    return t[i:j + 1], sig.get(key)[i:j + 1]


def first_cross(t, x, level, rising=True, sustain_n=1) -> Optional[float]:
    m = x >= level if rising else x <= level
    if sustain_n > 1:
        c = np.convolve(m.astype(int), np.ones(sustain_n, dtype=int), mode="valid")
        idx = np.flatnonzero(c == sustain_n)
    else:
        idx = np.flatnonzero(m)
    return float(t[idx[0]]) if idx.size else None


def smooth(x: np.ndarray, dt: float, win_s: float = 0.05) -> np.ndarray:
    w = max(1, int(round(win_s / dt)))
    return np.convolve(x, np.ones(w) / w, mode="valid") if x.size > 2 * w else x


def current_mag(sig: Signals) -> Optional[np.ndarray]:
    if sig.has("I_total_abc"):
        return sig.get("I_total_abc")
    if sig.has("Id") and sig.has("Iq"):
        i_sq = sig.get("Id") ** 2 + sig.get("Iq") ** 2
        if sig.has("I2"):
            i_sq = i_sq + sig.get("I2") ** 2
        return np.sqrt(i_sq)
    return None


def current_basis_note(sig: Signals) -> str:
    if sig.has("I_total_abc"):
        return "Computed from all three measured EMT phase-current waveforms (RMS-equivalent; includes unbalance)."
    if sig.has("I2"):
        return "Estimated from positive- and negative-sequence currents; zero-sequence current is not included."
    return "Estimated from Id/Iq (positive sequence); negative/zero-sequence current is not included."


def detect_trip(sig: Signals, t_from: float) -> Tuple[bool, Optional[float]]:
    t = sig.t
    i = _idx(t, t_from)
    if sig.has("trip"):
        idx = np.flatnonzero(sig.get("trip")[i:] > 0.5)
        if idx.size:
            return True, float(t[i + idx[0]])
    I = current_mag(sig)
    P = sig.get("P") if sig.has("P") else None
    if I is None and P is None:
        return False, None
    dead = (I[i:] < 0.02) if I is not None else (np.abs(P[i:]) < 0.02)
    if P is not None:
        dead = dead & (np.abs(P[i:]) < 0.02)
    # dead until the end of the run (at least 0.3 s)
    n_end = 0
    for k in range(len(dead) - 1, -1, -1):
        if not dead[k]:
            break
        n_end += 1
    if n_end * sig.dt >= 0.3:
        return True, float(t[len(t) - n_end])
    return False, None


def longest_run(mask: np.ndarray) -> int:
    best = cur = 0
    for v in mask:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def damping(t: np.ndarray, x: np.ndarray, min_amp: float = 0.004, fmax: float = 20.0):
    """Log-decrement damping estimate on a low-pass filtered, de-trended signal.
    Returns (zeta, freq, n_extrema); zeta None if no oscillation is present."""
    if x.size < 10:
        return None, None, 0
    dt = float(t[1] - t[0])
    w = max(1, int(round(0.02 / dt)))              # 20 ms moving average removes ripple/noise
    if w > 1 and x.size > 3 * w:
        k = np.ones(w) / w
        x = np.convolve(x, k, mode="same")
        x, t = x[w:-w], t[w:-w]
    final = np.median(x[-max(3, x.size // 10):])
    y = x - final
    dy = np.diff(y)
    ext = np.flatnonzero(np.sign(dy[:-1]) != np.sign(dy[1:])) + 1
    ext = [i for i in ext if abs(y[i]) > min_amp]
    # keep alternating-sign extrema at least half a period of fmax apart
    kept = []
    for i in ext:
        if kept and np.sign(y[i]) == np.sign(y[kept[-1]]):
            if abs(y[i]) > abs(y[kept[-1]]):
                kept[-1] = i
            continue
        if kept and (t[i] - t[kept[-1]]) < 0.5 / fmax:
            continue
        kept.append(i)
    if len(kept) < 4:
        return None, None, len(kept)
    amps = np.abs(y[kept])
    times = t[kept]
    freq = 1.0 / (2 * np.median(np.diff(times)))
    ratios = amps[:-2] / amps[2:]
    ratios = ratios[np.isfinite(ratios) & (ratios > 0)]
    if ratios.size == 0:
        return None, freq, len(kept)
    delta = float(np.median(np.log(ratios)))
    zeta = delta / np.sqrt(4 * np.pi ** 2 + delta ** 2)
    return float(zeta), float(freq), len(kept)


# --------------------------------------------------------------------------- per category
def common_metrics(sig: Signals, det: Detection) -> List[MetricValue]:
    out = []
    pre = det.windows.get("pre")
    if pre:
        for k in ("P", "Q", "V"):
            if sig.has(k):
                _, x = seg(sig, k, *pre)
                out.append(mv(f"{k}0", "pre", np.median(x)))
                w = max(1, int(round(0.05 / sig.dt)))          # 50 ms average: drift, not noise
                xs = np.convolve(x, np.ones(w) / w, mode="valid") if x.size > 2 * w else x
                out.append(mv(f"init_drift_{k}", "pre", np.ptp(xs)))
    if sig.has("P"):
        vals = []
        for w in ("pre", "settled", "settling"):
            if w in det.windows:
                _, x = seg(sig, "P", *det.windows[w])
                vals.append(np.max(smooth(x, sig.dt)))
        if not vals:
            _, x = seg(sig, "P", det.t_settle, sig.t[-1])
            vals.append(np.max(smooth(x, sig.dt)))
        out.append(mv("P_max_steady", "pre+settled", max(vals)))
    t_from = det.times.get("t0") or det.t_settle
    tripped, ttrip = detect_trip(sig, t_from)
    out.append(mv("trip_detected", "whole run", 1 if tripped else 0))
    if tripped:
        out.append(mv("t_trip", "whole run", ttrip))
    return out


def vrt_metrics(sig: Signals, det: Detection, criteria: Optional[dict] = None) -> List[MetricValue]:
    out = []
    t0, tc, tr = det.times.get("t0"), det.times.get("tc"), det.times.get("tr")
    end = float(sig.t[-1])
    t_end_ev = tc if tc is not None else end
    a, b = t0 + 0.04, t_end_ev - 0.04
    bl = det.baseline
    if det.features.get("v_event_reliable", True):
        out.append(mv("V_event", "during", det.features.get("v_event")))
    else:
        out.append(mv("V_event", "during", float("nan"), "faulted-phase voltage not measurable (no V2/phase data)"))
    out.append(mv("event_duration", "during", (tc - t0) if tc is not None else float("nan"),
                  "" if tc is not None else "continuous (no return before end of run)"))
    _, v = seg(sig, "V", t0, t_end_ev)
    out.append(mv("V_min", "during", v.min()))
    out.append(mv("V_max", "during", v.max()))
    if sig.has("Iq"):
        ts, iq = seg(sig, "Iq", t0, t_end_ev)
        iq_core = _med(sig.get("Iq"), sig.t, a + 0.06, b) if b > a + 0.08 else _med(sig.get("Iq"), sig.t, a, b)
        d_iq = iq_core - bl.get("Iq", 0.0)
        out.append(mv("delta_Iq", "during", d_iq))
        v_dur = _med(sig.get("V"), sig.t, a, b)
        dv = (0.9 - v_dur) if det.category == "LVRT" else (v_dur - 1.1)
        rq = (criteria or {}).get("rules", {}).get("delta_iq_required")
        if rq:
            th = rq["v_lvrt_pu"] if det.category == "LVRT" else rq["v_hvrt_pu"]
            dev = max(0.0, (th - v_dur) if det.category == "LVRT" else (v_dur - th))
            req = min(rq["i_max_pu"], rq["K"] * dev)
            out.append(mv("delta_Iq_required", "during", req if det.category == "LVRT" else -req,
                          f"K={rq['K']:g} x deviation beyond {th:g} pu (V={v_dur:.3f} pu), limited to {rq['i_max_pu']:g} pu"))
            if req > 0.01:
                out.append(mv("delta_Iq_pct", "during", 100 * abs(d_iq) / req * (1 if d_iq * (1 if det.category == "LVRT" else -1) > 0 else -1)))
        if dv > 0.02:
            out.append(mv("K_factor", "during", abs(d_iq) / dv,
                          "delta Iq / (V deviation beyond the 0.9 / 1.1 pu FRT threshold)"))
        if abs(d_iq) >= 0.02:
            rel = (iq - bl.get("Iq", 0.0)) / d_iq
            t90 = first_cross(ts, rel, 0.9)
            out.append(mv("Iq_response_ms", "during", (t90 - t0) * 1000 if t90 is not None else float("nan"),
                          "" if t90 is not None else "never reached 90%"))
            inside = (rel >= 0.9) & (rel <= 1.1)
            outside_idx = np.flatnonzero(~inside)
            if outside_idx.size and outside_idx[-1] < len(ts) - 1:
                out.append(mv("Iq_settling_ms", "during", (ts[outside_idx[-1] + 1] - t0) * 1000))
            elif not outside_idx.size:
                out.append(mv("Iq_settling_ms", "during", 0.0))
            else:
                out.append(mv("Iq_settling_ms", "during", float("nan"), "not settled within event"))
    if sig.has("Id") and abs(bl.get("Id", 0)) > 0.02:
        out.append(mv("Id_during_pct", "during", 100 * _med(sig.get("Id"), sig.t, a, b) / bl["Id"]))
    I = current_mag(sig)
    if I is not None:
        i, j = _idx(sig.t, t0), _idx(sig.t, t_end_ev)
        out.append(mv("I_total_max", "during", I[i:j + 1].max()))
        out.append(mv("blocking_ms", "during", longest_run(I[i:j + 1] < 0.02) * sig.dt * 1000))
        if det.category == "LVRT":
            retention = (criteria or {}).get("rules", {}).get("lvrt_current_retention", {})
            delay = max(0.0, float(retention.get("assessment_delay_ms", 30.0))) / 1000.0
            average_s = max(sig.dt, float(retention.get("average_ms", 20.0)) / 1000.0)
            pre = det.windows.get("pre")
            if pre:
                ip, jp = _idx(sig.t, pre[0]), _idx(sig.t, pre[1])
                pre_i = I[ip:max(jp, ip + 1)]
            else:
                pre_end = t0 - max(0.02, average_s)
                pre_i = I[_idx(sig.t, max(sig.t[0], pre_end - 0.5)):_idx(sig.t, pre_end)]
            ia, ib = int(np.searchsorted(sig.t, t0 + delay)), _idx(sig.t, t_end_ev)
            event_i = I[ia:ib + 1]
            note = current_basis_note(sig)
            if pre_i.size and event_i.size and np.nanmedian(pre_i) > 0.02:
                n_avg = max(1, int(round(average_s / sig.dt)))
                if event_i.size >= n_avg:
                    averaged = np.convolve(event_i, np.ones(n_avg) / n_avg, mode="valid")
                    minimum = float(np.nanmin(averaged))
                else:
                    minimum = float(np.nanmean(event_i))
                    note += " Event shorter than the averaging window; used its available samples."
                out.append(mv("I_total_min_pct", "during", 100.0 * minimum / float(np.nanmedian(pre_i)), note))
            else:
                out.append(mv("I_total_min_pct", "during", float("nan"),
                              "Not assessed: no usable pre-fault current baseline or no samples after the assessment delay. " + note))
    if det.features.get("fault") not in (None, "3PH"):
        if sig.has("I2"):
            out.append(mv("I2_during", "during", _med(sig.get("I2"), sig.t, a, b)))
        if sig.has("V2"):
            out.append(mv("V2_during", "during", _med(sig.get("V2"), sig.t, a, b)))
    if sig.has("P") and abs(bl.get("P", 0)) > 0.02:
        out.append(mv("P_during_pct", "during", 100 * _med(sig.get("P"), sig.t, a, b) / bl["P"]))

    if tc is None:   # continuous HVRT
        t5 = max(t0, end - 5.0)
        drift = max(np.ptp(seg(sig, k, t5, end)[1]) for k in ("P", "Q") if sig.has(k))
        out.append(mv("PQ_drift_last5s", "during", drift))
        return out

    if tr is not None:
        out.append(mv("t_V_recovery", "recovery", tr))
    if sig.has("P") and bl.get("P", 0) > 0.02:
        p0 = bl["P"]
        ts, p = seg(sig, "P", tc, end)
        t_ref = tr if tr is not None else tc
        n20 = max(1, int(round(0.02 / sig.dt)))
        dropped = _med(sig.get("P"), sig.t, a, b) < 0.9 * p0
        if not dropped:
            out.append(mv("P_recovery_s", "recovery", 0.0, "P did not drop below 90% during the event"))
        else:
            t90 = first_cross(ts, p, 0.9 * p0, True, n20)
            if t90 is None:
                out.append(mv("P_recovery_s", "recovery", float("inf"), "P never recovered to 90% of P0"))
            else:
                out.append(mv("P_recovery_s", "recovery", max(0.0, t90 - t_ref)))
                pmin = p[: max(1, np.searchsorted(ts, t90))].min()
                t10 = first_cross(ts, p, pmin + 0.1 * (0.9 * p0 - pmin))
                if t10 is not None and t90 > t10:
                    out.append(mv("P_recovery_rate", "recovery", (0.8 * (0.9 * p0 - pmin)) / (t90 - t10)))
    if sig.has("Iq"):
        ts, iq = seg(sig, "Iq", tc, end)
        back = np.abs(iq - bl.get("Iq", 0.0)) <= 0.05
        idx = np.flatnonzero(~back)
        if idx.size == 0:
            out.append(mv("Iq_release_s", "recovery", 0.0))
        elif idx[-1] < len(ts) - 1:
            out.append(mv("Iq_release_s", "recovery", ts[idx[-1] + 1] - tc))
        else:
            out.append(mv("Iq_release_s", "recovery", float("nan"), "Iq not back to pre-event level by end of run"))
    rw = det.windows.get("recovery")
    if rw:
        out.append(mv("V_post_max", "recovery", seg(sig, "V", rw[0] + 0.02, rw[1])[1].max()))
    out += settling_metrics(sig, det, tc + 0.3)
    return out


def settling_metrics(sig: Signals, det: Detection, t_from: float) -> List[MetricValue]:
    out = []
    end = float(sig.t[-1])
    bl = det.baseline
    for k in ("P", "Q"):
        if not sig.has(k):
            continue
        out.append(mv(f"{k}_final_dev", "settling", _med(sig.get(k), sig.t, end - 1.0, end) - bl.get(k, 0.0)))
        ts, x = seg(sig, k, t_from, end)
        z, fq, n = damping(ts, x)
        if fq is not None and n >= 4:
            out.append(mv(f"damping_ratio_{k}", "settling", z if z is not None else float("nan")))
            out.append(mv(f"osc_freq_{k}", "settling", fq))
    if sig.has("P"):
        out.append(mv("osc_amp_end_P", "settling", np.ptp(smooth(seg(sig, "P", end - 1.0, end)[1], sig.dt, 0.02))))
    return out


def _response_times(ts, x, x0, dx_final, t_step):
    out = {}
    if abs(dx_final) < 0.005:
        return out
    rel = (x - x0) / dx_final
    t10 = first_cross(ts, rel, 0.1)
    t90 = first_cross(ts, rel, 0.9)
    if t10 is not None:
        out["delay"] = t10 - t_step
    if t10 is not None and t90 is not None:
        out["rise"] = t90 - t10
    band = max(0.02, 0.002 / abs(dx_final))
    outside = np.flatnonzero(np.abs(rel - 1.0) > band)
    if outside.size == 0:
        out["settling"] = 0.0
    elif outside[-1] < len(ts) - 1:
        out["settling"] = ts[outside[-1] + 1] - t_step
    out["overshoot"] = max(0.0, (np.max(rel) - 1.0) * 100)
    return out


def freq_metrics(sig: Signals, det: Detection, criteria: dict) -> List[MetricValue]:
    out = []
    cat_ = det.category
    t_main = det.times["t_main"]
    end = float(sig.t[-1])
    p0 = det.baseline.get("P", float("nan"))
    f_to = det.features.get("f_final")
    out.append(mv("f_applied", "response", f_to))
    if not sig.has("P"):
        return out
    p_set = _med(sig.get("P"), sig.t, end - 2.0, end)
    dP = p_set - p0
    if cat_ == "FR":
        fr = criteria["rules"]["fr_droop"]
        db = fr["deadband_hz"]
        if "deadband" in det.windows:
            w = det.windows["deadband"]
            out.append(mv("dP_deadband", "deadband", _med(sig.get("P"), sig.t, w[1] - 0.5, w[1]) - p0))
        out.append(mv("dP_final", "settled", dP))
        df = f_to - 50.0
        if df < 0:
            out.append(mv("headroom_pu", "pre", 1.0 - p0))
        df_eff = (abs(df) - db) if fr.get("droop_excludes_deadband", True) else abs(df)
        expected_sign = -np.sign(df)
        if abs(dP) > 0.003 and np.sign(dP) == expected_sign:
            out.append(mv("droop_pct", "settled", (df_eff / 50.0) / abs(dP) * 100))
        elif df < 0 and (1.0 - p0) < 0.01:
            out.append(mv("droop_pct", "settled", float("nan"), "no upward headroom (P0 at max): no response expected"))
        else:
            out.append(mv("droop_pct", "settled", float("nan"), "no response in the required direction"))
        ts, p = seg(sig, "P", t_main, end)
        rt = _response_times(ts, p, p0, dP, t_main)
        if "delay" in rt:
            out.append(mv("fr_delay_s", "response", rt["delay"]))
        if "rise" in rt:
            out.append(mv("fr_rise_s", "response", rt["rise"]))
        if "settling" in rt:
            out.append(mv("fr_settling_s", "response", rt["settling"]))
        if "overshoot" in rt:
            out.append(mv("fr_overshoot_pct", "response", rt["overshoot"]))
    elif cat_ == "IFR":
        sign = -1.0 if f_to > 50 else 1.0
        p1 = float(np.interp(t_main + 1.0, sig.t, sig.get("P")))
        out.append(mv("dP_1s_pct", "first_1s", sign * (p1 - p0) * 100))
        if f_to < 50:
            out.append(mv("headroom_pu", "pre", 1.0 - p0))
        ts, p = seg(sig, "P", t_main, end)
        t10 = first_cross(ts, sign * (p - p0), 0.10)
        out.append(mv("t_10pct_s", "first_1s", (t10 - t_main) if t10 is not None else float("nan"),
                      "" if t10 is not None else "10% never reached"))
        out.append(mv("dP_final", "settled", dP))
    elif cat_ == "FRANGE":
        ts, p = seg(sig, "P", t_main, end)
        out.append(mv("P_dev_max", "response", np.max(np.abs(p - p0))))
        tend = det.times.get("t_main_end") or t_main
        out.append(mv("time_at_f", "response", end - tend))
    elif cat_ == "RATED":
        out.append(mv("P_rated", "settled", p_set))
        if sig.has("Q"):
            q = _med(sig.get("Q"), sig.t, end - 2.0, end)
            out.append(mv("pf_achieved", "settled", p_set / max(1e-6, np.hypot(p_set, q))))
        ts, p = seg(sig, "P", t_main, end)
        out.append(mv("P_dev_max", "response", np.max(np.abs(p - p0))))
    return out


def ramp_metrics(sig: Signals, det: Detection) -> List[MetricValue]:
    out = []
    a, b = det.windows["ramp"]
    end = float(sig.t[-1])
    ts, p = seg(sig, "P", a, b)
    p0 = det.baseline.get("P", p[0])
    p_end = _med(sig.get("P"), sig.t, max(b, end - 2.0), end)
    dP = p_end - p0
    out.append(mv("ramp_dP", "ramp", dP))
    if abs(dP) > 0.01:
        rel = (p - p0) / dP
        i10 = np.flatnonzero(rel >= 0.1)
        i90 = np.flatnonzero(rel >= 0.9)
        if i10.size and i90.size and i90[0] > i10[0] + 2:
            x, y = ts[i10[0]:i90[0] + 1], p[i10[0]:i90[0] + 1]
            A = np.vstack([x, np.ones_like(x)]).T
            (m, c), *_ = np.linalg.lstsq(A, y, rcond=None)
            yhat = m * x + c
            r2 = 1 - np.sum((y - yhat) ** 2) / max(1e-12, np.sum((y - y.mean()) ** 2))
            out.append(mv("ramp_rate_pct_min", "ramp", abs(m) * 60 * 100))
            out.append(mv("ramp_linearity_r2", "ramp", r2))
        step = max(1, int(round(0.1 / sig.dt)))
        n = max(3, int(round(5.0 / (sig.dt * step))))
        pp, tt = p[::step], ts[::step]
        if pp.size > n:
            w = np.lib.stride_tricks.sliding_window_view(pp, n)
            xx = np.arange(n) * sig.dt * step
            xx = xx - xx.mean()
            sl = (w - w.mean(axis=1, keepdims=True)) @ xx / (xx @ xx)
            out.append(mv("ramp_rate_max_pct_min", "ramp", np.max(np.abs(sl)) * 60 * 100))
        _, pa = seg(sig, "P", a, end)
        over = (np.max(pa) - p_end) if dP > 0 else (p_end - np.min(pa))
        out.append(mv("ramp_overshoot_pct", "settled", max(0.0, over) / abs(dP) * 100))
    if sig.has("Pref"):
        out.append(mv("ramp_setpoint_err", "settled", p_end - _med(sig.get("Pref"), sig.t, end - 2.0, end)))
    return out


def qcap_metrics(sig: Signals, det: Detection, criteria: dict) -> List[MetricValue]:
    out = []
    a, b = det.windows["capability"]
    ts, q = seg(sig, "Q", a, b)
    _, v = seg(sig, "V", a, b)
    _, p = seg(sig, "P", a, b) if sig.has("P") else (ts, np.ones_like(q))
    pf = criteria["rules"]["qcap"]["pf"]
    pmax = float(np.max(p))
    out.append(mv("Q_max", "capability", q.max()))
    out.append(mv("Q_min", "capability", q.min()))
    out.append(mv("V_at_Qmax", "capability", v[int(np.argmax(q))]))
    out.append(mv("V_at_Qmin", "capability", v[int(np.argmin(q))]))
    out.append(mv("P_during_qcap", "capability", pmax))
    out.append(mv("Q_required", "capability", max(pmax, 1.0) * np.tan(np.arccos(pf))))
    return out


def compute(sig: Signals, det: Detection, criteria: dict) -> List[MetricValue]:
    out = common_metrics(sig, det)
    c = det.category
    try:
        if c in ("LVRT", "HVRT"):
            out += vrt_metrics(sig, det, criteria)
        elif c in ("FR", "IFR", "FRANGE", "RATED"):
            out += freq_metrics(sig, det, criteria)
        elif c == "RAMP":
            out += ramp_metrics(sig, det)
        elif c == "QCAP":
            out += qcap_metrics(sig, det, criteria)
    except Exception as exc:   # keep the batch running; report it
        out.append(MetricValue("metric_error", "-", float("nan"), "", f"{type(exc).__name__}: {exc}"))
    trip = next((m for m in out if m.name == "t_trip"), None)
    if trip is not None:
        for m in out:
            if m.window not in ("pre", "whole run", "pre+settled") and not m.note:
                m.note = f"plant tripped at {trip.value:.3f} s - value not meaningful"
    return out
