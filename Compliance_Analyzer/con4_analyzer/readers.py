"""
Result-file readers.

Every reader returns a RawResult: column names + a float matrix (rows = time steps).
Supported:
  * CSV / TXT exported from PSS/E (dyntools csvout, Excel export) or PSCAD
    (any delimiter , ; tab; decimal point or comma; title lines above the header)
  * PSS/E .out  -> via dyntools (only inside a PSS/E Python environment)
  * PSCAD .psout -> via mhi.psout (ships with PSCAD 5)
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import List

import numpy as np


@dataclass
class RawResult:
    path: str
    columns: List[str]
    data: np.ndarray                     # shape (n_rows, n_cols)
    notes: List[str] = field(default_factory=list)

    def col(self, name: str) -> np.ndarray:
        return self.data[:, self.columns.index(name)]


class ReaderError(Exception):
    pass


_NUM = re.compile(r"^\s*[-+]?(\d+([.,]\d*)?|[.,]\d+)([eE][-+]?\d+)?\s*$")


def _split(line: str, delim: str) -> List[str]:
    if delim == "ws":
        return line.split()
    return [c.strip().strip('"').strip("'") for c in line.rstrip("\r\n").split(delim)]


def _guess_delim(lines: List[str]) -> str:
    sample = "".join(lines[:50])
    counts = {d: sample.count(d) for d in (";", ",", "\t")}
    if counts[";"] > 0 and counts[";"] >= counts[","] / 4:
        return ";"
    if counts["\t"] > counts[","]:
        return "\t"
    if counts[","] > 0:
        return ","
    return "ws"


def read_csv(path: str) -> RawResult:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        lines = fh.readlines()
    if not lines:
        raise ReaderError(f"{path}: empty file")
    delim = _guess_delim(lines)
    decimal_comma = delim in (";", "\t") and any(
        re.search(r"\d,\d", ln) for ln in lines[1:20])

    # find header row: a row followed by a fully numeric row
    header_idx = None
    for i in range(min(len(lines) - 1, 60)):
        cells = _split(lines[i], delim)
        nxt = _split(lines[i + 1], delim)
        if len(cells) < 2 or len(nxt) != len(cells):
            continue
        if all(_NUM.match(c) for c in nxt if c != "") and not all(_NUM.match(c) for c in cells if c != ""):
            header_idx = i
            break
    if header_idx is None:
        raise ReaderError(f"{path}: could not find a header row followed by numeric data")

    columns = _split(lines[header_idx], delim)
    columns = [c if c else f"col{j}" for j, c in enumerate(columns)]
    body = lines[header_idx + 1:]
    if decimal_comma:
        body = [ln.replace(",", ".") for ln in body]
    d = delim if delim != "ws" else None
    data = np.genfromtxt(body, delimiter=d, dtype=float, invalid_raise=False)
    if data.ndim == 1:
        data = data.reshape(-1, len(columns))
    data = data[~np.all(np.isnan(data), axis=1)]
    notes = []
    if header_idx > 0:
        notes.append(f"Skipped {header_idx} title line(s) above the header")
    return RawResult(path, columns, data, notes)


def read_psse_out(path: str) -> RawResult:
    """PSS/E binary .out via dyntools (needs PSS/E's Python environment)."""
    try:
        import dyntools  # type: ignore
    except ImportError as exc:
        raise ReaderError(
            f"{path}: reading PSS/E .out files needs dyntools (run inside PSS/E's Python), "
            "or export to CSV with dyntools.CHNF(out).csvout()") from exc
    chnf = dyntools.CHNF(path)
    _sh, idents, chandata = chnf.get_data()
    keys = [k for k in chandata if k != "time"]
    cols = ["time"] + [str(idents[k]) for k in keys]
    data = np.column_stack([np.asarray(chandata["time"])] + [np.asarray(chandata[k]) for k in keys])
    return RawResult(path, cols, data)


def read_psout(path: str) -> RawResult:
    """PSCAD .psout via mhi.psout (ships with PSCAD 5)."""
    try:
        import mhi.psout  # type: ignore
    except ImportError as exc:
        raise ReaderError(
            f"{path}: reading .psout needs the mhi.psout package from PSCAD; "
            "alternatively export the channels to CSV") from exc
    cols, arrays = ["time"], []
    with mhi.psout.File(path) as f:
        time = None
        for call in f.calls():
            for trace in call.traces() if hasattr(call, "traces") else []:
                if time is None:
                    time = np.asarray(trace.domain.data)
                arrays.append(np.asarray(trace.data))
                cols.append(trace.name)
    if time is None:
        raise ReaderError(f"{path}: no traces found")
    return RawResult(path, cols, np.column_stack([time] + arrays))


def read_any(path: str) -> RawResult:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".txt", ".dat"):
        return read_csv(path)
    if ext == ".out":
        return read_psse_out(path)
    if ext == ".psout":
        return read_psout(path)
    raise ReaderError(f"{path}: unsupported file type {ext}")


SUPPORTED_EXT = (".csv", ".txt", ".dat", ".out", ".psout")
