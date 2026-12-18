"""
debug_dispatch_adapter.py  -  isolated test bench for PSSE_code/dispatch_adapter.py

Covers every function in that file, in the same order load_psse_model calls them:
    apply_grid_source, read_generator_ratings, dispatch_generators_legacy,
    legacy_qref_to_pf, case_to_dispatch_options, collect_dispatch_outputs,
    check_machine_set, dispatch_operating_point, read_poi_voltage, dispatch_with_poi_voltage

HOW TO USE
    1. Edit the SAMPLE_* dicts below to the values you want to test (or the values you
       captured from a real, misbehaving run -- see _debug_common.py's docstring).
    2. Run:   python Debug_tools/debug_dispatch_adapter.py
       (MOCK mode by default -- no PSS/E needed. To use REAL PSS/E instead, see the
       "USE_REAL" flag below.)
    3. Each debug_xxx() function prints its inputs, runs the REAL production function
       (imported unmodified from PSSE_code.dispatch_adapter), and prints its outputs.
    4. Run only what you need by commenting out calls at the bottom (__main__ block).

A "SAMPLE OUTPUT" comment block sits under each function -- captured by actually running
this script in MOCK mode. Your own output will differ once you change SAMPLE_* values or
if the module logic ever changes; that is expected and useful (it shows what changed).
"""
from __future__ import annotations

from _debug_common import (
    section, kv, make_case, make_generator, make_generators_sample,
    make_plant_settings, make_config, make_mock,
)

# The real, unmodified production functions:
from PSSE_code.dispatch_adapter import (
    apply_grid_source, read_generator_ratings, dispatch_generators_legacy,
    legacy_qref_to_pf, case_to_dispatch_options, collect_dispatch_outputs,
    check_machine_set, dispatch_operating_point, read_poi_voltage, dispatch_with_poi_voltage,
)

USE_REAL = False   # False = MOCK mode (default, no PSS/E needed). True = see connect_real() below.

# =========================================================================================
# SAMPLE PARAMETERS -- edit these. They feed every debug_xxx() function below.
# =========================================================================================
SAMPLE_CASE = dict(
    rank=3, Name='Case_3_pf_export', P0=0.6, Qref0=0.15, SCR0=5.0, XR0=10.0, U0=1.0,
    # ---- CTUIL optional columns; set to None to mimic a blank cell in the case sheet ----
    P_POI=None, PF=None, PF_type=None, V_POI=None,
    Dispatch_mode=None, Q_dispatch=None,
)

# Only used by dispatch_with_poi_voltage: a case that ALSO asks for a POI voltage target.
SAMPLE_CASE_WITH_V_POI = dict(SAMPLE_CASE, rank=4, V_POI=1.03)

SAMPLE_SAV_IN = r"C:\Users\yvmsp\OneDrive\Attachments\Desktop\mtb_psse_dea_v2.0\PSSE_cases\case_3\MTB_3.sav"

# MockPsspy scenario: 3 IBRs (300 MW / 120 Mvar each) + 1 SVG (100 Mvar), all healthy.
# Sized so that dispatch_pct=60% of plantSettings.Pn=1120 MW (=672 MW, see SAMPLE_CASE below)
# comfortably fits inside the 900 MW of inverter capacity -- change these to test what
# happens when the target does NOT fit (set_p then raises ValueError, on purpose).
SAMPLE_MACHINES = [
    dict(bus=101, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=102, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=103, id='1', p=0.0, q=0.0, pmax=300.0, qmax=120.0, qmin=-120.0),
    dict(bus=104, id='1', p=0.0, q=0.0, pmax=0.0,   qmax=100.0, qmin=-100.0),   # SVG
]


def _env():
    """Fresh MOCK setup for one debug_xxx() call (a clean psspy call log each time)."""
    return make_mock(machines=[dict(m) for m in SAMPLE_MACHINES])


def _sample_sav_path():
    """
    A REAL (but empty) .sav file for the demos that touch the filesystem (collect_dispatch_outputs
    moves files, shutil.copy needs a source to exist). SAMPLE_SAV_IN above is the Windows path you
    would actually pass on your machine -- shown so the printed inputs look like a real call; this
    helper makes a throwaway file so the demo runs on any OS, in a case_<rank> folder as MTB expects.
    """
    import os, tempfile
    folder = os.path.join(tempfile.mkdtemp(prefix="debug_dispatch_"), "case_3")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "MTB_3.sav")
    open(path, "w").close()
    return path


# =====================================================================================
def debug_apply_grid_source():
    section("apply_grid_source(setup, case, e_pu=None)")
    env = _env()
    case = make_case(**SAMPLE_CASE)
    kv(SCR0=case.SCR0, XR0=case.XR0, U0=case.U0, e_pu_override=None)
    apply_grid_source(env['setup'], case)          # e_pu=None -> uses case.U0, the old behaviour
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (captured in MOCK mode with the defaults above; verified by actually running this file):
    #   psspy.plant_data(100, [-1], [1.0, -1.0])
    #   psspy.branch_data_3(100, 40003, '1', [1, 100, 1, 0, 0, 0],
    #                        [0.001777, 0.017769, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0],
    #                        [-1.0, -1.0, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], 'GridImp')
    # (bus numbers 100/40003 come from SAMPLE plant settings' Grid_impedance_branch_from/to_bus;
    #  Rg/Xg = 0.001777/0.017769 pu come from SCR0=5.0, XR0=10.0 via calculate_R_X_grid)


# =====================================================================================
def debug_read_generator_ratings():
    section("read_generator_ratings(setup, svg_aware=True)")
    env = _env()
    kv(svg_aware=True)
    read_generator_ratings(env['setup'], svg_aware=True)
    for g in env['plantSettings'].Generators:
        kv(name=g.name, bus=g.bus, kind=g.kind, vbase=g.vbase, mbase=g.mbase, pmax=g.pmax, qmax=g.qmax, qmin=g.qmin)
    # SAMPLE OUTPUT (verified):
    #   name = 'Generator 1'         bus = 101  kind = 'IBR'  vbase = 33.0  mbase = 300.0  pmax = 300.0  qmax = 120.0  qmin = -120.0
    #   name = 'Generator 2'         bus = 102  kind = 'IBR'  vbase = 33.0  mbase = 300.0  pmax = 300.0  qmax = 120.0  qmin = -120.0
    #   name = 'Generator 3'         bus = 103  kind = 'IBR'  vbase = 33.0  mbase = 300.0  pmax = 300.0  qmax = 120.0  qmin = -120.0
    #   name = 'Generator 4 (SVG)'   bus = 104  kind = 'SVG'  vbase = 33.0  mbase = 100.0  pmax = 0.0    qmax = 100.0  qmin = -100.0
    #   (SVG's mbase became 100.0 = max(|qmax|,|qmin|) instead of staying 0 -- see the function's docstring)


# =====================================================================================
def debug_dispatch_generators_legacy():
    section("dispatch_generators_legacy(setup, case)  -- OLD behaviour, kept for roll-back")
    env = _env()
    read_generator_ratings(env['setup'])            # legacy code still needs gen.pmax populated
    case = make_case(**SAMPLE_CASE)
    kv(P0=case.P0, Qref0=case.Qref0)
    dispatch_generators_legacy(env['setup'], case)
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified. P0=0.6, Qref0=0.15, each IBR mbase=300 -> PG=180 MW, QG=45 Mvar;
    # SVG mbase=100 [see read_generator_ratings above] -> PG=60, QG=15 -- but here read_generator_ratings
    # was called with svg_aware defaulting True, so mbase is already 100 for the SVG, gen 104):
    #   psspy.machine_data_3(101, '1', [-1,-1,-1,-1,-1,1,-1], [180.0, 45.0, 45.0, 45.0, -1.0, ...])
    #   psspy.machine_data_3(102, '1', [...], [180.0, 45.0, 45.0, 45.0, ...])
    #   psspy.machine_data_3(103, '1', [...], [180.0, 45.0, 45.0, 45.0, ...])
    #   psspy.machine_data_3(104, '1', [...], [0.0, 0.0, 0.0, 0.0, ...])     <- the KNOWN LIMIT: because
    #                                                                            THIS demo's SVG kept its
    #                                                                            original pmax=0.0 as "mbase"
    #                                                                            in the call above (mbase=gen.pmax,
    #                                                                            not gen.mbase -- read the note in
    #                                                                            dispatch_generators_legacy's own
    #                                                                            source: "old code used PMAX as
    #                                                                            mbase"), the SVG gets P=Q=0, i.e.
    #                                                                            it never shares reactive power --
    #                                                                            exactly the limitation this
    #                                                                            function's docstring describes.


# =====================================================================================
def debug_legacy_qref_to_pf():
    section("legacy_qref_to_pf(case)")
    for p0, qref0 in [(0.6, 0.15), (0.6, -0.15), (0.6, 0.0), (0.0, 0.2)]:
        case = make_case(P0=p0, Qref0=qref0)
        pf, pf_type = legacy_qref_to_pf(case)
        kv(P0=p0, Qref0=qref0, result=(round(pf, 4), pf_type))
    # SAMPLE OUTPUT:
    #   P0 = 0.6   Qref0 = 0.15    result = (0.9701, 'lag')
    #   P0 = 0.6   Qref0 = -0.15   result = (0.9701, 'lead')
    #   P0 = 0.6   Qref0 = 0.0     result = (1.0, 'lag')
    #   P0 = 0.0   Qref0 = 0.2     result = (1.0, 'lag')     <- P0<=0 short-circuits to unity PF


# =====================================================================================
def debug_case_to_dispatch_options():
    section("case_to_dispatch_options(setup, case, sav_in)")
    env = _env()
    case = make_case(**SAMPLE_CASE)
    opts = case_to_dispatch_options(env['setup'], case, SAMPLE_SAV_IN)
    kv(**opts)
    # SAMPLE OUTPUT (SAMPLE_CASE has PF=None -> derived from Qref0 via legacy_qref_to_pf):
    #   case_name = 'case_3'   file_choice = 'New_Set'   sav_in = '...MTB_3.sav'
    #   poi_bus = 100   grid_bus = 40003   cq_mw = 1120.0   dispatch_pct = 60.0
    #   pf = 0.9701...   pf_type = 'lag'   q_mode = 'svg_first'   svg_pct = 100.0   tolerance = 0.5


# =====================================================================================
def debug_collect_dispatch_outputs():
    section("collect_dispatch_outputs(result, case_folder)")
    import os, tempfile
    tmp = tempfile.mkdtemp(prefix="debug_collect_")
    sav = os.path.join(tmp, "case_3_60pct_PF0.97lag.sav")
    rpt = os.path.join(tmp, "case_3_60pct_PF0.97lag_report.csv")
    open(sav, "w").close()
    open(rpt, "w").close()
    os.chdir(tmp)                                    # set_dispatch writes into the CURRENT folder
    result = dict(name="case_3_60pct_PF0.97lag", sav_file="case_3_60pct_PF0.97lag.sav")
    case_folder = os.path.join(tmp, "case_3")
    kv(cwd=tmp, case_folder=case_folder)
    collect_dispatch_outputs(result, case_folder)
    kv(moved_into_case_folder=sorted(os.listdir(case_folder)))
    # SAMPLE OUTPUT:
    #   moved_into_case_folder = ['case_3_60pct_PF0.97lag.sav', 'case_3_60pct_PF0.97lag_report.csv']


# =====================================================================================
def debug_check_machine_set():
    section("check_machine_set(setup)  -- prints only once per process (module-level flag)")
    import PSSE_code.dispatch_adapter as da
    da._MACHINE_SET_CHECKED = False                  # reset so this demo always prints
    env = _env()
    check_machine_set(env['setup'])
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (Settings sheet list == set_dispatch's dispatched list -> matches):
    #   [INFO] -- Machine list of set_dispatch matches the Settings sheet.
    #
    # To see the WARNING branch, remove a generator from plantSettings before calling this,
    # e.g. env['plantSettings'].Generators = env['plantSettings'].Generators[:-1]


# =====================================================================================
def debug_dispatch_operating_point():
    section("dispatch_operating_point(setup, case, sav_in)")
    env = _env()
    case = make_case(**SAMPLE_CASE)
    sav_in = _sample_sav_path()          # see _sample_sav_path(): SAMPLE_SAV_IN is the real-machine path
    kv(sav_in_shown_to_user=SAMPLE_SAV_IN, sav_in_actually_used=sav_in, P0=case.P0, target_pf=legacy_qref_to_pf(case))
    result = dispatch_operating_point(env['setup'], case, sav_in)
    kv(result=result)
    env['psspy'].print_calls()
    # SAMPLE OUTPUT (verified -- set_dispatch.report() prints the table below by itself, then this
    # script prints the returned dict on top):
    #   === case_3_60pct_PF0.97lag ===
    #       Bus  ID      Type     Pmax     Pgen     Qmin     Qmax        Q  Q %cap
    #       101   1  Inverter   300.00   224.00  -120.00   120.00    22.67    18.9
    #       102   1  Inverter   300.00   224.00  -120.00   120.00    22.67    18.9
    #       103   1  Inverter   300.00   224.00  -120.00   120.00    22.67    18.9
    #       104   1       SVG     0.00     0.00  -100.00   100.00   100.00   100.0
    #   PoI  P: target 672.00 got 672.00 MW | Q: target 168.00 got 168.00 MVAr | PF 0.970 lag
    #   Loss P: 0.00 MW | Q: 0.00 MVAr
    #   result = {'name': 'case_3_60pct_PF0.97lag', 'sav_file': 'case_3_60pct_PF0.97lag.sav',
    #             'p_poi': 672.0, 'q_poi': 168.00000000000003, 'ok': True}
    # NOTE: dispatch_operating_point calls sd.run_case, which calls psspy.case(sav_in) to (re)load
    # the file. In MOCK mode this is just logged, not a real file operation -- the machine values
    # used are whatever MockPsspy.machines already holds (here: SAMPLE_MACHINES, sized to comfortably
    # cover the 672 MW target so set_p's "needs X MW, inverters total only Y MW" error is NOT hit;
    # shrink SAMPLE_MACHINES' pmax values to see that error on purpose).


# =====================================================================================
def debug_read_poi_voltage():
    section("read_poi_voltage(setup)")
    env = _env()
    v = read_poi_voltage(env['setup'])
    kv(POI_bus=env['plantSettings'].Volt_freq_meas_PoC_bus, voltage_pu=v)
    # SAMPLE OUTPUT (MockPsspy default e_thevenin=1.0, voltage_drop_per_unit_e=0.02):
    #   POI_bus = 40003   voltage_pu = 0.98


# =====================================================================================
def debug_dispatch_with_poi_voltage():
    section("dispatch_with_poi_voltage(setup, case, sav_in)  -- case WITH V_POI set")
    env = _env()
    case = make_case(**SAMPLE_CASE_WITH_V_POI)
    kv(V_POI=case.V_POI, sav_in=SAMPLE_SAV_IN)
    # dispatch_with_poi_voltage copies sav_in with shutil.copy and re-opens it with psspy.case();
    # give it a real (even if empty) file to copy in this demo.
    import tempfile, os
    tmp_sav = os.path.join(tempfile.mkdtemp(prefix="debug_dpv_"), "MTB_4.sav")
    open(tmp_sav, "w").close()
    try:
        result = dispatch_with_poi_voltage(env['setup'], case, tmp_sav)
        kv(result=result, E_thevenin_found=case.E_thevenin)
    finally:
        if os.path.exists(tmp_sav):
            os.remove(tmp_sav)
    # SAMPLE OUTPUT (verified. target 1.03 pu, MockPsspy tracks E via plant_data(); converges in
    # 2 passes because MockPsspy's read-back is deliberately simplistic: V = E - 0.02 always; the
    # full set_dispatch report table is printed once per pass, omitted here for brevity):
    #   [INFO] -- V at POI, pass 1: source E=1.0300 pu -> V_POI=1.0100 pu (target 1.0300)
    #   [INFO] -- V at POI, pass 2: source E=1.0500 pu -> V_POI=1.0300 pu (target 1.0300)
    #   result = {'name': 'case_4_60pct_PF0.97lag', 'sav_file': 'case_4_60pct_PF0.97lag.sav',
    #             'p_poi': 672.0, 'q_poi': 168.00000000000003, 'ok': True}
    #   E_thevenin_found = 1.05
    #
    # To see the "no V_POI" pass-through instead, call it with SAMPLE_CASE (V_POI=None):
    # it returns exactly what dispatch_operating_point returns, with no voltage loop at all.


if __name__ == "__main__":
    if USE_REAL:
        # REAL mode: uncomment and point at your project's config.ini / a real .sav.
        # from _debug_common import connect_real
        # env = connect_real(sav_path=SAMPLE_SAV_IN)
        # setup, sim, cases = env['setup'], env['sim'], env['cases']
        # case = cases[2]                      # pick the case you are chasing, or build one with make_case
        # apply_grid_source(setup, case)
        # ... etc, call the functions you need directly with `setup` / `case` from above.
        raise SystemExit("Set up the REAL-mode block above for your machine, then run again.")

    debug_apply_grid_source()
    debug_read_generator_ratings()
    debug_dispatch_generators_legacy()
    debug_legacy_qref_to_pf()
    debug_case_to_dispatch_options()
    debug_collect_dispatch_outputs()
    debug_check_machine_set()
    debug_dispatch_operating_point()
    debug_read_poi_voltage()
    debug_dispatch_with_poi_voltage()
