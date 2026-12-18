"""
debug_grid_checks.py  -  isolated test bench for PSSE_code/grid_checks.py

Covers:
    check_grid_model(setup, policy=None)
    apply_fault_at_poi(sim, case, eventType, eventData)

HOW TO USE -- see Debug_tools/README.md and the docstring of _debug_common.py for the full
explanation. In short: edit SAMPLE_* below to the scenario you want (or values captured from
a real run), then run:   python Debug_tools/debug_grid_checks.py
"""
from __future__ import annotations

from _debug_common import section, kv, make_case, make_plant_settings, make_config, make_mock
from PSSE_code.grid_checks import check_grid_model, apply_fault_at_poi

# =========================================================================================
# SAMPLE PARAMETERS -- edit these.
# =========================================================================================
SAMPLE_CASE = dict(
    rank=5, Name='Case_5_3p_fault', U0=1.0, SCR0=5.0, XR0=10.0, E_thevenin=None,
    Events=[('3p fault', {})],           # only the TYPE matters for this file's checks
)

SAMPLE_FAULT_EVENT = dict(
    eventType='3p fault',
    eventData=dict(time=2.0, x1=0.10, x2=0.15),   # time=start (s), x1=residual voltage (pu), x2=duration (s)
)

# The plant settings below reproduce the review-flagged issue ON PURPOSE (Thevenin branch ==
# measurement branch), so check_grid_model's WARNING path is what you see by default. Pass
# GOOD_SETTINGS (further down) instead to see the "passed" case.
SAMPLE_PLANT_OVERRIDES = {}   # {} = use _debug_common's default (the flagged, "same branch" case)

# A plant settings override that separates the two branches -- the "healthy" case.
GOOD_SETTINGS_OVERRIDES = dict(
    Grid_impedance_branch_from_bus=100, Grid_impedance_branch_to_bus=101, Grid_branch_circuit_id=1,
    P_Q_meas_from_bus=100, P_Q_meas_to_bus=40003, Meas_branch_circuit_id=1,
)


def _env(plant_overrides=None, **psspy_kwargs):
    return make_mock(plant_overrides=plant_overrides, **psspy_kwargs)


# =====================================================================================
def debug_check_grid_model_flagged():
    section("check_grid_model(setup)  -- Thevenin branch == measurement branch (the flagged issue)")
    env = _env(plant_overrides=SAMPLE_PLANT_OVERRIDES)
    problems = check_grid_model(env['setup'])
    kv(problems_returned=problems)
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified):
    #   [WARNING] -- Thevenin branch (100, 40003, 1) is the same branch as the P/Q measurement
    #                branch (100, 40003, 1): the grid impedance would sit on the measurement line.
    #   problems_returned = ['Thevenin branch (100, 40003, 1) is the same branch as the P/Q ...']


# =====================================================================================
def debug_check_grid_model_healthy():
    section("check_grid_model(setup)  -- Thevenin branch and measurement branch separated")
    env = _env(plant_overrides=GOOD_SETTINGS_OVERRIDES)
    problems = check_grid_model(env['setup'])
    kv(problems_returned=problems)
    # SAMPLE OUTPUT (verified):
    #   [INFO] -- Grid model check passed.
    #   problems_returned = []


# =====================================================================================
def debug_check_grid_model_stop_policy():
    section("check_grid_model(setup, policy='stop')  -- same flagged case, but 'stop' raises")
    env = _env(plant_overrides=SAMPLE_PLANT_OVERRIDES)
    try:
        check_grid_model(env['setup'], policy='stop')
        print("(no exception raised -- unexpected for this scenario)")
    except ValueError as e:
        print(f"Caught ValueError as expected: {e}")
    # SAMPLE OUTPUT (verified):
    #   [WARNING] -- Thevenin branch (100, 40003, 1) is the same branch as ...
    #   Caught ValueError as expected: Grid model check failed (config 'Grid check policy' = stop):
    #     Thevenin branch (100, 40003, 1) is the same branch as the P/Q measurement branch (100, 40003, 1): ...


# =====================================================================================
def debug_check_grid_model_slack_impedance():
    section("check_grid_model(setup)  -- slack machine has nonzero ZSORCE (3rd check)")
    # NOTE: MockPsspy's default machine list (buses 101-104) does not include a machine AT the
    # slack bus (999 by default) -- that mirrors a normal case, where the slack is the grid, not
    # a plant machine. To exercise this check you need a machine sitting at the slack bus, so this
    # demo moves the slack onto bus 101 (one of the sample machines) purely to show the code path.
    env = _env(plant_overrides=GOOD_SETTINGS_OVERRIDES, slack_bus=101, slack_source_impedance=0.02)
    problems = check_grid_model(env['setup'])
    kv(problems_returned=problems)
    # SAMPLE OUTPUT (verified):
    #   [WARNING] -- Slack machine at bus 101 has source impedance ZSORCE = (0.02+0j): it adds to the
    #                Thevenin impedance computed from SCR and X/R.
    #   problems_returned = ['Slack machine at bus 101 has source impedance ZSORCE = (0.02+0j): ...']


# =====================================================================================
def debug_apply_fault_at_poi_3p():
    section("apply_fault_at_poi(sim, case, eventType, eventData)  -- 3p fault (the new code path)")
    env = _env()
    case = make_case(**SAMPLE_CASE)
    kv(**SAMPLE_FAULT_EVENT, E_thevenin=case.E_thevenin, U0=case.U0)
    apply_fault_at_poi(env['sim'], case, SAMPLE_FAULT_EVENT['eventType'], SAMPLE_FAULT_EVENT['eventData'])
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified. E_thevenin is None on this case, so E falls back to case.U0=1.0;
    # SCR0=5.0, XR0=10.0 -> Rg,Xg via calculate_R_X_grid; residual voltage 0.10 pu -> Zf via
    # calculate_R_X_fault, converted from pu to ohm using Zbase):
    #   [INFO] -- 3p fault at POI bus 40003: Zf = 0.3159 + j3.1588 ohm (residual voltage 0.1 pu, E = 1.0000 pu)
    #   psspy.run(0, 2.0, 100, 1, 0)
    #   psspy.dist_3phase_bus_fault(40003, 0, 3, 400.0, [0.3158848222888855, 3.158848222888855])
    #   psspy.run(0, 2.15, 9999, 1, 0)     <- via sim.run_psse_simulation(end_time=fault_t1)


# =====================================================================================
def debug_apply_fault_at_poi_with_e_thevenin():
    section("apply_fault_at_poi -- case.E_thevenin set (V_POI voltage loop ran first)")
    env = _env()
    case = make_case(**dict(SAMPLE_CASE, E_thevenin=1.05))     # as dispatch_with_poi_voltage would set it
    apply_fault_at_poi(env['sim'], case, '3p fault', SAMPLE_FAULT_EVENT['eventData'])
    # SAMPLE OUTPUT (verified -- E now comes from case.E_thevenin=1.05 instead of case.U0=1.0,
    # which changes the fault impedance the residual-voltage target needs):
    #   [INFO] -- 3p fault at POI bus 40003: Zf = 0.2993 + j2.9926 ohm (residual voltage 0.1 pu, E = 1.0500 pu)


# =====================================================================================
def debug_apply_fault_at_poi_other_type():
    section("apply_fault_at_poi -- NON-3p event: falls back to the OLD sim.fault_type_analysis")
    env = _env()
    case = make_case(**SAMPLE_CASE)
    apply_fault_at_poi(env['sim'], case, '1p fault', dict(time=2.0, x1=0.10, x2=0.15))
    # SAMPLE OUTPUT (verified -- MockSim.fault_type_analysis is a stub; only REAL mode, or a mock
    # you extend yourself, actually exercises the old function's logic):
    #   [MOCK] -- fault_type_analysis (the old, unchanged function) is not modelled in MOCK mode.
    #             eventType='1p fault' would be handled by it in a real run.


if __name__ == "__main__":
    debug_check_grid_model_flagged()
    debug_check_grid_model_healthy()
    debug_check_grid_model_stop_policy()
    debug_check_grid_model_slack_impedance()
    debug_apply_fault_at_poi_3p()
    debug_apply_fault_at_poi_with_e_thevenin()
    debug_apply_fault_at_poi_other_type()
