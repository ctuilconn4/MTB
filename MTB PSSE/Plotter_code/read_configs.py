from __future__ import annotations

from typing import Dict, List, Optional, Tuple
import csv
from collections import defaultdict
from configparser import ConfigParser
import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, os.pardir))
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

CONFIG_PATH = os.path.join(CURRENT_DIR, "config_plotter.ini")
FIGURE_PATH = os.path.join(CURRENT_DIR, "figureSetup.csv")
CURSOR_PATH = os.path.join(CURRENT_DIR, "cursorSetup.csv")

from Plotter_code.class_plotter import CursorType, DownSamplingMethod, Figure, Cursor

class ReadConfig:
    def __init__(self, config_path: Optional[str] = None) -> None:
        cp = ConfigParser()
        with open(config_path or CONFIG_PATH, encoding="utf-8-sig") as f:
            cp.read_file(f)
        parsedConf = cp['config']
        self.resultsDir = parsedConf['resultsDir']
        self.genHTML = parsedConf.getboolean('genHTML')
        self.genImage = parsedConf.getboolean('genImage')
        self.htmlColumns = parsedConf.getint('htmlColumns')
        assert self.htmlColumns > 0 or not self.genHTML
        self.imageColumns = parsedConf.getint('imageColumns')
        assert self.imageColumns > 0 or not self.genImage
        self.genPDF = parsedConf.getboolean('genPDF')
        self.pdfColumns = parsedConf.getint('pdfColumns')
        assert self.pdfColumns > 0 or not self.genPDF
        self.pdfScale = parsedConf.getint('pdfScale', fallback=2)
        self.pdfRowHeight = parsedConf.getint('pdfRowHeight', fallback=168)
        self.pdfPageWidth = round(595 * self.pdfScale)   # A4 portrait width in px
        self.htmlCursorColumns = parsedConf.getint('htmlCursorColumns')
        assert self.htmlCursorColumns > 0 or not self.genHTML
        self.imageCursorColumns = parsedConf.getint('imageCursorColumns')
        assert self.imageCursorColumns > 0 or not self.genImage
        self.imageFormat = parsedConf['imageFormat']
        self.threads = parsedConf.getint('threads')
        assert self.threads > 0
        self.pfFlatTime = parsedConf.getfloat('pfFlatTime')
        assert self.pfFlatTime >= 0.1
        self.pscadInitTime = parsedConf.getfloat('pscadInitTime')
        assert self.pscadInitTime >= 1.0
        self.psseFlatTime = parsedConf.getfloat('psseFlatTime')
        assert self.psseFlatTime >= 0.1
        self.optionalCasesheet = parsedConf['optionalCasesheet']
        unitDisplay = parsedConf.get('unitDisplay', 'pu').strip().lower()
        assert unitDisplay in ('pu', 'actual'), f"unitDisplay must be 'pu' or 'actual', got '{unitDisplay}'"
        self.unitDisplay: str = unitDisplay
        self.simDataDirs : List[Tuple[str, str]] = list()
        simPaths = cp.items('Simulation data paths')
        for name, path in simPaths:
            self.simDataDirs.append((name, path))


def readFigureSetup(filePath: str) -> Dict[int, List[Figure]]:
    '''
    Read figure setup file.
    '''
    setup: List[Dict[str, str | List[int]]] = list()
    with open(filePath, newline='') as setupFile:
        setupReader = csv.DictReader(setupFile, delimiter=';')
        for row in setupReader:
            row['exclude_in_case'] = list(
                set([int(item.strip()) for item in row.get('exclude_in_case', '').split(',') if item.strip() != '']))
            row['include_in_case'] = list(
                set([int(item.strip()) for item in row.get('include_in_case', '').split(',') if item.strip() != '']))
            setup.append(row)

    figureList: List[Figure] = list()
    for figureStr in setup:
        figureList.append(
            Figure(int(figureStr['figure']),  # type: ignore
                   figureStr['title'],  # type: ignore
                   figureStr['units'],  # type: ignore
                   figureStr['emt_pscad_signal_1'],  # type: ignore
                   figureStr['emt_pscad_signal_2'],  # type: ignore
                   figureStr['emt_pscad_signal_3'],  # type: ignore
                   figureStr['rms_pf_signal_1'],  # type: ignore
                   figureStr['rms_pf_signal_2'],  # type: ignore
                   figureStr['rms_pf_signal_3'],  # type: ignore
                   figureStr['rms_psse_signal_1'],  # type: ignore
                   figureStr['rms_psse_signal_2'],  # type: ignore
                   figureStr['rms_psse_signal_3'],  # type: ignore
                   figureStr['gradient_threshold'],  # type: ignore
                   DownSamplingMethod.from_string(figureStr['down_sampling_method']),  # type: ignore
                   figureStr['include_in_case'],  # type: ignore
                   figureStr['exclude_in_case']))  # type: ignore

    defaultSetup = [fig for fig in figureList if fig.include_in_case == []]
    figDict: Dict[int, List[Figure]] = defaultdict(lambda: defaultSetup)

    for fig in figureList:
        if fig.include_in_case != []:
            for inc in fig.include_in_case:
                if not inc in figDict.keys():
                    figDict[inc] = defaultSetup.copy()
                figDict[inc].append(fig)
        else:
            for exc in fig.exclude_in_case:
                if not exc in figDict.keys():
                    figDict[exc] = defaultSetup.copy()
                figDict[exc].remove(fig)
    return figDict


def readCursorSetup(filePath: str) -> List[Cursor]:
    '''
    Read figure setup file.
    '''
    setup: List[Dict[str, str | List]] = list()
    with open(filePath, newline='') as setupFile:
        setupReader = csv.DictReader(setupFile, delimiter=';')
        for row in setupReader:
            row['cursor_options'] = list(
                set([CursorType.from_string(str(item.strip())) for item in row.get('cursor_options', '').split(',') if item.strip() != '']))
            row['emt_pscad_signals'] = list(
                set([str(item.strip()) for item in row.get('emt_pscad_signals', '').split(',') if item.strip() != '']))
            row['rms_pf_signals'] = list(
                set([str(item.strip()) for item in row.get('rms_pf_signals', '').split(',') if item.strip() != '']))
            row['rms_psse_signals'] = list(
                set([str(item.strip()) for item in row.get('rms_psse_signals', '').split(',') if item.strip() != '']))
            row['time_ranges'] = list(
                set([float(item.strip()) for item in row.get('time_ranges', '').split(',') if item.strip() != '']))
            setup.append(row)

    rankList: List[Cursor] = list()
    for rankStr in setup:
        rankList.append(
            Cursor(int(rankStr['rank']),  # type: ignore
                   str(rankStr['title']),
                   rankStr['cursor_options'],  # type: ignore
                   rankStr['emt_pscad_signals'],
                   rankStr['rms_pf_signals'],
                   rankStr['rms_psse_signals'],
                   rankStr['time_ranges']))  # type: ignore
    return rankList