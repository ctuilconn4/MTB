from typing import List, Tuple, Union
from enum import Enum
import pandas as pd

class Case:
    def __init__(self, case: 'pd.Series[Union[str, int, float, bool]]') -> None:
        self.rank: int = int(case['Rank'])
        self.RMS_PF: bool = bool(case['RMS (PF)'])
        self.RMS_PSSE: bool = bool(case['RMS (PSSE)'])
        self.EMT_PSCAD: bool = bool(case['EMT (PSCAD)'])
        self.Name: str = str(case['Name'])
        self.U0: float = float(case['U0'])
        self.P0: float = float(case['P0'])
        self.Pmode: str = str(case['Pmode'])
        self.Qmode: str = str(case['Qmode'])
        self.Qref0: float = float(case['Qref0'])
        self.SCR0: float = float(case['SCR0'])
        self.XR0: float = float(case['XR0'])
        self.Simulationtime: float = float(case['Simulationtime'])
        self.Events : List[Tuple[str, float, Union[float, str], Union[float, str]]] = []

        index : pd.Index[str] = case.index # type: ignore
        i = 0
        while(True):
            typeLabel = f'type.{i}' if i > 0 else 'type'
            timeLabel = f'time.{i}' if i > 0 else 'time'
            x1Label = f'X1.{i}' if i > 0 else 'X1'
            x2Label = f'X2.{i}' if i > 0 else 'X2'

            if typeLabel in index and timeLabel in index and x1Label in index and x2Label in index:
                try:
                    x1value = float(str(case[x1Label]).replace(' ',''))
                except ValueError:
                    x1value = str(case[x1Label])

                try:
                    x2value = float(str(case[x2Label]).replace(' ',''))
                except ValueError:
                    x2value = str(case[x2Label])

                self.Events.append((str(case[typeLabel]), float(case[timeLabel]), x1value, x2value))
                i += 1
            else:
                break

class CursorType(Enum):
    MIN_MAX = 1
    AVERAGE = 2

    @classmethod
    def from_string(cls, string : str):
        try:
            return cls[string.upper()]
        except KeyError:
            raise ValueError(f"{string} is not a valid {cls.__name__}")
        
class Cursor:
    def __init__(self,
                 id: int,
                 title: str,
                 cursor_options: List[str],
                 emt_pscad_signals: List[str],
                 rms_pf_signals: List[str],
                 rms_psse_signals: List[str],
                 time_ranges: List[int]) -> None:
        self.id = id
        self.title = title
        self.cursor_options = cursor_options
        self.emt_pscad_signals = emt_pscad_signals
        self.rms_pf_signals = rms_pf_signals
        self.rms_psse_signals = rms_psse_signals
        self.time_ranges = time_ranges

class DownSamplingMethod(Enum):
    GRADIENT = 1
    AMOUNT = 2
    NO_DOWN_SAMPLING = 3

    @classmethod
    def from_string(cls, string : str):
        try:
            return cls[string.upper()]
        except KeyError:
            raise ValueError(f"{string} is not a valid {cls.__name__}")
        
class Figure:
    def __init__(self,
                 id: int,
                 title: str,
                 units: str,
                 emt_pscad_signal_1: str,
                 emt_pscad_signal_2: str,
                 emt_pscad_signal_3: str,
                 rms_pf_signal_1: str,
                 rms_pf_signal_2: str,
                 rms_pf_signal_3: str,
                 rms_psse_signal_1: str,
                 rms_psse_signal_2: str,
                 rms_psse_signal_3: str,
                 gradient_threshold: float,
                 down_sampling_method: DownSamplingMethod,
                 include_in_case: List[int],
                 exclude_in_case: List[int]) -> None:
        self.id = id
        self.title = title
        self.units = units
        self.emt_pscad_signal_1 = emt_pscad_signal_1
        self.emt_pscad_signal_2 = emt_pscad_signal_2
        self.emt_pscad_signal_3 = emt_pscad_signal_3
        self.rms_pf_signal_1 = rms_pf_signal_1
        self.rms_pf_signal_2 = rms_pf_signal_2
        self.rms_pf_signal_3 = rms_pf_signal_3
        self.rms_psse_signal_1 = rms_psse_signal_1
        self.rms_psse_signal_2 = rms_psse_signal_2
        self.rms_psse_signal_3 = rms_psse_signal_3
        self.gradient_threshold = float(gradient_threshold)
        self.down_sampling_method = down_sampling_method
        self.include_in_case: List[int] = include_in_case
        self.exclude_in_case: List[int] = exclude_in_case

class ResultType(Enum):
    RMS_PF = 0
    EMT_PSCAD = 1
    RMS_PSSE = 2 # Line added for PSSE results considerations


class Result:
    def __init__(self, typ : ResultType, rank : int, projectName : str, bulkname : str, fullpath : str, group : str) -> None:
        self.typ = typ
        self.rank = rank
        self.projectName = projectName
        self.bulkname = bulkname
        self.fullpath = fullpath
        self.group = group
        self.shorthand = f'{group}\\{projectName}'

class DownSamplingMethod(Enum):
    GRADIENT = 1
    AMOUNT = 2
    NO_DOWN_SAMPLING = 3

    @classmethod
    def from_string(cls, string : str):
        try:
            return cls[string.upper()]
        except KeyError:
            raise ValueError(f"{string} is not a valid {cls.__name__}")
        
class CursorType(Enum):
    MIN_MAX = 1
    AVERAGE = 2

    @classmethod
    def from_string(cls, string : str):
        try:
            return cls[string.upper()]
        except KeyError:
            raise ValueError(f"{string} is not a valid {cls.__name__}")