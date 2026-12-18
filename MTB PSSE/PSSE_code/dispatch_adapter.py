"""
dispatch_adapter.py  -  NEW FILE (CTUIL customisation of MTB PSS/E)

WHAT THIS FILE IS FOR
    Everything about "setting the operating point of the plant before the dynamic run" is
    collected here, as separate functions, so that PSSESetupFunctionsFinal.load_psse_model()
    only has to CALL them. To change behaviour you change ONE call line in load_psse_model
    (see the block marked "CHANGE 1/2/3" in sim_functions_psse.py); nothing has to be rewritten.

FUNCTIONS (in the order load_psse_model calls them)
    apply_grid_source              Thevenin voltage and impedance of the grid.   (was old lines 109-113)
    read_generator_ratings         VBASE, PMAX, Q limits, machine kind.          (was old lines 115-126)
    dispatch_generators_legacy     OLD dispatch, kept only to go back.           (was old lines 128-131)
    dispatch_operating_point       NEW dispatch: P and Q measured AT THE POI, through set_dispatch.py
    dispatch_with_poi_voltage      NEW dispatch: P, Q and VOLTAGE at the POI.

    helpers: legacy_qref_to_pf, case_to_dispatch_options, collect_dispatch_outputs, check_machine_set,
             read_poi_voltage

DEPENDS ON
    PSSE_code/set_dispatch.py (your working file, copied here unchanged). It is imported LATER, inside
    _sd(), not at the top of this file. Reason: set_dispatch.py does "import psspy" as soon as it is
    imported, and psspy only becomes importable after PSSESetupFunctionsFinal.__init__ has added the
    PSS/E folder to sys.path. A top-level import here would fail while MTB is still starting.

Nothing in this file imports psspy directly: the psspy object is always taken from `setup.psspy`.
"""
from __future__ import annotations

import math
import os
import shutil
# --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: timestamp the diagnostic .sav files written
# by find_convergent_vsch below, so repeated runs of the same case do not silently overwrite one
# another's search results.
from datetime import datetime
# --- END CTUIL MODIFICATION 2026-10-01 ---

from PSSE_code.helper_functions import calculate_R_X_grid, psse_id

# Defaults used when the matching key is absent in config.ini (see case_extras.read_extra_config).
# They are the same defaults that set_dispatch.py documents.
DISPATCH_DEFAULTS = dict(file_choice="New_Set", q_mode="svg_first", svg_pct=100.0, tolerance=0.5)
V_TOLERANCE_DEFAULT = 0.002     # pu, accepted error of the POI voltage
# CTUIL MODIFICATION 2026-10-03: raised from 6 to 25 -- a solution matters more than speed.
V_MAX_PASSES = 25               # max passes of the POI-voltage loop (was 6)
# CTUIL MODIFICATION 2026-10-03: build stamp, printed once at the start of a run (see set_dispatch.py).
BUILD_STAMP = "dispatch_adapter.py build 2026-10-03 rev 8 (PoI-voltage regulation through the whole dispatch, roll-back to grid-bus E; old E-search kept as fallback)"
_BUILD_PRINTED = False
# CTUIL MODIFICATION 2026-10-03 (rev 8): True -> a case with V_POI is dispatched with the grid generator
# TEMPORARILY regulating the PoI bus at V_POI (remote regulation), so the PoI voltage is exactly V_POI in
# EVERY solved state (extreme-limit probe, set_p, set_q) -- a simultaneous solution. The grid-bus voltage
# found is then written back as the generator's own-bus schedule. False -> the old source-voltage (E) search.
POI_REGULATION_MODE = True

# --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: controls for find_convergent_vsch's
# diagnostic search (see the function below). Kept as plain module constants, same pattern as
# V_TOLERANCE_DEFAULT / V_MAX_PASSES above -- edit here if a different step size / ceiling is
# wanted; not wired into config.ini in this first version.
VSCH_SEARCH_STEP_DEFAULT = 0.01      # pu, Vsch increment tried at each diagnostic step
VSCH_SEARCH_MAX_DEFAULT = 1.20       # pu, never try a Vsch above this
VSCH_SEARCH_MAX_STEPS_DEFAULT = 20   # safety cap on the number of diagnostic retries
# --- END CTUIL MODIFICATION 2026-10-01 ---

_MACHINE_SET_CHECKED = False    # check_machine_set() prints its comparison only for the first case


def _sd():
    """Import set_dispatch.py on first use (lazy import, see the note at the top of this file)."""
    from PSSE_code import set_dispatch as sd
    return sd


# =====================================================================================
# NEW FUNCTION  apply_grid_source
#   PURPOSE    : write the Thevenin source voltage and the Thevenin impedance (from SCR and X/R)
#                into the loaded PSS/E case.
#   WHAT CHANGED: the four statements are IDENTICAL to old lines 109-113 of load_psse_model.
#                They were only moved into a function. The only new thing is the optional
#                argument e_pu, which lets dispatch_with_poi_voltage() try other source voltages.
#   WHY        : (1) load_psse_model becomes short and readable, (2) the voltage loop for a
#                voltage target at the POI can call it many times, (3) the grid model can be
#                changed in one place later without touching load_psse_model.
#   SWITCH BACK: no need, behaviour with e_pu=None is exactly the old behaviour.
# =====================================================================================
def apply_grid_source(setup, case, e_pu=None):
    """
    setup : PSSESetupFunctionsFinal (gives psspy, _i, _f and plantSettings)
    case  : Case (uses U0, SCR0, XR0)
    e_pu  : source voltage in pu. None -> case.U0 (old behaviour).
    """
    ps = setup.plantSettings
    psspy = setup.psspy
    U0 = case.U0 if e_pu is None else e_pu
    Rg, Xg, Zbase = calculate_R_X_grid(case.SCR0, case.XR0, ps)

    from_bus = ps.Grid_impedance_branch_from_bus
    to_bus = ps.Grid_impedance_branch_to_bus
    brn_id = ps.Grid_branch_circuit_id

    # --- same statements as the old code ---
    psspy.plant_data(from_bus, [setup._i], [U0, setup._f])
    psspy.branch_data_3(from_bus, to_bus, psse_id(brn_id),
                        [1, from_bus, 1, 0, 0, 0],
                        [Rg, Xg, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0],
                        [setup._f, setup._f, setup._f, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                        'GridImp')


# =====================================================================================
# NEW FUNCTION  read_generator_ratings
#   PURPOSE    : read VBASE and the machine ratings of every machine in plantSettings.Generators.
#   WHAT CHANGED: the VBASE / PMAX reading is IDENTICAL to old lines 117-126 (gen.vbase, gen.mbase).
#                svg_aware=True (default) adds three things:
#                  - gen.kind  = "SVG" if PMAX == 0 else "IBR"   (same rule set_dispatch.py uses)
#                  - gen.pmax, gen.qmax, gen.qmin stored (the REAL limits)
#                  - for an SVG, gen.mbase = its Q rating instead of 0
#   WHY        : (1) set_dispatch.py freezes every machine at Qmax = Qmin = Q, so the real limits
#                would be lost afterwards. Reading them BEFORE dispatch is the only safe order.
#                (2) an SVG/STATCOM has PMAX = 0, so the old gen.mbase was 0 and setup.py skipped
#                its P and Q channels (the "if gen.mbase" guards in calculate_generator_channels).
#                With mbase = Q rating its Q channel is now normalised and plotted, and no edit in
#                setup.py is needed. IBR machines are unchanged (mbase stays PMAX).
#   SWITCH BACK: read_generator_ratings(self, svg_aware=False) gives exactly the old behaviour.
# =====================================================================================
def read_generator_ratings(setup, svg_aware=True):
    psspy = setup.psspy
    for gen in setup.plantSettings.Generators:
        # --- same reading as the old code (VBASE and PMAX) ---
        ierr, vbase = psspy.busdat(gen.bus, 'BASE')
        if ierr != 0 or vbase is None:
            raise RuntimeError(f"Could not read VBASE for {gen.name} (bus {gen.bus}, id {gen.machine_id}), ierr={ierr}")
        gen.vbase = vbase  # reused later to normalize this generator's P/Q channels to pu

        ierr, pmax = psspy.macdat(gen.bus, psse_id(gen.machine_id), 'PMAX')
        if ierr != 0 or pmax is None:
            raise RuntimeError(f"Could not read MBASE for {gen.name} (bus {gen.bus}, id {gen.machine_id}), ierr={ierr}")
        gen.mbase = pmax  # reused later to normalize this generator's P/Q channels to pu
        gen.pmax = pmax   # NEW: kept separately because mbase can change for an SVG (below)

        if not svg_aware:
            continue

        # --- NEW: real Q limits and machine kind, read before set_dispatch freezes them ---
        ierr_x, qmax = psspy.macdat(gen.bus, psse_id(gen.machine_id), 'QMAX')
        ierr_n, qmin = psspy.macdat(gen.bus, psse_id(gen.machine_id), 'QMIN')
        if ierr_x != 0 or ierr_n != 0:
            raise RuntimeError(f"Could not read QMAX/QMIN for {gen.name} (bus {gen.bus}, id {gen.machine_id})")
        gen.qmax, gen.qmin = qmax, qmin
        gen.kind = "SVG" if pmax == 0 else "IBR"
        if gen.kind == "SVG":
            # P and Q channels of this machine are normalised to its Q rating (see setup.py guards).
            gen.mbase = max(abs(qmax), abs(qmin))


# =====================================================================================
# OLD BEHAVIOUR KEPT AS A FUNCTION  dispatch_generators_legacy
#   PURPOSE    : the original way of setting the operating point: every machine gets
#                P = P0 x its own base and Q = Qref0 x its own base, with Q pinned.
#   WHY KEPT   : so you can go back by changing ONE call line in load_psse_model.
#   KNOWN LIMITS (why it is no longer the default):
#                - P and Q are set at the machine terminals, not at the POI, so the value at
#                  the POI differs by the network losses and the grid impedance.
#                - an SVG (PMAX = 0) is given P = 0 and Q = 0, so it never shares reactive power.
#                - the power factor is not a real target, only Qref0 as a fraction of MBASE.
#   The statements are the old lines 128-131 without any change (gen.pmax holds the value the
#   old code called mbase).
# =====================================================================================
def dispatch_generators_legacy(setup, case):
    psspy = setup.psspy
    for gen in setup.plantSettings.Generators:
        mbase = gen.pmax                       # old code used PMAX as "mbase"
        PG = case.P0 * mbase
        QG = case.Qref0 * mbase
        psspy.machine_data_3(gen.bus, psse_id(gen.machine_id), [setup._i, setup._i, setup._i, setup._i, setup._i, 1, setup._i],
                             [PG, QG, QG, QG, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f, setup._f])


# =====================================================================================
# NEW HELPER  legacy_qref_to_pf
#   PURPOSE    : old case sheets give Q as Qref0 (pu of Pn) at P0. set_dispatch wants a power
#                factor. This converts the old numbers so that OLD SHEETS STILL RUN unchanged.
#   RETURNS    : (pf, "lag" | "lead").   Qref0 > 0 -> lag (plant exports Q), Qref0 < 0 -> lead.
# =====================================================================================
def legacy_qref_to_pf(case):
    if case.P0 <= 0 or case.Qref0 == 0:
        return 1.0, "lag"
    pf = math.cos(math.atan(abs(case.Qref0) / case.P0))
    return pf, ("lag" if case.Qref0 > 0 else "lead")


# =====================================================================================
# NEW HELPER  case_to_dispatch_options
#   PURPOSE    : build the 12 options of set_dispatch.py from MTB objects, so no file
#                (case.csv / case_options.xlsx) is needed and set_dispatch never opens Excel.
#   MAPPING    : see table in the design document, section 3.2.
#   NOTE       : the names poi_bus / poi_meas_bus in set_dispatch are the OPPOSITE of what they look
#                like: poi_bus is the end of the measurement line nearer the GRID (Settings
#                "P and Q measurement branch: From Bus"), poi_meas_bus is the end nearer the PLANT
#                (To Bus). If P at the POI comes out negative, swap those two Settings values.
#   CTUIL MODIFICATION 2026-09-24 -- PURPOSE: D12, set_dispatch's option was renamed
#                grid_bus -> poi_meas_bus (the old name described the PLANT-side bus as if it were
#                the grid side). Built directly here as poi_meas_bus; the old name is still accepted
#                by set_dispatch.convert_case as an alias for any OTHER caller (e.g. case.csv), but
#                this adapter always builds the dict fresh, so it uses the current name directly.
# =====================================================================================
def case_to_dispatch_options(setup, case, sav_in):
    ps = setup.plantSettings
    d = dict(DISPATCH_DEFAULTS)
    d.update(getattr(setup.config, "dispatch_defaults", {}) or {})

    if getattr(case, "PF", None):
        pf, pf_type = case.PF, (getattr(case, "PF_type", None) or "lag")
    else:
        pf, pf_type = legacy_qref_to_pf(case)

    p_pu = getattr(case, "P_POI", None)
    p_pu = case.P0 if p_pu is None else p_pu

    # --- CTUIL MODIFICATION 2026-09-24 (J2) --- PURPOSE: per-case SVG % and separate P/Q tolerance,
    # overriding the config.ini-wide defaults only when the case sheet actually gives a value.
    # p_tolerance / q_tolerance are EXTRA keys, not part of set_dispatch.OPTION_NAMES (so a bare
    # case.csv / case_options.xlsx call, which never sets them, is completely unaffected); run_case
    # falls back to "tolerance" for whichever of the two is not given -- see set_dispatch.py.
    svg_pct = getattr(case, "SVG_pct", None)
    svg_pct = d["svg_pct"] if svg_pct is None else svg_pct
    p_tolerance = getattr(case, "P_tolerance", None)
    q_tolerance = getattr(case, "Q_tolerance", None)
    extra = {}
    if p_tolerance is not None:
        extra["p_tolerance"] = p_tolerance
    if q_tolerance is not None:
        extra["q_tolerance"] = q_tolerance
    # --- END CTUIL MODIFICATION 2026-09-24 (J2, continues below with svg_priority_map) ---

    # --- CTUIL MODIFICATION 2026-09-24 (J2) --- PURPOSE: SVG dispatch priority, read from the
    # Settings sheet Generator table's new optional 3rd column (case_setup.Generator.svg_priority,
    # None when not given -- same backward-compatible pattern as every other optional field here).
    # Passed as an EXTRA key (not one of the 12 OPTION_NAMES) so set_dispatch.distribute_q only
    # changes behaviour for a plant that actually sets a priority on 2+ of its SVGs; see there for
    # exactly how ties/omissions are handled, and the note flagging this as a first, provisional
    # interpretation of "SVG priority" worth confirming.
    svg_priority_map = {(g.bus, str(g.machine_id).strip()): g.svg_priority
                         for g in ps.Generators if getattr(g, "svg_priority", None) is not None}
    if svg_priority_map:
        extra["svg_priority_map"] = svg_priority_map
    # --- END CTUIL MODIFICATION 2026-09-24 ---

    return dict(case_name=f"case_{case.rank}",
                file_choice=getattr(case, "Dispatch_mode", None) or d["file_choice"],
                sav_in=sav_in,
                poi_bus=ps.P_Q_meas_from_bus, poi_meas_bus=ps.P_Q_meas_to_bus,
                # OLD: poi_bus=ps.P_Q_meas_from_bus, grid_bus=ps.P_Q_meas_to_bus,
                cq_mw=ps.Pn, dispatch_pct=p_pu * 100.0, pf=pf, pf_type=pf_type,
                q_mode=getattr(case, "Q_dispatch", None) or d["q_mode"],
                svg_pct=svg_pct, tolerance=d["tolerance"],
                # OLD: svg_pct=d["svg_pct"], tolerance=d["tolerance"])
                **extra)


# =====================================================================================
# NEW HELPER  collect_dispatch_outputs
#   PURPOSE    : set_dispatch.py writes <name>.sav and <name>_report.csv into the CURRENT working
#                folder. This moves them into the case folder so that the project folder does not
#                fill up with files of all cases and each case keeps its own report.
# =====================================================================================
def collect_dispatch_outputs(result, case_folder):
    os.makedirs(case_folder, exist_ok=True)
    for fname in (result["sav_file"], result["name"] + "_report.csv"):
        if not os.path.exists(fname):
            continue
        dest = os.path.join(case_folder, os.path.basename(fname))
        if os.path.abspath(fname) == os.path.abspath(dest):
            continue                     # Pre_Set: the file already is in the case folder
        if os.path.exists(dest):
            os.remove(dest)              # an older file of a previous run must not block the move
        shutil.move(fname, dest)


# =====================================================================================
# NEW HELPER  check_machine_set
#   PURPOSE    : set_dispatch dispatches EVERY in-service machine except the slack. MTB's own list
#                is plantSettings.Generators. If the two lists differ (for example an extra GENCLS
#                machine that is not the slack) you get a warning instead of a silent surprise.
#   ONLY ADVICE: it prints, it never stops the run. Printed only for the first case of a run.
# =====================================================================================
def check_machine_set(setup):
    global _MACHINE_SET_CHECKED
    if _MACHINE_SET_CHECKED:
        return
    _MACHINE_SET_CHECKED = True
    try:
        sd = _sd()
        dispatched = {(m["bus"], str(m["id"]).strip()) for m in sd.read_machines()}
        mtb = {(g.bus, str(g.machine_id).strip()) for g in setup.plantSettings.Generators}
        only_sd, only_mtb = sorted(dispatched - mtb), sorted(mtb - dispatched)
        if only_sd or only_mtb:
            print("[WARNING] -- Machines dispatched by set_dispatch differ from the Settings sheet list.")
            if only_sd:
                print(f"    dispatched but not in Settings sheet (bus, id): {only_sd}")
            if only_mtb:
                print(f"    in Settings sheet but not dispatched (slack or out of service?): {only_mtb}")
        else:
            print("[INFO] -- Machine list of set_dispatch matches the Settings sheet.")
    except Exception as e:                                  # advisory only
        print(f"[WARNING] -- check_machine_set could not run: {e}")


# ================================================================================================
# CTUIL MODIFICATION 2026-09-24 (NEW) -- PURPOSE: I1 / K1, one pluggable source for the "100%"
#   reference case's operating point, decided as a single unified mechanism:
#     "...they will decide logic only for one 100% dispatch case. All others shall be computed by
#     program." / "Yes resolving required & Q to be decided similar to 100%/1.0pu case."
#   i.e. every case is still dispatched by the program exactly as today (case.P0/Qref0 -> set_dispatch,
#   unchanged) EXCEPT the one case row you mark with the new optional case-sheet column
#   "Dispatch source" (case.Dispatch_source, added via PSSE_code/case_extras.py's read_extra_columns
#   the same way as every other optional column -- blank/absent = None = no change from today).
#   Dispatch_source is either:
#     - a path ending in .sav      -> that saved case's own machine P/Q (bus+ID matched) is read and
#                                      applied, instead of solving from case.P0/Qref0.
#     - anything else              -> read as "module:function" or "module.function", a user-supplied
#                                      Python hook, called as hook(setup, case) -> list of
#                                      {"bus":.., "id":.., "p":.., "q":..} dicts (machines not
#                                      mentioned keep whatever they already have).
#   Either way: P AND Q are applied together (not just P), then a load-flow re-solve confirms
#   convergence and measures what the PoI actually sees -- exactly like set_dispatch's own P/Q
#   report -- before the .sav is saved. This bypasses set_dispatch.py entirely for that one case.
#   NOTE (flagged, not silently assumed): a case using Dispatch_source together with a V_POI target
#   is not supported by this first version -- the source's own Q already fixes the PoI voltage
#   implicitly, and layering the separate voltage-adjustment loop (dispatch_with_poi_voltage) on top
#   of an externally supplied operating point was not part of what was decided, so it is refused with
#   a clear error rather than guessed at. Worth confirming if you need both together.
# ================================================================================================
def _resolve_dispatch_source_machines(setup, case, sav_in):
    """
    Returns a list of {"bus", "id", "p", "q"} dicts describing the machine dispatch that
    case.Dispatch_source specifies, OR None if case.Dispatch_source is not set (caller should
    fall through to the normal set_dispatch path). Does not touch the currently-loaded case:
    it loads whatever it needs to read, then reloads sav_in before returning, so the caller
    always finds sav_in loaded afterwards, same as before this call.
    """
    source = getattr(case, "Dispatch_source", None)
    if not source:
        return None

    psspy = setup.psspy
    sd = _sd()

    if str(source).strip().lower().endswith(".sav"):
        if not os.path.isfile(source):
            raise FileNotFoundError(f"case {case.rank}: Dispatch source .sav not found: {source}")
        psspy.case(source)
        ref = {(m["bus"], str(m["id"]).strip()): m for m in sd.read_machines()}
        psspy.case(sav_in)          # put the working case back exactly as the caller left it
        return list(ref.values())

    # Otherwise: a Python hook, "module:function" or "module.function".
    module_name, _, func_name = source.strip().replace(":", ".").rpartition(".")
    if not module_name:
        raise ValueError(f"case {case.rank}: Dispatch source '{source}' is neither an existing .sav "
                          f"file nor a 'module.function' / 'module:function' hook.")
    import importlib
    hook = getattr(importlib.import_module(module_name), func_name)
    result = hook(setup, case)
    if not result:
        raise ValueError(f"case {case.rank}: Dispatch source hook '{source}' returned nothing.")
    return list(result)


def dispatch_from_source(setup, case, sav_in):
    """
    Apply case.Dispatch_source (see the CTUIL MODIFICATION note above) instead of set_dispatch.py's
    own P0/Qref0-driven solve. Every machine named by the source gets its P set directly and its Q
    pinned (Qmax = Qmin = Q), exactly as set_dispatch.set_q freezes Q, then one load-flow re-solve
    confirms convergence and measures P/Q at the PoI. Returns the same shape as set_dispatch.run_case:
    dict(name, sav_file, p_poi, q_poi, ok).
    """
    psspy = setup.psspy
    sd = _sd()
    sd.CKT = str(setup.plantSettings.Meas_branch_circuit_id)
    override = _resolve_dispatch_source_machines(setup, case, sav_in)

    psspy.case(sav_in)
    by_key = {(m["bus"], str(m["id"]).strip()): m for m in override}
    applied, missing = 0, []
    for m in sd.read_machines():
        key = (m["bus"], str(m["id"]).strip())
        if key not in by_key:
            missing.append(key)
            continue
        src = by_key[key]
        psspy.machine_chng_2(m["bus"], m["id"], [setup._i] * 6,
                              [src["p"], src["q"], src["q"], src["q"]] + [setup._f] * 13)
        applied += 1
    if missing:
        print(f"[WARNING] -- case {case.rank}: Dispatch source has no P/Q for {len(missing)} machine(s) "
              f"(bus, id): {missing}; left as loaded.")

    c = case_to_dispatch_options(setup, case, sav_in)   # only used here for poi_bus/poi_meas_bus/cq_mw
    c = sd.convert_case(c)
    p_poi, q_poi, now = sd.solve_and_measure(c)
    name = f"case_{case.rank}_dispatch_source"
    sav_file = name + ".sav"
    psspy.save(sav_file)
    print(f"[INFO] -- case {case.rank}: dispatch taken from Dispatch_source ({case.Dispatch_source}); "
          f"applied {applied} machine(s); measured at PoI: P={p_poi:.2f} MW, Q={q_poi:.2f} MVAr.")
    return dict(name=name, sav_file=sav_file, p_poi=p_poi, q_poi=q_poi, ok=True)


# =====================================================================================
# NEW FUNCTION  dispatch_operating_point            <-- the main replacement of old lines 128-131
#   PURPOSE    : set P and Q of all machines so that the values measured AT THE POI (on the
#                measurement line) reach the case targets, using your working set_dispatch.py.
#   REPLACES   : dispatch_generators_legacy (old lines 128-131).
#   IMPROVES   : the target is P and power factor at the POI, iterated with a tolerance,
#                SVGs take reactive power first, and a per-machine report is written.
#   IMPORTANT  : run_case() reloads sav_in from disk, so the grid changes made before this call
#                must already be saved (load_psse_model does that). The dispatched case stays
#                loaded in PSS/E afterwards, which is what load_psse_model needs next.
#   It calls sd.convert_case + sd.run_case, NOT sd.set_dispatch(): set_dispatch() runs
#   psseinit() which would wipe the case MTB has just loaded.
# =====================================================================================
def dispatch_operating_point(setup, case, sav_in):
    sd = _sd()
    sd.CKT = str(setup.plantSettings.Meas_branch_circuit_id)    # measurement line circuit id from the Settings sheet
    check_machine_set(setup)
    c = sd.convert_case(case_to_dispatch_options(setup, case, sav_in))
    result = sd.run_case(c)
    collect_dispatch_outputs(result, os.path.dirname(sav_in))
    if not result["ok"]:
        raise ValueError(f"case {case.rank}: P/Q at POI not within tolerance (see the report printed above)")
    return result


# =====================================================================================
# NEW HELPER  read_poi_voltage
#   PURPOSE    : voltage magnitude (pu) at the PoC bus of the Settings sheet, after a solve.
#   'PU' string of busdat: to be confirmed in the PSS/E API manual of your version.
# =====================================================================================
def read_poi_voltage(setup):
    bus = setup.plantSettings.Volt_freq_meas_PoC_bus
    ierr, v = setup.psspy.busdat(bus, 'PU')
    if ierr != 0 or v is None:
        raise RuntimeError(f"Could not read the voltage of PoC bus {bus}, ierr={ierr}")
    return v


class _RegulationUnavailable(Exception):
    """The PoI-regulation mode could not be used or could not be verified; the caller falls back to the E search."""


# =====================================================================================
# NEW FUNCTION  dispatch_with_poi_regulation          -- CTUIL MODIFICATION 2026-10-03 (rev 8, NEW)
#   PURPOSE    : find the dispatch and the PoI voltage SIMULTANEOUSLY. The grid generator (swing machine
#                at the grid bus) is temporarily told to regulate the PoI bus at V_POI (PLANT data: regulated
#                bus = PoI bus, schedule = V_POI). PSS/E then solves for the grid-bus voltage itself, so every
#                load flow run by set_dispatch (extreme-limit probe, set_p, set_q) is already at V_POI -- there
#                is no outer search over the source voltage E and no feasibility decision at a wrong voltage.
#   ROLL-BACK  : once the dispatch has converged, the solved grid-bus voltage E is read, the generator is set
#                back to regulate its OWN bus with schedule E, the load flow is re-solved, and it is checked that
#                the PoI voltage is still V_POI and P/Q at the PoI are unchanged. case.E_thevenin = E.
#   INFEASIBLE : InfeasibleTargetError from set_dispatch is genuine here: its extreme-limit state IS at V_POI.
#   FALLBACK   : if regulation cannot be set, the load flow does not converge, the PoI voltage is not held, or the
#                roll-back does not reproduce the state, _RegulationUnavailable is raised and the caller runs the
#                old E search (unchanged).
#   SWITCH     : POI_REGULATION_MODE = False restores the old behaviour completely.
# =====================================================================================
def dispatch_with_poi_regulation(setup, case, sav_in, pre_dispatch, v_target, v_tol):
    psspy = setup.psspy
    ps = setup.plantSettings
    sd = _sd()
    grid_bus = ps.Grid_impedance_branch_from_bus
    reg_bus = ps.Volt_freq_meas_PoC_bus              # the bus whose voltage read_poi_voltage checks
    e_start = estimate_initial_vsch(setup, case, v_target) if abs(v_target - 1.0) > 1e-6 else v_target

    psspy.case(pre_dispatch)
    apply_grid_source(setup, case, e_pu=e_start)       # grid impedance + a starting voltage (Newton start only)
    ierr = psspy.plant_data(grid_bus, [reg_bus], [v_target, setup._f])   # remote-regulate the PoI bus at V_POI
    if ierr:
        raise _RegulationUnavailable(f"could not set remote regulation (plant_data ierr={ierr})")
    psspy.save(sav_in)                                 # run_case reloads this file
    print(f"[INFO] -- case {case.rank}: PoI-voltage regulation ON -- grid generator at bus {grid_bus} regulates "
          f"bus {reg_bus} at {v_target:.4f} pu (starting source voltage {e_start:.4f} pu); the whole dispatch is "
          f"solved at this PoI voltage.")
    try:
        result = dispatch_operating_point(setup, case, sav_in)
    except sd.InfeasibleTargetError:
        v = read_poi_voltage(setup)
        if abs(v_target - v) > v_tol:
            raise _RegulationUnavailable(f"PoI voltage not held in the solved extreme state ({v:.4f} vs {v_target:.4f} pu)")
        print(f"[RESULT] -- the extreme-limit state above was solved with the PoI held at {v:.4f} pu (required "
              f"{v_target:.4f} pu): the target is genuinely not achievable at this voltage. The two INFEASIBLE debug "
              f"cases were saved with the PoI regulation still switched on, so they reproduce this exact state.")
        raise
    except RuntimeError as exc:
        raise _RegulationUnavailable(f"load flow did not converge with PoI regulation: {exc}")

    v = read_poi_voltage(setup)
    if abs(v_target - v) > v_tol:
        raise _RegulationUnavailable(f"PoI voltage not held after dispatch ({v:.4f} vs {v_target:.4f} pu)")
    ierr, e_found = psspy.busdat(grid_bus, 'PU')
    if ierr or e_found is None:
        raise _RegulationUnavailable(f"could not read the grid-bus voltage (busdat ierr={ierr})")
    print(f"[INFO] -- case {case.rank}: dispatch converged with PoI at {v:.4f} pu; solved grid-bus voltage "
          f"E = {e_found:.4f} pu. Rolling back: generator regulates its own bus again, schedule E.")

    # ---- roll back: own-bus regulation (IREG = 0) at the solved E, then prove the state is reproduced ----
    ierr = psspy.plant_data(grid_bus, [0], [e_found, setup._f])
    if ierr:
        raise _RegulationUnavailable(f"roll-back failed (plant_data ierr={ierr})")
    psspy.fnsl(sd.SOLVE_OPTS)
    if psspy.solved() != 0:
        raise _RegulationUnavailable("load flow did not converge after rolling back the regulation")
    v2 = read_poi_voltage(setup)
    c = sd.convert_case(case_to_dispatch_options(setup, case, sav_in))
    p2, q2, _ = sd.solve_and_measure(c)
    dp, dq = abs(p2 - result["p_poi"]), abs(q2 - result["q_poi"])
    print(f"[RESULT] -- after roll-back: PoI voltage {v2:.4f} pu (required {v_target:.4f} pu), P = {p2:.2f} MW "
          f"(was {result['p_poi']:.2f}), Q = {q2:.2f} MVAr (was {result['q_poi']:.2f}), grid-bus E = {e_found:.4f} pu.")
    if abs(v_target - v2) > v_tol or dp > 0.05 or dq > 0.05:
        raise _RegulationUnavailable("roll-back did not reproduce the regulated solution")
    case.E_thevenin = e_found                         # NOTE 2
    return result


# =====================================================================================
# NEW FUNCTION  find_convergent_vsch                -- CTUIL MODIFICATION 2026-10-01 (NEW)
#   PURPOSE    : DIAGNOSTIC ONLY. Called when dispatch_operating_point raises the "load flow did
#                not converge" RuntimeError from set_dispatch.solve_and_measure (i.e. every
#                FNSL_RETRY_OPTIONS option set has already been tried and failed). This function
#                does NOT change the case's actual result. It restarts dispatch from the flat
#                pre-dispatch copy and re-tries the FULL P/Q dispatch at successively HIGHER grid
#                Thevenin source voltages (Vsch -- the e_pu argument of apply_grid_source), purely
#                to find the lowest Vsch at which the load flow converges. Every retry still goes
#                through dispatch_operating_point -> run_case -> set_p/set_q -> solve_and_measure,
#                so it is ALWAYS full Newton-Raphson (psspy.fnsl) with the same FNSL_RETRY_OPTIONS
#                fallback already in solve_and_measure -- this function only changes Vsch, never
#                the load-flow method, per instruction ("always full newton raphson").
#   ON RETURN  : it never returns normally. Whatever it finds (a convergent Vsch, or none up to
#                VSCH_SEARCH_MAX_DEFAULT), it restores the exact state the caller had before the
#                search (same pre_dispatch copy, same original Vsch e0, same sav_in contents) and
#                then RE-RAISES the ORIGINAL exception, so the case is still reported as failed
#                exactly as before this function existed -- the rest of the pipeline (including
#                solve_and_measure's own diagnostic .sav on non-convergence) proceeds unchanged.
#                "This is only [to] identify the point where convergence would happen" per
#                instruction; it is not a substitute dispatch result.
#   CALLED FROM: dispatch_with_poi_voltage, around each dispatch_operating_point() call (both the
#                plain, no-V_POI path and the V_POI search loop).
#   PARAMETERS :
#     setup, case, sav_in   : same meaning as elsewhere in this file.
#     pre_dispatch          : path to the flat (undispatched) copy of sav_in, same file
#                             dispatch_with_poi_voltage already keeps for its own V_POI search
#                             (NOTE 1 below) -- re-used here so the search never corrupts machine
#                             ratings via a previous pass's frozen Qmax=Qmin=Q.
#     e0                    : the Vsch (pu) that just failed to converge.
#     original_exc          : the RuntimeError raised by dispatch_operating_point; re-raised as-is
#                             at the end of this function.
#     e_step, e_max, max_steps : search controls, see the VSCH_SEARCH_* constants above.
# =====================================================================================
def find_convergent_vsch(setup, case, sav_in, pre_dispatch, e0, original_exc,
                          e_step=VSCH_SEARCH_STEP_DEFAULT, e_max=VSCH_SEARCH_MAX_DEFAULT,
                          max_steps=VSCH_SEARCH_MAX_STEPS_DEFAULT):
    psspy = setup.psspy
    print(f"[WARNING] -- case {case.rank}: load flow did not converge at Vsch={e0:.4f} pu "
          f"({original_exc}). Searching upward (diagnostic only) for the Vsch at which it WOULD "
          f"converge -- always full Newton-Raphson; this never changes the case's actual result, "
          f"see the CTUIL MODIFICATION 2026-10-01 note above find_convergent_vsch.")

    candidates = []
    e = e0
    for _ in range(max_steps):
        e = round(e + e_step, 6)
        if e > e_max:
            break
        candidates.append(e)

    found_e = None
    for step, e_try in enumerate(candidates, start=1):
        print(f"[INFO] -- Vsch search step {step}/{len(candidates)}: trying Vsch={e_try:.4f} pu")
        try:
            psspy.case(pre_dispatch)
            apply_grid_source(setup, case, e_pu=e_try)
            psspy.save(sav_in)
            dispatch_operating_point(setup, case, sav_in)
        # --- CTUIL MODIFICATION 2026-10-01 (FIX) --- PURPOSE: case 10 showed that at a higher Vsch
        # the LOAD FLOW itself can start to solve per pass, while set_dispatch.set_q's own outer Q
        # correction loop (undamped, gain 1) then oscillates with GROWING amplitude and exhausts its
        # MAX_ITER cap, raising ValueError("Q at PoI did not converge") -- a different failure mode
        # from the RuntimeError this search was originally written to retry past. Catching only
        # RuntimeError let that ValueError escape uncaught and crash the whole run instead of just
        # this one candidate Vsch. Broadening to ValueError is safe: whatever happens during this
        # search, the function always restores the original (e0) state below and re-raises the
        # ORIGINAL exception -- so catching more failure modes here only makes the search itself more
        # robust, it never changes what is ultimately reported to the caller. See also the separate,
        # deeper finding about set_q's undamped correction -- flagged where it is, not fixed here.
        except (RuntimeError, ValueError):
            continue   # still does not converge at this Vsch -- try the next, higher, step
        # --- END CTUIL MODIFICATION 2026-10-01 (FIX) ---
        found_e = e_try
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        diag_path = os.path.splitext(sav_in)[0] + f"_vsch_search_converged_{e_try:.4f}pu_{stamp}.sav"
        psspy.save(diag_path)
        print(f"[INFO] -- case {case.rank}: load flow CONVERGES at Vsch={e_try:.4f} pu "
              f"(it failed starting from Vsch={e0:.4f} pu). Diagnostic case saved: {diag_path}.")
        break

    if not candidates:
        print(f"[WARNING] -- case {case.rank}: Vsch search has no room to try "
              f"(Vsch={e0:.4f} pu is already at or above the {e_max:.4f} pu ceiling).")
    elif found_e is None:
        print(f"[WARNING] -- case {case.rank}: Vsch search tried {len(candidates)} step(s) up to "
              f"Vsch={candidates[-1]:.4f} pu without converging.")
    else:
        print(f"[INFO] -- case {case.rank}: this only identifies WHERE convergence would happen; "
              f"it does not change this case's actual Vsch, target voltage, or result.")

    # Diagnostic only (see docstring above): restore exactly the state the caller had before this
    # search, then re-raise the SAME error so the normal failure path continues unchanged.
    psspy.case(pre_dispatch)
    apply_grid_source(setup, case, e_pu=e0)
    psspy.save(sav_in)
    raise original_exc


# =====================================================================================
# NEW FUNCTION  estimate_initial_vsch               -- CTUIL MODIFICATION 2026-10-01 (NEW)
#   PURPOSE    : a BETTER FIRST GUESS for the grid Thevenin source voltage (Vsch/e) that
#                dispatch_with_poi_voltage's V_POI search starts from, used ONLY for an
#                off-nominal V_POI target (see the call site below -- a V_POI of exactly 1.0 pu
#                keeps using the plain e=v_target guess, unchanged, per instruction "should not
#                disturb" the nominal case).
#   WHY        : the plain guess e=v_target ignores the voltage drop across the grid's own
#                impedance caused by the case's OWN requested P and Q -- for a case needing a
#                large reactive swing at a stressed voltage (e.g. case 10: V_POI=1.05, PF=0.95
#                lead), that plain guess can be far enough off that the very FIRST (rigid,
#                one-shot) dispatch step fails to converge before the V_POI search's own
#                e += (v_target - v) correction ever gets a chance to run. See the CTUIL
#                MODIFICATION 2026-10-01 note on find_convergent_vsch above for how that was
#                diagnosed (case 10's crash traceback).
#   FORMULA    : the standard linearised two-bus voltage-drop approximation,
#                    V_A - V_B ~= (P_AB*R + Q_AB*X) / V_B
#                applied to the grid Thevenin branch (A = grid/Thevenin bus, B ~= PoI -- see
#                PRECAUTION below), with the case's OWN requested P and Q (export convention:
#                P_AB = -P_target, and Q_AB = -Q_target under this project's "+lag/-lead"
#                convention for Q_target, which cancels the P sign flip -- worked through in
#                detail in chat), giving:
#                    e0 = v_target - (P_target_pu*Rg_pu + Q_target_pu*Xg_pu) / v_target
#   CALLS      : calculate_R_X_grid (same grid impedance apply_grid_source uses), legacy_qref_to_pf
#                (same PF fallback case_to_dispatch_options uses, so the Q_target computed here
#                matches what set_dispatch.py will actually target).
#   GIVES      : float, the estimated Vsch (pu) to use as the FIRST guess, in place of v_target.
#   PRECAUTION (flagged, not silently assumed): this treats the PoI as if it were directly at the
#                far end of the grid Thevenin branch apply_grid_source writes -- it does not model
#                any network between that branch and the actual P_Q/V measurement buses (step-up
#                transformers, cables), nor the plant's own machine/SVG terminal voltage
#                regulation. Checked against two real cases from this project's own runs:
#                case 9 (lag, V_POI=0.95) -> this formula gives e0=0.869 pu vs the ACTUAL PSS/E
#                converged value of 0.883 pu (about 1.4 points off). So this is a BETTER SEED for
#                the existing V_POI search to refine from (which still measures the real PoI
#                voltage after each actual solve and corrects e from there, unchanged) -- it is
#                NOT a replacement for that search and should not be read as a precise prediction.
# =====================================================================================
def estimate_initial_vsch(setup, case, v_target):
    ps = setup.plantSettings
    Rg, Xg, _ = calculate_R_X_grid(case.SCR0, case.XR0, ps)   # pu on S_base, same as apply_grid_source

    p_pu = getattr(case, "P_POI", None)
    p_pu = case.P0 if p_pu is None else p_pu
    p_target_mw = p_pu * ps.Pn

    if getattr(case, "PF", None):
        pf, pf_type = case.PF, (getattr(case, "PF_type", None) or "lag")
    else:
        pf, pf_type = legacy_qref_to_pf(case)
    sign = 1.0 if str(pf_type).lower().startswith("lag") else -1.0
    q_target_mw = sign * p_target_mw * math.tan(math.acos(pf))

    p_target_pu = p_target_mw / ps.S_base
    q_target_pu = q_target_mw / ps.S_base

    e0 = v_target - (p_target_pu * Rg + q_target_pu * Xg) / v_target
    print(f"[INFO] -- case {case.rank}: estimated initial Vsch={e0:.4f} pu for V_POI={v_target:.4f} "
          f"(requested P={p_target_mw:.2f} MW, Q={q_target_mw:.2f} MVAr, Rg={Rg:.5f} Xg={Xg:.5f} pu) "
          f"-- replaces the plain e=V_POI guess; the search below still refines from here using the "
          f"actual solved PoI voltage, unchanged.")
    return e0


# =====================================================================================
# NEW FUNCTION  dispatch_with_poi_voltage           <-- the recommended call in load_psse_model
#   PURPOSE    : same as dispatch_operating_point, and in addition hit a VOLTAGE target at the POI
#                (case column V_POI, for example 0.95 / 1.05 pu) by adjusting the Thevenin source
#                voltage E.
#   WHY        : set_dispatch fixes P and Q at the POI but takes the voltage as it comes from the
#                load flow. The CTU cases need defined POI voltages, so E is corrected here:
#                E_next = E + (V_target - V_poi) until the error is within tolerance.
#   NO V_POI IN THE CASE: one pass of dispatch_operating_point, behaviour = dispatch_operating_point.
#   NOTE 1     : every pass starts from the PRE-dispatch case (copy taken on entry). Reason:
#                a dispatched case has Qmax = Qmin = Q frozen, and set_dispatch would take those
#                frozen values as the machine ratings on the next pass.
#   NOTE 2     : the final E is stored in case.E_thevenin. apply_fault_at_poi uses it so that the
#                residual voltage of a fault is computed from the actual source voltage.
#   NOTE 3     : a Voltage event of the case (PLB file) still starts from U0, not from E.
#                A warning is printed if both are used.
# =====================================================================================
def dispatch_with_poi_voltage(setup, case, sav_in):
    global _BUILD_PRINTED               # CTUIL MODIFICATION 2026-10-03
    if not _BUILD_PRINTED:
        print(f"[INFO] -- {BUILD_STAMP}")
        _BUILD_PRINTED = True
    # --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: I1/K1, Dispatch_source takes over the whole
    # operating point for this one case (see the note above dispatch_from_source). Checked first,
    # ahead of V_POI, since the two are not supported together in this first version (see note).
    if getattr(case, "Dispatch_source", None):
        if getattr(case, "V_POI", None) is not None:
            raise ValueError(f"case {case.rank}: Dispatch source and V_POI together are not supported "
                              f"yet -- see the CTUIL MODIFICATION 2026-09-24 note above dispatch_from_source "
                              f"in dispatch_adapter.py. Clear one of the two for this case.")
        result = dispatch_from_source(setup, case, sav_in)
        collect_dispatch_outputs(result, os.path.dirname(sav_in))
        return result
    # --- END CTUIL MODIFICATION 2026-09-24 ---

    v_target = getattr(case, "V_POI", None)
    # --- CTUIL MODIFICATION 2026-09-29 (item 2, NEW) --- PURPOSE: config-level override, 'POI voltage
    # dispatch = off', to force every case through the plain U0-as-source path regardless of V_POI
    # (e.g. for a full-set before/after comparison run). Default is on (unchanged behaviour: V_POI,
    # when present, always drives the search below). See case_extras.read_extra_config.
    if v_target is not None and not getattr(setup.config, "poi_voltage_dispatch_enabled", True):
        print(f"[INFO] -- case {case.rank}: V_POI={v_target} is set but config 'POI voltage dispatch' "
              f"is off -- using the plain U0-as-source path instead (V_POI ignored for this run).")
        v_target = None

    psspy = setup.psspy

    # --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: the flat pre-dispatch copy (NOTE 1) is now
    # taken here, up front, for BOTH the plain (no V_POI) path below and the V_POI search loop --
    # previously only the V_POI path had it. This lets find_convergent_vsch (above) restart dispatch
    # from a flat case and search for a convergent Vsch no matter which path is in use. Behaviour is
    # unchanged for a case whose load flow converges normally; this only adds a diagnostic search
    # (see find_convergent_vsch) on the non-convergence RuntimeError from solve_and_measure.
    pre_dispatch = os.path.splitext(sav_in)[0] + "_pre_dispatch.sav"
    shutil.copy(sav_in, pre_dispatch)                      # NOTE 1
    try:
        if v_target is None:
            e0 = case.U0
            try:
                return dispatch_operating_point(setup, case, sav_in)
            except RuntimeError as exc:
                find_convergent_vsch(setup, case, sav_in, pre_dispatch, e0, exc)
                raise   # find_convergent_vsch always re-raises original_exc; unreachable in practice
        # --- END CTUIL MODIFICATION 2026-10-01 ---

        v_tol = getattr(setup.config, "v_tolerance", V_TOLERANCE_DEFAULT)

        if any(str(e[0]) in ("Voltage", "dVoltage") for e in case.Events):
            print("[WARNING] -- V_POI is set and the case also has a Voltage/dVoltage event: the PLB profile starts "
                  "from U0, not from the source voltage found here. Check the first samples of the voltage plot.")

        # --- CTUIL MODIFICATION 2026-10-03 (rev 8) --- PoI-voltage regulation through the whole dispatch,
        # simultaneous solution; falls back to the E search below only if it cannot be used or verified.
        if POI_REGULATION_MODE:
            try:
                return dispatch_with_poi_regulation(setup, case, sav_in, pre_dispatch, v_target, v_tol)
            except _RegulationUnavailable as exc:
                print(f"[WARNING] -- case {case.rank}: PoI-voltage regulation mode not usable ({exc}); "
                      f"falling back to the source-voltage (E) search.")
        # --- END CTUIL MODIFICATION 2026-10-03 (rev 8) ---

        # --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: use the better-informed
        # estimate_initial_vsch guess (above) ONLY for an off-nominal V_POI target (e.g. 0.95,
        # 1.05) -- those are the stressed cases this was built for. A V_POI of exactly 1.0 pu
        # (the common/default case, which already converges in one pass with today's plain guess,
        # see case 7/8 in this project's own run logs) is left completely untouched, per
        # instruction ("should not disturb" the nominal case).
        if abs(v_target - 1.0) > 1e-6:
            e = estimate_initial_vsch(setup, case, v_target)
        else:
            e = v_target                                       # unchanged: nominal case, plain guess
        # --- END CTUIL MODIFICATION 2026-10-01 ---
        last_infeasible = None     # CTUIL MODIFICATION 2026-10-03: see the InfeasibleTargetError handler below
        # CTUIL MODIFICATION 2026-10-03: step damping for the source-voltage correction. In the case 9
        # log E flip-flopped 0.8832 <-> 0.9076 for 25 passes (the extreme-limit state and the final
        # target-Q state sit at different PoI voltages, so the correction overshot each time). The
        # step now halves every time the voltage error changes sign; while the error keeps its sign
        # the step stays 1.0, i.e. today's behaviour.
        v_step, prev_err = 1.0, None
        for n in range(1, V_MAX_PASSES + 1):
            psspy.case(pre_dispatch)
            apply_grid_source(setup, case, e_pu=e)
            psspy.save(sav_in)                             # run_case reloads this file
            # --- CTUIL MODIFICATION 2026-10-01 (diagnostic, NEW) --- PURPOSE: mark which V_POI search
            # pass is about to dispatch, and from what source voltage, so set_p/set_q's own per-pass
            # prints (see set_dispatch.py) can be matched back to the right V_POI pass. No logic change.
            print(f"[INFO] -- V-POI search pass {n}: dispatching from the pre-dispatch (flat) case "
                  f"with source E={e:.4f} pu (target V_POI={v_target:.4f})")
            # --- END CTUIL MODIFICATION 2026-10-01 ---
            # --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: when this pass's load flow does not
            # converge (every FNSL_RETRY_OPTIONS set exhausted by solve_and_measure), find_convergent_vsch
            # searches upward from this pass's Vsch (=e) purely to report where convergence would
            # happen, then restores this pass's state and re-raises -- so the V_POI search still fails
            # exactly as it did before, just with that extra diagnostic now printed/saved.
            try:
                result = dispatch_operating_point(setup, case, sav_in)
            except RuntimeError as exc:
                find_convergent_vsch(setup, case, sav_in, pre_dispatch, e, exc)
                raise   # find_convergent_vsch always re-raises original_exc; unreachable in practice
            # --- CTUIL MODIFICATION 2026-10-03 (NEW) --- PURPOSE: never conclude "infeasible" at the
            # WRONG PoI voltage. set_dispatch raises InfeasibleTargetError after solving the plant at
            # its extreme limits (every inverter at Pmax, every machine's Q at its limit) -- but that
            # solve ran at THIS pass's source voltage E, which on the first pass is only an estimate
            # (case 9: E=0.8602 gave a solved V_POI of 0.909 pu, not the required 0.95, so the
            # extreme-limit P read 275.01 MW whereas a manual test at V_POI=0.95 gave 276.3 MW).
            # So the PoI voltage of that SOLVED extreme state is fed back into the same V_POI search:
            # E is corrected and the dispatch redone, until the extreme state itself sits at the
            # required V_POI. Only then is the case reported infeasible, and the figures shown by the
            # last [RESULT] line (set_dispatch) are those at the required PoI voltage. If the
            # corrected pass turns out feasible, the case simply continues as normal.
            except _sd().InfeasibleTargetError as exc:
                last_infeasible = exc
                v = read_poi_voltage(setup)       # live PSS/E state = the solved extreme-limit load flow
                err = v_target - v
                print(f"[INFO] -- V at POI, pass {n} (extreme-limit state, target not met): source E={e:.4f} pu "
                      f"-> V_POI={v:.4f} pu (target {v_target:.4f})")
                if abs(err) <= v_tol:
                    print(f"[RESULT] -- extreme-limit result above is at the required PoI voltage "
                          f"({v:.4f} pu vs {v_target:.4f} pu): the target is genuinely not achievable.")
                    raise
                if prev_err is not None and (err > 0) != (prev_err > 0):
                    v_step *= 0.5
                prev_err = err
                e += v_step * err
                continue
            last_infeasible = None
            # --- END CTUIL MODIFICATION 2026-10-03 ---
            # --- END CTUIL MODIFICATION 2026-10-01 ---
            v = read_poi_voltage(setup)
            err = v_target - v
            print(f"[INFO] -- V at POI, pass {n}: source E={e:.4f} pu -> V_POI={v:.4f} pu (target {v_target:.4f})")
            if abs(err) <= v_tol:
                case.E_thevenin = e                        # NOTE 2
                return result
            # CTUIL MODIFICATION 2026-10-03: the per-machine table printed just above is only a PROVISIONAL
            # result when the PoI voltage is off target -- say so, so it cannot be read as the final answer.
            print(f"[INFO] -- pass {n} result above is PROVISIONAL: it met P/Q at V_POI={v:.4f} pu, not the required "
                  f"{v_target:.4f} pu, so it is NOT the final dispatch. Source voltage is being corrected and the "
                  f"dispatch repeated; only the pass that reaches {v_target:.4f} pu counts.")
            if prev_err is not None and (err > 0) != (prev_err > 0):    # CTUIL MODIFICATION 2026-10-03
                v_step *= 0.5
            prev_err = err
            e += v_step * err
        if last_infeasible is not None:       # CTUIL MODIFICATION 2026-10-03
            print(f"[RESULT] -- V-POI search ended without a converged feasible pass; the last pass ran at "
                  f"V_POI={read_poi_voltage(setup):.4f} pu (required {v_target:.4f} pu). Any earlier pass that "
                  f"showed P/Q on target was at a different PoI voltage and is NOT a valid result.")
            raise last_infeasible
        raise ValueError(f"case {case.rank}: V at POI did not reach {v_target} pu within {V_MAX_PASSES} passes (last {v:.4f})")
    finally:
        if os.path.exists(pre_dispatch):
            os.remove(pre_dispatch)
