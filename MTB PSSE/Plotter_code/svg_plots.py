"""
svg_plots.py  -  NEW FILE (CTUIL customisation of the MTB plotter)

Small helper so that the plotter treats an SVG / STATCOM (a machine with PMAX = 0) differently from an inverter.

WHAT IT FIXES
    In the per-generator comparison the P plot showed a flat line at zero for every SVG, because an SVG
    produces no active power. The reactive power of the SVG is now normalised on its Q rating (see
    dispatch_adapter.read_generator_ratings) and continues to appear in the Q, terminal voltage and
    terminal current plots, where it is meaningful.

HOW IT IS USED (two small edits in plotter.py, both marked "CTUIL CHANGE 13")
    - main() calls set_svg_indices(meta.svg_indices()) once, when plotter_metadata.json has been loaded.
    - addGeneratorComparisonResults() asks skip_generator_trace(quantity, genIdx) for every trace.

Result files written before this change have no 'kind' in plotter_metadata.json; they load as inverters,
so nothing is skipped and old results plot exactly as before.

The set is a module variable. The plotter runs its threads in ONE process, so all of them see it.
"""
from __future__ import annotations

_SVG_INDICES: set = set()


def set_svg_indices(indices) -> None:
    """Remember the (1-based) generator indices that are SVGs."""
    global _SVG_INDICES
    _SVG_INDICES = set(indices or [])


def skip_generator_trace(quantity: str, gen_index: int) -> bool:
    """True when the trace must NOT be drawn: the active power of an SVG."""
    return quantity.upper() == 'P' and gen_index in _SVG_INDICES
