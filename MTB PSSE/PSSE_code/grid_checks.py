"""
grid_checks.py  -  NEW FILE (CTUIL customisation of MTB PSS/E)

Two independent functions about the GRID SIDE of the model:

    check_grid_model(setup)
        Called once from load_psse_model, right after the .sav is loaded.
        Only prints warnings (or stops, if you ask for it) when the Thevenin branch and the
        measurement branch of the Settings sheet are not what the tool assumes.

    apply_fault_at_poi(sim, case, eventType, eventData)
        Called from run_event_blocks instead of fault_type_analysis.
        Applies a 3-phase fault directly AT THE POI with the impedance that gives the wanted
        residual voltage, instead of building an extra bus and branch in the middle of the run.

Nothing here imports psspy: it is taken from `setup.psspy` / `sim.psspy`.
"""
from __future__ import annotations

from PSSE_code.helper_functions import calculate_R_X_grid, calculate_R_X_fault, psse_id

# Measurement line impedance above this (pu on system base) is reported as a problem:
# the tool assumes the P/Q measurement line has (almost) zero impedance.
MEAS_BRANCH_MAX_PU = 1e-3

# Options of psspy.dist_3phase_bus_fault. The FIRST TWO are the values the old code passed
# (fault_to_bus, 0, 3, Un, [0.0, 0.0]). I read the '3' as "impedance given in ohm" and the
# 'Un' as the base kV needed for ohm values. >>> TO CHECK in the PSS/E API manual of your
# version (DIST_3PHASE_BUS_FAULT) before the first run. <<<
FAULT_OPTION_1 = 0
FAULT_UNITS_OHM = 3


# =====================================================================================
# NEW FUNCTION  check_grid_model
#   PURPOSE    : warn early when the grid model is not set up the way MTB assumes.
#   WHAT IT FIXES: in the review the Thevenin impedance was written onto the SAME branch that is
#                used to measure P and Q (Settings sheet: both are 100 -> 40003 in the sample).
#                Then the "zero-impedance" measurement line carries the grid impedance and every
#                measured value includes the voltage drop of the grid.
#   CHECKS     : 1. Thevenin branch and measurement branch are not the same branch (from, to, id).
#                2. Impedance of the measurement branch is small.
#                3. Source impedance (ZSORCE) of the slack machine, if it can be read. If it is not
#                   zero it adds to the SCR you asked for, so SCR in the results would be wrong.
#   policy     : "warn" (default, only prints) or "stop" (raises ValueError when a check fails).
#                Read from config.ini key 'Grid check policy' if present.
#   API NOTE   : brndt2 / amachcmpl names are to be confirmed for your PSS/E version. If a call
#                fails, the check says so and carries on: it is advisory.
# =====================================================================================
def check_grid_model(setup, policy=None):
    ps = setup.plantSettings
    psspy = setup.psspy
    policy = (policy or getattr(setup.config, "grid_check_policy", "warn")).lower()
    problems = []

    thev = (ps.Grid_impedance_branch_from_bus, ps.Grid_impedance_branch_to_bus, int(ps.Grid_branch_circuit_id))
    meas = (ps.P_Q_meas_from_bus, ps.P_Q_meas_to_bus, int(ps.Meas_branch_circuit_id))

    # 1. same branch?
    same = (thev == meas) or (thev == (meas[1], meas[0], meas[2]))
    if same:
        problems.append(f"Thevenin branch {thev} is the same branch as the P/Q measurement branch {meas}: "
                        "the grid impedance would sit on the measurement line.")
    elif set(thev[:2]) == set(meas[:2]):
        print(f"[INFO] -- Thevenin branch and measurement branch join the same two buses {thev[:2]} with "
              f"different circuit ids ({thev[2]} and {meas[2]}). This is correct for parallel branches.")

    # 2. measurement branch impedance
    try:
        ierr, z = psspy.brndt2(meas[0], meas[1], psse_id(meas[2]), 'RXPU')
        if ierr == 0 and abs(z) > MEAS_BRANCH_MAX_PU:
            problems.append(f"Measurement branch {meas} has |Z| = {abs(z):.5f} pu, expected close to 0.")
    except Exception as e:
        print(f"[INFO] -- check_grid_model: could not read the measurement branch impedance ({e}).")

    # 3. slack machine source impedance
    try:
        ierr, types = psspy.abusint(-1, 1, ['TYPE'])
        ierr2, nums = psspy.abusint(-1, 1, ['NUMBER'])
        slack_buses = [n for n, t in zip(nums[0], types[0]) if t == 3]
        ierr3, mach_bus = psspy.amachint(-1, 4, ['NUMBER'])
        ierr4, zs = psspy.amachcmpl(-1, 4, ['ZSORCE'])
        for b, z in zip(mach_bus[0], zs[0]):
            if b in slack_buses and abs(z) > 1e-6:
                problems.append(f"Slack machine at bus {b} has source impedance ZSORCE = {z}: it adds to the "
                                "Thevenin impedance computed from SCR and X/R.")
    except Exception as e:
        print(f"[INFO] -- check_grid_model: could not read the slack machine impedance ({e}).")

    for p in problems:
        print(f"[WARNING] -- {p}")
    if problems and policy == "stop":
        raise ValueError("Grid model check failed (config 'Grid check policy' = stop):\n  " + "\n  ".join(problems))
    if not problems:
        print("[INFO] -- Grid model check passed.")
    return problems


# =====================================================================================
# NEW FUNCTION  apply_fault_at_poi
#   PURPOSE    : apply a 3-phase fault at the POI bus so that the residual voltage is the
#                value asked in the case (event X1, pu).
#   REPLACES   : sim.fault_type_analysis(...) at the call in run_event_blocks. Same arguments.
#   WHAT IT FIXES (old fault_type_analysis):
#                - it created bus 9 and a branch 'FaultImp' IN THE MIDDLE OF THE RUN
#                  (bus_data_3 / branch_data_3), i.e. it modified the network while the
#                  simulation was running, and it needed bus 9 to exist in the .sav;
#                - it took the Thevenin voltage from case.U0. When V_POI is used the real
#                  source voltage is case.E_thevenin (set by dispatch_with_poi_voltage).
#   HOW        : Zf = k x Zg,  k = Vres / (E - Vres)  (voltage divider between the grid
#                impedance Zg and the fault impedance Zf, same formula as before via
#                calculate_R_X_fault). Zf is converted from pu to ohm and given directly to
#                the fault-at-bus call: no new bus, no new branch.
#   OTHER FAULT TYPES: 1p, 2p, 2p-g are handed to the OLD fault_type_analysis, so nothing
#                that worked before stops working.
#   TO CHECK   : the arguments of dist_3phase_bus_fault (constants at the top of this file).
# =====================================================================================
def apply_fault_at_poi(sim, case, eventType, eventData):
    if (not sim.psse) or eventType != '3p fault':
        return sim.fault_type_analysis(case, eventType, eventData)

    ps = sim.plantSettings
    psspy = sim.psspy

    Rg, Xg, Zbase = calculate_R_X_grid(case.SCR0, case.XR0, ps)        # pu on S_base, Zbase in ohm
    E = getattr(case, "E_thevenin", None) or case.U0                    # actual source voltage
    poi_bus = ps.Volt_freq_meas_PoC_bus

    fault_t0 = eventData['time']
    fault_t1 = fault_t0 + eventData['x2']
    res_v = eventData['x1']                                             # residual voltage (pu), same use as before

    Rf, Xf = calculate_R_X_fault(Rg, Xg, res_v, eventType, E)           # pu on S_base
    Rf_ohm, Xf_ohm = Rf * Zbase, Xf * Zbase

    psspy.run(0, fault_t0, 100, 1, 0)                                   # run ahead to the fault start
    print(f"[INFO] -- 3p fault at POI bus {poi_bus}: Zf = {Rf_ohm:.4f} + j{Xf_ohm:.4f} ohm "
          f"(residual voltage {res_v} pu, E = {E:.4f} pu)")
    psspy.dist_3phase_bus_fault(poi_bus, FAULT_OPTION_1, FAULT_UNITS_OHM, ps.Un, [Rf_ohm, Xf_ohm])
    sim.run_psse_simulation(end_time=fault_t1)                          # same as the old function
