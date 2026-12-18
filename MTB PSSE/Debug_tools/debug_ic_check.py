"""
debug_ic_check.py  -  isolated test bench for PSSE_code/ic_check.py

Covers:
    start_dynamics_checked(setup, case, output_file_path)
    (InitialConditionError is exercised through it -- it is what the function raises)

HOW TO USE -- edit SAMPLE_* below, then:  python Debug_tools/debug_ic_check.py

This one is different from the others: PSS/E's real "suspect initial conditions" message is
printed to stdout (or, per the function's own docstring, into the *_SimProg progress file) --
MockPsspy.strt_2() reproduces that by printing a wording close to the real one when
suspect_ic=True. If your real PSS/E log wording differs from ic_check.SUSPECT_PATTERN, this is
the exact place to check it: paste your real log line into SAMPLE_SUSPECT_LINE below.
"""
from __future__ import annotations

import os
import tempfile

from _debug_common import section, kv, make_case, make_mock
from PSSE_code.ic_check import start_dynamics_checked, InitialConditionError, SUSPECT_PATTERN, NEGATION_PATTERN

# =========================================================================================
# SAMPLE PARAMETERS -- edit these.
# =========================================================================================
SAMPLE_CASE = dict(rank=7, Name='Case_7_suspect_IC')

# Paste a real line copied from your PSS/E run's console or *_SimProg file here to check
# whether ic_check.SUSPECT_PATTERN / NEGATION_PATTERN would catch it (see debug_pattern_only()).
SAMPLE_SUSPECT_LINE = "** Initial conditions suspect for the following:"
SAMPLE_OK_LINE = "no suspect initial conditions found"


def _case_folder():
    folder = tempfile.mkdtemp(prefix="debug_ic_")
    return folder


# =====================================================================================
def debug_start_dynamics_checked_ok():
    section("start_dynamics_checked -- PSS/E reports NOTHING suspect (the common case)")
    env = make_mock(suspect_ic=False)
    case = make_case(**SAMPLE_CASE)
    folder = _case_folder()
    out_path = os.path.join(folder, f"case_{case.rank}.outx")
    kv(ic_policy=env['config'].ic_policy, output_file_path=out_path)
    ierr = start_dynamics_checked(env['setup'], case, out_path)
    kv(ierr=ierr)
    # SAMPLE OUTPUT (verified):
    #   PSS/E: no suspect initial conditions found
    #   [INFO] -- Initial conditions of case 7: no suspect states reported by PSS/E.
    #   ierr = 0


# =====================================================================================
def debug_start_dynamics_checked_suspect_stop():
    section("start_dynamics_checked -- PSS/E reports SUSPECT ICs, policy='stop' (the default)")
    env = make_mock(suspect_ic=True)
    case = make_case(**SAMPLE_CASE)
    folder = _case_folder()
    out_path = os.path.join(folder, f"case_{case.rank}.outx")
    kv(ic_policy=env['config'].ic_policy, output_file_path=out_path)
    try:
        start_dynamics_checked(env['setup'], case, out_path)
        print("(no exception raised -- unexpected for this scenario)")
    except InitialConditionError as e:
        print(f"Caught InitialConditionError as expected: {e}")
    ic_file = os.path.join(folder, f"IC_suspects_case_{case.rank}.txt")
    kv(ic_file_written=os.path.exists(ic_file))
    if os.path.exists(ic_file):
        kv(ic_file_contents=open(ic_file).read())
    # SAMPLE OUTPUT (verified):
    #   PSS/E: ** Initial conditions suspect for the following:
    #     MODEL bus 40010 state 3   DSTATE =  0.0421   STATE =  1.0421
    #   [WARNING] -- Case 7 (Case_7_suspect_IC): PSS/E reports suspect initial conditions.
    #                Details in /tmp/.../IC_suspects_case_7.txt
    #   Caught InitialConditionError as expected: Case 7 (Case_7_suspect_IC): PSS/E reports
    #     suspect initial conditions. Details in /tmp/.../IC_suspects_case_7.txt
    #   ic_file_written = True
    #   ic_file_contents = 'PSS/E: ** Initial conditions suspect for the following:\\n  MODEL bus ...'


# =====================================================================================
def debug_start_dynamics_checked_suspect_warn():
    section("start_dynamics_checked -- PSS/E reports SUSPECT ICs, policy='warn' (run continues)")
    env = make_mock(suspect_ic=True, config_overrides=dict(ic_policy='warn'))
    case = make_case(**SAMPLE_CASE)
    folder = _case_folder()
    out_path = os.path.join(folder, f"case_{case.rank}.outx")
    kv(ic_policy=env['config'].ic_policy)
    ierr = start_dynamics_checked(env['setup'], case, out_path)
    kv(ierr_returned_no_exception=ierr)
    # SAMPLE OUTPUT (verified -- same PSS/E message and IC file as the 'stop' case, but this time
    # the function RETURNS instead of raising, so the run carries on to the next case):
    #   [WARNING] -- Case 7 (Case_7_suspect_IC): PSS/E reports suspect initial conditions. Details in ...
    #   ierr_returned_no_exception = 0


# =====================================================================================
def debug_start_dynamics_checked_suspect_skip_case():
    section("start_dynamics_checked -- policy='skip_case' (execute_psse.main catches this and moves on)")
    env = make_mock(suspect_ic=True, config_overrides=dict(ic_policy='skip_case'))
    case = make_case(**SAMPLE_CASE)
    folder = _case_folder()
    out_path = os.path.join(folder, f"case_{case.rank}.outx")
    try:
        start_dynamics_checked(env['setup'], case, out_path)
    except InitialConditionError as e:
        print(f"Caught InitialConditionError (execute_psse.main would catch this one and skip to the "
              f"next case instead of stopping the whole batch): {e}")
    # SAMPLE OUTPUT (verified -- 'stop' and 'skip_case' both raise the SAME exception; the ONLY
    # difference is which caller catches it: main() catches skip_case, nothing catches stop):
    #   Caught InitialConditionError (execute_psse.main would catch this one and skip to the next
    #   case instead of stopping the whole batch): Case 7 (Case_7_suspect_IC): PSS/E reports ...


# =====================================================================================
def debug_pattern_only():
    section("SUSPECT_PATTERN / NEGATION_PATTERN -- check a real log line WITHOUT running PSS/E at all")
    for label, line in [("SAMPLE_SUSPECT_LINE", SAMPLE_SUSPECT_LINE), ("SAMPLE_OK_LINE", SAMPLE_OK_LINE)]:
        is_suspect = bool(SUSPECT_PATTERN.search(line)) and not NEGATION_PATTERN.search(line)
        kv(**{label: line, "flagged_as_suspect": is_suspect})
    # SAMPLE OUTPUT (verified):
    #   SAMPLE_SUSPECT_LINE = '** Initial conditions suspect for the following:'   flagged_as_suspect = True
    #   SAMPLE_OK_LINE = 'no suspect initial conditions found'                     flagged_as_suspect = False
    #
    # If your real PSS/E version prints DIFFERENT wording and this shows flagged_as_suspect=False
    # for a line that WAS a real suspect-IC report, the regex in PSSE_code/ic_check.py
    # (SUSPECT_PATTERN, near the top of the file) needs updating -- that is a real repo file, so
    # only change it there, not here.


if __name__ == "__main__":
    debug_start_dynamics_checked_ok()
    debug_start_dynamics_checked_suspect_stop()
    debug_start_dynamics_checked_suspect_warn()
    debug_start_dynamics_checked_suspect_skip_case()
    debug_pattern_only()
