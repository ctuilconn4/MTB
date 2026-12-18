"""
debug_snap_vs_ppc_flags.py  -  isolated test bench proving the ORDER of two real calls:
    PSSE_code/sim_functions_psse.py  -> PSSESetupFunctionsFinal.load_psse_model()  ...  psspy.snap(...)
    PSSE_code/ppc_flags.py           -> set_ppc_flags(setup, case)  ...  change_cctbusomod_icon / change_wnmod_icon

WHY THIS FILE EXISTS
---------------------
You reported: a "Bus Other model 'HPLNTDU'" ICON(47) change (RefFlag, from 1 to 0) shows up in the
uploaded 170MW_Koppal - Copy_26_SimProg.DAT log, but the SAME change is not present in the final
saved snapshot 170MW_Koppal - Copy_27_snap.snp.

The exact code (both extracts quoted below, unmodified) shows why this is NOT case-specific and
NOT a sign of something going wrong -- it is what the code as written always does, for every case:

    PSSE_code/sim_functions_psse.py, inside load_psse_model() (lines 213-217):
        sav_base = sav_basename(case_model_sav)
        self.psspy.save(f"{sav_base}_conv.sav")
        self.psspy.dynamics_solution_param_2([self._i]*8, [...])
        self.psspy.snap([-1, -1, -1, -1, 0], f'{sav_base}_snap.snp')     # <-- the .snp is written HERE
        self.psspy.progress_output(2, sav_base + "_SimProg", [0, 0])

    PSSE_code/execute_psse.py, inside main() (lines 98-108):
        psse_setup.load_psse_model(case, sav_case_path, dyr_case_path, config)   # <-- snap() already
                                                                                  #     ran and returned
        ...
        set_ppc_flags(psse_setup, case)     # <-- RefFlag / Fflag / Qflag (ICON 47 etc.) written HERE,
                                             #     i.e. change_cctbusomod_icon(...) / change_wnmod_icon(...)

`set_ppc_flags` is called from `execute_psse.main()` strictly AFTER `load_psse_model()` has already
returned -- and `psspy.snap()` is the second-to-last thing `load_psse_model()` does before it
returns. So the snapshot is ALWAYS taken before that case's RefFlag/Fflag/Qflag correction is ever
written to the model. This holds whichever case you look at: it is a structural property of the
call order in execute_psse.main(), not a one-off glitch in case_27.

(Separately: `psspy.dyre_new(...)`, called a few lines earlier inside load_psse_model -- see the
CHANGE 3 block above the extract -- reloads the .dyr file fresh for this case, which is PSS/E's own
documented behaviour of resetting every model's ICON/CON/STATE/VAR arrays to that file's raw default
values. That is a real PSS/E effect this MOCK does not attempt to reproduce -- see "Known mock
simplifications" in Debug_tools/README.md. It does not change the finding above: even if MOCK mode
modelled the reload perfectly, snap() would still run before set_ppc_flags() every time, because
that is what the code says to do, independent of what value is sitting in the ICON at that moment.)

WHAT THIS SCRIPT DOES
----------------------
It does not re-implement or guess at the above -- it CALLS the real, unmodified
`PSSESetupFunctionsFinal.load_psse_model(...)` and the real, unmodified `set_ppc_flags(...)` back to
back, in MOCK mode, using this folder's existing MockPsspy/MockSetup machinery (the same machinery
`debug_dispatch_adapter.py` and `debug_grid_checks.py` already use for the individual pieces
load_psse_model calls internally). It then prints the FULL, IN-ORDER list of every psspy call made,
with the exact position of `snap` and of the ICON-writing call(s) marked, so you can see the ordering
for yourself rather than take this file's word for it.

HOW TO USE -- MOCK mode (no PSS/E needed)
-------------------------------------------
    python Debug_tools/debug_snap_vs_ppc_flags.py

MOCK mode NEVER opens the .sav/.dyr files on disk -- MockPsspy just records that "save(...)" or
"snap(...)" was asked for, with whatever filename string you pass it, and returns immediately. So
the `sav_path` / `dyr_path` used in `_run_and_show_order()` below are placeholders only: they prove
the CALL ORDER (which is what answers your question), not what any real PSS/E model would produce.
Pointing them at your real Koppal .sav/.dyr would not change the mock's output at all -- there is
nowhere in this file where doing that would matter.

HOW TO USE -- REAL mode (your actual PSS/E + your actual case)
-------------------------------------------------------------------
This is where your real .sav and .dyr paths actually matter. See `debug_real_case()` near the
bottom of this file and the commented-out block under `if __name__ == "__main__":`. In short:
  - You do NOT pass a .sav/.dyr path directly to `debug_real_case()`. Instead you pass a case
    `rank` (the row number in your Excel case sheet), and the function looks up that case's real
    P0/Qref0/Qmode/Pmode/RefFlag/etc. from your sheet, then computes the same `sav_case_path` /
    `dyr_case_path` `execute_psse.main()` would for that case -- via `path_definition(config)`
    (reads `config.ini`'s 'Base model PSSE sav'/'Base model PSSE dyr' keys, the BASE model files)
    and `setup_case_files(...)` (copies them into `PSSE_cases/case_<rank>/`, exactly like a real
    batch run does). This is deliberate: `load_psse_model()` needs the base .dyr to exist on disk
    (it really calls `psspy.dyre_new(...)` on it), so pointing it at an arbitrary path that main()
    never would have used is not a faithful test of your real pipeline.
  - If you would rather point it at .sav/.dyr paths directly without going through the Excel sheet
    at all, skip `debug_real_case()` and call `connect_real(sav_path=r"...\\your_case.sav")`
    yourself (see the commented block), then call `PSSESetupFunctionsFinal.load_psse_model(...)`
    with your own `case_model_sav` / `case_model_dyr` strings -- `load_psse_model()` takes those as
    plain arguments, same as `execute_psse.main()` does.
  - REAL psspy has no call log (`print_calls()` is a MockPsspy-only feature), so this script proves
    the ordering differently in REAL mode: it reads the RefFlag ICON value right after
    `load_psse_model()` returns (i.e. exactly when the real .snp was just saved) and again right
    after `set_ppc_flags()` runs, and prints both. If the two differ, that is your real model
    proving the .snp was written with the pre-correction value. `debug_real_case()` does this for
    you automatically.
"""
from __future__ import annotations

import os
import tempfile

from _debug_common import section, kv, make_case, make_mock, connect_real
from PSSE_code.sim_functions_psse import PSSESetupFunctionsFinal
from PSSE_code.setup import setup_case_files, path_definition
from PSSE_code.ppc_flags import set_ppc_flags

# =========================================================================================
# SAMPLE PARAMETERS -- edit these to match your real case (rank, P0, Qref0, RefFlag/Fflag/Qflag).
# Machines are sized the same way debug_dispatch_adapter.py sizes them: 3 IBRs (300 MW / 120 Mvar
# each) + 1 SVG (100 Mvar), 900 MW of inverter capacity, comfortably above P0=0.6 * Pn=1120 MW.
# =========================================================================================
SAMPLE_MACHINES = [
    dict(bus=101, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=102, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=103, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=104, id='1', p=0.0, q=0.0, pmax=0.0,   qmax=100.0, qmin=-100.0),   # SVG
]

# RefFlag/Fflag left as None -> derived from Qmode/Pmode by set_ppc_flags, same as a case sheet
# that leaves those columns blank (the common case).
SAMPLE_CASE = dict(rank=201, Name='Case_201_ramp_up_1p0', P0=0.6, Qref0=0.15, SCR0=5.0, XR0=10.0,
                    U0=1.0, Qmode='q(u)', Pmode='lfsm', RefFlag=None, Fflag=None, Qflag=None)

# Same case, but with RefFlag/Fflag/Qflag given explicitly in the case sheet (as your Koppal case
# may do) -- included to show the ordering holds either way; set_ppc_flags only changes WHERE the
# flag values come from, never WHEN they are written relative to load_psse_model()'s snap() call.
SAMPLE_CASE_EXPLICIT_FLAGS = dict(SAMPLE_CASE, rank=202, Name='Case_202_explicit_flags',
                                   RefFlag=0, Fflag=1, Qflag=None)


# =====================================================================================
def _run_and_show_order(case_overrides: dict, label: str) -> None:
    section(f"load_psse_model()  then  set_ppc_flags()  --  {label}")

    # MOCK mode never opens these -- MockPsspy only records the filename string. Real .sav/.dyr
    # paths here would not change anything below; see the module docstring's REAL-mode section
    # (and debug_real_case() further down) for where your actual files go.
    folder = tempfile.mkdtemp(prefix="debug_snap_vs_ppc_flags_")
    sav_path = os.path.join(folder, "MTB_case.sav")
    dyr_path = os.path.join(folder, "MTB_case.dyr")

    env = make_mock(machines=SAMPLE_MACHINES, config_overrides=dict(dllPathDirs=[]))
    case = make_case(**case_overrides)

    # ---- the exact two calls execute_psse.main() makes, lines 99 and 108, in that order ----
    PSSESetupFunctionsFinal.load_psse_model(env['setup'], case, sav_path, dyr_path, env['config'])
    calls_inside_load_psse_model = len(env['psspy'].calls)          # <-- boundary: load_psse_model has now returned
    set_ppc_flags(env['setup'], case)

    calls = env['psspy'].calls
    snap_index = next(i for i, c in enumerate(calls) if c[0] == 'snap')
    icon_write_indices = [i for i, c in enumerate(calls)
                           if c[0] in ('change_cctbusomod_icon', 'change_wnmod_icon')]

    print(f"\n  Total psspy calls made: {len(calls)}")
    print(f"  load_psse_model() made calls [0 .. {calls_inside_load_psse_model - 1}], then returned.")
    print(f"  set_ppc_flags() then made calls [{calls_inside_load_psse_model} .. {len(calls) - 1}].\n")

    for i, c in enumerate(calls):
        name = c[0]
        tag = ""
        if i == snap_index:
            tag = "   <-- psspy.snap(...) -- the .snp FILE IS WRITTEN HERE (sim_functions_psse.py:216)"
        elif i in icon_write_indices:
            tag = "   <-- RefFlag/Fflag/Qflag ICON write (set_ppc_flags, via PSSE_code/setup.py:_apply_icon_setting)"
        if i == calls_inside_load_psse_model:
            print("  " + "-" * 74)
            print("  ^^^ load_psse_model() has returned to execute_psse.main() at this point ^^^")
        print(f"  [{i:3d}] {name}{tag}")

    print(f"\n  CONCLUSION: snap() is call #{snap_index}. The ICON write(s) are call(s) "
          f"{icon_write_indices}. Since {min(icon_write_indices)} > {snap_index}, the ICON "
          f"correction is written strictly AFTER the snapshot was already saved -- for this case, "
          f"and for every case, because that is the fixed order execute_psse.main() calls them in.")


# =====================================================================================
def debug_snap_before_ppc_flags():
    _run_and_show_order(SAMPLE_CASE, "flags derived from Qmode/Pmode (blank RefFlag/Fflag columns)")
    # SAMPLE OUTPUT (verified -- exact call list will vary slightly with the mock's internal
    # dispatch/read-back calls, but the ordering is what matters):
    #   Total psspy calls made: 86
    #   load_psse_model() made calls [0 .. 80], then returned.
    #   set_ppc_flags() then made calls [81 .. 85].
    #   ...
    #   [ 78] snap   <-- psspy.snap(...) -- the .snp FILE IS WRITTEN HERE (sim_functions_psse.py:216)
    #   [ 79] progress_output
    #   [ 80] delete_all_plot_channels
    #   ----------------------------------------------------------------------
    #   ^^^ load_psse_model() has returned to execute_psse.main() at this point ^^^
    #   [ 81] change_cctbusomod_icon   <-- RefFlag/Fflag/Qflag ICON write (...)
    #   [ 82] change_cctbusomod_icon   <-- RefFlag/Fflag/Qflag ICON write (...)
    #   [ 83] cctmind_buso
    #   [ 84] dsival
    #   [ 85] dsival
    #
    #   CONCLUSION: snap() is call #78. The ICON write(s) are call(s) [81, 82]. Since 81 > 78, the
    #   ICON correction is written strictly AFTER the snapshot was already saved -- for this case,
    #   and for every case, because that is the fixed order execute_psse.main() calls them in.


# =====================================================================================
def debug_snap_before_ppc_flags_explicit_flags():
    _run_and_show_order(SAMPLE_CASE_EXPLICIT_FLAGS,
                         "flags given explicitly in the case sheet (RefFlag=0, Fflag=1)")
    # SAMPLE OUTPUT (verified -- fewer total calls than the case above because an explicit RefFlag/
    # Fflag pins Q at the machines earlier in set_dispatch's loop, but the ORDERING is identical --
    # confirming set_ppc_flags only changes where the flag values come FROM, never the ordering):
    #   Total psspy calls made: 45
    #   load_psse_model() made calls [0 .. 39], then returned.
    #   set_ppc_flags() then made calls [40 .. 44].
    #   ...
    #   [ 37] snap   <-- psspy.snap(...) -- the .snp FILE IS WRITTEN HERE (sim_functions_psse.py:216)
    #   [ 38] progress_output
    #   [ 39] delete_all_plot_channels
    #   ----------------------------------------------------------------------
    #   ^^^ load_psse_model() has returned to execute_psse.main() at this point ^^^
    #   [ 40] change_cctbusomod_icon   <-- RefFlag/Fflag/Qflag ICON write (...)
    #   [ 41] change_cctbusomod_icon   <-- RefFlag/Fflag/Qflag ICON write (...)
    #
    #   CONCLUSION: snap() is call #37. The ICON write(s) are call(s) [40, 41]. Since 40 > 37, the
    #   ICON correction is written strictly AFTER the snapshot was already saved.


# =====================================================================================
# REAL mode -- runs against YOUR actual config.ini, Excel case sheet, and base .sav/.dyr files.
# Requires PSS/E installed/licensed on this machine. See the module docstring's "HOW TO USE --
# REAL mode" section above before using this.
# =====================================================================================
def debug_real_case(case_rank, config_path=None):
    """
    Runs load_psse_model() then set_ppc_flags() for REAL, for the case whose Excel sheet 'rank'
    column equals case_rank, using your real config.ini (and, through it, your real base .sav and
    .dyr -- 'Base model PSSE sav' / 'Base model PSSE dyr' -- and your real Excel case sheet).

    Prints the RefFlag ICON value read back immediately after load_psse_model() returns (i.e. the
    value the just-written .snp actually captured) and again after set_ppc_flags() runs, so you can
    see the correction happen with your own eyes, on your own model, exactly where the MOCK version
    above shows it happening in the call list.
    """
    section(f"REAL mode -- case rank {case_rank}")

    env = connect_real(config_path=config_path)          # your real config.ini + Excel sheet + PSS/E
    config = env['config']
    plantSettings = env['plantSettings']
    setup = env['setup']

    case = next((c for c in env['cases'] if c.rank == case_rank), None)
    if case is None:
        raise ValueError(f"No case with rank={case_rank} found in {config.sheetPath}")

    # Exactly what execute_psse.main() does at lines 69 and 85 to get this case's .sav/.dyr paths --
    # this is where your real files enter: config.ini's base .sav/.dyr, copied into
    # PSSE_cases/case_<rank>/ under mtb_code_path (config.ini's 'Folder path PSSE').
    mtb_code_path, _, psse_mtb_sav_path, psse_mtb_dyr_path = path_definition(config)
    sav_case_path, dyr_case_path, case_folder_path, status_message = setup_case_files(
        mtb_code_path, case, psse_mtb_dyr_path, psse_mtb_sav_path)
    kv(sav_case_path=sav_case_path, dyr_case_path=dyr_case_path, case_folder_path=case_folder_path,
       status_message=status_message)

    if not plantSettings.MultimachineEnable:
        print("[INFO] -- RefFlag read-back (like audit_ppc_flags) is only available with "
              "Multimachine Enable = True. Running load_psse_model() and set_ppc_flags() anyway, "
              "but skipping the before/after ICON read.")
        PSSESetupFunctionsFinal.load_psse_model(setup, case, sav_case_path, dyr_case_path, config)
        set_ppc_flags(setup, case)
        return

    # RefFlag's ICON INDEX (not its value) -- same formula set_ppc_flags/audit_ppc_flags use:
    # PSSE_code/ppc_flags.py, set_ppc_flags(): written["RefFlag"] = (ps.Qmode_icon_index + 1, ref)
    ref_flag_icon_index = plantSettings.Qmode_icon_index + 1

    def _read_ref_flag():
        # Mirrors PSSE_code/ppc_flags.py's audit_ppc_flags() read-back exactly.
        ierr, first_icon = setup.psspy.cctmind_buso(plantSettings.PPC_bus, str(plantSettings.PPC_model_name), 'ICON')
        if ierr != 0:
            print(f"[INFO] -- cctmind_buso ierr={ierr}, cannot read RefFlag back.")
            return None
        ierr, in_model = setup.psspy.dsival('ICON', first_icon + ref_flag_icon_index - 1)
        return in_model if ierr == 0 else None

    # ---- the exact two calls execute_psse.main() makes, lines 99 and 108, in that order ----
    PSSESetupFunctionsFinal.load_psse_model(setup, case, sav_case_path, dyr_case_path, config)

    icon_value_before = _read_ref_flag()
    print(f"\n  RefFlag ICON value right after load_psse_model() returns (this is what the .snp "
          f"you just saved actually contains): {icon_value_before}")

    set_ppc_flags(setup, case)

    icon_value_after = _read_ref_flag()
    print(f"  RefFlag ICON value right after set_ppc_flags() runs (this is what a LATER snap, or "
          f"the running dynamics, would see): {icon_value_after}")

    if icon_value_before != icon_value_after:
        print(f"\n  CONFIRMED on your real model: the .snp saved inside load_psse_model() captured "
              f"{icon_value_before}, not the corrected {icon_value_after} that set_ppc_flags() wrote "
              f"afterwards.")
    else:
        print(f"\n  On this case the two values happen to be equal ({icon_value_before}) -- rerun "
              f"with a case whose Qmode/Pmode (or RefFlag column) actually changes the flag to see "
              f"the difference, or check the .dyr's own default for this ICON.")


if __name__ == "__main__":
    debug_snap_before_ppc_flags()
    debug_snap_before_ppc_flags_explicit_flags()

    # ---- REAL mode: uncomment on the machine that has PSS/E installed and licensed ----
    # Run this as a SEPARATE `python Debug_tools/debug_snap_vs_ppc_flags.py` invocation with only
    # the block below active (comment out the two MOCK calls above first) -- see "pick ONE mode per
    # Python run" in Debug_tools/README.md.
    #
    # debug_real_case(case_rank=27)   # or whichever case rank you want to check, e.g. the Koppal case
    #
    # If your config.ini is not in the default location, pass it explicitly:
    # debug_real_case(case_rank=27, config_path=r"C:\Users\yvmsp\...\config.ini")
