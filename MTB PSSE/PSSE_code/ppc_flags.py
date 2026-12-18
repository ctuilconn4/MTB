"""
ppc_flags.py  -  NEW FILE (CTUIL customisation of MTB PSS/E)

    set_ppc_flags(setup, case)               replaces  set_P_mode(case) + set_Q_mode(case)
    audit_ppc_flags(setup, case, expected)   reads the flags back from the model and prints them
    add_case_dyr_blocks(dyr_case_path, case, config)   adds the FFR model to the .dyr copy of ONE case

The flags belong to the HPLNTDU plant controller:
    RefFlag  = ICON(M+5)  0 = Q control, 1 = V control, 2 = PF control   (Settings: 'Qmode ICON Index')
    Fflag    = ICON(M+6)  0 = no p(f), 1 = p(f) active                    (Settings: 'Pmode ICON Index')
    Qflag    = ICON(M+34) must stay 1                                     (Settings: 'Qflag ICON index', optional)
"""
from __future__ import annotations

import case_setup as cs
from PSSE_code.helper_functions import psse_id   # CTUIL MODIFICATION 2026-09-29 (item 3)

DEFAULT_QFLAG_ICON_INDEX = 34      # used only if a case gives Qflag but the Settings sheet has no index


# =====================================================================================
# HELPER  legacy_flags_from_modes
#   PURPOSE    : turn the case sheet's 'Qmode' / 'Pmode' text into flag values, CORRECTLY.
#   WHAT IT FIXES: the old set_Q_mode wrote 2 for 'q(u)' and 1 for 'pf'. The model expects
#                RefFlag 1 = voltage control (q(u)) and 2 = power factor control (pf), so the two
#                modes were swapped. Here: q -> 0, q(u) -> 1, pf -> 2.
#   Fflag      : 0 for 'no p(f)', 1 for lfsm / fsm / lfsm+fsm (same as the old set_P_mode).
#   RETURNS    : (refflag, fflag), each an int or None when the mode is not defined.
# =====================================================================================
def legacy_flags_from_modes(case):
    q_mode = cs.QMODES[case.Qmode.lower()]
    p_mode = cs.PMODES[case.Pmode.lower()]
    ref = {0: 0, 1: 1, 2: 2}.get(q_mode)
    ff = {0: 0, 1: 1, 2: 1, 3: 1}.get(p_mode)
    return ref, ff


# =====================================================================================
# NEW FUNCTION  set_ppc_flags
#   PURPOSE    : write RefFlag, Fflag and Qflag to the plant controller in ONE place, with
#                explicit values from the case sheet when they are given.
#   REPLACES   : psse_setup.set_P_mode(case) and psse_setup.set_Q_mode(case) in execute_psse.main.
#   WHAT IT FIXES: 1. the q(u) / pf swap (see legacy_flags_from_modes);
#                  2. flags could not be set to anything the Qmode / Pmode drop-down does not
#                     offer (for example RefFlag with the voltage droop of the CTU cases);
#                  3. Qflag was never written. Value 0 is refused, because it disconnects the
#                     reactive power loop of the model.
#   VALUES     : case columns RefFlag / Fflag / Qflag if filled in, otherwise the corrected
#                mapping from Qmode / Pmode. Qflag is only written when the case gives it or the
#                Settings sheet has a 'Qflag ICON index' row.
#   HOW IT WRITES: through setup._apply_icon_setting, so the PPC-bus case and the single
#                aggregated machine case behave exactly as before.
#   RETURNS    : dict of what was written {name: (icon_number, value)}, used by audit_ppc_flags.
# =====================================================================================
def set_ppc_flags(setup, case):
    ps = setup.plantSettings
    ppc = ps.PPC_model_name

    ref_default, f_default = legacy_flags_from_modes(case)
    ref = getattr(case, "RefFlag", None)
    ref = ref_default if ref is None else int(ref)
    fflag = getattr(case, "Fflag", None)
    fflag = f_default if fflag is None else int(fflag)
    qflag = getattr(case, "Qflag", None)
    qflag = None if qflag is None else int(qflag)

    if qflag is not None and qflag == 0:
        raise ValueError(f"case {case.rank}: Qflag = 0 is not allowed (it disconnects the reactive power loop of the PPC).")

    qflag_index = getattr(ps, "Qflag_icon_index", None)
    if qflag is None and qflag_index is not None:
        qflag = 1                                             # 'Qflag must stay 1'
    if qflag is not None and qflag_index is None:
        qflag_index = DEFAULT_QFLAG_ICON_INDEX

    written = {}
    if ref is not None:
        written["RefFlag"] = (ps.Qmode_icon_index + 1, ref)
    else:
        print(f"[INFO] -- Qmode '{case.Qmode}' has no RefFlag defined: RefFlag not written.")
    if fflag is not None:
        written["Fflag"] = (ps.Pmode_icon_index + 1, fflag)
    else:
        print(f"[INFO] -- Pmode '{case.Pmode}' has no Fflag defined: Fflag not written.")
    if qflag is not None:
        written["Qflag"] = (qflag_index + 1, qflag)

    for name, (icon, value) in written.items():
        print(f"[INFO] -- PPC {name}: ICON {icon} = {value}")
        if setup.psse:
            setup._apply_icon_setting(ppc, icon, value)
        else:
            print(f"[TEST MODE] -- Would set {name} ICON {icon} = {value}")

    audit_ppc_flags(setup, case, written)
    return written


# =====================================================================================
# NEW FUNCTION  audit_ppc_flags
#   PURPOSE    : read the three flags BACK from the loaded model and print Excel / written / model
#                side by side, so a wrong flag is seen in the log before the simulation starts.
#   LIMITS     : works for the PPC-at-bus (Multimachine Enable) arrangement only, and uses
#                cctmind_buso and dsival, whose exact use is TO CHECK for your PSS/E version.
#                Any failure only prints a note. It never stops the run.
# =====================================================================================
def audit_ppc_flags(setup, case, written):
    if not setup.psse:
        return
    ps = setup.plantSettings
    if not ps.MultimachineEnable:
        print("[INFO] -- PPC flag read-back is available only with Multimachine Enable = True.")
        return
    try:
        ierr, first_icon = setup.psspy.cctmind_buso(ps.PPC_bus, str(ps.PPC_model_name), 'ICON')
        if ierr != 0:
            raise RuntimeError(f"cctmind_buso ierr={ierr}")
        excel = {"RefFlag": getattr(case, "RefFlag", None), "Fflag": getattr(case, "Fflag", None),
                 "Qflag": getattr(case, "Qflag", None)}
        print("    flag      Excel    written   in model")
        for name, (icon, value) in written.items():
            ierr, in_model = setup.psspy.dsival('ICON', first_icon + icon - 1)
            flag = "" if ierr == 0 and in_model == value else "   <-- differs"
            print(f"    {name:<8}  {str(excel[name]):<7}  {value:<8}  {in_model if ierr == 0 else '?'}{flag}")
    except Exception as e:
        print(f"[INFO] -- audit_ppc_flags could not read the model back ({e}).")


# =====================================================================================
# NEW FUNCTION  add_case_dyr_blocks
#   PURPOSE    : add the fast frequency response model (FFR) to the dynamic data of the cases
#                that ask for it (case column FFR = 1).
#   WHERE      : execute_psse.main, right after setup_case_files, i.e. on the .dyr COPY of this
#                case only. That copy is read later by dyre_new in load_psse_model.
#   WHY        : the FFR model must exist only in the FFR cases. Because the copy is per case and
#                is never merged back into the base .dyr, no clean-up is needed and the other
#                cases can never see it.
#   NEEDS      : config.ini key 'FFR template path' = a text file holding ONE dyr record PATTERN,
#                with {bus} and {id} in place of a generator's own bus number and machine ID (see
#                WTGIBFFRA's own DYR syntax: "IBUS 'WTGIBFFRA' ID  ICON(M), CON(J) to CON(J+44) /" --
#                one record per MACHINE, same as GENCLS/REGCA1/etc, not one record per plant).
#   RETURNS    : True if at least one record was added.
#
#   --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: support WTGIBFFRA (Siemens PSS/E 36.5.0 Model
#   Library, Chapter 29 -- Inertial Based Fast Frequency Response Model) for FFR testing. Its DYR
#   syntax is per-machine (IBUS + ID), like any other dynamic model row, not a single plant-wide
#   block -- so the previous version of this function (verbatim single-block append) could only ever
#   support a plant-level FFR model. This version reads the template as a PATTERN and renders one
#   record per real generator (bus, machine ID substituted), skipping SVGs (Pmax = 0): FFR is a
#   real-power response and does not apply to a static var device. The frequency-measurement ICON
#   (M) is left at 0, i.e. each machine's OWN bus, per CTUIL's instruction and the model's own
#   documented default when ICON(M) is 0 or not found. OLD CODE (single verbatim block, still valid
#   for a genuinely plant-wide FFR/aux model) kept below, commented out.
# =====================================================================================
def add_case_dyr_blocks(dyr_case_path, case, config, plantSettings):
    if not getattr(case, "FFR", 0):
        return False
    template = getattr(config, "ffr_template_path", "")
    if not template:
        raise ValueError(f"case {case.rank}: FFR = 1 but config.ini has no 'FFR template path'.")
    with open(template, "r") as f:
        pattern = f.read().rstrip("\n")

    # One WTGIBFFRA record per real generator (SVGs, Pmax = 0, are excluded -- see modification note above).
    generators = [g for g in plantSettings.Generators if getattr(g, "kind", "IBR") != "SVG"]
    if not generators:
        print(f"[INFO] -- case {case.rank}: no non-SVG generators found, FFR model not added.")
        return False

    blocks = [pattern.format(bus=g.bus, id=g.machine_id) for g in generators]
    combined = "\n\n".join(blocks)

    with open(dyr_case_path, "r") as f:
        existing = f.read()
    if "'WTGIBFFRA'" in existing:
        print(f"[INFO] -- FFR block already present in {dyr_case_path}")
        return False
    with open(dyr_case_path, "a") as f:
        f.write("\n" + combined + "\n")
    print(f"[INFO] -- FFR model appended to the dyr file of case {case.rank} "
          f"({len(generators)} generator(s): bus {', '.join(str(g.bus) for g in generators)})")
    return True


# =====================================================================================
# NEW FUNCTION  set_ffr_runtime_status  -- CTUIL MODIFICATION 2026-09-29 (item 3, NEW)
#   INTENTION  : alternative to add_case_dyr_blocks's per-case .dyr text-templating -- toggles the
#                FFR model already present in every case's base .dyr in-service/out-of-service, per
#                case, at runtime, instead of editing .dyr files. Selected by config.ini's 'FFR
#                method' key: 'dyr_template' (default) leaves this function uncalled; 'wnmod_status'
#                calls it instead of add_case_dyr_blocks, at the same call site in load_psse_model
#                (sim_functions_psse.py). Both paths are always present in the code; the config key
#                only chooses which one runs -- nothing here removes or changes add_case_dyr_blocks.
#   CALLS      : setup.psspy.wnmod_status(bus, id, mtype=10, status) once per real (non-SVG)
#                generator -- mtype=10 is the renewable "paux control model", assumed to be where
#                the FFR/auxiliary power-injection logic lives in the WTGFFRA/WTGIBFFRA model.
#   GIVES      : True if at least one generator's FFR model status was set, else False (mirrors
#                add_case_dyr_blocks's return convention).
#   PRECAUTIONS: (1) requires the FFR model (WTGFFRA/WTGIBFFRA) to already exist in EVERY case's
#                base .dyr -- unlike add_case_dyr_blocks, this function never adds the model itself,
#                only switches an existing one on/off. If the model is missing from a case's .dyr,
#                psspy.wnmod_status returns a nonzero ierr (2 = no model of that type at this
#                machine, 4 = machine not renewable, 6 = machine not found), raised here as
#                RuntimeError rather than silently ignored.
#                (2) mtype=10 is a documented assumption from the PSS/E API manual, not independently
#                verified against this project's specific FFR model variant -- worth a one-case
#                sanity check (compare a known-good FFR run's response against this method's) before
#                relying on it for real cases.
#                (3) SVGs are skipped, same convention as add_case_dyr_blocks (FFR is a real-power
#                response, does not apply to a static var device).
# =====================================================================================
def set_ffr_runtime_status(setup, case):
    status = 1 if getattr(case, "FFR", 0) else 0
    generators = [g for g in setup.plantSettings.Generators if getattr(g, "kind", "IBR") != "SVG"]
    if not generators:
        print(f"[INFO] -- case {case.rank}: no non-SVG generators found, FFR runtime status not set.")
        return False
    for g in generators:
        ierr = setup.psspy.wnmod_status(g.bus, psse_id(g.machine_id), 10, status)
        if ierr != 0:
            raise RuntimeError(
                f"case {case.rank}: wnmod_status(bus={g.bus}, id={g.machine_id}, mtype=10, "
                f"status={status}) returned ierr={ierr}. This usually means the FFR model is not "
                f"present in this case's base .dyr; with 'FFR method = wnmod_status', the FFR model "
                f"must be added to every case's base .dyr up front (unlike 'FFR method = "
                f"dyr_template', which adds it per case)."
            )
    print(f"[INFO] -- case {case.rank}: FFR runtime status set to "
          f"{'in-service' if status else 'out-of-service'} for {len(generators)} generator(s): "
          f"bus {', '.join(str(g.bus) for g in generators)} (mtype=10, wnmod_status).")
    return True


# OLD CODE (kept for reference -- appends the template file's text VERBATIM, once, unchanged. Valid
# only if a future FFR/aux model is genuinely plant-wide rather than per-machine; if reverted to,
# the template file must go back to being plain text with no {bus}/{id} placeholders):
# def add_case_dyr_blocks(dyr_case_path, case, config):
#     if not getattr(case, "FFR", 0):
#         return False
#     template = getattr(config, "ffr_template_path", "")
#     if not template:
#         raise ValueError(f"case {case.rank}: FFR = 1 but config.ini has no 'FFR template path'.")
#     with open(template, "r") as f:
#         block = f.read().rstrip("\n")
#     with open(dyr_case_path, "r") as f:
#         existing = f.read()
#     if block.strip() and block.strip() in existing:
#         print(f"[INFO] -- FFR block already present in {dyr_case_path}")
#         return False
#     with open(dyr_case_path, "a") as f:
#         f.write("\n" + block + "\n")
#     print(f"[INFO] -- FFR model appended to the dyr file of case {case.rank}")
#     return True
