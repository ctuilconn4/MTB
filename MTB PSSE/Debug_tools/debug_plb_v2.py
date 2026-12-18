"""
debug_plb_v2.py  -  isolated test bench for PSSE_code/plb_v2.py

Covers:
    write_plb_file(filename, folder_path, time_points, voltage_points, frequency_points, ...)
    copy_file_overwrite(file_path)

Both are PURE Python (no psspy, no PSS/E needed) -- this is the simplest debug script in this
folder and a good first one to try if you are new to this Debug_tools/ folder.

HOW TO USE -- edit SAMPLE_* below, then:  python Debug_tools/debug_plb_v2.py
"""
from __future__ import annotations

import os
import tempfile

from _debug_common import section, kv
from PSSE_code.plb_v2 import write_plb_file, copy_file_overwrite

# =========================================================================================
# SAMPLE PARAMETERS -- edit these.
# =========================================================================================
# A voltage STEP: 1.0 pu until t=1.0, then a step down to 0.9 pu -- the classic case that used
# to produce two rows with the SAME time stamp (see the function's docstring, fix 2).
SAMPLE_TIME_POINTS = [0.1 + 0.2, 1.0, 1.0, 3.0]           # 0.1+0.2 is the classic float-noise case
SAMPLE_VOLTAGE_POINTS = [1.0, 1.0, 0.9, 0.9]
SAMPLE_FREQUENCY_POINTS = [1.0, 1.0, 1.0, 1.0]
SAMPLE_TIME_STEP = 0.001
SAMPLE_FILENAME = "case_17_voltage.plb"


# =====================================================================================
def debug_write_plb_file():
    section("write_plb_file(...)  -- float-noise time (fix 1) and repeated time stamp (fix 2)")
    folder = tempfile.mkdtemp(prefix="debug_plb_")
    kv(time_points=SAMPLE_TIME_POINTS, voltage_points=SAMPLE_VOLTAGE_POINTS,
       frequency_points=SAMPLE_FREQUENCY_POINTS, time_step=SAMPLE_TIME_STEP, folder=folder)
    path = write_plb_file(SAMPLE_FILENAME, folder, SAMPLE_TIME_POINTS, SAMPLE_VOLTAGE_POINTS,
                          SAMPLE_FREQUENCY_POINTS, time_step=SAMPLE_TIME_STEP)
    kv(returned_path=path)
    print("--- file contents ---")
    print(open(path).read())
    # SAMPLE OUTPUT (verified):
    #   returned_path = '/tmp/debug_plb_xxx/case_17_voltage.plb'
    #   --- file contents ---
    #   0.300 1.000000 1.000000
    #   1.000 1.000000 1.000000
    #   1.001 0.900000 1.000000      <-- the repeated t=1.0 row was pushed to 1.001 (one time step on)
    #   3.000 0.900000 1.000000
    # Compare row 1: "0.300", NOT "0.30000000000000004" (0.1+0.2 in raw Python) -- fix 1 in action.


# =====================================================================================
def debug_write_plb_file_bad_lengths():
    section("write_plb_file -- mismatched list lengths (a common copy/paste mistake) -> ValueError")
    try:
        write_plb_file("bad.plb", tempfile.mkdtemp(), [0.0, 1.0], [1.0], [1.0, 1.0])
        print("(no exception raised -- unexpected)")
    except ValueError as e:
        print(f"Caught ValueError as expected: {e}")
    # SAMPLE OUTPUT (verified):
    #   Caught ValueError as expected: All input lists must be of the same length. Check the input data


# =====================================================================================
def debug_write_plb_file_bad_time_step():
    section("write_plb_file -- time_step <= 0 -> ValueError")
    try:
        write_plb_file("bad.plb", tempfile.mkdtemp(), [0.0], [1.0], [1.0], time_step=0)
        print("(no exception raised -- unexpected)")
    except ValueError as e:
        print(f"Caught ValueError as expected: {e}")
    # SAMPLE OUTPUT (verified):
    #   Caught ValueError as expected: time_step must be positive, got 0


# =====================================================================================
def debug_copy_file_overwrite():
    section("copy_file_overwrite(file_path)  -- always copies, even if a stale file already exists")
    src_folder = tempfile.mkdtemp(prefix="debug_plb_src_")
    work_folder = tempfile.mkdtemp(prefix="debug_plb_work_")
    src = os.path.join(src_folder, "case_17.plb")
    with open(src, "w") as f:
        f.write("0.000 1.000000 1.000000\n")

    os.chdir(work_folder)                                  # copy_file_overwrite copies into the CURRENT folder
    stale_dest = os.path.join(work_folder, "case_17.plb")
    with open(stale_dest, "w") as f:
        f.write("STALE CONTENT FROM A PREVIOUS, CRASHED RUN\n")
    kv(src=src, work_folder=work_folder, stale_dest_before=open(stale_dest).read().strip())

    filename = copy_file_overwrite(src)
    kv(returned_filename=filename, dest_contents_after=open(stale_dest).read().strip())
    # SAMPLE OUTPUT (verified -- the stale content is GONE, replaced by the real source; the old
    # setup.copy_file_repo would have left the stale file in place because a file with that name
    # already existed):
    #   returned_filename = 'case_17.plb'
    #   dest_contents_after = '0.000 1.000000 1.000000'


# =====================================================================================
def debug_copy_file_overwrite_missing_source():
    section("copy_file_overwrite -- source file does not exist -> prints an error, returns None")
    result = copy_file_overwrite("/does/not/exist/case_99.plb")
    kv(result=result)
    # SAMPLE OUTPUT (verified):
    #   [ERROR] -- File to copy not found.
    #   result = None


if __name__ == "__main__":
    debug_write_plb_file()
    debug_write_plb_file_bad_lengths()
    debug_write_plb_file_bad_time_step()
    debug_copy_file_overwrite()
    debug_copy_file_overwrite_missing_source()
