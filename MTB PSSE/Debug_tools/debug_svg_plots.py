"""
debug_svg_plots.py  -  isolated test bench for Plotter_code/svg_plots.py

Covers:
    set_svg_indices(indices)
    skip_generator_trace(quantity, gen_index)

Both are PURE Python (no psspy, no PSS/E, no plotter GUI needed).

HOW TO USE -- edit SAMPLE_* below, then:  python Debug_tools/debug_svg_plots.py
"""
from __future__ import annotations

from _debug_common import section, kv
from Plotter_code.svg_plots import set_svg_indices, skip_generator_trace

# =========================================================================================
# SAMPLE PARAMETERS -- edit these. Indices are 1-based generator numbers, matching
# Plotter_code/plotter_metadata.py's PlotterMeta.svg_indices() (generators whose kind == 'SVG').
# =========================================================================================
SAMPLE_SVG_INDICES = [4]        # e.g. generator 4 in a 3-IBR + 1-SVG plant


# =====================================================================================
def debug_skip_generator_trace():
    section("set_svg_indices + skip_generator_trace")
    kv(svg_indices=SAMPLE_SVG_INDICES)
    set_svg_indices(SAMPLE_SVG_INDICES)
    for quantity in ("P", "p", "Q", "V", "I"):
        for gen_index in (1, 4):
            skip = skip_generator_trace(quantity, gen_index)
            kv(quantity=quantity, gen_index=gen_index, skip_generator_trace=skip)
    # SAMPLE OUTPUT (verified. Only the ACTIVE POWER trace of the SVG (gen 4) is skipped; its Q, V
    # and I traces are NOT skipped, and no trace of an IBR (gen 1) is ever skipped; the quantity
    # check is case-insensitive):
    #   quantity = 'P'   gen_index = 1   skip_generator_trace = False
    #   quantity = 'P'   gen_index = 4   skip_generator_trace = True
    #   quantity = 'p'   gen_index = 1   skip_generator_trace = False
    #   quantity = 'p'   gen_index = 4   skip_generator_trace = True
    #   quantity = 'Q'   gen_index = 1   skip_generator_trace = False
    #   quantity = 'Q'   gen_index = 4   skip_generator_trace = False
    #   quantity = 'V'   gen_index = 1   skip_generator_trace = False
    #   quantity = 'V'   gen_index = 4   skip_generator_trace = False
    #   quantity = 'I'   gen_index = 1   skip_generator_trace = False
    #   quantity = 'I'   gen_index = 4   skip_generator_trace = False


# =====================================================================================
def debug_no_svg_in_this_result():
    section("set_svg_indices([])  -- old result files with no 'kind' in plotter_metadata.json")
    set_svg_indices([])          # PlotterMeta.svg_indices() returns [] when nothing is tagged 'SVG'
    kv(P_gen1_skipped=skip_generator_trace("P", 1), P_gen4_skipped=skip_generator_trace("P", 4))
    # SAMPLE OUTPUT (verified -- nothing is ever skipped, i.e. old results plot exactly as before):
    #   P_gen1_skipped = False   P_gen4_skipped = False


if __name__ == "__main__":
    debug_skip_generator_trace()
    debug_no_svg_in_this_result()
