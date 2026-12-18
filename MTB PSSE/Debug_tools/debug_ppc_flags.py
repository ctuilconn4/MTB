"""
debug_ppc_flags.py  -  isolated test bench for PSSE_code/ppc_flags.py

Covers:
    legacy_flags_from_modes(case)
    set_ppc_flags(setup, case)
    audit_ppc_flags(setup, case, written)     (called automatically by set_ppc_flags, and shown alone too)
    add_case_dyr_blocks(dyr_case_path, case, config)

HOW TO USE -- edit SAMPLE_* below, then:  python Debug_tools/debug_ppc_flags.py
"""
from __future__ import annotations

import os
import tempfile

from _debug_common import section, kv, make_case, make_mock, make_config
from PSSE_code.ppc_flags import legacy_flags_from_modes, set_ppc_flags, audit_ppc_flags, add_case_dyr_blocks

# =========================================================================================
# SAMPLE PARAMETERS -- edit these. Qmode / Pmode text must be one of case_setup.QMODES / PMODES
# (lower-cased): Qmode in {'q','q(u)','pf','qmode3'...}, Pmode in {'no p(f)','lfsm','fsm',...}.
# =========================================================================================
SAMPLE_CASE_Q = dict(rank=8, Name='Case_8_qu_mode', Qmode='q(u)', Pmode='lfsm',
                     RefFlag=None, Fflag=None, Qflag=None)          # flags left blank -> derived from Qmode/Pmode
SAMPLE_CASE_PF = dict(rank=9, Name='Case_9_pf_mode', Qmode='pf', Pmode='no p(f)',
                      RefFlag=None, Fflag=None, Qflag=None)
SAMPLE_CASE_EXPLICIT = dict(rank=10, Name='Case_10_explicit_flags', Qmode='q(u)', Pmode='lfsm',
                            RefFlag=2, Fflag=0, Qflag=1)            # case sheet overrides the derived values


# =====================================================================================
def debug_legacy_flags_from_modes():
    section("legacy_flags_from_modes(case)  -- the q(u)/pf swap fix, in isolation")
    for label, overrides in [("q(u) + lfsm", SAMPLE_CASE_Q), ("pf + no p(f)", SAMPLE_CASE_PF)]:
        case = make_case(**overrides)
        ref, fflag = legacy_flags_from_modes(case)
        kv(case=label, Qmode=case.Qmode, Pmode=case.Pmode, RefFlag_derived=ref, Fflag_derived=fflag)
    # SAMPLE OUTPUT (verified):
    #   case = 'q(u) + lfsm'    Qmode = 'q(u)'   Pmode = 'lfsm'     RefFlag_derived = 1   Fflag_derived = 1
    #   case = 'pf + no p(f)'   Qmode = 'pf'     Pmode = 'no p(f)'  RefFlag_derived = 2   Fflag_derived = 0
    # (RefFlag 1 = voltage/q(u) control, RefFlag 2 = power-factor control -- the CORRECTED mapping;
    #  the old set_Q_mode wrote these two numbers the other way round.)


# =====================================================================================
def debug_set_ppc_flags_derived():
    section("set_ppc_flags(setup, case)  -- flags DERIVED from Qmode/Pmode (case leaves them blank)")
    env = make_mock()
    case = make_case(**SAMPLE_CASE_Q)
    kv(Qmode=case.Qmode, Pmode=case.Pmode, RefFlag=case.RefFlag, Fflag=case.Fflag, Qflag=case.Qflag)
    written = set_ppc_flags(env['setup'], case)
    kv(written=written)
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified. Qmode_icon_index=5 -> RefFlag written to ICON 6; Pmode_icon_index=6
    # -> Fflag written to ICON 7; Qflag not written because neither the case nor the sample plant
    # settings gives a 'Qflag ICON index'):
    #   [INFO] -- PPC RefFlag: ICON 6 = 1
    #   [INFO] -- PPC Fflag: ICON 7 = 1
    #       flag      Excel    written   in model
    #       RefFlag   None     1         1
    #       Fflag     None     1         1
    #   written = {'RefFlag': (6, 1), 'Fflag': (7, 1)}
    #   psspy.change_cctbusomod_icon(40003, 'HPLNTDU', 6, 1)
    #   psspy.change_cctbusomod_icon(40003, 'HPLNTDU', 7, 1)
    #   psspy.cctmind_buso(40003, 'HPLNTDU', 'ICON')
    #   psspy.dsival('ICON', 6)
    #   psspy.dsival('ICON', 7)


# =====================================================================================
def debug_set_ppc_flags_explicit_with_qflag():
    section("set_ppc_flags(setup, case)  -- case gives RefFlag/Fflag/Qflag explicitly")
    env = make_mock(plant_overrides=dict(Qflag_icon_index=34))       # Settings sheet HAS the Qflag row
    case = make_case(**SAMPLE_CASE_EXPLICIT)
    kv(RefFlag=case.RefFlag, Fflag=case.Fflag, Qflag=case.Qflag)
    written = set_ppc_flags(env['setup'], case)
    kv(written=written)
    # SAMPLE OUTPUT (verified. Qflag_icon_index=34 in the Settings sheet -> written to ICON 35):
    #   [INFO] -- PPC RefFlag: ICON 6 = 2
    #   [INFO] -- PPC Fflag: ICON 7 = 0
    #   [INFO] -- PPC Qflag: ICON 35 = 1
    #       flag      Excel    written   in model
    #       RefFlag   2        2         2
    #       Fflag     0        0         0
    #       Qflag     1        1         1
    #   written = {'RefFlag': (6, 2), 'Fflag': (7, 0), 'Qflag': (35, 1)}


# =====================================================================================
def debug_set_ppc_flags_qflag_zero_rejected():
    section("set_ppc_flags(setup, case)  -- Qflag = 0 is REFUSED (disconnects the reactive power loop)")
    env = make_mock()
    case = make_case(**dict(SAMPLE_CASE_EXPLICIT, Qflag=0))
    try:
        set_ppc_flags(env['setup'], case)
        print("(no exception raised -- unexpected)")
    except ValueError as e:
        print(f"Caught ValueError as expected: {e}")
    # SAMPLE OUTPUT (verified):
    #   Caught ValueError as expected: case 10: Qflag = 0 is not allowed (it disconnects the
    #   reactive power loop of the PPC).


# =====================================================================================
def debug_set_ppc_flags_no_mapping():
    section("set_ppc_flags(setup, case)  -- Qmode with NO RefFlag mapping (qmode3/4/5 -> ref=None)")
    env = make_mock()
    case = make_case(rank=11, Qmode='qmode3', Pmode='lfsm', RefFlag=None, Fflag=None, Qflag=None)
    written = set_ppc_flags(env['setup'], case)
    kv(written=written)
    # SAMPLE OUTPUT (verified -- qmode3 maps to q_mode=3, which legacy_flags_from_modes' ref dict
    # {0:0,1:1,2:2} does not cover, so ref=None and RefFlag is skipped, not written as 0 or crashed):
    #   [INFO] -- Qmode 'qmode3' has no RefFlag defined: RefFlag not written.
    #   [INFO] -- PPC Fflag: ICON 7 = 1
    #   written = {'Fflag': (7, 1)}


# =====================================================================================
def debug_audit_ppc_flags_mismatch():
    section("audit_ppc_flags -- shows a MISMATCH between what was written and what PSS/E reports back")
    env = make_mock()
    case = make_case(**SAMPLE_CASE_EXPLICIT)
    written = {"RefFlag": (6, 2)}
    # tamper with the model's own record so the read-back disagrees with what was "written"
    env['psspy']._icons[6] = 99
    audit_ppc_flags(env['setup'], case, written)
    # SAMPLE OUTPUT (verified):
    #       flag      Excel    written   in model
    #       RefFlag   2        2         99   <-- differs


# =====================================================================================
def debug_add_case_dyr_blocks():
    section("add_case_dyr_blocks(dyr_case_path, case, config)")
    folder = tempfile.mkdtemp(prefix="debug_ffr_")
    template_path = os.path.join(folder, "ffr_template.dyr")
    dyr_path = os.path.join(folder, "case_12.dyr")
    with open(template_path, "w") as f:
        f.write("40003 'FFR_MODEL' 1 0.5 10.0 /\n")           # illustrative -- use your real FFR record(s)
    with open(dyr_path, "w") as f:
        f.write("40003 'HPLNTDU' 1  1 1 1 500 1120 400 /\n")   # illustrative -- the case's existing dyr content
    case = make_case(rank=12, FFR=1)
    config = make_config(ffr_template_path=template_path)
    kv(dyr_case_path=dyr_path, FFR=case.FFR, ffr_template_path=template_path)
    added = add_case_dyr_blocks(dyr_path, case, config)
    kv(block_added=added, dyr_file_now=open(dyr_path).read())
    added_again = add_case_dyr_blocks(dyr_path, case, config)      # calling twice must not duplicate the block
    kv(block_added_second_call=added_again)
    # SAMPLE OUTPUT (verified):
    #   [INFO] -- FFR model appended to the dyr file of case 12
    #   block_added = True
    #   dyr_file_now = "40003 'HPLNTDU' 1  1 1 1 500 1120 400 /\n\n40003 'FFR_MODEL' 1 0.5 10.0 /\n"
    #   [INFO] -- FFR block already present in .../case_12.dyr
    #   block_added_second_call = False


# =====================================================================================
def debug_add_case_dyr_blocks_no_ffr():
    section("add_case_dyr_blocks -- case.FFR = 0 (the common case): nothing happens")
    case = make_case(rank=13, FFR=0)
    config = make_config()
    added = add_case_dyr_blocks("/does/not/matter.dyr", case, config)
    kv(block_added=added)
    # SAMPLE OUTPUT (verified -- the file path is never even opened when FFR is off):
    #   block_added = False


if __name__ == "__main__":
    debug_legacy_flags_from_modes()
    debug_set_ppc_flags_derived()
    debug_set_ppc_flags_explicit_with_qflag()
    debug_set_ppc_flags_qflag_zero_rejected()
    debug_set_ppc_flags_no_mapping()
    debug_audit_ppc_flags_mismatch()
    debug_add_case_dyr_blocks()
    debug_add_case_dyr_blocks_no_ffr()
