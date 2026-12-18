"""
debug_pref_step_verification.py  -  isolated proof that a 'Pref' event is a STEP, not a ramp

WHY THIS FILE EXISTS
    An INDEP review comment asked for confirmation that the Pref-change methodology applies a
    single step to the HPLNTDU model's Pref reference at the event time, rather than a ramp built
    up in Python. Tracing PSSE_code/helper_functions.process_case_events and
    PSSE_code/sim_functions_psse.run_event_blocks / Pref_change shows that 'Pref' events were
    ALREADY excluded from the ramp-building code path (that path -- create_piecewise_signal -- only
    ever runs for Voltage / dVoltage / Frequency / Phase events); Pref_change itself makes exactly
    ONE direct VAR write. This file lets you verify that for yourself, three independent ways, from
    the weakest (pure code trace) to the strongest (your own real PSS/E run's own evidence):

    1. debug_mock_trace()                    -- MOCK mode. Shows the exact sequence of psspy calls
                                                 a Pref event produces: run to event time, ONE VAR
                                                 write, run to end. No PSS/E needed.
    2. debug_compare_pref_vs_voltage()        -- MOCK mode. Runs the SAME event list through
                                                 process_case_events twice, changing only the event
                                                 type (Pref vs Voltage), to show side by side that
                                                 Voltage (correctly) builds a multi-point ramp while
                                                 Pref (correctly) stays a single point.
    3. check_log_for_single_step(...)         -- Works on a REAL run's console/log text. Counts how
                                                 many times "Set Pref to" was printed for one event.
                                                 A step prints it ONCE; if your code were ramping via
                                                 repeated small VAR writes it would print many times.
    4. check_csv_transition(...)              -- Works on a REAL run's converted result csv
                                                 (PSSE_code/sim_functions_psse.convert_out_to_csv's
                                                 output). Shows the plotted channel's values in a
                                                 window of samples around the event time so you can
                                                 see the transition with your own eyes.

    IMPORTANT CAVEAT for (4): the CSV channels this project records (see
    sim_functions_psse.PSSESimulationsFunctionsFinal.BASE_MEASUREMENT_CHANNELS /
    CHANNELS_PER_GENERATOR) are measured quantities -- generator P, Q, terminal voltage and current --
    NOT the PPC's internal Pref/Pord state variable. A step in the Pref SETPOINT is expected to
    produce a SMOOTH, gradually-rising measured P afterward, shaped by the HPLNTDU model's own
    control-loop time constants -- that gradual rise is the physical response the study is meant to
    capture, not evidence of a ramp being applied by this Python code. What (4) proves is only that
    the measured response starts changing exactly at the event time and not before -- for proof that
    the SETPOINT itself never ramps, (1)-(3) are the ones that matter; if you need to see the raw
    Pref/Pord signal itself, that would need to be added as an extra monitored channel in PSS/E
    (CHSB / VAR channel output) before the run -- this file cannot retrieve a channel that was never
    recorded.

HOW TO USE
    Run in MOCK mode first (needs no PSS/E):  python Debug_tools/debug_pref_step_verification.py
    Then, for your own real case, either:
      a) point debug_real_trace() (REAL mode block at the bottom) at your project's config.ini and
         the case's .sav, and read the printed psspy call sequence, or
      b) copy the console output of an actual batch run into a text file and pass it to
         check_log_for_single_step(), or
      c) pass the case's converted result csv to check_csv_transition().
"""
from __future__ import annotations

import csv
import re

from _debug_common import section, kv, make_case, make_mock
from PSSE_code.helper_functions import process_case_events
from PSSE_code.sim_functions_psse import PSSESimulationsFunctionsFinal

# =========================================================================================
# SAMPLE PARAMETERS -- edit these, or replace with the exact event row from your case sheet.
# X2 is deliberately non-zero here on purpose: for a 'Pref' event it must be IGNORED. If you see
# it show up anywhere in the printed psspy calls below, that would be a real bug -- it should not.
# =========================================================================================
SAMPLE_FLAT_TIME = 2.0                                    # plantSettings.PSSE_flat_time, seconds
SAMPLE_EVENT = ("Pref", 5.0, 0.5, 0.1)                    # (type, time, X1 = target pu, X2 = ignored)
SAMPLE_SIMULATION_TIME = 10.0                              # case.Simulationtime, seconds (after flat time)


# =====================================================================================
def debug_mock_trace():
    section("MOCK mode -- exact psspy call sequence for ONE 'Pref' event")
    env = make_mock(plant_overrides=dict(PSSE_flat_time=SAMPLE_FLAT_TIME, Pref_var_index=3))
    case = make_case(rank=97, Simulationtime=SAMPLE_SIMULATION_TIME, Events=[SAMPLE_EVENT])

    blocks = process_case_events(case, env['plantSettings'])
    kv(event_type=SAMPLE_EVENT[0], event_time_in_sheet=SAMPLE_EVENT[1], X1_target=SAMPLE_EVENT[2],
       X2_present_but_should_be_unused=SAMPLE_EVENT[3])
    kv(process_case_events_output=blocks)

    sim = PSSESimulationsFunctionsFinal(env['setup'], env['plantSettings'])
    sim.run_event_blocks(case, env['plantSettings'], blocks)
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified by actually running this file):
    #   process_case_events_output = [('Pref', {'type': 'Pref', 'time': 7.0, 'x1': 0.5, 'x2': 0.1})]
    #   [INFO] -- Set Pref to 0.5 p.u at t=7.0
    #   --- 3 psspy call(s) recorded ---
    #     psspy.run(0, 7.0, 9999, 1, 0)                          <- run TO the event time (5s + 2s flat time)
    #     psspy.change_cctbusomod_var(40003, 'HPLNTDU', 4, 0.5)  <- the ONE step write of Pref
    #     psspy.run(0, 12.0, 9999, 1, 0)                         <- continue to end of sim (10s + 2s flat time)
    #   Only ONE change_cctbusomod_var call exists. X2=0.1 appears nowhere in the trace.


# =====================================================================================
def debug_compare_pref_vs_voltage():
    """
    NOTE on the event lists chosen here: a piecewise (ramp-capable) type like 'Voltage' only
    actually produces a visible ramp segment when there are at least TWO events -- the ramp rate
    (X2) on one event is integrated only across the time gap to the NEXT event in the list
    (create_piecewise_signal's `dt`). A single isolated event's X2 has nowhere to integrate to
    (dt=0) and is discarded, same as it visually looks for 'Pref'. So a single-event comparison
    would (correctly, but confusingly) show Pref and Voltage both landing on one flat value --
    not because Pref secretly ramps, but because Voltage's ramp mechanism needs a second event to
    have anything to ramp across. Using two Voltage events below makes the ramp segment visible.
    """
    section("MOCK mode -- 'Pref' (step, no ramp) vs 'Voltage' (genuine ramp) side by side")
    env = make_mock(plant_overrides=dict(PSSE_flat_time=SAMPLE_FLAT_TIME))
    pref_case = make_case(rank=98, U0=1.0, Events=[("Pref", 5.0, 0.5, 0.1)])
    # Two Voltage events: jump to 0.5 at t=5.0, then ramp at 0.1/s until the next event at t=8.0.
    volt_case = make_case(rank=98, U0=1.0, Events=[("Voltage", 5.0, 0.5, 0.1), ("Voltage", 8.0, None, 0.0)])

    pref_blocks = process_case_events(pref_case, env['plantSettings'])
    volt_blocks = process_case_events(volt_case, env['plantSettings'])
    kv(pref_event_blocks=pref_blocks)
    kv(voltage_event_blocks=volt_blocks)
    # SAMPLE OUTPUT (verified by actually running this file):
    #   pref_event_blocks = [('Pref', {'type': 'Pref', 'time': 7.0, 'x1': 0.5, 'x2': 0.1})]
    #       -- ONE (type, params) block holding ONE (time, value) pair: time=7.0, x1=0.5. X2=0.1 is
    #          carried in the params dict but never read by anything downstream (see
    #          debug_mock_trace above / Pref_change's signature, which doesn't take an X2 at all) --
    #          this is what "not a ramp" means in code terms: there is no consumer of X2 for Pref.
    #   voltage_event_blocks = [('Voltage piecewise', ([0, 7.0, 7.0, 10.0], [1.0, 1.0, 0.5, 0.8]))]
    #       -- FOUR points: hold at 1.0 until t=7.0, jump to 0.5 at t=7.0 (the X1 step), then a real
    #          ramp segment climbing from 0.5 to 0.8 by t=10.0 (X2=0.1 pu/s integrated over the 3s
    #          gap to the next event). That climbing segment is a genuine multi-point ramp -- the
    #          kind of shape a true ramp implementation would produce. Pref's block never contains
    #          more than one (time, value) pair, however many events or however X2 is set, because
    #          process_case_events' piecewise_types set (helper_functions.py) simply does not
    #          include 'Pref' -- it is structurally routed to the single-point discrete_blocks path,
    #          never to create_piecewise_signal (the only function capable of emitting a ramp).


# =====================================================================================
def check_log_for_single_step(log_text: str, expected_var_value: float | None = None) -> None:
    """
    Pass this the console output (or saved log file contents) of a REAL batch run. It counts how
    many times "[INFO] -- Set Pref to ... p.u at t=..." was printed. A step prints this line EXACTLY
    ONCE per Pref event; if you saw many closely-spaced lines instead (e.g. one every time step),
    that would mean something is calling Pref_change repeatedly -- which the current code does not do
    anywhere (there is only one call site, in run_event_blocks's 'Pref' branch) -- so this is really a
    sanity check on your own log capture, not an expected failure mode.
    """
    section("check_log_for_single_step(log_text)")
    hits = re.findall(r"Set Pref to ([\-0-9.]+) p\.u at t=([\-0-9.]+)", log_text)
    kv(number_of_Pref_writes_found=len(hits), writes=hits)
    if len(hits) == 1 and expected_var_value is not None:
        found_value = float(hits[0][0])
        kv(matches_expected_value=abs(found_value - expected_var_value) < 1e-9)
    if len(hits) > 1:
        print("[WARNING] -- more than one 'Set Pref' line for what should be a single event -- "
              "check whether your case sheet accidentally defines the same Pref event twice, or "
              "genuinely multiple Pref events close together (both are legitimate reasons; a real "
              "ramp bug is not one of the ways this code can currently produce that, since "
              "Pref_change has exactly one call site).")


def _sample_log_text() -> str:
    """A synthetic example of what a real run's console output looks like, to demo the checker
    above without needing a real PSS/E log. Replace with your own pasted log text."""
    return (
        "[INFO] -- Running settle period 0 -> 2.0 s (plotter config 'psseflattime' must be 2.0 too).\n"
        "[INFO] -- Set Pref to 0.5 p.u at t=7.0\n"
        "[INFO] -- End of settle period: measurement line flow P = 560.00 MW, Q = 0.00 MVAr.\n"
    )


# =====================================================================================
def check_csv_transition(csv_path: str, time_col: str, value_col: str, event_time: float,
                         window: int = 5) -> None:
    """
    Pass this the csv produced by PSSE_code.sim_functions_psse.convert_out_to_csv for a real case
    (named '<Projectname>_<case.rank>.csv'), the column header of the time axis and of the channel
    you want to inspect (e.g. a generator's P channel), and the event time (INCLUDING flat time --
    the same absolute time process_case_events prints, not the raw case-sheet 'time' cell).
    Prints the `window` samples immediately before and after event_time so you can see the
    transition with your own eyes. Remember the caveat in this file's docstring: a smooth rise
    in a MEASURED P channel after the event is the expected control-loop response, not proof of a
    ramped setpoint.
    """
    section(f"check_csv_transition({csv_path!r}, value_col={value_col!r}, event_time={event_time})")
    with open(csv_path, newline="") as f:
        rows = list(csv.DictReader(f))
    times = [float(r[time_col]) for r in rows]
    idx = min(range(len(times)), key=lambda i: abs(times[i] - event_time))
    lo, hi = max(0, idx - window), min(len(rows), idx + window + 1)
    for i in range(lo, hi):
        marker = "  <-- nearest sample to event_time" if i == idx else ""
        print(f"  t={times[i]:.4f}  {value_col}={rows[i][value_col]}{marker}")


if __name__ == "__main__":
    debug_mock_trace()
    debug_compare_pref_vs_voltage()
    check_log_for_single_step(_sample_log_text(), expected_var_value=0.5)
    # check_csv_transition(...) needs a real csv -- see the docstring above for how to call it
    # once you have one from an actual run.

    # ---------------------------------------------------------------------------------
    # REAL mode -- run the exact same functions against your real case and .sav.
    # Uncomment and fill in the paths once you want to check a real case, not a mock one.
    # ---------------------------------------------------------------------------------
    # from _debug_common import connect_real
    # env = connect_real(sav_path=r"C:\...\PSSE_cases\case_7\MTB_7.sav")
    # case = next(c for c in env['cases'] if c.rank == 7)     # pick the real case with the Pref event
    # blocks = process_case_events(case, env['plantSettings'])
    # print(blocks)
    # env['sim'].run_event_blocks(case, env['plantSettings'], blocks)
