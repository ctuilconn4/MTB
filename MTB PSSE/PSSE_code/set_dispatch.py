"""Set P and Q dispatch of a renewable plant in PSS/E for ONE case.

The options come from case.csv (or case_options.xlsx) and/or are passed in by another file.

INPUT   case.csv, one header row and one data row with the columns
          case_name, file_choice, sav_in, poi_bus, poi_meas_bus, cq_mw, dispatch_pct,
          pf, pf_type, q_mode, svg_pct, tolerance
          # CTUIL MODIFICATION 2026-09-24 -- PURPOSE: D12, "grid_bus" renamed "poi_meas_bus" (the old
          # name was the opposite of what it described -- it is the "PoI_Measurement" bus, nearer the
          # PLANT, not the grid). A "grid_bus" column/keyword is still read as an alias, see convert_case.
        If case.csv is NOT in the folder it is created from case_options.xlsx (first sheet,
        option name in column A, value in column B, with drop-downs), and then used.
        If case.csv IS in the folder it is used as it is and the Excel file is ignored.
        To pick up a change made in Excel, delete case.csv first.
OUTPUT  <case_name>_<dispatch>pct_PF<pf><type>.sav   new dispatched case (New_Set only)
        <same name>_report.csv                        per-machine P and Q report
        the same per-machine table is also printed on screen

CALLING FROM ANOTHER FILE
        from set_dispatch import set_dispatch
        result = set_dispatch(dispatch_pct=50, pf=0.95, pf_type="lead")      # rest from case.csv
        result = set_dispatch(case_name="c1", file_choice="New_Set", sav_in="base.sav", poi_bus=100,
                              poi_meas_bus=40003, cq_mw=1000, dispatch_pct=100, pf=1, pf_type="lag",
                              q_mode="svg_first", svg_pct=100, tolerance=0.5) # csv / Excel not needed
                              # (grid_bus=40003 also still works, kept as an alias for poi_meas_bus)
        A value passed in WINS over the same option in case.csv. An option not passed comes from
        case.csv (created from the Excel file first if it is missing). If all 12 options are passed,
        case.csv and Excel are not touched. result is a dict: name, sav_file, p_poi, q_poi,
        ok (True if P and Q at the PoI are within tolerance).

OPTIONS
  file_choice : New_Set -> build the dispatch starting from sav_in
                Pre_Set -> use sav_in as it is, only report
  poi_bus     : the PoI bus. The slack / grid machine may sit here.
  poi_meas_bus: bus at the other end of the measurement line (zero impedance, single circuit, id CKT),
                the bus the plant power comes from. (Old name: grid_bus, still accepted as an alias --
                see convert_case. The old name was backwards: this is the "PoI_Measurement" bus, the
                end of the measurement line nearer the PLANT, not the grid.)
                P and Q are measured ON THE MEASUREMENT LINE only, flowing from poi_meas_bus to poi_bus
                (positive = plant delivers). The dedicated line (single or double circuit) is never used.
                Chain: slack - poi_bus - (measurement line) - poi_meas_bus - (dedicated line) - plant.
  dispatch_pct: any %, P target at PoI = cq_mw * dispatch_pct / 100
  pf, pf_type : 0.95 to 1.0 ; lag (plant exports Q) or lead (plant absorbs Q)
  q_mode      : svg_first    -> SVGs loaded first, inverters share the balance
                proportional -> all machines share Q in proportion to their Q capability
  svg_pct     : SVG loading as % of its capability (svg_first only)
  tolerance   : % of cq_mw, applied to both P and Q at the PoI

OVERALL PROGRAM FLOW
  1. main() calls set_dispatch() with nothing passed, so every option comes from the csv.
     (Another file can call set_dispatch() with its own values instead.) set_dispatch() takes the
     options passed in; for the ones not passed, load_options() reads case.csv: if it exists it is
     used and Excel is ignored, if not, excel_to_csv() creates it from case_options.xlsx first.
     convert_case() turns the values into numbers and set_dispatch() starts PSS/E.
  2. run_case() loads the .sav and stores every machine's ORIGINAL ratings (read_machines).
     It works out the P target  = cq_mw x dispatch_pct / 100  and the tolerance in MW
     = tolerance % x cq_mw.
  3. Pre_Set : the file is solved as it is (solve_and_measure), nothing is changed.
     New_Set : REAL POWER first (set_p)
                 - P of each inverter = total x Pmax / sum of all Pmax (bigger machine, bigger share)
                 - first guess of total = target + 4 % losses
                 - solve, measure P at PoI, add the error to the total, repeat until within tolerance
               then REACTIVE POWER (set_q)
                 - Q wanted at PoI follows from the power factor (q_for_pf)
                 - machines must produce that Q plus the network Q losses
                 - distribute_q splits it: SVG first (svg_first) or all machines by capability
                 - each machine is frozen at its Q (Qmax = Qmin = Q), solve, measure Q at PoI,
                   add the error to the total, repeat until within tolerance
               Q changes the losses slightly, so P is checked again after Q. If P has drifted,
               the P step and the Q step are repeated (3 rounds at most). Then the .sav is saved.
  4. report() prints the per-machine table and writes the report csv.
  Any problem (no convergence, target above machine capability) stops the case with a clear message.

WHO CALLS WHOM
  main
   `-- set_dispatch            (your own code in another file can call this directly)
        |-- load_options       (only if some option was not passed)
        |    |-- excel_to_csv  (only when case.csv is missing; needs openpyxl)
        |    `-- read_case
        |-- convert_case
        `-- run_case
             |-- read_machines
             |-- set_p ------ write_machine, solve_and_measure (which calls read_machines)
             |-- set_q ------ q_for_pf, distribute_q, write_machine, solve_and_measure
             |-- solve_and_measure      (Pre_Set only)
             `-- report ----- q_for_pf

DATA PASSED AROUND
  c         dict of the options above (numbers already converted from text)
  machines  list of dicts, one per in-service machine except slack, read ONCE after loading the file.
            Keys: bus, id, p (MW), q (MVAr), pmax, qmax, qmin. These are the ORIGINAL ratings.
            distribute_q adds two more keys to these dicts: 'cap' and 'q_set'.
  now       same layout as machines, but read after a solve, so p and q are the SOLVED values.
  Conventions: P and Q at the PoI = flow on the measurement line from poi_meas_bus to poi_bus. Q positive = plant exports (lag),
            Q negative = plant absorbs (lead). SVG = machine with Pmax = 0, inverter = Pmax > 0.
"""
import csv
import math
import os
import sys
from datetime import datetime   # CTUIL MODIFICATION 2026-10-01: timestamp for diagnostic .sav names

# Where PSS/E is installed. Edit these only if "import psspy" fails on your machine.
PSSE_FOLDER = r"C:\Program Files\PTI\PSSE36\36.5"   # PSS/E install folder
PSSPY_NAME  = "PSSPY314"                             # sub-folder that holds psspy.py (314 = needs Python 3.14)
PSSE_MODULE = "psse36"                               # PSS/E setup module, used only if it is found

try:
    import psspy                                     # works as is when run from PSS/E's own Python
except ImportError:                                  # plain Python (IDLE, VS Code ...): point it to PSS/E
    psspy_dir = os.path.join(PSSE_FOLDER, PSSPY_NAME)
    if not os.path.isdir(psspy_dir):
        raise SystemExit(f"PSS/E folder not found: {psspy_dir}\nEdit PSSE_FOLDER and PSSPY_NAME at the top of this file.")
    for folder in (psspy_dir, os.path.join(PSSE_FOLDER, "PSSBIN"), PSSE_FOLDER):
        if os.path.isdir(folder):
            sys.path.append(folder)
            os.environ["PATH"] += os.pathsep + folder
            if hasattr(os, "add_dll_directory"):     # Python 3.8+ on Windows does not use PATH for DLLs
                os.add_dll_directory(folder)
    try:
        __import__(PSSE_MODULE)                      # PSS/E's own setup module, if this version has one
    except ImportError:
        pass
    import psspy

_i, _f = psspy._i, psspy._f     # "leave unchanged" markers used by psspy.machine_chng_2

CASE_CSV   = "case.csv"                 # options used by the program (one header row, one data row)
CASE_XLSX  = "case_options.xlsx"        # Excel with drop-downs, only used to create CASE_CSV when it is missing
PSSE_BUSES = 50000                      # bus count given to psspy.psseinit
CKT        = "1"                        # circuit id of the measurement line (poi_meas_bus to poi_bus, single circuit)
# --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: A2, remove the built-in loss guess; the set_p
# iteration already finds the real total (target + losses) from the measured PoI error each pass,
# so a nonzero first guess only changed the iteration count, never the converged answer.
LOSS_GUESS = 0.0                        # first guess of P losses (was 0.04 = 4 %)
# OLD: LOSS_GUESS = 0.04
# --- END CTUIL MODIFICATION 2026-09-24 ---
MAX_ITER   = 20                         # max correction passes in each of set_p and set_q
SOLVE_OPTS = [0, 0, 0, 1, 1, 0, 0, 0]   # psspy.fnsl options, edit to your study convention
# --- CTUIL MODIFICATION 2026-10-14 (S0b, NEW) --- PURPOSE: capacity-limited mode of set_p.
# True : when the target needs slightly more than the installed Pmax (e.g. 300.3 MW at the machines for
#        300 MW installed), set_p pins every inverter at Pmax, sets Q for the PF asked at THAT P (set_q)
#        and accepts the case if P at the PoI is still within the P tolerance -- P, Q and V are then judged
#        together by the caller. Beyond the tolerance it reports the REAL maximum (inverters at Pmax with
#        the PF-required Q) before the old extreme-limit check (Q at Qmax/Qmin).
# False: exactly the behaviour before this change.
CAPACITY_LIMITED_MODE = True
# --- CTUIL MODIFICATION 2026-10-14 (S0c, NEW) --- PURPOSE: use the inverter headroom to get P closer to the target.
# After Q is set, P at the PoI usually drifts a little (network losses change with Q) and is accepted as soon as it is
# inside the tolerance. If |P error| is still more than P_TIGHTEN_FRACTION x tolerance and the inverters can move
# (below Pmax when P is short), their total is corrected by the error and Q is set again, up to P_TIGHTEN_MAX times;
# a correction that does not bring P closer is undone. 0 = off (exactly the behaviour before this change).
P_TIGHTEN_FRACTION = 0.1
P_TIGHTEN_MAX = 3
# Preferred side (CTUIL 2026-10-14, from the user): slightly ABOVE the target rather than below it, still inside the
# tolerance. P_TIGHTEN_AIM x tolerance is the aim point above the target; P is left alone while it is inside the band
# [target, target + 2 x aim], otherwise it is moved to the aim point (capped by the inverter Pmax). 0 = aim at the target.
P_TIGHTEN_AIM = 0.2
# --- END CTUIL MODIFICATION 2026-10-14 ---
# --- CTUIL MODIFICATION 2026-10-14 (S12, NEW) --- PURPOSE: last option of the P loop, a bounded max-P / bracket search.
# True : when the normal P iteration of set_p has used all MAX_ITER passes without landing inside the tolerance,
#        set_p searches on the inverter total using only SOLVED load flows (bisection between the highest total that
#        is too low and the lowest total that is too high or does not solve). If the target is not reachable it
#        reports the REAL maximum P that solved (inverters at Pmax) as an InfeasibleTargetError, so the case is saved
#        as the best state instead of failing. Passes before this one are untouched.
# False: exactly the behaviour before this change (ValueError "did not converge").
P_MAX_SEARCH = True
P_MAX_SEARCH_EVALS = 14
# --- END CTUIL MODIFICATION 2026-10-14 (S12) ---
# --- END CTUIL MODIFICATION 2026-10-14 ---
# CTUIL MODIFICATION 2026-10-03: build stamp, printed once at the start of a run so anyone can see which
# version of this file is actually running (compare it with the stamp in the file you were sent).
BUILD_STAMP = "set_dispatch.py build 2026-10-03 20:30 IST (rev 7: extreme-limit rescue, Q fixed at limits, debug .sav cases)"
_BUILD_PRINTED = False
# --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: when a load flow fails to converge with
# SOLVE_OPTS, solve_and_measure() retries with these alternate option sets before giving up,
# ALWAYS using the full Newton-Raphson solver (psspy.fnsl) -- never switching to a different
# method (e.g. psspy.fdns), per instruction.
# PRECAUTION (self-diagnosing, not verified against a live PSS/E session): per the PSS/E API
# manual, options(7) is the VAR LIMITS flag (0 = apply/enforce immediately every iteration --
# today's setting; 1 = ignore var limits) and options(8) is the non-divergent-solution flag
# (0 = disabled -- today's setting; 1 = enabled, which limits how far bus voltages/angles can
# move in a single iteration, specifically to avoid the kind of blow-up seen when a machine's
# commanded Q swings a long way in one step). Confirm these two flags behave this way on your
# PSS/E version and adjust the values below if not -- the retry MECHANISM is independent of
# exactly which flags are tried.
FNSL_RETRY_OPTIONS = [
    SOLVE_OPTS,                               # 1) today's settings, unchanged
    SOLVE_OPTS[:6] + [1, SOLVE_OPTS[7]],       # 2) ignore VAR limits
    SOLVE_OPTS[:7] + [1],                      # 3) enable non-divergent solution
    SOLVE_OPTS[:6] + [1, 1],                   # 4) both together
]
# --- END CTUIL MODIFICATION 2026-10-01 ---
# --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: D12, "grid_bus" renamed "poi_meas_bus" (see the
# note at the top of this file). "grid_bus" is still accepted as an input alias, see convert_case.
OPTION_NAMES = ("case_name", "file_choice", "sav_in", "poi_bus", "poi_meas_bus", "cq_mw",
                "dispatch_pct", "pf", "pf_type", "q_mode", "svg_pct", "tolerance")   # the 12 options
# OLD: OPTION_NAMES = ("case_name", "file_choice", "sav_in", "poi_bus", "grid_bus", "cq_mw",
#                       "dispatch_pct", "pf", "pf_type", "q_mode", "svg_pct", "tolerance")
# --- END CTUIL MODIFICATION 2026-09-24 ---


# ------------------------------------------------------------------ read inputs
def excel_to_csv(xlsx_path, csv_path):
    """Create the options csv from the Excel file.

    Takes    : xlsx_path - text, the Excel file (CASE_XLSX). Option names in column A,
                           values in column B of the first sheet, starting from row 2.
               csv_path  - text, the csv file to create (CASE_CSV).
    Gives    : nothing. It writes csv_path with a header row (the option names) and one
               data row (their values), which is the layout read_case expects.
    Calls    : none of our functions (openpyxl and csv).
    Called by: load_options, only when the csv is not in the folder.

    Rows with no value in column B (notes and legend lines) are skipped. openpyxl is
    imported inside this function on purpose: when the csv already exists this function is
    never called, so the csv route needs no extra library and starts faster.
    """
    from openpyxl import load_workbook
    sheet = load_workbook(xlsx_path).worksheets[0]
    pairs = [(a.value, b.value) for a, b in sheet.iter_rows(min_row=2, max_col=2)
             if a.value and b.value is not None]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([name for name, _ in pairs])
        writer.writerow([value for _, value in pairs])


def read_case(path):
    """Read the options from the csv, as text.

    Takes    : path - text, name of the csv file (CASE_CSV).
    Gives    : dict, option name -> value as text, e.g. {"cq_mw": "300", "pf_type": "lag", ...}.
    Calls    : none of our functions (only csv from the standard library).
    Called by: load_options.

    Only the first data row is read. Spaces around names and values are removed.
    The conversion to numbers is done later, by convert_case.
    """
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {k.strip(): v.strip() for k, v in next(csv.DictReader(f)).items()}


def load_options():
    """Get the options from case.csv, creating it from the Excel file first if it is missing.

    Takes    : nothing (the file names are CASE_CSV and CASE_XLSX at the top).
    Gives    : dict, option name -> value as text (from read_case).
    Calls    : excel_to_csv (only if the csv is missing), read_case.
    Called by: set_dispatch, only when at least one option was not passed in.
    """
    if os.path.exists(CASE_CSV):
        print(f"Using {CASE_CSV}, Excel is ignored")
    else:
        excel_to_csv(CASE_XLSX, CASE_CSV)
        print(f"{CASE_CSV} not found, created from {CASE_XLSX}")
    return read_case(CASE_CSV)


def convert_case(c):
    """Check that all options are there and convert them to the types the program uses.

    Takes    : c - dict of options; values are text (from the csv) or whatever the caller passed.
    Gives    : new dict c: poi_bus and poi_meas_bus as integers; cq_mw, dispatch_pct, pf, svg_pct
               and tolerance as floats; text options without spaces around them.
               Raises ValueError if any of the 12 OPTION_NAMES is missing.
    Calls    : nothing.
    Called by: set_dispatch.

    # --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: D12, grid_bus -> poi_meas_bus back-compat.
    # If the incoming dict has the old name "grid_bus" but not the new "poi_meas_bus", the value is
    # copied across before anything else runs, so existing case.csv / case_options.xlsx sheets and
    # existing callers keep working unchanged. If both are given, poi_meas_bus (the new name) wins.
    """
    if "poi_meas_bus" not in c and "grid_bus" in c:
        c = dict(c)
        c["poi_meas_bus"] = c["grid_bus"]
    # --- END CTUIL MODIFICATION 2026-09-24 ---

    missing = [k for k in OPTION_NAMES if k not in c]
    if missing:
        raise ValueError(f"missing options: {', '.join(missing)} (not passed in and not in {CASE_CSV})")
    c = {k: v.strip() if isinstance(v, str) else v for k, v in c.items()}
    c["poi_bus"], c["poi_meas_bus"] = int(float(c["poi_bus"])), int(float(c["poi_meas_bus"]))
    # OLD: c["poi_bus"], c["grid_bus"] = int(float(c["poi_bus"])), int(float(c["grid_bus"]))
    for key in ("cq_mw", "dispatch_pct", "pf", "svg_pct", "tolerance"):
        c[key] = float(c[key])
    return c


# ------------------------------------------------------------ PSS/E read / write
def read_machines():
    """Read all in-service machines of the case currently loaded in PSS/E.

    Takes    : nothing. It reads whatever case PSS/E has in memory right now.
    Gives    : list of dicts, one per in-service machine, slack machine left out:
               bus, id, p (Pgen MW), q (Qgen MVAr), pmax, qmax, qmin.
               The order is always the same for the same case.
    Calls    : only PSS/E functions (psspy.abusint, amachint, amachchar, amachreal).
    Called by: run_case      (once after loading the file: the ORIGINAL ratings),
               solve_and_measure (after every solve: the SOLVED p and q).

    Slack machine is dropped because it represents the grid and must not be dispatched
    (it may sit at the PoI bus itself).
    """
    _, [nums, types] = psspy.abusint(-1, 1, ["NUMBER", "TYPE"])
    slack = {n for n, t in zip(nums, types) if t == 3}    # bus type 3 = slack
    _, [bus] = psspy.amachint(-1, 4, ["NUMBER"])          # flag 4 = in-service machines
    _, [mid] = psspy.amachchar(-1, 4, ["ID"])
    _, vals = psspy.amachreal(-1, 4, ["PGEN", "QGEN", "PMAX", "QMAX", "QMIN"])
    return [dict(bus=b, id=i.strip(), p=p, q=q, pmax=pm, qmax=qx, qmin=qn)
            for b, i, p, q, pm, qx, qn in zip(bus, mid, *vals) if b not in slack]


def write_machine(m, pg=_f, q=_f, qmax=_f, qmin=_f):
    """Change P and/or Q data of one machine in PSS/E.

    Takes    : m    - machine dict (only m["bus"] and m["id"] are used to find the machine).
               pg, q, qmax, qmin - new Pgen, Qgen, Qmax, Qmin. Any value not given is
               left unchanged in PSS/E (that is what _f means).
    Gives    : nothing. The machine is changed inside PSS/E, the dict m is not touched.
    Calls    : psspy.machine_chng_2.
    Called by: set_p (sets pg only), set_q (sets q, qmax and qmin to the same value = frozen Q).
    """
    psspy.machine_chng_2(m["bus"], m["id"], [_i] * 6, [pg, q, qmax, qmin] + [_f] * 13)


# =====================================================================================
# NEW FUNCTION  _save_nonconvergence_diagnostic  -- CTUIL MODIFICATION 2026-10-01 (NEW)
#   INTENTION  : save the CURRENT (unconverged) case to a distinctly-named .sav file next to the
#                case's own .sav, so a load flow that failed to converge can be opened and
#                inspected offline in PSS/E afterwards, instead of the state being lost when the
#                run moves on (or aborts).
#   CALLS      : psspy.save only.
#   GIVES      : the path saved to (string), used in the warning/error message so the user knows
#                where to look.
#   PRECAUTION : this saves whatever present (unsolved) state PSS/E is holding -- that is the
#                point, to see exactly where the iteration got stuck -- it is NOT a converged case
#                and should not be used as a starting point for anything other than diagnosis.
# =====================================================================================
def _save_nonconvergence_diagnostic(c, attempt):
    folder = os.path.dirname(c["sav_in"]) or "."
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(folder, f"{c['case_name']}_nonconverged_attempt{attempt}_{stamp}.sav")
    psspy.save(path)
    return path


def solve_and_measure(c):
    """Run the load flow, then measure the PoI and read back all machines.

    Takes    : c - options dict (uses poi_bus and poi_meas_bus).
    Gives    : (p_poi, q_poi, now)
                 p_poi - MW on the measurement line, flowing from poi_meas_bus to poi_bus (= what the plant delivers)
                 q_poi - MVAr at the PoI, same direction (+ = exporting)
                 now   - list of machine dicts with the SOLVED p and q (from read_machines)
               Raises RuntimeError if the load flow does not converge or the
               the branch between poi_bus and poi_meas_bus is not found.
    Calls    : psspy.fnsl, psspy.solved, psspy.brnflo, read_machines.
    Called by: set_p, set_q (after every change of dispatch), run_case (Pre_Set only).
    """
    # --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: retry with alternate FNSL options on
    # non-convergence (see FNSL_RETRY_OPTIONS above -- always full Newton-Raphson, psspy.fnsl,
    # never a different method), saving a diagnostic .sav after EACH failed attempt so every
    # non-converged state is available for offline inspection, not only the final failure.
    for attempt, opts in enumerate(FNSL_RETRY_OPTIONS, start=1):
        psspy.fnsl(opts)
        if psspy.solved() == 0:
            if attempt > 1:
                print(f"[INFO] -- solve_and_measure: converged on retry {attempt}/{len(FNSL_RETRY_OPTIONS)} "
                      f"using FNSL options {opts}")
            break
        diag_path = _save_nonconvergence_diagnostic(c, attempt)
        print(f"[WARNING] -- solve_and_measure: FNSL options {opts} did not converge "
              f"(attempt {attempt}/{len(FNSL_RETRY_OPTIONS)}); diagnostic case saved: {diag_path}")
    else:
        raise RuntimeError(
            f"load flow did not converge after trying {len(FNSL_RETRY_OPTIONS)} FNSL option sets "
            f"(always full Newton-Raphson / psspy.fnsl, never a different method). See the "
            f"diagnostic .sav file(s) saved alongside this case for offline analysis."
        )
    # --- END CTUIL MODIFICATION 2026-10-01 ---
    # --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: D12, grid_bus -> poi_meas_bus rename only.
    # The direction/sign here was already checked against the confirmed convention (+100 MW = plant
    # exporting from PoI_Measurement, through the PoI, to Grid Bus) and needs no change.
    ierr, s = psspy.brnflo(c["poi_meas_bus"], c["poi_bus"], CKT)    # measurement line, flow poi_meas_bus -> poi_bus
    if ierr:
        raise RuntimeError("no measurement line between poi_bus and poi_meas_bus with circuit CKT, they must be directly connected")
    # OLD:
    # ierr, s = psspy.brnflo(c["grid_bus"], c["poi_bus"], CKT)    # measurement line, flow grid_bus -> poi_bus
    # if ierr:
    #     raise RuntimeError("no measurement line between poi_bus and grid_bus with circuit CKT, they must be directly connected")
    # --- END CTUIL MODIFICATION 2026-09-24 ---
    return s.real, s.imag, read_machines()


# --- CTUIL MODIFICATION 2026-10-03 (NEW) --- PURPOSE: "results are always based on a SOLVED load flow".
# Raised (instead of a plain ValueError) when the target cannot be met even with every machine at its
# extreme limit. It carries the SOLVED extreme-limit state (p_poi, q_poi, now) so run_case can print
# the full per-machine report and PoI summary from that solved state before stopping. It subclasses
# ValueError, so every existing `except ValueError` keeps working exactly as before.
def _poi_voltage(c):
    """Solved PoI bus voltage in pu (nan if it cannot be read)."""
    try:
        ierr, v = psspy.busdat(c["poi_bus"], "PU")
        return v if not ierr else float("nan")
    except Exception:
        return float("nan")


def _capability_text(c, p_max, q_max, installed, q_cap):
    """One sentence of NUMBERS describing a solved extreme state: installed Pmax sum, Qmax sum (lag)
    or Qmin sum (lead) as applicable, required PF and the PF actually obtained at the PoI.
    CTUIL MODIFICATION 2026-10-03."""
    pf_ach = p_max / (math.hypot(p_max, q_max) or 1)
    lag = "lag" if q_max >= 0 else "lead"
    qname = "Qmax" if c["pf_type"].lower().startswith("lag") else "Qmin"
    qtxt = ""
    if q_cap is not None:
        qtxt = (f"Installed Q capability ({qname}, {c['pf_type']}): inverters {q_cap[0]:.2f} MVAr, "
                f"inverters + SVGs {q_cap[1]:.2f} MVAr. ")
    return (f"Installed Pmax (sum of inverters) = {installed:.2f} MW. {qtxt}"
            f"PF required at PoI = {c['pf']:.3f} {c['pf_type']}; PF obtained at PoI in this solved state = "
            f"{pf_ach:.3f} {lag} (P = {p_max:.2f} MW, Q = {q_max:.2f} MVAr).")


def _print_max_capability(c, p_max, q_max, p_target, installed, qlabel, q_cap=None):
    """Print the maximum real power realizable at the PoI, from a SOLVED load flow, so the user can
    see the shortfall. qlabel says how Q was set in that solve. CTUIL MODIFICATION 2026-10-03."""
    v = _poi_voltage(c)
    print(f"[RESULT] -- Maximum real power that can be realized at the PoI is {p_max:.2f} MW "
          f"({p_max / c['cq_mw'] * 100:.1f}% of cq_mw) with the installed inverter capacity of "
          f"{installed:.2f} MW, at a solved PoI voltage of {v:.4f} pu ({qlabel}). "
          f"Target was {p_target:.2f} MW -> shortfall {max(0.0, p_target - p_max):.2f} MW. "
          f"{_capability_text(c, p_max, q_max, installed, q_cap)}")
    print(f"[INFO] -- (this is an extreme-limit probe at PoI voltage {v:.4f} pu, not a final dispatch; "
          f"it is only final if that voltage equals the required V_POI)")


def _debug_case_path(c, kind):
    # saved in the case's OWN folder (the folder of sav_in, e.g. PSSE_cases\case_9), like the
    # non-convergence diagnostics, not in whatever folder the program happens to run from
    folder = os.path.dirname(c["sav_in"]) or "."
    return os.path.join(folder, f"{c.get('_case_name', 'case')}_INFEASIBLE_{kind}.sav")


def _save_debug_case(c, kind, what):
    """Save the CURRENT (just-solved) PSS/E state as a debugging case. kind is 'maxP' or 'extreme'.
    CTUIL MODIFICATION 2026-10-03. Best effort: a failed save never changes the run."""
    path = _debug_case_path(c, kind)
    try:
        # Only a CONVERGED load flow may be saved: psspy.solved() == 0 means the last fnsl converged.
        # (Every state saved here comes straight from solve_and_measure, which already raises on
        # non-convergence; this check just guarantees the file is never an unsolved case.)
        if psspy.solved() != 0:
            print(f"[WARNING] -- debug case {path} NOT saved: the load flow in memory is not a converged solution.")
            return
        psspy.save(path)
        print(f"[INFO] -- debug case saved ({what}; converged load flow, mismatch within tolerance): {path}")
    except Exception as exc:
        print(f"[WARNING] -- could not save debug case {path}: {exc}")


def _remove_debug_cases(c):
    for kind in ("maxP", "extreme"):
        try:
            p = _debug_case_path(c, kind)
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


class InfeasibleTargetError(ValueError):
    def __init__(self, message, p_poi, q_poi, now):
        super().__init__(message)
        self.p_poi, self.q_poi, self.now = p_poi, q_poi, now
# --- END CTUIL MODIFICATION 2026-10-03 ---


def q_for_pf(c, p):
    """Q that must be seen at the PoI for a given P and the power factor asked.

    Takes    : c - options dict (uses pf and pf_type).
               p - MW at the PoI.
    Gives    : Q in MVAr = p x tan(acos(pf)); positive for lag, negative for lead, 0 for unity.
    Calls    : nothing.
    Called by: set_q (target while iterating), report (target shown in the summary).
    """
    sign = 1 if c["pf_type"].lower().startswith("lag") else -1
    return sign * p * math.tan(math.acos(c["pf"]))


# ---------------------------------------------------------------- real power
def set_p(machines, c, p_target, tol, total):
    """Set the P of every inverter so that the PoI sees the P target.

    Takes    : machines - ORIGINAL machine list (only the Pmax values are used).
               c        - options dict.
               p_target - MW wanted at the PoI.
               tol      - allowed error in MW.
               total    - starting guess of the TOTAL MW from all inverters together
                          (first round: target + losses guess; later rounds: the value
                          returned by the previous set_p call).
    Gives    : (total, p_poi, q_poi, now)
                 total - final total MW of all inverters (= pmax_sum when the CTUIL MODIFICATION
                          2026-10-03 extreme-limit rescue below is what reached the target)
                 p_poi, q_poi - measured at the PoI after the last solve
                 now   - machines with the solved p and q
               Raises ValueError only if, once the iteration has accurately converged, total exceeds
               the combined Pmax of the inverters AND pinning every machine's Q to its own extreme
               limit (Qmax/Qmin, whichever the case's requested PF direction calls for) on top of
               that still cannot reach the target (see CTUIL MODIFICATION 2026-10-03 below -- this
               extreme-limit attempt is tried first and, if it reaches the target, its result is
               returned normally instead of raising); also raises if P at the PoI comes out negative
               (buses entered the wrong way) or if P does not converge in MAX_ITER passes (the same
               extreme-limit rescue is tried before that is reported too).
    Calls    : write_machine, solve_and_measure.
    Called by: run_case.

    How: each inverter gets total x Pmax / sum(Pmax), so a bigger machine takes a bigger
    share. After each solve the error at the PoI is added to total, which also covers the
    losses without knowing them. SVGs (Pmax = 0) are not touched.

    # --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: Group A (A1 + A3).
    #   A3 : the old code raised the instant total > pmax_sum, on the FIRST pass, before the
    #        iteration had a chance to find the actual converged total (the first guess is only
    #        target + a loss guess). Pmax is now relaxed DURING the iteration -- a proportional
    #        share above each inverter's own Pmax is still commanded and solved -- so the loop can
    #        reach its true, network-accurate converged total before any capacity check is made.
    #   A1 : that capacity check now happens only once, after convergence (or after MAX_ITER, as a
    #        fallback), using the ACCURATE converged total rather than a first guess. If the target
    #        does need more than the installed inverter capacity, an additional accurate re-solve
    #        pins every inverter at its own real Pmax (not proportionally scaled) and measures what
    #        the PoI actually achieves, so the error message reports both (a) the minimum installed
    #        capacity the target would actually require, and (b) the maximum dispatch % achievable
    #        with the capacity that is actually installed today -- not an estimate either way.
    #   Only the final enforcement point moved and the message improved; the proportional-by-Pmax
    #   sharing itself (and SVGs being left untouched) is unchanged.
    # ------------------------------------------------------------------------------------------
    """
    def _capacity_shortfall(total_needed):
        # --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: reset EVERY machine's Q/Qmax/Qmin to
        # its TRUE original rating before measuring the plant's maximum achievable P. Without this,
        # a machine can still be Q-frozen (Qmax = Qmin = Q) from an earlier, unrelated set_q() pass
        # at a different total (e.g. round 2/3 of run_case's P/Q repeat) -- that stale reactive
        # constraint then distorts this capability check, so the "maximum achievable %" reported
        # below would not reflect the plant's real capability. Resetting ALL machines (not only the
        # inverters -- an SVG's frozen Q also changes network voltage/losses and so the measured P
        # at the PoI) to their original ratings gives an accurate, clean measurement.
        for m in machines:
            write_machine(m, q=m["q"], qmax=m["qmax"], qmin=m["qmin"])
        # --- END CTUIL MODIFICATION 2026-10-01 ---
        for m in inverters:
            write_machine(m, pg=m["pmax"])                  # pin every inverter at its OWN real Pmax
        p_poi_max, q_poi_max, now_max = solve_and_measure(c)
        max_pct = p_poi_max / c["cq_mw"] * 100
        # CTUIL MODIFICATION 2026-10-03: keep this solved state (every inverter at Pmax, Q free within its
        # true ratings) as <case>_INFEASIBLE_maxP.sav; run_case deletes it again if the case turns out feasible.
        _save_debug_case(c, "maxP", "every inverter at Pmax, Q at true ratings, solved")
        _s0 = 1 if c["pf_type"].lower().startswith("lag") else -1
        q_cap = (sum((m["qmax"] if _s0 > 0 else -m["qmin"]) for m in inverters),
                 sum((m["qmax"] if _s0 > 0 else -m["qmin"]) for m in machines))

        # --- CTUIL MODIFICATION 2026-10-03 (NEW) --- PURPOSE: before concluding the target cannot
        # be reached, try the plant's EXTREME reactive capability too -- every machine's Q pinned to
        # its own Qmax (lag) or Qmin (lead), on top of every inverter already pinned at Pmax -- not
        # just extreme P with Q left wherever a previous round happened to leave it. The proportional
        # iterative search above can report a shortfall purely because of the extra losses/voltage
        # effect of a high-Q operating point; the plant may still reach p_target at full capacity
        # once Q is actually pushed to its true physical limit. This mirrors how a plant operator
        # would check it by hand: pin P at Pmax and Q at its hard limit, then see what the PoI shows,
        # instead of ruling the case infeasible from the proportional search alone.
        if abs(q_for_pf(c, p_target)) < 1e-6:
            # Unity-PF case: no reactive extreme applies (pinning Qmax/Qmin would distort P and is not
            # what a unity-PF target asks for). The extreme of interest is simply every inverter at
            # its real Pmax with Q at its true ratings -- the solved state measured just above.
            print(f"[INFO] -- set_p capacity check (unity PF): every inverter at Pmax -> "
                  f"p_poi={p_poi_max:.2f} MW (target {p_target:.2f} MW, tol {tol:.2f} MW)")
            _print_max_capability(c, p_poi_max, q_poi_max, p_target, pmax_sum, "every inverter at Pmax, Q at true ratings", q_cap)
            if p_poi_max >= p_target - tol:
                print(f"[INFO] -- set_p: proportional search would have reported infeasible (needs "
                      f"{total_needed:.2f} MW vs {pmax_sum:.2f} MW installed), but the solved load flow "
                      f"with inverters at Pmax reaches the target -- proceeding instead of stopping.")
                return pmax_sum, p_poi_max, q_poi_max, now_max
            _save_debug_case(c, "extreme", "unity PF: same solved state as the maxP case")
            raise InfeasibleTargetError(
                f"target {p_target:.2f} MW at PoI: the last SOLVED pass of the proportional search commanded "
                f"{total_needed:.2f} MW of inverter output (only {pmax_sum:.2f} MW is installed); the solved load flow with "
                f"every inverter at its Pmax gives {p_poi_max:.2f} MW at the PoI "
                f"({max_pct:.1f}% of cq_mw) at PoI voltage {_poi_voltage(c):.4f} pu -- that is the maximum "
                f"connectivity quantum achievable. {_capability_text(c, p_poi_max, q_poi_max, pmax_sum, q_cap)}",
                p_poi_max, q_poi_max, now_max)
        # --- CTUIL MODIFICATION 2026-10-14 (S0b, NEW) --- PURPOSE: capacity-limited mode. Every inverter
        # stays at its own Pmax and Q is set for the PF asked at the P that is then delivered (set_q follows
        # P), so what is judged is the REAL plant at full output -- not Q pinned at Qmax/Qmin, which adds
        # losses and understates the P the plant can deliver. P within tolerance -> accept (P, Q, V are
        # judged together by the caller afterwards); otherwise this is the real maximum, reported below.
        real_max = None
        if CAPACITY_LIMITED_MODE:
            for m in machines:                               # true ratings again, Q free, inverters at Pmax
                write_machine(m, q=m["q"], qmax=m["qmax"], qmin=m["qmin"])
            for m in inverters:
                write_machine(m, pg=m["pmax"])
            try:
                p_r, q_r, now_r = solve_and_measure(c)
                q_tol_mw = c.get("q_tolerance", c.get("p_tolerance", c["tolerance"])) / 100 * c["cq_mw"]
                p_r, q_r, now_r = set_q(machines, c, q_tol_mw, p_r, q_r, now_r)
                real_max = (p_r, q_r, now_r)
                print(f"[INFO] -- set_p capacity-limited check: inverters at Pmax, Q set for PF {c['pf']:.3f} "
                      f"{c['pf_type']} -> p_poi={p_r:.2f} MW, q_poi={q_r:.2f} MVAr "
                      f"(target {p_target:.2f} MW, tol {tol:.2f} MW)")
                if p_r >= p_target - tol:
                    print(f"[INFO] -- set_p: target needs {total_needed:.2f} MW vs {pmax_sum:.2f} MW installed, "
                          f"but with every inverter at Pmax and the PF-required Q the PoI delivers "
                          f"{p_r:.2f} MW, within the P tolerance -- accepted (capacity-limited).")
                    return pmax_sum, p_r, q_r, now_r
                _print_max_capability(c, p_r, q_r, p_target, pmax_sum,
                                      "every inverter at Pmax, Q set for the required PF", q_cap)
            except InfeasibleTargetError as exc:
                real_max = (exc.p_poi, exc.q_poi, exc.now)
                print(f"[INFO] -- set_p capacity-limited check: PF-required Q not reachable at Pmax "
                      f"(P {exc.p_poi:.2f} MW, Q {exc.q_poi:.2f} MVAr); trying the extreme-limit check.")
            except (RuntimeError, ValueError) as exc:
                print(f"[INFO] -- set_p capacity-limited check did not complete ({exc}); "
                      f"trying the extreme-limit check.")
        # --- END CTUIL MODIFICATION 2026-10-14 ---
        # --- CTUIL MODIFICATION 2026-10-14 (S0b, from the first real log) --- PURPOSE: when the real-maximum state
        # (inverters at Pmax, PF-required Q) has been SOLVED and is beyond the P tolerance, report it as the answer.
        # The old Q-at-Qmax/Qmin check below is skipped in this mode: it pins every machine at an extreme Q the
        # plant never runs at, the PoI voltage then runs away (source E driven to its 1.20 pu limit in the C7 log)
        # and the load flow fails to converge, which hid the real result. Raising here lets the caller correct the
        # source voltage and judge the shortfall at the REQUIRED PoI voltage.
        if CAPACITY_LIMITED_MODE and real_max is not None:
            _save_debug_case(c, "extreme", "every inverter at Pmax, Q set for the required PF, solved (real maximum)")
            raise InfeasibleTargetError(
                f"target {p_target:.2f} MW at PoI: REAL maximum (every inverter at Pmax = {pmax_sum:.2f} MW, Q set for "
                f"PF {c['pf']:.3f} {c['pf_type']}): P at PoI = {real_max[0]:.2f} MW "
                f"({real_max[0] / c['cq_mw'] * 100:.1f}% of cq_mw), Q = {real_max[1]:.2f} MVAr, PoI voltage "
                f"{_poi_voltage(c):.4f} pu; shortfall {p_target - real_max[0]:.2f} MW against a tolerance of {tol:.2f} MW. "
                f"{_capability_text(c, real_max[0], real_max[1], pmax_sum, q_cap)}",
                real_max[0], real_max[1], real_max[2])
        # --- END CTUIL MODIFICATION 2026-10-14 ---
        sign = 1 if c["pf_type"].lower().startswith("lag") else -1
        for m in machines:
            q_extreme = m["qmax"] if sign > 0 else m["qmin"]
            # CTUIL MODIFICATION 2026-10-03 (FIX): Qmax = Qmin = Q, i.e. truly FIXED at the extreme limit
            # (exactly what a manual test does and what set_q does). Before this fix only Q was set
            # and the machine limits were left open, so PSS/E's own voltage regulation moved Q away
            # from the limit (in the case 9 log the inverters sat at -6.49/5.92/7.23 MVAr and two SVGs
            # at 93% instead of at Qmax), which understated the P/Q the plant can really deliver.
            write_machine(m, q=q_extreme, qmax=q_extreme, qmin=q_extreme)
        p_poi_ext, q_poi_ext, now_ext = solve_and_measure(c)
        print(f"[INFO] -- set_p capacity check: extreme-limit attempt (every inverter at Pmax, every "
              f"machine's Q at {'Qmax' if sign > 0 else 'Qmin'}) -> p_poi={p_poi_ext:.2f} MW "
              f"(target {p_target:.2f} MW, tol {tol:.2f} MW)")
        _print_max_capability(c, p_poi_ext, q_poi_ext, p_target, pmax_sum,
                              f"every inverter at Pmax, every machine's Q at {'Qmax' if sign > 0 else 'Qmin'}", q_cap)
        if p_poi_ext >= p_target - tol:
            # The extreme-limit attempt reaches (or exceeds) the target -- the plant IS capable, the
            # proportional search's own shortfall conclusion was a false negative. Accept this as
            # set_p's converged result (every inverter at Pmax, every machine's Q at its physical
            # limit) instead of raising; the normal set_q correction that runs next will pull Q back
            # from this extreme toward the case's actual requested PF, exactly as it does after any
            # other converged set_p result -- so the case's exact target PF is still what is reported,
            # this only changes the starting point handed to that correction.
            print(f"[INFO] -- set_p: proportional search would have reported infeasible (needs "
                  f"{total_needed:.2f} MW vs {pmax_sum:.2f} MW installed), but the extreme-limit "
                  f"attempt reached the target -- proceeding from inverters at Pmax instead of "
                  f"stopping the case.")
            return pmax_sum, p_poi_ext, q_poi_ext, now_ext
        # --- END CTUIL MODIFICATION 2026-10-03 ---

        _save_debug_case(c, "extreme", "every inverter at Pmax, every machine's Q fixed at its limit, solved")
        # CTUIL MODIFICATION 2026-10-14 (S0b): the REAL maximum (inverters at Pmax, PF-required Q) leads the message.
        real_txt = (f"REAL maximum (every inverter at Pmax, Q set for PF {c['pf']:.3f} {c['pf_type']}): "
                    f"P at PoI = {real_max[0]:.2f} MW ({real_max[0] / c['cq_mw'] * 100:.1f}% of cq_mw), "
                    f"Q = {real_max[1]:.2f} MVAr. ") if real_max else ""
        raise InfeasibleTargetError(
            real_txt +
            f"target {p_target:.2f} MW at PoI: the last SOLVED pass of the proportional search commanded "
            f"{total_needed:.2f} MW of inverter output (only {pmax_sum:.2f} MW is installed). SOLVED "
            f"load flow with every inverter at Pmax and every machine's Q at "
            f"{'Qmax' if sign > 0 else 'Qmin'}: maximum P at PoI = {p_poi_ext:.2f} MW "
            f"({p_poi_ext / c['cq_mw'] * 100:.1f}% of cq_mw), Q at PoI = {q_poi_ext:.2f} MVAr, PoI "
            f"voltage {_poi_voltage(c):.4f} pu. {_capability_text(c, p_poi_ext, q_poi_ext, pmax_sum, q_cap)} "
            f"(Same Pmax with Q left at its true ratings: P at PoI = {p_poi_max:.2f} MW.)",
            p_poi_ext, q_poi_ext, now_ext)
    # --- END CTUIL MODIFICATION 2026-09-24 (continues below) ---

    inverters = [m for m in machines if m["pmax"] > 0]
    pmax_sum = sum(m["pmax"] for m in inverters)
    # --- CTUIL MODIFICATION 2026-10-01 (diagnostic, NEW) --- PURPOSE: print each pass's commanded
    # total and the resulting PoI error, so the iteration can be watched pass by pass when a case
    # fails to converge. Printed BEFORE solve_and_measure, so the last "commanding" line is visible
    # even if that pass's load flow itself does not converge (RuntimeError raised inside it).
    # No logic is changed; remove these two print() lines to go back to silent operation.
    # CTUIL MODIFICATION 2026-10-01 (diagnostic): added SOLVE_OPTS to this line so the load-flow
    # settings in effect are visible alongside the dispatch target.
    print(f"[INFO] -- set_p: target {p_target:.2f} MW, tolerance {tol:.2f} MW, {len(inverters)} inverter(s), "
          f"Pmax total {pmax_sum:.2f} MW, SOLVE_OPTS={SOLVE_OPTS}")
    # --- END CTUIL MODIFICATION 2026-10-01 (continues below) ---
    solved_total = total        # CTUIL MODIFICATION 2026-10-03: total commanded in the last SOLVED pass
    _s12_pts = []               # CTUIL MODIFICATION 2026-10-14 (S12): (total, p_poi) of every solved pass
    for pass_n in range(1, MAX_ITER + 1):
        # OLD (removed by CTUIL MODIFICATION 2026-09-24, A3 -- see note above):
        # if total > pmax_sum:
        #     raise ValueError(f"needs {total:.1f} MW, inverters total only {pmax_sum:.1f} MW")
        for m in inverters:
            write_machine(m, pg=total * m["pmax"] / pmax_sum)
        # CTUIL MODIFICATION 2026-10-01 (diagnostic): see note above.
        print(f"[INFO] -- set_p pass {pass_n}: commanding total={total:.2f} MW "
              f"(each inverter at {100*total/pmax_sum:.1f}% of its own Pmax)")
        p_poi, q_poi, now = solve_and_measure(c)
        solved_total = total
        _s12_pts.append((total, p_poi))     # CTUIL MODIFICATION 2026-10-14 (S12): history for the last-option search
        # CTUIL MODIFICATION 2026-10-01 (diagnostic): see note above.
        print(f"[INFO] -- set_p pass {pass_n}: solved -> p_poi={p_poi:.2f} MW "
              f"(error {p_target - p_poi:+.2f} MW vs target {p_target:.2f})")
        if p_poi < 0 < p_target:
            raise ValueError("P at PoI is negative, check poi_bus and poi_meas_bus (power should flow from poi_meas_bus into poi_bus)")
        if abs(p_target - p_poi) <= tol:
            # CTUIL MODIFICATION 2026-09-24 (A1): enforce the capacity ceiling here, on the accurate
            # converged total, instead of on the first guess.
            if total > pmax_sum:
                # CTUIL MODIFICATION 2026-10-03: _capacity_shortfall now returns the extreme-limit
                # result instead of raising, when that rescue attempt reaches the target.
                rescue = _capacity_shortfall(total)
                if rescue is not None:
                    return rescue
            return total, p_poi, q_poi, now
        total += p_target - p_poi           # too low at PoI -> raise total, too high -> lower it
        # CTUIL MODIFICATION 2026-10-01 (diagnostic): see note above set_p's first print.
        print(f"[INFO] -- set_p pass {pass_n}: next total will be {total:.2f} MW")
    # CTUIL MODIFICATION 2026-09-24 (A1): if MAX_ITER was exhausted because the target is above the
    # installed capacity, report that clearly instead of a generic non-convergence message.
    # CTUIL MODIFICATION 2026-10-03: decide on the total of the last SOLVED pass, not on the
    # projected "next total" (which has never been solved).
    if solved_total > pmax_sum:
        rescue = _capacity_shortfall(solved_total)
        if rescue is not None:
            return rescue
    # --- CTUIL MODIFICATION 2026-10-14 (S12, NEW): last option of the P loop -- bracket / max-P search. ---
    if P_MAX_SEARCH:
        def _eval(t):
            t = max(0.0, min(t, pmax_sum))
            for m in inverters:
                write_machine(m, pg=t * m["pmax"] / pmax_sum)
            try:
                pp, qq, nn = solve_and_measure(c)
            except RuntimeError as exc:
                print(f"[INFO] -- set_p S12: total {t:.2f} MW did not solve ({str(exc)[:60]})")
                return None
            _s12_pts.append((t, pp))
            print(f"[INFO] -- set_p S12: total {t:.2f} MW -> p_poi={pp:.2f} MW (target {p_target:.2f})")
            return pp, qq, nn
        print(f"[INFO] -- set_p S12: P loop did not converge in {MAX_ITER} passes; starting the bracket / max-P search")
        aim = p_target + min(max(P_TIGHTEN_AIM, 0.0), 0.9) * tol
        for t, pp in _s12_pts:                       # a solved pass may already be inside the tolerance
            if abs(pp - p_target) <= tol and t <= pmax_sum + 1e-9:
                res = _eval(t)
                if res is not None and abs(res[0] - p_target) <= tol:
                    return t, res[0], res[1], res[2]
        lo = max([t for t, pp in _s12_pts if pp < p_target - tol and t <= pmax_sum] or [0.0])
        hi = min([t for t, pp in _s12_pts if pp > p_target + tol] or [None]) if any(
            pp > p_target + tol for t, pp in _s12_pts) else None
        if hi is None:
            res = _eval(pmax_sum)                      # can the plant reach the target at all?
            if res is not None:
                if abs(res[0] - p_target) <= tol:
                    return pmax_sum, res[0], res[1], res[2]
                if res[0] < p_target - tol:
                    raise InfeasibleTargetError(
                        f"REAL maximum P found by the last-option search (every inverter at Pmax {pmax_sum:.2f} MW): "
                        f"P at PoI = {res[0]:.2f} MW ({res[0] / c['cq_mw'] * 100:.1f}% of cq_mw), Q = {res[1]:.2f} MVAr; "
                        f"target {p_target:.2f} MW is not reachable.", res[0], res[1], res[2])
                hi = pmax_sum
            else:
                hi = pmax_sum
        best = None
        for _ in range(P_MAX_SEARCH_EVALS):
            if hi - lo < 0.005:
                break
            mid = 0.5 * (lo + hi)
            res = _eval(mid)
            if res is None:
                hi = mid
                continue
            pp = res[0]
            if abs(pp - p_target) <= tol:
                best = (mid, pp, res[1], res[2])
                if abs(pp - aim) <= 0.25 * tol:
                    break
            if pp < aim:
                lo = mid
            else:
                hi = mid
            if best is not None and abs(pp - p_target) <= tol and (hi - lo) < 0.05:
                break
        if best is not None:
            res = _eval(best[0])                       # leave the case on the accepted state
            if res is not None and abs(res[0] - p_target) <= tol:
                print(f"[INFO] -- set_p S12: accepted total {best[0]:.2f} MW -> p_poi={res[0]:.2f} MW")
                return best[0], res[0], res[1], res[2]
    # --- END CTUIL MODIFICATION 2026-10-14 (S12) ---
    raise ValueError(f"P at PoI did not converge in {MAX_ITER} passes (last solved: p_poi={p_poi:.2f} MW, "
                     f"target {p_target:.2f} MW, last commanded total {solved_total:.2f} MW)")


# ------------------------------------------------------------- reactive power
# --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: J2, optional SVG dispatch priority.
#   svg_priority is a NEW, OPTIONAL parameter: {(bus, id-as-stripped-string): priority_number}, built
#   by dispatch_adapter.case_to_dispatch_options from the Settings sheet Generator table's new K
#   column (case_setup.Generator.svg_priority). None (the default) or an empty dict = exactly today's
#   behaviour (SVGs split svg_q proportionally by capability). PROVISIONAL interpretation, worth
#   confirming: when 2+ SVGs have an explicit priority, they are filled in priority order (lowest
#   number first) up to each one's own capability before the next priority is given anything, instead
#   of a proportional split -- i.e. "priority" means "fill me first", not a fixed percentage share.
#   An SVG with no priority set is treated as lowest priority (filled last, after every SVG that does
#   have one) and any SVGs that tie on priority split their turn proportionally between themselves.
# --- END CTUIL MODIFICATION 2026-09-24 (continues in the function body below) ---
def distribute_q(machines, total, mode, svg_pct, svg_priority=None):
    """Split a total Q among the machines. Only calculates, nothing is written to PSS/E.

    Takes    : machines - ORIGINAL machine list (uses pmax, qmax, qmin, bus, id).
               total    - Q that ALL machines together must produce, MVAr, signed
                          (+ = produce/lag, - = absorb/lead).
               mode     - "svg_first" or "proportional".
               svg_pct  - SVG loading in % of its capability (used by svg_first only).
               svg_priority - optional {(bus, id): priority}; see the CTUIL MODIFICATION note above.
    Gives    : nothing returned. It adds two keys to every dict in `machines`:
                 m["cap"]   - Q capability in the needed direction (Qmax if total >= 0,
                              else -Qmin), never below 0
                 m["q_set"] - the Q this machine should be set to (signed)
               Raises ValueError if the Q needed is more than the machines can give.
    Calls    : nothing of ours (only its own small helpers share() / fill_by_priority()).
    Called by: set_q.

    svg_first    : SVGs take svg_pct % of their capability, but never more than what is
                   needed; inverters share the rest in proportion to their capability. If
                   svg_priority names 2+ of the SVGs, they are filled in that order instead
                   (see the CTUIL MODIFICATION note above) rather than split proportionally.
    proportional : all machines (SVG included) share the total in proportion to capability.
    """
    sign = 1 if total >= 0 else -1
    for m in machines:      # capability in the direction needed
        m["cap"] = max(0, m["qmax"] if sign > 0 else -m["qmin"])

    def share(group, amount):
        """Give `amount` MVAr (positive number) to the machines of `group` by capability."""
        cap_sum = sum(m["cap"] for m in group)
        if amount > cap_sum + 1e-6:
            raise ValueError(f"Q needed {amount:.1f} exceeds machine capability {cap_sum:.1f}")
        for m in group:
            q = amount * m["cap"] / cap_sum if cap_sum else 0
            m["q_set"] = sign * q if q else 0.0

    def fill_by_priority(group, amount, priority_map):
        """CTUIL MODIFICATION 2026-09-24 (J2): fill `group` in ascending priority order, each
        machine (or tied group of machines, shared proportionally between themselves) taking as
        much as it can up to its own capability before the next priority gets anything."""
        by_priority = {}
        for m in group:
            key = priority_map.get((m["bus"], str(m["id"]).strip()), math.inf)   # unset = last
            by_priority.setdefault(key, []).append(m)
        remaining = amount
        for key in sorted(by_priority):
            tied_group = by_priority[key]
            tied_cap = sum(m["cap"] for m in tied_group)
            take = min(remaining, tied_cap)
            share(tied_group, take)
            remaining -= take
        if remaining > 1e-6:
            raise ValueError(f"Q needed {amount:.1f} exceeds machine capability {amount - remaining:.1f}")

    svgs = [m for m in machines if m["pmax"] == 0]
    inverters = [m for m in machines if m["pmax"] > 0]
    if mode == "svg_first":
        svg_q = min(abs(total), svg_pct / 100 * sum(m["cap"] for m in svgs))
        svg_priority = svg_priority or {}
        named = [m for m in svgs if (m["bus"], str(m["id"]).strip()) in svg_priority]
        if len(named) >= 2:
            fill_by_priority(svgs, svg_q, svg_priority)
        else:
            share(svgs, svg_q)
        share(inverters, abs(total) - svg_q)
    else:
        share(machines, abs(total))


def set_q(machines, c, tol, p_poi, q_poi, now):
    """Set and freeze the Q of every machine so that the PoI sees the Q for the power factor.

    Takes    : machines - ORIGINAL machine list (ratings used for sharing).
               c        - options dict (uses pf, pf_type, q_mode, svg_pct).
               tol      - allowed error in MVAr.
               p_poi, q_poi, now - result of the last solve (set_p), used only for the
                          first estimate of the network Q loss.
    Gives    : (p_poi, q_poi, now) after the last solve, with Q at the PoI within tolerance.
               p_poi is returned so run_case can check whether P has drifted.
               Raises ValueError if the Q needed exceeds machine capability or if Q does
               not converge in MAX_ITER passes.
    Calls    : q_for_pf, distribute_q, write_machine, solve_and_measure.
    Called by: run_case.

    How: machines must produce  Q wanted at PoI + network Q loss  (loss = sum of machine Q
    minus Q at PoI; it can be negative because of cable charging). distribute_q splits it,
    then every machine is frozen with Qmax = Qmin = Q so PSS/E cannot change it.
    After each solve the error at the PoI is added to the total and the split is repeated.
    """
    q_target = q_for_pf(c, p_poi)
    total = q_target + sum(m["q"] for m in now) - q_poi      # target + network Q loss
    # CTUIL MODIFICATION 2026-09-24 (J2): optional extra key, see distribute_q's note above.
    svg_priority = c.get("svg_priority_map")
    # --- CTUIL MODIFICATION 2026-10-01 (diagnostic, NEW) --- PURPOSE: same as set_p above, print
    # each pass's commanded Q total and the resulting PoI Q error, printed BEFORE solve_and_measure
    # so the last attempted state is visible even if that pass does not converge. No logic changed.
    print(f"[INFO] -- set_q: starting total Q={total:.2f} MVAr (target_pf Q {q_target:.2f} MVAr "
          f"+ network loss estimate {total - q_target:.2f} MVAr), tolerance {tol:.2f} MVAr")
    # --- END CTUIL MODIFICATION 2026-10-01 (continues below) ---
    # --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: adaptive damping for the correction below.
    # Found via case 10 (V_POI=1.05, PF=0.95 lead): the plain correction (total += error, i.e. gain 1,
    # assumes the PoI Q responds about 1:1 to a change in commanded total Q) is fine in the normal
    # operating region -- every other case in this project's logs converges in 2-4 passes with it
    # unchanged. But in a stressed region (deep lead PF, SVGs pushed hard) the real sensitivity can be
    # far from 1, so the undamped correction OVERSHOOTS, and the error grows pass over pass instead of
    # shrinking (observed: 11 -> 13 -> 15 -> 17 -> 20 -> 22 -> 26 MVAr swings, geometrically growing,
    # alternating sign) until MAX_ITER is exhausted. damping starts at 1.0 (today's exact behaviour,
    # so a case that already converges cleanly is completely unaffected) and is only halved when the
    # error both FLIPS SIGN and GROWS versus the previous pass -- i.e. only once real oscillation is
    # detected, never pre-emptively.
    damping = 1.0
    prev_error = None
    # --- END CTUIL MODIFICATION 2026-10-01 ---
    for pass_n in range(1, MAX_ITER + 1):
        # --- CTUIL MODIFICATION 2026-10-03 (NEW) --- PURPOSE: never rule a case out on a ESTIMATE.
        # The starting total (Q wanted at PoI + network Q loss) uses a loss figure measured from the
        # previous solved state, which can be inflated (e.g. right after the extreme-limit rescue in
        # set_p, where every machine sat at Qmax) -- case 9 (V_POI=0.95, PF 0.95 lag) died here with
        # "Q needed 40.1 exceeds machine capability 36.4" before a single load flow was run, although
        # the real loss at the lower Q is smaller and the plant may well reach the target. Now the
        # commanded total is clamped to the machines' real combined capability, i.e. every machine is
        # pinned at its own Qmax (lag) / Qmin (lead) -- the extreme limit -- and the load flow decides.
        # If that extreme point still misses the target, the case is reported infeasible from that
        # SOLVED result (see the check after solve_and_measure below), not from the estimate.
        _dir = 1 if total >= 0 else -1
        cap_total = sum(max(0.0, m["qmax"] if _dir > 0 else -m["qmin"]) for m in machines)
        clamped = abs(total) > cap_total + 1e-6
        if clamped:
            print(f"[WARNING] -- set_q pass {pass_n}: the ESTIMATED total Q={total:.2f} MVAr (a starting figure, not a solved result) exceeds the "
                  f"machines' combined capability {_dir*cap_total:.2f} MVAr -- pinning every machine "
                  f"at its extreme limit and letting the load flow decide.")
            total = _dir * cap_total
        # --- END CTUIL MODIFICATION 2026-10-03 ---
        distribute_q(machines, total, c["q_mode"], c["svg_pct"], svg_priority)
        # OLD: distribute_q(machines, total, c["q_mode"], c["svg_pct"])
        for m in machines:
            write_machine(m, q=m["q_set"], qmax=m["q_set"], qmin=m["q_set"])
        # CTUIL MODIFICATION 2026-10-01 (diagnostic): see note above. Built as a plain variable
        # first (not a nested f-string) -- a backslash/quote inside a nested f-string expression is
        # only valid on Python 3.12+, and this must also run cleanly on older Python 3.x.
        q_summary = ", ".join(f"{m['bus']}={m['q_set']:.2f}" for m in machines)
        print(f"[INFO] -- set_q pass {pass_n}: commanding total Q={total:.2f} MVAr ({q_summary})")
        p_poi, q_poi, now = solve_and_measure(c)
        q_target = q_for_pf(c, p_poi)       # P moves slightly, so the target follows it
        # CTUIL MODIFICATION 2026-10-01 (diagnostic): see note above.
        print(f"[INFO] -- set_q pass {pass_n}: solved -> q_poi={q_poi:.2f} MVAr, p_poi={p_poi:.2f} MW "
              f"(q error {q_target - q_poi:+.2f} MVAr vs target {q_target:.2f})")
        if abs(q_target - q_poi) <= tol:
            return p_poi, q_poi, now
        error = q_target - q_poi
        # --- CTUIL MODIFICATION 2026-10-03 (NEW) --- PURPOSE: genuine infeasibility, concluded from a
        # SOLVED load flow with every machine at its extreme Q limit and the PoI still short of the
        # target (more Q would be needed in the same direction). Reports what the plant CAN reach.
        if clamped and error * _dir > 0:
            print(f"[RESULT] -- With every machine at its extreme Q limit the solved load flow gives "
                  f"P={p_poi:.2f} MW and Q={q_poi:.2f} MVAr at the PoI (solved PoI voltage "
                  f"{_poi_voltage(c):.4f} pu); requirement was {c['pf']:.3f} {c['pf_type']} "
                  f"(Q target {q_target:.2f} MVAr) -> Q shortfall {abs(error):.2f} MVAr.")
            pf_ach = math.cos(math.atan2(abs(q_poi), abs(p_poi))) if p_poi else float("nan")
            _save_debug_case(c, "extreme", "every machine's Q fixed at its limit, solved")
            _save_debug_case(c, "maxP", "same solved state as the extreme case (P was met, only Q fell short)")
            raise InfeasibleTargetError(
                f"Q target {q_target:.2f} MVAr at PoI (PF {c['pf']:.3f} {c['pf_type']}, P={p_poi:.2f} MW) "
                f"cannot be met: with every machine at its extreme Q limit "
                f"({'Qmax' if _dir > 0 else 'Qmin'}, combined {_dir*cap_total:.2f} MVAr) the solved load "
                f"flow gives only Q={q_poi:.2f} MVAr at the PoI (PF {pf_ach:.3f}); shortfall "
                f"{abs(error):.2f} MVAr. In that solved state the machines produce "
                f"{sum(m['q'] for m in now):.2f} MVAr and network Q losses are "
                f"{sum(m['q'] for m in now) - q_poi:.2f} MVAr -- "
                f"consider a higher plant Q capability or a different PF / V_POI requirement.",
                p_poi, q_poi, now)
        # --- END CTUIL MODIFICATION 2026-10-03 ---
        # --- CTUIL MODIFICATION 2026-10-01 (NEW) --- PURPOSE: see the note above damping's
        # initialisation. Halve damping only when the error has flipped sign AND grown in magnitude
        # versus the previous pass -- that combination is the signature of the geometric-growth
        # oscillation seen in case 10, not ordinary convergence (where the error shrinks pass over
        # pass, sign changes or not).
        if prev_error is not None and (error > 0) != (prev_error > 0) and abs(error) > abs(prev_error):
            damping *= 0.5
            print(f"[WARNING] -- set_q pass {pass_n}: correction is oscillating and growing "
                  f"(error {prev_error:+.2f} -> {error:+.2f} MVAr) -- halving damping to {damping:.4f}")
        prev_error = error
        total += damping * error
        # --- END CTUIL MODIFICATION 2026-10-01 ---
        # CTUIL MODIFICATION 2026-10-01 (diagnostic): see note above.
        print(f"[INFO] -- set_q pass {pass_n}: next total Q will be {total:.2f} MVAr")
    # CTUIL MODIFICATION 2026-10-03: report the last SOLVED values so the failure is not opaque.
    raise ValueError(f"Q at PoI did not converge in {MAX_ITER} passes (last solved: q_poi={q_poi:.2f} MVAr, "
                     f"target {q_target:.2f} MVAr, p_poi={p_poi:.2f} MW)")


# ================================================================================================
# CTUIL MODIFICATION 2026-09-24 (NEW) -- PURPOSE: G1, per-technology (Solar/Wind/BESS) dispatch
#   visibility by machine ID. Confirmed: PSS/E already allows an alphanumeric machine ID (e.g. "S1",
#   "W1", "B1") end to end, and machines here (read_machines) already carries it as a plain string --
#   no widening or type change is needed anywhere for that. This reads the technology directly off
#   the live PSS/E machine ID's leading letter, as decided ("Please consider directly from PSSE"),
#   and adds it to the existing per-machine report/csv plus a new per-technology summary line.
#
#   NOTE on the dispatch algorithm itself: set_p's existing proportional-by-Pmax sharing already gives
#   every machine (any technology) the SAME % of its OWN Pmax, which by construction gives every
#   technology GROUP the same aggregate % of its group's installed Pmax too -- i.e. an equal
#   per-technology dispatch share is already the outcome today, with no algorithm change needed,
#   *unless* a case-by-case DIFFERENT target % per technology is wanted (e.g. Solar at 100%, Wind at
#   50%, in the same case). That would need new case-sheet columns and is a materially bigger change
#   than "make the shares visible" -- it has not been built, since nothing decided so far asks for
#   different per-technology targets within one case. Worth confirming which of the two you need.
# ================================================================================================
def tech_of(machine_id):
    """Technology name from a machine ID's leading letter: S -> Solar, W -> Wind, B -> BESS,
    anything else -> Other. Case-insensitive; a blank/odd ID also falls back to 'Other'."""
    prefix = str(machine_id).strip()[:1].upper()
    return {"S": "Solar", "W": "Wind", "B": "BESS"}.get(prefix, "Other")
# --- END CTUIL MODIFICATION 2026-09-24 (report() below also carries this forward) ---


# --------------------------------------------------------------------- report
def report(c, name, machines, now, p_poi, q_poi, p_target, tol, q_tol=None):
    """Print the per-machine table and PoI summary, and save the table as a csv.

    Takes    : c        - options dict (for the power factor target).
               name     - case name used for the title and the csv file name.
               machines - ORIGINAL machine list (Pmax, Qmin, Qmax before freezing).
               now      - machines after the final solve (Pgen and Q as set).
               p_poi, q_poi - final P and Q at the PoI.
               p_target - MW wanted at the PoI.
               tol      - allowed error in MW / MVAr, used only for the warning.
    Gives    : True if P and Q at the PoI are within tolerance of their targets, else False.
               Also prints on screen and writes <name>_report.csv, one row per machine:
               case, bus, id, tech (Solar/Wind/BESS/Other -- CTUIL MODIFICATION 2026-09-24, G1),
               type (SVG / Inverter), pmax, pgen, qmin, qmax, q, q_pct, p_poi, q_poi.
               q_pct = Q as % of its original limit (Qmax if Q >= 0, else Qmin).
    Calls    : q_for_pf, tech_of.
    Called by: run_case.

    The summary shows P and Q target versus achieved, the resulting power factor, and the
    P and Q network losses (sum of machine output minus flow at the PoI). CTUIL MODIFICATION
    2026-09-24 (G1) also prints one line per technology present, with its aggregate Pgen and %
    of its own installed Pmax, so an unequal share (if any) is visible at a glance.

    CTUIL MODIFICATION 2026-09-24 (J2): q_tol is an optional SEPARATE tolerance for the Q check
    (MVAr); when not given it defaults to tol (today's behaviour: one shared tolerance for P and Q).
    """
    q_tol = tol if q_tol is None else q_tol
    q_target = q_for_pf(c, p_poi)
    print(f"\n=== {name} ===")
    print(f"{'Bus':>7}{'ID':>4}{'Tech':>7}{'Type':>10}{'Pmax':>9}{'Pgen':>9}{'Qmin':>9}{'Qmax':>9}{'Q':>9}{'Q %cap':>8}")
    rows = []
    for m, n in zip(machines, now):         # m = original ratings, n = solved values
        lim = m["qmax"] if n["q"] >= 0 else m["qmin"]
        # An SVG is not a generation technology, and its ID may itself start with "S" (e.g. "SVG1"),
        # which would otherwise be misread as Solar -- so the type check comes first.
        row = dict(case=name, bus=m["bus"], id=m["id"],
                   tech="SVG" if m["pmax"] == 0 else tech_of(m["id"]),
                   type="SVG" if m["pmax"] == 0 else "Inverter",
                   pmax=m["pmax"], pgen=n["p"], qmin=m["qmin"], qmax=m["qmax"], q=n["q"],
                   q_pct=100 * n["q"] / lim if lim else 0, p_poi=p_poi, q_poi=q_poi)
        print("{bus:>7}{id:>4}{tech:>7}{type:>10}{pmax:>9.2f}{pgen:>9.2f}{qmin:>9.2f}{qmax:>9.2f}{q:>9.2f}{q_pct:>8.1f}".format(**row))
        rows.append({k: round(v, 3) if isinstance(v, float) else v for k, v in row.items()})
    pf = p_poi / (math.hypot(p_poi, q_poi) or 1)
    print(f"PoI  P: target {p_target:.2f} got {p_poi:.2f} MW | Q: target {q_target:.2f} got {q_poi:.2f} MVAr "
          f"| PF {pf:.3f} {'lag' if q_poi >= 0 else 'lead'} | PoI voltage {_poi_voltage(c):.4f} pu")
    print(f"Loss P: {sum(n['p'] for n in now) - p_poi:.2f} MW | Q: {sum(n['q'] for n in now) - q_poi:.2f} MVAr")
    # --- CTUIL MODIFICATION 2026-09-24 (G1): per-technology dispatch share, for visibility only ---
    techs = sorted({tech_of(m["id"]) for m in machines if m["pmax"] > 0})   # SVGs have no P share
    if len(techs) > 1:                      # only worth printing for a genuinely mixed-technology plant
        print("Per-technology P share (inverters only):")
        for t in techs:
            grp = [(m, n) for m, n in zip(machines, now) if m["pmax"] > 0 and tech_of(m["id"]) == t]
            pmax_t = sum(m["pmax"] for m, _ in grp)
            pgen_t = sum(n["p"] for _, n in grp)
            pct_t = 100 * pgen_t / pmax_t if pmax_t else 0
            print(f"  {t:<6} Pmax {pmax_t:8.2f} MW | Pgen {pgen_t:8.2f} MW | {pct_t:6.1f}% of its own Pmax")
    # --- END CTUIL MODIFICATION 2026-09-24 ---
    ok = abs(p_poi - p_target) <= tol and abs(q_poi - q_target) <= q_tol
    # OLD: ok = abs(p_poi - p_target) <= tol and abs(q_poi - q_target) <= tol
    if not ok:
        print("WARNING: target not met within tolerance")
    with open(name + "_report.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    return ok


# ----------------------------------------------------------------------- main
# --- CTUIL MODIFICATION 2026-10-14 (S0c, NEW) -------------------------------------------------------------
def _tighten_p(machines, c, p_target, tol, q_tol, p_poi, q_poi, now):
    """Move P at the PoI closer to the target using the inverter headroom, Q kept at the PF. (see P_TIGHTEN_FRACTION)

    Takes    : the last solved result after set_q. Gives (p_poi, q_poi, now) of the best state; never worse than the input.
    How      : inverter total += P error (capped at Pmax, floor 0), set_q again; if P is not closer, the old inverter
               P is written back and Q is set again."""
    inverters = [m for m in machines if m["pmax"] > 0]
    pmax_sum = sum(m["pmax"] for m in inverters)
    if P_TIGHTEN_FRACTION <= 0 or pmax_sum <= 0:
        return p_poi, q_poi, now
    aim_off = max(0.0, min(P_TIGHTEN_AIM, 0.9)) * tol
    if aim_off > 0:                                   # prefer slightly above the target
        aim, lo, hi = p_target + aim_off, p_target, p_target + 2 * aim_off
    else:                                             # aim at the target, leave a small band
        aim, lo, hi = p_target, p_target - P_TIGHTEN_FRACTION * tol, p_target + P_TIGHTEN_FRACTION * tol
    for k in range(1, P_TIGHTEN_MAX + 1):
        err = aim - p_poi                             # error to the AIM point (positive = P too low)
        if lo <= p_poi <= hi:
            break
        cur = sum(m["p"] for m in now if m["pmax"] > 0)
        new = min(pmax_sum, max(0.0, cur + err))
        if abs(new - cur) < 1e-3:
            print(f"[INFO] -- P tightening: P {p_poi:.2f} MW vs aim {aim:.2f} MW but the inverters have no room to move "
                  f"(total {cur:.2f} of {pmax_sum:.2f} MW) -- kept.")
            break
        old_p = {(m["bus"], m["id"]): m["p"] for m in now}
        print(f"[INFO] -- P tightening {k}/{P_TIGHTEN_MAX}: P {p_poi:.2f} MW, aim {aim:.2f} MW (target {p_target:.2f}, "
              f"tolerance {tol:.2f}); inverter total "
              f"{cur:.2f} -> {new:.2f} MW (Pmax {pmax_sum:.2f}), Q set again.")
        for m in inverters:
            write_machine(m, pg=new * m["pmax"] / pmax_sum)
        try:
            p2, q2, now2 = set_q(machines, c, q_tol, p_poi, q_poi, now)
            better = abs(aim - p2) < abs(err) and abs(p_target - p2) <= tol
        except (RuntimeError, ValueError) as exc:
            print(f"[INFO] -- P tightening: Q could not be set after the change ({exc}).")
            better = False
        if better:
            p_poi, q_poi, now = p2, q2, now2
            print(f"[INFO] -- P tightening: P at the PoI now {p_poi:.2f} MW ({p_poi - p_target:+.2f} MW from target).")
            continue
        print("[INFO] -- P tightening: P not closer -- previous inverter P written back.")
        for m in inverters:
            write_machine(m, pg=old_p[(m["bus"], m["id"])])
        p_poi, q_poi, now = set_q(machines, c, q_tol, p_poi, q_poi, now)
        break
    return p_poi, q_poi, now
# --- END CTUIL MODIFICATION 2026-10-14 --------------------------------------------------------------------


def run_case(c):
    """Do the whole job for the one case in the options.

    Takes    : c - options dict from convert_case.
    Gives    : dict with name (case name used for the files), sav_file (the .sav saved for
               New_Set, or the file used for Pre_Set), p_poi and q_poi (final values at the
               PoI) and ok (True if both are within tolerance).
               It also prints the report and writes the report csv. Errors raised inside
               (ValueError, RuntimeError) go up to the caller.
    Calls    : psspy.case, read_machines, set_p, set_q, solve_and_measure (Pre_Set),
               psspy.save, report.
    Called by: set_dispatch.

    Flow: load file -> keep original ratings -> targets -> [New_Set: P step, Q step, repeat
    if P drifted, save] or [Pre_Set: just solve] -> report.
    """
    psspy.case(c["sav_in"])
    machines = read_machines()          # original ratings and limits, kept for sharing and report
    p_target = c["cq_mw"] * c["dispatch_pct"] / 100
    # --- CTUIL MODIFICATION 2026-09-24 (J2) --- PURPOSE: optional separate P/Q tolerance. c["tolerance"]
    # stays the P tolerance (unchanged meaning/behaviour); c.get("p_tolerance") overrides it for P only
    # if a case sets one; c.get("q_tolerance") gives Q its own tolerance, falling back to whichever P
    # tolerance is in effect when the case does not set one -- i.e. today's single-shared-tolerance
    # behaviour is exactly what happens when neither extra key is present.
    p_tol_pct = c.get("p_tolerance", c["tolerance"])
    q_tol_pct = c.get("q_tolerance", p_tol_pct)
    tol = p_tol_pct / 100 * c["cq_mw"]
    q_tol = q_tol_pct / 100 * c["cq_mw"]
    # OLD: tol = c["tolerance"] / 100 * c["cq_mw"]
    # --- END CTUIL MODIFICATION 2026-09-24 ---
    name = f"{c['case_name']}_{c['dispatch_pct']:g}pct_PF{c['pf']:.2f}{c['pf_type']}"
    new_set = c["file_choice"].lower() == "new_set"
    global _BUILD_PRINTED               # CTUIL MODIFICATION 2026-10-03
    if not _BUILD_PRINTED:
        print(f"[INFO] -- {BUILD_STAMP}")
        _BUILD_PRINTED = True
    c["_case_name"] = name              # CTUIL MODIFICATION 2026-10-03: names the INFEASIBLE debug cases
    _remove_debug_cases(c)              # stale ones from an earlier pass/run must not be mistaken for this run's

    if new_set:
        total = p_target * (1 + LOSS_GUESS)
        # --- CTUIL MODIFICATION 2026-10-01 (diagnostic, NEW) --- PURPOSE: print which round (1/2/3)
        # of this P-then-Q-then-recheck-P loop is running, so a crash inside set_p/set_q can be
        # matched back to whether it happened on the FIRST round (machines not yet Q-constrained
        # by this case) or a LATER round (machines carrying over Q from the previous round's set_q).
        # No logic changed.
        # --- CTUIL MODIFICATION 2026-10-03 (NEW) --- PURPOSE: if the target is infeasible even at the
        # extreme limits, still print the full per-machine report and PoI summary from the SOLVED
        # extreme-limit load flow (so what is shown is always a solved result, never an estimate),
        # then stop as before so no dynamic run starts from an operating point that misses the target.
        try:
            for round_n in range(1, 4):     # Q changes losses slightly, so re-check P after Q
                print(f"[INFO] -- run_case '{name}': P/Q round {round_n}/3 starting")
                # --- END CTUIL MODIFICATION 2026-10-01 (continues below) ---
                total, p_poi, q_poi, now = set_p(machines, c, p_target, tol, total)
                p_poi, q_poi, now = set_q(machines, c, q_tol, p_poi, q_poi, now)
                # OLD: p_poi, q_poi, now = set_q(machines, c, tol, p_poi, q_poi, now)
                if abs(p_poi - p_target) <= tol:
                    # CTUIL MODIFICATION 2026-10-14 (S0c): inside the tolerance is accepted, but use remaining headroom first
                    p_poi, q_poi, now = _tighten_p(machines, c, p_target, tol, q_tol, p_poi, q_poi, now)
                    # CTUIL MODIFICATION 2026-10-01 (diagnostic): see note above.
                    print(f"[INFO] -- run_case '{name}': P/Q round {round_n}/3: P within tolerance, stopping")
                    break
        except InfeasibleTargetError as exc:
            print(f"[WARNING] -- run_case '{name}': target NOT achievable. Result below is the SOLVED "
                  f"load flow with every machine at its extreme limit:")
            report(c, name + "_INFEASIBLE", machines, exc.now, exc.p_poi, exc.q_poi, p_target, tol, q_tol)
            print(f"[RESULT] -- debugging cases saved for the infeasible case: {_debug_case_path(c, 'maxP')} "
                  f"(every inverter at Pmax, Q free within its ratings) and {_debug_case_path(c, 'extreme')} "
                  f"(every inverter at Pmax, every machine's Q fixed at its limit) -- open either in PSS/E to inspect.")
            raise
        # --- END CTUIL MODIFICATION 2026-10-03 ---
        psspy.save(name + ".sav")
    else:                               # Pre_Set: use the file as it is
        p_poi, q_poi, now = solve_and_measure(c)
    _remove_debug_cases(c)              # CTUIL MODIFICATION 2026-10-03: feasible -> no debug cases left behind
    ok = report(c, name, machines, now, p_poi, q_poi, p_target, tol, q_tol)
    # OLD: ok = report(c, name, machines, now, p_poi, q_poi, p_target, tol)
    return dict(name=name, sav_file=name + ".sav" if new_set else c["sav_in"], p_poi=p_poi, q_poi=q_poi, ok=ok)


# --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: D12, grid_bus -> poi_meas_bus, back-compat kept.
# poi_meas_bus is the new (correct) parameter name. grid_bus is kept as an old-style parameter too,
# purely so any existing caller using set_dispatch(..., grid_bus=...) keeps working unchanged;
# convert_case() does the actual aliasing once both possible spellings reach it as dict keys.
def set_dispatch(case_name=None, file_choice=None, sav_in=None, poi_bus=None, poi_meas_bus=None,
                 cq_mw=None, dispatch_pct=None, pf=None, pf_type=None, q_mode=None,
                 svg_pct=None, tolerance=None, grid_bus=None):
    # OLD signature: def set_dispatch(case_name=None, file_choice=None, sav_in=None, poi_bus=None,
    #                grid_bus=None, cq_mw=None, dispatch_pct=None, pf=None, pf_type=None, q_mode=None,
    #                svg_pct=None, tolerance=None):
    # --- END CTUIL MODIFICATION 2026-09-24 ---
    """Set the dispatch of one case. This is the function to call from another file.

    Takes    : the same 12 options as case.csv (see OPTIONS at the top of this file), all optional.
               A value passed here WINS over the same option in case.csv.
               An option not passed (None) is taken from case.csv, which is created from the
               Excel file first if it is missing.
               If all 12 are passed, case.csv and Excel are not read at all (openpyxl not needed).
               poi_meas_bus is the current name of the option formerly called grid_bus; grid_bus=
               is still accepted here too, for any existing caller (see convert_case).
    Gives    : the dict from run_case: name, sav_file, p_poi, q_poi, ok.
               Errors (ValueError, RuntimeError) are NOT caught here, so the calling code can
               handle them.
    Calls    : load_options (only if something was not passed), convert_case,
               psspy.psseinit, run_case.
    Called by: main (nothing passed, everything from the csv) or by your own code in another file.

    Note: it starts PSS/E with psspy.psseinit(PSSE_BUSES), so a case already loaded is replaced.
    File names are relative to the current working folder of the program that calls it.
    """
    passed = {k: v for k, v in locals().items() if v is not None}   # only the options the caller gave
    c = load_options() if len(passed) < len(OPTION_NAMES) else {}
    c.update(passed)                                                # passed values win over the csv
    c = convert_case(c)
    psspy.psseinit(PSSE_BUSES)
    return run_case(c)


def main():
    """Program entry when the file is run directly: every option comes from case.csv / Excel.

    Takes    : nothing.
    Gives    : nothing. A failure is printed as a message.
    Calls    : set_dispatch (with nothing passed).
    Called by: the last two lines of this file, when the script is run.
    """
    try:
        set_dispatch()
    except (ValueError, RuntimeError) as e:
        print(f"\nFAILED - {e}")


if __name__ == "__main__":
    main()
