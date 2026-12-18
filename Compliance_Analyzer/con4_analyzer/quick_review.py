"""
One-screen plain-text review: one line per issue, worst first.
Readable in Notepad / any editor / e-mail body. Also printed to the console.
"""
from __future__ import annotations

import os
import textwrap
from collections import Counter

from . import catalogue as cat
from .rules import LIKELY_CAUSE

ORDER = {"Non-compliance": 0, "Observation": 1, "Data issue": 2}
HEAD = {"Non-compliance": "NON-COMPLIANCE", "Observation": "OBSERVATION", "Data issue": "DATA / SET-UP ISSUES"}


def _short(t, n):
    return t if len(t) <= n else t[: n - 1] + "~"


def _where(rule):
    s = LIKELY_CAUSE.get(rule, "")
    return s.split(":", 1)[1].strip() if ":" in s else s


def build(res) -> str:
    finds = sorted(res.findings, key=lambda f: (ORDER.get(f.label, 3), -f.criticality))
    n = Counter(f.label for f in finds)
    case_test = {c.name: c.test for c in res.cases}
    lines = [
        f"CON-4 QUICK REVIEW | {res.project.get('project_name', '')}",
        f"{len(res.cases)} files | {n.get('Non-compliance', 0)} non-compliance | "
        f"{n.get('Observation', 0)} observation | {n.get('Data issue', 0)} data issue",
        "Flags only - not a compliance certificate. Final decision: CTUIL.  (* = provisional limit)",
        "",
    ]
    for lab in ("Non-compliance", "Observation", "Data issue"):
        fs = [f for f in finds if f.label == lab]
        if not fs:
            continue
        lines.append(f"{HEAD[lab]} ({len(fs)})")
        for f in fs:
            t = case_test.get(f.case) or cat.BY_ID.get(f.test_id)
            what = _short(t.describe(), 38) if t else f.case
            msg = f.message + (" *" if f.provisional else "")
            lines.append(f"  {f.test_id:<7} {what:<38}  {msg}")
            if lab != "Data issue" and _where(f.rule):
                lines.append(f"  {'':<7} {'':<38}  -> {_short(_where(f.rule), 90)}")
        lines.append("")
    clean = sorted({c.test.id for c in res.cases if c.test} - {f.test_id for f in finds},
                   key=lambda s: (s.split('-')[0], int(s.split('-')[1])))
    if clean:
        lines.append("NO ISSUE FLAGGED")
        lines += ["  " + l for l in textwrap.wrap(", ".join(clean), 100)]
        lines.append("")
    td = [r for r in res.coverage if not r["status"].startswith("Not assessed")]
    missing = [r["test"] for r in td if r["status"].startswith("Not submitted")]
    lines.append(f"NOT SUBMITTED: {len(missing)} of {len(td)} time-domain tests "
                 f"(EMT {sum(m.startswith('EMT') for m in missing)}, RMS {sum(m.startswith('RMS') for m in missing)})"
                 " - full list in the Coverage section of the HTML/Excel report")
    return "\n".join(lines) + "\n"


def write_quick(res, path: str) -> str:
    txt = build(res)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(txt)
    return path
