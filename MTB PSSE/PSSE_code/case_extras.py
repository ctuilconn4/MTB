"""
case_extras.py  -  NEW FILE (CTUIL customisation of MTB PSS/E)

Reads the OPTIONAL new columns of the case sheet, the optional new row of the Settings sheet, and
the optional new keys of config.ini. Every item is optional: when it is missing or blank the value
is None (or the default written below) and the code behaves exactly as it did before.
That is why existing case sheets and config.ini files keep working unchanged.

    read_extra_columns(case, row)         called at the end of case_setup.Case.__init__
    read_extra_settings(plantSettings, inputs)   called at the end of case_setup.PlantSettings.__init__
    read_extra_config(config)             called at the end of PSSE_code.setup.ReadConfig.__init__

This file must NOT import case_setup (case_setup imports this file).
"""
from __future__ import annotations

import math
import os   # CTUIL MODIFICATION 2026-09-29 (item 5): only used by _resolve_path below


def _blank(x):
    """True for missing, NaN or empty text."""
    return x is None or (isinstance(x, float) and math.isnan(x)) or (isinstance(x, str) and x.strip() == "")


# =====================================================================================
# NEW FUNCTION  _resolve_path  -- CTUIL MODIFICATION 2026-09-29 (item 5, NEW)
#   INTENTION  : same portability fix as PSSE_code/setup.py's _resolve_config_path, duplicated here
#                (not imported) because this file must not import PSSE_code.setup -- setup.py already
#                imports read_extra_config from here, so the reverse import would be circular.
#   CALLS      : nothing outside the standard library (os).
#   GIVES      : `value` unchanged if blank or already absolute; otherwise resolved against
#                `config_dir` (the folder actually holding the config.ini being read).
#   PRECAUTION : keep this in sync with setup.py's _resolve_config_path if either ever changes.
# =====================================================================================
def _resolve_path(config_dir, value):
    if not value or os.path.isabs(value):
        return value
    return os.path.normpath(os.path.join(config_dir, value))


def _get(row, name, cast=None, default=None):
    """row[name] cast to `cast`, or `default` if the column does not exist or the cell is blank."""
    if name not in row.index:
        return default
    value = row[name]
    if _blank(value):
        return default
    return cast(value) if cast else value


# =====================================================================================
# NEW FUNCTION  read_extra_columns
#   Case sheet column       ->  attribute on Case          default when blank
#   P_POI (pu of Pn)        ->  case.P_POI                 None  (dispatch then uses P0)
#   PF                      ->  case.PF                    None  (dispatch then derives PF from Qref0)
#   PF type (lag / lead)    ->  case.PF_type               None  (lag)
#   V_POI (pu)              ->  case.V_POI                 None  (no voltage solving)
#   Dispatch mode           ->  case.Dispatch_mode         None  (config default, New_Set)
#   Q dispatch              ->  case.Q_dispatch            None  (config default, svg_first)
#   RefFlag / Fflag / Qflag ->  case.RefFlag / .Fflag / .Qflag   None (flags follow Qmode / Pmode)
#   FFR (0 or 1)            ->  case.FFR                   0
#   --- CTUIL MODIFICATION 2026-09-24 (I1/K1) ---
#   Dispatch source         ->  case.Dispatch_source        None (dispatch computed by the program,
#                               same as today) -- a .sav path, or a "module.function" / "module:function"
#                               Python hook, overriding this ONE case's P/Q; see dispatch_adapter.py's
#                               dispatch_from_source for exactly how it is used.
#   --- END CTUIL MODIFICATION 2026-09-24 ---
#   --- CTUIL MODIFICATION 2026-09-24 (J2) ---
#   SVG %                   ->  case.SVG_pct                None (falls back to config.ini's
#                               'Dispatch SVG %', same as today -- this is the per-case override)
#   P tolerance %           ->  case.P_tolerance             None (falls back to config.ini's
#                               'Dispatch tolerance %', same as today)
#   Q tolerance %           ->  case.Q_tolerance             None (falls back to P tolerance if that
#                               is given, else config.ini's 'Dispatch tolerance %' -- today P and Q
#                               share one tolerance; this lets a case ask for a different one for Q)
#   --- END CTUIL MODIFICATION 2026-09-24 ---
# =====================================================================================
def read_extra_columns(case, row):
    case.P_POI = _get(row, 'P_POI', float)
    case.PF = _get(row, 'PF', float)
    case.PF_type = _get(row, 'PF type', lambda v: str(v).strip().lower())
    case.V_POI = _get(row, 'V_POI', float)
    case.Dispatch_mode = _get(row, 'Dispatch mode', lambda v: str(v).strip())
    case.Q_dispatch = _get(row, 'Q dispatch', lambda v: str(v).strip().lower())
    case.RefFlag = _get(row, 'RefFlag', lambda v: int(float(v)))
    case.Fflag = _get(row, 'Fflag', lambda v: int(float(v)))
    case.Qflag = _get(row, 'Qflag', lambda v: int(float(v)))
    case.FFR = _get(row, 'FFR', lambda v: int(float(v)), 0)
    case.E_thevenin = None          # filled in by dispatch_with_poi_voltage when V_POI is used
    # CTUIL MODIFICATION 2026-09-24 (I1/K1): see the column table above.
    case.Dispatch_source = _get(row, 'Dispatch source', lambda v: str(v).strip())
    # CTUIL MODIFICATION 2026-09-24 (J2): see the column table above.
    case.SVG_pct = _get(row, 'SVG %', float)
    case.P_tolerance = _get(row, 'P tolerance %', float)
    case.Q_tolerance = _get(row, 'Q tolerance %', float)


# =====================================================================================
# NEW FUNCTION  read_extra_settings
#   Settings sheet row 'Qflag ICON index ( M + _ )'  ->  plantSettings.Qflag_icon_index
#   Missing row -> None (Qflag is then not written unless a case gives it; see set_ppc_flags).
# =====================================================================================
def read_extra_settings(plantSettings, inputs):
    plantSettings.Qflag_icon_index = _get(inputs, 'Qflag ICON index ( M + _ )', lambda v: int(float(v)))


# =====================================================================================
# NEW FUNCTION  read_extra_config
#   config.ini key (section [config])   ->  attribute on ReadConfig            default
#   Dispatch file choice                ->  config.dispatch_defaults['file_choice']   New_Set
#   Dispatch Q mode                     ->  config.dispatch_defaults['q_mode']        svg_first
#   Dispatch SVG %                      ->  config.dispatch_defaults['svg_pct']       100
#   Dispatch tolerance %                ->  config.dispatch_defaults['tolerance']     0.5
#   V tolerance pu                      ->  config.v_tolerance                        0.002
#   IC suspect policy (stop/skip_case/warn) -> config.ic_policy                      stop
#   Grid check policy (warn / stop)     ->  config.grid_check_policy                  warn
#   FFR template path                   ->  config.ffr_template_path                  ''
#   --- CTUIL MODIFICATION 2026-09-29 (item 2) ---
#   POI voltage dispatch (on/off)       ->  config.poi_voltage_dispatch_enabled       True
#                                        (on = default: a case with V_POI filled in gets its PoI bus
#                                        voltage targeted via dispatch_with_poi_voltage's existing
#                                        source-voltage search. off = force every case through the
#                                        plain U0-as-source path regardless of V_POI, e.g. for a
#                                        full-set before/after comparison run. See
#                                        PSSE_code/dispatch_adapter.py's dispatch_with_poi_voltage.)
#   --- CTUIL MODIFICATION 2026-09-29 (item 3) ---
#   FFR method (dyr_template/wnmod_status) -> config.ffr_method                       dyr_template
#                                        (dyr_template = default, today's behaviour: PSSE_code/
#                                        ppc_flags.py's add_case_dyr_blocks renders the FFR template
#                                        into a per-case .dyr copy. wnmod_status = toggle the FFR
#                                        model already present in the base .dyr, per case, at runtime
#                                        via psspy.wnmod_status -- see set_ffr_runtime_status.)
#   --- CTUIL MODIFICATION 2026-09-29 (item 4) ---
#   IC suspect summary log path         ->  config.ic_suspect_summary_log_path        ''
#                                        (optional override, append-only CSV: one row per case
#                                        flagged with suspect initial conditions, across every run.
#                                        Blank (default) = PSSE_code/ic_check.py's
#                                        log_ic_suspect_summary derives a portable default path from
#                                        'PSSE Project folder path' at runtime (no hardcoded absolute
#                                        path, so it works unchanged on any machine/user account).)
# =====================================================================================
def read_extra_config(config):
    p = config.parsedConf

    def get(key, cast, default):
        try:
            raw = p.get(key)
        except Exception:
            raw = None
        if raw is None or str(raw).strip() == "":
            return default
        return cast(str(raw).strip())

    config.dispatch_defaults = dict(
        file_choice=get('Dispatch file choice', str, 'New_Set'),
        q_mode=get('Dispatch Q mode', lambda s: s.lower(), 'svg_first'),
        svg_pct=get('Dispatch SVG %', float, 100.0),
        tolerance=get('Dispatch tolerance %', float, 0.5),
    )
    config.v_tolerance = get('V tolerance pu', float, 0.002)
    config.ic_policy = get('IC suspect policy', lambda s: s.lower(), 'stop')
    config.grid_check_policy = get('Grid check policy', lambda s: s.lower(), 'warn')
    # CTUIL MODIFICATION 2026-09-29 (item 5): FFR template path may now be RELATIVE (resolved against
    # this config.ini's own folder) -- see _resolve_path above and setup.py's _resolve_config_path.
    _config_dir = os.path.dirname(os.path.abspath(config.config_file))
    config.ffr_template_path = _resolve_path(_config_dir, get('FFR template path', str, ''))
    # CTUIL MODIFICATION 2026-09-29 (item 2): see the config table above.
    config.poi_voltage_dispatch_enabled = get('POI voltage dispatch', lambda s: s.lower() != 'off', True)
    # CTUIL MODIFICATION 2026-09-29 (item 3): see the config table above.
    config.ffr_method = get('FFR method', lambda s: s.lower(), 'dyr_template')
    # CTUIL MODIFICATION 2026-09-29 (item 4): see the config table above. Also resolved via
    # _resolve_path, in case an explicit override is given as a relative path.
    config.ic_suspect_summary_log_path = _resolve_path(_config_dir, get('IC suspect summary log path', str, ''))
    # --- CTUIL MODIFICATION 2026-10-14 (seven cases, NEW) --- see PSSE_code/seven_cases_link.py.
    #   Use seven cases (on/off)        -> config.seven_cases_enabled     True  (cases matching one of the seven operating
    #                                      points start from the converged seven-case file instead of their own dispatch)
    #   Seven cases folder              -> config.seven_cases_folder      ''    (blank = <PSSE Project folder path>/seven_cases)
    #   Overwrite seven cases (on/off)  -> config.seven_cases_overwrite   False (on = prepare the needed files again)
    config.seven_cases_enabled = get('Use seven cases', lambda s: s.lower() != 'off', True)
    config.seven_cases_folder = _resolve_path(_config_dir, get('Seven cases folder', str, ''))
    config.seven_cases_overwrite = get('Overwrite seven cases', lambda s: s.lower() == 'on', False)
    # --- END CTUIL MODIFICATION 2026-10-14 ---
