"""
Small 'concern' graphs for the developer Indicators sheet: one per flagged metric type.
Top panel = the input the test applies; bottom panel = the quantity concerned, with the limit in red.
Deliberately minimal: no analysis windows or detection internals.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import numpy as np
from .metrics import current_mag

LIM = dict(color="#c62828", lw=1.2, ls="--")
MRK = dict(color="#c62828", lw=1.0, ls=":")
C_IN, C_OUT, C_RMS, C_EMT = "#555555", "#2a78d6", "#2a78d6", "#eb6834"

# metric (or 'trip' / 'CMP_*') -> concern type
CONCERN = {
    "trip": "trip", "ride": "trip",
    "Iq_response_ms": "iq", "delta_Iq": "iq", "K_factor": "iq", "blocking_ms": "iq",
    "I_total_min_pct": "itotal",
    "P_recovery_s": "precov", "P_during_pct": "pheld",
    "damping_ratio_P": "osc", "osc_amp_end_P": "osc", "P_final_dev": "osc", "V_post_max": "vpost",
    "P_max_steady": "pmax",
    "P_rated": "rated", "pf_achieved": "rated", "P_dev_max": "frange",
    "droop_pct": "droop", "dP_deadband": "droop", "fr_settling_s": "droop", "dP_final": "droop",
    "dP_1s_pct": "ifr", "t_10pct_s": "ifr",
    "ramp_rate_pct_min": "ramp", "ramp_rate_max_pct_min": "ramp", "ramp_overshoot_pct": "ramp",
    "ramp_setpoint_err": "ramp",
    "Q_min": "qcap", "Q_max": "qcap",
}
TITLE = {
    "trip": "Ride-through", "iq": "Reactive current response", "precov": "Active power recovery",
    "itotal": "LVRT apparent-current retention",
    "pheld": "Active power during over-voltage", "osc": "Post-event oscillation / settling",
    "vpost": "Post-fault voltage", "pmax": "Active power at POI vs connectivity quantum",
    "rated": "Output at off-nominal voltage / frequency", "frange": "Operation at off-nominal frequency",
    "droop": "Frequency response (droop)", "ifr": "Immediate frequency response", "ramp": "Ramp rate",
    "qcap": "Reactive power capability", "cmp": "RMS (PSS/E) vs EMT (PSCAD)",
}


def concerns_for(row_cells: Dict[str, tuple]) -> List[str]:
    out = []
    for k, (_v, lab, _tip) in row_cells.items():
        if not lab:
            continue
        t = "cmp" if k.startswith("CMP_") else CONCERN.get(k)
        if t and t not in out:
            out.append(t)
    if "trip" in out:
        return ["trip"]
    return out


def _seg(sig, key, a, b):
    t = sig.t
    i, j = np.searchsorted(t, a), np.searchsorted(t, b)
    return t[i:j], sig.get(key)[i:j]


def _dec(t, x, n=3000):
    k = max(1, t.size // n)
    return t[::k], x[::k]


# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: render RMS–EMT indicator overlays on corrected absolute time.
def _plot_cmp_absolute(a1, a2, pair):
    rms, emt = pair
    from .compare import _ref_time
    tr, te = _ref_time(rms), _ref_time(emt)
    if tr is None or te is None:
        return
    start = max(float(rms.sig.t[0]), float(emt.sig.t[0]), min(tr, te) - 0.5)
    end = min(float(rms.sig.t[-1]), float(emt.sig.t[-1]))
    if end <= start:
        return
    top = "V" if emt.det.category in ("LVRT", "HVRT", "QCAP", "RAMP") else (
        "fsrc" if emt.sig.has("fsrc") else "f")
    for case, col, lab in ((rms, C_RMS, "RMS (PSS/E)"), (emt, C_EMT, "EMT (PSCAD)")):
        for ax, key in ((a1, top), (a2, "P")):
            kk = key if case.sig.has(key) else {"fsrc": "f", "f": "fsrc"}.get(key, key)
            if not case.sig.has(kk):
                continue
            tt, xx = _seg(case.sig, kk, start, end)
            tt, xx = _dec(tt, xx)
            ax.plot(tt, xx, color=col, lw=1.4 if ax is a2 else 1.0, label=lab)
    for wa, wb in [v for w, v in emt.det.windows.items()]:
        a1.axvspan(wa, wb, color="#bbbbbb", alpha=0.08, lw=0)
        a2.axvspan(wa, wb, color="#bbbbbb", alpha=0.08, lw=0)
    a1.axvline(tr, color=C_RMS, lw=0.8, ls="--", label="RMS event")
    a1.axvline(te, color=C_EMT, lw=0.8, ls="--", label="EMT event")
    a2.axvline(tr, color=C_RMS, lw=0.8, ls="--")
    a2.axvline(te, color=C_EMT, lw=0.8, ls="--")
    a1.set_ylabel("V (pu)" if top == "V" else "f (Hz)", fontsize=7)
    a2.set_ylabel("P (pu)", fontsize=7)
    a2.set_xlim(start, end)
    a2.legend(fontsize=6.5, loc="best")
# END CODEX EXTENSION — 2026-12-03


def make(case, kind: str, criteria: dict, out_dir: str, pair=None) -> Optional[str]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    R = criteria["rules"]
    sig, det = case.sig, case.det
    t0 = det.times.get("t0") or det.times.get("t_main") or det.t_settle
    tc, tr = det.times.get("tc"), det.times.get("tr")
    tm = det.times.get("t_main")
    end = float(sig.t[-1])
    p0 = det.baseline.get("P", 1.0)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(6.2, 3.6), sharex=True, gridspec_kw=dict(height_ratios=[1, 1.4]))
    fig.subplots_adjust(hspace=0.12, left=0.13, right=0.97, top=0.9, bottom=0.14)

    def plot(ax, key, a, b, label, color, **kw):
        if sig.has(key):
            tt, xx = _dec(*_seg(sig, key, a, b))
            ax.plot(tt, xx, color=color, lw=1.4, label=label, **kw)

    fkey = "fsrc" if sig.has("fsrc") else "f"
    if kind in ("trip", "iq", "precov", "pheld", "osc", "vpost"):
        if kind == "iq":
            a, b = t0 - 0.1, t0 + 0.35
        elif kind == "trip":
            a, b = t0 - 0.5, min(end, (tc or end) + 1.0)
        elif kind in ("precov", "pheld"):
            a, b = t0 - 0.5, min(end, (tr or tc or t0) + 2.5)
        else:
            a, b = t0 - 0.5, end
        plot(a1, "V", a, b, "V at POI", C_IN)
        a1.set_ylabel("V (pu)", fontsize=7)
        if kind == "iq":
            plot(a2, "Iq", a, b, "Iq", C_OUT)
            lim = R["iq_response"]["max_ms"] / 1000.0
            a2.axvline(t0 + lim, **LIM)
            a2.text(t0 + lim, 0.95, f" {lim * 1000:g} ms", transform=a2.get_xaxis_transform(), color="#c62828", fontsize=7, va="top")
            rq = case.metrics.get("delta_Iq_required")
            if rq is not None and np.isfinite(rq.value) and abs(rq.value) > 0.01:
                lvl = det.baseline.get("Iq", 0) + rq.value
                a2.axhline(lvl, **LIM)
                lo, hi = a2.get_ylim()
                lo, hi = min(lo, lvl), max(hi, lvl)
                pad = 0.18 * (hi - lo)
                a2.set_ylim(lo - 0.05 * (hi - lo), hi + pad)
                a2.text(0.99, lvl, f"required \u0394Iq {rq.value:+.2f} pu ", transform=a2.get_yaxis_transform(),
                        color="#c62828", fontsize=6.5, ha="right", va="bottom" if rq.value > 0 else "top")
            a2.text(t0 + lim, 0.95, "", transform=a2.get_xaxis_transform())
            a2.set_ylabel("Iq (pu)", fontsize=7)
        elif kind == "trip":
            plot(a2, "P", a, b, "P", C_OUT)
            plot(a2, "Iq", a, b, "Iq", "#7b1fa2")
            a2.set_ylabel("P, Iq (pu)", fontsize=7)
            a2.legend(fontsize=6.5, loc="best")
        else:
            plot(a2, "P", a, b, "P", C_OUT)
            a2.set_ylabel("P (pu)", fontsize=7)
            if kind == "precov":
                a2.axhline(R["p_recovery"]["pct"] / 100 * p0, **LIM)
                if tr is not None:
                    a2.axvline(tr + R["p_recovery"]["within_s"], **LIM)
                    a2.axvline(tr, **MRK)
            elif kind == "pheld":
                a2.axhline(R["p_held_hvrt"]["min_frac"] * p0, **LIM)
            elif kind == "osc":
                tol = R["final_deviation"]["tol_pu"]
                a2.axhline(p0 + tol, **LIM)
                a2.axhline(p0 - tol, **LIM)
        if kind == "vpost":
            a1.axhline(R["post_fault_overvoltage"]["max_pu"], **LIM)
    elif kind == "itotal":
        a, b = t0 - 0.5, min(end, (tc or end) + 0.2)
        plot(a1, "V", a, b, "V at POI", C_IN)
        a1.set_ylabel("V (pu)", fontsize=7)
        I = current_mag(sig)
        if I is not None:
            i, j = np.searchsorted(sig.t, a), np.searchsorted(sig.t, b)
            a2.plot(sig.t[i:j], I[i:j], color=C_OUT, lw=1.4, label="total current")
            pre = det.windows.get("pre")
            average_s = R["lvrt_current_retention"]["average_ms"] / 1000.0
            pre = pre or (max(float(sig.t[0]), t0 - 0.5), t0 - max(0.02, average_s))
            ip, jp = np.searchsorted(sig.t, pre[0]), np.searchsorted(sig.t, pre[1])
            if jp > ip:
                baseline = float(np.median(I[ip:jp]))
                a2.axhline(baseline, color="#555555", lw=0.9, ls=":", label="pre-fault current")
                floor = baseline * R["lvrt_current_retention"]["min_pct"] / 100.0
                a2.axhline(floor, **LIM)
            delay = R["lvrt_current_retention"]["assessment_delay_ms"] / 1000.0
            a2.axvline(t0 + delay, **MRK)
            a2.legend(fontsize=6.5, loc="best")
        a2.set_ylabel("I total (pu)", fontsize=7)
    elif kind == "pmax":
        plot(a1, "V", det.t_settle, end, "V at POI", C_IN)
        a1.set_ylabel("V (pu)", fontsize=7)
        plot(a2, "P", det.t_settle, end, "P", C_OUT)
        a2.axhline(1.0, **LIM)
        a2.set_ylabel("P (pu)", fontsize=7)
    elif kind in ("rated", "frange", "droop", "ifr"):
        a = (tm or t0) - 2.0 if kind != "ifr" else (tm or t0) - 0.5
        b = end if kind != "ifr" else min(end, (tm or t0) + 3.0)
        plot(a1, fkey, a, b, "f", C_IN)
        a1.set_ylabel("f (Hz)", fontsize=7)
        if kind == "ifr":
            tt, pp = _seg(sig, "P", a, b)
            sign = -1.0 if det.features.get("f_final", 50) > 50 else 1.0
            a2.plot(tt, sign * (pp - p0) * 100, color=C_OUT, lw=1.4)
            a2.axhline(R["ifr"]["min_pct"], **LIM)
            a2.axvline((tm or t0) + R["ifr"]["within_s"], **LIM)
            a2.set_ylabel("ΔP (% Pmax)", fontsize=7)
        else:
            plot(a2, "P", a, b, "P", C_OUT)
            a2.set_ylabel("P (pu)", fontsize=7)
            if kind == "rated":
                a2.axhline(R["rated_output"]["min_pu"], **LIM)
            elif kind == "frange":
                tol = R["frange_p_constant"]["tol_pu"]
                a2.axhline(p0 + tol, **LIM)
                a2.axhline(p0 - tol, **LIM)
            elif kind == "droop":
                fr = R["fr_droop"]
                df = det.features.get("f_final", 50.0) - 50.0
                dfe = max(0.0, abs(df) - fr["deadband_hz"])
                exps = []
                for d in (fr["min_pct"], fr["max_pct"]):
                    exp = p0 - np.sign(df) * (dfe / 50.0) / (d / 100.0)
                    if 0 <= exp <= 1.05:
                        a2.axhline(exp, **LIM)
                        exps.append(exp)
                if exps:
                    lo, hi = a2.get_ylim()
                    pad = 0.1 * (max(exps + [hi]) - min(exps + [lo]))
                    a2.set_ylim(min(exps + [lo]) - pad, max(exps + [hi]) + pad)
                a2.text(0.01, 0.04, f"red: expected P for {fr['min_pct']:g}% and {fr['max_pct']:g}% droop",
                        transform=a2.transAxes, fontsize=6.5, color="#c62828")
    elif kind == "ramp":
        key = "Pref" if sig.has("Pref") else "P"
        plot(a1, key, det.t_settle, end, "P set-point" if key == "Pref" else "P", C_IN)
        a1.set_ylabel("P (pu)", fontsize=7)
        step = max(1, int(round(1.0 / sig.dt)))
        tt, pp = sig.t[::step], sig.get("P")[::step]
        rate = np.gradient(pp, tt) * 60 * 100
        k = max(1, int(round(5.0 / (sig.dt * step))))
        rate = np.convolve(rate, np.ones(k) / k, mode="same")
        a2.plot(tt, rate, color=C_OUT, lw=1.4)
        lim = R["ramp_rate"]["max_pct_per_min"]
        a2.axhline(lim, **LIM)
        a2.axhline(-lim, **LIM)
        a2.set_ylabel("ramp (%/min)", fontsize=7)
    elif kind == "qcap":
        plot(a1, "V", det.t_settle, end, "V at POI", C_IN)
        a1.set_ylabel("V (pu)", fontsize=7)
        plot(a2, "Q", det.t_settle, end, "Q", C_OUT)
        req = case.metrics.get("Q_required")
        if req is not None:
            a2.axhline(req.value, **LIM)
            a2.axhline(-req.value, **LIM)
        a2.set_ylabel("Q (pu)", fontsize=7)
    elif kind == "cmp" and pair is not None:
        # Added 2026-12-03: use the isolated absolute-time comparison plot helper above.
        _plot_cmp_absolute(a1, a2, pair)
        t0 = None
    else:
        plt.close(fig)
        return None

    if kind != "cmp" and t0 is not None:
        for ax in (a1, a2):
            ax.axvline(t0, color="#999", lw=0.7)
    for ax in (a1, a2):
        ax.grid(alpha=0.3)
        ax.tick_params(labelsize=6.5)
    a2.set_xlabel("time (s)" if kind != "cmp" else "simulation time (s), corrected by project offsets", fontsize=7)
    fig.suptitle(f"{case.test.id}  –  {TITLE.get(kind, kind)}   (red = limit)", fontsize=8.5)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"ind_{case.test.id}_{kind}.png")
    fig.savefig(path, dpi=80)
    plt.close(fig)
    try:  # shrink file size: lines on white need few colours
        from PIL import Image
        im = Image.open(path).convert("RGB").quantize(colors=64)
        im.save(path, optimize=True)
    except Exception:
        pass
    return path
