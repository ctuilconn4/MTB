"""
debug_run_control.py  -  isolated test bench for PSSE_code/run_control.py

Covers:
    run_flat_period(sim, case, plantSettings)

HOW TO USE -- edit SAMPLE_* below, then:  python Debug_tools/debug_run_control.py
"""
from __future__ import annotations

from _debug_common import section, kv, make_case, make_plant_settings, make_mock
from PSSE_code.run_control import run_flat_period

# =========================================================================================
# SAMPLE PARAMETERS -- edit these.
# =========================================================================================
SAMPLE_FLAT_TIME = 0.5        # seconds; must match Plotter_code/config_plotter.ini 'psseflattime'


# =====================================================================================
def debug_run_flat_period_normal():
    section("run_flat_period(sim, case, plantSettings)  -- flat time > 0 (the normal case)")
    env = make_mock(plant_overrides=dict(PSSE_flat_time=SAMPLE_FLAT_TIME))
    case = make_case(rank=14)
    kv(PSSE_flat_time=env['plantSettings'].PSSE_flat_time)
    run_flat_period(env['sim'], case, env['plantSettings'])
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified. MockPsspy.brnflo sums p/q of ALL sample machines, which are all
    # 0.0 at this point because no dispatch has run in this demo -- run this AFTER a dispatch
    # debug_xxx() call in the same process to see nonzero flow):
    #   [INFO] -- Running settle period 0 -> 0.5 s (plotter config 'psseflattime' must be 0.5 too).
    #   [INFO] -- End of settle period: measurement line flow P = 0.00 MW, Q = 0.00 MVAr (sign as
    #             seen from bus 100).
    #   psspy.run(0, 0.5, 9999, 1, 0)
    #   psspy.brnflo(100, 40003, '1')


# =====================================================================================
def debug_run_flat_period_zero():
    section("run_flat_period -- flat time = 0 (settle period skipped entirely)")
    env = make_mock(plant_overrides=dict(PSSE_flat_time=0))
    case = make_case(rank=15)
    run_flat_period(env['sim'], case, env['plantSettings'])
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified -- no psspy.run call at all):
    #   [INFO] -- PSSE flat time is 0: no settle period.
    #   --- 0 psspy call(s) recorded ---


# =====================================================================================
def debug_run_flat_period_after_dispatch():
    section("run_flat_period -- AFTER a dispatch, so the flow reading is meaningful")
    env = make_mock(plant_overrides=dict(PSSE_flat_time=SAMPLE_FLAT_TIME),
                    machines=[dict(bus=101, id='1', p=224.0, q=22.67, pmax=300.0, qmax=120.0, qmin=-120.0),
                              dict(bus=102, id='1', p=224.0, q=22.67, pmax=300.0, qmax=120.0, qmin=-120.0),
                              dict(bus=103, id='1', p=224.0, q=22.67, pmax=300.0, qmax=120.0, qmin=-120.0),
                              dict(bus=104, id='1', p=0.0,   q=100.0, pmax=0.0,   qmax=100.0, qmin=-100.0)])
    case = make_case(rank=16)
    run_flat_period(env['sim'], case, env['plantSettings'])
    # SAMPLE OUTPUT (verified -- sums the p's (224*3=672) and q's (22.67*3+100=168.0) of the
    # machine list above, exactly like debug_dispatch_adapter.py's dispatch_operating_point demo
    # produced at the POI):
    #   [INFO] -- End of settle period: measurement line flow P = 672.00 MW, Q = 168.01 MVAr (sign
    #             as seen from bus 100).


if __name__ == "__main__":
    debug_run_flat_period_normal()
    debug_run_flat_period_zero()
    debug_run_flat_period_after_dispatch()
