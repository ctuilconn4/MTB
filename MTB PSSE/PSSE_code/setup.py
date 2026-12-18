'''
This module contains classes and functions for the setup of the PSSE environment and related simulations.
Main features:
    - Flexible reading/parsing of config.ini file for paths and settings. This file is filled out by the user via the interface.
    - Case file preparation: copy base models, organize per-case folders for simulation runs.
    - Result file management: moving, deleting, formatting results as needed.
    - PSSE results post-processing: conversion from raw output to processed CSV including sequence, phase, and DQ currents/voltages.
    - DYR file editing: append or remove measurement block configuration lines.
    - Utility functions for file/folder handling.

Key Classes:
    - ReadConfig: Handles project configuration file parsing and provides convenient access to relevant paths.
    - PSSESequenceData: Loads and post-processes PSSE simulation output, computes derived signals (phase and sequence quantities).

Key Functions:
    - setup_case_files, delete_case_folder, move_result_file: Manage case simulation folders and files.
    - path_definition, copy_file_repo, cleanup_list_file: Utility routines for file system tasks.
    - psse_results_preparation, csv_adaptation_psse: Transform PSSE output raw CSV to analysis template.
    - append_data_to_dyr_file, remove_lines_from_dyr_file: Inject/remove block lines in DYR input files.

Dependencies:
    - configparser, pandas, numpy, os, shutil
'''

# --------- Necessary packages ---------  
from __future__ import annotations 
import os
import sys
import shutil
from configparser import ConfigParser
import pandas as pd
import numpy as np
from typing import List, Tuple

# --------- Directory definition to navigate into the subfolders --------- 
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, os.pardir))
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

# --------- Import necessary files --------- 
import case_setup as cs

# --- CTUIL CHANGE 12 (NEW): reader of the OPTIONAL new config.ini keys (dispatch defaults, tolerances, policies) ---
# Every key is optional; a config.ini without them behaves as before. See PSSE_code/case_extras.py.
from PSSE_code.case_extras import read_extra_config
# --- END CTUIL CHANGE 12 ---

# ---------  Setup class definition --------- 
CONFIG_PATH = os.path.join(CURRENT_DIR, "config.ini")


# =====================================================================================
# NEW FUNCTION  _resolve_config_path  -- CTUIL MODIFICATION 2026-09-29 (item 5, NEW)
#   INTENTION  : make config.ini portable across machines/user accounts/drive letters, without
#                breaking any existing config.ini that still uses absolute paths. This project folder
#                is kept in sync (e.g. via OneDrive) across more than one computer, each of which
#                mounts it under a DIFFERENT absolute path (e.g. C:/Users/yvmsp/... on one machine,
#                C:/Users/YASH/OneDrive/Desktop/CTUIL_CONN4/.../mtb_psse_dea_v3.0 on another) -- a
#                path typed once into config.ini as an absolute string only ever works on the one
#                machine it was typed for.
#   CALLS      : nothing outside the standard library (os).
#   GIVES      : `value` unchanged if it is blank or already an absolute path (today's exact
#                behaviour -- a config.ini using absolute paths keeps working exactly as before,
#                nothing forces you to switch). If `value` is a RELATIVE path (e.g. 'testcases.xlsx',
#                or '.' for the project folder itself), returns it resolved against `base_dir`.
#   PRECAUTION : `base_dir` must be the folder that actually holds the config.ini being read (see its
#                call sites below, which use os.path.dirname(os.path.abspath(self.config_file)) --
#                the REAL path config.ini was opened from, not CURRENT_DIR, so this is correct even
#                when config_path is passed in explicitly from elsewhere). 'PSSE Location' (the PSS/E
#                software install path) deliberately does NOT go through this function -- that is a
#                genuinely per-machine system path, unrelated to where this project folder lives, and
#                must stay whatever absolute path each machine's own PSS/E installation actually uses.
# =====================================================================================
def _resolve_config_path(base_dir: str, value: str) -> str:
    if not value or os.path.isabs(value):
        return value
    return os.path.normpath(os.path.join(base_dir, value))


class ReadConfig:
    '''
    Class corresponding to the config specified by the user (e.g. file and folder location)
    '''
    def __init__(self, config_path=None) -> None:
        self.cp = ConfigParser(allow_no_value=True)

        # Verification of the existence of the file
        if config_path and os.path.exists(config_path):
            config_file = config_path
        elif os.path.exists('config.ini'):
            config_file = 'config.ini'
        else:
            raise FileNotFoundError(
                "No config.ini found! Please place the config.ini in the project folder or specify its path."
            )
        self.config_file = config_file

        # Lecture of the config file
        self.cp.read(config_file)
        self.parsedConf = self.cp['config']

        # CTUIL MODIFICATION 2026-09-29 (item 5): base_dir used by _resolve_config_path below, so a
        # RELATIVE path in config.ini resolves against wherever THIS config.ini actually is on THIS
        # machine, not against CURRENT_DIR (PSSE_code/) or any other assumed location.
        _config_dir = os.path.dirname(os.path.abspath(self.config_file))

        # Folder location for the simulations 
        # OLD: self.FolderPathPSSE = str(self.parsedConf['PSSE Project folder path'])
        self.FolderPathPSSE = _resolve_config_path(_config_dir, str(self.parsedConf['PSSE Project folder path']))
        self.ResultPathPSSE = os.path.join(self.FolderPathPSSE, 'PSSE_results')
        # Input file location
        # OLD: self.sheetPath = str(self.parsedConf['Casesheet path'])
        self.sheetPath = _resolve_config_path(_config_dir, str(self.parsedConf['Casesheet path']))

        self.volley = int(self.parsedConf['Volley'])

        # Location of the PSSE software (left absolute-only -- see _resolve_config_path's docstring)
        self.PSSEPath = str(self.parsedConf['PSSE Location'])

        # Location of the PSSE model files (.sav and .dyr files)
        # OLD: self.PathBaseModelPSSEsav = str(self.parsedConf['File PSSE base sav path'])
        # OLD: self.PathBaseModelPSSEdyr = str(self.parsedConf['File PSSE base dyr path'])
        self.PathBaseModelPSSEsav = _resolve_config_path(_config_dir, str(self.parsedConf['File PSSE base sav path']))
        self.PathBaseModelPSSEdyr = _resolve_config_path(_config_dir, str(self.parsedConf['File PSSE base dyr path']))

        # Directory of the DLL models, provided by the manufacturers, optional
        self.DLLDirectory = self.FolderPathPSSE
        if self.DLLDirectory == '':
            self.DLLDirectory = None
        self.dllPathDirs: List[Tuple[str, str]] = []
        if self.DLLDirectory and os.path.isdir(self.DLLDirectory):
            for fname in os.listdir(self.DLLDirectory):
                if fname.lower().endswith('.dll'):
                    full_path = os.path.join(self.DLLDirectory, fname)
                    self.dllPathDirs.append((fname, full_path))

        # --- CTUIL CHANGE 12 (NEW): optional keys 'Dispatch file choice', 'Dispatch Q mode', 'Dispatch SVG %', ---
        # --- 'Dispatch tolerance %', 'V tolerance pu', 'IC suspect policy', 'Grid check policy',            ---
        # --- 'FFR template path'. Missing keys get the defaults listed in case_extras.read_extra_config.    ---
        read_extra_config(self)
        # --- END CTUIL CHANGE 12 ---

class PSSESequenceData:
    """
    Class to load PSSE sequence output data and calculate
    phase/sequence currents and voltages, in per-unit or absolute.
    """
    required_columns = [
        "U1M", "U1ANGLE", "U2M", "U2ANGLE", "U0M", "U0ANGLE",
        "I1M", "I1ANGLE", "I2M", "I2ANGLE", "I0M", "I0ANGLE", "FPOC", "PPOC", "QPOC"
    ]

    def __init__(self, df, plantSettings):
        """
        df: pandas DataFrame with output columns from PSSE
        plantSettings: object with Pn, Un, S_base, Freq
        """
        self.df = df.copy()
        # === CRITICAL LINE: STRIP ALL COLUMN NAMES ===
        self.df.columns = self.df.columns.str.strip()
        self.pn = plantSettings.Pn
        self.Vbase = plantSettings.Un
        self.Sbase = plantSettings.S_base
        self.freq  = plantSettings.Freq
        self.generators = plantSettings.Generators
        self.validate_columns()
        self.calculate_all()
        self.calculate_generator_channels()

    def validate_columns(self):
        # Map all required columns (case-insensitive) to what is present in the DataFrame
        cols = {c.lower(): c for c in self.df.columns}
        mapping = {}
        for col in self.required_columns:
            key = col.lower()
            if key in cols:
                mapping[key] = cols[key]
            else:
                raise ValueError(f"Missing required column: {col}")
        self.colmap = mapping


    @staticmethod
    def mag_angle_to_rect(mag, ang_deg):
        ang_rad = np.deg2rad(ang_deg)
        return mag * np.cos(ang_rad), mag * np.sin(ang_rad)

    def calculate_all(self):
        d = self.df
        sys_plant_factor = self.Sbase / self.pn 
        ibase = self.pn / self.Vbase / np.sqrt(3)
        # Complex voltages
        d["u1r"], d["u1i"] = self.mag_angle_to_rect(d[self.colmap["u1m"]], d[self.colmap["u1angle"]])
        d["u2r"], d["u2i"] = self.mag_angle_to_rect(d[self.colmap["u2m"]], d[self.colmap["u2angle"]])
        d["u0r"], d["u0i"] = self.mag_angle_to_rect(d[self.colmap["u0m"]], d[self.colmap["u0angle"]])
        # Complex currents
        i1r, i1i = self.mag_angle_to_rect(d[self.colmap["i1m"]], d[self.colmap["i1angle"]])
        d["i1r"] = i1r * sys_plant_factor
        d["i1i"] = i1i * sys_plant_factor

        i2r, i2i = self.mag_angle_to_rect(d[self.colmap["i2m"]], d[self.colmap["i2angle"]])
        d["i2r"] = i2r * sys_plant_factor
        d["i2i"] = i2i * sys_plant_factor

        i0r, i0i = self.mag_angle_to_rect(d[self.colmap["i0m"]], d[self.colmap["i0angle"]])
        d["i0r"] = i0r * sys_plant_factor
        d["i0i"] = i0i * sys_plant_factor

        # Symmetrical to phase
        sqrt3 = np.sqrt(3.0)
        # Currents
        d["iar"] = d["i0r"] + d["i1r"] + d["i2r"]
        d["iai"] = d["i0i"] + d["i1i"] + d["i2i"]
        d["ibr"] = (
            d["i0r"] - 0.5 * (d["i1r"] - sqrt3 * d["i1i"])
            - 0.5 * (d["i2r"] + sqrt3 * d["i2i"])
        )
        d["ibi"] = (
            d["i0i"] - 0.5 * (sqrt3 * d["i1r"] + d["i1i"])
            + 0.5 * (sqrt3 * d["i2r"] - d["i2i"])
        )
        d["icr"] = (
            d["i0r"] - 0.5 * (d["i1r"] + sqrt3 * d["i1i"])
            - 0.5 * (d["i2r"] - sqrt3 * d["i2i"])
        )
        d["ici"] = (
            d["i0i"] - 0.5 * (-sqrt3 * d["i1r"] + d["i1i"])
            + 0.5 * (-sqrt3 * d["i2r"] - d["i2i"])
        )

        # Currents per-unit
        d["Ia_pu"] = np.sqrt(d["iar"]**2 + d["iai"]**2)
        d["Ib_pu"] = np.sqrt(d["ibr"]**2 + d["ibi"]**2) 
        d["Ic_pu"] = np.sqrt(d["icr"]**2 + d["ici"]**2) 

        # Voltages
        d["vagr"] = d["u0r"] + d["u1r"] + d["u2r"]
        d["vagi"] = d["u0i"] + d["u1i"] + d["u2i"]
        d["vbgr"] = (
            d["u0r"] - 0.5 * (d["u1r"] - sqrt3 * d["u1i"])
            - 0.5 * (d["u2r"] + sqrt3 * d["u2i"])
        )
        d["vbgi"] = (
            d["u0i"] - 0.5 * (sqrt3 * d["u1r"] + d["u1i"])
            + 0.5 * (sqrt3 * d["u2r"] - d["u2i"])
        )
        d["vcgr"] = (
            d["u0r"] - 0.5 * (d["u1r"] + sqrt3 * d["u1i"])
            - 0.5 * (d["u2r"] - sqrt3 * d["u2i"])
        )
        d["vcgi"] = (
            d["u0i"] - 0.5 * (-sqrt3 * d["u1r"] + d["u1i"])
            + 0.5 * (-sqrt3 * d["u2r"] - d["u2i"])
        )

        # Voltages per-unit (to ground)
        d["Vag_pu"] = np.sqrt(d["vagr"]**2 + d["vagi"]**2) 
        d["Vbg_pu"] = np.sqrt(d["vbgr"]**2 + d["vbgi"]**2)
        d["Vcg_pu"] = np.sqrt(d["vcgr"]**2 + d["vcgi"]**2) 
        # Line-to-line voltages
        d["Vab_pu"] = np.sqrt((d["vagr"]-d["vbgr"])**2 + (d["vagi"]-d["vbgi"])**2) / sqrt3
        d["Vbc_pu"] = np.sqrt((d["vbgr"]-d["vcgr"])**2 + (d["vbgi"]-d["vcgi"])**2) / sqrt3
        d["Vca_pu"] = np.sqrt((d["vcgr"]-d["vagr"])**2 + (d["vcgi"]-d["vagi"])**2) / sqrt3

        # Sequence voltage magnitudes
        d["pos_Vmag_pu"] = np.sqrt(d["u1r"]**2 + d["u1i"]**2) 
        d["neg_Vmag_pu"] = np.sqrt(d["u2r"]**2 + d["u2i"]**2) 
        # Sequence current magnitudes
        d["pos_Imag_pu"] = np.sqrt(d["i1r"]**2 + d["i1i"]**2) 
        d["neg_Imag_pu"] = np.sqrt(d["i2r"]**2 + d["i2i"]**2) 

        # DQ currents
        def safe_div(a, b): return a / np.maximum(b, 1e-5) 
        pos_modu = np.sqrt(d["u1r"] ** 2 + d["u1i"] ** 2)
        neg_modu = np.sqrt(d["u2r"] ** 2 + d["u2i"] ** 2)
        d["pos_Id_pu"] = safe_div(d["u1r"] * d["i1r"] + d["u1i"] * d["i1i"], pos_modu) 
        d["neg_Id_pu"] = safe_div(d["u2r"] * d["i2r"] + d["u2i"] * d["i2i"], neg_modu) 
        d["pos_Iq_pu"] = -safe_div(d["u1r"] * d["i1i"] - d["u1i"] * d["i1r"], pos_modu) 
        d["neg_Iq_pu"] = -safe_div(d["u2r"] * d["i2i"] - d["u2i"] * d["i2r"], neg_modu) 

        # Active and reactive power
        d["ppoc"] = d[self.colmap["ppoc"]] / self.pn
        d["qpoc"] = d[self.colmap["qpoc"]] / self.pn

        # Frequency
        d["fpoc"] = (d[self.colmap["fpoc"]] + 1) * self.freq

    def calculate_generator_channels(self):
        '''
        Per-generator electrical power (P), reactive power (Q), terminal voltage (Vt)
        and terminal current (It), named per cs.generator_channel_name(). Raw P/Q
        channels are normalized to per-unit of each generator's own MBASE (the same
        base used to dispatch that generator in load_psse_model); Vt/It channels are
        PSS/E machine quantities already reported in per-unit and are passed through.
        Missing channels (e.g. fewer generators than expected) are skipped, not errored.
        '''
        d = self.df
        cols = {c.lower(): c for c in d.columns}

        for idx, gen in enumerate(self.generators, start=1):
            p_col = cols.get(cs.generator_channel_name(idx, 'p').lower())
            q_col = cols.get(cs.generator_channel_name(idx, 'q').lower())
            vt_col = cols.get(cs.generator_channel_name(idx, 'vt').lower())
            it_col = cols.get(cs.generator_channel_name(idx, 'it').lower())

            if p_col is not None and gen.mbase:
                d[f'g{idx}_P_pu'] = d[p_col]*self.Sbase / gen.mbase
            if q_col is not None and gen.mbase:
                d[f'g{idx}_Q_pu'] = d[q_col]*self.Sbase / gen.mbase
            if vt_col is not None:
                d[f'g{idx}_Vt_pu'] = d[vt_col]
            if it_col is not None:
                d[f'g{idx}_It_pu'] = d[it_col]

    def get_results(self, columns=None):
        """
        Return the DataFrame with all calculated columns.
        Optionally restrict to provided columns.
        """
        if columns is not None:
            return self.df[columns]
        return self.df

    @classmethod
    def from_csv(cls, filename, plantSettings, **read_csv_kwargs):
        """
        Convenience to read from CSV.
        """
        df = pd.read_csv(filename, **read_csv_kwargs)
        # Clean column names here as well (optional)
        df.columns = df.columns.str.strip()
        return cls(df, plantSettings)

# --------- Setup functions definition --------- 

def setup_case_files(folder_path: str, case: cs.Case, psse_model_dyr_path: str, psse_model_sav_path: str):
    '''
        Function to create a folder for each case (based on the rank) to make the simulation and get the results
        For PSSE, the base case models must be copied in each case folder with the case ID added to the file name
        Return a status message
    '''
    # Check that PSSE model source files exist
    if not os.path.isfile(psse_model_sav_path):
        raise FileNotFoundError(f"SAV file does not exist: {psse_model_sav_path}")

    if not os.path.isfile(psse_model_dyr_path):
        raise FileNotFoundError(f"DYR file does not exist: {psse_model_dyr_path}")
    
    try:
        # Create the folder where all the cases and results will be saved
        project_folder = os.path.join(folder_path, 'PSSE_cases')
        os.makedirs(project_folder, exist_ok=True)

        # Define and create case folder using rank
        case_folder_path = os.path.join(project_folder, f"case_{case.rank}")
        os.makedirs(case_folder_path, exist_ok=True)

        # Get base file name without extension for .sav and .dyr
        base_sav_name = os.path.splitext(os.path.basename(psse_model_sav_path))[0]  # e.g., "MTB"
        base_dyr_name = os.path.splitext(os.path.basename(psse_model_dyr_path))[0]

        # Compose the new file names including the case ID/rank
        sav_case_name = f"{base_sav_name}_{case.rank}.sav"  # e.g., MTB_case_5.sav
        dyr_case_name = f"{base_dyr_name}_{case.rank}.dyr"  # e.g., MTB_case_5.dyr

        psse_sav_case_path = os.path.join(case_folder_path, sav_case_name)
        psse_dyr_case_path = os.path.join(case_folder_path, dyr_case_name)

        # Copy the files (.sav and .dyr) to the case_folder
        shutil.copy(psse_model_sav_path, psse_sav_case_path)
        shutil.copy(psse_model_dyr_path, psse_dyr_case_path)

        # Verify target files exist after copy
        if not os.path.isfile(psse_sav_case_path):
            raise IOError(f"Failed to copy SAV file to {psse_sav_case_path}")
        if not os.path.isfile(psse_dyr_case_path):
            raise IOError(f"Failed to copy DYR file to {psse_dyr_case_path}")

        status_msg = f"Case folder for rank {case.rank} created. Files: {sav_case_name}, {dyr_case_name}"

        return psse_sav_case_path, psse_dyr_case_path, case_folder_path, status_msg

    except Exception as e:
        return None, None, None, f"Failed to setup case folder for rank {case.rank}: {str(e)}"

def delete_case_folder(folder_path: str, case: cs.Case):
    '''
        Deletes the folder for a specific case based on the rank.

        Inputs:
            - folder_path: root path where case folders are stored
            - rank: rank number of the case whose folder should be deleted

        Returns a status message.
    '''
    try:
        case_folder = os.path.join(folder_path, f"case_{case.rank}")

        if os.path.exists(case_folder):
            shutil.rmtree(case_folder)
            return f"Case folder for rank {case.rank} has been deleted successfully."
        else:
            return f"No case folder found for rank {case.rank} to delete."

    except Exception as e:
        return f"Failed to delete case folder for rank {case.rank}: {str(e)}"
    
def move_result_file(case_folder_path: str, result_filename: str, result_dest_folder_path: str):
    '''
        Moves a result file from a specific case folder to a shared "Results" folder.

        Inputs:
            - folder_path: root path where case folders are stored
            - rank: rank number of the case (used to locate the correct case folder)
            - result_filename: name of the result file to move (e.g., 'result.out')
            - result_dest_folder_path: path to the common Results folder where files should be collected

        Returns a status message.
    '''
    try:

        if result_filename == None:
           return f"Result file is not existing."
         
        # Build full source path
        source_path = os.path.join(case_folder_path, result_filename)

        # Ensure destination folder exists
        os.makedirs(result_dest_folder_path, exist_ok=True)

        # Build destination path
        dest_filename = result_filename
        dest_path = os.path.join(result_dest_folder_path, dest_filename)

        # Check if result file exists
        if not os.path.exists(source_path):
            return f"Result file '{result_filename}' not found in folder '{case_folder_path}'."
        
        # Move the file
        shutil.move(source_path, dest_path)

    except Exception as e:
        return f"Failed to move result file from {case_folder_path}: {str(e)}"
    
def path_definition(config: ReadConfig):

    # Get the paths from config.ini   
    mtb_code_path = config.FolderPathPSSE
    result_path = config.ResultPathPSSE
    psse_mtb_sav_path = config.PathBaseModelPSSEsav
    psse_mtb_dyr_path = config.PathBaseModelPSSEdyr

    return mtb_code_path, result_path, psse_mtb_sav_path, psse_mtb_dyr_path

def copy_file_repo(file_path):
        """Copy file to working directory if not already present. Returns just the filename."""       
        if os.path.exists(file_path):
            filename = os.path.basename(file_path)
            if not os.path.exists(filename):
                shutil.copy(file_path, filename)
            return filename
        
        else:
            print("[ERROR] -- File to copy not found.")  
       

def cleanup_list_file(file_list):
        """Remove PLB file from the working directory if it exists."""
        if file_list == []:
            pass
        
        else:
            for file_path in file_list:
                print(f"file_path: {file_path} (type: {type(file_path)})")
                filename = os.path.basename(file_path)
                try:
                    os.remove(filename)
                    
                except FileNotFoundError:
                    pass

def psse_results_preparation(file_name: str, case: cs.Case, plantSettings: cs.PlantSettings):
    """
    Prepares PSSE results by adapting the CSV format and computing positive/negative sequences.
    Overwrites the result file with updated values.
    """
    # Load CSV and calculate all derived quantities:
    
    if not file_name or not os.path.exists(file_name):
        raise FileNotFoundError(f'CSV file not found: {file_name}')
    
    raw = pd.read_csv(file_name, skiprows=1)
    psse_df = PSSESequenceData(raw, plantSettings).get_results()  

    # Mapping of the PSSE results name and the one used for the plotting, similar to PSSE
    reverse_mapping = {
        "b:tnow in s": "Time(s)",
        "meas\s:Ia_pu": "Ia_pu",
        "meas\s:Ib_pu": "Ib_pu",
        "meas\s:Ic_pu": "Ic_pu",
        "meas\s:Vab_pu": "Vab_pu",
        "meas\s:Vag_pu": "Vag_pu",
        "meas\s:Vbc_pu": "Vbc_pu",
        "meas\s:Vbg_pu": "Vbg_pu",
        "meas\s:Vca_pu": "Vca_pu",
        "meas\s:Vcg_pu": "Vcg_pu",
        "meas\s:f_hz": "fpoc",
        "meas\s:neg_Id_pu": "neg_Id_pu",
        "meas\s:neg_Imag_pu": "neg_Imag_pu",
        "meas\s:neg_Iq_pu": "neg_Iq_pu",
        "meas\s:neg_Vmag_pu": "neg_Vmag_pu",
        "meas\s:pos_Id_pu": "pos_Id_pu",
        "meas\s:pos_Imag_pu": "pos_Imag_pu",
        "meas\s:pos_Iq_pu": "pos_Iq_pu",
        "meas\s:pos_Vmag_pu": "pos_Vmag_pu",
        "meas\s:ppoc_pu": "ppoc",
        "meas\s:qpoc_pu": "qpoc",
    }

    output_cols = [
        "b:tnow in s", "meas\s:Ia_pu", "meas\s:Ib_pu", "meas\s:Ic_pu", "meas\s:Vab_pu", "meas\s:Vag_pu", "meas\s:Vbc_pu",
        "meas\s:Vbg_pu", "meas\s:Vca_pu", "meas\s:Vcg_pu", "meas\s:f_hz", "meas\s:neg_Id_pu", "meas\s:neg_Imag_pu",
        "meas\s:neg_Iq_pu", "meas\s:neg_Vmag_pu", "meas\s:pos_Id_pu", "meas\s:pos_Imag_pu", "meas\s:pos_Iq_pu",
        "meas\s:pos_Vmag_pu", "meas\s:ppoc_pu", "meas\s:qpoc_pu"
    ]

    # Per-generator P/Q/terminal-voltage/terminal-current columns (only present
    # when the corresponding generator's raw channels were computed in
    # PSSESequenceData.calculate_generator_channels). idx is 1-based, matching
    # cs.generator_channel_name()'s indexing of plantSettings.Generators.
    for idx in range(1, len(plantSettings.Generators) + 1):
        for quantity in ('P', 'Q', 'Vt', 'It'):
            source_col = f'g{idx}_{quantity}_pu'
            output_col = f'meas\s:g{idx}_{quantity}_pu'
            reverse_mapping[output_col] = source_col
            output_cols.append(output_col)

    # Create the new file name for the saving
    new_file_name = f'{plantSettings.Projectname}_{case.rank}.csv'
    csv_adaptation_psse(psse_df, new_file_name, output_cols, reverse_mapping, case)

    return new_file_name

def csv_adaptation_psse(df_input, file_name, output_cols, reverse_mapping, case: cs.Case):
    """
    Writes adapted columns from calculated DataFrame to file in PowerFactory template form.
    """
    df = pd.DataFrame()

    for col in output_cols:
        source_col = reverse_mapping.get(col)
        if source_col in df_input.columns:
            df[col] = df_input[source_col]
        elif col in df_input.columns:
            df[col] = df_input[col]
        else:
            df[col] = 0.0  # Default if missing

    csv_data = df.to_csv(index=False, sep=';').splitlines()

    metadata_line = ';'.join(['PSSE', f'{case.Name}', f'{case.rank}'] + [''] * (len(df.columns) - 3))
    csv_data.insert(0, metadata_line)

    with open(file_name, 'w') as f:
        f.write('\n'.join(csv_data) + '\n')

def append_data_to_dyr_file(filename, plantSettings: cs.PlantSettings):
    """
    Appends each line in the list lines_to_add to the end of filename.
    Used for setting up the dyr files for the simulation
    """

    # lines_to_add = [
    #     f"{plantSettings.P_Q_meas_from_bus} 'USRBUS' 'GetBusSeqVLTU' 504 2 3 0 0 6 1 1 1 /",
    #     f"{plantSettings.P_Q_meas_from_bus} 'USRBRN' {plantSettings.P_Q_meas_to_bus} '1' 'GetBrnSeqCURU' 501 2 3 0 0 6 1 1 1 /"
    # ]
    #    NEW (CTUIL 2026-10-16)
    lines_to_add = [
    f"{plantSettings.Volt_freq_meas_PoC_bus} 'USRBUS' 'GetBusSeqVLTU' 504 2 3 0 0 6 1 1 1 /",
    f"{plantSettings.P_Q_meas_to_bus} 'USRBRN' {plantSettings.P_Q_meas_from_bus} '{plantSettings.Meas_branch_circuit_id}' 'GetBrnSeqCURU' 501 2 3 0 0 6 1 1 1 /"
    ]

    # Read current file contents as a set of stripped lines for fast checking
    with open(filename, "r") as f:
        existing_lines = set(line.strip() for line in f if line.strip())

    # Only add lines not already present
    new_lines = [line for line in lines_to_add if line not in existing_lines]

    if new_lines:
        with open(filename, "a") as f:
            f.write("\n")
            for line in new_lines:
                f.write("\n")
                f.write(line + "\n")

def remove_lines_from_dyr_file(filename, plantSettings: cs.PlantSettings):
    """
    Removes all lines from the file that match the constructed lines_to_remove.
    """
    # lines_to_remove = [
    #     f"{plantSettings.P_Q_meas_to_bus} 'USRBUS' 'GetBusSeqVLTU' 504 2 3 0 0 6 1 1 1 /",
    #     f"{plantSettings.P_Q_meas_from_bus} 'USRBRN' {plantSettings.P_Q_meas_to_bus} '1' 'GetBrnSeqCURU' 501 2 3 0 0 6 1 1 1 /"
    # ]

    #NEW (CTUIL 2026-10-16)
    lines_to_remove = [
    f"{plantSettings.Volt_freq_meas_PoC_bus} 'USRBUS' 'GetBusSeqVLTU' 504 2 3 0 0 6 1 1 1 /",
    f"{plantSettings.P_Q_meas_to_bus} 'USRBRN' {plantSettings.P_Q_meas_from_bus} '{plantSettings.Meas_branch_circuit_id}' 'GetBrnSeqCURU' 501 2 3 0 0 6 1 1 1 /"
    ]

    # Read all lines from the file
    with open(filename, "r") as f:
        lines = f.readlines()

    # Remove lines
    filtered_lines = [line for line in lines if line.rstrip("\n\r") not in lines_to_remove]

    # Write the filtered lines back to the file
    with open(filename, "w") as f:
        f.writelines(filtered_lines)


def sav_basename(filename):
    base, ext = os.path.splitext(filename)
    return base if ext.lower() == ".sav" else filename