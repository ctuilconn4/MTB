"""
Channel mapping, unit conversion and signal preparation.

Output of prepare(): a Signals object on a uniform time grid, all in per unit
(P, Q on the connectivity-quantum base; V on the POI nominal voltage), f in Hz.
EMT three-phase instantaneous waveforms are converted to positive/negative
sequence RMS quantities with a one-cycle sliding DFT.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from .readers import RawResult

_A = np.exp(2j * np.pi / 3)
_CFG = os.path.join(os.path.dirname(__file__), "config")


def load_channel_map(path: Optional[str] = None) -> dict:
    with open(path or os.path.join(_CFG, "channel_map.json"), encoding="utf-8") as fh:
        return json.load(fh)


@dataclass
class Signals:
    path: str
    platform: str                      # "EMT" or "RMS"
    t: np.ndarray
    s: Dict[str, np.ndarray]           # canonical name -> pu (f in Hz)
    mapping: Dict[str, str]            # canonical -> source column
    notes: List[str] = field(default_factory=list)
    phase: Dict[str, np.ndarray] = field(default_factory=dict)   # per-phase RMS (EMT abc only)
    raw_abc: Optional[tuple] = None    # (t, va, vb, vc, fnom) instantaneous, EMT abc only

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def dt(self) -> float:
        return float(self.t[1] - self.t[0])

    def has(self, k: str) -> bool:
        return k in self.s and self.s[k] is not None

    def get(self, k: str) -> np.ndarray:
        return self.s[k]


# --------------------------------------------------------------------------- mapping
def map_channels(columns: List[str], chmap: dict, overrides: Optional[dict] = None) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    used = set()
    for k, col in (overrides or {}).items():
        if col in columns:
            mapping[k] = col
            used.add(col)
    for key in chmap["order"]:
        if key in mapping:
            continue
        for pat in chmap["aliases"].get(key, []):
            rx = re.compile(pat, re.IGNORECASE)
            hit = next((c for c in columns if c not in used and rx.search(c.strip())), None)
            if hit:
                mapping[key] = hit
                used.add(hit)
                break
    return mapping


# --------------------------------------------------------------------------- units
def _unit_hint(colname: str) -> str:
    n = colname.lower()
    for u in ("mvar", "mw", "kv", "ka", "hz", "pu"):
        if re.search(r"(\b|_|\[|\()" + u + r"(\b|_|\]|\)|$)", n):
            return u
    return ""


def _to_pu(key: str, x: np.ndarray, col: str, project: dict, notes: List[str]) -> np.ndarray:
    hint = _unit_hint(col)
    pbase = float(project.get("connectivity_quantum_mw") or project.get("p_base_mw") or 1.0)
    vbase = float(project.get("vbase_kv") or 1.0)
    fnom = float(project.get("f_nom_hz", 50.0))
    med = float(np.nanmedian(np.abs(x))) if x.size else 0.0
    mx = float(np.nanmax(np.abs(x))) if x.size else 0.0

    if key in ("P", "Q", "Pref"):
        if hint in ("mw", "mvar"):
            return x / pbase
        if hint == "pu":
            return x
        name = col.lower()
        if re.search(r"\b(powr|vars|pelec|qelec)\b", name) and " to " not in name and mx <= 30:
            sb = float(project.get("psse_sbase_mva", 100.0))
            notes.append(f"{key}: '{col}' treated as PSS/E machine channel in pu on SBASE {sb:g} MVA")
            return x * sb / pbase
        if mx > 3.0:
            return x / pbase
        return x
    if key in ("V", "Vsrc", "V2"):
        if hint == "kv" or med > 3.0:
            return x / vbase
        return x
    if key in ("f", "fsrc"):
        if hint == "hz" or 30 < med < 80:
            return x
        if med < 0.2:   # PSS/E FREQ channel = deviation in pu of nominal
            notes.append(f"{key}: '{col}' treated as PSS/E frequency deviation (pu)")
            return fnom * (1.0 + x)
        if 0.8 < med < 1.2:
            return fnom * x
        return x
    return x


# --------------------------------------------------------------------------- EMT sequence
def _sliding_phasor(t: np.ndarray, x: np.ndarray, fnom: float):
    """One-cycle sliding DFT. Returns (t_centre, complex phasor in peak units)."""
    dt = float(np.median(np.diff(t)))
    n = int(round(1.0 / (fnom * dt)))
    z = x * np.exp(-2j * np.pi * fnom * t)
    c = np.concatenate([[0], np.cumsum(z)])
    ph = 2.0 / n * (c[n:] - c[:-n])
    tc = t[n - 1:] - (n - 1) / 2.0 * dt
    return tc, ph


def _emt_sequence(raw_t, cols: Dict[str, np.ndarray], project: dict, notes: List[str]):
    fnom = float(project.get("f_nom_hz", 50.0))
    vbase = float(project.get("vbase_kv") or 400.0)
    sbase = float(project.get("connectivity_quantum_mw") or 100.0)
    abc_units = project.get("abc_units", "auto")
    vmax = max(np.nanmax(np.abs(cols[k])) for k in ("Va", "Vb", "Vc"))
    if abc_units == "kv" or (abc_units == "auto" and vmax > 5):
        vpk = vbase * np.sqrt(2.0 / 3.0)
        ipk = sbase / (np.sqrt(3) * vbase) * np.sqrt(2)
        notes.append("Three-phase waveforms read as kV / kA instantaneous")
    else:
        vpk = float(project.get("abc_pu_peak", 1.0))
        ipk = vpk
        notes.append(f"Three-phase waveforms read as pu instantaneous (nominal peak = {vpk:g})")

    ph = {}
    tc = None
    for k in ("Va", "Vb", "Vc", "Ia", "Ib", "Ic"):
        if k not in cols:
            continue
        tc, p = _sliding_phasor(raw_t, cols[k], fnom)
        ph[k] = p / (vpk if k.startswith("V") else ipk)
    Va, Vb, Vc = ph["Va"], ph["Vb"], ph["Vc"]
    out = {
        "V": np.abs((Va + _A * Vb + _A ** 2 * Vc) / 3),
        "V2": np.abs((Va + _A ** 2 * Vb + _A * Vc) / 3),
    }
    phase = {"Va": np.abs(Va), "Vb": np.abs(Vb), "Vc": np.abs(Vc),
             "Vab": np.abs(Va - Vb) / np.sqrt(3), "Vbc": np.abs(Vb - Vc) / np.sqrt(3),
             "Vca": np.abs(Vc - Va) / np.sqrt(3)}
    if all(k in ph for k in ("Ia", "Ib", "Ic")):
        Ia, Ib, Ic = ph["Ia"], ph["Ib"], ph["Ic"]
        V1 = (Va + _A * Vb + _A ** 2 * Vc) / 3
        I1 = (Ia + _A * Ib + _A ** 2 * Ic) / 3
        I2 = (Ia + _A ** 2 * Ib + _A * Ic) / 3
        S = (Va * np.conj(Ia) + Vb * np.conj(Ib) + Vc * np.conj(Ic)) / 3
        S1 = V1 * np.conj(I1)
        v1 = np.maximum(np.abs(V1), 1e-3)
        # RMS-equivalent total phase current includes the unbalanced phase contribution.
        I_total_abc = np.sqrt((np.abs(Ia) ** 2 + np.abs(Ib) ** 2 + np.abs(Ic) ** 2) / 3.0)
        out.update({"P": S.real, "Q": S.imag, "I2": np.abs(I2), "I_total_abc": I_total_abc,
                    "Id": S1.real / v1, "Iq": S1.imag / v1})
    return tc, out, phase


# --------------------------------------------------------------------------- prepare
def detect_platform(raw: RawResult, project: dict) -> str:
    name = os.path.basename(raw.path).lower()
    forced = project.get("platform_by_file", {}).get(os.path.basename(raw.path))
    if forced:
        return forced.upper()
    if re.search(r"(pscad|emt)", name):
        return "EMT"
    if re.search(r"(psse|pss_e|pss-e|rms)", name):
        return "RMS"
    # then the folder names (e.g. results/PSCAD/..., results/PSSE/...), nearest folder first
    for part in reversed(os.path.normpath(os.path.dirname(os.path.abspath(raw.path))).split(os.sep)):
        p = part.lower()
        if re.search(r"(pscad|emt)", p):
            return "EMT"
        if re.search(r"(psse|pss_e|pss-e|rms)", p):
            return "RMS"
    t = raw.data[:, 0]
    return "EMT" if float(np.median(np.diff(t))) < 1e-3 else "RMS"


def prepare(raw: RawResult, project: dict, chmap: Optional[dict] = None) -> Signals:
    chmap = chmap or load_channel_map()
    notes = list(raw.notes)
    mapping = map_channels(raw.columns, chmap, project.get("channels"))
    if "t" not in mapping:
        mapping["t"] = raw.columns[0]
        notes.append(f"No time column recognised; using first column '{raw.columns[0]}'")
    platform = detect_platform(raw, project)
    t_raw = raw.col(mapping["t"])
    # Some EMT report exports (including the MTB HTML used for this project)
    # display the same samples on a time axis shifted from the CSV domain.
    # Keep the adjustment explicit and project-scoped; zero preserves the
    # original behavior for projects that do not configure an offset.
    time_offset = float(project.get(f"time_offset_{platform.lower()}_s", 0.0))
    if time_offset:
        t_raw = t_raw + time_offset
    order = np.argsort(t_raw, kind="stable")
    t_raw = t_raw[order]
    keep = np.concatenate([[True], np.diff(t_raw) > 0])
    t_raw = t_raw[keep]

    cols = {k: raw.col(c)[order][keep] for k, c in mapping.items() if k != "t"}
    phase = {}
    sig: Dict[str, np.ndarray] = {}
    t_src = t_raw

    has_abc = all(k in cols for k in ("Va", "Vb", "Vc"))
    raw_abc = None
    if has_abc and platform == "EMT":
        tc, seq, phase = _emt_sequence(t_raw, cols, project, notes)
        raw_abc = (t_raw, cols["Va"], cols["Vb"], cols["Vc"], float(project.get("f_nom_hz", 50.0)))
        t_src = tc
        for k, v in seq.items():
            if k in mapping and k not in ("V", "V2"):
                continue  # explicit meter channel wins over derived one
            sig[k] = v
        # remaining scalar channels -> interpolate onto tc
        for k in ("V", "V2", "P", "Q", "Id", "Iq", "I2", "f", "fsrc", "Vsrc", "Pref", "trip"):
            if k in cols and k not in sig:
                sig[k] = np.interp(tc, t_raw, _to_pu(k, cols[k], mapping[k], project, notes))
    else:
        for k, v in cols.items():
            if k in ("Va", "Vb", "Vc", "Ia", "Ib", "Ic"):
                continue
            sig[k] = _to_pu(k, v, mapping[k], project, notes)

    # q sign convention (generator convention: + = injection / capacitive)
    qsign = float(project.get(f"q_sign_{platform.lower()}", 1.0))
    for k in ("Q", "Iq"):
        if k in sig and qsign != 1.0:
            sig[k] = sig[k] * qsign

    # fall-backs
    if "V" not in sig and "Vsrc" in sig:
        sig["V"] = sig["Vsrc"]
        notes.append("POI voltage not found; using source voltage as V")
    if "f" not in sig and "fsrc" in sig:
        sig["f"] = sig["fsrc"]
    if "V" in sig:
        vv = np.maximum(sig["V"], 1e-3)
        if "Iq" not in sig and "Q" in sig:
            sig["Iq"] = sig["Q"] / vv
            notes.append("Iq derived as Q/V")
        if "Id" not in sig and "P" in sig:
            sig["Id"] = sig["P"] / vv
            notes.append("Id derived as P/V")

    # uniform grid
    dt_native = float(np.median(np.diff(t_src)))
    if platform == "EMT":
        dt = max(1e-3, dt_native)
    else:
        dt = max(min(dt_native, 0.01), 1e-3)
    t = np.arange(t_src[0], t_src[-1] + 1e-12, dt)
    out = {k: np.interp(t, t_src, v) for k, v in sig.items()}
    phase_u = {k: np.interp(t, t_src, v) for k, v in phase.items()}
    return Signals(raw.path, platform, t, out, mapping, notes, phase_u, raw_abc)
