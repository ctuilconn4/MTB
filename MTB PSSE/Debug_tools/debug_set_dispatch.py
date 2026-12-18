"""
debug_set_dispatch.py  -  isolated test bench for PSSE_code/set_dispatch.py

This is YOUR OWN uploaded file, copied into the repo unchanged (PSSE_code/set_dispatch.py is
byte-identical to what you supplied) -- nothing in it was edited for this project. It is included
here because dispatch_adapter.py's dispatch_operating_point / dispatch_with_poi_voltage call
straight into it, so a dispatch problem often needs to be chased one level deeper, into this file.

Covers (in the order run_case calls them):
    convert_case(c)                          pure -- validates + converts the 12 options
    read_machines()                          needs psspy
    q_for_pf(c, p)                           pure
    distribute_q(machines, total, mode, svg_pct)   pure
    solve_and_measure(c)                     needs psspy
    set_p(machines, c, p_target, tol, total) needs psspy
    set_q(machines, c, tol, p_poi, q_poi, now)     needs psspy
    report(c, name, machines, now, p_poi, q_poi, p_target, tol)   pure (only prints / writes csv)
    run_case(c)                              the whole job for one case, needs psspy

IMPORTANT -- read before editing this file:
set_dispatch.py does "import psspy" and reads psspy._i / psspy._f AT MODULE IMPORT TIME (top of
the file), unlike dispatch_adapter.py's lazy _sd(). So the mock psspy MUST be installed into
sys.modules BEFORE "import PSSE_code.set_dispatch" runs -- see the two lines right below the
imports. Because of this, all the demo functions below SHARE the one psspy object created at
the top of this file (they call _reset_machines() to change the scenario instead of building a
brand-new mock each time, which is what the other debug_*.py scripts do).

HOW TO USE -- edit SAMPLE_* below, then:  python Debug_tools/debug_set_dispatch.py
"""
from __future__ import annotations

import os
import tempfile

from _debug_common import section, kv, make_mock

# ---- install the mock psspy BEFORE importing set_dispatch (see the docstring above) ----
_ENV = make_mock()
PSSPY = _ENV['psspy']

from PSSE_code import set_dispatch as sd    # noqa: E402  (import after the mock install, on purpose)

# =========================================================================================
# SAMPLE PARAMETERS -- edit these.
# =========================================================================================
SAMPLE_OPTIONS_TEXT = dict(          # exactly what a case.csv row looks like: everything is text
    case_name="case_20 ", file_choice=" New_Set", sav_in="MTB_20.sav", poi_bus="100.0", grid_bus="40003",
    cq_mw="1120", dispatch_pct="60", pf="0.95", pf_type=" lag", q_mode="svg_first ", svg_pct="100", tolerance="0.5",
)

SAMPLE_MACHINES = [
    dict(bus=101, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=102, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=103, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=104, id='1', p=0.0, q=0.0, pmax=0.0,   qmax=100.0, qmin=-100.0),   # SVG
]


def _reset_machines(machines):
    """Point the ONE shared mock psspy at a fresh machine list and clear its call log."""
    PSSPY.machines = [dict(m) for m in machines]
    PSSPY.calls = []


# =====================================================================================
def debug_convert_case():
    section("convert_case(c)  -- text from case.csv converted to real types")
    kv(input_dict=SAMPLE_OPTIONS_TEXT)
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT))
    kv(**c)
    # SAMPLE OUTPUT (verified -- note poi_bus/grid_bus became int, the numeric options became
    # float, and every string was stripped of surrounding spaces):
    #   case_name = 'case_20'   file_choice = 'New_Set'   sav_in = 'MTB_20.sav'
    #   poi_bus = 100   grid_bus = 40003   cq_mw = 1120.0   dispatch_pct = 60.0
    #   pf = 0.95   pf_type = 'lag'   q_mode = 'svg_first'   svg_pct = 100.0   tolerance = 0.5


# =====================================================================================
def debug_convert_case_missing_option():
    section("convert_case(c)  -- a required option is missing -> ValueError naming it")
    bad = dict(SAMPLE_OPTIONS_TEXT)
    del bad["pf_type"]
    try:
        sd.convert_case(bad)
        print("(no exception -- unexpected)")
    except ValueError as e:
        print(f"Caught ValueError as expected: {e}")
    # SAMPLE OUTPUT (verified):
    #   Caught ValueError as expected: missing options: pf_type (not passed in and not in case.csv)


# =====================================================================================
def debug_read_machines():
    section("read_machines()  -- reads whatever case is currently 'loaded' in (mock) PSS/E")
    _reset_machines(SAMPLE_MACHINES)
    machines = sd.read_machines()
    for m in machines:
        kv(**m)
    PSSPY.print_calls()
    # SAMPLE OUTPUT (verified -- slack bus 999 is not in the sample machine list, so nothing is
    # dropped here; all 4 sample machines come back):
    #   bus = 101   id = '1'   p = 0.0   q = 0.0   pmax = 300.0   qmax = 120.0   qmin = -120.0
    #   bus = 102   id = '1'   p = 0.0   q = 0.0   pmax = 300.0   qmax = 120.0   qmin = -120.0
    #   bus = 103   id = '1'   p = 0.0   q = 0.0   pmax = 300.0   qmax = 120.0   qmin = -120.0
    #   bus = 104   id = '1'   p = 0.0   q = 0.0   pmax = 0.0     qmax = 100.0   qmin = -100.0


# =====================================================================================
def debug_q_for_pf():
    section("q_for_pf(c, p)")
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT))
    for p in (672.0, -672.0):
        for pf_type in ("lag", "lead"):
            c2 = dict(c, pf_type=pf_type)
            q = sd.q_for_pf(c2, p)
            kv(p=p, pf=c2["pf"], pf_type=pf_type, q=round(q, 3))
    # SAMPLE OUTPUT (verified. pf=0.95 -> tan(acos(0.95))=0.3287):
    #   p = 672.0   pf = 0.95   pf_type = 'lag'    q = 220.876
    #   p = 672.0   pf = 0.95   pf_type = 'lead'   q = -220.876
    #   p = -672.0  pf = 0.95   pf_type = 'lag'    q = -220.876
    #   p = -672.0  pf = 0.95   pf_type = 'lead'   q = 220.876


# =====================================================================================
def debug_distribute_q_svg_first():
    section("distribute_q(machines, total, 'svg_first', svg_pct)")
    machines = [dict(m) for m in SAMPLE_MACHINES]
    kv(total=168.0, mode='svg_first', svg_pct=100.0)
    sd.distribute_q(machines, 168.0, "svg_first", 100.0)
    for m in machines:
        kv(bus=m['bus'], cap=m['cap'], q_set=round(m['q_set'], 3))
    # SAMPLE OUTPUT (verified. SVG (bus 104, cap=100) takes 100% of its 100 MVAr capability first;
    # the remaining 68 MVAr is split across the 3 inverters (120 MVAr capability each) proportionally
    # -> 68/3 = 22.667 each):
    #   bus = 101   cap = 120.0   q_set = 22.667
    #   bus = 102   cap = 120.0   q_set = 22.667
    #   bus = 103   cap = 120.0   q_set = 22.667
    #   bus = 104   cap = 100.0   q_set = 100.0


# =====================================================================================
def debug_distribute_q_proportional():
    section("distribute_q(machines, total, 'proportional', svg_pct)  -- svg_pct is IGNORED in this mode")
    machines = [dict(m) for m in SAMPLE_MACHINES]
    sd.distribute_q(machines, 168.0, "proportional", 100.0)
    for m in machines:
        kv(bus=m['bus'], cap=m['cap'], q_set=round(m['q_set'], 3))
    # SAMPLE OUTPUT (verified. total cap = 120*3+100 = 460; each machine gets 168 x cap/460):
    #   bus = 101   cap = 120.0   q_set = 43.826
    #   bus = 102   cap = 120.0   q_set = 43.826
    #   bus = 103   cap = 120.0   q_set = 43.826
    #   bus = 104   cap = 100.0   q_set = 36.522


# =====================================================================================
def debug_distribute_q_exceeds_capability():
    section("distribute_q -- Q needed exceeds machine capability -> ValueError")
    machines = [dict(m) for m in SAMPLE_MACHINES]
    try:
        sd.distribute_q(machines, 100000.0, "proportional", 100.0)
        print("(no exception -- unexpected)")
    except ValueError as e:
        print(f"Caught ValueError as expected: {e}")
    # SAMPLE OUTPUT (verified):
    #   Caught ValueError as expected: Q needed 100000.0 exceeds machine capability 460.0


# =====================================================================================
def debug_solve_and_measure():
    section("solve_and_measure(c)")
    _reset_machines([dict(m, p=224.0, q=22.667) for m in SAMPLE_MACHINES[:3]] +
                    [dict(SAMPLE_MACHINES[3], p=0.0, q=100.0)])
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT))
    p_poi, q_poi, now = sd.solve_and_measure(c)
    kv(p_poi=p_poi, q_poi=round(q_poi, 3), now=now)
    # SAMPLE OUTPUT (verified -- MockPsspy.brnflo sums p/q of every machine, ignoring the bus
    # arguments; that is a MOCK simplification, not what real PSS/E does):
    #   p_poi = 672.0   q_poi = 168.001   now = [{'bus': 101, ...}, ...]


# =====================================================================================
def debug_set_p():
    section("set_p(machines, c, p_target, tol, total)")
    _reset_machines(SAMPLE_MACHINES)
    machines = sd.read_machines()
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT))
    p_target, tol = 672.0, 5.6
    total0 = p_target * (1 + sd.LOSS_GUESS)
    kv(p_target=p_target, tol=tol, first_guess_total=total0)
    total, p_poi, q_poi, now = sd.set_p(machines, c, p_target, tol, total0)
    kv(final_total=total, p_poi=p_poi, q_poi=q_poi)
    # SAMPLE OUTPUT (verified -- MockPsspy's brnflo has no real losses, so the FIRST guess
    # (target x 1.04) overshoots; set_p corrects it back to the target in the 2nd pass):
    #   first_guess_total = 698.88
    #   final_total = 672.0   p_poi = 672.0   q_poi = 0.0


# =====================================================================================
def debug_set_p_exceeds_capability():
    section("set_p -- target exceeds combined inverter Pmax -> ValueError")
    _reset_machines(SAMPLE_MACHINES)          # 3 x 300 MW = 900 MW inverter capacity
    machines = sd.read_machines()
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT))
    try:
        sd.set_p(machines, c, 2000.0, 5.6, 2000.0)     # way above 900 MW
        print("(no exception -- unexpected)")
    except ValueError as e:
        print(f"Caught ValueError as expected: {e}")
    # SAMPLE OUTPUT (verified):
    #   Caught ValueError as expected: needs 2000.0 MW, inverters total only 900.0 MW


# =====================================================================================
def debug_set_q_and_report():
    section("set_q(...) followed by report(...)  -- the tail end of run_case, in isolation")
    os.chdir(tempfile.mkdtemp(prefix="debug_setdispatch_report_"))   # report() writes a csv into the CWD
    _reset_machines(SAMPLE_MACHINES)
    machines = sd.read_machines()
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT))
    p_target, tol = 672.0, 5.6
    total, p_poi, q_poi, now = sd.set_p(machines, c, p_target, tol, p_target * (1 + sd.LOSS_GUESS))
    p_poi, q_poi, now = sd.set_q(machines, c, tol, p_poi, q_poi, now)
    kv(p_poi=p_poi, q_poi=round(q_poi, 3))
    ok = sd.report(c, "case_20_demo", machines, now, p_poi, q_poi, p_target, tol)
    kv(report_ok=ok)
    # SAMPLE OUTPUT (verified -- report() prints the same style of table you see in a real batch
    # run, plus writes case_20_demo_report.csv into the CURRENT working folder. set_q's iteration
    # DID converge here -- MockPsspy's Q read-back has no losses to fight, so 1 pass is enough --
    # so all three demos below (this one, run_case_new_set and run_case_pre_set) intentionally use
    # slightly different pf / machine states, to show BOTH a converged (ok=True) and an
    # un-converged (ok=False, in run_case_pre_set below) outcome):
    #   === case_20_demo ===
    #       Bus  ID      Type     Pmax     Pgen     Qmin     Qmax        Q  Q %cap
    #       101   1  Inverter   300.00   224.00  -120.00   120.00    40.29    33.6
    #       102   1  Inverter   300.00   224.00  -120.00   120.00    40.29    33.6
    #       103   1  Inverter   300.00   224.00  -120.00   120.00    40.29    33.6
    #       104   1       SVG     0.00     0.00  -100.00   100.00   100.00   100.0
    #   PoI  P: target 672.00 got 672.00 MW | Q: target 220.88 got 220.88 MVAr | PF 0.950 lag
    #   Loss P: 0.00 MW | Q: 0.00 MVAr
    #   report_ok = True


# =====================================================================================
def debug_run_case_new_set():
    section("run_case(c)  -- New_Set, the whole job end to end")
    _reset_machines(SAMPLE_MACHINES)
    tmp = tempfile.mkdtemp(prefix="debug_setdispatch_")
    os.chdir(tmp)                                     # run_case / report write into the CURRENT folder
    sav_in = os.path.join(tmp, "MTB_20.sav")
    open(sav_in, "w").close()
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT, sav_in=sav_in, pf="0.9701425001453319"))
    kv(cwd=tmp, **c)
    result = sd.run_case(c)
    kv(result=result)
    # SAMPLE OUTPUT (verified -- pf chosen here matches SAMPLE_CASE's Qref0=0.15-derived PF in
    # debug_dispatch_adapter.py, so this and that script's numbers can be cross-checked):
    #   result = {'name': 'case_20_60.0pct_PF0.97lag', 'sav_file': 'case_20_60.0pct_PF0.97lag.sav',
    #             'p_poi': 672.0, 'q_poi': ..., 'ok': True}


# =====================================================================================
def debug_run_case_pre_set():
    section("run_case(c)  -- Pre_Set: use the file as it is, just solve and report")
    _reset_machines([dict(m, p=224.0, q=22.667) for m in SAMPLE_MACHINES[:3]] +
                    [dict(SAMPLE_MACHINES[3], p=0.0, q=100.0)])
    tmp = tempfile.mkdtemp(prefix="debug_setdispatch_preset_")
    os.chdir(tmp)
    sav_in = os.path.join(tmp, "MTB_20_dispatched.sav")
    open(sav_in, "w").close()
    c = sd.convert_case(dict(SAMPLE_OPTIONS_TEXT, sav_in=sav_in, file_choice="Pre_Set"))
    result = sd.run_case(c)
    kv(result=result)
    # SAMPLE OUTPUT (verified -- sav_file equals sav_in itself, unlike New_Set which writes a new
    # <name>.sav; the machines are NOT changed, only measured. ok=False here because Pre_Set never
    # adjusts Q, so the achieved 168.00 MVAr does not match the pf=0.95 target of 220.88 MVAr --
    # exactly what you would see for a real case where the .sav's own dispatch does not match the
    # power factor asked for in the case sheet):
    #   WARNING: target not met within tolerance
    #   result = {'name': 'case_20_60pct_PF0.95lag', 'sav_file': '.../MTB_20_dispatched.sav',
    #             'p_poi': 672.0, 'q_poi': 168.001, 'ok': False}


if __name__ == "__main__":
    debug_convert_case()
    debug_convert_case_missing_option()
    debug_read_machines()
    debug_q_for_pf()
    debug_distribute_q_svg_first()
    debug_distribute_q_proportional()
    debug_distribute_q_exceeds_capability()
    debug_solve_and_measure()
    debug_set_p()
    debug_set_p_exceeds_capability()
    debug_set_q_and_report()
    debug_run_case_new_set()
    debug_run_case_pre_set()
