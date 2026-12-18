"""
ic_check.py  -  NEW FILE (CTUIL customisation of MTB PSS/E)

    start_dynamics_checked(setup, case, output_file_path)   replaces  psspy.strt_2([0,0], output_file_path)
    InitialConditionError                                    raised when PSS/E reports suspect initial conditions

Nothing here imports psspy (it is taken from setup.psspy), and nothing imports PyQt, so this file can be
imported both by the simulation code and by the GUI.
"""
from __future__ import annotations

import glob
import os
import re
import sys

# PSS/E prints this kind of sentence when the dynamic models do not start in equilibrium.
# The exact wording differs between versions, so a loose pattern is used. >>> TO CHECK against a real log. <<<
SUSPECT_PATTERN = re.compile(r"initial\s+conditions?\s+(are\s+)?suspect|suspect\s+initial\s+conditions?", re.IGNORECASE)
# A line that says there is NOTHING suspect must not stop the case ("no suspect initial conditions found").
NEGATION_PATTERN = re.compile(r"\b(no|not|without|none)\b.*suspect", re.IGNORECASE)
BLOCK_LINES = 60          # how many lines after the first hit are copied into the IC file


class InitialConditionError(Exception):
    """PSS/E reports suspect initial conditions for the case (the dynamic run would start away from equilibrium)."""


class _Tee:
    """Copies everything written to stdout into a list, and still forwards it (so the GUI log keeps working)."""
    def __init__(self, original):
        self.original, self.parts = original, []
    def write(self, s):
        self.parts.append(s)
        return self.original.write(s)
    def flush(self):
        return self.original.flush()
    def __getattr__(self, name):
        return getattr(self.original, name)


def _progress_file_tail(case_folder, offset_before):
    """Text added to the PSS/E progress file (<sav>_SimProg, opened in load_psse_model) since offset_before."""
    files = glob.glob(os.path.join(case_folder, "*_SimProg*"))
    if not files:
        return "", None
    path = max(files, key=os.path.getmtime)
    with open(path, "rb") as f:                      # binary: the offset is a byte count (safe with Windows line ends)
        f.seek(offset_before.get(path, 0))
        return f.read().decode("utf-8", errors="replace"), path


# =====================================================================================
# NEW FUNCTION  start_dynamics_checked
#   PURPOSE    : start the dynamic simulation exactly as before (strt_2) and READ what PSS/E says
#                about the initial conditions.
#   REPLACES   : the single line  self.psspy.strt_2([0,0], output_file_path)  in set_output_file.
#   WHAT IT FIXES: the old code called strt_2 and ignored everything PSS/E answered. A model that
#                does not start in equilibrium (for example the states flagged as suspect in the
#                INDEP test bench) was simulated anyway, and the "response" seen in the plots
#                was only the model settling. Now the case stops with a clear message.
#   WHERE PSS/E WRITES THE TABLE: not certain (redirected screen output or the progress file that
#                load_psse_model opens with progress_output). Both are read.
#   POLICY     : config.ini key 'IC suspect policy':
#                  stop (default)  raise InitialConditionError, the run ends (GUI shows an error dialog)
#                  skip_case       raise InitialConditionError; execute_psse.main catches it, skips this
#                                  case and goes on with the next one
#                  warn            print the warning and carry on
#   OUTPUT     : IC_suspects_case_<rank>.txt in the case folder with the lines PSS/E printed.
#   The return value of strt_2 is printed. A non-zero value alone does not stop the run,
#   because I do not know which non-zero values are only warnings.
# =====================================================================================
def start_dynamics_checked(setup, case, output_file_path):
    psspy = setup.psspy
    policy = str(getattr(setup.config, "ic_policy", "stop")).lower()
    case_folder = os.path.dirname(output_file_path) or "."

    # remember where the progress file ends now, so only the new text of strt_2 is inspected
    offsets = {p: os.path.getsize(p) for p in glob.glob(os.path.join(case_folder, "*_SimProg*"))}

    tee = _Tee(sys.stdout)
    old_stdout = sys.stdout
    sys.stdout = tee
    try:
        ierr = psspy.strt_2([0, 0], output_file_path)
    finally:
        sys.stdout = old_stdout

    text = "".join(tee.parts)
    file_text, _ = _progress_file_tail(case_folder, offsets)
    full = text + "\n" + file_text

    if ierr:
        print(f"[WARNING] -- strt_2 returned ierr={ierr} for case {case.rank}.")

    lines = full.splitlines()
    hit = next((i for i, ln in enumerate(lines)
                if SUSPECT_PATTERN.search(ln) and not NEGATION_PATTERN.search(ln)), None)
    if hit is None:
        print(f"[INFO] -- Initial conditions of case {case.rank}: no suspect states reported by PSS/E.")
        return ierr

    block = "\n".join(lines[hit:hit + BLOCK_LINES])
    ic_file = os.path.join(case_folder, f"IC_suspects_case_{case.rank}.txt")
    with open(ic_file, "w") as f:
        f.write(block + "\n")
    msg = f"Case {case.rank} ({case.Name}): PSS/E reports suspect initial conditions. Details in {ic_file}"
    print(f"[WARNING] -- {msg}")
    # --- CTUIL MODIFICATION 2026-09-29 (item 4, NEW) --- PURPOSE: keep one consolidated record of
    # every flagged case, regardless of policy -- see log_ic_suspect_summary below.
    log_ic_suspect_summary(case, setup.config, ic_file)
    # --- END CTUIL MODIFICATION 2026-09-29 ---
    if policy in ("stop", "skip_case"):
        raise InitialConditionError(msg)
    return ierr


# =====================================================================================
# NEW FUNCTION  log_ic_suspect_summary  -- CTUIL MODIFICATION 2026-09-29 (item 4, NEW)
#   INTENTION  : keep ONE consolidated, append-only record of every case that start_dynamics_checked
#                has ever flagged with suspect initial conditions, across every batch run -- the
#                per-case IC_suspects_case_<rank>.txt files are easy to miss scattered across many
#                case folders; this is the "at a glance, which ranks failed" file. Added alongside
#                changing config.ini's 'IC suspect policy' to 'warn', so a flagged case still runs to
#                completion and this file is how you find out afterwards which ranks were flagged.
#   CALLS      : nothing outside the standard library (os, csv, datetime) -- no psspy involved.
#   GIVES      : nothing (writes the file as a side effect). Does nothing if config has no
#                'IC suspect summary log path' set (default '', matching this feature being optional).
#   PRECAUTIONS: never overwrites -- appends one row per call, writing the header only when the file
#                is new, the same append-only convention used elsewhere in this project (e.g. the
#                fault-impedance override log). Called regardless of 'IC suspect policy' (stop/
#                skip_case/warn), so the summary stays complete even if the policy is later switched
#                back to 'stop' or 'skip_case'.
# =====================================================================================
def log_ic_suspect_summary(case, config, ic_file):
    import csv
    from datetime import datetime
    path = str(getattr(config, "ic_suspect_summary_log_path", "") or "")
    if not path:
        # --- CTUIL MODIFICATION 2026-09-29 (REPLACE) --- PURPOSE: portable default, no hardcoded
        # absolute path. ic_file is always e.g. <PSSE Project folder path>/PSSE_cases/case_<rank>/
        # IC_suspects_case_<rank>.txt -- freshly built at runtime from config.ini's own 'PSSE Project
        # folder path' (setup.py's setup_case_files), so it is already correct on whichever machine
        # /user account is actually running, unlike a path typed once into config.ini. Default here is
        # one level up from the per-case folder, i.e. .../PSSE_cases/IC_suspects_summary.csv, sitting
        # next to every case_<rank> folder. Set 'IC suspect summary log path' explicitly in config.ini
        # only to override this with a different location.
        case_folder = os.path.dirname(ic_file)
        cases_root = os.path.dirname(case_folder)
        path = os.path.join(cases_root, "IC_suspects_summary.csv")
        # --- END CTUIL MODIFICATION 2026-09-29 ---
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    file_is_new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        writer = csv.writer(f)
        if file_is_new:
            writer.writerow(["run_timestamp", "rank", "name", "detail_file"])
        writer.writerow([datetime.now().isoformat(timespec="seconds"), case.rank, case.Name, ic_file])
