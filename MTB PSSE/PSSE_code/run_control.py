"""
run_control.py  -  NEW FILE (CTUIL customisation of MTB PSS/E)

    run_flat_period(sim, case, plantSettings)   runs the settle ("flat") period before the events start
"""
from __future__ import annotations


# =====================================================================================
# NEW FUNCTION  run_flat_period
#   PURPOSE    : actually RUN the simulation from t = 0 to t = 'PSSE flat time' before the first
#                event is applied.
#   WHERE      : execute_psse.main, after the output file is set (strt_2) and before run_event_blocks.
#   WHAT IT FIXES: the whole event schedule is already shifted by the flat time
#                (process_case_events adds it to every event time; run_event_blocks starts with
#                current_time = PSSE_flat_time), but nothing ever ran the interval 0 .. flat time.
#                The first event then started from the raw initial state, so the model was still
#                settling when the test began. Now the plant is settled first, and every event and
#                every PLB profile lines up with the time axis the plotter expects.
#   NOTHING ELSE CHANGES: Pref_change and the other event functions are untouched.
#   KEEP IN STEP: the flat time is used in TWO places that must hold the same number:
#                Settings sheet 'PSSE flat time'  -> this run and the event times, and
#                Plotter_code/config_plotter.ini 'psseflattime' -> the time axis offset in the plots.
#                If they differ the plots are shifted by the difference.
# =====================================================================================
def run_flat_period(sim, case, plantSettings):
    flat = plantSettings.PSSE_flat_time
    if flat <= 0:
        print("[INFO] -- PSSE flat time is 0: no settle period.")
        return
    print(f"[INFO] -- Running settle period 0 -> {flat} s "
          f"(plotter config 'psseflattime' must be {flat} too).")
    sim.run_psse_simulation(end_time=flat)

    # Log the active power at the POI at the end of the settle period (advisory, never stops the run).
    if sim.psse:
        try:
            ps = plantSettings
            ierr, s = sim.psspy.brnflo(ps.P_Q_meas_from_bus, ps.P_Q_meas_to_bus, str(ps.Meas_branch_circuit_id))
            if ierr == 0:
                print(f"[INFO] -- End of settle period: measurement line flow P = {s.real:.2f} MW, Q = {s.imag:.2f} MVAr "
                      f"(sign as seen from bus {ps.P_Q_meas_from_bus}).")
        except Exception as e:
            print(f"[INFO] -- Could not read the flow at the end of the settle period ({e}).")
