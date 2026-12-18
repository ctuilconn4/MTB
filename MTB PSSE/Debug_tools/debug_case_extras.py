"""
debug_case_extras.py  -  isolated test bench for PSSE_code/case_extras.py

Covers:
    read_extra_columns(case, row)         (row = one pandas Series, a case-sheet row)
    read_extra_settings(plantSettings, inputs)   (inputs = one pandas Series, the Settings-sheet row)
    read_extra_config(config)             (config = object with a .parsedConf mapping-like reader)

All three are PURE Python + pandas (no psspy, no PSS/E needed).

HOW TO USE -- edit SAMPLE_* below, then:  python Debug_tools/debug_case_extras.py
The case-sheet / Settings-sheet columns read here are OPTIONAL: a real case sheet that does not
have them yet keeps working (every value comes back None / a default), which is exactly what
SAMPLE_ROW_BLANK demonstrates.
"""
from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from _debug_common import section, kv, make_case, make_plant_settings, make_config
from PSSE_code.case_extras import read_extra_columns, read_extra_settings, read_extra_config

# =========================================================================================
# SAMPLE PARAMETERS -- edit these. A pandas Series stands in for one row of the case sheet /
# Settings sheet, exactly what case_setup.py hands these functions.
# =========================================================================================
SAMPLE_ROW_FILLED = pd.Series({
    'P_POI': 0.55, 'PF': 0.95, 'PF type': 'Lead', 'V_POI': 1.02,
    'Dispatch mode': 'Pre_Set', 'Q dispatch': 'Prorata',
    'RefFlag': 2, 'Fflag': 0, 'Qflag': 1, 'FFR': 1,
})

# Same columns, but exactly what an OLD case sheet (written before this customisation existed)
# looks like: the columns are simply absent.
SAMPLE_ROW_BLANK = pd.Series({'rank': 1, 'Name': 'Old_style_case'})

# A case-sheet row where the CTUIL columns exist but some cells were left empty in Excel
# (NaN, exactly what pandas gives you for a blank cell).
SAMPLE_ROW_PARTIAL = pd.Series({'P_POI': float('nan'), 'PF': 0.9, 'PF type': '', 'FFR': None})

SAMPLE_SETTINGS_ROW_FILLED = pd.Series({'Qflag ICON index ( M + _ )': 34})
SAMPLE_SETTINGS_ROW_BLANK = pd.Series({'Projectname': 'SampleProject'})   # no Qflag row at all


def _mock_config(overrides: dict):
    """A stand-in for PSSE_code.setup.ReadConfig, just enough for read_extra_config: a
    .parsedConf object with .get(key) like configparser's SectionProxy."""
    class _Section(dict):
        def get(self, key, fallback=None):
            return dict.get(self, key, fallback)
    return SimpleNamespace(parsedConf=_Section(overrides))


# =====================================================================================
def debug_read_extra_columns_filled():
    section("read_extra_columns(case, row)  -- every optional column present and filled in")
    case = make_case(rank=18)
    kv(row=SAMPLE_ROW_FILLED.to_dict())
    read_extra_columns(case, SAMPLE_ROW_FILLED)
    kv(P_POI=case.P_POI, PF=case.PF, PF_type=case.PF_type, V_POI=case.V_POI,
       Dispatch_mode=case.Dispatch_mode, Q_dispatch=case.Q_dispatch,
       RefFlag=case.RefFlag, Fflag=case.Fflag, Qflag=case.Qflag, FFR=case.FFR, E_thevenin=case.E_thevenin)
    # SAMPLE OUTPUT (verified):
    #   P_POI = 0.55   PF = 0.95   PF_type = 'lead'   V_POI = 1.02
    #   Dispatch_mode = 'Pre_Set'   Q_dispatch = 'prorata'
    #   RefFlag = 2   Fflag = 0   Qflag = 1   FFR = 1   E_thevenin = None


# =====================================================================================
def debug_read_extra_columns_blank():
    section("read_extra_columns -- OLD case sheet: none of the optional columns exist")
    case = make_case(rank=1)
    kv(row=SAMPLE_ROW_BLANK.to_dict())
    read_extra_columns(case, SAMPLE_ROW_BLANK)
    kv(P_POI=case.P_POI, PF=case.PF, Dispatch_mode=case.Dispatch_mode, FFR=case.FFR)
    # SAMPLE OUTPUT (verified -- this is exactly why old case sheets keep working unchanged):
    #   P_POI = None   PF = None   Dispatch_mode = None   FFR = 0


# =====================================================================================
def debug_read_extra_columns_partial():
    section("read_extra_columns -- columns exist but some cells are blank / NaN in Excel")
    case = make_case(rank=19)
    kv(row=SAMPLE_ROW_PARTIAL.to_dict())
    read_extra_columns(case, SAMPLE_ROW_PARTIAL)
    kv(P_POI=case.P_POI, PF=case.PF, PF_type=case.PF_type, FFR=case.FFR)
    # SAMPLE OUTPUT (verified -- NaN, '' and None all count as "blank" -> the default is used):
    #   P_POI = None   PF = 0.9   PF_type = None   FFR = 0


# =====================================================================================
def debug_read_extra_settings():
    section("read_extra_settings(plantSettings, inputs)")
    for label, row in [("Qflag row present", SAMPLE_SETTINGS_ROW_FILLED),
                       ("Qflag row absent", SAMPLE_SETTINGS_ROW_BLANK)]:
        ps = make_plant_settings()
        read_extra_settings(ps, row)
        kv(scenario=label, Qflag_icon_index=ps.Qflag_icon_index)
    # SAMPLE OUTPUT (verified):
    #   scenario = 'Qflag row present'   Qflag_icon_index = 34
    #   scenario = 'Qflag row absent'    Qflag_icon_index = None


# =====================================================================================
def debug_read_extra_config():
    section("read_extra_config(config)")
    config_filled = _mock_config({
        'Dispatch file choice': 'Pre_Set', 'Dispatch Q mode': 'Prorata', 'Dispatch SVG %': '80',
        'Dispatch tolerance %': '1.0', 'V tolerance pu': '0.005', 'IC suspect policy': 'Warn',
        'Grid check policy': 'Stop', 'FFR template path': r'C:\ffr_template.dyr',
    })
    read_extra_config(config_filled)
    kv(dispatch_defaults=config_filled.dispatch_defaults, v_tolerance=config_filled.v_tolerance,
       ic_policy=config_filled.ic_policy, grid_check_policy=config_filled.grid_check_policy,
       ffr_template_path=config_filled.ffr_template_path)

    config_blank = _mock_config({})              # an old config.ini with none of the new keys
    read_extra_config(config_blank)
    kv(dispatch_defaults_DEFAULTS=config_blank.dispatch_defaults, v_tolerance_DEFAULT=config_blank.v_tolerance,
       ic_policy_DEFAULT=config_blank.ic_policy, grid_check_policy_DEFAULT=config_blank.grid_check_policy)
    # SAMPLE OUTPUT (verified):
    #   dispatch_defaults = {'file_choice': 'Pre_Set', 'q_mode': 'prorata', 'svg_pct': 80.0, 'tolerance': 1.0}
    #   v_tolerance = 0.005   ic_policy = 'warn'   grid_check_policy = 'stop'
    #   ffr_template_path = 'C:\\ffr_template.dyr'
    #   dispatch_defaults_DEFAULTS = {'file_choice': 'New_Set', 'q_mode': 'svg_first', 'svg_pct': 100.0, 'tolerance': 0.5}
    #   v_tolerance_DEFAULT = 0.002   ic_policy_DEFAULT = 'stop'   grid_check_policy_DEFAULT = 'warn'


if __name__ == "__main__":
    debug_read_extra_columns_filled()
    debug_read_extra_columns_blank()
    debug_read_extra_columns_partial()
    debug_read_extra_settings()
    debug_read_extra_config()
