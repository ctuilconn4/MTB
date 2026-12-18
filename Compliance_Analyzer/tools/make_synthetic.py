"""
Generate SYNTHETIC PSS/E-style and PSCAD-style result files that mimic CTUIL
plant-level tests, with known, deliberately planted problems. Used to test
and demonstrate the analyzer. These are NOT real plant results.

    python tools/make_synthetic.py <out_folder>
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

QUANTUM = 500.0      # MW
VBASE = 400.0        # kV
SCR = 4.2
X = 1.0 / SCR        # grid reactance on plant base
XF = 0.03            # effective reactance seen during a POI fault
A = np.exp(2j * np.pi / 3)
RNG = np.random.default_rng(7)


def sim(T, dt, vsrc, freq=None, p0=1.0, q0=0.0, *, K=2.5, Kh=2.0, imax=1.1,
        iq_delay=0.008, iq_tau=0.006, rel_tau=0.03, rec_delay=0.05, rec_rate=2.5,
        f_flag=True, droop=0.04, db=0.03, f_delay=0.1, f_tau=0.25, pavail=1.0,
        pref=None, qref=None, qlim=(-0.4, 0.4), osc=None, trip_at=None, drift=0.0,
        id_fault_frac=0.6, fault_x=XF, v2src=None, k2=1.5):
    n = int(round(T / dt)) + 1
    t = np.arange(n) * dt
    out = {k: np.zeros(n) for k in ("V", "V2", "P", "Q", "Id", "Iq", "I2", "f", "Vsrc")}
    iq0 = q0
    iq, idc, p = iq0, p0, p0
    mode, t_frt, t_exit, t_clear = "normal", None, None, None
    pf_state = p0
    fprev_hist = []
    for k, tk in enumerate(t):
        vs = vsrc(tk)
        f = freq(tk) if freq else 50.0
        fprev_hist.append(f)
        xg = fault_x if vs < 0.88 else X
        v = max(0.02, vs + xg * (iq - iq0))
        # ---- FRT mode switching
        if mode == "normal" and (v < 0.9 or v > 1.1):
            mode, t_frt = ("lv" if v < 0.9 else "hv"), tk
        elif mode in ("lv", "hv") and 0.9 <= vs <= 1.1:
            mode, t_exit = "rec", tk
        # ---- reactive current
        if mode == "lv":
            tgt = iq0 + min(1.05, K * (0.9 - v))
        elif mode == "hv":
            tgt = iq0 - min(1.0, Kh * (v - 1.1) + 0.2)
        else:
            tgt = iq0 if qref is None else np.clip(qref(tk), *qlim) / max(v, 0.5)
        delay_ok = mode not in ("lv", "hv") or (tk - t_frt) >= iq_delay
        tau = iq_tau if mode in ("lv", "hv") else (rel_tau if mode == "rec" else 0.05)
        if delay_ok:
            iq += (tgt - iq) * min(1.0, dt / tau)
        # ---- active power
        if pref is not None:
            pset = pref(tk)
        else:
            pset = p0
        if f_flag and freq is not None:
            df = f - 50.0
            dfe = np.sign(df) * max(0.0, abs(df) - db)
            ptgt = np.clip(p0 - dfe / (50 * droop), 0.0, pavail)
            # delay
            j = max(0, k - int(round(f_delay / dt)))
            dfd = fprev_hist[j] - 50.0
            dfe_d = np.sign(dfd) * max(0.0, abs(dfd) - db)
            ptgt = np.clip(p0 - dfe_d / (50 * droop), 0.0, pavail)
            pf_state += (ptgt - pf_state) * min(1.0, dt / f_tau)
            pset = pf_state
        if mode == "lv":
            ilim = np.sqrt(max(0.0, imax ** 2 - iq ** 2))
            p_tgt = min(pset, v * ilim) * (id_fault_frac if v < 0.6 else 1.0)
            p += (p_tgt - p) * min(1.0, dt / 0.005)
        elif mode == "hv":
            p += (pset - p) * min(1.0, dt / 0.01)
        elif mode == "rec":
            if tk - t_exit >= rec_delay:
                p = min(pset, p + rec_rate * dt) if p < pset else pset
            if abs(iq - iq0) < 0.01 and abs(p - pset) < 0.002:
                mode = "normal"
                t_clear = t_exit
        else:
            tau_p = 1.0 if pref is not None else 0.02
            p += (pset - p) * min(1.0, dt / tau_p)
        if t_exit is not None and t_clear is None:
            t_clear = t_exit
        pp, qq = p, v * iq
        if osc and t_exit is not None:
            z, fo, amp = osc
            tau_o = tk - t_exit
            wn = 2 * np.pi * fo
            env = amp * np.exp(-z * wn * tau_o) * np.sin(wn * np.sqrt(max(1e-6, 1 - z * z)) * tau_o)
            pp += env
            qq -= 0.6 * env
        pp += drift * tk
        if trip_at is not None and tk >= trip_at:
            pp = qq = 0.0
            iq = iq0 = 0.0
        out["V"][k] = v
        out["Vsrc"][k] = vs
        out["P"][k], out["Q"][k] = pp, qq
        out["Iq"][k] = qq / v
        out["Id"][k] = pp / v
        out["f"][k] = f
        v2 = v2src(tk) if v2src else 0.0
        i2 = 0.0 if (trip_at is not None and tk >= trip_at) else min(0.4, k2 * v2)
        out["V2"][k] = max(0.0, v2 - X * i2 * 0.5)
        out["I2"][k] = i2
    return t, out


def step(t0, t1, base, level):
    return lambda t: level if t0 <= t < t1 else base


def noisy(x, s=2e-4):
    return x + RNG.normal(0, s, x.shape)


# ----------------------------------------------------------------- writers
def write_pscad_meters(path, t, o, with_seq=True, with_src=True):
    cols = ["time"]
    data = [t]
    if with_src:
        cols.append("Vsrc_pu"); data.append(o["Vsrc"])
    cols += ["Vpos_POI_pu"]; data += [noisy(o["V"])]
    if with_seq:
        cols += ["Vneg_POI_pu"]; data += [np.abs(noisy(o["V2"]))]
    cols += ["P_POI_MW", "Q_POI_MVAr", "Id_pu", "Iq_pu"]
    data += [noisy(o["P"]) * QUANTUM, noisy(o["Q"]) * QUANTUM, noisy(o["Id"]), noisy(o["Iq"])]
    if with_seq:
        cols += ["Ineg_pu"]; data += [np.abs(noisy(o["I2"]))]
    cols += ["F_src_Hz"]; data += [o["f"]]
    np.savetxt(path, np.column_stack(data), delimiter=",", header=",".join(cols), comments="", fmt="%.6g")


def write_pscad_abc(path, t, o, kind, vf):
    """three-phase instantaneous kV/kA; kind = 'LL' (b-c) or '1PH' (phase a raised)"""
    vpk = VBASE * np.sqrt(2 / 3)
    ipk = QUANTUM / (np.sqrt(3) * VBASE) * np.sqrt(2)
    # source sequence angles per event: positive real; V2 sign depends on fault type
    V1 = o["V"].astype(complex)
    sgn = 1.0 if kind == "LL" else 1.0
    V2 = sgn * o["V2"].astype(complex)
    V0 = np.zeros_like(V1)
    if kind == "1PH":
        V0 = o["V2"].astype(complex)          # Va = 1+2dv with V1=1+dv, V2=V0=dv/...
    Va = V1 + V2 + V0
    Vb = A ** 2 * V1 + A * V2 + V0
    Vc = A * V1 + A ** 2 * V2 + V0
    S1 = o["P"] + 1j * (o["Q"] - 0.0)
    I1 = np.conj(S1 / np.where(np.abs(V1) < 1e-3, 1e-3, V1))
    I2 = -1j * o["I2"] * np.where(o["V2"] > 1e-4, 1, 0)
    Ia, Ib, Ic = I1 + I2, A ** 2 * I1 + A * I2, A * I1 + A ** 2 * I2
    w = np.exp(1j * 2 * np.pi * 50 * t)
    cols = ["time", "Va_kV", "Vb_kV", "Vc_kV", "Ia_kA", "Ib_kA", "Ic_kA", "F_src_Hz"]
    data = [t] + [np.real(x * w) * vpk for x in (Va, Vb, Vc)] + [np.real(x * w) * ipk for x in (Ia, Ib, Ic)] + [o["f"]]
    np.savetxt(path, np.column_stack(data), delimiter=",", header=",".join(cols), comments="", fmt="%.6g")


def write_psse(path, t, o, title):
    cols = ["Time(s)", "VOLT 9999 [SRC 400.00]", "VOLT 4001 [POI 400.00]",
            "POWR 4001 TO 4002 '1' [POI]", "VARS 4001 TO 4002 '1' [POI]", "FREQ 9999 [SRC]"]
    data = [t, o["Vsrc"], o["V"], o["P"] * QUANTUM, o["Q"] * QUANTUM, o["f"] / 50.0 - 1.0]
    with open(path, "w") as fh:
        fh.write(f"PSS(R)E dynamic simulation channel output  {title}\n")
        fh.write(",".join(cols) + "\n")
        np.savetxt(fh, np.column_stack(data), delimiter=",", fmt="%.6g")


# ----------------------------------------------------------------- scenarios
def lv_src(target, i_k=2.5):
    """source dip that gives ~target at POI with fault-point reactance XF"""
    return max(0.0, target - XF * min(1.05, i_k * (0.9 - target)))


def main(out):
    os.makedirs(out, exist_ok=True)
    truth = {}
    E, R = 5e-4, 0.005

    def rec(name, **kw):
        truth[name] = kw

    # 1 EMT-25 LVRT 3ph 0.15/0.3 P1.0 - slow P recovery
    t, o = sim(5.0, E, step(1.5, 1.8, 1.0, lv_src(0.15)), p0=1.0, rec_rate=0.7, rec_delay=0.15)
    write_pscad_meters(f"{out}/emt_lvrt_3ph_015_p100.csv", t, o)
    rec("emt_lvrt_3ph_015_p100.csv", test="EMT-25", planted="P recovery ~1.3 s (slow)")
    # 2 EMT-24 LVRT 3ph 0.5/1.65 P0.94 (dispatch off)
    t, o = sim(6.0, E, step(1.5, 3.15, 1.0, lv_src(0.5)), p0=0.94)
    write_pscad_meters(f"{out}/emt_lvrt_3ph_050_p100.csv", t, o)
    rec("emt_lvrt_3ph_050_p100.csv", test="EMT-24", planted="pre-fault P 0.94 instead of 1.0")
    # 3 EMT-27 LVRT LL 0.5/1.65 P1.0 - three-phase waveforms, slow Iq
    vf = 0.5
    v1s, v2s = (1 + vf) / 2, (1 - vf) / 2
    t, o = sim(5.0, 1e-4, step(1.5, 3.15, 1.0, v1s - 0.04), p0=1.0, iq_delay=0.02, iq_tau=0.012,
               v2src=step(1.5, 3.15, 0.0, v2s), fault_x=0.08)
    write_pscad_abc(f"{out}/PSCAD_run_017_LL.csv", t, o, "LL", vf)
    rec("PSCAD_run_017_LL.csv", test="EMT-27", planted="Iq response ~48 ms (slow)")
    # 4 EMT-40 LVRT LG 0.15/0.3 P0.5 - meters without negative sequence channels
    t, o = sim(4.0, E, step(1.5, 1.8, 1.0, (0.15 + 2) / 3 - 0.02), p0=0.5,
               v2src=step(1.5, 1.8, 0.0, (1 - 0.15) / 3))
    write_pscad_meters(f"{out}/emt_case_LG_dip.csv", t, o, with_seq=False)
    rec("emt_case_LG_dip.csv", test="EMT-40", planted="V2/I2 channels missing")
    # 5 EMT-41 LVRT 3ph 0.85/3.0 P0.25 - poorly damped oscillation
    t, o = sim(8.0, E, step(1.5, 4.5, 1.0, lv_src(0.85)), p0=0.25, osc=(0.03, 2.5, 0.06))
    write_pscad_meters(f"{out}/emt_lvrt_3ph_085_p025.csv", t, o)
    rec("emt_lvrt_3ph_085_p025.csv", test="EMT-41", planted="post-fault oscillation zeta 0.03 @ 2.5 Hz")
    # 6 EMT-60 HVRT 3ph 1.3/0.2 P1.0
    t, o = sim(4.0, E, step(1.5, 1.7, 1.0, 1.44), p0=1.0)
    write_pscad_meters(f"{out}/emt_hvrt_3ph_130_p100.csv", t, o)
    rec("emt_hvrt_3ph_130_p100.csv", test="EMT-60", planted="none")
    # 7 EMT-63 HVRT 1ph 1.3/0.2 P1.0 - three-phase waveforms, trips
    dv = 0.3 / 3
    t, o = sim(3.5, 1e-4, step(1.5, 1.7, 1.0, 1.0 + dv + 0.02), p0=1.0, trip_at=1.62,
               v2src=step(1.5, 1.7, 0.0, dv), k2=0.0)
    write_pscad_abc(f"{out}/PSCAD_hv_1ph_13.csv", t, o, "1PH", 1.3)
    rec("PSCAD_hv_1ph_13.csv", test="EMT-63", planted="plant trips 120 ms into the over-voltage")
    # 8 EMT-62 HVRT 1.1 continuous P1.0
    t, o = sim(8.0, E, step(1.5, 99, 1.0, 1.15), p0=1.0)
    write_pscad_meters(f"{out}/emt_hvrt_110_cont.csv", t, o)
    rec("emt_hvrt_110_cont.csv", test="EMT-62", planted="none")
    # 9 EMT-52 FR 50.15 P1.0 droop 4% with deadband step
    fr = lambda t: 50.0 if t < 2 else (50.025 if t < 6 else 50.15)
    t, o = sim(40.0, 2e-3, lambda t: 1.0, freq=fr, p0=1.0)
    write_pscad_meters(f"{out}/emt_fr_over_p100.csv", t, o)
    rec("emt_fr_over_p100.csv", test="EMT-52", planted="none (droop 4%)")
    # 10 EMT-55 FR 49.85 P1.0 - no headroom
    fr = lambda t: 50.0 if t < 2 else (49.975 if t < 6 else 49.85)
    t, o = sim(40.0, 2e-3, lambda t: 1.0, freq=fr, p0=1.0)
    write_pscad_meters(f"{out}/emt_fr_under_p100.csv", t, o)
    rec("emt_fr_under_p100.csv", test="EMT-55", planted="none (no headroom expected)")
    # 11 EMT-58 IFR up
    t, o = sim(10.0, 2e-3, lambda t: 1.0, freq=step(2.0, 99, 50.0, 50.35), p0=0.9)
    write_pscad_meters(f"{out}/emt_ifr_up.csv", t, o)
    rec("emt_ifr_up.csv", test="EMT-58", planted="none")
    # 12 EMT-59 IFR down - too slow
    t, o = sim(10.0, 2e-3, lambda t: 1.0, freq=step(2.0, 99, 50.0, 49.65), p0=0.9, f_delay=0.2, f_tau=0.35)
    write_pscad_meters(f"{out}/emt_ifr_down.csv", t, o)
    rec("emt_ifr_down.csv", test="EMT-59", planted="dP at 1 s ~9% (<10%)")
    # 13 EMT-50 ramp up 8%/min
    pr = lambda t: 0.6 if t < 5 else min(0.8, 0.6 + 0.08 / 60 * (t - 5))
    t, o = sim(200.0, 0.01, lambda t: 1.0, pref=pr, p0=0.6)
    write_pscad_meters(f"{out}/emt_ramp_up.csv", t, o)
    rec("emt_ramp_up.csv", test="EMT-50", planted="none (8%/min)")
    # 14 EMT-17 frequency range 47.5
    t, o = sim(20.0, 2e-3, lambda t: 1.0, freq=lambda t: 50.0 if t < 2 else max(47.5, 50 - 1.0 * (t - 2)), p0=1.0, f_flag=False)
    write_pscad_meters(f"{out}/emt_frange_475.csv", t, o)
    rec("emt_frange_475.csv", test="EMT-17", planted="none")
    # 15 EMT-19 rated output 49.5 Hz, V 0.95, 0.95 lag - output drops
    t, o = sim(20.0, 2e-3, lambda t: 0.95, freq=step(2.0, 99, 50.0, 49.5), p0=1.0, q0=0.33 / 0.95, f_flag=False,
               pref=lambda t: 1.0 if t < 2.2 else 0.955)
    write_pscad_meters(f"{out}/emt_rated_495_095.csv", t, o)
    rec("emt_rated_495_095.csv", test="EMT-19", planted="P falls to 0.955 pu")
    # 16 EMT-13/15 Q capability at 0.95 - inductive shortfall
    qr = lambda t: 0.0 if t < 2 else (0.36 if t < 12 else (-0.29 if t < 22 else 0.0))
    t, o = sim(30.0, 2e-3, lambda t: 0.95, p0=1.0, qref=qr, qlim=(-0.29, 0.36))
    write_pscad_meters(f"{out}/emt_qcap_095.csv", t, o)
    rec("emt_qcap_095.csv", test="EMT-13 or EMT-15", planted="Q_min -0.29 pu (short of -0.329)")

    # 16b EMT-33 LVRT 3ph 0.5/1.65 P0=0.5 - FRT gain too low (K=0.8): delta Iq well below K=2 requirement
    t, o = sim(5.0, E, step(1.5, 3.15, 1.0, 0.5 - XF * 0.8 * 0.4), p0=0.5, K=0.8)
    write_pscad_meters(f"{out}/emt_lvrt_3ph_050_p050_lowK.csv", t, o)
    rec("emt_lvrt_3ph_050_p050_lowK.csv", test="EMT-33", planted="delta Iq ~40% of required (K=0.8 vs 2)")

    # ---------------- PSS/E
    # 17 RMS-15 pair of EMT-25 - recovers faster than EMT
    t, o = sim(5.0, R, step(1.5, 1.8, 1.0, lv_src(0.15)), p0=1.0, rec_rate=2.0)
    write_psse(f"{out}/psse_lvrt_t15.csv", t, o, "lvrt_t15.out")
    rec("psse_lvrt_t15.csv", test="RMS-15", planted="RMS P recovery much faster than EMT-25")
    # 18 RMS-14 pair of EMT-24
    t, o = sim(6.0, R, step(1.5, 3.15, 1.0, lv_src(0.5)), p0=1.0)
    write_psse(f"{out}/psse_lvrt_t14.csv", t, o, "lvrt_t14.out")
    rec("psse_lvrt_t14.csv", test="RMS-14", planted="none")
    # 19 RMS-32 HVRT 1.3/0.2 P1.0
    t, o = sim(4.0, R, step(1.5, 1.7, 1.0, 1.44), p0=1.0)
    write_psse(f"{out}/psse_hvrt_32.csv", t, o, "hvrt_32.out")
    rec("psse_hvrt_32.csv", test="RMS-32", planted="none")
    # 20 RMS-24 FR 50.15 P1.0 droop 7%
    fr = lambda t: 50.0 if t < 2 else (50.025 if t < 6 else 50.15)
    t, o = sim(40.0, R, lambda t: 1.0, freq=fr, p0=1.0, droop=0.07)
    write_psse(f"{out}/psse_fr_24.csv", t, o, "fr_24.out")
    rec("psse_fr_24.csv", test="RMS-24", planted="droop 7%")
    # 21 RMS-31 IFR down
    t, o = sim(10.0, R, lambda t: 1.0, freq=step(2.0, 99, 50.0, 49.65), p0=0.9, f_delay=0.05, f_tau=0.15)
    write_psse(f"{out}/psse_ifr_31.csv", t, o, "ifr_31.out")
    rec("psse_ifr_31.csv", test="RMS-31", planted="none")
    # 22 RMS-23 ramp down 15%/min
    pr = lambda t: 1.0 if t < 5 else max(0.8, 1.0 - 0.15 / 60 * (t - 5))
    t, o = sim(150.0, 0.01, lambda t: 1.0, pref=pr, p0=1.0)
    write_psse(f"{out}/psse_ramp_23.csv", t, o, "ramp_23.out")
    rec("psse_ramp_23.csv", test="RMS-23", planted="ramp 15%/min")
    # 23 RMS-7 frequency range 47.5
    t, o = sim(20.0, R, lambda t: 1.0, freq=lambda t: 50.0 if t < 2 else max(47.5, 50 - 1.0 * (t - 2)), p0=1.0, f_flag=False)
    write_psse(f"{out}/psse_frange_7.csv", t, o, "frange_7.out")
    rec("psse_frange_7.csv", test="RMS-7", planted="none")
    # 24 RMS-9 rated output
    t, o = sim(20.0, R, lambda t: 0.95, freq=step(2.0, 99, 50.0, 49.5), p0=1.0, q0=0.33 / 0.95, f_flag=False)
    write_psse(f"{out}/psse_rated_9.csv", t, o, "rated_9.out")
    rec("psse_rated_9.csv", test="RMS-9", planted="none")
    # 25 RMS-13 LVRT 0.85/3.0 P1.0 - not initialised (drifting)
    t, o = sim(7.0, R, step(2.0, 5.0, 1.0, lv_src(0.85)), p0=0.97, drift=0.012)
    write_psse(f"{out}/psse_lvrt_t13_drift.csv", t, o, "lvrt_t13.out")
    rec("psse_lvrt_t13_drift.csv", test="RMS-13", planted="P drifting 0.012 pu/s (not initialised)")
    # 26 RMS-3 Q capability 1.05, SVG in
    qr = lambda t: 0.0 if t < 2 else (0.34 if t < 12 else (-0.34 if t < 22 else 0.0))
    t, o = sim(30.0, R, lambda t: 1.05, p0=1.0, qref=qr, qlim=(-0.34, 0.34))
    write_psse(f"{out}/psse_qcap_svg_on_105.csv", t, o, "qcap_3.out")
    rec("psse_qcap_svg_on_105.csv", test="RMS-3", planted="none")
    # 27 mislabelled: file says T16 (0.85/3.0 P0.5) but run is 0.5/1.65 P0.5 (RMS-17)
    t, o = sim(6.0, R, step(1.5, 3.15, 1.0, lv_src(0.5)), p0=0.5)
    write_psse(f"{out}/psse_T16_lvrt.csv", t, o, "lvrt_T16.out")
    rec("psse_T16_lvrt.csv", test="RMS-17", planted="file name says test 16, signals are test 17")

    project = {"project_name": "SYNTHETIC DEMO - 500 MW Solar (not a real plant)",
               "connectivity_quantum_mw": QUANTUM, "vbase_kv": VBASE, "f_nom_hz": 50.0,
               "scr_actual": SCR, "plant_type": "Solar"}
    with open(os.path.join(out, "..", "project_demo.json"), "w") as fh:
        json.dump(project, fh, indent=2)
    with open(os.path.join(out, "..", "synthetic_truth.json"), "w") as fh:
        json.dump(truth, fh, indent=2)
    print(f"wrote {len(truth)} files to {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo/results")
