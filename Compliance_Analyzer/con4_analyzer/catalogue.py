"""
CTUIL 'List of studies/tests to be conducted by RE generators/parks ...'
Rev.0, 09.03.2025 - plant-level tests only:
  Section F: 77 tests in EMT (PSCAD)
  Section G: 40 tests in RMS (PSS/E)
Each test carries its conditions, CEA TSCG clause and its RMS<->EMT pair.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

CLAUSE = {
    "PQ_HARM": "CEA TSCG Part-II.B1(2)",
    "PQ_DC": "CEA TSCG Part-II.B1(2)",
    "PQ_FLICKER": "CEA TSCG Part-II.B1(2)",
    "QCAP": "CEA TSCG Part-II.B2(1)",
    "FRANGE": "CEA TSCG Part-II.B2(2)",
    "RATED": "CEA TSCG Part-II.B2(2)",
    "LVRT": "CEA TSCG Part-II.B2(3)",
    "HVRT": "CEA TSCG Part-II.B2(7)",
    "RAMP": "CEA TSCG Part-II.B2(4)(i)",
    "FR": "CEA TSCG Part-II.B2(4)(ii,iii); IEGC 2023 30(10)",
    "IFR": "CEA TSCG Part-II.B2(4)(ii,iii)",
}

CATEGORY_NAME = {
    "PQ_HARM": "Harmonics", "PQ_DC": "DC injection", "PQ_FLICKER": "Flicker",
    "QCAP": "Reactive power capability", "FRANGE": "Operating frequency range",
    "RATED": "Rated output 49.5-50.5 Hz", "LVRT": "LVRT", "HVRT": "HVRT",
    "RAMP": "Active power set-point & ramp", "FR": "Frequency response (droop)",
    "IFR": "Immediate frequency response",
}

TIME_DOMAIN = {"QCAP", "FRANGE", "RATED", "LVRT", "HVRT", "RAMP", "FR", "IFR"}


@dataclass
class Test:
    id: str
    platform: str
    no: int
    category: str
    params: Dict
    pair: Optional[str] = None

    @property
    def clause(self) -> str:
        return CLAUSE[self.category]

    def describe(self) -> str:
        p = self.params
        c = self.category
        if c in ("LVRT", "HVRT"):
            dur = "continuous" if p["duration"] is None else f"{p['duration']} s"
            return f"{c} {p['v_target']} pu / {dur}, {p['fault']}, P0={p['p0']} pu"
        if c == "FR":
            return f"Frequency 50 -> {p['f_target']} Hz, P0={p['p0']} pu, droop 3-6%"
        if c == "IFR":
            return f"Frequency step >0.3 Hz {p['direction']}, P0={p['p0']} pu"
        if c == "FRANGE":
            return f"Frequency 50 -> {p['f_target']} Hz, PPC frequency flag off"
        if c == "RATED":
            return f"Frequency 50 -> {p['f_target']} Hz at V={p['v_poi']} pu, pf 0.95 {p['pf']}"
        if c == "RAMP":
            return f"Set-point ramp {p['direction']} (<10%/min)"
        if c == "QCAP":
            return f"Q capability at V={p['v_poi']} pu, SVG {p['svg']}"
        if c == "PQ_HARM":
            return f"Harmonics at P={p['p0']} pu"
        return CATEGORY_NAME[c]


def _build() -> List[Test]:
    T: List[Test] = []

    def add(pl, no, cat, **params):
        T.append(Test(f"{pl}-{no}", pl, no, cat, params))

    # ---------------- Section F : EMT
    for i, p in enumerate([1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1]):
        add("EMT", 1 + i, "PQ_HARM", p0=p)
    add("EMT", 11, "PQ_DC", p0=1.0)
    add("EMT", 12, "PQ_FLICKER", p0=1.0)
    for no, v, svg in [(13, 0.95, "in"), (14, 1.05, "in"), (15, 0.95, "out"), (16, 1.05, "out")]:
        add("EMT", no, "QCAP", v_poi=v, svg=svg)
    add("EMT", 17, "FRANGE", f_target=47.5, p0=1.0)
    add("EMT", 18, "FRANGE", f_target=52.0, p0=1.0)
    for no, f, v, pf in [(19, 49.5, 0.95, "lag"), (20, 49.5, 1.05, "lead"),
                         (21, 50.5, 0.95, "lag"), (22, 50.5, 1.05, "lead")]:
        add("EMT", no, "RATED", f_target=f, v_poi=v, pf=pf, p0=1.0)
    no = 23
    for p0 in (1.0, 0.5, 0.25):
        for fault in ("3PH", "LL", "LG"):
            for v, d in ((0.85, 3.0), (0.5, 1.65), (0.15, 0.3)):
                add("EMT", no, "LVRT", v_target=v, duration=d, p0=p0, fault=fault)
                no += 1
    add("EMT", 50, "RAMP", direction="up", p0=None)
    add("EMT", 51, "RAMP", direction="down", p0=None)
    no = 52
    for f in (50.15, 49.85):
        for p0 in (1.0, 0.5, 0.1):
            add("EMT", no, "FR", f_target=f, p0=p0)
            no += 1
    add("EMT", 58, "IFR", direction="up", p0=0.9)
    add("EMT", 59, "IFR", direction="down", p0=0.9)
    no = 60
    for p0 in (1.0, 0.5, 0.25):
        for fault in ("3PH", "1PH"):
            for v, d in ((1.3, 0.2), (1.2, 2.0), (1.1, None)):
                add("EMT", no, "HVRT", v_target=v, duration=d, p0=p0, fault=fault)
                no += 1

    # ---------------- Section G : RMS
    for no, v, svg in [(1, 1.0, "in"), (2, 0.95, "in"), (3, 1.05, "in"),
                       (4, 1.0, "out"), (5, 0.95, "out"), (6, 1.05, "out")]:
        add("RMS", no, "QCAP", v_poi=v, svg=svg)
    add("RMS", 7, "FRANGE", f_target=47.5, p0=1.0)
    add("RMS", 8, "FRANGE", f_target=52.0, p0=1.0)
    for no, f, v, pf in [(9, 49.5, 0.95, "lag"), (10, 49.5, 1.05, "lead"),
                         (11, 50.5, 0.95, "lag"), (12, 50.5, 1.05, "lead")]:
        add("RMS", no, "RATED", f_target=f, v_poi=v, pf=pf, p0=1.0)
    no = 13
    for p0 in (1.0, 0.5, 0.25):
        for v, d in ((0.85, 3.0), (0.5, 1.65), (0.15, 0.3)):
            add("RMS", no, "LVRT", v_target=v, duration=d, p0=p0, fault="3PH")
            no += 1
    add("RMS", 22, "RAMP", direction="up", p0=None)
    add("RMS", 23, "RAMP", direction="down", p0=None)
    no = 24
    for f in (50.15, 49.85):
        for p0 in (1.0, 0.5, 0.1):
            add("RMS", no, "FR", f_target=f, p0=p0)
            no += 1
    add("RMS", 30, "IFR", direction="up", p0=0.9)
    add("RMS", 31, "IFR", direction="down", p0=0.9)
    no = 32
    for p0 in (1.0, 0.5, 0.2):     # NB: list gives 0.2 pu for RMS 38-40 vs 0.25 pu in EMT 72-77
        for v, d in ((1.3, 0.2), (1.2, 2.0), (1.1, None)):
            add("RMS", no, "HVRT", v_target=v, duration=d, p0=p0, fault="3PH")
            no += 1

    # ---------------- RMS <-> EMT pairs
    pairs = {}
    for k in range(9):
        pairs[13 + k] = [23, 24, 25, 32, 33, 34, 41, 42, 43][k]       # LVRT 3ph
    for k in range(9):
        pairs[32 + k] = [60, 61, 62, 66, 67, 68, 72, 73, 74][k]       # HVRT 3ph
    pairs.update({7: 17, 8: 18, 9: 19, 10: 20, 11: 21, 12: 22, 22: 50, 23: 51,
                  24: 52, 25: 53, 26: 54, 27: 55, 28: 56, 29: 57, 30: 58, 31: 59,
                  2: 13, 3: 14, 5: 15, 6: 16})
    by_id = {t.id: t for t in T}
    for r, e in pairs.items():
        by_id[f"RMS-{r}"].pair = f"EMT-{e}"
        by_id[f"EMT-{e}"].pair = f"RMS-{r}"
    return T


CATALOGUE: List[Test] = _build()
BY_ID: Dict[str, Test] = {t.id: t for t in CATALOGUE}

assert sum(t.platform == "EMT" for t in CATALOGUE) == 77
assert sum(t.platform == "RMS" for t in CATALOGUE) == 40

KNOWN_LIST_ISSUES = [
    "RMS HVRT tests 38-40 specify P0 = 0.2 pu while the paired EMT tests 72-74 specify 0.25 pu; "
    "RMS-EMT comparison for these pairs is reported with a dispatch caveat.",
    "RMS has only balanced faults: unbalanced EMT LVRT (LL/LG) and single-phase HVRT have no RMS pair.",
]


# --------------------------------------------------------------------------- matching
@dataclass
class Match:
    test: Optional[Test]
    alternatives: List[str] = field(default_factory=list)
    distance: float = float("inf")
    confidence: str = "low"
    note: str = ""


def _dist(test: Test, feat: Dict) -> float:
    p, c = test.params, test.category
    d = 0.0
    if c in ("LVRT", "HVRT"):
        if feat.get("v_event_reliable", True):
            d += abs(feat["v_event"] - p["v_target"]) / 0.08
        if p["duration"] is None:
            d += 0.0 if feat.get("continuous") else 3.0
        else:
            d += 3.0 if feat.get("continuous") else abs(feat["duration"] - p["duration"]) / max(0.1, 0.15 * p["duration"])
        d += abs(feat["p0"] - p["p0"]) / 0.12
        ft = feat.get("fault")
        if ft in (None, "UNBAL"):
            d += 0.0 if (ft == "UNBAL" and p["fault"] != "3PH") else (0.6 if ft is None else 3.0)
        elif ft != p["fault"]:
            d += 3.0
    elif c in ("FR", "FRANGE"):
        d += abs(feat["f_final"] - p["f_target"]) / (0.05 if c == "FR" else 0.5)
        d += abs(feat["p0"] - p["p0"]) / 0.12
    elif c == "IFR":
        d += 0.0 if feat["direction"] == p["direction"] else 5.0
        d += abs(feat["p0"] - p["p0"]) / 0.12
    elif c == "RATED":
        d += abs(feat["f_final"] - p["f_target"]) / 0.1
        d += abs(feat["v_pre"] - p["v_poi"]) / 0.02
        if feat.get("pf") and feat["pf"] != p["pf"]:
            d += 2.0
    elif c == "RAMP":
        d += 0.0 if feat["direction"] == p["direction"] else 5.0
    elif c == "QCAP":
        d += abs(feat["v_pre"] - p["v_poi"]) / 0.02
        if feat.get("svg") and feat["svg"] != p["svg"]:
            d += 3.0
    return d


def match(platform: str, category: str, feat: Dict, hints: Dict) -> Match:
    cands = [t for t in CATALOGUE if t.platform == platform and t.category == category]
    if not cands:
        return Match(None, note=f"No {platform} {category} test in the CTUIL list")
    f = dict(feat)
    if hints.get("fault") and f.get("fault") in (None, "UNBAL"):
        f["fault"] = hints["fault"]
    if hints.get("svg"):
        f["svg"] = hints["svg"]
    scored = sorted(((_dist(t, f), t) for t in cands), key=lambda x: x[0])
    d1, best = scored[0]
    ties = [t.id for d, t in scored[1:] if d - d1 < 0.3]
    second = scored[1][0] if len(scored) > 1 else float("inf")
    if d1 < 1.2 and (second - d1 >= 0.5 or not ties):
        conf = "high"
    elif d1 < 2.5:
        conf = "medium"
    else:
        conf = "low"
    note = ""
    if hints.get("test_no"):
        hid = f"{platform}-{hints['test_no']}"
        if hid in BY_ID and hid != best.id:
            if hid in [t.id for d, t in scored[:3]]:
                best = BY_ID[hid]
                note = f"File name names {hid}; consistent with detected conditions"
            else:
                note = f"File name names {hid} but the detected conditions match {best.id}"
                conf = "low"
    if ties and category == "QCAP":
        note = (note + "; " if note else "") + "SVG state not identifiable from signals"
    return Match(best, ties, d1, conf, note)
