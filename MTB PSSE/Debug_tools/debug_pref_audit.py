"""
debug_pref_audit.py  -  reads the Pref VAR BACK from the model right after Pref_change() writes it

WHY THIS FILE EXISTS
    Two Pref test cases (ramp to 1.0 pu vs ramp to 0.8 pu, both at t=10s) were reported to produce
    IDENTICAL simulated output, saturating at the plant's rated capacity regardless of the target --
    while a manual PSS/E change of the same VAR "runs fine". debug_pref_step_verification.py already
    proved Pref_change() makes exactly one direct VAR write (see that file). What it does NOT tell you
    is whether the VALUE that write puts into PSS/E is the one you expect, and whether it lands on the
    VAR you think it does. This file closes that gap: it calls the real Pref_change() (unmodified,
    imported from PSSE_code/sim_functions_psse.py) and then independently reads the VAR straight back
    out of the loaded model, printing Excel X1 / value passed to Pref_change / value PSS/E actually
    holds, side by side -- the same "Excel / written / in model" pattern PSSE_code/ppc_flags.py's
    audit_ppc_flags already uses for RefFlag/Fflag/Qflag, just for a VAR instead of an ICON.

    This narrows the two-cases-identical-output symptom to one of two buckets:
      - the read-back DIFFERS from what was passed in, or is THE SAME for both cases -> the bug is in
        how the value reaches PSS/E (wrong VAR index, wrong bus/model instance, a units/base mismatch,
        or the case sheet not actually delivering different X1 values) -- see this project's
        MTB_PSSE_Debugging_Issue_Log.xlsx, row D02, hypotheses (1)/(2)/(3)/(4).
      - the read-back MATCHES what was passed in, and the two cases show different values here ->
        the write is correct and the problem is downstream of this VAR (something later overrides it,
        or the model's own internal ramp/limiter behaves unexpectedly for a value in range) -- D02
        hypothesis (5), which this file cannot see; that would need a VAR/STATE channel added to the
        actual dynamic simulation output, not just a snapshot read-back before/after the write.

    No production file is changed to build this: audit_pref_value() and write_and_audit_pref() below
    are NEW functions living only in this file, calling the existing, unmodified Pref_change().

IMPORTANT CAVEAT -- READ-BACK API NAME TO CHECK
    audit_ppc_flags (PSSE_code/ppc_flags.py) reads an ICON back with cctmind_buso(..., 'ICON') to find
    the model's base ICON index, then dsival('ICON', index) to read the integer value. By the same
    pattern, this file reads a VAR back with cctmind_buso(..., 'VAR') for the base VAR index, then
    dsrval('VAR', index) for the real value -- dsrval does not appear anywhere else in this project.
    It is a reasonable extrapolation (PSS/E commonly pairs an integer-array reader with a real-array
    reader the same way dsival/dsrval are named here), but it is UNVERIFIED against your installed
    PSS/E version's API manual. Confirm the real function name before trusting REAL-mode output from
    this file. MOCK mode below adds a stand-in dsrval to _debug_common.MockPsspy so the calling code
    and its logic can be fully exercised right now regardless -- the mock cannot confirm the real
    PSS/E function name is correct, only that this file's own logic is.

    Read-back for Multimachine Enable = False (the single aggregated machine, change_wnmod_var path)
    is NOT attempted, for the same reason audit_ppc_flags does not attempt it for ICONs: the correct
    PSS/E call to find a WNMOD-attached model's base VAR index is not yet confirmed (this is the same
    open gap as MTB_PSSE_Debugging_Issue_Log.xlsx row D04). The WRITE still happens normally in that
    case and is visible in psspy's own call log (env['psspy'].print_calls() in MOCK mode; your run's
    own console/log in REAL mode) -- only the independent read-back is unavailable for that path today.

HOW TO USE
    Run in MOCK mode first (needs no PSS/E):  python Debug_tools/debug_pref_audit.py
    Then, for your real two cases:
      1. Open the REAL-mode block at the bottom of this file.
      2. Point connect_real() at your config.ini and, in turn, at each case's .sav.
      3. Call write_and_audit_pref() with the case's real X1 value and event time.
      4. Compare the two printed tables (one per case) -- if "in model" is identical for both cases,
         or differs from "value passed in", you have your answer for D02 without touching PSS/E's GUI.
"""
from __future__ import annotations

from _debug_common import section, kv, make_case, make_mock

# Pref_change is used completely unmodified -- this file does not alter PSSE_code/sim_functions_psse.py.
from PSSE_code.sim_functions_psse import PSSESimulationsFunctionsFinal


# =========================================================================================
# SAMPLE PARAMETERS -- edit these, or replace with your two real cases' actual values.
# =========================================================================================
SAMPLE_EVENT_TIME = 10.0
SAMPLE_CASE_RAMP_UP = dict(rank=201, Name="Case_201_ramp_up_1p0", target=1.0)
SAMPLE_CASE_RAMP_DOWN = dict(rank=202, Name="Case_202_ramp_down_0p8", target=0.8)


# =====================================================================================
# NEW FUNCTION  audit_pref_value
#   PURPOSE : read the Pref VAR back from the loaded model and print Excel-expected / model side
#             by side, the same pattern PSSE_code/ppc_flags.audit_ppc_flags already uses for the
#             ICON flags. Read-only -- writes nothing.
#   LIMITS  : verified read-back only for Multimachine Enable = True (PPC-at-bus arrangement). See
#             the file docstring above for why False is not attempted, and for the dsrval caveat.
#   RETURNS : the value read back (float), or None if it could not be read.
# =====================================================================================
def audit_pref_value(setup, expected=None, label=""):
    if not setup.psse:
        print(f"[TEST MODE] -- Would read Pref VAR back{f' ({label})' if label else ''}.")
        return None
    ps = setup.plantSettings
    if not ps.MultimachineEnable:
        print("[INFO] -- Pref VAR read-back is available (verified) only with Multimachine Enable = True. "
              "The write itself still happened via change_wnmod_var -- check psspy's own call log / your "
              "run's console output for that, and see MTB_PSSE_Debugging_Issue_Log.xlsx row D04 for the "
              "matching gap on the ICON side.")
        return None
    # Same "+1" the real Pref_change() applies -- kept in sync by hand with
    # PSSE_code/sim_functions_psse.py's Pref_change (PrefVARIndex = plantSettings.Pref_var_index + 1).
    # If that line ever changes, update this one too.
    pref_var_index = ps.Pref_var_index + 1
    try:
        ierr, first_var = setup.psspy.cctmind_buso(ps.PPC_bus, str(ps.PPC_model_name), "VAR")
        if ierr != 0:
            raise RuntimeError(f"cctmind_buso ierr={ierr}")
        ierr2, in_model = setup.psspy.dsrval("VAR", first_var + pref_var_index - 1)
        flag = ""
        if expected is not None and ierr2 == 0:
            flag = "" if abs(in_model - expected) < 1e-9 else "   <-- differs"
        print(f"    {'label':<24}  {'Excel/expected':<15}  {'in model':<10}")
        print(f"    {label or '(this call)':<24}  {str(expected):<15}  "
              f"{in_model if ierr2 == 0 else '?'}{flag}")
        return in_model if ierr2 == 0 else None
    except Exception as e:
        print(f"[INFO] -- audit_pref_value could not read the model back ({e}).")
        return None


# =====================================================================================
# NEW FUNCTION  write_and_audit_pref
#   PURPOSE : do exactly what a real 'Pref' event does (call the real, unmodified Pref_change),
#             then immediately read the VAR back with audit_pref_value. One call, one printed table.
# =====================================================================================
def write_and_audit_pref(sim, setup, value, event_time, label=""):
    sim.Pref_change(value, event_time)
    return audit_pref_value(setup, expected=value, label=label)


# =====================================================================================
def debug_write_and_audit_match():
    section("write_and_audit_pref -- Multimachine Enable = True, value correctly reaches the model")
    env = make_mock()
    sim = PSSESimulationsFunctionsFinal(env["setup"], env["plantSettings"])
    kv(Pref_var_index_in_settings=env["plantSettings"].Pref_var_index,
       PrefVARIndex_actually_written=env["plantSettings"].Pref_var_index + 1)
    write_and_audit_pref(sim, env["setup"], 0.5, event_time=7.0, label="single write, value=0.5")
    env["psspy"].print_calls()
    # SAMPLE OUTPUT (verified by actually running this file):
    #   Pref_var_index_in_settings = 3
    #   PrefVARIndex_actually_written = 4
    #   [INFO] -- Set Pref to 0.5 p.u at t=7.0
    #       label                     Excel/expected   in model
    #       single write, value=0.5   0.5              0.5
    #   --- 3 psspy call(s) recorded ---
    #     psspy.change_cctbusomod_var(40003, 'HPLNTDU', 4, 0.5)
    #     psspy.cctmind_buso(40003, 'HPLNTDU', 'VAR')
    #     psspy.dsrval('VAR', 4)


# =====================================================================================
def debug_write_and_audit_mismatch():
    section("write_and_audit_pref -- simulated MISMATCH (what a wrong VAR index / a units bug looks like here)")
    env = make_mock()
    sim = PSSESimulationsFunctionsFinal(env["setup"], env["plantSettings"])
    sim.Pref_change(0.5, event_time=7.0)
    # Tamper with the model's own record so the read-back disagrees with what Pref_change() sent --
    # standing in for "the value written doesn't reach where you think it does" (D02 hypotheses 1-3).
    env["psspy"]._vars[4] = 0.90
    audit_pref_value(env["setup"], expected=0.5, label="tampered to show a mismatch")
    # SAMPLE OUTPUT (verified):
    #   [INFO] -- Set Pref to 0.5 p.u at t=7.0
    #       label                       Excel/expected   in model
    #       tampered to show a mismatch  0.5              0.9   <-- differs


# =====================================================================================
def debug_two_cases_side_by_side():
    section("The two real cases side by side: ramp to 1.0 pu vs ramp to 0.8 pu")
    env = make_mock()
    sim = PSSESimulationsFunctionsFinal(env["setup"], env["plantSettings"])
    for sample in (SAMPLE_CASE_RAMP_UP, SAMPLE_CASE_RAMP_DOWN):
        write_and_audit_pref(sim, env["setup"], sample["target"], SAMPLE_EVENT_TIME, label=sample["Name"])
    # SAMPLE OUTPUT (verified -- in MOCK mode the write path is a simple, correct pass-through, so the
    # two values are naturally different here. That is the point of comparison: run the equivalent
    # REAL-mode block below against your two actual cases and see whether "in model" for case 202
    # comes back 0.8 (write path is fine, the bug is downstream) or something else -- e.g. matching
    # case 201's 1.0, or a value outside [0.8, 1.0] entirely (the write path itself is the bug)):
    #   [INFO] -- Set Pref to 1.0 p.u at t=10.0
    #       label                    Excel/expected   in model
    #       Case_201_ramp_up_1p0     1.0              1.0
    #   [INFO] -- Set Pref to 0.8 p.u at t=10.0
    #       label                    Excel/expected   in model
    #       Case_202_ramp_down_0p8   0.8              0.8


# =====================================================================================
def debug_multimachine_false_not_attempted():
    section("Multimachine Enable = False -- write still happens, read-back is intentionally NOT attempted")
    env = make_mock(plant_overrides=dict(MultimachineEnable=False))
    sim = PSSESimulationsFunctionsFinal(env["setup"], env["plantSettings"])
    write_and_audit_pref(sim, env["setup"], 0.5, event_time=7.0, label="single-machine case")
    env["psspy"].print_calls()
    # SAMPLE OUTPUT (verified -- the write goes through change_wnmod_var and IS visible in the call
    # log below, but audit_pref_value declines to guess a read-back API for this path):
    #   [INFO] -- Set Pref to 0.5 p.u at t=7.0
    #   [INFO] -- Pref VAR read-back is available (verified) only with Multimachine Enable = True. ...
    #   --- 1 psspy call(s) recorded ---
    #     psspy.change_wnmod_var(101, '1', 'HPLNTDU', 4, 0.5)


if __name__ == "__main__":
    debug_write_and_audit_match()
    debug_write_and_audit_mismatch()
    debug_two_cases_side_by_side()
    debug_multimachine_false_not_attempted()

    # ---------------------------------------------------------------------------------
    # REAL mode -- run the exact same functions against your two real cases and .savs.
    # Uncomment and fill in the paths/values once ready. This is the block that actually
    # answers D02 for your project.
    # ---------------------------------------------------------------------------------
    # from _debug_common import connect_real
    # env1 = connect_real(sav_path=r"C:\...\PSSE_cases\case_201\MTB_201.sav")   # the 1.0 pu ramp-up case
    # write_and_audit_pref(env1['sim'], env1['setup'], 1.0, event_time=10.0, label="case 201 (1.0 pu)")
    #
    # env2 = connect_real(sav_path=r"C:\...\PSSE_cases\case_202\MTB_202.sav")   # the 0.8 pu ramp-down case
    # write_and_audit_pref(env2['sim'], env2['setup'], 0.8, event_time=10.0, label="case 202 (0.8 pu)")
    #
    # Compare the two "in model" values printed above against 1.0 and 0.8. If either differs from what
    # was passed in, or the two come back equal to each other, that confirms the bug is in how the
    # value reaches PSS/E (D02 hypotheses 1-4) rather than in what happens after. If both come back
    # correct and distinct, the bug is downstream of this VAR (D02 hypothesis 5) and this tool has
    # cleared the write path.
