"""
Rules engine: turns metrics into findings.

Labels: "Non-compliance", "Observation", "Data issue". Nothing is ever labelled
as compliant; a metric without a finding is simply reported.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional

from .catalogue import Test

LIKELY_CAUSE = {
    "ride_through": "Plant tripped: check inverter/plant protection (UV/OV, frequency, ROCOF, DC-link) against the CEA ride-through envelope",
    "current_blocking": "Inverter blocking / momentary cessation at low voltage: check blocking threshold and FRT mode",
    "lvrt_current_retention": "LVRT current retention: check reactive-current priority, inverter current limits and plant-controller coordination",
    "iq_response": "Slow reactive current: FRT detection delay, Iq gain, current-controller or PLL bandwidth, PPC-to-inverter FRT handover",
    "iq_support_present": "No reactive current support: FRT reactive current mode disabled, K set to zero, or wrong Q priority",
    "k_factor": "FRT reactive current gain (K) set lower than required",
    "delta_iq_required": "Reactive current too small for the voltage deviation: FRT K-gain, current limit / priority (Iq first), "
                         "voltage measurement point and filtering in the FRT controller",
    "p_recovery": "Slow active power recovery: post-fault P ramp limit, current-limit/priority release, PPC freeze/unfreeze logic",
    "p_held_hvrt": "Active power curtailed during HVRT: check current priority / limits in HVRT mode",
    "damping": "Poorly damped response: weak-grid interaction at the SCR used; PLL / voltage-control / PPC gains",
    "undamped": "Sustained or growing oscillation: controller instability at the SCR used; check PLL and PPC voltage-loop tuning",
    "final_deviation": "PPC does not restore the pre-event set-point: check PPC freeze/reset after FRT",
    "post_fault_overvoltage": "Reactive current not released quickly after clearance (see Iq release time)",
    "frange_p_constant": "P changes with the PPC frequency flag off: inverter-level frequency response still active",
    "rated_output": "Output reduced at off-nominal V/f: inverter current/apparent-power limit at 0.95 pu, derating, Q priority",
    "rated_pf": "Power-factor control accuracy at off-nominal V/f",
    "ramp_rate": "Ramp-rate limiter missing or set above 10%/min in the PPC",
    "ramp_setpoint": "PPC active power control does not reach the set-point",
    "ramp_overshoot": "PPC active power loop tuning (overshoot)",
    "fr_droop": "Droop setting outside 3-6% or dead band handled differently",
    "fr_deadband": "Plant responds inside the dead band: dead band not implemented",
    "fr_settling": "Slow PPC frequency loop",
    "ifr": "Immediate frequency response too slow: PPC frequency loop delay / ramp limits; consider inverter-level fast response",
    "qcap": "Insufficient reactive capability at POI: inverter PQ capability at site temperature, transformer/cable losses, SVG sizing",
    "data_init_drift": "Model not initialised to steady state before the event (run longer flat start / check initial conditions)",
    "data_dispatch": "Pre-event dispatch differs from the CTUIL test specification",
    "data_applied_v": "Applied disturbance differs from the CTUIL test specification (fault impedance / timing)",
    "data_applied_f": "Applied frequency differs from the CTUIL test specification",
    "data_channels": "Required channel(s) not exported",
    "data_identification": "Test could not be identified reliably from the signals",
    "data_quantum": "Plant exports more than the connectivity quantum at POI (CTUIL list K.1)",
    "cmp_window": "RMS (PSS/E) and EMT (PSCAD) models respond differently: re-tune the generic RMS model against the EMT/OEM model",
    "cmp_timing": "RMS and EMT recovery/response timing differ: re-tune RMS model FRT/recovery parameters",
}


@dataclass
class Finding:
    case: str
    test_id: str
    category: str
    rule: str
    metric: str
    window: str
    value: float
    limit: str
    label: str
    severity: float
    criticality: float
    clause: str
    message: str
    provisional: bool = False


def _sev_upper(v, lim):
    return max(0.0, (v - lim) / abs(lim)) if lim else 1.0


def _sev_lower(v, lim):
    return max(0.0, (lim - v) / abs(lim)) if lim else 1.0


class RuleContext:
    def __init__(self, case_name, test: Optional[Test], category, metrics: Dict, criteria: dict):
        self.case = case_name
        self.test = test
        self.category = category
        self.m = metrics
        self.rules = criteria["rules"]
        self.out: List[Finding] = []
        self.checks: List[dict] = []        # every limit check, breached or not (dashboard margins)

    def check(self, rule, metric, value, lim, kind, unit=""):
        """record a limit check. utilisation u = value/limit (upper), limit/value (lower);
        u > 1 means the limit is breached."""
        r = self.rules.get(rule, {})
        if r.get("enabled", True) is False or value is None:
            return
        try:
            v = float(value)
        except (TypeError, ValueError):
            return
        if math.isnan(v):
            return
        if kind == "upper":
            u = v / lim if lim else float("inf")
        elif kind == "lower":
            u = lim / v if v > 0 else float("inf")
        else:                                   # band (lo, hi)
            lo, hi = lim
            u = max(v / hi, lo / v if v > 0 else float("inf"))
        self.checks.append(dict(case=self.case, test=self.test.id if self.test else "-",
                                category=self.category or "-", rule=rule, metric=metric, value=v,
                                limit=lim, kind=kind, unit=unit, util=u,
                                provisional=bool(r.get("provisional"))))

    def val(self, name):
        x = self.m.get(name)
        return None if x is None else x.value

    def note(self, name):
        x = self.m.get(name)
        return "" if x is None else x.note

    def add(self, rule, metric, value, limit, severity, message, label=None, window=None):
        r = self.rules[rule]
        if r.get("enabled", True) is False:
            return
        lab = label or r["label"]
        w = r.get("weight", 3)
        sev = 1.0 if severity is None or (isinstance(severity, float) and math.isnan(severity)) else severity
        mm = self.m.get(metric)
        win = window or (mm.window if mm else "-")
        if lab == "Observation" and r["label"] == "Non-compliance":
            w = max(1, w // 2)   # near-limit observation of a hard rule
        self.out.append(Finding(
            self.case, self.test.id if self.test else "-", self.category or "-", rule, metric, win,
            float("nan") if value is None else float(value), limit, lab, round(sev, 3),
            round(w * (1 + min(sev, 2.0)), 2), r.get("clause", ""), message, bool(r.get("provisional"))))

    # generic checks -------------------------------------------------------
    def upper(self, rule, metric, lim, unit, what, margin_frac=None):
        v = self.val(metric)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return
        self.check(rule, metric, v, lim, "upper", unit)
        if v > lim:
            self.add(rule, metric, v, f"<= {lim:g} {unit}", _sev_upper(v, lim),
                     f"{what}: {v:.3g} {unit} exceeds {lim:g} {unit}")
        elif margin_frac and v > lim * (1 - margin_frac):
            self.add(rule, metric, v, f"<= {lim:g} {unit}", 0.0,
                     f"{what}: {v:.3g} {unit} is within {margin_frac*100:.0f}% of the {lim:g} {unit} limit",
                     label="Observation")

    def lower(self, rule, metric, lim, unit, what, margin_frac=None):
        v = self.val(metric)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return
        self.check(rule, metric, v, lim, "lower", unit)
        if v < lim:
            self.add(rule, metric, v, f">= {lim:g} {unit}", _sev_lower(v, lim),
                     f"{what}: {v:.3g} {unit} is below {lim:g} {unit}")
        elif margin_frac and v < lim * (1 + margin_frac):
            self.add(rule, metric, v, f">= {lim:g} {unit}", 0.0,
                     f"{what}: {v:.3g} {unit} is within {margin_frac*100:.0f}% of the {lim:g} {unit} limit",
                     label="Observation")


def evaluate(case_name, test: Optional[Test], det, metrics: Dict, criteria: dict, sig,
             checks: Optional[List[dict]] = None) -> List[Finding]:
    cx = RuleContext(case_name, test, det.category, metrics, criteria)
    if checks is not None:
        cx.checks = checks
    R = cx.rules

    # ---------------- identification / data
    if det.category is None:
        cx.add("data_identification", "-", None, "event detectable", 1.0,
               "No disturbance detected - the test cannot be assessed", window="whole run")
        return cx.out
    if det.match is None or det.match.test is None:
        cx.add("data_identification", "-", None, "match in CTUIL list", 1.0,
               f"Detected a {det.category} event but no matching CTUIL test", window="whole run")
    elif det.match.confidence == "low":
        cx.add("data_identification", "-", det.match.distance, "confidence >= medium", 1.0,
               f"Test identified as {det.match.test.id} with low confidence. {det.match.note}", window="whole run")
    for f in det.flags:
        cx.add("data_identification", "-", None, "-", 0.5, f, window="whole run")

    r = R["data_init_drift"]
    for k, tol in (("P", r["tol_p"]), ("Q", r["tol_q"]), ("V", r["tol_v"])):
        v = cx.val(f"init_drift_{k}")
        if v is not None and v > tol:
            cx.add("data_init_drift", f"init_drift_{k}", v, f"<= {tol:g} pu", _sev_upper(v, tol),
                   f"{k} not steady before the event (range {v:.4f} pu)")

    p = test.params if test else {}
    if p.get("p0") is not None and cx.val("P0") is not None:
        d = cx.val("P0") - p["p0"]
        if abs(d) > R["data_dispatch"]["tol_pu"]:
            cx.add("data_dispatch", "P0", cx.val("P0"), f"{p['p0']} +/- {R['data_dispatch']['tol_pu']} pu",
                   abs(d) / max(p["p0"], 0.1), f"Pre-event P {cx.val('P0'):.3f} pu vs specified {p['p0']} pu")

    if det.category in ("LVRT", "HVRT") and test:
        ve = cx.val("V_event")
        if ve is not None and abs(ve - p["v_target"]) > R["data_applied_v"]["tol_pu"]:
            cx.add("data_applied_v", "V_event", ve, f"{p['v_target']} pu", abs(ve - p["v_target"]) / p["v_target"],
                   f"Applied voltage {ve:.3f} pu vs target {p['v_target']} pu")
        dur = cx.val("event_duration")
        if p["duration"] is not None and dur is not None and not math.isnan(dur):
            tol = max(R["data_applied_v"]["tol_dur_min_s"], R["data_applied_v"]["tol_dur_frac"] * p["duration"])
            if abs(dur - p["duration"]) > tol:
                cx.add("data_applied_v", "event_duration", dur, f"{p['duration']} s +/- {tol:.2f}",
                       abs(dur - p["duration"]) / p["duration"],
                       f"Disturbance lasted {dur:.3f} s vs {p['duration']} s specified")
        if p["duration"] is None and not det.features.get("continuous"):
            cx.add("data_applied_v", "event_duration", dur, "continuous", 1.0,
                   "Continuous over-voltage test but the voltage returned before the end of the run")
    if det.category in ("FR", "IFR", "FRANGE", "RATED") and test:
        fa = cx.val("f_applied")
        if det.category == "IFR":
            if fa is not None and abs(fa - 50.0) <= R["ifr"]["min_df_hz"]:
                cx.add("data_applied_f", "f_applied", fa, "|df| > 0.3 Hz", 1.0,
                       f"Frequency step {fa - 50:+.3f} Hz does not exceed 0.3 Hz")
        elif fa is not None and abs(fa - p["f_target"]) > R["data_applied_f"]["tol_hz"]:
            cx.add("data_applied_f", "f_applied", fa, f"{p['f_target']} Hz", abs(fa - p["f_target"]),
                   f"Applied frequency {fa:.3f} Hz vs {p['f_target']} Hz specified")

    # channels
    need = {"LVRT": ["V", "P", "Q"], "HVRT": ["V", "P", "Q"], "FR": ["P"], "IFR": ["P"],
            "FRANGE": ["P"], "RATED": ["P", "Q", "V"], "RAMP": ["P"], "QCAP": ["Q", "V"]}[det.category]
    if det.category in ("FR", "IFR", "FRANGE", "RATED") and not (sig.has("f") or sig.has("fsrc")):
        need.append("f")
    missing = [k for k in need if not sig.has(k)]
    if test and test.params.get("fault") in ("LL", "LG", "1PH"):
        missing += [k for k in ("V2", "I2") if not sig.has(k)]
    if missing:
        cx.add("data_channels", "-", None, "present", 1.0,
               f"Missing channel(s): {', '.join(missing)}"
               + (" (negative-sequence quantities required for unbalanced cases, CTUIL list K.16)"
                  if any(k in missing for k in ("V2", "I2")) else ""), window="whole run")

    lim = 1.0 + R["data_quantum"]["tol_pu"]
    v = cx.val("P_max_steady")
    if v is not None and v > lim:
        cx.add("data_quantum", "P_max_steady", v, "<= 1.0 pu (quantum)", _sev_upper(v, 1.0),
               f"Steady P at POI {v:.3f} pu exceeds the connectivity quantum")

    # ---------------- ride-through (all time-domain tests)
    if cx.val("trip_detected") == 1:
        cx.add("ride_through", "trip_detected", 1, "no trip", 1.0,
               f"Plant tripped / ceased output at t = {cx.val('t_trip'):.3f} s")
        return cx.out   # downstream metrics meaningless after a trip

    c = det.category
    if c in ("LVRT", "HVRT"):
        cx.upper("current_blocking", "blocking_ms", R["current_blocking"]["max_ms"], "ms",
                 "Current blocked during the event")
        diq = cx.val("delta_Iq")
        dv_ok = (abs(det.baseline.get("V", 1.0) - (cx.val("V_min") if c == "LVRT" else cx.val("V_max")) or 0) > 0.05)
        none_found = False
        if diq is not None and dv_ok:
            mn = R["iq_support_present"]["min_delta_iq_pu"]
            if c == "LVRT" and diq < mn:
                none_found = True
                cx.add("iq_support_present", "delta_Iq", diq, f">= {mn} pu (injection)", 1.0,
                       f"No reactive current injection during the dip (delta Iq = {diq:+.3f} pu)")
            if c == "HVRT" and diq > -mn:
                none_found = True
                cx.add("iq_support_present", "delta_Iq", diq, f"<= -{mn} pu (absorption)", 1.0,
                       f"No reactive current absorption during the over-voltage (delta Iq = {diq:+.3f} pu)")
        # delta Iq against the required K x voltage deviation
        req = cx.val("delta_Iq_required")
        rq = R.get("delta_iq_required")
        if rq and diq is not None and req is not None and abs(req) > 0.01 and not none_found:
            need = abs(req)
            got = diq if c == "LVRT" else -diq
            cx.check("delta_iq_required", "delta_Iq", max(got, 1e-4), need, "lower", "pu")
            word = "injection" if c == "LVRT" else "absorption"
            lim = f"{'>=' if c == 'LVRT' else '<='} {req:+.3f} pu"
            if got < need * (1 - rq["tol_frac"]):
                cx.add("delta_iq_required", "delta_Iq", diq, lim, _sev_lower(got, need),
                       f"Reactive current {word} {diq:+.3f} pu is {got / need * 100:.0f}% of the required "
                       f"{req:+.3f} pu (K={rq['K']:g})")
            elif need < rq["i_max_pu"] - 1e-6 and got < need * (1 + rq.get("margin_frac", 0)):
                # (no near-limit observation when the requirement is capped at rated current)
                cx.add("delta_iq_required", "delta_Iq", diq, lim, 0.0,
                       f"Reactive current {word} {diq:+.3f} pu is close to the required {req:+.3f} pu "
                       f"({got / need * 100:.0f}%, K={rq['K']:g})", label="Observation")
        rr = R["iq_response"]
        if cx.val("Iq_response_ms") is not None:
            v = cx.val("Iq_response_ms")
            if isinstance(v, float) and math.isnan(v):
                cx.add("iq_response", "Iq_response_ms", v, f"<= {rr['max_ms']} ms", 1.0,
                       "Iq never reached 90% of its fault value")
            else:
                cx.upper("iq_response", "Iq_response_ms", rr["max_ms"], "ms", "Iq response time",
                         rr.get("margin_frac"))
        if c == "LVRT":
            cx.lower("k_factor", "K_factor", R["k_factor"]["min"], "", "Reactive current gain K")
            p_pct = cx.val("P_during_pct")
            min_i_pct = cx.val("I_total_min_pct")
            current_rule = R.get("lvrt_current_retention", {})
            trigger = float(current_rule.get("p_reduction_trigger_pct", 98.0))
            if ("lvrt_current_retention" in R and current_rule.get("enabled", True)
                    and p_pct is not None and p_pct < trigger and min_i_pct is not None):
                floor = float(current_rule.get("min_pct", 95.0))
                cx.check("lvrt_current_retention", "I_total_min_pct", min_i_pct, floor, "lower", "%")
                if min_i_pct < floor:
                    note = cx.note("I_total_min_pct")
                    basis = f" Measurement basis: {note}" if note else ""
                    cx.add("lvrt_current_retention", "I_total_min_pct", min_i_pct, f">= {floor:g} %",
                           _sev_lower(min_i_pct, floor),
                           f"Apparent-current retention during LVRT is {min_i_pct:.1f}% of pre-fault, "
                           f"below the configured {floor:g}% floor.{basis}")
        if c == "HVRT":
            cx.lower("p_held_hvrt", "P_during_pct", 100 * R["p_held_hvrt"]["min_frac"], "%",
                     "Active power during HVRT")
            if det.features.get("continuous"):
                v = cx.val("PQ_drift_last5s")
                if v is not None and v > 0.02:
                    cx.add("final_deviation", "PQ_drift_last5s", v, "<= 0.02 pu", _sev_upper(v, 0.02),
                           f"P/Q still drifting at the end of the continuous over-voltage ({v:.3f} pu)")
        pr = R["p_recovery"]
        v = cx.val("P_recovery_s")
        if v is not None:
            if math.isinf(v):
                cx.add("p_recovery", "P_recovery_s", v, f"<= {pr['within_s']} s", 2.0,
                       f"P never recovered to {pr['pct']}% of pre-fault value")
            else:
                cx.upper("p_recovery", "P_recovery_s", pr["within_s"], "s",
                         f"P recovery to {pr['pct']}% after voltage recovery", pr.get("margin_frac"))
        cx.upper("post_fault_overvoltage", "V_post_max", R["post_fault_overvoltage"]["max_pu"], "pu",
                 "Post-clearance POI voltage")

    if c in ("LVRT", "HVRT"):
        z = cx.val("damping_ratio_P")
        amp = cx.val("osc_amp_end_P")
        has_z = z is not None and not math.isnan(z)
        if has_z:
            cx.check("damping", "damping_ratio_P", max(z, 1e-4), R["damping"]["min_zeta"], "lower")
        if (has_z and z < 0.01) or (not has_z and amp is not None and amp > 0.02):
            cx.add("undamped", "damping_ratio_P" if has_z else "osc_amp_end_P", z if has_z else amp,
                   "zeta >= 0.01 and decaying", 1.5,
                   f"Sustained/growing oscillation after the event (ζ = {z if z is not None else float('nan'):.3f}, "
                   f"{cx.val('osc_freq_P') or float('nan'):.2f} Hz, end p-p {amp:.3f} pu)")
        elif has_z and z < R["damping"]["min_zeta"]:
            cx.add("damping", "damping_ratio_P", z, f">= {R['damping']['min_zeta']}",
                   _sev_lower(z, R["damping"]["min_zeta"]),
                   f"Poorly damped post-event oscillation: ζ = {z:.3f} at {cx.val('osc_freq_P'):.2f} Hz")
        v = cx.val("P_final_dev")
        if v is not None and abs(v) > R["final_deviation"]["tol_pu"]:
            cx.add("final_deviation", "P_final_dev", v, f"|dP| <= {R['final_deviation']['tol_pu']} pu",
                   abs(v) / 0.03, f"P settles {v:+.3f} pu away from its pre-event value")

    elif c == "FRANGE":
        cx.upper("frange_p_constant", "P_dev_max", R["frange_p_constant"]["tol_pu"], "pu",
                 "P change with frequency flag off")
    elif c == "RATED":
        cx.lower("rated_output", "P_rated", R["rated_output"]["min_pu"], "pu", "Output at off-nominal V/f")
        v = cx.val("pf_achieved")
        if v is not None and abs(v - R["rated_pf"]["target"]) > R["rated_pf"]["tol"]:
            cx.add("rated_pf", "pf_achieved", v, f"{R['rated_pf']['target']} +/- {R['rated_pf']['tol']}",
                   abs(v - 0.95) / 0.95, f"Power factor {v:.3f} vs 0.95 specified")
    elif c == "RAMP":
        cx.upper("ramp_rate", "ramp_rate_pct_min", R["ramp_rate"]["max_pct_per_min"], "%/min", "Ramp rate")
        cx.upper("ramp_overshoot", "ramp_overshoot_pct", R["ramp_overshoot"]["max_pct"], "%", "Ramp overshoot")
        v = cx.val("ramp_setpoint_err")
        if v is not None and abs(v) > R["ramp_setpoint"]["tol_pu"]:
            cx.add("ramp_setpoint", "ramp_setpoint_err", v, f"+/- {R['ramp_setpoint']['tol_pu']} pu",
                   abs(v) / 0.02, f"Final P differs from set-point by {v:+.3f} pu")
    elif c == "FR":
        fr = R["fr_droop"]
        v = cx.val("droop_pct")
        note = cx.note("droop_pct")
        if v is not None and not math.isnan(v):
            cx.check("fr_droop", "droop_pct", v, (fr["min_pct"], fr["max_pct"]), "band", "%")
            if v < fr["min_pct"]:
                cx.add("fr_droop", "droop_pct", v, f"{fr['min_pct']}-{fr['max_pct']} %", _sev_lower(v, fr["min_pct"]),
                       f"Droop {v:.2f}% is below {fr['min_pct']}% (over-responsive)")
            elif v > fr["max_pct"]:
                cx.add("fr_droop", "droop_pct", v, f"{fr['min_pct']}-{fr['max_pct']} %", _sev_upper(v, fr["max_pct"]),
                       f"Droop {v:.2f}% is above {fr['max_pct']}% (under-responsive)")
        elif note and "headroom" not in note:
            cx.add("fr_droop", "droop_pct", v, f"{fr['min_pct']}-{fr['max_pct']} %", 1.5,
                   f"Frequency response: {note}")
        v = cx.val("dP_deadband")
        if v is not None and abs(v) > R["fr_deadband"]["max_dp_pu"]:
            cx.add("fr_deadband", "dP_deadband", v, f"|dP| <= {R['fr_deadband']['max_dp_pu']} pu",
                   abs(v) / 0.01, f"P responds inside the dead band (dP = {v:+.3f} pu)")
        cx.upper("fr_settling", "fr_settling_s", R["fr_settling"]["max_s"], "s", "Frequency response settling")
    elif c == "IFR":
        ir = R["ifr"]
        v, hr = cx.val("dP_1s_pct"), cx.val("headroom_pu")
        if (v is not None and hr is not None and v < ir["min_pct"] and hr * 100 <= ir["min_pct"] + 0.5
                and v >= 0.98 * hr * 100):
            cx.check("ifr", "dP_1s_pct", v, ir["min_pct"], "lower", "% Pmax")
            cx.add("ifr", "dP_1s_pct", v, f">= {ir['min_pct']:g} % Pmax", 0.0,
                   f"Reached {v:.2f}% of Pmax = {v / (hr * 100) * 100:.0f}% of the available headroom "
                   f"({hr * 100:.1f}%); the test dispatch leaves no margin above 10%", label="Observation")
        else:
            cx.lower("ifr", "dP_1s_pct", ir["min_pct"], "% Pmax", "Active power change 1 s after the step",
                     ir.get("margin_frac"))
    elif c == "QCAP":
        req = cx.val("Q_required")
        qmax, qmin = cx.val("Q_max"), cx.val("Q_min")
        if req is not None:
            if qmax is not None:
                cx.check("qcap", "Q_max", qmax, req, "lower", "pu")
            if qmin is not None:
                cx.check("qcap", "Q_min", -qmin, req, "lower", "pu")
            if qmax is not None and qmax < req:
                cx.add("qcap", "Q_max", qmax, f">= +{req:.3f} pu", _sev_lower(qmax, req),
                       f"Capacitive capability {qmax:.3f} pu below required {req:.3f} pu (0.95 pf)")
            if qmin is not None and qmin > -req:
                cx.add("qcap", "Q_min", qmin, f"<= -{req:.3f} pu", _sev_lower(-qmin, req),
                       f"Inductive capability {qmin:.3f} pu short of required -{req:.3f} pu (0.95 pf)")
    return cx.out
