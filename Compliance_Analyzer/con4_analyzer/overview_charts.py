"""
Study-overview graphs (inline SVG, offline, hover tooltips via data-tip):
  1. ride_through_envelope  - every LVRT/HVRT test on the voltage-duration plane with the CEA curves
  2. iq_vs_voltage          - reactive current change vs retained voltage, with a K-factor reference
  3. p_recovery_overlay     - P/P0 vs time from voltage recovery for all VRT tests, 90%-in-1 s gate
  4. rms_emt_parity         - RMS value vs EMT value for paired tests (small multiples)
Colour = finding raised on that requirement (blue none, amber observation, red non-compliance);
shape = platform (circle EMT, square RMS) so identity never rests on colour alone.
"""
from __future__ import annotations

import html
import math
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

import numpy as np

ORDER = {"Non-compliance": 0, "Observation": 1, "Data issue": 2}
CLS = {"Non-compliance": "over", "Observation": "near", None: "ok"}
e = lambda s: html.escape(str(s), quote=True)

CSS = """
.ov .axis{stroke:var(--ink2);stroke-width:1}.ov .grid{stroke:var(--grid);stroke-width:1}
.ov .env{fill:none;stroke:var(--crit);stroke-width:2}.ov .envfill{fill:var(--crit);opacity:.07}
.ov .ref{fill:none;stroke:var(--ink2);stroke-width:1.5;stroke-dasharray:5 4}
.ov .gate{fill:var(--over)}.ov .gateln{stroke:var(--crit);stroke-width:1.5;stroke-dasharray:5 3}
.ov .ln{fill:none;stroke-width:1.6;stroke-linejoin:round}
.ov .ln.ok{stroke:var(--series);opacity:.45}.ov .ln.near{stroke:var(--warn)}.ov .ln.over{stroke:var(--crit);stroke-width:2.2}
.ov .lnhit{fill:none;stroke:transparent;stroke-width:12}
.ov g.trace:hover .ln,.ov g.trace:focus .ln{opacity:1;stroke-width:3}
.ov .mk{stroke:var(--card);stroke-width:2}.ov .mk.ok{fill:var(--series)}.ov .mk.near{fill:var(--warn)}.ov .mk.over{fill:var(--crit)}
.ov .trip{stroke:var(--crit);stroke-width:2.5;fill:none}
.ov g.pt:hover .mk,.ov g.pt:focus .mk{stroke:var(--ink)}
.ov .hit{fill:transparent}
.ov .ann{font-size:10.5px;fill:var(--crit);font-weight:600}.ov .annm{font-size:10.5px;fill:var(--ink2)}
.ov .ptl{font-size:10px;fill:var(--ink);font-weight:600}
.legend i.sq{border-radius:2px;background:transparent;border:2px solid var(--ink2);width:10px;height:10px}
.legend i.ci{border-radius:50%;background:transparent;border:2px solid var(--ink2);width:10px;height:10px}
.legend i.x{background:none;width:auto;height:auto;color:var(--crit);font-style:normal;font-weight:700}
"""


class Ax:
    """linear axes helper"""

    def __init__(self, W, H, x0, x1, y0, y1, ml=46, mr=14, mt=12, mb=34):
        self.W, self.H, self.x0, self.x1, self.y0, self.y1 = W, H, x0, x1, y0, y1
        self.ml, self.mr, self.mt, self.mb = ml, mr, mt, mb

    def X(self, v):
        v = min(max(v, self.x0), self.x1)
        return self.ml + (v - self.x0) / (self.x1 - self.x0) * (self.W - self.ml - self.mr)

    def Y(self, v):
        v = min(max(v, self.y0), self.y1)
        return self.H - self.mb - (v - self.y0) / (self.y1 - self.y0) * (self.H - self.mt - self.mb)

    def frame(self, xt, yt, xlab, ylab, xfmt="{:g}", yfmt="{:g}"):
        o = []
        for v in yt:
            o.append(f'<line class="grid" x1="{self.ml}" x2="{self.W - self.mr}" y1="{self.Y(v):.1f}" y2="{self.Y(v):.1f}"/>'
                     f'<text class="tick" x="{self.ml - 6}" y="{self.Y(v) + 4:.1f}" text-anchor="end">{yfmt.format(v)}</text>')
        for v in xt:
            o.append(f'<text class="tick" x="{self.X(v):.1f}" y="{self.H - self.mb + 15}" text-anchor="middle">'
                     f'{xfmt.format(v) if not isinstance(v, str) else v}</text>')
        o.append(f'<line class="axis" x1="{self.ml}" x2="{self.W - self.mr}" y1="{self.H - self.mb}" y2="{self.H - self.mb}"/>')
        o.append(f'<text class="tick" x="{(self.ml + self.W - self.mr) / 2:.0f}" y="{self.H - 4}" text-anchor="middle">{xlab}</text>')
        o.append(f'<text class="tick" x="12" y="{(self.mt + self.H - self.mb) / 2:.0f}" text-anchor="middle" '
                 f'transform="rotate(-90 12 {(self.mt + self.H - self.mb) / 2:.0f})">{ylab}</text>')
        return "".join(o)


def _status(case, rules, metric=None) -> Optional[str]:
    fs = [f for f in case.findings if f.rule in rules and (metric is None or f.metric == metric)]
    return min((f.label for f in fs), key=lambda l: ORDER[l]) if fs else None


def _tripped(case) -> bool:
    return any(f.rule == "ride_through" for f in case.findings)


def _marker(x, y, cls, platform, tip, label=None) -> str:
    if platform == "RMS":
        shape = f'<rect class="mk {cls}" x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" rx="1.5"/>'
    else:
        shape = f'<circle class="mk {cls}" cx="{x:.1f}" cy="{y:.1f}" r="5.5"/>'
    lab = f'<text class="ptl" x="{x + 8:.1f}" y="{y - 6:.1f}">{e(label)}</text>' if label else ""
    return (f'<g class="pt" data-tip="{e(tip)}" tabindex="0"><circle class="hit" cx="{x:.1f}" cy="{y:.1f}" r="12"/>'
            f'{shape}</g>{lab}')


def _cross(x, y, tip, label) -> str:
    return (f'<g class="pt" data-tip="{e(tip)}" tabindex="0"><circle class="hit" cx="{x:.1f}" cy="{y:.1f}" r="12"/>'
            f'<path class="trip" d="M{x - 6:.1f},{y - 6:.1f}L{x + 6:.1f},{y + 6:.1f}M{x - 6:.1f},{y + 6:.1f}L{x + 6:.1f},{y - 6:.1f}"/></g>'
            f'<text class="ptl" x="{x + 9:.1f}" y="{y - 6:.1f}">{e(label)}</text>')


def _vrt_cases(res):
    return [c for c in res.cases if c.det and c.det.category in ("LVRT", "HVRT") and c.test and not c.error]


def _m(c, k):
    m = c.metrics.get(k)
    return None if m is None or not isinstance(m.value, float) or math.isnan(m.value) else m.value


# --------------------------------------------------------------------------- 1
def ride_through_envelope(res) -> Optional[str]:
    cs = _vrt_cases(res)
    if not cs:
        return None
    W, H = 540, 330
    xmax = 4.0
    ax = Ax(W, H, 0, xmax, 0, 1.4)
    o = [f'<svg class="ov" viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Ride-through envelope">']
    o.append(ax.frame([0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4], [0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4],
                      "disturbance duration (s) - right edge = continuous", "voltage at POI (pu)"))
    # LVRT curve through the CTUIL test points (0.15/0.3, 0.5/1.65, 0.85/3.0); HVRT staircase 1.3/0.2, 1.2/2, 1.1 cont.
    lv = [(0, 0.15), (0.3, 0.15), (3.0, 0.85), (3.0, 0.9), (xmax, 0.9)]
    hv = [(0, 1.3), (0.2, 1.3), (0.2, 1.2), (2.0, 1.2), (2.0, 1.1), (xmax, 1.1)]
    lvp = " ".join(f"{ax.X(x):.1f},{ax.Y(y):.1f}" for x, y in lv)
    hvp = " ".join(f"{ax.X(x):.1f},{ax.Y(y):.1f}" for x, y in hv)
    o.append(f'<polygon class="envfill" points="{ax.X(0):.1f},{ax.Y(0):.1f} {lvp} {ax.X(xmax):.1f},{ax.Y(0):.1f}"/>')
    o.append(f'<polygon class="envfill" points="{ax.X(0):.1f},{ax.Y(1.4):.1f} {hvp} {ax.X(xmax):.1f},{ax.Y(1.4):.1f}"/>')
    o.append(f'<polyline class="env" points="{lvp}"/><polyline class="env" points="{hvp}"/>')
    o.append(f'<text class="annm" x="{ax.X(3.1):.1f}" y="{ax.Y(0.55):.1f}">may trip below</text>'
             f'<text class="annm" x="{ax.X(2.1):.1f}" y="{ax.Y(1.33):.1f}">may trip above</text>'
             f'<text class="annm" x="{ax.X(1.2):.1f}" y="{ax.Y(1.0) + 4:.1f}">must ride through</text>')
    items = []
    for c in cs:
        v = _m(c, "V_event")
        d = _m(c, "event_duration")
        if v is None:
            v = c.test.params["v_target"]
        cont = d is None
        dx = -5 if c.sig.platform == "EMT" else 5          # EMT left, RMS right: overlapping pairs stay visible
        x = ax.X(xmax - 0.08 if cont else d) + dx
        y = ax.Y(v)
        p = c.test.params
        tip = (f"{c.test.id} {p['fault']} P0={p['p0']}|applied {v:.2f} pu for "
               f"{'continuous' if cont else f'{d:.2f} s'}")
        if _tripped(c):
            items.append((9, _cross(x, y, tip + " - TRIPPED", c.test.id)))
            continue
        st = _status(c, {"iq_response", "iq_support_present", "delta_iq_required", "p_recovery", "p_held_hvrt", "current_blocking",
                         "damping", "undamped", "post_fault_overvoltage", "final_deviation"})
        items.append((2 - ORDER.get(st, 2) if st else 0,
                      _marker(x, y, CLS[st], c.sig.platform, tip + (f" - {st}" if st else " - no finding"),
                              c.test.id if st == "Non-compliance" else None)))
    o += [m for _, m in sorted(items, key=lambda z: z[0])]
    o.append("</svg>")
    return "".join(o)


# --------------------------------------------------------------------------- 2
def iq_vs_voltage(res, k_ref: float = 2.0) -> Optional[str]:
    cs = [c for c in _vrt_cases(res) if _m(c, "delta_Iq") is not None and not _tripped(c)]
    if not cs:
        return None
    W, H = 540, 330
    ax = Ax(W, H, 0, 1.4, -1.0, 1.2)
    o = [f'<svg class="ov" viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Reactive current vs voltage">']
    o.append(ax.frame([0, 0.2, 0.4, 0.6, 0.8, 0.9, 1.0, 1.1, 1.2, 1.4], [-1.0, -0.5, 0, 0.5, 1.0],
                      "voltage at POI during the event (pu)", "ΔIq (pu, + = injection)"))
    o.append(f'<line class="axis" x1="{ax.ml}" x2="{ax.W - ax.mr}" y1="{ax.Y(0):.1f}" y2="{ax.Y(0):.1f}"/>')
    vv = np.linspace(0.9, 0, 60)
    lv = " ".join(f"{ax.X(v):.1f},{ax.Y(min(1.0, k_ref * (0.9 - v))):.1f}" for v in vv)
    vh = np.linspace(1.1, 1.4, 30)
    hv = " ".join(f"{ax.X(v):.1f},{ax.Y(max(-1.0, -k_ref * (v - 1.1))):.1f}" for v in vh)
    o.append(f'<polyline class="ref" points="{ax.X(0.9):.1f},{ax.Y(0):.1f} {lv}"/>'
             f'<polyline class="ref" points="{ax.X(1.1):.1f},{ax.Y(0):.1f} {hv}"/>')
    o.append(f'<line class="grid" x1="{ax.X(0.9):.1f}" x2="{ax.X(0.9):.1f}" y1="{ax.mt}" y2="{ax.H - ax.mb}" style="stroke-dasharray:2 3"/>'
             f'<line class="grid" x1="{ax.X(1.1):.1f}" x2="{ax.X(1.1):.1f}" y1="{ax.mt}" y2="{ax.H - ax.mb}" style="stroke-dasharray:2 3"/>')
    o.append(f'<text class="annm" x="{ax.X(0.02):.1f}" y="{ax.Y(1.12):.1f}">required: K = {k_ref:g} x deviation, limited at 1 pu (provisional)</text>')
    items = []
    for c in cs:
        v = _m(c, "V_event") or c.test.params["v_target"]
        d = _m(c, "delta_Iq")
        p = c.test.params
        st = _status(c, {"iq_support_present", "iq_response", "k_factor", "delta_iq_required"})
        k = _m(c, "K_factor")
        tip = (f"{c.test.id} {c.det.category} {p['fault']} P0={p['p0']}|\u0394Iq {d:+.2f} pu at V {v:.2f} pu"
               + (f", K {k:.2f}" if k is not None else "") + (f" - {st}" if st else ""))
        dx = -5 if c.sig.platform == "EMT" else 5
        items.append((2 - ORDER.get(st, 2) if st else 0,
                      _marker(ax.X(v) + dx, ax.Y(d), CLS[st], c.sig.platform, tip,
                              c.test.id if st == "Non-compliance" else None)))
    o += [m for _, m in sorted(items, key=lambda z: z[0])]
    o.append("</svg>")
    return "".join(o)


# --------------------------------------------------------------------------- 3
def p_recovery_overlay(res, criteria) -> Optional[str]:
    pr = criteria["rules"]["p_recovery"]
    gate_t, gate_p = float(pr["within_s"]), float(pr["pct"]) / 100.0
    cs = [c for c in _vrt_cases(res) if c.det.times.get("tr") is not None and c.det.baseline.get("P", 0) > 0.05
          and c.sig.has("P") and not _tripped(c)]
    if not cs:
        return None
    W, H = 540, 330
    ax = Ax(W, H, -0.5, 3.0, 0, 1.2)
    o = [f'<svg class="ov" viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Active power recovery overlay">']
    o.append(ax.frame([-0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3], [0, 0.2, 0.4, 0.6, 0.8, 0.9, 1.0, 1.2],
                      "time from voltage recovery (s)", "P / P0"))
    o.append(f'<rect class="gate" x="{ax.X(gate_t):.1f}" y="{ax.Y(gate_p):.1f}" width="{ax.X(3.0) - ax.X(gate_t):.1f}" '
             f'height="{ax.Y(0) - ax.Y(gate_p):.1f}"/>')
    o.append(f'<line class="gateln" x1="{ax.X(gate_t):.1f}" x2="{ax.X(gate_t):.1f}" y1="{ax.mt}" y2="{ax.H - ax.mb}"/>'
             f'<line class="gateln" x1="{ax.ml}" x2="{ax.W - ax.mr}" y1="{ax.Y(gate_p):.1f}" y2="{ax.Y(gate_p):.1f}"/>'
             f'<text class="ann" x="{ax.X(gate_t) + 4:.1f}" y="{ax.Y(0.08):.1f}">still below {gate_p * 100:.0f}% after {gate_t:g} s</text>')
    order = sorted(cs, key=lambda c: ORDER.get(_status(c, {"p_recovery"}), 3), reverse=True)  # red drawn last
    for c in order:
        tr, p0 = c.det.times["tr"], c.det.baseline["P"]
        i0, i1 = np.searchsorted(c.sig.t, tr - 0.5), np.searchsorted(c.sig.t, tr + 3.0)
        t = c.sig.t[i0:i1] - tr
        y = c.sig.get("P")[i0:i1] / p0
        if t.size < 2:
            continue
        k = max(1, t.size // 180)
        t, y = t[::k], y[::k]
        pts = " ".join(f"{ax.X(a):.1f},{ax.Y(b):.1f}" for a, b in zip(t, y))
        st = _status(c, {"p_recovery"})
        rec = _m(c, "P_recovery_s")
        pp = c.test.params
        tip = (f"{c.test.id} {c.det.category} {pp['v_target']} pu {pp['fault']} P0={pp['p0']}|"
               f"P back to {gate_p * 100:.0f}% in {('%.2f s' % rec) if rec is not None else 'n/a'}" + (f" - {st}" if st else ""))
        o.append(f'<g class="trace" data-tip="{e(tip)}" tabindex="0"><polyline class="lnhit" points="{pts}"/>'
                 f'<polyline class="ln {CLS[st]}" points="{pts}"/></g>')
        if st == "Non-compliance":
            o.append(f'<text class="ptl" x="{ax.X(t[-1]) - 4:.1f}" y="{ax.Y(y[-1]) - 6:.1f}" text-anchor="end">{e(c.test.id)}</text>')
    o.append("</svg>")
    return "".join(o)


# --------------------------------------------------------------------------- 4
PARITY = [
    ("P_recovery_s", "P recovery (s)", "abs", 0.2),
    ("Iq_response_ms", "Iq response (ms)", "abs", 10.0),
    ("droop_pct", "Droop (%)", "rel", 0.10),
    ("dP_1s_pct", "IFR ΔP at 1 s (% Pmax)", "rel", 0.10),
    ("P_rated", "P at off-nominal V/f (pu)", "abs", 0.02),
]


def rms_emt_parity(res) -> Optional[str]:
    by = {c.name: c for c in res.cases}
    pairs = sorted({(r.rms_case, r.emt_case) for r in res.cmp_rows})
    if not pairs:
        return None
    panels = []
    for key, name, kind, tol in PARITY:
        pts = []
        for rn, en in pairs:
            a, b = _m(by[rn], key), _m(by[en], key)
            if a is not None and b is not None and math.isfinite(a) and math.isfinite(b):
                flag = [f for f in res.findings if f.rule.startswith("cmp") and f.case == rn]
                pts.append((b, a, by[rn].test.id, by[en].test.id, bool(flag)))
        if pts:
            panels.append((key, name, kind, tol, pts))
    if not panels:
        return None
    n = len(panels)
    PW, PH, gap = 260, 250, 16
    ncol = 1 if n == 1 else 2
    nrow = math.ceil(n / ncol)
    W = ncol * PW + (ncol - 1) * gap
    Ht = nrow * PH + (nrow - 1) * gap
    o = [f'<svg class="ov" viewBox="0 0 {W} {Ht}" width="100%" role="img" aria-label="RMS vs EMT parity">']
    for i, (key, name, kind, tol, pts) in enumerate(panels):
        vals = [v for p in pts for v in p[:2]]
        lo, hi = min(vals + [0]), max(vals)
        span = max(hi - lo, 1e-6)
        lo2, hi2 = lo - 0.1 * span, hi + 0.15 * span
        if key == "P_rated":
            lo2, hi2 = min(0.9, lo2), max(1.05, hi2)
        ax = Ax(PW, PH, lo2, hi2, lo2, hi2, ml=40, mr=8, mt=22, mb=32)
        o.append(f'<g transform="translate({(i % ncol) * (PW + gap)},{(i // ncol) * (PH + gap)})">')
        o.append(f'<text class="lab" x="{ax.ml}" y="13" style="font-weight:600">{e(name)}</text>')
        ticks = np.linspace(lo2, hi2, 4)
        fmt = "{:.0f}" if span >= 5 else ("{:.1f}" if span >= 0.5 else "{:.2f}")
        o.append(ax.frame(list(ticks), list(ticks), "EMT (PSCAD)", "RMS (PSS/E)", fmt, fmt))
        # tolerance band around y = x
        xs = np.linspace(lo2, hi2, 30)
        up = [(x, x + (tol if kind == "abs" else tol * abs(x))) for x in xs]
        dn = [(x, x - (tol if kind == "abs" else tol * abs(x))) for x in xs[::-1]]
        poly = " ".join(f"{ax.X(x):.1f},{ax.Y(y):.1f}" for x, y in up + dn)
        o.append(f'<polygon points="{poly}" style="fill:var(--track)"/>')
        o.append(f'<line class="ref" x1="{ax.X(lo2):.1f}" y1="{ax.Y(lo2):.1f}" x2="{ax.X(hi2):.1f}" y2="{ax.Y(hi2):.1f}"/>')
        for b, a, rid, eid, flag in pts:
            outside = abs(a - b) > (tol if kind == "abs" else tol * abs(b))
            cls = "near" if outside else "ok"
            tip = f"{rid} ↔ {eid}|RMS {a:.3g} vs EMT {b:.3g} ({name})" + (" - outside band" if outside else "")
            o.append(_marker(ax.X(b), ax.Y(a), cls, "EMT", tip, rid if outside else None))
        o.append("</g>")
    o.append("</svg>")
    tol_txt = "; ".join(f"{name.split(' (')[0]} ±{tol:g}{'' if kind == 'abs' else ' x value'}"
                        for key, name, kind, tol, _ in panels)
    return "".join(o) + f"<p class='note'>Grey band = agreement tolerance ({e(tol_txt)}). Above the line = RMS higher/slower.</p>"


# --------------------------------------------------------------------------- section
def section(res, criteria) -> str:
    leg_status = ("<span><i class='ok'></i>no finding</span><span><i class='obs' style='border-radius:50%'></i>Observation</span>"
                  "<span><i class='nc' style='border-radius:50%'></i>Non-compliance</span>")
    leg_shape = "<span><i class='ci'></i>EMT</span><span><i class='sq'></i>RMS</span>"
    out = []
    rq = criteria["rules"].get("delta_iq_required", {})
    env, iq = ride_through_envelope(res), iq_vs_voltage(res, rq.get("K", 2.0))
    if env or iq:
        out.append("<div class='row'>")
        if env:
            out.append("<div class='card'><h2>Ride-through envelope</h2><div class='d'>Every LVRT/HVRT test at its applied "
                       "voltage and duration. Curves through the CTUIL test points (LVRT 0.15/0.3, 0.5/1.65, 0.85/3.0 s; "
                       "HVRT 1.3/0.2, 1.2/2 s, 1.1 continuous).</div>"
                       f"<div class='legend'>{leg_status}<span><i class='x'>&#10006;</i>tripped</span>{leg_shape}</div>{env}</div>")
        if iq:
            out.append("<div class='card'><h2>Reactive current vs voltage</h2><div class='d'>&Delta;Iq injected (LVRT) or "
                       "absorbed (HVRT) against the voltage during the event. Points should follow the dashed reference "
                       f"and scale with dip depth.</div><div class='legend'>{leg_status}{leg_shape}</div>{iq}</div>")
        out.append("</div>")
    pro, par = p_recovery_overlay(res, criteria), rms_emt_parity(res)
    if pro:
        out.append("<div class='row'><div class='card'><h2>Active power recovery &mdash; all VRT tests</h2>"
                   "<div class='d'>P/P0 from the moment voltage recovers. A trace inside the shaded box has not "
                   "reached 90% within 1 s. Hover a trace for the test.</div>"
                   "<div class='legend'><span><i class='ok'></i>no finding</span><span><i class='nc'></i>Non-compliance</span></div>"
                   f"{pro}</div>")
        if par:
            out.append("<div class='card'><h2>RMS vs EMT parity</h2><div class='d'>Each paired test: RMS (PSS/E) value "
                       "against EMT (PSCAD) value. On the diagonal = models agree.</div>"
                       "<div class='legend'><span><i class='ok'></i>within band</span>"
                       f"<span><i class='obs' style='border-radius:50%'></i>outside band</span></div>{par}</div>")
        out.append("</div>")
    elif par:
        out.append("<div class='card'><h2>RMS vs EMT parity</h2>" + par + "</div>")
    return "".join(out)
