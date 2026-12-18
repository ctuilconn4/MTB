'''
Minimal script to plot simulation results from PSCAD, PowerFactory and PSSE.
'''
from __future__ import annotations
import os
from os import listdir, makedirs
from os.path import join, split, splitext, exists
import re
import pandas as pd
from plotly.subplots import make_subplots  # type: ignore
import plotly.graph_objects as go  # type: ignore
from typing import List, Dict, Union, Tuple, Set
from threading import Thread, Lock
import time
import sys
import numpy as np
import csv
from math import ceil
from collections import defaultdict
from datetime import datetime
import shutil
import kaleido
import psutil
from pypdf import PdfWriter

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, os.pardir))
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

import Plotter_code.sampling_functions as sampling_functions
from Plotter_code.cursor_image_logic import addCursors, setupPlotLayoutCursors
from Plotter_code.read_configs import ReadConfig, readFigureSetup, readCursorSetup
from Plotter_code.class_plotter import DownSamplingMethod, Figure, Result, ResultType, Case, Cursor
from Plotter_code.read_and_write_functions import loadEMT
from Plotter_code.plotter_metadata import PlotterMeta
# CTUIL CHANGE 13 (NEW): helpers that leave the (always zero) active power of an SVG out of the P plot.
from Plotter_code.svg_plots import set_svg_indices, skip_generator_trace

gLock = Lock()
kaleidoLock = Lock()
PDF_PAGES_DIRNAME = '_pdf_pages'


def print(*args):  # type: ignore
    '''
    Overwrites the print function to also write to a log file.
    '''
    gLock.acquire()
    outputString = ''.join(map(str, args)) + '\n'  # type: ignore
    sys.stdout.write(outputString)
    
    gLock.release()

""" input_csv = 'plotter\cursorSetup_test_2.csv'
output_csv = 'plotter\cursorSetup_test_3.csv'

os.makedirs(os.path.dirname(output_csv), exist_ok=True)

with open(input_csv, newline='') as infile, open(output_csv, 'w', newline='') as outfile:
    reader = csv.reader(infile, delimiter=';')
    writer = csv.writer(outfile, delimiter=';')
    for row in reader:
        # Only fix rows where title indicates "EMT" (skip comment/header rows etc.)
        if len(row) == 7 and row[0].strip().endswith('EMT'):
            # If emt_pscad_signals is empty but rms_pf_signals has a value, move it
            if row[3].strip() == "" and row[4].strip() != "":
                row[3], row[4] = row[4], ""
        writer.writerow(row) """

def idFile(filePath: str) -> Tuple[
    Union[ResultType, None], Union[int, None], Union[str, None], Union[str, None], Union[str, None]]:
    '''
    Identifies the type (EMT for PSCAD or RMS for PF and PSSE), root and case id of a given file. If the file is not recognized, a none tuple is returned.
    '''
    path, fileName = split(filePath)
    match = re.match(r'^(\w+?)_([0-9]+).(inf|csv)$', fileName.lower())
    if match:
        rank = int(match.group(2))
        projectName = match.group(1)
        bulkName = join(path, match.group(1))
        fullpath = filePath
        with open(filePath, 'r') as file:
            firstLine = file.readline()
            if match.group(3) == 'inf' and firstLine.startswith('PGB(1)'):
                fileType = ResultType.EMT_PSCAD
                return (fileType, rank, projectName, bulkName, fullpath)
            
            elif match.group(3) == 'csv':
                # Check if projectName contains "psse" (case-insensitive)
                # Open the file and read the first field of the first line
                with open(fullpath, 'r', encoding='utf-8') as f:
                    reader = csv.reader(f, delimiter=';')
                    first_row = next(reader, [])
                    first_elem = first_row[0] if first_row else ''

                if 'psse' in first_elem.lower():
                    fileType = ResultType.RMS_PSSE 
                    return (fileType, rank, projectName, bulkName, fullpath)
                
                # Otherwise PF file
                else:
                    fileType = ResultType.RMS_PF
                    return (fileType, rank, projectName, bulkName, fullpath)  
                
    return (None, None, None, None, None)


def mapResultFiles(config: ReadConfig) -> Dict[int, List[Result]]:
    '''
    Goes through all files in the given directories and maps them to a dictionary of cases.
    '''
    files: List[Tuple[str, str]] = list()
    for dir_ in config.simDataDirs:
        dir_path = dir_[1]
        if not dir_path or not os.path.isdir(dir_path):
            print(f"  Skipping invalid or missing directory: {dir_path!r}")
            continue
        for file_ in os.listdir(dir_path):
            full_file_path = os.path.join(dir_path, file_)
            if not os.path.isfile(full_file_path):
                continue  # skip directories, symlinks, etc.
            if os.path.getsize(full_file_path) == 0:
                print(f"  Skipping empty file: {full_file_path}")
                continue  # skip empty files
            files.append((dir_[0], full_file_path))

    results: Dict[int, List[Result]] = dict()

    for file in files:
        group = file[0]
        fullpath = file[1]
        typ, rank, projectName, bulkName, fullpath = idFile(fullpath)

        if typ is None:
            print(f"  Skipping rank {rank}: no results or no figure definitions!")
            continue
        assert rank is not None
        assert projectName is not None
        assert bulkName is not None
        assert fullpath is not None

        newResult = Result(typ, rank, projectName, bulkName, fullpath, group)

        if rank in results.keys():
            results[rank].append(newResult)
        else:
            results[rank] = [newResult]

    return results


def emtColumns(infFilePath: str) -> Dict[int, str]:
    '''
    Reads EMT result columns from the given inf file and returns a dictionary with the column number as key and the column name as value.
    '''
    columns: Dict[int, str] = dict()
    with open(infFilePath, 'r') as file:
        for line in file:
            rem = re.match(
                r'^PGB\(([0-9]+)\) +Output +Desc="(\w+)" +Group="(\w+)" +Max=([0-9\-\.]+) +Min=([0-9\-\.]+) +Units="(\w*)" *$',
                line)
            if rem:
                columns[int(rem.group(1))] = rem.group(2)
    return columns


def colorMap(results: Dict[int, List[Result]]) -> Dict[str, List[str]]:
    '''
    Select colors for the given projects. Return a dictionary with the project name as key and a list of colors as value.
    '''
    colors = ['#e6194B', '#3cb44b', '#ffe119', '#4363d8', '#f58231', '#911eb4', '#42d4f4', '#f032e6', '#bfef45',
              '#fabed4', '#469990', '#dcbeff', '#9A6324', '#fffac8', '#800000', '#aaffc3', '#808000', '#ffd8b1',
              '#000075', '#a9a9a9', '#000000']

    projects: Set[str] = set()

    for rank in results.keys():
        for result in results[rank]:
            projects.add(result.shorthand)

    cMap: Dict[str, List[str]] = dict()

    if len(list(projects)) > 2:
        i = 0
        for p in list(projects):
            cMap[p] = [colors[i % len(colors)]] * 3
            i += 1
        return cMap
    else:
        i = 0
        for p in list(projects):
            cMap[p] = colors[i:i + 3]
            i += 3
    return cMap


# Quantity codes mirror cs.generator_channel_name()'s suffixes (P, Q, Vt, It),
# as exported by PSSE_code/setup.py's psse_results_preparation as
# "meas\s:g{generator_index}_{quantity}_pu" columns. Labels follow the same
# short-code style as the single-machine figures (Ppoc, Qpoc, Vpp, ...) rather
# than spelling things out, since the section heading already gives context.
GENERATOR_PLOT_QUANTITIES = [
    ('P', 'Pgen'),
    ('Q', 'Qgen'),
    ('Vt', 'Vterminal'),
    ('It', 'Iterminal'),
]

GENERATOR_TRACE_COLORS = ['#e6194B', '#3cb44b', '#ffe119', '#4363d8', '#f58231', '#911eb4', '#42d4f4', '#f032e6',
                          '#bfef45', '#fabed4', '#469990', '#dcbeff', '#9A6324', '#fffac8', '#800000', '#aaffc3']

GENERATOR_COLUMN_PATTERN = re.compile(r'^meas\\s:g(\d+)_(P|Q|Vt|It)_pu$', re.IGNORECASE)


GENERATOR_SECTION_TITLE = 'Per-Generator Comparison (Multimachine)'

# Maps the per-generator quantity code to (base_kind, unit_label).
# base_kind matches the keys used in generator_bases(): 'power', 'voltage', 'current'.
_GEN_QUANTITY_UNITS: Dict[str, Tuple[str, str]] = {
    'P':  ('power',   'MW'),
    'Q':  ('power',   'MVAr'),
    'Vt': ('voltage', 'kV'),
    'It': ('current', 'kA'),
}


def buildGeneratorFigureMarkers() -> List[Figure]:
    '''
    Placeholder Figure entries (no per-tool signal columns of their own) for the
    4 multimachine generator-comparison plots. Used to lay out a dedicated
    generator-comparison figure/page via setupPlotLayout(), kept entirely
    separate from the regular figureSetup.csv figures so the two sections get
    their own titles and (for the combined-grid case) their own legend.
    Trace population happens separately, in addGeneratorComparisonResults().
    '''
    return [Figure(900 + i, label, 'pu', '', '', '', '', '', '', '', '', '',
                   0.5, DownSamplingMethod.GRADIENT, [], [])
            for i, (_, label) in enumerate(GENERATOR_PLOT_QUANTITIES)]


def addGeneratorComparisonResults(plots: List[go.Figure], data: pd.DataFrame, nColumns: int,
                                  psseFlatTime: float,
                                  unitDisplay: str = 'pu',
                                  genBases: Union[Dict[int, Tuple[float, float, float]], None] = None) -> None:
    '''
    Populates the dedicated generator-comparison plots (active power, reactive
    power, terminal voltage, terminal current; one trace per generator) built by
    setupPlotLayout() from buildGeneratorFigureMarkers(). plots is its own
    self-contained figure list, separate from the regular figureSetup.csv plots.

    genBases, if provided, maps generator index → (mbase_mva, vbase_kv, ibase_ka)
    from PlotterMeta.generator_bases(). When unitDisplay == 'actual' the axis shows
    engineering units; pu is always available in the hover tooltip regardless.
    '''
    byQuantity: Dict[str, List[Tuple[int, str]]] = defaultdict(list)
    for col in data.columns:
        match = GENERATOR_COLUMN_PATTERN.match(col.strip())
        if match:
            byQuantity[match.group(2)].append((int(match.group(1)), col))

    if not byQuantity:
        return

    timeColName = data.columns[0]
    x_value = data[timeColName].astype(float) - psseFlatTime

    for fi, (quantity, label) in enumerate(GENERATOR_PLOT_QUANTITIES):
        if nColumns == 1:
            plotlyFigure = plots[fi]
            rowPos, colPos = None, None
        else:
            plotlyFigure = plots[0]
            rowPos = (fi // nColumns) + 1
            colPos = (fi % nColumns) + 1

        base_kind, unit_label = _GEN_QUANTITY_UNITS.get(quantity, ('power', 'pu'))
        axis_units = unit_label if (unitDisplay == 'actual' and genBases) else 'pu'

        for genIdx, col in sorted(byQuantity.get(quantity, [])):
            # CTUIL CHANGE 13 (NEW): an SVG / STATCOM produces no active power. Its P trace was a flat zero line in the
            # Pgen plot; it is skipped now. Its Q, Vt and It traces are still drawn. No effect for inverters or for
            # result files written before this change (they have no SVG marked). Remove these two lines to go back.
            if skip_generator_trace(quantity, genIdx):
                continue
            y_raw = data[col].astype(float)
            gx, gy_pu = sampling_functions.downsample_based_on_gradient(x_value, y_raw, 0.5)
            gy_pu = np.asarray(gy_pu, dtype=float)

            hover_kwargs: dict = {}
            if genBases and genIdx in genBases:
                mbase_mva, vbase_kv, ibase_ka = genBases[genIdx]
                factor = {'power': mbase_mva, 'voltage': vbase_kv, 'current': ibase_ka}[base_kind]
                if unitDisplay == 'actual':
                    y_plot = gy_pu * factor
                    hover_kwargs['customdata'] = gy_pu
                    hover_kwargs['hovertemplate'] = (
                        f'Time: %{{x:.3f}}s<br>%{{y:.3f}} {unit_label}<br>'
                        f'%{{customdata:.3f}} pu<extra>Generator {genIdx}</extra>'
                    )
                else:
                    y_plot = gy_pu
                    hover_kwargs['customdata'] = gy_pu * factor
                    hover_kwargs['hovertemplate'] = (
                        f'Time: %{{x:.3f}}s<br>%{{y:.3f}} pu<br>'
                        f'%{{customdata:.3f}} {unit_label}<extra>Generator {genIdx}</extra>'
                    )
            else:
                y_plot = gy_pu

            color = GENERATOR_TRACE_COLORS[(genIdx - 1) % len(GENERATOR_TRACE_COLORS)]
            trace = go.Scatter(
                x=gx, y=y_plot, line_color=color, name=f'Generator {genIdx}',
                legendgroup=f'Generator {genIdx}',
                showlegend=(fi == 0) if nColumns > 1 else True,
                **hover_kwargs,
            )
            if nColumns == 1:
                plotlyFigure.add_trace(trace)  # type: ignore
            else:
                plotlyFigure.add_trace(trace, row=rowPos, col=colPos)  # type: ignore

        markerFigure = Figure(900 + fi, label, axis_units, '', '', '', '', '', '', '', '', '',
                              0.5, DownSamplingMethod.GRADIENT, [], [])
        update_y_and_x_axis(colPos, markerFigure, nColumns, plotlyFigure, rowPos)

    if nColumns > 1:
        plots[0].update_layout(title_text=GENERATOR_SECTION_TITLE)
    else:
        for fig in plots:
            fig.update_layout(legend=dict(orientation='v', yanchor='top', y=1, xanchor='left', x=1.02))


def addResults(plots: List[go.Figure],
               typ: ResultType,
               data: pd.DataFrame,
               figures: List[Figure],
               resultName: str,
               file: str,  # Only for error messages
               colors: Dict[str, List[str]],
               nColumns: int,
               pfFlatTime: float,
               pscadInitTime: float,
               psseFlatTime: float,
               bases: Union[Tuple[float, float, float], None] = None,
               unitDisplay: str = 'pu') -> None:
    '''
    Add result to plot.
    '''

    assert nColumns > 0

    # --- Minimal edits for PSSE: extract case name and remove metadata row ---
    caseName = None
    if typ == ResultType.RMS_PSSE:
        caseName = data.iloc[0, 0]
        #data = data.iloc[1:].reset_index(drop=True)

    if nColumns > 1:
        plotlyFigure = plots[0]
    else:
        assert len(plots) == len(figures)

    rowPos = 1
    colPos = 1
    fi = -1
    for figure in figures:
        fi += 1

        if nColumns == 1:
            plotlyFigure = plots[fi]
        else:
            rowPos = (fi // nColumns) + 1
            colPos = (fi % nColumns) + 1

        downsampling_method = figure.down_sampling_method
        actualUnit = actualUnitFor(figure.title, bases)
        traces = 0
        for sig in range(1, 4):
            signalKey = typ.name.lower()
            rawSigName: str = getattr(figure, f'{signalKey}_signal_{sig}')

            if typ == ResultType.RMS_PF:
                while rawSigName.startswith('#'):
                    rawSigName = rawSigName[1:]
                splitSigName = rawSigName.split('\\')

                if len(splitSigName) == 2:
                    sigColumn = ('##' + splitSigName[0], splitSigName[1])
                else:
                    sigColumn = rawSigName
            elif typ == ResultType.RMS_PSSE: 
                sigColumn = rawSigName.strip()
            else:
                sigColumn = rawSigName

            # --- minimal: add casename to displayName for PSSE only ---
            if typ == ResultType.RMS_PSSE and caseName is not None:
                #displayName = f'{resultName}:{caseName}:{rawSigName.split(" ")[0]}'
                displayName = f'{resultName}:{rawSigName.split(" ")[0]}'
            else:
                displayName = f'{resultName}:{rawSigName.split(" ")[0]}'

            if typ == ResultType.EMT_PSCAD:
                timeColName = 'time'
                timeoffset = pscadInitTime 
            elif typ == ResultType.RMS_PF:
                timeColName = data.columns[0]
                timeoffset = pfFlatTime
            elif typ == ResultType.RMS_PSSE:
                timeColName = data.columns[0]
                timeoffset = psseFlatTime
               
            if sigColumn in data.columns:
                x_value = data[timeColName].astype(float) - timeoffset
                y_value = data[sigColumn].astype(float)
                if downsampling_method == DownSamplingMethod.GRADIENT:
                    x_value, y_value = sampling_functions.downsample_based_on_gradient(
                        x_value, y_value, figure.gradient_threshold)
                elif downsampling_method == DownSamplingMethod.AMOUNT:
                    x_value, y_value = sampling_functions.down_sample(x_value, y_value)

                add_scatterplot_for_result(colPos, colors, displayName, nColumns, plotlyFigure, resultName,
                                           rowPos, traces, x_value, y_value, actualUnit, unitDisplay)

                traces += 1
            elif sigColumn != '':
                print(f'Signal "{rawSigName}" not recognized in resultfile: {file}')
                add_scatterplot_for_result(colPos, colors, f'{displayName} (Unknown)', nColumns, plotlyFigure,
                                           resultName, rowPos, traces, None, None)
                traces += 1

        update_y_and_x_axis(colPos, figure, nColumns, plotlyFigure, rowPos, actualUnit, unitDisplay)


def update_y_and_x_axis(colPos, figure, nColumns, plotlyFigure, rowPos,
                        actualUnit: Union[Tuple[float, str], None] = None,
                        unitDisplay: str = 'pu'):
    if actualUnit is not None and unitDisplay == 'actual':
        _, unit_label = actualUnit
        units_str = unit_label
    else:
        units_str = figure.units
    if nColumns == 1:
        yaxisTitle = f'[{units_str}]'
    else:
        yaxisTitle = f'{figure.title}[{units_str}]'
    if nColumns == 1:
        plotlyFigure.update_xaxes(  # type: ignore
            title_text='Time[s]',
            hoverformat='.3f',
        )
        plotlyFigure.update_yaxes(  # type: ignore
            title_text=yaxisTitle,
            tickformat='.2f',
            hoverformat='.3f',
        )
    else:
        plotlyFigure.update_xaxes(  # type: ignore
            title_text='Time[s]',
            hoverformat='.3f',
            row=rowPos, col=colPos
        )
        plotlyFigure.update_yaxes(  # type: ignore
            title_text=yaxisTitle,
            hoverformat='.3f',
            tickformat='.2f',
            row=rowPos, col=colPos
        )


def add_scatterplot_for_result(colPos, colors, displayName, nColumns, plotlyFigure, resultName, rowPos, traces, x_value,
                               y_value, actualUnit: Union[Tuple[float, str], None] = None,
                               unitDisplay: str = 'pu'):
    hover_kwargs = {}
    y_plot = y_value  # what goes on the axis

    if actualUnit is not None and y_value is not None:
        factor, unit_label = actualUnit
        y_arr = np.asarray(y_value, dtype=float)
        if unitDisplay == 'actual':
            # Axis shows actual engineering units; pu in customdata
            y_plot = y_arr * factor
            hover_kwargs['customdata'] = y_arr
            hover_kwargs['hovertemplate'] = (
                f'Time: %{{x:.3f}}s<br>%{{y:.3f}} {unit_label}<br>%{{customdata:.3f}} pu<extra>{displayName}</extra>'
            )
        else:
            # Axis shows pu (default); actual units in customdata
            hover_kwargs['customdata'] = y_arr * factor
            hover_kwargs['hovertemplate'] = (
                f'Time: %{{x:.3f}}s<br>%{{y:.3f}} pu<br>%{{customdata:.3f}} {unit_label}<extra>{displayName}</extra>'
            )

    if nColumns == 1:
        plotlyFigure.add_trace(  # type: ignore
            go.Scatter(
                x=x_value,
                y=y_plot,
                line_color=colors[resultName][traces],
                name=displayName,
                legendgroup=displayName,
                showlegend=True,
                **hover_kwargs,
            )
        )
    else:
        plotlyFigure.add_trace(  # type: ignore
            go.Scatter(
                x=x_value,
                y=y_plot,
                line_color=colors[resultName][traces],
                name=displayName,
                legendgroup=resultName,
                showlegend=True,
                **hover_kwargs,
            ),
            row=rowPos, col=colPos
        )

def _nice_dtick(span: float, target_ticks: int = 5, floor: float = 0.01) -> float:
    '''
    Picks a "nice" (1/2/2.5/5x10^n) tick interval for the given span, never finer
    than floor. Used so axis tick labels never need more than 2 decimal places
    to be distinguishable from each other.
    '''
    import numpy as np
    if span <= 0:
        return floor
    raw = span / target_ticks
    magnitude = 10 ** np.floor(np.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        candidate = m * magnitude
        if candidate >= raw:
            return max(candidate, floor)
    return max(raw, floor)


#*** New function to adjust the scale of the y axis based on the results, and not necessarily zoom in
def update_yaxis_for_significance(plotly_figure, threshold=1e-3, margin=50):
    """
    For a plotly Figure (including subplots), sets tight y-axis range per subplot if
    all traces in that subplot have low variation. Applies regardless of how many
    traces share the subplot, including a single trace. Also caps every axis to a
    minimum tick spacing of 0.01 with 2-decimal tick labels, so the axis never
    displays differences finer than the 2nd decimal.
    """
    import numpy as np
    from collections import defaultdict

    # Gather y values per yaxis (subplot)
    axis_to_ys = defaultdict(list)

    for trace in plotly_figure.data:
        # Each trace may specify a 'yaxis' like "y", "y2", etc. Traces added
        # without an explicit row/col (single standalone figures) report
        # yaxis=None rather than "y", so fall back explicitly.
        if hasattr(trace, "y") and trace.y is not None:
            y = np.array(trace.y)
            y = y[~np.isnan(y)]
            if y.size > 0:
                axis_name = getattr(trace, "yaxis", "y") or "y"
                axis_to_ys[axis_name].append(y)

    # For each axis, decide if a range update is needed
    for axis_name, y_datas in axis_to_ys.items():
        global_min = min(y.min() for y in y_datas)
        global_max = max(y.max() for y in y_datas)
        diff = global_max - global_min

        axis_update = dict(tickformat='.2f')

        if diff < threshold:
            # Widen by margin x span, but never narrower than 2x threshold: a
            # "flat" trace is rarely bit-identical (floating point noise can
            # leave a span of 1e-10 or smaller), and margin x span of a
            # near-zero span is still near zero, which produced a microscopic
            # range that no tick could land inside.
            mid = (global_max + global_min) / 2.0
            half_width = max(margin * diff / 2.0, threshold)
            lo = mid - half_width
            hi = mid + half_width
            axis_update['range'] = [lo, hi]
            dtick = _nice_dtick(hi - lo)
            tick_anchor = lo
        else:
            dtick = _nice_dtick(diff)
            tick_anchor = global_min

        # tickmode must be 'linear' for dtick to actually be honored (otherwise
        # Plotly's 'auto' mode silently ignores it, which is what was making
        # tick marks vanish on flat/near-flat plots); tick0 anchors the ticks
        # to round multiples of dtick instead of an arbitrary data value.
        axis_update['tickmode'] = 'linear'
        axis_update['dtick'] = dtick
        axis_update['tick0'] = float(np.floor(tick_anchor / dtick) * dtick)

        layout_axis = "yaxis" if axis_name == "y" else f"yaxis{axis_name[1:]}"
        if hasattr(plotly_figure.layout, layout_axis):
            getattr(plotly_figure.layout, layout_axis).update(**axis_update)
        else:
            plotly_figure.update_layout({layout_axis: axis_update})

def drawPlot(rank: int,
             resultDict: Dict[int, List[Result]],
             figureDict: Dict[int, List[Figure]],
             caseDict: Dict[int, str],
             colorMap: Dict[str, List[str]],
             cursorDict: List[Cursor],
             config: ReadConfig,
             pdfDataDict: Dict[int, Tuple[List[Figure], List[go.Figure], str]] = None,
             multimachineEnable: bool = False,
             bases: Union[Tuple[float, float, float], None] = None,
             genBases: Union[Dict[int, Tuple[float, float, float]], None] = None):
    '''
    Draws plots for html and static image export.

    PDF export is not done here: if config.genPDF, the figures for this rank
    are stored in pdfDataDict for the main thread to render afterwards, since
    Kaleido/Chrome does not reliably run from worker threads.

    If multimachineEnable, a separate generator-comparison section (active
    power, reactive power, terminal voltage, terminal current; one trace per
    generator) is built and rendered after the regular figureSetup.csv plots,
    with its own heading/title and its own legend.
    '''

    print(f'Drawing plot for rank {rank}.')

    resultList = resultDict.get(rank, [])
    rankList = list(resultDict.keys())
    rankList.sort()
    figureList = figureDict[rank]
    ranksCursor = [i for i in cursorDict if i.id == rank]

    if resultList == [] or figureList == []:
        print(f"  Skipping rank {rank}: no results or no figure definitions!")
        return

    genFigureList = buildGeneratorFigureMarkers() if multimachineEnable else []

    figurePath = join(config.resultsDir, str(rank))

    htmlPlots: List[go.Figure] = list()
    imagePlots: List[go.Figure] = list()
    pdfPlots: List[go.Figure] = list()
    htmlPlotsGen: List[go.Figure] = list()
    imagePlotsGen: List[go.Figure] = list()
    pdfPlotsGen: List[go.Figure] = list()
    htmlPlotsCursors: List[go.Figure] = list()
    imagePlotsCursors: List[go.Figure] = list()

    setupPlotLayout(caseDict, config, figureList, htmlPlots, imagePlots, pdfPlots, rank)
    if genFigureList:
        setupPlotLayout(caseDict, config, genFigureList, htmlPlotsGen, imagePlotsGen, pdfPlotsGen, rank)
    if len(ranksCursor) > 0:
        setupPlotLayoutCursors(config, ranksCursor, htmlPlotsCursors, imagePlotsCursors)
    for result in resultList:
        if result.typ == ResultType.RMS_PF:
            resultData: pd.DataFrame = pd.read_csv(result.fullpath, sep=';', decimal=',', header=[0, 1])  # type: ignore
        elif result.typ == ResultType.RMS_PSSE:
            resultData: pd.DataFrame = pd.read_csv(result.fullpath, sep=';', decimal=',', skiprows=1, header=0)
        elif result.typ == ResultType.EMT_PSCAD:
            resultData = loadEMT(result.fullpath)
        else:
            continue

        # Build traces for each enabled output type, sharing the same resultData.
        # Group plots that share the same column count to avoid calling addResults
        # more than once when HTML/image/PDF column counts happen to match.
        output_groups: Dict[int, List[List[go.Figure]]] = {}
        if config.genHTML:
            output_groups.setdefault(config.htmlColumns, []).append(htmlPlots)
        if config.genImage:
            output_groups.setdefault(config.imageColumns, []).append(imagePlots)
        if config.genPDF:
            output_groups.setdefault(config.pdfColumns, []).append(pdfPlots)

        for columns, plot_lists in output_groups.items():
            # Build traces once for this column count, then copy to any additional
            # plot lists that share the same column layout.
            addResults(plot_lists[0], result.typ, resultData, figureList, result.shorthand, result.fullpath, colorMap,
                       columns, config.pfFlatTime, config.pscadInitTime, config.psseFlatTime, bases, config.unitDisplay)
            for extra in plot_lists[1:]:
                for src, dst in zip(plot_lists[0], extra):
                    for trace in src.data:
                        dst.add_trace(trace)

        if genFigureList and result.typ == ResultType.RMS_PSSE:
            gen_groups: Dict[int, List[List[go.Figure]]] = {}
            if config.genHTML:
                gen_groups.setdefault(config.htmlColumns, []).append(htmlPlotsGen)
            if config.genImage:
                gen_groups.setdefault(config.imageColumns, []).append(imagePlotsGen)
            if config.genPDF:
                gen_groups.setdefault(config.pdfColumns, []).append(pdfPlotsGen)

            for columns, plot_lists in gen_groups.items():
                addGeneratorComparisonResults(plot_lists[0], resultData, columns, config.psseFlatTime,
                                             config.unitDisplay, genBases)
                for extra in plot_lists[1:]:
                    for src, dst in zip(plot_lists[0], extra):
                        for trace in src.data:
                            dst.add_trace(trace)

    # Adjust the y-scaling
    threshold = 0.01
    for fig in imagePlots + imagePlotsGen:
        update_yaxis_for_significance(fig, threshold=threshold)

    if config.genHTML:
        addCursors(htmlPlotsCursors, resultList, cursorDict, config.pfFlatTime, config.pscadInitTime, config.psseFlatTime,
                   rank, config.htmlCursorColumns)
        for fig in htmlPlots + htmlPlotsGen:
            update_yaxis_for_significance(fig, threshold=threshold)

        create_html(htmlPlots, htmlPlotsGen, htmlPlotsCursors, figurePath, caseDict[rank] if caseDict is not None else "", rank, config, rankList)
        print(f'Exported plot for rank {rank} to {figurePath}.html')

    if config.genImage:
        # Cursor plots are not currently supported for image export and commented out
        # addCursors(imagePlotsCursors, resultList, cursorDict, config.pfFlatTIme, config.pscadInitTime,
        #           rank, config.imageCursorColumns)
        create_image_plots(config.imageColumns, config, figureList, figurePath, imagePlots)
        if imagePlotsGen:
            create_image_plots(config.imageColumns, config, genFigureList, f'{figurePath}_generators', imagePlotsGen)
        # create_cursor_plots(config.htmlCursorColumns, config, figurePath, imagePlotsCursors, ranksCursor)
        print(f'Exported plot for rank {rank} to {figurePath}.{config.imageFormat}')

    if config.genPDF:
        for fig in pdfPlots + pdfPlotsGen:
            update_yaxis_for_significance(fig, threshold=threshold)

        pdfDataDict[rank] = (figureList, pdfPlots, genFigureList, pdfPlotsGen, caseDict[rank] if caseDict is not None else "")

    print(f'Plot for rank {rank} done.')


def _kaleido_chrome_pids() -> Set[int]:
    '''
    Returns PIDs of Chrome processes launched from Kaleido's managed install,
    so we never touch the user's own browser processes.
    '''
    pids: Set[int] = set()
    for proc in psutil.process_iter(['pid', 'name', 'exe']):
        try:
            name = (proc.info['name'] or '').lower()
            exe = (proc.info['exe'] or '').lower()
            if 'chrome' in name and 'choreographer' in exe:
                pids.add(proc.info['pid'])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def _kill_pid_tree(pid: int) -> None:
    try:
        proc = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    try:
        children = proc.children(recursive=True)
    except psutil.NoSuchProcess:
        children = []
    for child in children:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    try:
        proc.kill()
    except psutil.NoSuchProcess:
        pass


def write_image_safe(fig: go.Figure, *args, retries: int = 2, **kwargs) -> None:
    '''
    Wraps fig.write_image with a lock, retries, and leaked-process cleanup.

    Kaleido spawns a Chrome subprocess per export call; when several threads do this
    concurrently, Chrome's subprocess can intermittently fail to close cleanly,
    raise a RuntimeError and/or leave orphaned child processes behind. Serializing
    exports, retrying and force-killing any new Chrome processes still alive
    afterwards works around this.
    '''
    for attempt in range(retries + 1):
        # Snapshot pids only on the first attempt; on retries we still want to
        # catch newly-spawned processes but the original snapshot is still valid.
        if attempt == 0:
            before = _kaleido_chrome_pids()
        error: Union[RuntimeError, None] = None
        try:
            with kaleidoLock:
                fig.write_image(*args, **kwargs)
        except RuntimeError as e:
            error = e

        for pid in _kaleido_chrome_pids() - before:
            _kill_pid_tree(pid)

        if error is None:
            return
        if attempt == retries:
            raise error
        print(f'  write_image failed ({error}), retrying ({attempt + 1}/{retries})...')


def create_image_plots(columnNr, config, figureList, figurePath, imagePlots):
    if columnNr == 1:
        # Combine all figures into a single plot, same as for nColumns > 1 but no grid needed
        combined_plot = make_subplots(rows=len(imagePlots), cols=1,
                                      subplot_titles=[fig.layout.title.text for fig in imagePlots])

        for i, plot in enumerate(imagePlots):
            for trace in plot['data']:  # Add each trace to the combined plot
                combined_plot.add_trace(trace, row=i + 1, col=1)

            # Copy over the x and y axis titles from the original plot
            combined_plot.update_xaxes(title_text=plot.layout.xaxis.title.text, row=i + 1, col=1)
            combined_plot.update_yaxes(title_text=plot.layout.yaxis.title.text, row=i + 1, col=1)

        # Explicitly set the width and height in the layout
        combined_plot.update_layout(
            height=500 * len(imagePlots),  # Height adjusted based on number of plots
            width=2000,  # Set the desired width here, adjust as needed
            showlegend=True,
        )

        # Save the combined plot as a single image
        write_image_safe(combined_plot, f'{figurePath}.{config.imageFormat}', height=500 * len(imagePlots), width=2000)

    else:
        # Combine all figures into a grid when nColumns > 1
        imagePlots[0].update_layout(
            height=500 * ceil(len(figureList) / columnNr),
            width=500 * config.imageColumns,  # Adjust width based on column number
            showlegend=True,
        )
        write_image_safe(imagePlots[0], f'{figurePath}.{config.imageFormat}', height=500 * ceil(len(figureList) / columnNr),
                         width=500 * config.imageColumns)  # type: ignore


def create_pdf_report(columnNr, figureList, figurePath, pdfPlots, title, rank, config: ReadConfig,
                      section: str = None):
    '''
    Combine all figures into a single, structured PDF report for the rank.
    section, if given (e.g. GENERATOR_SECTION_TITLE), is appended to the page
    title so a multimachine generator-comparison page reads distinctly from
    the main per-rank page.
    '''
    report_title = f'Rank {rank}: {title}' if title else f'Rank {rank}'
    if section:
        report_title += f' — {section}'

    n_rows = len(pdfPlots) if columnNr == 1 else ceil(len(figureList) / columnNr)
    page_h = round(config.pdfRowHeight * config.pdfScale) * n_rows
    page_w = config.pdfPageWidth

    if columnNr == 1:
        combined_plot = make_subplots(rows=len(pdfPlots), cols=1,
                                      subplot_titles=[fig.layout.title.text for fig in pdfPlots])
        for i, plot in enumerate(pdfPlots):
            for trace in plot['data']:
                combined_plot.add_trace(trace, row=i + 1, col=1)
            combined_plot.update_xaxes(title_text=plot.layout.xaxis.title.text, row=i + 1, col=1)
            combined_plot.update_yaxes(title_text=plot.layout.yaxis.title.text, row=i + 1, col=1)
        combined_plot.update_layout(title_text=report_title, height=page_h, width=page_w, showlegend=True)
        write_image_safe(combined_plot, f'{figurePath}.pdf', height=page_h, width=page_w, scale=config.pdfScale)

    else:
        pdfPlots[0].update_layout(title_text=report_title, height=page_h, width=page_w, showlegend=True)
        write_image_safe(pdfPlots[0], f'{figurePath}.pdf', height=page_h, width=page_w, scale=config.pdfScale)


def create_cursor_plots(columnNr, config, figurePath, imagePlotsCursors, ranksCursor):
    # Handle the cursor plots (which are tables)
    if len(ranksCursor) > 0:
        cursor_path = figurePath + "_cursor"
        if columnNr == 1:
            # Create a combined plot for tables using the 'table' spec type
            combined_cursor_plot = make_subplots(rows=len(imagePlotsCursors), cols=1,
                                                 specs=[[{"type": "table"}]] * len(imagePlotsCursors),
                                                 # 'table' type for each subplot
                                                 subplot_titles=[fig.layout.title.text for fig in imagePlotsCursors])
            for i, cursor_plot in enumerate(imagePlotsCursors):
                for trace in cursor_plot['data']:  # Add each trace (table) to the combined cursor plot
                    combined_cursor_plot.add_trace(trace, row=i + 1, col=1)

            # Explicitly set width and height in the layout for table plots
            combined_cursor_plot.update_layout(
                height=500 * len(imagePlotsCursors),
                width=600,  # Set the desired width for tables
                showlegend=False,
            )

            # Save the combined table plot as a single image
            write_image_safe(combined_cursor_plot, f'{cursor_path}.{config.imageFormat}', height=500 * len(imagePlotsCursors),
                             width=600)
        else:
            imagePlotsCursors[0].update_layout(
                height=500 * ceil(len(ranksCursor) / columnNr),
                width=500 * config.imageColumns,  # Adjust width for multiple columns
                showlegend=False,
            )
            write_image_safe(imagePlotsCursors[0], f'{cursor_path}.{config.imageFormat}',
                             height=500 * ceil(len(ranksCursor) / columnNr),
                             width=500 * config.imageColumns)


def setupPlotLayout(caseDict, config, figureList, htmlPlots, imagePlots, pdfPlots, rank):
    lst: List[Tuple[int, List[go.Figure]]] = []
    if config.genHTML:
        lst.append((config.htmlColumns, htmlPlots))
    if config.genImage:
        lst.append((config.imageColumns, imagePlots))
    if config.genPDF:
        lst.append((config.pdfColumns, pdfPlots))

    for columnNr, plotList in lst:
        if columnNr == 1:
            for fig in figureList:
                # Create a direct Figure instead of subplots when there's only 1 column
                plotList.append(go.Figure())  # Normal figure, no subplots
                plotList[-1].update_layout(
                    title=fig.title,  # Add the figure title directly
                    height=500,  # Set height for the plot
                    legend=dict(
                        orientation="h",
                        yanchor="top",
                        y=1.22,
                        xanchor="left",
                        x=0.12,
                    )
                )
        elif columnNr > 1:
            plotList.append(make_subplots(rows=ceil(len(figureList) / columnNr), cols=columnNr,
                                          subplot_titles=[fig.title for fig in figureList] if plotList is pdfPlots else None))
            plotList[-1].update_layout(height=500 * ceil(len(figureList) / columnNr))  # type: ignore
            if plotList == imagePlots and caseDict is not None:
                plotList[-1].update_layout(title_text=caseDict[rank])  # type: ignore


def create_css(resultsDir):

    css_path = join(resultsDir, "mtb.css")
    
    css_content = r'''body {
  font-family: Arial, Helvetica, sans-serif;
}
		
.navbar {
  overflow: hidden;
  background-color: #028B76;
  font-family: Arial, Helvetica, sans-serif;
}

.navbar {
  overflow: hidden;
  background-color: #028B76;
  font-family: Arial, Helvetica, sans-serif;
}

.navbar a {
  float: left;
  font-size: 16px;
  color: white;
  text-align: center;
  padding: 14px 16px;
  text-decoration: none;
}

.dropdown {
  float: left;
  overflow: hidden;
}

.dropdown .dropbtn {
  font-size: 16px;  
  border: none;
  outline: none;
  color: white;
  padding: 14px 16px;
  background-color: inherit;
  font-family: inherit;
  margin: 0;
}

.navbar a:hover, .dropdown:hover .dropbtn {
  background-color: #ddd;
  color: black;
}

.dropdown-content {
  display: none;
  position: absolute;
  background-color: #f9f9f9;
  min-width: 160px;
  box-shadow: 0px 8px 16px 0px rgba(0,0,0,0.2);
  z-index: 1;
}

.dropdown-content a {
  float: none;
  color: black;
  padding: 12px 16px;
  text-decoration: none;
  display: block;
  text-align: left;
}

.dropdown-content a:hover {
  background-color: #ddd;
}

.dropdown:hover .dropdown-content {
  display: block;'''
    
    with open(f'{css_path}', 'w') as file:
        file.write(css_content)        
        
        
def create_html(plots: List[go.Figure], gen_plots: List[go.Figure], cursor_plots: List[go.Figure], path: str, title: str,
                rank: int, config: ReadConfig, rankList) -> None:

    source_list = '<div style="text-align: left; margin-top: 1px;">'
    source_list += '<h4>Source data:</h4>'
    for group in config.simDataDirs:
        source_list += f'<p>{group[0]} = {group[1]}</p>'

    source_list += '</div>'

    html_content = create_html_plots(config.htmlColumns, plots, title, rank)
    if gen_plots:
        html_content += (
            f'<h2 style="margin-top:48px;padding-top:20px;border-top:3px solid #028B76;">{GENERATOR_SECTION_TITLE}</h2>'
        )
        html_content += render_plot_divs(gen_plots)
    html_content_cursors = create_html_plots(config.htmlCursorColumns, cursor_plots, "Relevant signal metrics", rank) if len(
        cursor_plots) > 0 else ""
    
    # Create Dropdown Content for the Navbar
    idx = 0
    dropdown_content = ''
    while idx < len(rankList):
        dropdown_content += f'<a href="{rankList[idx]}.html">Rank {rankList[idx]}</a>\n'
        idx += 5
    
    # Determine the Previous and Next Rank html page for the Navbar
    idx = rankList.index(rank)
    rankPrev = rankList[idx-1]
    rankNext = rankList[idx+1 if idx+1 < len(rankList) else 0]
    
    full_html_content = f'''<html>
  <head>
    <meta name="viewport" content="width=device-width, initial-scale=1">
	<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/4.7.0/css/font-awesome.min.css">
    <link rel="stylesheet" href="mtb.css"
  </head>
  <body>
	<div class="navbar">
	  <a href="{rankPrev}.html" > &laquo; Previous Rank</a>
	  <a href="{rankNext}.html" > Next Rank &raquo;</a>
	  <div class="dropdown">
		<button class="dropbtn">More Ranks
		  <i class="fa fa-caret-down"></i>
		</button>
		<div class="dropdown-content">
          {dropdown_content}
		</div>
	  </div> 
	</div>
    <script>
        function showHelp() {{
        alert("Use Alt+PageUp to go to the previous rank\\nAnd Alt+PageDown to go to the next rank");
        }}
        document
            .addEventListener("keydown",
                function (event) {{
                    if (event.altKey && event.key === "PageUp") {{
                        event.preventDefault();
                        window.location.href = "{rankPrev}.html";
                    }} else if (event.altKey && event.key === "PageDown") {{
                        event.preventDefault();
                        window.location.href = "{rankNext}.html";
                    }} else if (event.altKey && event.key === "h") {{
                        event.preventDefault();
                        showHelp();
                    }}
                }});
    </script>
    {html_content}
    {html_content_cursors}
    {source_list}
    <p><center><a href="https://github.com/Energinet-AIG/MTB" target="_blank">Generated with Energinets Model Testbench</a></center></p>
  </body>
</html>'''

    with open(f'{path}.html', 'w') as file:
        file.write(full_html_content)


def render_plot_divs(plots) -> str:
    html_content = ''
    for p in plots:
        plot_title: str = p['layout']['title']['text']  # type: ignore
        html_content += f'<div id="{plot_title}">' + p.to_html(full_html=False,
                                                               include_plotlyjs='cdn') + '</div>'  # type: ignore
    return html_content


def create_html_plots(columns, plots, title, rank):
    if columns == 1:
        figur_links = '<div style="text-align: left; margin-top: 1px;">'
        figur_links += '<h4>Figures:</h4>'
        for p in plots:
            plot_title: str = p['layout']['title']['text']  # type: ignore
            figur_links += f'<a href="#{plot_title}">{plot_title}</a>&emsp;'

        figur_links += '</div>'
    else:
        figur_links = ''
    html_content = f'<h1>Rank {rank}: {title}</h1>'
    html_content += figur_links
    html_content += render_plot_divs(plots)
    return html_content


def _readCasegroupSettings(casesheetPath: str) -> tuple:
    '''Returns (casegroup, run_custom_cases) from the Settings sheet.'''
    try:
        df = pd.read_excel(casesheetPath, sheet_name='Settings', header=None)  # type: ignore
        df.set_index(0, inplace=True)  # type: ignore
        inputs = df.iloc[1:, 0]
        casegroup = str(inputs.get('Casegroup', 'RfG'))
        run_custom = bool(inputs.get('Run custom cases', False))
        return casegroup, run_custom
    except Exception:
        return 'RfG', False


def readCasesheet(casesheetPath: str) -> Dict[int, str]:
    '''
    Reads case names from the casesheet, mirroring case_setup.py logic:
    - reads only the "{Casegroup} cases" sheet (e.g. "RfG cases", "ION cases")
    - additionally reads "Custom cases" if Run_custom_cases=True and Casegroup != Custom
    '''
    if not casesheetPath:
        return None
    if not os.path.isfile(casesheetPath):
        print(f'Casesheet not found at {casesheetPath}.')
        return defaultdict(lambda: 'Unknown case')

    casegroup, run_custom_cases = _readCasegroupSettings(casesheetPath)
    sheets_to_read = [casegroup]
    if run_custom_cases and casegroup != 'Custom':
        sheets_to_read.append('Custom')

    cases: List[Case] = list()
    for sheet in sheets_to_read:
        try:
            dfc = pd.read_excel(casesheetPath, sheet_name=f'{sheet} cases', header=1)  # type: ignore
            for _, case in dfc.iterrows():  # type: ignore
                cases.append(Case(case))  # type: ignore
        except ValueError:
            print(f'Warning: sheet "{sheet} cases" not found in casesheet.')

    caseDict: Dict[int, str] = defaultdict(lambda: 'Unknown case')
    for case in cases:
        caseDict[case.rank] = case.Name
    return caseDict


def readMultimachineEnable(casesheetPath: str) -> bool:
    '''
    Reads the global 'Multimachine Enable' toggle from the casesheet's Settings sheet
    (same flag PSSE_code/case_setup.py uses to build the generator list).
    '''
    if not casesheetPath:
        return False
    try:
        df = pd.read_excel(casesheetPath, sheet_name='Settings', header=None)  # type: ignore
    except FileNotFoundError:
        print(f'Casesheet not found at {casesheetPath}.')
        return False

    df.set_index(0, inplace=True)  # type: ignore
    inputs = df.iloc[1:, 0]
    try:
        return bool(inputs['Multimachine Enable'])
    except KeyError:
        return False


def readPlantBases(casesheetPath: str) -> Union[Tuple[float, float, float], None]:
    '''
    Reads the plant's power (Pn, MW) and voltage (Un, kV) bases from the
    casesheet's Settings sheet, and derives the current base (kA) the same way
    PSSE_code/setup.py's PSSESequenceData does (Ibase = Pn / (sqrt(3) x Un)).
    Used to show actual-unit values (MW/MVAr/kV/kA) alongside per-unit ones.
    Returns None if the casesheet or fields aren't available.
    '''
    if not casesheetPath:
        return None
    try:
        df = pd.read_excel(casesheetPath, sheet_name='Settings', header=None)  # type: ignore
    except FileNotFoundError:
        return None

    df.set_index(0, inplace=True)  # type: ignore
    inputs = df.iloc[1:, 0]
    try:
        pn = float(inputs['Pn'])
        un = float(inputs['Un'])
    except (KeyError, ValueError):
        return None

    ibase = pn / (np.sqrt(3) * un)
    return pn, un, ibase


# Maps a figure's title (figureSetup.csv) to the kind of actual-unit base it
# needs and the unit label to show. Quantities without a clean single shared
# base across all their traces (frequency, already in Hz; per-generator
# multimachine plots, which can have different MBASE per machine) are omitted
# on purpose.
FIGURE_ACTUAL_UNITS: Dict[str, Tuple[str, str]] = {
    'Vpp': ('voltage', 'kV'),
    'Vpg': ('voltage', 'kV'),
    'Vseq': ('voltage', 'kV'),
    'Itotal': ('current', 'kA'),
    'Iactive': ('current', 'kA'),
    'Ireactive': ('current', 'kA'),
    'Ppoc': ('power', 'MW'),
    'Qpoc': ('power', 'MVAr'),
}


def actualUnitFor(figureTitle: str, bases: Union[Tuple[float, float, float], None]) -> Union[Tuple[float, str], None]:
    '''
    Returns (conversion_factor, unit_label) to convert a pu value for the given
    figure into its actual-unit equivalent, or None if not applicable/available.
    '''
    if bases is None:
        return None
    kind = FIGURE_ACTUAL_UNITS.get(figureTitle)
    if kind is None:
        return None
    pn, un, ibase = bases
    base_kind, unit_label = kind
    factor = {'voltage': un, 'current': ibase, 'power': pn}[base_kind]
    return factor, unit_label


def filterMultimachineResults(resultDict: Dict[int, List[Result]], multimachineEnable: bool) -> Dict[int, List[Result]]:
    '''
    The multimachine model is only implemented in PSSE: PowerFactory and PSCAD have
    no comparable multimachine results. When multimachine is enabled, drop any
    RMS_PF/EMT_PSCAD results so only PSSE results get plotted.
    '''
    if not multimachineEnable:
        return resultDict

    filtered: Dict[int, List[Result]] = dict()
    for rank, results in resultDict.items():
        psseResults = [r for r in results if r.typ == ResultType.RMS_PSSE]
        dropped = len(results) - len(psseResults)
        if dropped > 0:
            print(f'  Rank {rank}: multimachine enabled, excluding {dropped} non-PSSE result(s).')
        if psseResults:
            filtered[rank] = psseResults
        else:
            print(f'  Skipping rank {rank}: multimachine enabled but no PSSE results found.')
    return filtered


def create_cover_page(config: ReadConfig, caseDict, pageNumbers: Dict[int, int], outputPath: str) -> None:
    '''
    Builds the report's front page: title, generation info, source data and a
    table of contents mapping each rank to its case title and page number.
    '''
    header_lines = [
        '<b>Model Testbench (MTB) Simulation Report</b>',
        f'Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
        '',
        '<b>Source data:</b>',
    ]
    for name, path in config.simDataDirs:
        if path:
            header_lines.append(f'{name} = {path}')

    ranks = sorted(pageNumbers.keys())
    rankCol = [str(rank) for rank in ranks]
    caseCol = [caseDict[rank] if caseDict is not None else '' for rank in ranks]
    pageCol = [str(pageNumbers[rank]) for rank in ranks]

    fig = go.Figure(data=[go.Table(
        columnwidth=[60, 600, 60],
        header=dict(values=['Rank', 'Case', 'Page'], align='left',
                    fill_color='#028B76', font=dict(color='white', size=13)),
        cells=dict(values=[rankCol, caseCol, pageCol], align='left', height=24),
    )])

    height = 260 + 24 * (len(ranks) + 1)
    fig.update_layout(
        title=dict(text='<br>'.join(header_lines), x=0.02, xanchor='left', y=0.98, yanchor='top'),
        height=height,
        width=config.pdfPageWidth,
        margin=dict(t=200, l=20, r=20, b=20),
    )

    write_image_safe(fig, outputPath, height=height, width=config.pdfPageWidth, scale=config.pdfScale)


def merge_pdf_report(config: ReadConfig, rankList: List[int], caseDict) -> None:
    '''
    Merges all per-rank PDF pages plus a generated cover page into a single
    structured report PDF, then removes the temporary per-rank pages.
    '''
    pdfTmpDir = join(config.resultsDir, PDF_PAGES_DIRNAME)

    pageNumbers: Dict[int, int] = dict()
    pagePaths: List[str] = list()
    page = 2  # page 1 is the cover page
    for rank in rankList:
        pagePath = join(pdfTmpDir, f'{rank}.pdf')
        if exists(pagePath):
            pageNumbers[rank] = page
            pagePaths.append(pagePath)
            page += 1

            # Generator-comparison page, if this rank has one, immediately
            # follows the main page (not given its own TOC entry).
            genPagePath = join(pdfTmpDir, f'{rank}_generators.pdf')
            if exists(genPagePath):
                pagePaths.append(genPagePath)
                page += 1

    coverPath = join(pdfTmpDir, 'cover.pdf')
    create_cover_page(config, caseDict, pageNumbers, coverPath)

    writer = PdfWriter()
    writer.append(coverPath)
    for pagePath in pagePaths:
        writer.append(pagePath)

    reportPath = join(config.resultsDir, 'report.pdf')
    try:
        with open(reportPath, 'wb') as f:
            writer.write(f)
    except PermissionError:
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        reportPath = join(config.resultsDir, f'report_{ts}.pdf')
        with open(reportPath, 'wb') as f:
            writer.write(f)
        print(f'report.pdf is open in another program — saved as {reportPath}')
    writer.close()

    shutil.rmtree(pdfTmpDir)
    print(f'Generated combined PDF report at {reportPath}')


def main(config_path: str = None) -> None:
    config = ReadConfig(config_path)

    print('Starting plotter main thread')

    # Output config
    print('Configuration:')
    for setting in config.__dict__:
        print(f'\t{setting}: {config.__dict__[setting]}')

    print()

    if config.genImage or config.genPDF:
        print('Ensuring Chrome is available for image/PDF export...')
        kaleido.get_chrome_sync()

    resultDict = mapResultFiles(config)
    figureDict = readFigureSetup('Plotter_code/figureSetup.csv')
    cursorDict = readCursorSetup('Plotter_code/cursorSetup.csv')

    # Prefer plotter_metadata.json from the PSSE results folder; fall back to
    # reading the Excel casesheet directly so older result sets still work.
    meta: PlotterMeta | None = None
    for dir_name, dir_path in config.simDataDirs:
        if dir_name == 'psseresults' and dir_path:
            meta = PlotterMeta.load(dir_path)
            if meta is not None:
                print(f'Loaded plotter metadata from {dir_path}')
            break

    if meta is not None:
        caseDict = defaultdict(lambda: 'Unknown case', meta.cases)
        multimachineEnable = meta.multimachine_enable
        bases = meta.plant_bases()
        genBases = meta.generator_bases()
        set_svg_indices(meta.svg_indices())      # CTUIL CHANGE 13 (NEW): tell the plot code which generators are SVGs
    else:
        caseDict = readCasesheet(config.optionalCasesheet)
        multimachineEnable = readMultimachineEnable(config.optionalCasesheet)
        bases = readPlantBases(config.optionalCasesheet)
        genBases = None
        if bases is None:
            print('Could not read Pn/Un from the casesheet: actual-unit hover values will be unavailable.')

    if multimachineEnable:
        print('Multimachine Enable is True: only PSSE results will be plotted (no PowerFactory/PSCAD comparison).')
    resultDict = filterMultimachineResults(resultDict, multimachineEnable)

    colorSchemeMap = colorMap(resultDict)
    
    if not exists(config.resultsDir):
        makedirs(config.resultsDir)

    create_css(config.resultsDir)

    pdfTmpDir = join(config.resultsDir, PDF_PAGES_DIRNAME)
    if config.genPDF:
        if not exists(pdfTmpDir):
            makedirs(pdfTmpDir)

    pdfDataDict: Dict[int, Tuple[List[Figure], List[go.Figure], List[Figure], List[go.Figure], str]] = dict()

    threads: List[Thread] = list()
    for rank in resultDict.keys():
        if config.threads > 1:
            threads.append(Thread(target=drawPlot,
                                args=(rank, resultDict, figureDict, caseDict, colorSchemeMap, cursorDict, config, pdfDataDict, multimachineEnable, bases, genBases)))
        else:
            drawPlot(rank, resultDict, figureDict, caseDict, colorSchemeMap, cursorDict, config, pdfDataDict, multimachineEnable, bases, genBases)

    if threads:
        # Start all threads
        for t in threads:
            t.start()
        # Wait for all threads to finish before exiting
        for t in threads:
            t.join()

    if config.genPDF:
        # PDF rendering runs on the main thread only: Kaleido/Chrome does not
        # reliably handle being invoked concurrently from worker threads.
        for rank, (figureList, pdfPlots, genFigureList, pdfPlotsGen, title) in pdfDataDict.items():
            pdfPagePath = join(pdfTmpDir, str(rank))
            create_pdf_report(config.pdfColumns, figureList, pdfPagePath, pdfPlots, title, rank, config)
            if pdfPlotsGen:
                create_pdf_report(config.pdfColumns, genFigureList, f'{pdfPagePath}_generators', pdfPlotsGen, title, rank, config,
                                  section=GENERATOR_SECTION_TITLE)
            print(f'Exported PDF report page for rank {rank}.')

        merge_pdf_report(config, sorted(resultDict.keys()), caseDict)

    print('Finished plotter main thread')

if __name__ == "__main__":
    main()