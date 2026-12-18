"""
plb_v2.py  -  NEW FILE (CTUIL customisation of MTB PSS/E)

Two functions that replace the PLB-file helpers of the original code, with the same arguments:

    write_plb_file(...)       replaces helper_functions.create_plb_file(...)
    copy_file_overwrite(...)  replaces setup.copy_file_repo(...)

They do not import psspy and do not need PSS/E. Both can be tested on their own.
"""
from __future__ import annotations

import os
import shutil
from decimal import Decimal, ROUND_HALF_UP
from typing import List


# =====================================================================================
# NEW FUNCTION  write_plb_file
#   PURPOSE    : write the voltage / frequency playback (.plb) file read by the PLBVF1 model.
#   REPLACES   : helper_functions.create_plb_file (same first five arguments).
#   WHAT IT FIXES (create_plb_file):
#                1. Floating point noise. The old code wrote f"{t}", so a time such as
#                   0.1 + 0.2 came out as 0.30000000000000004 in the file. Now every time is
#                   snapped to the simulation time step with exact decimal arithmetic and
#                   written with a fixed number of decimals.
#                2. Repeated time stamps. A voltage STEP was written as two rows with the same
#                   time. PSS/E playback needs strictly increasing time. Now the second row is
#                   moved on by one time step, so a step becomes a one-step transition.
#                3. Voltage and frequency now have a fixed number of decimals too.
#   ARGUMENTS  : the same five as create_plb_file, plus
#                time_step   : simulation time step in s (call with plantSettings.PSSE_time_step)
#                delimiter   : column separator; " " is what the old file used (kept as default)
#                v_decimals  : decimals of the voltage and frequency columns
#   RETURNS    : full path of the file, like create_plb_file.
# =====================================================================================
def write_plb_file(filename: str, folder_path: str, time_points: List, voltage_points: List,
                   frequency_points: List, time_step: float = 0.001, delimiter: str = " ",
                   v_decimals: int = 6):
    if not (len(time_points) == len(voltage_points) == len(frequency_points)):
        raise ValueError("All input lists must be of the same length. Check the input data")
    if time_step <= 0:
        raise ValueError(f"time_step must be positive, got {time_step}")

    step = Decimal(str(time_step))
    decimals = max(0, -step.as_tuple().exponent)

    def snap(t):
        """Nearest multiple of the time step, exact (no binary floating point)."""
        return (Decimal(str(t)) / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step

    rows = []
    previous = None
    for t, v, fr in zip(time_points, voltage_points, frequency_points):
        ts = snap(t)
        if previous is not None and ts <= previous:
            ts = previous + step                    # strictly increasing time (fix 2)
        previous = ts
        rows.append(f"{format(ts, f'.{decimals}f')}{delimiter}{float(v):.{v_decimals}f}{delimiter}{float(fr):.{v_decimals}f}\n")

    try:
        os.makedirs(folder_path, exist_ok=True)
        full_path = os.path.join(folder_path, filename)
        with open(full_path, "w") as f:
            f.writelines(rows)
    except Exception as e:
        raise IOError(f"[ERROR] Could not create PLB file '{filename}': {e}")

    return full_path


# =====================================================================================
# NEW FUNCTION  copy_file_overwrite
#   PURPOSE    : copy a file to the working folder (where PSS/E looks for PLB files and where
#                dyntools reads the .outx) and return just the file name.
#   REPLACES   : setup.copy_file_repo in voltage_change, frequency_change and execute_psse.
#   WHAT IT FIXES: copy_file_repo copies ONLY IF the file is not already in the working folder.
#                After a crashed run a stale PLB or .outx with the same name stays there, and the
#                next run silently reuses it: the case is simulated with the OLD profile or the old
#                results are converted. This version always copies.
# =====================================================================================
def copy_file_overwrite(file_path):
    if not os.path.exists(file_path):
        print("[ERROR] -- File to copy not found.")
        return None
    filename = os.path.basename(file_path)
    if os.path.abspath(file_path) != os.path.abspath(filename):   # already in the working folder: nothing to copy
        shutil.copy(file_path, filename)
    return filename
