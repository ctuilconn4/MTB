"""run_seven_cases.py  --  edit the values in SETTINGS below, then run this file.

Keep it in the same folder as prepare_seven_cases.py and set_dispatch.py
(or make sure both are importable). Nothing else needs to be changed.
"""
from prepare_seven_cases import prepare_seven_cases

# ---------------------------------------------------------------------------------- EDIT HERE
SETTINGS = dict(
    # ---- required ---------------------------------------------------------------------
    sav_in       = r"C:\Users\YASH\Downloads\mtb_psse_dea_v3.0_koppal\mtb_psse_dea_v3.0\170MW_Koppal - Copy.sav",   # flat, pre-dispatch case (grid impedance included)
    poi_bus      = 6000,                                # PoI bus number
    poi_meas_bus = 6001,                                # plant-end bus of the measurement line
    grid_bus     = 7000,                                # slack / grid generator bus
    cq_mw        = 170,                                # connectivity quantum, MW
    output_dir   = r"C:\Users\YASH\Downloads\mtb_psse_dea_v3.0_koppal\mtb_psse_dea_v3.0\seven_cases",               # the seven .sav files are saved here

    # ---- needed to estimate E for the 0.95 lead / lag cases (C6, C7); not needed for upf cases -----------
    # The source voltage E is set from V - (P R + Q X)/V before every load flow of the P and Q stages.
    # Give EITHER the Thevenin branch (grid_bus -> grid_to_bus) OR its R, X directly.
    # If both are None, E stays fixed during the P and Q stages (warning printed).
    grid_to_bus     = 7000,                             # Grid_impedance_branch_to_bus
    grid_circuit_id = "1",                              # circuit id of that branch
    grid_rx_pu      = None,                             # or (R, X) in pu on the system MVA base, e.g. (0.0004, 0.0036)

    # ---- optional -----------------------------------------------------------------------
    run_only               = ["C6"],  # None = all seven; or ["C4", "C6"] / [4, 6] for specific cases
                                      # (set to rebuild only C7 with the new P tightening; use None for all seven)
    only_missing_or_failed = False,   # True  = prepare only missing / NOT_CONVERGED / NOT_ACHIEVABLE / BEST_EFFORT cases
                                      # False = prepare every selected case again
    circuit_id             = "1",     # circuit id of the measurement line
    q_mode                 = "svg_first",
    svg_pct                = 100.0,
    p_tolerance            = 0.5,     # % of cq_mw, for P (and for Q when q_tolerance is None)
    q_tolerance            = None,    # % of cq_mw; a number gives Q its own limit
    v_tolerance            = 0.002,   # pu, PoI voltage
    # v_bus                = None,    # bus whose voltage is controlled (default: poi_bus)
    stop_on_error          = False,   # False = a failed case never stops the others

    # ---- robustness (stage one, 2026-10-14) ----------------------------------------------
    use_warm_start         = True,    # True  = pass 2 onward starts from the previous pass's solved state;
                                      #         the cold start (flat base case) stays as the last fallback
    attempt_budget         = 60,      # max attempts per case, then the best solved state is saved
    capacity_limited       = True,    # True  = a target slightly above installed Pmax is accepted when, with every
                                      #         inverter at Pmax and Q set for the PF, P at the PoI is within tolerance
                                      #         (needs the edited set_dispatch.py)
    save_best_effort       = True,    # True  = a case that cannot be accepted is saved as <name>_BEST_EFFORT.sav
    p_tighten              = 0.1,     # P is improved with the inverter headroom while |P error| > this x P tolerance
                                      # (0 = off, P is accepted anywhere inside the tolerance)
    p_aim                  = 0.2,     # preferred side: P is aimed slightly ABOVE the target (0.2 x tolerance above it,
                                      # e.g. +0.28 MW); P between target and target + 0.4 x tolerance is left alone.
                                      # 0 = aim at the target itself
    p_max_search           = True,    # S12 (2026-10-14): last option of the P loop -- if the P iteration does not converge, a bracket /
                                      # max-P search finds the nearest solvable P (or reports the real maximum). False = off

    # ---- recovery steps when a pass does not converge (stage two, 2026-10-14) -------------
    # Order inside one pass: warm start -> E ramp -> E shift -> cold start (the method used before, always last).
    use_e_ramp             = True,    # True  = move E from the flat case to its start value in small steps (halved on failure)
    e_ramp_step            = 0.02,    # pu, first step size of the E ramp
    use_e_shift            = True,    # True  = retry with the start E moved by +-0.01, +-0.02 ... pu
    e_shift_max            = 0.05,    # pu, largest shift tried
)
# ------------------------------------------------------------------------------------------

if __name__ == "__main__":
    required = ("poi_bus", "poi_meas_bus", "grid_bus", "cq_mw")
    missing = [k for k in required if SETTINGS.get(k) is None]
    if missing:
        raise SystemExit(f"Edit SETTINGS in run_seven_cases.py first: {', '.join(missing)} not set.")
    results = prepare_seven_cases(**SETTINGS)
