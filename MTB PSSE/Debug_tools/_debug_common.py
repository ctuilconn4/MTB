"""
_debug_common.py  -  shared foundation for every debug_*.py script in this Debug_tools/ folder.

You should not normally need to edit this file. Each debug_*.py script imports what it needs from
here. See Debug_tools/README.md for the full explanation; this docstring is the short version.

TWO WAYS TO GET A `setup` / `sim` / `case` / `plantSettings` TO CALL A FUNCTION WITH
-------------------------------------------------------------------------------------
1. REAL mode -- connect_real(). Starts PSS/E exactly the way execute_psse.main() does (same
   config.ini, same Excel case sheet, same psspy). Use this on the machine that has PSS/E
   installed, when you want the true answer. You will usually also load a specific .sav with
   `setup.psspy.case(r"...\\PSSE_cases\\case_7\\MTB_7.sav")` before calling a function, so PSS/E
   has the right model in memory.

2. MOCK mode -- make_mock(). Builds a lightweight stand-in for psspy (class MockPsspy below) plus
   matching plantSettings/config/setup/sim objects, all in plain Python, no PSS/E required. Every
   function in this project can run against it and produce real, inspectable output. The NUMBERS
   are illustrative (made up by the mock), not a substitute for PSS/E -- use it to understand what
   a function does with given inputs, to rehearse a call before trying it for real, or to run these
   scripts on a laptop that does not have PSS/E installed at all.

Pick ONE mode per Python process. `PSSE_code/set_dispatch.py` and `psspy` are only ever imported
once per process (Python caches modules), so switching modes mid-session can mix real and mock
state. If you want to compare, run the script twice (two separate `python` invocations).

WHERE TO GET THE PARAMETERS FOR A REAL FAILURE
-----------------------------------------------
Every debug_*.py file has SAMPLE_* values at the top that you are meant to overwrite. To debug an
actual run: open the file this project's log named (or the function's own file, listed in
MTB_PSSE_File_Guide_Process_Flow.docx, Part D), add one `print(...)` line right before the call
that misbehaved, printing the exact arguments going in (case.rank, case.P0, sav_in, and so on),
run the batch once, copy those printed values into the matching debug_*.py SAMPLE_* block here,
and run this script instead -- one function, no batch, no waiting for 50 other cases.
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

# ---- make the project's own modules importable (case_setup, PSSE_code.*, Plotter_code.*) ----
# This file lives in <project>/Debug_tools/, so the project root is one level up.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


# =========================================================================================
# Small printing helpers, used the same way in every debug_*.py script
# =========================================================================================
def section(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def kv(**values) -> None:
    """Prints one 'name = value' per line, keeping the debug output easy to scan."""
    for name, value in values.items():
        print(f"  {name} = {value!r}")


# =========================================================================================
# Sample objects: Case, Generator, PlantSettings, Config
# Every field a target function might read is given a plausible default. Override only the
# fields your scenario needs; SimpleNamespace happily keeps the rest.
# =========================================================================================
def make_case(**overrides) -> SimpleNamespace:
    """
    A stand-in for a case_setup.Case object. Field meaning and units are the same as in
    case_setup.py / MTB_PSSE_Hook_Point_Design_v2.docx. The CTUIL-added fields (P_POI ... FFR)
    default to None/0, i.e. "this column was blank in the case sheet" -- the same as case_extras.py.
    """
    c = SimpleNamespace(
        rank=1, Name='Sample_case', RMS_PF=False, RMS_PSSE=True, EMT_PSCAD=False,
        U0=1.0, P0=0.5, Pmode='lfsm', Qmode='pf', Qref0=0.2, SCR0=5.0, XR0=10.0,
        Simulationtime=10.0, Events=[],
        # ---- CTUIL optional columns (PSSE_code/case_extras.py); None = "blank in the sheet" ----
        P_POI=None, PF=None, PF_type=None, V_POI=None, Dispatch_mode=None, Q_dispatch=None,
        RefFlag=None, Fflag=None, Qflag=None, FFR=0, E_thevenin=None,
    )
    c.__dict__.update(overrides)
    return c


def make_generator(**overrides) -> SimpleNamespace:
    """A stand-in for a case_setup.Generator object."""
    g = SimpleNamespace(bus=101, machine_id='1', name='Generator 1',
                        mbase=0.0, vbase=0.0, kind='IBR', pmax=0.0, qmax=0.0, qmin=0.0)
    g.__dict__.update(overrides)
    return g


def make_generators_sample():
    """3 IBRs + 1 SVG (PMAX = 0). Buses match MockPsspy's default machine list below, so
    read_generator_ratings() and friends work out of the box in MOCK mode."""
    return [
        make_generator(bus=101, machine_id='1', name='Generator 1'),
        make_generator(bus=102, machine_id='1', name='Generator 2'),
        make_generator(bus=103, machine_id='1', name='Generator 3'),
        make_generator(bus=104, machine_id='1', name='Generator 4 (SVG)'),
    ]


def make_plant_settings(**overrides) -> SimpleNamespace:
    """
    A stand-in for a case_setup.PlantSettings object. Defaults reproduce the sample Settings
    sheet this project shipped with, INCLUDING the review-flagged issue that the Thevenin branch
    and the P/Q measurement branch are the same branch (100 -> 40003, circuit 1) -- so
    debug_grid_checks.py shows the real warning by default. Pass
    P_Q_meas_from_bus=..., P_Q_meas_to_bus=... to see the "passed" case instead.
    """
    ps = SimpleNamespace(
        Projectname='SampleProject', Pn=1120.0, Uc=400.0, Un=400.0, S_base=100.0, Freq=50.0,
        Grid_impedance_branch_from_bus=100, Grid_impedance_branch_to_bus=40003, Grid_branch_circuit_id=1,
        P_Q_meas_from_bus=100, P_Q_meas_to_bus=40003, Meas_branch_circuit_id=1,
        Volt_freq_meas_PoC_bus=40003,
        PPC_model_name='HPLNTDU', PPC_bus=40003,
        Pref_var_index=3, Qref_var_index=1, PFref_var_index=2, Vref_var_index=4,
        Qmode_icon_index=5, Pmode_icon_index=6, Qflag_icon_index=None,
        MultimachineEnable=True, Generators=make_generators_sample(),
        PSSE_flat_time=0.1, PSSE_time_step=0.001, PSSE_Version=36.5,
    )
    ps.__dict__.update(overrides)
    return ps


def make_config(**overrides) -> SimpleNamespace:
    """A stand-in for the bits of PSSE_code.setup.ReadConfig that the CTUIL functions read
    (i.e. exactly what PSSE_code/case_extras.py's read_extra_config fills in)."""
    cfg = SimpleNamespace(
        dispatch_defaults=dict(file_choice='New_Set', q_mode='svg_first', svg_pct=100.0, tolerance=0.5),
        v_tolerance=0.002, ic_policy='stop', grid_check_policy='warn', ffr_template_path='',
    )
    cfg.__dict__.update(overrides)
    return cfg


# =========================================================================================
# MockPsspy -- a stand-in for the real `psspy` module
# =========================================================================================
class MockPsspy:
    """
    Behaves plausibly enough for every PSS/E call the CTUIL functions in this project make, so
    those functions run to completion and produce real, inspectable Python output with no PSS/E
    installed. Every call is recorded in self.calls; print_calls() shows exactly what was asked of
    "PSS/E", in order -- often the fastest way to see whether a function is even calling what you
    expect it to.

    EDIT __init__'s parameters (or pass your own at construction) to shape the scenario: the
    machine list, which bus is the slack, the base voltage, whether the load flow "converges",
    whether "PSS/E" reports suspect initial conditions, and so on.
    """
    _i = -1        # PSS/E's "leave unchanged" integer marker (matches the real psspy._i convention)
    _f = -1.0      # PSS/E's "leave unchanged" real marker

    def __init__(self, machines=None, slack_bus=999, vbase_kv=33.0, e_thevenin=1.0,
                 voltage_drop_per_unit_e=0.02, solved_ok=True, suspect_ic=False,
                 measurement_branch_z_pu=0.0, slack_source_impedance=0.0):
        # ---- EDIT THESE to shape the scenario you are debugging ----
        self.machines = machines if machines is not None else [
            dict(bus=101, id='1', p=0.0, q=0.0, pmax=150.0, qmax=60.0, qmin=-60.0),
            dict(bus=102, id='1', p=0.0, q=0.0, pmax=150.0, qmax=60.0, qmin=-60.0),
            dict(bus=103, id='1', p=0.0, q=0.0, pmax=150.0, qmax=60.0, qmin=-60.0),
            dict(bus=104, id='1', p=0.0, q=0.0, pmax=0.0,   qmax=50.0, qmin=-50.0),   # an SVG (PMAX = 0)
        ]
        self.slack_bus = slack_bus
        self.vbase_kv = vbase_kv
        self.e_thevenin = e_thevenin                          # last voltage plant_data() was called with
        self.voltage_drop_per_unit_e = voltage_drop_per_unit_e  # crude POI-voltage response to E (for the V_POI loop)
        self.solved_ok = solved_ok                            # fnsl()/solved() outcome
        self.suspect_ic = suspect_ic                          # strt_2() prints a "suspect" line or not
        self.measurement_branch_z_pu = measurement_branch_z_pu  # brndt2() answer for check_grid_model
        self.slack_source_impedance = slack_source_impedance    # amachcmpl() ZSORCE answer for check_grid_model
        self._icons = {}                                      # {icon_index: value}, for change_*_icon / dsival
        self._vars = {}                                       # {var_index: value}, for change_*_var / dsrval
        self.calls = []

    # ---------------- bookkeeping ----------------
    def _log(self, name, *a, **k):
        self.calls.append((name, a, k))

    def print_calls(self) -> None:
        print(f"--- {len(self.calls)} psspy call(s) recorded ---")
        for name, a, k in self.calls:
            extra = f"  kwargs={k}" if k else ""
            print(f"  psspy.{name}{a}{extra}")

    def _machine(self, bus, mid):
        for m in self.machines:
            if m['bus'] == bus and str(m['id']).strip() == str(mid).strip():
                return m
        raise RuntimeError(f"MockPsspy: no machine at bus {bus} id {mid!r} -- add one to self.machines")

    # ---------------- calls used by PSSE_code/dispatch_adapter.py and set_dispatch.py ----------------
    def busdat(self, bus, item):
        self._log('busdat', bus, item)
        if item == 'BASE':
            return 0, self.vbase_kv
        if item == 'PU':
            # crude but useful: POI voltage tracks the last source voltage set via plant_data()
            return 0, round(self.e_thevenin - self.voltage_drop_per_unit_e, 6)
        return 1, None

    def macdat(self, bus, mid, item):
        self._log('macdat', bus, mid, item)
        m = self._machine(bus, mid)
        key = {'PMAX': 'pmax', 'QMAX': 'qmax', 'QMIN': 'qmin'}.get(item)
        return (0, m[key]) if key else (1, None)

    def plant_data(self, bus, ivals, rvals):
        self._log('plant_data', bus, ivals, rvals)
        self.e_thevenin = rvals[0]
        return 0

    def branch_data_3(self, *a, **k):
        self._log('branch_data_3', *a, **k)
        return 0

    def machine_data_3(self, bus, mid, ivals, rvals):
        self._log('machine_data_3', bus, mid, ivals, rvals)
        m = self._machine(bus, mid)
        m['p'], m['q'] = rvals[0], rvals[1]
        return 0

    def machine_chng_2(self, bus, mid, ivals, rvals):
        self._log('machine_chng_2', bus, mid, ivals, rvals)
        m = self._machine(bus, mid)
        pg, q, qmax, qmin = rvals[0], rvals[1], rvals[2], rvals[3]
        if pg != self._f:
            m['p'] = pg
        if q != self._f:
            m['q'] = q
        if qmax != self._f:
            m['qmax'] = qmax
        if qmin != self._f:
            m['qmin'] = qmin
        return 0

    def case(self, path):
        self._log('case', path)
        return 0

    def save(self, path):
        self._log('save', path)
        return 0

    def fnsl(self, opts):
        self._log('fnsl', opts)
        return 0

    def solved(self):
        self._log('solved')
        return 0 if self.solved_ok else 1

    def brnflo(self, from_bus, to_bus, ckt):
        self._log('brnflo', from_bus, to_bus, ckt)
        p = sum(m['p'] for m in self.machines)
        q = sum(m['q'] for m in self.machines)
        return 0, complex(p, q)

    # ---------------- calls used by PSSE_code/grid_checks.py ----------------
    def brndt2(self, frm, to, ckt, item):
        self._log('brndt2', frm, to, ckt, item)
        return 0, complex(self.measurement_branch_z_pu, 0.0)

    def abusint(self, sid, flag, strings):
        self._log('abusint', sid, flag, strings)
        # NOTE: real code asks for 'NUMBER'/'TYPE' both together (PSSE_code/set_dispatch.py,
        # read_machines) and separately (PSSE_code/grid_checks.py, check_grid_model). Build
        # each requested column so BOTH call styles work off the one bus list.
        buses = sorted({m['bus'] for m in self.machines} | {self.slack_bus})
        columns = {
            'NUMBER': buses,
            'TYPE': [3 if b == self.slack_bus else 2 for b in buses],
        }
        if not strings or any(s not in columns for s in strings):
            return 1, [[]]
        return 0, [columns[s] for s in strings]

    def amachint(self, sid, flag, strings):
        self._log('amachint', sid, flag, strings)
        return 0, [[m['bus'] for m in self.machines]]

    def amachchar(self, sid, flag, strings):
        self._log('amachchar', sid, flag, strings)
        return 0, [[m['id'] for m in self.machines]]

    def amachreal(self, sid, flag, strings):
        self._log('amachreal', sid, flag, strings)
        cols = [[m[k] for m in self.machines] for k in ('p', 'q', 'pmax', 'qmax', 'qmin')]
        return 0, cols

    def amachcmpl(self, sid, flag, strings):
        self._log('amachcmpl', sid, flag, strings)
        return 0, [[complex(self.slack_source_impedance, 0.0) for _ in self.machines]]

    # ---------------- calls used by PSSE_code/ic_check.py ----------------
    def strt_2(self, opts, out_path):
        self._log('strt_2', opts, out_path)
        if self.suspect_ic:
            print("PSS/E: ** Initial conditions suspect for the following:")
            print("  MODEL bus 40010 state 3   DSTATE =  0.0421   STATE =  1.0421")
        else:
            print("PSS/E: no suspect initial conditions found")
        return 0

    # ---------------- calls used by PSSE_code/grid_checks.apply_fault_at_poi and run_control.py ----------------
    def run(self, *a, **k):
        self._log('run', *a, **k)
        return 0

    def dist_3phase_bus_fault(self, *a, **k):
        self._log('dist_3phase_bus_fault', *a, **k)
        return 0

    # ---------------- calls used by PSSE_code/ppc_flags.py ----------------
    def change_cctbusomod_icon(self, ppc_bus, modname, icon, value):
        self._log('change_cctbusomod_icon', ppc_bus, modname, icon, value)
        self._icons[icon] = value
        return 0

    def change_wnmod_icon(self, bus, mid, modname, icon, value):
        self._log('change_wnmod_icon', bus, mid, modname, icon, value)
        self._icons[icon] = value
        return 0

    def cctmind_buso(self, ppc_bus, modname, kind):
        self._log('cctmind_buso', ppc_bus, modname, kind)
        return 0, 1   # pretend the PPC's ICON/VAR block starts at absolute index 1 (both pools, for simplicity)

    def dsival(self, kind, index):
        self._log('dsival', kind, index)
        # first_icon (above) is 1, so audit_ppc_flags' "first_icon + icon - 1" equals "icon" --
        # the same key change_cctbusomod_icon/change_wnmod_icon stored it under.
        if index in self._icons:
            return 0, self._icons[index]
        return 1, None

    # ---------------- calls used by Debug_tools/debug_pref_audit.py (VAR read-back) ----------------
    def change_cctbusomod_var(self, ppc_bus, modname, var_index, value):
        self._log('change_cctbusomod_var', ppc_bus, modname, var_index, value)
        self._vars[var_index] = value
        return 0

    def change_wnmod_var(self, bus, mid, modname, var_index, value):
        self._log('change_wnmod_var', bus, mid, modname, var_index, value)
        self._vars[var_index] = value
        return 0

    def dsrval(self, kind, index):
        self._log('dsrval', kind, index)
        # Mirrors dsival above, for the real-valued VAR pool instead of the integer ICON pool.
        if index in self._vars:
            return 0, self._vars[index]
        return 1, None

    # ---------------- anything else: log it, return a harmless 0 ----------------
    def __getattr__(self, name):
        def _stub(*a, **k):
            self._log(name, *a, **k)
            return 0
        return _stub


# =========================================================================================
# MockSetup / MockSim -- stand-ins for PSSESetupFunctionsFinal / PSSESimulationsFunctionsFinal
# =========================================================================================
class MockSetup:
    """Enough of a PSSESetupFunctionsFinal to run every debug_*.py script in MOCK mode."""
    def __init__(self, plantSettings, config, psspy):
        self.plantSettings = plantSettings
        self.config = config
        self.psspy = psspy
        self.psse = True
        self._i = psspy._i
        self._f = psspy._f

    def _apply_icon_setting(self, PPCModName, iconIndex, value):
        # Mirrors PSSE_code/sim_functions_psse.py: PSSESetupFunctionsFinal._apply_icon_setting.
        # Kept in sync by hand -- if that method changes, update this copy too.
        if self.plantSettings.MultimachineEnable:
            self.psspy.change_cctbusomod_icon(self.plantSettings.PPC_bus, str(PPCModName), iconIndex, value)
        else:
            gen = self.plantSettings.Generators[0]
            self.psspy.change_wnmod_icon(gen.bus, gen.machine_id, str(PPCModName), iconIndex, value)


class MockSim:
    """Enough of a PSSESimulationsFunctionsFinal to run every debug_*.py script in MOCK mode."""
    def __init__(self, plantSettings, psspy):
        self.plantSettings = plantSettings
        self.psspy = psspy
        self.psse = True

    def run_psse_simulation(self, end_time):
        # Mirrors PSSESimulationsFunctionsFinal.run_psse_simulation.
        self.psspy.run(0, end_time, 9999, 1, 0)

    def fault_type_analysis(self, case, eventType, eventData):
        # The OLD, untouched function that apply_fault_at_poi falls back to for non-3p faults.
        # Not modelled here -- use REAL mode to actually exercise it.
        print(f"[MOCK] -- fault_type_analysis (the old, unchanged function) is not modelled in "
              f"MOCK mode. eventType={eventType!r} would be handled by it in a real run.")


def install_mock_psspy(psspy: MockPsspy) -> None:
    """
    Registers `psspy` as the 'psspy' module itself, so that `import psspy` -- including the one
    inside PSSE_code/set_dispatch.py -- picks up the mock instead of trying to find real PSS/E.
    Call this BEFORE using any function that (directly or indirectly) imports set_dispatch:
    dispatch_operating_point, dispatch_with_poi_voltage, check_machine_set.
    Do this only in MOCK mode; in REAL mode the real psspy is already in sys.modules.
    """
    sys.modules['psspy'] = psspy


def make_mock(machines=None, plant_overrides=None, config_overrides=None, **psspy_kwargs):
    """
    One-call MOCK-mode setup. Returns a dict with keys: psspy, plantSettings, config, setup, sim.
    Also registers the mock psspy globally (see install_mock_psspy) so set_dispatch.py can import it.

    Example:
        env = make_mock()
        case = make_case(rank=3, P0=0.6, V_POI=1.05)
        dispatch_with_poi_voltage(env['setup'], case, r'C:\\...\\case_3\\MTB_3.sav')
    """
    psspy = MockPsspy(machines=machines, **psspy_kwargs)
    install_mock_psspy(psspy)
    ps = make_plant_settings(**(plant_overrides or {}))
    cfg = make_config(**(config_overrides or {}))
    setup = MockSetup(ps, cfg, psspy)
    sim = MockSim(ps, psspy)
    return dict(psspy=psspy, plantSettings=ps, config=cfg, setup=setup, sim=sim)


def connect_real(config_path=None, sav_path=None):
    """
    REAL-mode setup. Connects to actual PSS/E exactly the way execute_psse.main() does: reads
    config.ini, reads the Excel case sheet, starts PSS/E, builds the same setup/sim objects the
    real batch uses. Requires PSS/E installed and licensed on this machine, and a working config.ini
    (same one the GUI uses -- by default PSSE_code/config.ini relative to the project root, or a
    config.ini in the current folder; pass config_path to point at another one).

    Optionally loads a specific .sav (sav_path) once connected, so the model is ready for a call
    that needs one already loaded (e.g. read_generator_ratings, apply_grid_source).

    Returns a dict with keys: config, plantSettings, cases, setup, sim.
    """
    from PSSE_code.setup import ReadConfig
    import case_setup as cs
    from PSSE_code.sim_functions_psse import PSSESetupFunctionsFinal, PSSESimulationsFunctionsFinal

    config = ReadConfig(config_path)
    plantSettings, _, _, _, _, cases = cs.setup(config.sheetPath, pscad=False, pfEncapsulation=None)
    setup = PSSESetupFunctionsFinal(config, plantSettings, psse=True)
    sim = PSSESimulationsFunctionsFinal(setup, plantSettings)
    if sav_path:
        setup.psspy.case(sav_path)
    return dict(config=config, plantSettings=plantSettings, cases=cases, setup=setup, sim=sim)
