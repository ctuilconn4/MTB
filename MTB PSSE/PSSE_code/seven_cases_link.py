"""seven_cases_link.py  -  NEW FILE (CTUIL, 2026-10-14)

PURPOSE
    The 34 dynamic scenarios of the MTB run need only seven distinct steady-state operating points (C1..C7 of
    prepare_seven_cases.py). This file connects the two:

      1. ensure_seven_cases   - called ONCE at the start of the MTB run (execute_psse.main). It reads every case of
                                the run, decides which of the seven operating points are needed, and prepares ONLY
                                the missing / failed / out-of-date ones with prepare_seven_cases.py, using the plant
                                data of the Excel Settings sheet. Files that are already converged in the folder are
                                kept (nothing is prepared again) unless overwrite is asked for.
      2. use_seven_case       - called for EVERY dynamic case (sim_functions_psse.load_psse_model). When the case
                                matches one of the seven and its file is converged, that file is loaded and becomes the
                                case's steady state, instead of running the per-case dispatch. Any case that does not
                                match (or whose file is not available) runs the old per-case dispatch, so nothing stops.

    No class is defined here; everything is a function. The only module-level data is _STATE (a dict).

SETTINGS  (config.ini, all optional; the function argument overwrite_seven_cases of execute_psse.main / run_psse wins)
        Use seven cases       = on        on: use this feature (default). off: every case runs its own dispatch, as before
        Seven cases folder    =           folder of the seven .sav files (default: <PSSE Project folder path>/seven_cases)
        Overwrite seven cases = off       on: prepare the needed files again even if converged files exist (default off)

HOW A DYNAMIC CASE IS MATCHED TO ONE OF THE SEVEN (case_request, match_tag)
        P   = P_POI (or P0) x 100 %  of Pn        within 0.5 % of Pn of the seven's P %
        PF  = PF / PF type (or derived from Qref0 and P0, like the per-case dispatch does)   within 0.005, same lag / lead
        V   = V_POI if the case sheet has it, otherwise U0, taken as the voltage AT THE POI (that is how the seven
              cases are defined)                                                             within 0.005 pu
    A case with 'Dispatch source' filled in is never matched (it has its own operating point).
    The seven files are prepared for ONE grid strength: the SCR0 / XR0 that most matched cases have (the reference
    grid). A case with another SCR0 / XR0 (more than 1 % different) cannot reuse the files and runs its own dispatch.

CALLS     prepare_seven_cases.prepare_seven_cases, dispatch_adapter.case_to_dispatch_options / apply_grid_source,
          helper_functions.calculate_R_X_grid
"""
from __future__ import annotations

import json
import os
import shutil
from types import SimpleNamespace

# Matching thresholds (edit here if a different closeness is wanted).
SEVEN_MATCH_P_PCT = 0.5       # % of Pn
SEVEN_MATCH_PF = 0.005
SEVEN_MATCH_V = 0.005         # pu
SEVEN_MATCH_GRID = 0.01       # relative difference of SCR0 / XR0 (and of the grid R, X)
UPF = 0.9999                  # pf at or above this = unity

# The only module data: what ensure_seven_cases found, read by use_seven_case.
#   active - the feature is on and ensure_seven_cases ran;  files - {tag: {"sav", "e", "name", "status"}}
#   ranks  - {case rank: tag or None};  grid - (SCR0, XR0) the files were prepared for;  folder - the folder
_STATE = dict(active=False, files={}, ranks={}, grid=None, folder=None)


def _prep():
    """prepare_seven_cases is imported on first use: it imports set_dispatch, which imports psspy, and psspy only
    becomes importable after PSSESetupFunctionsFinal.__init__ (same reason as dispatch_adapter._sd)."""
    from PSSE_code import prepare_seven_cases as prep
    return prep


def case_request(setup, case):
    """The operating point one dynamic case asks for.

    Gives : dict(p_pct, pf, pf_type, v) or None when it cannot be worked out (the case then runs its own dispatch).
            p_pct is % of Pn at the PoI; v is V_POI if given, otherwise U0 (taken as the PoI voltage).
    """
    from PSSE_code.dispatch_adapter import case_to_dispatch_options
    try:
        o = case_to_dispatch_options(setup, case, "")
        v = getattr(case, "V_POI", None)
        if v is None:
            v = getattr(case, "U0", None)
        if v is None:
            v = 1.0
        return dict(p_pct=float(o["dispatch_pct"]), pf=float(o["pf"]), pf_type=str(o["pf_type"]).lower(), v=float(v))
    except Exception:
        return None


def match_tag(req, specs):
    """Tag (C1..C7) of the seven operating points that the request matches, or None."""
    if req is None:
        return None
    for sp in specs:
        if abs(req["p_pct"] - sp["p_pct"]) > SEVEN_MATCH_P_PCT or abs(req["v"] - sp["v_poi"]) > SEVEN_MATCH_V:
            continue
        upf_req, upf_sp = req["pf"] >= UPF, sp["pf"] >= UPF
        if upf_req != upf_sp:
            continue
        if not upf_req and (abs(req["pf"] - sp["pf"]) > SEVEN_MATCH_PF or req["pf_type"] != sp["pf_type"]):
            continue
        return sp["tag"]
    return None


def _same(a, b):
    """True when two numbers differ by less than SEVEN_MATCH_GRID (relative)."""
    return abs(a - b) <= SEVEN_MATCH_GRID * max(abs(a), abs(b), 1e-12)


def plan_cases(setup, psse_cases):
    """Which of the seven does every case need?

    Gives : (ranks, needed, ref_grid)
            ranks    - {rank: tag or None}
            needed   - tags needed by at least one case (in C1..C7 order)
            ref_grid - (SCR0, XR0) of the most common grid among the matched cases, or None
    """
    prep = _prep()
    ranks, grids = {}, {}
    for case in psse_cases:
        tag = None
        if not getattr(case, "Dispatch_source", None):
            tag = match_tag(case_request(setup, case), prep.SEVEN_CASES)
        ranks[case.rank] = tag
        if tag:
            key = (round(float(case.SCR0), 3), round(float(case.XR0), 3))
            grids[key] = grids.get(key, 0) + 1
    needed = [sp["tag"] for sp in prep.SEVEN_CASES if sp["tag"] in set(t for t in ranks.values() if t)]
    ref = max(grids, key=grids.get) if grids else None
    return ranks, needed, ref


def _base_for_seven(setup, base_sav, folder, ref_grid):
    """The flat base case the seven are built from, with the reference grid impedance in the Thevenin branch.

    If the base file already has that impedance (within 1 %) the base file itself is used, so files prepared earlier
    from it stay valid. Otherwise <folder>/_seven_base.sav is made (once; it is only made again when the base file
    or the reference grid changes, so its date stays stable and the converged files are not rebuilt for nothing).
    Gives : (path of the base to use, Rg, Xg)
    """
    from PSSE_code.dispatch_adapter import apply_grid_source
    from PSSE_code.helper_functions import calculate_R_X_grid
    ps, psspy = setup.plantSettings, setup.psspy
    Rg, Xg, _ = calculate_R_X_grid(ref_grid[0], ref_grid[1], ps)
    psspy.case(base_sav)
    rx = _prep()._read_grid_rx(ps.Grid_impedance_branch_from_bus, ps.Grid_impedance_branch_to_bus,
                               ps.Grid_branch_circuit_id, None)
    if rx is not None and _same(rx[0], Rg) and _same(rx[1], Xg):
        return base_sav, Rg, Xg
    derived, meta = os.path.join(folder, "_seven_base.sav"), os.path.join(folder, "_seven_base.json")
    want = dict(src=os.path.normcase(base_sav), size=os.path.getsize(base_sav), mtime=int(os.path.getmtime(base_sav)),
                R=round(Rg, 8), X=round(Xg, 8))
    have = None
    try:
        with open(meta, encoding="utf-8") as f:
            have = json.load(f)
    except (OSError, ValueError):
        pass
    if have != want or not os.path.exists(derived):
        psspy.case(base_sav)
        apply_grid_source(setup, SimpleNamespace(U0=1.0, SCR0=ref_grid[0], XR0=ref_grid[1]))
        psspy.save(derived)
        with open(meta, "w", encoding="utf-8") as f:
            json.dump(want, f)
        print(f"[INFO] -- seven cases: base case with the reference grid (SCR {ref_grid[0]:g}, X/R {ref_grid[1]:g}) "
              f"written to {derived}")
    return derived, Rg, Xg


def ensure_seven_cases(setup, psse_cases, overwrite=None):
    """Make sure the seven steady-state files needed by this run exist; prepare only what is missing.

    Takes : setup      - PSSESetupFunctionsFinal (psspy, config, plantSettings; PSS/E must already be initialised)
            psse_cases - the cases of this run
            overwrite  - None: use config 'Overwrite seven cases' (default off); True: prepare the needed files again
                         even if converged ones exist; False: keep converged ones
    Gives : the dict {tag: info} of usable (converged) files; also stored for use_seven_case. Never raises: any
            problem is printed and the cases then run their own dispatch, so the batch is never stopped here.
    """
    _STATE.update(active=False, files={}, ranks={}, grid=None, folder=None)
    cfg = setup.config
    if not getattr(cfg, "seven_cases_enabled", True):
        print("[INFO] -- seven cases: switched off (config 'Use seven cases = off'); every case runs its own dispatch.")
        return {}
    if not getattr(cfg, "poi_voltage_dispatch_enabled", True):
        print("[INFO] -- seven cases: not used because config 'POI voltage dispatch = off' (the seven are defined by the "
              "voltage at the PoI); every case runs its own dispatch.")
        return {}
    try:
        ps = setup.plantSettings
        if overwrite is None:
            overwrite = bool(getattr(cfg, "seven_cases_overwrite", False))
        folder = os.path.abspath(getattr(cfg, "seven_cases_folder", "") or os.path.join(cfg.FolderPathPSSE, "seven_cases"))
        os.makedirs(folder, exist_ok=True)
        ranks, needed, ref = plan_cases(setup, psse_cases)
        n_match = sum(1 for t in ranks.values() if t)
        print(f"[INFO] -- seven cases: {n_match} of {len(ranks)} case(s) of this run match one of the seven operating "
              f"points ({', '.join(needed) if needed else 'none'}); folder {folder}")
        for tag in needed:
            print(f"[INFO] -- seven cases:   {tag} used by case rank(s) {[r for r, t in ranks.items() if t == tag]}")
        unmatched = [r for r, t in ranks.items() if not t]
        if unmatched:
            print(f"[INFO] -- seven cases:   no match (own dispatch): rank(s) {unmatched}")
        _STATE.update(ranks=ranks, grid=ref, folder=folder)
        if not needed:
            _STATE["active"] = True
            return {}
        prep = _prep()
        base_sav = os.path.abspath(cfg.PathBaseModelPSSEsav)
        base_use, Rg, Xg = _base_for_seven(setup, base_sav, folder, ref)
        dd = getattr(cfg, "dispatch_defaults", {}) or {}
        print(f"[INFO] -- seven cases: {'OVERWRITE requested: preparing' if overwrite else 'preparing only what is missing for'} "
              f"{', '.join(needed)} (reference grid SCR {ref[0]:g}, X/R {ref[1]:g}; Pn {ps.Pn:g} MW)")
        results = prep.prepare_seven_cases(
            sav_in=base_use, poi_bus=ps.P_Q_meas_from_bus, poi_meas_bus=ps.P_Q_meas_to_bus,
            grid_bus=ps.Grid_impedance_branch_from_bus, cq_mw=ps.Pn, output_dir=folder, run_only=needed,
            only_missing_or_failed=not overwrite, q_mode=dd.get("q_mode", "svg_first"), svg_pct=dd.get("svg_pct", 100.0),
            p_tolerance=dd.get("tolerance", 0.5), v_tolerance=getattr(cfg, "v_tolerance", 0.002),
            grid_to_bus=ps.Grid_impedance_branch_to_bus, grid_circuit_id=str(ps.Grid_branch_circuit_id),
            grid_rx_pu=(Rg, Xg), init_psse=False)
        for r in results:
            if r.get("status") == "OK" and r.get("sav_file") and os.path.exists(r["sav_file"]):
                _STATE["files"][r["tag"]] = dict(sav=r["sav_file"], e=r.get("e_thevenin"), name=r.get("name"), status="OK")
            else:
                _STATE.setdefault("bad", {})[r.get("tag")] = r.get("status")
        _STATE["active"] = True
        bad = [t for t in needed if t not in _STATE["files"]]
        print(f"[RESULT] -- seven cases ready: {', '.join(t for t in needed if t in _STATE['files']) or 'none'}"
              + (f"; NOT available (cases using them run their own dispatch): {', '.join(bad)}" if bad else ""))
    except Exception as exc:                                  # never stop the batch here
        _STATE.update(active=False, files={})
        print(f"[WARNING] -- seven cases: could not be prepared ({type(exc).__name__}: {exc}); every case runs its own dispatch.")
    return dict(_STATE["files"])


def use_seven_case(setup, case, case_model_sav):
    """Load the converged seven-case file as this dynamic case's steady state, if there is one for it.

    Takes : setup, case, case_model_sav (the case's own .sav; the file is saved over it, like the dispatch does)
    Gives : True when the seven-case file was used (the per-case dispatch must then be skipped); False otherwise.
    Notes : the machines' real Q limits are read from the BASE case by read_generator_ratings BEFORE this is called,
            exactly as for the per-case dispatch; the seven files have the limits frozen by set_dispatch, the same
            as the per-case dispatch result has.
    """
    if not _STATE["active"]:
        return False
    tag = _STATE["ranks"].get(case.rank)
    if tag is None:
        print(f"[INFO] -- case {case.rank}: no matching seven-case operating point, running its own dispatch.")
        return False
    info = _STATE["files"].get(tag)
    if info is None:
        print(f"[INFO] -- case {case.rank}: seven-case file {tag} is not available (see the seven-case messages at the "
              f"start of the run), running its own dispatch.")
        return False
    ref = _STATE["grid"]
    if ref is not None and not (_same(float(case.SCR0), ref[0]) and _same(float(case.XR0), ref[1])):
        print(f"[INFO] -- case {case.rank}: SCR0 {case.SCR0:g} / X/R {case.XR0:g} differ from the grid the seven were "
              f"prepared for (SCR {ref[0]:g} / X/R {ref[1]:g}), running its own dispatch.")
        return False
    psspy = setup.psspy
    psspy.case(info["sav"])
    psspy.save(case_model_sav)
    try:
        case.E_thevenin = float(info["e"])
    except (TypeError, ValueError):
        pass
    report = os.path.splitext(info["sav"])[0] + "_report.csv"
    if os.path.exists(report):
        try:
            shutil.copy(report, os.path.join(os.path.dirname(case_model_sav), f"case_{case.rank}_{tag}_report.csv"))
        except OSError:
            pass
    print(f"[RESULT] -- case {case.rank}: steady state taken from the converged seven-case file {os.path.basename(info['sav'])} "
          f"({tag}); no per-case dispatch needed.")
    return True
