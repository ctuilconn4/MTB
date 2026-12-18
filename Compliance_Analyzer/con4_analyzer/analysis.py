"""
Orchestration: files -> signals -> detection -> metrics -> findings -> comparison.
"""
from __future__ import annotations

import json
import os
import traceback
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import catalogue as cat
from .compare import CmpRow, compare_pair
from .detection import Detection, detect
from .metrics import MetricValue, compute
from .readers import SUPPORTED_EXT, ReaderError, read_any
from .rules import LIKELY_CAUSE, Finding, evaluate
from .signals import Signals, load_channel_map, prepare

_CFG = os.path.join(os.path.dirname(__file__), "config")

PROJECT_DEFAULTS = {
    "project_name": "RE project",
    "connectivity_quantum_mw": 100.0,
    "vbase_kv": 400.0,
    "f_nom_hz": 50.0,
    "psse_sbase_mva": 100.0,
    "abc_units": "auto",
    "q_sign_rms": 1.0,
    "q_sign_emt": 1.0,
}


@dataclass
class Case:
    path: str
    sig: Optional[Signals] = None
    det: Optional[Detection] = None
    test: Optional[cat.Test] = None
    metrics: Dict[str, MetricValue] = field(default_factory=dict)
    metric_list: List[MetricValue] = field(default_factory=list)
    findings: List[Finding] = field(default_factory=list)
    checks: List[dict] = field(default_factory=list)
    error: str = ""

    @property
    def name(self) -> str:
        return os.path.basename(self.path)


@dataclass
class Results:
    project: dict
    criteria: dict
    cases: List[Case]
    findings: List[Finding]
    cmp_rows: List[CmpRow]
    coverage: List[dict]
    focus: List[dict]


def load_json(path: Optional[str], default_name: Optional[str] = None) -> dict:
    p = path or (os.path.join(_CFG, default_name) if default_name else None)
    if not p:
        return {}
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def collect_files(inputs: List[str]) -> List[str]:
    files = []
    for x in inputs:
        if os.path.isdir(x):
            for root, dirs, fs in os.walk(x):
                # skip this tool's own output (report folder, plots, text review)
                dirs[:] = [d for d in dirs if d != "CON4_Review" and not d.endswith(("_plots", "_Indicators_data", "_graphs"))]
                files += [os.path.join(root, f) for f in sorted(fs) if f.lower().endswith(SUPPORTED_EXT)
                          and not f.lower().endswith("_quick_review.txt")]
        elif os.path.isfile(x):
            files.append(x)
    return sorted(files)


def analyse_file(path: str, project: dict, criteria: dict, chmap: dict, det_cfg: dict) -> Case:
    c = Case(path)
    try:
        raw = read_any(path)
        c.sig = prepare(raw, project, chmap)
        c.det = detect(c.sig, det_cfg)
        c.test = c.det.match.test if c.det.match else None
        c.metric_list = compute(c.sig, c.det, criteria)
        c.metrics = {m.name: m for m in c.metric_list}
        c.findings = evaluate(c.name, c.test, c.det, c.metrics, criteria, c.sig, c.checks)
    except ReaderError as exc:
        c.error = str(exc)
    except Exception as exc:  # pragma: no cover - reported in the workbook
        c.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}"
    if c.error:
        c.findings.append(Finding(c.name, "-", "-", "data_identification", "-", "whole run", float("nan"),
                                  "-", "Data issue", 1.0, 5.0, "-", f"File could not be analysed: {c.error.splitlines()[0]}"))
    return c


def build_coverage(cases: List[Case]) -> List[dict]:
    got = defaultdict(list)
    for c in cases:
        if c.test:
            got[c.test.id].append(c)
    rows = []
    for t in cat.CATALOGUE:
        cs = got.get(t.id, [])
        if t.category not in cat.TIME_DOMAIN:
            status = "Not assessed by this tool (power quality)"
        elif not cs:
            status = "Not submitted"
        elif any(c.det.match.confidence == "low" for c in cs):
            status = "Received (identification uncertain)"
        else:
            status = "Received"
        if len(cs) > 1:
            status += f" - {len(cs)} files"
        labels = [f.label for c in cs for f in c.findings]
        rows.append({
            "test": t.id, "platform": t.platform, "no": t.no, "category": cat.CATEGORY_NAME[t.category],
            "conditions": t.describe(), "clause": t.clause, "pair": t.pair or "",
            "status": status, "files": ", ".join(c.name for c in cs),
            "non_compliance": labels.count("Non-compliance"), "observation": labels.count("Observation"),
            "data_issue": labels.count("Data issue"),
        })
    return rows


def build_focus(findings: List[Finding]) -> List[dict]:
    groups = defaultdict(list)
    for f in findings:
        groups[(f.rule, f.label)].append(f)
    rows = []
    for (rule, label), fs in groups.items():
        tests = sorted({f.test_id for f in fs}, key=lambda s: (s.split("-")[0], int(s.split("-")[1]) if "-" in s and s.split("-")[1].isdigit() else 0))
        cats = sorted({cat.CATEGORY_NAME.get(f.category, f.category) for f in fs})
        worst = max(fs, key=lambda f: f.criticality)
        rows.append({
            "rule": rule, "label": label, "n_findings": len(fs), "n_cases": len({f.case for f in fs}),
            "tests": ", ".join(tests), "categories": ", ".join(cats),
            "total_criticality": round(sum(f.criticality for f in fs), 1),
            "max_criticality": worst.criticality, "worst": worst.message,
            "likely_cause": LIKELY_CAUSE.get(rule, ""), "clause": worst.clause,
            "provisional": any(f.provisional for f in fs),
        })
    order = {"Non-compliance": 0, "Observation": 1, "Data issue": 2}
    rows.sort(key=lambda r: (order.get(r["label"], 3), -r["total_criticality"]))
    return rows


def run(inputs: List[str], project_path: Optional[str] = None, criteria_path: Optional[str] = None,
        progress=print) -> Results:
    project = dict(PROJECT_DEFAULTS)
    if project_path:
        project.update(load_json(project_path))
    criteria = load_json(criteria_path, "criteria_ctuil_2025.json")
    chmap = load_channel_map(project.get("channel_map"))
    det_cfg = project.get("detection", {})
    files = collect_files(inputs)
    cases = []
    for i, f in enumerate(files, 1):
        c = analyse_file(f, project, criteria, chmap, det_cfg)
        tid = c.test.id if c.test else "-"
        conf = c.det.match.confidence if (c.det and c.det.match) else "-"
        progress(f"[{i}/{len(files)}] {c.name}: {c.det.category if c.det else 'ERROR'} -> {tid} ({conf})")
        cases.append(c)

    # RMS <-> EMT comparison
    by_test = defaultdict(list)
    for c in cases:
        if c.test and c.det and c.det.match.confidence != "low":
            by_test[c.test.id].append(c)
    cmp_rows: List[CmpRow] = []
    cmp_find: List[Finding] = []
    for tid, cs in by_test.items():
        t = cat.BY_ID[tid]
        if t.platform != "RMS" or not t.pair or t.pair not in by_test:
            continue
        rows, fs = compare_pair(cs[0], by_test[t.pair][0], criteria)
        cmp_rows += rows
        cmp_find += fs

    findings = [f for c in cases for f in c.findings] + cmp_find
    return Results(project, criteria, cases, findings, cmp_rows, build_coverage(cases), build_focus(findings))
