"""
Three-graph view per test (needs matplotlib):
  (1) input   - what the test applies   (V_POI or f or P set-point)
  (2) output  - what the plant must do  (Iq or P or Q)
  (3) support - the graph that settles the verdict (P recovery, droop characteristic,
                ramp rate, IFR first second, P-Q diagram ...)
Limits are drawn on the graph they apply to.
"""
from __future__ import annotations

import os
import re
import hashlib
from typing import Optional

import numpy as np

WIN_COLORS = {
    "pre": "#9e9e9e", "during": "#e53935", "recovery": "#fb8c00", "settling": "#43a047",
    "deadband": "#8e24aa", "response": "#1e88e5", "first_1s": "#e53935", "settled": "#43a047",
    "ramp": "#1e88e5", "capability": "#1e88e5",
}
LIM = dict(color="#c62828", lw=1.0, ls="--")
MARK = dict(color="#c62828", lw=0.8, ls=":")

GRAPH_SPEC = {
    "LVRT": ("V at POI (pu)", "Reactive current Iq (pu)", "Active power P (pu)"),
    "HVRT": ("V at POI (pu)", "Reactive current Iq (pu)", "Active power P (pu)"),
    "FRANGE": ("Frequency (Hz)", "Active power P (pu)", "Reactive power Q (pu)"),
    "RATED": ("Frequency (Hz)", "Active power P (pu)", "Reactive power Q (pu)"),
    "FR": ("Frequency (Hz)", "Active power P (pu)", "dP vs df (droop characteristic)"),
    "IFR": ("Frequency (Hz)", "Active power P (pu)", "dP (% Pmax), first 3 s"),
    "RAMP": ("P set-point / P (pu)", "Active power P (pu)", "Ramp rate (%/min)"),
    "QCAP": ("V at POI (pu)", "Reactive power Q (pu)", "P-Q diagram at POI"),
}


def _dec(t, x, n=5000):
    if t.size <= n:
        return t, x
    k = int(np.ceil(t.size / n))
    return t[::k], x[::k]


def _plot_stem(*parts):
    """Stable, filesystem-safe stem that stays unique for different input files."""
    raw = "__".join(str(p) for p in parts)
    label = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._-")[:100] or "case"
    digest = hashlib.sha1(raw.encode("utf-8", errors="replace")).hexdigest()[:10]
    return f"{label}_{digest}"


def _shade(ax, det):
    for w, (a, b) in det.windows.items():
        ax.axvspan(a, b, color=WIN_COLORS.get(w, "#bbbbbb"), alpha=0.10, lw=0)
    for tk, ls in (("t0", "-"), ("tc", "--"), ("tr", ":"), ("t_main", "-")):
        if det.times.get(tk):
            ax.axvline(det.times[tk], color="k", lw=0.6, ls=ls)


def _line(ax, sig, key, label=None, **kw):
    if sig.has(key):
        tt, xx = _dec(sig.t, sig.get(key))
        ax.plot(tt, xx, lw=1.2, label=label or key, **kw)
        return True
    return False


def plot_case(case, out_dir: str, criteria: Optional[dict] = None) -> Optional[str]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    sig, det = case.sig, case.det
    if sig is None or det is None or det.category is None:
        return None
    R = (criteria or {}).get("rules", {})
    c = det.category
    names = GRAPH_SPEC.get(c, ("Input", "Output", "Support"))
    m = case.metrics
    bl = det.baseline
    t = sig.t
    fig = plt.figure(figsize=(10, 7.4))
    gs = fig.add_gridspec(3, 1, height_ratios=[1, 1, 1.1], hspace=0.42)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax1)
    xy_third = c in ("FR", "QCAP")
    ax3 = fig.add_subplot(gs[2]) if xy_third else fig.add_subplot(gs[2], sharex=ax1)

    t0, tc, tr = det.times.get("t0"), det.times.get("tc"), det.times.get("tr")
    if c in ("LVRT", "HVRT"):
        _line(ax1, sig, "V", "V1 POI")
        _line(ax1, sig, "V2", "V2 POI", color="#7b1fa2")
        if c == "LVRT":
            ax1.axhline(0.9, **LIM)
        else:
            ax1.axhline(1.1, **LIM)
        _line(ax2, sig, "Iq", "Iq")
        _line(ax2, sig, "I2", "I2", color="#7b1fa2")
        lim_ms = R.get("iq_response", {}).get("max_ms", 30)
        if t0:
            ax2.axvline(t0 + lim_ms / 1000.0, **MARK)
            ax2.text(t0 + lim_ms / 1000.0, 0.92, f" {lim_ms:g} ms", color="#c62828", fontsize=7,
                     transform=ax2.get_xaxis_transform())
        if "delta_Iq" in m and np.isfinite(m["delta_Iq"].value):
            ax2.axhline(bl.get("Iq", 0) + 0.9 * m["delta_Iq"].value, color="#888", lw=0.7, ls="--")
        _line(ax3, sig, "P", "P")
        if "P" in bl:
            pct = R.get("p_recovery", {}).get("pct", 90) / 100.0
            ax3.axhline(pct * bl["P"], **LIM)
            if tr is not None:
                ax3.axvline(tr + R.get("p_recovery", {}).get("within_s", 1.0), **MARK)
        if t0:
            a = max(t[0], t0 - 0.8)
            b = min(t[-1], (tc or t[-1]) + 2.5)
            ax1.set_xlim(a, b)
    elif c in ("FRANGE", "RATED", "FR", "IFR"):
        key = "f" if sig.has("f") else "fsrc"
        _line(ax1, sig, key, "f")
        _line(ax2, sig, "P", "P")
        if c == "RATED":
            ax2.axhline(R.get("rated_output", {}).get("min_pu", 0.98), **LIM)
        if c in ("FRANGE", "RATED"):
            _line(ax3, sig, "Q", "Q")
        if c == "IFR":
            tm = det.times["t_main"]
            sign = -1.0 if det.features.get("f_final", 50) > 50 else 1.0
            i0, i1 = np.searchsorted(t, tm - 0.5), np.searchsorted(t, tm + 3.0)
            ax3.plot(t[i0:i1], sign * (sig.get("P")[i0:i1] - bl.get("P", 0)) * 100, lw=1.2, label="dP")
            ax3.axhline(R.get("ifr", {}).get("min_pct", 10), **LIM)
            ax3.axvline(tm + 1.0, **MARK)
            ax3.set_xlim(tm - 0.5, tm + 3.0)
            ax3.set_ylabel("% Pmax", fontsize=7)
        if c == "FR":
            f = sig.get(key)
            p = sig.get("P")
            i0 = np.searchsorted(t, det.windows["pre"][0])
            df = f[i0:] - 50.0
            dp = p[i0:] - bl.get("P", p[i0])
            ax3.plot(df[::max(1, df.size // 3000)], dp[::max(1, df.size // 3000)], ".", ms=2, alpha=0.25,
                     color="#1e88e5", label="trajectory")
            pts = []
            if "deadband" in det.windows:
                a_, b_ = det.windows["deadband"]
                j0, j1 = np.searchsorted(t, b_ - 0.5), np.searchsorted(t, b_)
                pts.append((np.median(f[j0:j1]) - 50, np.median(p[j0:j1]) - bl.get("P", 0)))
            j0 = np.searchsorted(t, t[-1] - 2.0)
            pts.append((np.median(f[j0:]) - 50, np.median(p[j0:]) - bl.get("P", 0)))
            ax3.plot([x for x, _ in pts], [y for _, y in pts], "o", ms=7, color="#0d47a1", label="settled points")
            fr = R.get("fr_droop", {})
            db = fr.get("deadband_hz", 0.03)
            span = np.linspace(min(-0.2, df.min()), max(0.2, df.max()), 200)
            for dr, ls in ((fr.get("min_pct", 3), "--"), (fr.get("max_pct", 6), ":")):
                band = -np.sign(span) * np.maximum(0, np.abs(span) - db) / 50.0 / (dr / 100.0)
                ax3.plot(span, band, color="#c62828", lw=0.9, ls=ls, label=f"droop {dr:g}%")
            ax3.axvspan(-db, db, color="#8e24aa", alpha=0.08, lw=0)
            ax3.set_xlabel("df (Hz)", fontsize=7)
            ax3.set_ylabel("dP (pu)", fontsize=7)
            lo = min(dp.min(), -0.02) * 1.3
            hi = max(dp.max(), 0.02) * 1.3
            ax3.set_ylim(lo, hi)
    elif c == "RAMP":
        if not _line(ax1, sig, "Pref", "P set-point"):
            _line(ax1, sig, "P", "P (set-point not exported)", color="#999")
        _line(ax2, sig, "P", "P")
        dt = sig.dt
        step = max(1, int(round(1.0 / dt)))
        tt, pp = t[::step], sig.get("P")[::step]
        rate = np.gradient(pp, tt) * 60 * 100
        k = max(1, int(round(5.0 / (dt * step))))
        rate = np.convolve(rate, np.ones(k) / k, mode="same")
        ax3.plot(tt, rate, lw=1.2, label="dP/dt")
        lim = R.get("ramp_rate", {}).get("max_pct_per_min", 10)
        ax3.axhline(lim, **LIM)
        ax3.axhline(-lim, **LIM)
    elif c == "QCAP":
        _line(ax1, sig, "V", "V POI")
        _line(ax2, sig, "Q", "Q")
        q, p = sig.get("Q"), sig.get("P") if sig.has("P") else np.ones_like(sig.get("Q"))
        i0 = np.searchsorted(t, det.t_settle)
        ax3.plot(q[i0::max(1, q.size // 3000)], p[i0::max(1, q.size // 3000)], ".", ms=2, label="operating points")
        pf = R.get("qcap", {}).get("pf", 0.95)
        pp = np.linspace(0, 1.05, 50)
        k = np.tan(np.arccos(pf))
        ax3.plot(k * pp, pp, **LIM, label=f"{pf} pf")
        ax3.plot(-k * pp, pp, **LIM)
        ax3.set_xlabel("Q (pu)", fontsize=7)
        ax3.set_ylabel("P (pu)", fontsize=7)

    for ax, name in zip((ax1, ax2, ax3), names):
        ax.set_title(name, fontsize=8.5, loc="left")
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.3)
        if ax is not ax3 or not xy_third:
            _shade(ax, det)
        h, _l = ax.get_legend_handles_labels()
        if len(h) > 1:
            ax.legend(fontsize=6.5, loc="best")
    if not xy_third:
        ax3.set_xlabel("time (s)", fontsize=7)
    else:
        ax2.set_xlabel("time (s)", fontsize=7)
    title = f"{case.name}  ->  {case.test.id if case.test else '?'}"
    if case.test:
        title += f"   |   {case.test.describe()}"
    fig.suptitle(title, fontsize=9)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, _plot_stem(case.path) + ".png")
    fig.savefig(path, dpi=85, bbox_inches="tight")
    plt.close(fig)
    return path


# --------------------------------------------------------------------------- RMS vs EMT overlay
RMS_C, EMT_C = "#2a78d6", "#eb6834"      # categorical slots 1-2 (validated pair)


# Retained 2026-12-03 for rollback: the previous event-relative overlay.
def _plot_pair_event_relative(rms, emt, out_dir: str) -> Optional[str]:
    """Overlay of a paired RMS (PSS/E) and EMT (PSCAD) test, aligned at the event instant."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    from .compare import _ref_time
    tr, te = _ref_time(rms), _ref_time(emt)
    if tr is None or te is None:
        return None
    c = emt.det.category
    if c in ("LVRT", "HVRT"):
        keys = [("V", "V at POI (pu)"), ("Iq", "Reactive current Iq (pu)"), ("P", "Active power P (pu)")]
        a, b = -0.5, (emt.det.times.get("tc") or emt.sig.t[-1]) - te + 2.5
    elif c in ("FR", "IFR", "FRANGE", "RATED"):
        keys = [("f", "Frequency (Hz)"), ("P", "Active power P (pu)"), ("Q", "Reactive power Q (pu)")]
        a, b = -2.0, min(rms.sig.t[-1] - tr, emt.sig.t[-1] - te)
    elif c == "RAMP":
        keys = [("P", "Active power P (pu)"), ("Q", "Reactive power Q (pu)"), ("V", "V at POI (pu)")]
        a, b = -5.0, min(rms.sig.t[-1] - tr, emt.sig.t[-1] - te)
    else:
        keys = [("V", "V at POI (pu)"), ("Q", "Reactive power Q (pu)"), ("P", "Active power P (pu)")]
        a, b = 0.0, min(rms.sig.t[-1], emt.sig.t[-1])
        tr = te = 0.0
    fig, axes = plt.subplots(3, 1, figsize=(10, 6.6), sharex=True)
    fig.subplots_adjust(hspace=0.38)
    for ax, (k, name) in zip(axes, keys):
        for case, t_ref, col, lab in ((rms, tr, RMS_C, "RMS (PSS/E)"), (emt, te, EMT_C, "EMT (PSCAD)")):
            kk = k if case.sig.has(k) else {"f": "fsrc", "V": "Vsrc"}.get(k, k)
            if not case.sig.has(kk):
                continue
            t = case.sig.t - t_ref
            m = (t >= a) & (t <= b)
            tt, xx = _dec(t[m], case.sig.get(kk)[m])
            ax.plot(tt, xx, lw=1.6 if lab.startswith("RMS") else 1.2, color=col, label=lab)
        for w, (wa, wb) in emt.det.windows.items():
            ax.axvspan(wa - te, wb - te, color=WIN_COLORS.get(w, "#bbbbbb"), alpha=0.08, lw=0)
        ax.axvline(0, color="k", lw=0.6)
        ax.set_title(name, fontsize=8.5, loc="left")
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.3)
    axes[0].legend(fontsize=7, loc="best")
    axes[-1].set_xlabel("time from event (s)", fontsize=7)
    axes[-1].set_xlim(a, b)
    fig.suptitle(f"{rms.test.id} (RMS)  vs  {emt.test.id} (EMT)   |   {emt.test.describe()}", fontsize=9)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "pair_" + _plot_stem(rms.path, emt.path,
                                                        rms.test.id, emt.test.id) + ".png")
    fig.savefig(path, dpi=85, bbox_inches="tight")
    plt.close(fig)
    return path


# BEGIN CODEX EXTENSION — 2026-12-03
# Purpose: benchmark on corrected absolute simulation time and include total POI current.
# To undo, restore plot_pair to delegate to _plot_pair_event_relative below.
def plot_pair(rms, emt, out_dir: str) -> Optional[str]:
    return _plot_pair_absolute_time(rms, emt, out_dir)


def _plot_pair_absolute_time(rms, emt, out_dir: str) -> Optional[str]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    from .compare import _ref_time
    from .metrics import current_mag

    tr, te = _ref_time(rms), _ref_time(emt)
    if tr is None or te is None:
        return None
    category = emt.det.category
    if category in ("LVRT", "HVRT"):
        keys = [("V", "V at POI (pu)"), ("Iq", "Reactive current Iq (pu)"),
                ("P", "Active power P (pu)")]
        if current_mag(rms.sig) is not None and current_mag(emt.sig) is not None:
            keys.append(("I_total", "Total current at POI (pu)"))
        pre_s = 0.5
        event_ends = [c.det.times.get("tc") or c.sig.t[-1] for c in (rms, emt)]
        end = min(rms.sig.t[-1], emt.sig.t[-1], max(event_ends) + 2.5)
    elif category in ("FR", "IFR", "FRANGE", "RATED"):
        keys = [("f", "Frequency (Hz)"), ("P", "Active power P (pu)"),
                ("Q", "Reactive power Q (pu)")]
        pre_s = 2.0
        end = min(rms.sig.t[-1], emt.sig.t[-1])
    elif category == "RAMP":
        keys = [("P", "Active power P (pu)"), ("Q", "Reactive power Q (pu)"),
                ("V", "V at POI (pu)")]
        pre_s = 5.0
        end = min(rms.sig.t[-1], emt.sig.t[-1])
    else:
        keys = [("V", "V at POI (pu)"), ("Q", "Reactive power Q (pu)"),
                ("P", "Active power P (pu)")]
        pre_s = 2.0
        end = min(rms.sig.t[-1], emt.sig.t[-1])

    start = max(min(rms.sig.t[0], emt.sig.t[0]), min(tr, te) - pre_s)
    if end <= start:
        end = min(rms.sig.t[-1], emt.sig.t[-1])
    if end <= start:
        return None

    fig, axes = plt.subplots(len(keys), 1, figsize=(10, max(6.6, 2.15 * len(keys))), sharex=True)
    axes = np.atleast_1d(axes)
    fig.subplots_adjust(hspace=0.38)
    for i, (ax, (key, name)) in enumerate(zip(axes, keys)):
        for case, col, lab in ((rms, RMS_C, "RMS (PSS/E)"), (emt, EMT_C, "EMT (PSCAD)")):
            if key == "I_total":
                values = current_mag(case.sig)
            else:
                kk = key if case.sig.has(key) else {"f": "fsrc", "V": "Vsrc"}.get(key, key)
                values = case.sig.get(kk) if case.sig.has(kk) else None
            if values is None:
                continue
            mask = (case.sig.t >= start) & (case.sig.t <= end)
            tt, xx = _dec(case.sig.t[mask], values[mask])
            ax.plot(tt, xx, lw=1.6 if lab.startswith("RMS") else 1.2, color=col, label=lab)
        for w, (wa, wb) in emt.det.windows.items():
            ax.axvspan(wa, wb, color=WIN_COLORS.get(w, "#bbbbbb"), alpha=0.08, lw=0)
        ax.axvline(tr, color=RMS_C, lw=0.8, ls="--", label="RMS event" if i == 0 else None)
        ax.axvline(te, color=EMT_C, lw=0.8, ls="--", label="EMT event" if i == 0 else None)
        ax.set_title(name, fontsize=8.5, loc="left")
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.3)
    axes[0].legend(fontsize=7, loc="best")
    axes[-1].set_xlabel("simulation time (s), corrected by project offsets", fontsize=7)
    axes[-1].set_xlim(start, end)
    fig.suptitle(f"{rms.test.id} (RMS) vs {emt.test.id} (EMT) | {emt.test.describe()}", fontsize=9)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "pair_" + _plot_stem(rms.path, emt.path,
                                                        rms.test.id, emt.test.id) + ".png")
    fig.savefig(path, dpi=85, bbox_inches="tight")
    plt.close(fig)
    return path
# END CODEX EXTENSION — 2026-12-03
