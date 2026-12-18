"""
File including the necessary functions to interact with PSSE and run PSSE-based power system simulations.

Features:
    - High-level setup and control interfaces for PSSE simulation workflow.
    - Flexible initialization of PSSE Python API via a configuration file.
    - Preparation of network and model parameters for simulation cases.
    - Automated configuration of measurement channels, event blocks, and output files.
    - Event-driven simulation capabilities: e.g faults, setpoint changes (voltage, SCR/XR variations etc)
    - Conversion of PSSE output files to CSV for post-processing.
    - Dry-run/testing support (run logic without PSSE).
    - Utility routines for grid and fault impedance calculation and PLB file management.

Main Classes:
    - PSSESetupFunctionsFinal: Encapsulates PSSE model setup, event configuration, channel selection, and output file management.
    - PSSESimulationsFunctionsFinal: Controls the simulation timeline and event handling, fault application, and operational changes via the PSSE API.

External dependencies:
    - Import from 'case_setup', 'PSSE_code.setup', and 'PSSE_code.helper_functions'.
    - Uses PSSE Python API modules (psspy, dyntools, redirect) 
"""

# --------- Import necessary packages ---------
from __future__ import annotations 
import os
import sys
from typing import Union

# --------- Import necessary files ---------
import case_setup as cs
from PSSE_code import setup
from PSSE_code.setup import *
from PSSE_code.helper_functions import *

# ==================================== CTUIL CHANGES: new modules (all in PSSE_code/) ====================================
# Every new behaviour lives in a NEW function in one of these files. The old functions of this file are kept.
# To use a new behaviour, or to go back to the old one, you only change the CALL where it is used (each call site
# below is marked "CTUIL CHANGE <n>" and shows the old code as comments with the reason).
from PSSE_code.dispatch_adapter import (apply_grid_source, read_generator_ratings,        # changes 1, 2
                                        dispatch_generators_legacy,                       # old dispatch (change 3, go back)
                                        dispatch_operating_point,                         # change 3, P and Q at the POI
                                        dispatch_with_poi_voltage)                        # change 3, P, Q and V at the POI
from PSSE_code.seven_cases_link import use_seven_case                                        # CTUIL 2026-10-14: seven cases
from PSSE_code.grid_checks import check_grid_model, apply_fault_at_poi                    # changes 4, 5
from PSSE_code.plb_v2 import write_plb_file, copy_file_overwrite                          # changes 6, 7
from PSSE_code.ic_check import start_dynamics_checked                                     # change 8
# --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: add_case_dyr_blocks (change 10) moved here from
# execute_psse.py -- see the CTUIL MODIFICATION note at its call site inside load_psse_model() below.
from PSSE_code.ppc_flags import add_case_dyr_blocks, set_ffr_runtime_status               # change 10; set_ffr_runtime_status: item 3 (2026-09-29)
# ========================================================================================================================

# ================================================================================================
# CTUIL MODIFICATION 2026-09-29 (REPLACE) -- PURPOSE: H1, Pref/VAR normalization to HPLNTDU's own
#   MVA base. The ratio is no longer a hand-set constant (the OLD version below) -- it is now
#   FETCHED LIVE from the loaded HPLNTDU model on every Pref/Qref event and computed as
#   ratio = Pn (connectivity quantum) / (HPLNTDU's own MVA base). See
#   PSSESimulationsFunctionsFinal._get_hplntdu_mva_ratio() further down this file. Ported unchanged
#   from mtb_psse_dea_v2.0's 2026-09-25 fix.
#
#   Background: a Pref/Qref case-sheet EVENT (case.Events type 'Pref'/'Qref', handled by Pref_change
#   / Qref_change below) writes its X1 value straight into the HPLNTDU plant controller's Pref/Qref
#   VAR. That value is expressed in the case sheet as pu of Pn (the PoI connectivity quantum -- the
#   same base case.P0/Qref0 already use for the case's INITIAL dispatch point, set separately via
#   set_dispatch.py/dispatch_adapter.py, which never goes through this VAR path). HPLNTDU itself
#   interprets a VAR value as pu of ITS OWN MVA base, a model parameter that need not equal Pn. This
#   mismatch is suspected (D02) to be why two different Pref event targets can read back as the same
#   saturated VAR value once both are (wrongly) treated as pu of Pn.
#
#   CONFIRMED FROM HPLNTDU.pdf ("Bus Other Models" chapter 36.4, PSS/E 36.5.0 manual):
#     - CON(J+57) "Plant MVA" (p.1018) is a USER-SET input CON. Per the manual (Note 3, p.1023):
#       "The plant MVA is an input parameter. If this is specified as equal to zero (recommended),
#       then PSS(R)E will calculate the plant MVA as the sum of MVA ratings of downstream devices.
#       The downstream models calculate the total plant rating and place it in the 37th VAR (i.e.,
#       VAR(L+36))." So CON(J+57) is authoritative only when it is nonzero; when it is 0 (the
#       documented recommended setting), VAR(L+36) "Calculated Plant MVA" (p.1020) is what the model
#       is actually using, and that is what must be read instead. _get_hplntdu_mva_ratio implements
#       exactly this fallback, so it is correct whichever way your model is configured.
#     - HPLNTDU_PLANT_MVA_CON_OFFSET = 58 -> CON(J+57) (1-based: offset 1 == CON(J), the model's
#       first CON, so offset = (J-index) + 1; J+57 -> 58).
#     - HPLNTDU_CALCULATED_PLANT_MVA_VAR_OFFSET = 37 -> VAR(L+36) (same 1-based convention as VARs
#       elsewhere in this project, e.g. plantSettings.Pref_var_index -- see Pref_change below).
#
#   API NAME CAVEAT: cctmind_buso(bus, model, 'CON'/'VAR') to find the model's base CON/VAR index,
#   then dsrval('CON'/'VAR', index) for the value, is the same pairing pattern PSSE_code/ppc_flags.py
#   already uses for ICONs (cctmind_buso/.../'ICON' + dsival). It is a reasonable extrapolation but
#   UNVERIFIED against your installed PSS/E version's API manual -- if _get_hplntdu_mva_ratio raises
#   on a real run, that API pairing is the first thing to check (the CON/VAR OFFSETS above are
#   confirmed from the manual; only the psspy function names that read them are not).
#
#   OLD (2026-09-24): a hand-set HPLNTDU_MVA_BASE_RATIO constant, defaulted to 1.0 (no correction).
#   OLD CODE:
#       HPLNTDU_MVA_BASE_RATIO = 1.0   # = Pn / HPLNTDU's own MVA base; PLACEHOLDER
# ================================================================================================
HPLNTDU_PLANT_MVA_CON_OFFSET = 58                # CON(J+57), "Plant MVA" -- HPLNTDU.pdf p.1018
HPLNTDU_CALCULATED_PLANT_MVA_VAR_OFFSET = 37     # VAR(L+36), "Calculated Plant MVA" -- HPLNTDU.pdf p.1020
# --- END CTUIL MODIFICATION 2026-09-29 ---

# --------- PSSE related setup classes ---------
class PSSESetupFunctionsFinal:
    # Channels set up in measurement_channels(): 17 fixed channels (voltage/angle x2,
    # branch P&Q x2, frequency x1, 12 sequence-component var_channel calls), plus
    # 4 channels per generator (3x machine_array_channel + 1x machine_iterm_channel).
    BASE_MEASUREMENT_CHANNELS = 17
    CHANNELS_PER_GENERATOR = 4

    def __init__(self, config: setup.ReadConfig, plantSettings: cs.PlantSettings, psse: bool = True):
        """
        Initialize the PSSE interface.
        If psse=False, PSSE functions won't be called (for dry-run/testing).
        """
        self.config = config
        self.plantSettings = plantSettings
        self.psse = psse  
        
        if self.psse:
            try:
                self.PSSE_LOCATION = config.PSSEPath
                sys.path.append(self.PSSE_LOCATION)
                os.environ["PATH"] += ';' + self.PSSE_LOCATION
                PSSEver = self.plantSettings.PSSE_Version
                print(f"PSSE Version is : {PSSEver}")
                if PSSEver >= 35.0 and PSSEver < 36.0:
                    import psse35
                elif PSSEver >= 36.0 and PSSEver < 37.0:
                    import psse36
                else:
                    raise ValueError(f"Invalid selection : {PSSEver} ! Only PSSE v35 and v36 are supported.")
                
                import psspy
                import redirect
                import dyntools
                self.psspy = psspy
                self.redirect = redirect
                self.dyntools = dyntools

                # Redirect output from PSSE to Python
                self._i = self.psspy.getdefaultint()
                self._f = self.psspy.getdefaultreal()
                self._s = self.psspy.getdefaultchar()
                self.redirect.psse2py()
                self.psspy.psseinit()
                print("Successfully connected to PSSE.")
            except Exception as e:
                raise RuntimeError(f"Failed to initialize PSSE. Please check PSSE installation at '{self.PSSE_LOCATION}'. Original error: {e}") from e
        else:
            self.psspy = None

    def load_psse_model(self, case: cs.Case, case_model_sav: str, case_model_dyr: str, config : ReadConfig):
        """
        Load the psse model and initialize the main parameters
        """
        # Get the plantSettings and case values
        Pn = self.plantSettings.Pn
        U0 = case.U0
        P0 = case.P0 * Pn
        xr = case.XR0
        scr = case.SCR0
        Qref0 = case.Qref0 * Pn

        # Calculate the grid resistance and reactance based on the xr and scr ratios as well as the plant settings
        Rg, Xg, Zbase = calculate_R_X_grid(scr, xr, self.plantSettings)

        #Gen_bus = self.plantSettings.Gen_bus
        grid_impedance_from_bus = self.plantSettings.Grid_impedance_branch_from_bus
        grid_impedance_to_bus = self.plantSettings.Grid_impedance_branch_to_bus
        grid_brn_id = self.plantSettings.Grid_branch_circuit_id
        #Gen_id = self.plantSettings.Gen_id
 
        if self.psse:
            time_step = self.plantSettings.PSSE_time_step
            self.psspy.case(case_model_sav)

            # ================================================================================================
            # CTUIL CHANGE 4 (NEW, advisory): check the grid part of the model before it is used.
            #   Purpose : warns if the Thevenin branch is the same branch as the P/Q measurement branch
            #             (the grid impedance would then sit on the "zero impedance" measurement line) and
            #             if the slack machine has its own source impedance. It only prints, unless
            #             config.ini has 'Grid check policy = stop'.
            #   Remove  : delete this one line to go back. Nothing else depends on it.
            # ================================================================================================
            check_grid_model(self)

            # ================================================================================================
            # CTUIL CHANGE 1 (EXTRACT): Thevenin source voltage and impedance.
            #   The four statements that were here (plant_data + branch_data_3) are NOT changed. They were
            #   moved unchanged into apply_grid_source() (PSSE_code/dispatch_adapter.py) so that the voltage
            #   loop of dispatch_with_poi_voltage() can call them again with another source voltage.
            #   Behaviour of this call is identical to the old code.
            # ================================================================================================
            apply_grid_source(self, case)
            # OLD CODE (commented because it now lives in apply_grid_source):
            # self.psspy.plant_data(grid_impedance_from_bus, [self._i], [U0, self._f])
            # self.psspy.branch_data_3(grid_impedance_from_bus,grid_impedance_to_bus,psse_id(grid_brn_id), 
            #                     [1,grid_impedance_from_bus,1,0,0,0],
            #                     [Rg,Xg,0.0,0.0,0.0,0.0,0.0,1.0,1.0,1.0,1.0,1.0],
            #                     [self._f,self._f,self._f,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0],
            #                     'GridImp')

            # NEW save (CTUIL): the dispatch function reloads this file from disk (set_dispatch.run_case starts
            # with psspy.case(sav_in)), so the grid change above must be written to the file first.
            self.psspy.save(case_model_sav)

            # ================================================================================================
            # CTUIL CHANGE 2 (EXTRACT + extended): read VBASE, PMAX (and now Q limits and machine kind).
            #   The VBASE / PMAX reading that was inside the old "for gen" loop is unchanged and now lives in
            #   read_generator_ratings(). What is new: gen.kind ("IBR"/"SVG"), the real Q limits, and for an SVG
            #   gen.mbase = Q rating (old value was 0, so setup.py dropped the SVG's P and Q channels).
            #   It MUST run before the dispatch below: set_dispatch freezes Qmax = Qmin = Q, which would
            #   destroy the limits. read_generator_ratings(self, svg_aware=False) = strictly the old behaviour.
            # ================================================================================================
            read_generator_ratings(self)

            # ================================================================================================
            # CTUIL MODIFICATION 2026-09-24 (NEW, optional): fast frequency response (FFR) model, WTGIBFFRA.
            #   Purpose : if the case sheet has FFR = 1 for this case, append one WTGIBFFRA record per
            #             real generator (bus/ID substituted, SVGs skipped) to THIS CASE'S own .dyr copy,
            #             using the template named by config.ini's 'FFR template path'. Cases with FFR
            #             empty or 0 do nothing.
            #   Why here (not execute_psse.main, where this call used to sit -- CTUIL CHANGE 10) :
            #             deciding which generators are SVGs needs plantSettings.Generators[i].kind, which
            #             read_generator_ratings() (just above) sets from the live model. Calling this any
            #             earlier would see the previous case's stale kind, or the 'IBR' default on the
            #             very first case of a batch. It must still run before dyre_new() a few lines down
            #             reloads case_model_dyr from disk, so the new lines are actually picked up.
            #   Remove  : delete this one call; add_case_dyr_blocks itself is unchanged either way.
            # ================================================================================================
            # --- CTUIL MODIFICATION 2026-09-29 (item 3, NEW) --- PURPOSE: config-selectable FFR method.
            # 'dyr_template' (default) is the exact call this project has always made (below, unchanged).
            # 'wnmod_status' instead toggles an FFR model already present in the base .dyr at runtime --
            # see set_ffr_runtime_status in PSSE_code/ppc_flags.py. Both paths are always present in the
            # code; config.ini's 'FFR method' key only chooses which one runs.
            if getattr(config, "ffr_method", "dyr_template") == "wnmod_status":
                set_ffr_runtime_status(self, case)
            else:
                add_case_dyr_blocks(case_model_dyr, case, config, self.plantSettings)
            # --- END CTUIL MODIFICATION 2026-09-29 ---

            # OLD CODE (commented because it now lives in read_generator_ratings, first half of the old loop):
            # for gen in self.plantSettings.Generators:
            #     # VBASE and MBASE are required to set the machine_data_3 for each generator. Read them from the PSSE model.
            #     ierr, vbase = self.psspy.busdat(gen.bus, 'BASE') 
            #     if ierr != 0 or vbase is None:             
            #         raise RuntimeError(f"Could not read VBASE for {gen.name} (bus {gen.bus}, id {gen.machine_id}), ierr={ierr}")
            #     gen.vbase = vbase  # reused later to normalize this generator's P/Q channels to pu      
            #     ierr, mbase = self.psspy.macdat(gen.bus, psse_id(gen.machine_id), 'PMAX')
            #     if ierr != 0 or mbase is None:
            #         raise RuntimeError(f"Could not read MBASE for {gen.name} (bus {gen.bus}, id {gen.machine_id}), ierr={ierr}")
            #     gen.mbase = mbase  # reused later to normalize this generator's P/Q channels to pu

            # ================================================================================================
            # CTUIL CHANGE 3 (REPLACE): the operating point (dispatch). THIS IS THE MAIN SWITCH.
            #   Keep exactly ONE of the three calls below active. To change the method, comment one line and
            #   un-comment another. Nothing else in this file changes.
            #
            #   dispatch_with_poi_voltage : P and Q (power factor) AND voltage at the POI. (ACTIVE)
            #                               Case columns P_POI, PF, PF type, V_POI, ... are used when present;
            #                               old sheets still work (PF is derived from Qref0 and P0).
            #   dispatch_operating_point  : P and Q (power factor) at the POI, voltage as the load flow gives it.
            #   dispatch_generators_legacy: the OLD behaviour, P and Q set at the machine terminals.
            #
            #   Why the old lines were replaced (kept below as comments):
            #     - P and Q were set at the machine terminals: the value at the POI is off by the network losses.
            #     - an SVG (PMAX = 0) got P = 0 and Q = 0, so it never took part in the reactive power.
            #     - Q was pinned with Qmax = Qmin, but the power factor at the POI was never a target.
            #   The new functions use your working set_dispatch.py (PSSE_code/set_dispatch.py) through
            #   dispatch_adapter.py. Sav file and report of each case are written into the case folder.
            # ================================================================================================
            # --- CTUIL MODIFICATION 2026-10-14 (seven cases) --- if this case matches one of the seven operating points
            # and its converged file exists (prepared once by ensure_seven_cases at the start of the run), that file is
            # the steady state and the per-case dispatch is skipped. No match / file not available: the dispatch below
            # runs exactly as before. Set config 'Use seven cases = off' to always use the dispatch.
            # OLD: dispatch_with_poi_voltage(self, case, case_model_sav)
            if not use_seven_case(self, case, case_model_sav):
                dispatch_with_poi_voltage(self, case, case_model_sav)
            # --- END CTUIL MODIFICATION 2026-10-14 ---
            # dispatch_operating_point(self, case, case_model_sav)
            # dispatch_generators_legacy(self, case)
            # OLD CODE (commented because it is replaced by the dispatch call above; a working copy of it
            # is dispatch_generators_legacy() in dispatch_adapter.py, second half of the old loop):
            #     PG = case.P0 * mbase
            #     QG = case.Qref0 * mbase
            #     self.psspy.machine_data_3(gen.bus, psse_id(gen.machine_id), [self._i, self._i, self._i, self._i, self._i, 1, self._i],
            #                  [PG, QG, QG, QG, self._f, self._f, self._f, self._f, self._f, self._f, self._f, self._f, self._f, self._f, self._f, self._f, self._f])

            self.psspy.save(case_model_sav)
            self.psspy.fdns([0,0,0,1,1,0,99,0])
            self.psspy.dyre_new([1,1,1,1],case_model_dyr,"","","")
            self.psspy.cong(0)
            self.psspy.conl(0,1,1,[0,0],[100.0,0.0,0.0,100.0])
            self.psspy.conl(0,1,2,[0,0],[100.0,0.0,0.0,100.0])
            self.psspy.conl(0,1,3,[0,0],[100.0,0.0,0.0,100.0])
            self.psspy.ordr()
            self.psspy.fact()
            self.psspy.tysl()
            
            sav_base = sav_basename(case_model_sav)
            self.psspy.save(f"{sav_base}_conv.sav")
            self.psspy.dynamics_solution_param_2([self._i]*8, [self._f, self._f, time_step, self._f, self._f, self._f, self._f, self._f])
            self.psspy.snap([-1, -1, -1, -1, 0], f'{sav_base}_snap.snp')
            self.psspy.progress_output(2, sav_base + "_SimProg", [0, 0])
            
            # Read the dll files from constructors
            for (name, path) in config.dllPathDirs:
                if path != '':
                    print(f'Loading of dll file {name}')
                    self.psspy.addmodellibrary(path)
            
            self.psspy.delete_all_plot_channels()
        else:
            print(f"[TEST MODE] -- Would load PSSE model: {case_model_sav}, {case_model_dyr}")
            for gen in self.plantSettings.Generators:
                print(f"[TEST MODE] -- Would set machine_data_3 for {gen.name} (bus {gen.bus}, id {gen.machine_id}) using P0={case.P0}, Qref0={case.Qref0} pu of own MBASE")

    def setup_events(self, case: cs.Case, plantSettings: cs.PlantSettings, event_blocks: list, case_folder_path: str):

        sim_end_time = case.Simulationtime + plantSettings.PSSE_flat_time

        piecewise_profiles = {}
        plb_files_list = []

        for block in event_blocks:
            eventType, eventData = block
            if eventType.endswith('piecewise'):
                base_type = eventType.replace(' piecewise', '')
                times, vals = list(eventData[0]), list(eventData[1])
                if times[-1] < sim_end_time:
                    times.append(sim_end_time)
                    vals.append(vals[-1])
                piecewise_profiles[base_type] = (times, vals)
        
        # Setup the signals before the simulation for the following events: voltage, frequency and phase (not built for phase as this is not a PSSE feature)
        # ****** Piecewise: Voltage and dVoltage ******
        if "Voltage" in piecewise_profiles:
            times, vals = piecewise_profiles["Voltage"]
            filename = f'C{case.rank}V.plb'
            # CTUIL CHANGE 6 (REPLACE): PLB writer create_plb_file -> write_plb_file (PSSE_code/plb_v2.py).
            #   Same first five arguments. Fixes: time values with floating point noise (0.30000000000000004),
            #   and repeated time stamps at a voltage step (PSS/E playback needs strictly increasing time).
            #   To go back: use the commented OLD line below instead of the write_plb_file line.
            plb_file_path = write_plb_file(filename, case_folder_path, times, vals, [1]*len(vals), time_step=plantSettings.PSSE_time_step)
            # OLD: plb_file_path = create_plb_file(filename, case_folder_path, times, vals, [1]*len(vals))
            
            plb_files_list.append(plb_file_path)
            
            if self.psse:
                self.voltage_change(case, plb_file_path)
            else:
                print(f"[TEST MODE] -- Setup voltage PLB profile: {plb_file_path}")
            
        if "dVoltage" in piecewise_profiles:
            times, vals = piecewise_profiles["dVoltage"]
            filename = f'C{case.rank}dV.plb'
            # CTUIL CHANGE 6 (REPLACE): PLB writer create_plb_file -> write_plb_file (PSSE_code/plb_v2.py).
            #   Same first five arguments. Fixes: time values with floating point noise (0.30000000000000004),
            #   and repeated time stamps at a voltage step (PSS/E playback needs strictly increasing time).
            #   To go back: use the commented OLD line below instead of the write_plb_file line.
            plb_file_path = write_plb_file(filename, case_folder_path, times, vals, [1]*len(vals), time_step=plantSettings.PSSE_time_step)
            # OLD: plb_file_path = create_plb_file(filename, case_folder_path, times, vals, [1]*len(vals))
            
            plb_files_list.append(plb_file_path)
            
            if self.psse:
                self.voltage_change(case, plb_file_path)
            else:
                print(f"[TEST MODE] -- Setup voltage PLB profile: {plb_file_path}")

        # ****** Piecewise: Frequency ******
        if "Frequency" in piecewise_profiles:
            times, vals = piecewise_profiles["Frequency"]
            filename = f'C{case.rank}F.plb'
            vals = [v / plantSettings.Freq for v in vals] # Normalization based on the frequency defined in the excel sheet in Hz.
            # CTUIL CHANGE 6 (REPLACE): PLB writer create_plb_file -> write_plb_file (PSSE_code/plb_v2.py).
            #   Same first five arguments. Fixes: time values with floating point noise (0.30000000000000004),
            #   and repeated time stamps at a voltage step (PSS/E playback needs strictly increasing time).
            #   To go back: use the commented OLD line below instead of the write_plb_file line.
            plb_file_path = write_plb_file(filename, case_folder_path, times, [1]*len(vals), vals, time_step=plantSettings.PSSE_time_step)
            # OLD: plb_file_path = create_plb_file(filename, case_folder_path, times, [1]*len(vals), vals)

            plb_files_list.append(plb_file_path)
            
            if self.psse:
                self.frequency_change(case, plb_file_path)
            else:
                print(f"[TEST MODE] -- Setup frequency PLB profile: {plb_file_path}")

        # ****** Piecewise: Phase ******
        if "Phase" in piecewise_profiles:
            print("[Not included] -- Phase change not covered in PSSE.")
       
        return plb_files_list, piecewise_profiles

    def set_output_file(self, case: cs.Case, output_folder_path: str):
        """
        Setup the output file and where to save it.
        """
        os.makedirs(output_folder_path, exist_ok=True)
        output_file_path = os.path.join(output_folder_path, f"{self.plantSettings.Projectname}_{case.rank}.outx")

        if self.psse:
            # CTUIL CHANGE 8 (REPLACE): strt_2 -> start_dynamics_checked (PSSE_code/ic_check.py).
            #   The old line called strt_2 and ignored everything PSS/E said. If the dynamic models did not start in
            #   equilibrium ("initial conditions suspect") the case was simulated anyway and the plot showed the
            #   model settling, not the plant response. The new function calls strt_2 in the same way, reads the
            #   answer and, with config 'IC suspect policy = stop' (default), raises InitialConditionError so the
            #   case is not run. Set 'IC suspect policy = warn' to only print. To go back: use the OLD line.
            start_dynamics_checked(self, case, output_file_path)
            # OLD: self.psspy.strt_2([0,0], output_file_path)
            
        else:
            print(f"[TEST MODE] -- Would set PSSE output file: {output_file_path}")
        return output_file_path

    def measurement_channels(self):
        """
        Setup the measurement channels for the simulation (e.g. voltage, frequency, phase)
        """
        # Get the plant parameters
        from_bus = self.plantSettings.P_Q_meas_from_bus
        to_bus = self.plantSettings.P_Q_meas_to_bus
        PoC_bus = self.plantSettings.Volt_freq_meas_PoC_bus
        meas_brn_id = self.plantSettings.Meas_branch_circuit_id

        if self.psse:
            
            # ierr, L_GBSV = self.psspy.cctmind_buso(PoC_bus, 'GETBUSSEQVLTU', 'VAR')
            # ierr, L_GBSC = self.psspy.cctmind_brno(from_bus, to_bus, psse_id(meas_brn_id), 'GETBRNSEQCURU', 'VAR')


            #NEW (CTUIL 2026-10-16)
            ierr, L_GBSV = self.psspy.cctmind_buso(PoC_bus, 'GETBUSSEQVLTU', 'VAR')
            if ierr != 0 or L_GBSV is None:
                raise RuntimeError(f"GetBusSeqVLTU not found on bus {PoC_bus} (Volt_freq_meas_PoC_bus, ierr={ierr}). "
            f"Check the USRBUS record in the .dyr and the Settings sheet.")
            
            ierr, L_GBSC = self.psspy.cctmind_brno(to_bus, from_bus, psse_id(meas_brn_id), 'GETBRNSEQCURU', 'VAR')
            if ierr != 0 or L_GBSC is None:
                raise RuntimeError(f"GetBrnSeqCURU not found on branch {to_bus} -> {from_bus} circuit {meas_brn_id} "
            f"(ierr={ierr}). Check the USRBRN record in the .dyr and the Settings sheet.")

            self.psspy.voltage_and_angle_channel([-1, -1, -1, PoC_bus], ['pos_Vmag_pu', 'Angle'])
            # ================================================================================================
            # CTUIL MODIFICATION 2026-09-24 (REPLACE) -- PURPOSE: sign-convention sweep (linked to the
            #   original D03 finding, "POI power - sign reversed"). Confirmed convention: +100 MW = the
            #   plant exporting FROM the PoI_Measurement bus (P_Q_meas_to_bus / "to_bus" here), THROUGH the
            #   PoI, TO the Grid Bus (P_Q_meas_from_bus / "from_bus" here) -- see PSSE_code/set_dispatch.py's
            #   solve_and_measure(), which already measures brnflo(poi_meas_bus, poi_bus) i.e. brnflo(to_bus,
            #   from_bus) in this file's naming. The plotted/reported ppoc/qpoc channel below used the
            #   reversed bus order (from_bus, to_bus), so it read the opposite sign to every other PoI P/Q
            #   value in the tool (set_dispatch's own report, dispatch_adapter). Bus order swapped to match.
            #   Nothing else needs to change for this sweep: PSSE_code/dispatch_adapter.collect_dispatch_outputs
            #   only moves files (no sign logic), and PSSE_code/setup.py / Plotter_code/plotter.py just
            #   read this channel's value through unchanged (no independent sign logic there either).
            # ================================================================================================
            self.psspy.branch_p_and_q_channel([-1, -1, -1, to_bus, from_bus], psse_id(meas_brn_id), ['ppoc', 'qpoc'])
            # OLD: self.psspy.branch_p_and_q_channel([-1, -1, -1, from_bus, to_bus], psse_id(meas_brn_id), ['ppoc', 'qpoc'])
            self.psspy.bus_frequency_channel([-1, PoC_bus], 'fpoc')
            self.psspy.var_channel([-1,L_GBSV+0],r"""u1m""")
            self.psspy.var_channel([-1,L_GBSV+1],r"""u1angle""")
            self.psspy.var_channel([-1,L_GBSV+2],r"""u2m""")
            self.psspy.var_channel([-1,L_GBSV+3],r"""u2angle""")
            self.psspy.var_channel([-1,L_GBSV+4],r"""u0m""")
            self.psspy.var_channel([-1,L_GBSV+5],r"""u0angle""")
            self.psspy.var_channel([-1,L_GBSC+0],r"""i1m""")
            self.psspy.var_channel([-1,L_GBSC+1],r"""i1angle""")
            self.psspy.var_channel([-1,L_GBSC+2],r"""i2m""")
            self.psspy.var_channel([-1,L_GBSC+3],r"""i2angle""")
            self.psspy.var_channel([-1,L_GBSC+4],r"""i0m""")
            self.psspy.var_channel([-1,L_GBSC+5],r"""i0angle""")

            # Channel names follow cs.generator_channel_name() so PSSE_code/setup.py
            # and the plotter can find and group each generator's channels later.
            for idx, gen in enumerate(self.plantSettings.Generators, start=1):
                ierr = self.psspy.machine_array_channel([-1, 2, gen.bus], psse_id(gen.machine_id), cs.generator_channel_name(idx, 'p'))
                ierr = self.psspy.machine_array_channel([-1, 3, gen.bus], psse_id(gen.machine_id), cs.generator_channel_name(idx, 'q'))
                ierr = self.psspy.machine_array_channel([-1, 4, gen.bus], psse_id(gen.machine_id), cs.generator_channel_name(idx, 'vt'))
                ierr = self.psspy.machine_iterm_channel([-1, -1, -1, gen.bus], psse_id(gen.machine_id), cs.generator_channel_name(idx, 'it'))

        else:
            print("[TEST MODE] -- Would set up measurement channels.")

    # ================================================================================================
    # CTUIL MODIFICATION 2026-09-24 (NEW) -- PURPOSE: F1 (revised), debugging snapshot before/after
    #   each case's dynamic simulation. Your requirement: "The sav file & snp file should be saved
    #   before simulation starting and after simulation ending for each run with different names
    #   avoiding overwriting. This will help in debugging."
    #   Called from execute_psse.main(): once right before run_flat_period/run_event_blocks starts
    #   (stage="pre_run") and once right after run_event_blocks returns (stage="post_run"). Uses the
    #   same case_model_sav basename as load_psse_model's own saves (case_model_sav / _conv.sav /
    #   _snap.snp) so the files land in the same per-case folder, but with a distinct "_pre_run" /
    #   "_post_run" suffix so neither one overwrites: the other stage, load_psse_model's own
    #   pre-existing _conv.sav/_snap.snp, or (since case_model_sav already includes case.rank, see
    #   PSSE_code/setup.py's setup_case_files) any other case's files.
    #   Remove: delete the two call sites in execute_psse.py; this method is additive only, nothing
    #   else depends on it.
    # ================================================================================================
    def save_debug_snapshot(self, case: cs.Case, case_model_sav: str, stage: str) -> None:
        """
        Save a .sav/.snp pair for debugging, named '<case sav base>_<stage>.sav/.snp'.
        stage is expected to be 'pre_run' (before the dynamic simulation starts) or
        'post_run' (after it ends), but any short, file-name-safe tag works.
        """
        sav_base = sav_basename(case_model_sav)
        sav_path = f"{sav_base}_{stage}.sav"
        snp_path = f"{sav_base}_{stage}.snp"
        if self.psse:
            self.psspy.save(sav_path)
            self.psspy.snap([-1, -1, -1, -1, 0], snp_path)
            print(f"[INFO] -- Debug snapshot ({stage}) saved: {sav_path}, {snp_path}")
        else:
            print(f"[TEST MODE] -- Would save debug snapshot ({stage}): {sav_path}, {snp_path}")
    # --- END CTUIL MODIFICATION 2026-09-24 ---

    def voltage_change(self, case: cs.Case, plb_file_path: str):
        """
        Change in voltage based on a PLB file. Second column on the file
        """
        # Copy of the file in the main repository for PSSE to read it
        # CTUIL CHANGE 7 (REPLACE): copy_file_repo -> copy_file_overwrite (PSSE_code/plb_v2.py).
        #   copy_file_repo copies ONLY IF no file of that name is in the working folder, so a stale PLB left by a
        #   crashed run was silently reused. copy_file_overwrite always copies. To go back: use the OLD line.
        filename = copy_file_overwrite(plb_file_path)
        # OLD: filename = copy_file_repo(plb_file_path)
        
        if self.psse:
            grid_impedance_from_bus = self.plantSettings.Grid_impedance_branch_from_bus
           
            self.psspy.add_plant_model(grid_impedance_from_bus,r"""1""",1,r"""PLBVF1""",0,"",3,[0,0,0],["","",""],4,[0.0,0.0,0.0,0.0])
            self.psspy.change_plmod_con(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",1,1.0)
            self.psspy.change_plmod_con(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",2,1.0)
            self.psspy.change_plmod_icon(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",1,1)
            self.psspy.change_plmod_chricn(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",3,filename)
       
        else:
            print(f"[TEST MODE] -- Would apply voltage_change using {plb_file_path}")

    def frequency_change(self, case: cs.Case, plb_file_path: str):
        """
        Change in voltage based on a PLB file. Third column of the file
        """
        # Copy of the file in the main repository for PSSE to read it
        # CTUIL CHANGE 7 (REPLACE): copy_file_repo -> copy_file_overwrite (see voltage_change above for the reason).
        filename = copy_file_overwrite(plb_file_path)
        # OLD: filename = copy_file_repo(plb_file_path)

        if self.psse:
            grid_impedance_from_bus = self.plantSettings.Grid_impedance_branch_from_bus
           
            self.psspy.add_plant_model(grid_impedance_from_bus,r"""1""",1,r"""PLBVF1""",0,"",3,[0,0,0],["","",""],4,[0.0,0.0,0.0,0.0])
            self.psspy.change_plmod_con(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",1,1.0)
            self.psspy.change_plmod_con(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",2,1.0)
            self.psspy.change_plmod_icon(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",2,1)
            self.psspy.change_plmod_chricn(grid_impedance_from_bus,r"""1""",r"""PLBVF1""",3,filename)

        else:
            print(f"[TEST MODE] -- Would apply frequency_change using {plb_file_path}")

    def total_channel_count(self) -> int:
        """
        Total number of channels registered by measurement_channels(): the fixed
        base channels plus 4 channels per generator currently in plantSettings.Generators
        (1 generator when Multimachine Enable is False, up to 15 when True).
        """
        return self.BASE_MEASUREMENT_CHANNELS + self.CHANNELS_PER_GENERATOR * len(self.plantSettings.Generators)

    def convert_out_to_csv(self, case: cs.Case, output_file_path: str):
        """
        Convert out files to csv files with PSSE API
        """
        if self.psse:
            # Create the name of the file
            result_name =  os.path.basename(output_file_path)

            try:
                # Get the results
                chnf= self.dyntools.CHNF(result_name)
                print(f"Get the result for {case.rank} as an outx file")

                # Convert to a .csv file
                channels = list(range(1, self.total_channel_count() + 1))
                chnf.csvout(channels=channels)
                print(f"Conversion of the result for {case.Name} in a csv file")

                # Equivalent csv name
                csv_file_name = f"{self.plantSettings.Projectname}_{case.rank}.csv"

                return csv_file_name
            
            except Exception as e:
                print(f"Error to get the result: {e}")
                
        else:
            print(f"[TEST MODE] -- Would get the result for case {case.Name} and convert to a csv file.")

    def _apply_icon_setting(self, PPCModName: str, iconIndex: int, value: int) -> None:
        """
        Applies an ICON setting. With Multimachine Enable = True the setpoint is
        sent once to the PPC, connected at PPC_bus (read from the Settings
        sheet's 'PPC Bus' field), which fans it out internally to all machines.
        With Multimachine Enable = False the PPC sits at the generator terminal
        bus, so the setpoint is written directly to the single aggregated
        machine's own controller.
        """
        if self.plantSettings.MultimachineEnable:
            self.psspy.change_cctbusomod_icon(self.plantSettings.PPC_bus, str(PPCModName), iconIndex, value)
        else:
            gen = self.plantSettings.Generators[0]
            self.psspy.change_wnmod_icon(gen.bus, psse_id(gen.machine_id), str(PPCModName), iconIndex, value)

    def set_P_mode(self, case: cs.Case):
        """
        Define the Pmode for the case simulated depending on the case attributes
        P_mode from 4 to 6 defined by Energinet but not used in this analysis.
        """
        # Get the index related to the Pmode that has been set.
        p_mode = cs.PMODES[case.Pmode.lower()]

        # Get the plant settings parameters
        PPCModName = self.plantSettings.PPC_model_name
        PmodeICONIndex = self.plantSettings.Pmode_icon_index + 1

        if self.psse:
            if p_mode == 0:
                # Action for 'no p(f)'
                print("Setting up for 'no p(f)' mode.")
                self._apply_icon_setting(PPCModName, PmodeICONIndex, 0)

            elif p_mode == 1:
                # Action for 'lfsm'
                print("Setting up for 'lfsm' mode.")
                self._apply_icon_setting(PPCModName, PmodeICONIndex, 1)

            elif p_mode == 2:
                # Action for 'fsm'
                print("Setting up for 'fsm' mode.")
                self._apply_icon_setting(PPCModName, PmodeICONIndex, 1)

            elif p_mode == 3:
                # Action for 'lfsm+fsm'
                print("Setting up for 'lfsm+fsm' mode.")
                self._apply_icon_setting(PPCModName, PmodeICONIndex, 1)

            elif p_mode in [4, 5, 6]:
                print("This p_mode has not been defined.")

            else:
                raise ValueError(f"Invalid Pmode: {case.Pmode}")

    def set_Q_mode(self, case: cs.Case):
        """
        Define the Qmode for the case simulated depending on the case attributes
        Q_mode from 3 to 6 defined by Energinet but not used in this analysis.
        """
        # Get the index related to the Qmode
        q_mode = cs.QMODES[case.Qmode.lower()]

        # Get the plant parameters
        PPCModName = self.plantSettings.PPC_model_name
        QmodeICONIndex = self.plantSettings.Qmode_icon_index + 1

        if self.psse:
            if q_mode == 0:
                # Action for 'q'
                print("Setting up for 'q' mode.")
                self._apply_icon_setting(PPCModName, QmodeICONIndex, 0)

            elif q_mode == 1:
                # Action for 'q(u)'
                print("Setting up for 'q(u)' mode.")
                # CTUIL FIX (digit): RefFlag 1 = voltage control (q(u)). The old value was 2, which is power factor control.
                self._apply_icon_setting(PPCModName, QmodeICONIndex, 1)
                # OLD: self._apply_icon_setting(PPCModName, QmodeICONIndex, 2)

            elif q_mode == 2:
                # Action for 'pf'
                print("Setting up for 'pf' mode.")
                # CTUIL FIX (digit): RefFlag 2 = power factor control. The old value was 1, which is voltage control.
                # (set_ppc_flags in ppc_flags.py does the same with extra checks and is what execute_psse.py calls now.)
                self._apply_icon_setting(PPCModName, QmodeICONIndex, 2)
                # OLD: self._apply_icon_setting(PPCModName, QmodeICONIndex, 1)

            elif q_mode in [3, 4, 5, 6]:
                print("This q_mode has not been defined.")

            else:
                raise ValueError(f"Invalid Qmode: {case.Qmode}")

# --------- PSSE related simulation class ---------
class PSSESimulationsFunctionsFinal:
    def __init__(self, setup: PSSESetupFunctionsFinal, plantSettings: cs.PlantSettings):
        self.plantSettings = plantSettings
        self.setup = setup
        self.psse = getattr(self.setup, 'psse', True)
        if self.psse:
            self.psspy = setup.psspy
        
    def run_psse_simulation(self, end_time):
        if self.psse:
            self.psspy.run(0, end_time, 9999, 1, 0)
        else:
            print(f"[TEST MODE] -- Would run simulation to time {end_time}")

    def clear_fault(self, time):
        if self.psse:
            self.psspy.dist_clear_fault(1)
        else:
            print(f"[TEST MODE] -- Would clear fault at {time}")
        
    def run_event_blocks(
        self, case: cs.Case, plantSettings: cs.PlantSettings,
        event_blocks: list):

        sim_end_time = case.Simulationtime + plantSettings.PSSE_flat_time
        current_time = plantSettings.PSSE_flat_time

        for block in event_blocks:
            eventType, eventData = block
            

            # The piece-wise signals are not considered as their are initialized in the setup
            if "piecewise" in eventType.lower():
                continue

            # Run of the discrete events, characterized by a tuple (type, time, x1, x2)
            event_time = eventData.get("time")
            x1_value = eventData.get("x1")
            x2_value = eventData.get("x2")

            if event_time is None:
                continue

            if event_time > current_time:
                self.run_psse_simulation(end_time=event_time)
                current_time = event_time

            # Fault event
            if eventType.lower().count('fault') > 0 and eventType != 'Clear fault':
                if self.psse:
                    # CTUIL CHANGE 5 (REPLACE): fault_type_analysis -> apply_fault_at_poi (PSSE_code/grid_checks.py).
                    #   Same arguments. The old function built an extra bus (9) and a branch in the middle of the run
                    #   and used U0 as the source voltage. The new one applies a 3p fault directly AT THE POI with the
                    #   impedance for the wanted residual voltage, using the real source voltage (case.E_thevenin
                    #   when V_POI is used). 1p / 2p / 2p-g faults are passed on to the old function unchanged.
                    #   To go back: use the OLD line.
                    apply_fault_at_poi(self, case, eventType, eventData)
                    # OLD: self.fault_type_analysis(case, eventType, eventData)
                else:
                    print(f"[TEST MODE] -- Would process fault event: {eventType} at t={event_time}")

                # If fault has duration x2, advance current_time 
                if "x2" in eventData and eventData["x2"]:
                    current_time = event_time + eventData["x2"]
                    self.run_psse_simulation(end_time=current_time)

                # Clear the fault
                self.clear_fault(current_time)

            # Other discrete events
            # Pref event
            # --- CTUIL MODIFICATION 2026-09-24 (NEW, documentation only) --- PURPOSE: D01.
            #   Confirmed and decided (option c): a Pref row applies as a single instantaneous step at
            #   event_time, using only X1 (the new Pref value, pu). X2 is read for other event types
            #   (e.g. a fault's duration, or an SCR row's X/R) but is NOT used here and has no effect
            #   on a Pref row -- there is no separate "ramp to X2" or "revert at X2" behaviour. This is
            #   documented behaviour, not a bug; no code change. Case-sheet guidance: leave X2 blank
            #   (or ignore it) on a Pref row.
            # --- END CTUIL MODIFICATION 2026-09-24 ---
            elif eventType == 'Pref' and x1_value is not None:
                self.Pref_change(x1_value, event_time)
                    
            # Qref event
            elif eventType == 'Qref' and x1_value is not None:
                self.Qref_change(x1_value, event_time)

            # SCR event
            elif eventType == 'SCR' and x1_value is not None and x2_value is not None:
                value_scr, value_xr = x1_value, x2_value
                self.scr_change(case, value_scr, value_xr, event_time)

            # Clear fault 
            elif eventType == 'Clear fault':
                self.clear_fault(event_time)
                
            # Flat run event for initialisation
            elif eventType  == 'PF/PSSE disconnect all ref.':
                print(f"[TEST MODE] -- Processing flat run for initialisation")
                continue
        
        # Final run to end of sim
        if current_time < sim_end_time:
            self.run_psse_simulation(end_time=sim_end_time)
               

    def perform_fault(self, fault_type: str, fault_to_bus: Union[float,int], Un: float):
        if self.psse:
            if fault_type == '3p fault':
                self.psspy.dist_3phase_bus_fault(fault_to_bus, 0, 3, Un, [0.0, 0.0])

            elif fault_type == '2p fault':
                self.psspy.dist_scmu_fault_3([0, 1, 2, fault_to_bus, 0, 1], [0.0, 0.0, 0.0, 0.0])

            elif fault_type == '2p-g fault':
                self.psspy.dist_scmu_fault_3([0, 1, 2, fault_to_bus, 0, 1], [0.0, 0.0, 0.0, 0.0])

            elif fault_type == '1p fault':
                self.psspy.dist_scmu_fault_3([0, 1, 1, fault_to_bus, 0, 1], [0.0, 0.0, 0.0, 0.0])

            else:
                return "Invalid selection! The event is not a supported fault type."
        else:
            print(f"[TEST MODE] -- Would perform fault of type {fault_type} on bus {fault_to_bus}")

    def clear_fault(self, time):
        if self.psse:
            self.psspy.dist_clear_fault(1)
        else:
            print(f"[TEST MODE] -- Would clear fault at {time}")

    def fault_type_analysis(self, case: cs.Case, eventType, eventData):
        
        # Calculate the grid impedance and reactance
        scr = case.SCR0
        xr = case.XR0

        Rg, Xg, Zbase = calculate_R_X_grid(scr, xr, self.plantSettings)

        # Get the plant settings and branches location in the PSSE model
        Un = self.plantSettings.Un
        Pn = self.plantSettings.Pn
        fault_from_bus = self.plantSettings.Volt_freq_meas_PoC_bus
        fault_to_bus = 9 # Related to the model in PSSE, not an input from the user       
    
        # Get the voltage (thevenin) in pu from the case
        vth = case.U0  

        # Get the event inputs
        eventTime = eventData['time']
        eventX1  = eventData['x1']
        eventX2 = eventData['x2']
        
        fault_type = eventType                       # Fault type
        fault_t0 = eventTime                         # Fault start time 
        fault_t1 = fault_t0 + eventX2                # Fault stop time
        resVf = eventX1                              # residual voltage during the fault (%)

        # Calculate the fault resistance and reactance
        Rf, Xf = calculate_R_X_fault(Rg, Xg, resVf, fault_type, vth)      
          
        if self.psse:

            # Run ahead to the event start
            self.psspy.run(0,fault_t0,100,1,0)

            # Update fault impedance in study case
            #self.psspy.bus_data_4(fault_to_bus, 0, [1,1,1,1], [Un,Un,0.0,1.0,0.9,1.0,0.9], 'faultbus')
            self.psspy.bus_data_3(fault_to_bus, [1,1,1,1], [Un,1.0,0.0,1.1,0.9,1.1,0.9], 'faultbus')
            self.psspy.branch_data_3(fault_from_bus,fault_to_bus, '1', 
                                [1,fault_from_bus,1,0,0,0],
                                [Rf,Xf,0.0,0.0,0.0,0.0,0.0,1.0,1.0,1.0,1.0,1.0],
                                [Pn,Pn,Pn,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0]
                                ,'FaultImp')
            
            # Perform the event fault
            result = self.perform_fault(fault_type, fault_to_bus, Un)

            if isinstance(result, str):
                return result
            
            # Run the simulation until the end of the fault
            self.run_psse_simulation(end_time = fault_t1)

            # Clear the fault
            #self.psspy.dist_clear_fault(1)           
            pass

        else:
            print(f"[TEST MODE] -- Would do fault_type_analysis for eventType={eventType} and eventData={eventData}")

    def _apply_var_setting(self, PPCModName: str, varIndex: int, value) -> None:
        """
        Applies a VAR setting. With Multimachine Enable = True the setpoint is
        sent once to the PPC, connected at PPC_bus (read from the Settings
        sheet's 'PPC Bus' field), which fans it out internally to all machines.
        With Multimachine Enable = False the PPC sits at the generator terminal
        bus, so the setpoint is written directly to the single aggregated
        machine's own controller. Neither case loops over plantSettings.Generators.
        """
        if self.plantSettings.MultimachineEnable:
            self.psspy.change_cctbusomod_var(self.plantSettings.PPC_bus, str(PPCModName), varIndex, value)
        else:
            gen = self.plantSettings.Generators[0]
            self.psspy.change_wnmod_var(gen.bus, psse_id(gen.machine_id), str(PPCModName), varIndex, value)

    # ================================================================================================
    # NEW METHOD  _dump_hplntdu_cons  -- CTUIL MODIFICATION 2026-09-29 (ported from v2.0, 2026-09-25)
    #   INTENTION  : diagnostic for H1 -- prints HPLNTDU's own CON block (1-based offset, absolute CON
    #                index, and live value), so a mismatch against HPLNTDU_PLANT_MVA_CON_OFFSET can be
    #                spotted by eye if your .dyr uses a non-standard HPLNTDU variant.
    #   CALLS      : self.psspy.cctmind_buso(bus, model, 'CON'), self.psspy.dsrval('CON', index).
    #   GIVES      : nothing (prints only). Not called automatically anywhere -- call it by hand from
    #                a debug session if _get_hplntdu_mva_ratio ever raises.
    #   PRECAUTION : purely read-only; safe to call at any time the case is loaded.
    # ================================================================================================
    def _dump_hplntdu_cons(self, count: int = 65) -> None:
        PPC_bus = self.plantSettings.PPC_bus
        PPCModName = self.plantSettings.PPC_model_name
        ierr, first_con = self.psspy.cctmind_buso(PPC_bus, str(PPCModName), 'CON')
        if ierr != 0 or first_con is None:
            print(f"[INFO] -- Could not locate {PPCModName}'s CON block at bus {PPC_bus} (ierr={ierr}); cannot list its CONs.")
            return
        print(f"[INFO] -- {PPCModName} CON block at bus {PPC_bus} starts at absolute CON {first_con}. "
              f"offset 58 should be 'Plant MVA' (CON(J+57), HPLNTDU.pdf p.1018):")
        print("      offset   absolute CON   value")
        for offset in range(1, count + 1):
            ierr, value = self.psspy.dsrval('CON', first_con + offset - 1)
            marker = "   <-- Plant MVA (CON(J+57))" if offset == HPLNTDU_PLANT_MVA_CON_OFFSET else ""
            print(f"      {offset:>6}   {first_con + offset - 1:>12}   {value if ierr == 0 else '?'}{marker}")

    # ================================================================================================
    # NEW METHOD  _get_hplntdu_mva_ratio  -- CTUIL MODIFICATION 2026-09-29 (ported from v2.0, 2026-09-25)
    #   INTENTION  : return Pn (plantSettings.Pn, the PoI connectivity quantum) divided by HPLNTDU's
    #                own MVA base, read LIVE from the loaded case -- the factor Pref_change/Qref_change
    #                use to convert a case-sheet Pref/Qref value (pu of Pn) into pu of HPLNTDU's own
    #                base. See the CTUIL MODIFICATION 2026-09-29 note above HPLNTDU_PLANT_MVA_CON_OFFSET.
    #   CALLS      : self.psspy.cctmind_buso (CON block, then VAR block if CON reads 0),
    #                self.psspy.dsrval (reads CON(J+57) first, VAR(L+36) as fallback).
    #   GIVES      : float, Pn / plant_mva.
    #   PRECAUTION : raises RuntimeError rather than silently returning a ratio of 1 -- a wrong silent
    #                ratio here would misapply every Pref/Qref event in the run. On a raise,
    #                _dump_hplntdu_cons() (call it directly) can help confirm the CON layout matches
    #                the manual for your installed model version. Also raises if the CON/VAR block
    #                itself cannot be located (ierr != 0 from cctmind_buso).
    # ================================================================================================
    def _get_hplntdu_mva_ratio(self) -> float:
        PPC_bus = self.plantSettings.PPC_bus
        PPCModName = self.plantSettings.PPC_model_name

        ierr, first_con = self.psspy.cctmind_buso(PPC_bus, str(PPCModName), 'CON')
        if ierr != 0 or first_con is None:
            raise RuntimeError(f"Could not locate {PPCModName}'s CON block at bus {PPC_bus}, ierr={ierr}")
        con_index = first_con + HPLNTDU_PLANT_MVA_CON_OFFSET - 1   # offset is 1-based: offset 1 == first_con
        ierr, plant_mva = self.psspy.dsrval('CON', con_index)
        if ierr != 0:
            raise RuntimeError(f"Could not read {PPCModName}'s Plant MVA CON #{con_index}, ierr={ierr}")

        if not plant_mva:   # 0 (or unreadable) -- the manual's "let PSS/E calculate it" convention
            ierr, first_var = self.psspy.cctmind_buso(PPC_bus, str(PPCModName), 'VAR')
            if ierr != 0 or first_var is None:
                raise RuntimeError(f"Could not locate {PPCModName}'s VAR block at bus {PPC_bus}, ierr={ierr}")
            var_index = first_var + HPLNTDU_CALCULATED_PLANT_MVA_VAR_OFFSET - 1
            ierr, plant_mva = self.psspy.dsrval('VAR', var_index)
            if ierr != 0 or not plant_mva:
                raise RuntimeError(
                    f"H1: {PPCModName}'s Plant MVA reads 0 in both CON(J+57) (#{con_index}) and "
                    f"VAR(L+36) 'Calculated Plant MVA' (#{var_index}), ierr={ierr}. Per the model "
                    "manual this means no downstream (machine-level) models are attached / "
                    "contributing MVA yet -- check load_psse_model() ran and the case's generators "
                    "are attached before this Pref/Qref event fires."
                )

        return self.plantSettings.Pn / plant_mva

    def Pref_change(self, value, event_time):
        """
        Change in the active power. Stepwise change.

        CTUIL MODIFICATION 2026-09-24 (documentation only, D01): applies as ONE instantaneous step to
        `value` (pu) at `event_time`. The case sheet's X2 column is not read for a Pref event and has
        no effect here -- confirmed and decided behaviour, not a bug. See the call site in
        run_event_blocks for the fuller note.
        """
        if self.psse:
            # --- CTUIL MODIFICATION 2026-09-29 (REPLACE, ported from v2.0 2026-09-25) --- PURPOSE: H1,
            # normalize pu-of-Pn to pu of HPLNTDU's own MVA base before writing the VAR. Ratio is now
            # fetched live from the model (see _get_hplntdu_mva_ratio), not a hand-set constant.
            # Printed during progress, as decided, so the applied ratio is always visible.
            ratio = self._get_hplntdu_mva_ratio()
            normalized_value = value * ratio
            print(f"[INFO] -- Set Pref to {value} p.u of Pn -> {normalized_value} p.u of HPLNTDU's own "
                  f"MVA base (Pn={self.plantSettings.Pn} MVA, ratio={ratio:.6f}) at t={event_time}")
            # OLD (2026-09-24): normalized_value = value * HPLNTDU_MVA_BASE_RATIO   # hand-set constant
            # OLD: print(f"[INFO] -- Set Pref to {value} p.u at t={event_time}")
            PPCModName = self.plantSettings.PPC_model_name
            PrefVARIndex = self.plantSettings.Pref_var_index + 1
            self._apply_var_setting(PPCModName, PrefVARIndex, normalized_value)
            # OLD: self._apply_var_setting(PPCModName, PrefVARIndex, value)
            # --- END CTUIL MODIFICATION 2026-09-29 ---
        else:
            print(f"[TEST MODE] -- Would set Pref at {value} p.u at t={event_time}")

    def Qref_change(self, value, event_time):
        """
        Change in the reactive power. Stepwise change.

        CTUIL MODIFICATION 2026-09-29 (ported from v2.0 2026-09-25, H1): normalizes to HPLNTDU's own
        MVA base, ratio fetched live from the model, same as Pref_change above.
        """
        if self.psse:
            ratio = self._get_hplntdu_mva_ratio()
            normalized_value = value * ratio
            print(f"[INFO] -- Set Qref to {value} p.u of Pn -> {normalized_value} p.u of HPLNTDU's own "
                  f"MVA base (Pn={self.plantSettings.Pn} MVA, ratio={ratio:.6f}) at t={event_time}")
            # OLD (2026-09-24): normalized_value = value * HPLNTDU_MVA_BASE_RATIO   # hand-set constant
            # OLD: print(f"[INFO] -- Set Qref to {value} p.u at t={event_time}")
            PPCModName = self.plantSettings.PPC_model_name
            QrefVARIndex = self.plantSettings.Qref_var_index + 1
            self._apply_var_setting(PPCModName, QrefVARIndex, normalized_value)
            # OLD: self._apply_var_setting(PPCModName, QrefVARIndex, value)
        else:
            print(f"[TEST MODE] -- Would set Qref at {value} p.u at t={event_time}")

    def scr_change(self, case: cs.Case, scr, xr, event_time):

        # Adjust the case scr and xr values
        case.SCR0 = scr
        case.XR0 = xr

        if self.psse:
            print(f"[INFO] -- Set SCR and XR parameters at t={event_time}")

            # Calculate the grid resistance and reactance based on the xr and scr ratios as well as the plant settings
            Rg, Xg, Zbase = calculate_R_X_grid(scr, xr, self.plantSettings)

            # Get the plant characteristics (e.g. grid branch indexes)
            grid_impedance_from_bus = self.plantSettings.Grid_impedance_branch_from_bus
            grid_impedance_to_bus = self.plantSettings.Grid_impedance_branch_to_bus
            grid_brn_id = self.plantSettings.Grid_branch_circuit_id

            # Change the grid branch data
            self.psspy.branch_data_3(grid_impedance_from_bus, grid_impedance_to_bus, psse_id(grid_brn_id), 
                                [1,grid_impedance_from_bus,1,0,0,0],
                                [Rg,Xg,0.0,0.0,0.0,0.0,0.0,1.0,1.0,1.0,1.0,1.0],
                                [self.setup._f,self.setup._f,self.setup._f,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0],
                                'GridImp')
            
        else:
            print(f"[TEST MODE] -- Would set SCR and XR parameters at t={event_time}")

    def phase_change(self, case, eventType, eventData):
        if self.psse:
            print(f"[INFO] -- Not covered in PSSE yet")

        else:
            print(f"[TEST MODE] -- Would apply phase_change - To complete")