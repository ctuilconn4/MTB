"""
Serialisable snapshot of plant and case metadata written by the PSSE simulation
and consumed by the plotter so it can run independently of the testcases Excel file.

Typical file location: <PSSE results folder>/plotter_metadata.json
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

METADATA_FILENAME = 'plotter_metadata.json'


@dataclass
class GeneratorMeta:
    """Per-machine data needed for actual-unit conversion in multimachine plots."""
    index: int        # 1-based position in the Generators list
    name: str
    bus: int
    machine_id: int
    mbase_mva: float  # individual machine MVA rating (read from PSSE .sav via macdat)
    vbase_kv: float   # terminal voltage base — same as the plant's Un for all machines
    # CTUIL CHANGE 13 (NEW): "IBR" (default) or "SVG" (PMAX = 0, STATCOM). It has a default value, so files written
    # before this change (no 'kind' key) still load, as inverters, and plot exactly as before.
    kind: str = 'IBR'


@dataclass
class PlotterMeta:
    """Complete plant/case context the plotter needs, persisted as JSON."""

    pn_mw: float
    un_kv: float
    sbase_mva: float
    freq_hz: float
    multimachine_enable: bool
    casegroup: str
    generators: List[GeneratorMeta] = field(default_factory=list)
    cases: Dict[int, str] = field(default_factory=dict)  # rank → case name

    # ── persistence ───────────────────────────────────────────────────────────

    def save(self, directory: str) -> str:
        """Serialise to {directory}/plotter_metadata.json. Returns the written path."""
        path = os.path.join(directory, METADATA_FILENAME)
        payload = {
            'pn_mw':               self.pn_mw,
            'un_kv':               self.un_kv,
            'sbase_mva':           self.sbase_mva,
            'freq_hz':             self.freq_hz,
            'multimachine_enable': self.multimachine_enable,
            'casegroup':           self.casegroup,
            'generators': [
                {
                    'index':      g.index,
                    'name':       g.name,
                    'bus':        g.bus,
                    'machine_id': g.machine_id,
                    'mbase_mva':  g.mbase_mva,
                    'vbase_kv':   g.vbase_kv,
                    'kind':       g.kind,      # CTUIL CHANGE 13 (NEW)
                }
                for g in self.generators
            ],
            'cases': {str(rank): name for rank, name in self.cases.items()},
        }
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, indent=2)
        return path

    @classmethod
    def load(cls, directory: str) -> Optional[PlotterMeta]:
        """Deserialise from {directory}/plotter_metadata.json. Returns None if absent."""
        path = os.path.join(directory, METADATA_FILENAME)
        if not os.path.isfile(path):
            return None
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        generators = [
            GeneratorMeta(
                index=g['index'],
                name=g['name'],
                bus=g['bus'],
                machine_id=g['machine_id'],
                mbase_mva=g['mbase_mva'],
                vbase_kv=g['vbase_kv'],
                kind=g.get('kind', 'IBR'),     # CTUIL CHANGE 13 (NEW): old files have no 'kind'
            )
            for g in data.get('generators', [])
        ]
        cases = {int(k): v for k, v in data.get('cases', {}).items()}
        return cls(
            pn_mw=data['pn_mw'],
            un_kv=data['un_kv'],
            sbase_mva=data['sbase_mva'],
            freq_hz=data['freq_hz'],
            multimachine_enable=data['multimachine_enable'],
            casegroup=data['casegroup'],
            generators=generators,
            cases=cases,
        )

    # ── construction ──────────────────────────────────────────────────────────

    @classmethod
    def from_plant_settings(cls, plant_settings, cases: list) -> PlotterMeta:
        """Build from a PlantSettings instance and a list of Case objects.

        Generator.mbase and Generator.vbase must already be populated — both
        are set inside load_psse_model() on the first simulation case.
        """
        generators = [
            GeneratorMeta(
                index=idx,
                name=gen.name,
                bus=gen.bus,
                machine_id=gen.machine_id,
                mbase_mva=gen.mbase,
                vbase_kv=gen.vbase if gen.vbase else plant_settings.Un,
                kind=getattr(gen, 'kind', 'IBR'),   # CTUIL CHANGE 13 (NEW): set by read_generator_ratings
            )
            for idx, gen in enumerate(plant_settings.Generators, start=1)
        ]
        return cls(
            pn_mw=plant_settings.Pn,
            un_kv=plant_settings.Un,
            sbase_mva=plant_settings.S_base,
            freq_hz=plant_settings.Freq,
            multimachine_enable=plant_settings.MultimachineEnable,
            casegroup=plant_settings.Casegroup,
            generators=generators,
            cases={case.rank: case.Name for case in cases},
        )

    # ── derived quantities for the plotter ────────────────────────────────────

    def svg_indices(self) -> List[int]:
        """CTUIL CHANGE 13 (NEW): 1-based indices of the generators that are SVGs (used by svg_plots.py)."""
        return [g.index for g in self.generators if g.kind == 'SVG']

    def plant_bases(self) -> Tuple[float, float, float]:
        """(pn_mw, un_kv, ibase_ka) — same tuple shape as readPlantBases()."""
        ibase = self.pn_mw / (math.sqrt(3) * self.un_kv)
        return self.pn_mw, self.un_kv, ibase

    def generator_bases(self) -> Dict[int, Tuple[float, float, float]]:
        """Maps generator index → (mbase_mva, vbase_kv, ibase_ka).

        Used for per-generator actual-unit conversion in multimachine plots:
        - P/Q channels are in pu of mbase_mva  →  actual = pu × mbase_mva
        - Vt channels are in pu of vbase_kv    →  actual = pu × vbase_kv
        - It channels are in pu of ibase_ka    →  actual = pu × ibase_ka
        """
        return {
            g.index: (
                g.mbase_mva,
                g.vbase_kv,
                g.mbase_mva / (math.sqrt(3) * g.vbase_kv),
            )
            for g in self.generators
        }
