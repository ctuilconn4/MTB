"""
Main execution file for batch simulations in PSSE.

Features:
    - Parses simulation configuration and initializes environment and project paths.
    - Orchestrates case-by-case simulation workflow, including model loading and event scheduling for multiple scenarios.
    - Integrates plant-specific settings and event blocks via the case_setup and PSSE helper modules.
    - Manages result output: stores raw simulation outputs, converts results to CSV, and copies/categorizes them for further analysis.
    - Includes optional post-simulation hooks for result processing and resource cleanup.
    - Supports progress logging, timing, and extensibility for new case/event types.

Main Functions & Classes:
    - main: Central logic controlling the simulation flow for all cases, including API calls and event handling.
    - run_psse: User-callable entry point for simulation execution, with customizable logging integration.

External dependencies:
    - Imports functions and classes from:
        - case_setup
        - PSSE_code.setup
        - PSSE_code.helper_functions
        - PSSE_code.sim_functions_psse
    - Standard libraries: os, sys, time

"""
# --------- Import necessary packages ---------
from __future__ import annotations 
import os
import sys
import time


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, os.pardir))
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

# --------- Import necessary files ---------
import case_setup as cs
from PSSE_code.setup import *
from PSSE_code.helper_functions import *
from PSSE_code.sim_functions_psse import *
from Plotter_code.plotter_metadata import PlotterMeta

# ==================================== CTUIL CHANGES: new modules (all in PSSE_code/) ====================================
# Each new behaviour is one function in one of these files; the call sites below are marked "CTUIL CHANGE <n>"
# and show the old line as a comment with the reason. To go back you only change the call.
from PSSE_code.ppc_flags import set_ppc_flags                            # change 9
# --- CTUIL MODIFICATION 2026-09-24 --- add_case_dyr_blocks (change 10) is no longer called from this
# file -- it moved into sim_functions_psse.py's load_psse_model() (see the CTUIL MODIFICATION note at
# its old call site below) because it now needs plantSettings.Generators[i].kind, which is only
# correct after read_generator_ratings() has run for THIS case.
# OLD IMPORT: from PSSE_code.ppc_flags import set_ppc_flags, add_case_dyr_blocks       # changes 9, 10
from PSSE_code.run_control import run_flat_period                        # change 11
from PSSE_code.plb_v2 import copy_file_overwrite                         # change 7
from PSSE_code.ic_check import InitialConditionError                     # change 8 (skip_case policy)
from PSSE_code.seven_cases_link import ensure_seven_cases                # CTUIL 2026-10-14: seven steady-state cases
# ========================================================================================================================

# --------- Main execution function ---------
def main(overwrite_seven_cases=None):
    '''
    overwrite_seven_cases (CTUIL 2026-10-14): None = use config.ini 'Overwrite seven cases' (default off);
    True = prepare the needed seven-case files again even if converged ones exist; False = keep converged ones.

    Main loop with the subsequent steps that must be undertaken to proceed with the analysis
    
    '''
    # Get the config
    config = ReadConfig()

    # Start main timing
    overall_start = time.perf_counter()

    # Get the event types and plant settings
    plantSettings, _, _, _, _, psseCases = cs.setup(config.sheetPath, pscad=False, pfEncapsulation=None)
    
    # Get the base paths
    mtb_code_path, result_folder_path, psse_mtb_sav_path, psse_mtb_dyr_path = path_definition(config)
   
    # Setup class for PSSE APIs.
    psse_setup = PSSESetupFunctionsFinal(config, plantSettings, psse=True)
    
    # Simulation class for PSSE APIs.
    psse_simulation = PSSESimulationsFunctionsFinal(psse_setup, plantSettings)
   
    # --- CTUIL MODIFICATION 2026-10-14 (seven cases) --- prepare, ONCE, the seven steady-state files the cases of this
    # run need (only the missing / failed / out-of-date ones, unless overwrite is asked for); every matching case then
    # starts from its converged file. Never stops the run: a file that cannot be prepared means that case runs its own
    # dispatch. Remove this call (or set config 'Use seven cases = off') to go back to the per-case dispatch.
    ensure_seven_cases(psse_setup, psseCases, overwrite=overwrite_seven_cases)
    # --- END CTUIL MODIFICATION 2026-10-14 ---

    # Prepare the dyr_file
    append_data_to_dyr_file(psse_mtb_dyr_path, plantSettings)

    for case in psseCases:
        print(f"\n--- Starting simulation for case {case.rank}: {case.Name}. Duration: {case.Simulationtime} sec---")
        case_start = time.perf_counter()

        # Set the case folder and output file location
        sav_case_path, dyr_case_path, case_folder_path, status_message = setup_case_files(mtb_code_path, case, psse_mtb_dyr_path, psse_mtb_sav_path)
        print('Case folder creation status: ', status_message)

        # CTUIL CHANGE 10 (NEW, optional): fast frequency response (FFR) model.
        #   If the case sheet has FFR = 1 for this case, the FFR record (template file from config.ini
        #   'FFR template path') is appended to THIS CASE'S own .dyr copy only. Other cases never see it and no
        #   clean-up is needed. Cases with FFR empty or 0: the function does nothing.
        #   Remove: delete this one line.
        # --- CTUIL MODIFICATION 2026-09-24 --- PURPOSE: WTGIBFFRA needs one record per generator
        #   with each generator's bus/ID substituted in, and skips SVGs -- but a generator's
        #   plantSettings.Generators[i].kind (IBR/SVG) is only set by read_generator_ratings(), which
        #   runs INSIDE load_psse_model(), AFTER this point in main(). Calling add_case_dyr_blocks
        #   here would see last case's stale kind (or the 'IBR' default, on the very first case), so
        #   the call moved to sim_functions_psse.py's load_psse_model(), right after
        #   read_generator_ratings() and before dyre_new() reloads the .dyr. Nothing to call here now.
        # OLD CALL (moved -- see load_psse_model in sim_functions_psse.py):
        # add_case_dyr_blocks(dyr_case_path, case, config)

        # Process the events related to the case
        event_blocks = process_case_events(case, plantSettings)

        # Load psse model for the case
        psse_setup.load_psse_model(case, sav_case_path, dyr_case_path, config)

        # Setup the Pmode and Qmode for the case
        # CTUIL CHANGE 9 (REPLACE): set_P_mode + set_Q_mode -> set_ppc_flags (PSSE_code/ppc_flags.py).
        #   The old Q mode function wrote the wrong RefFlag for q(u) and pf (they were swapped), and flags could only
        #   be the ones the Pmode / Qmode drop-downs offer. set_ppc_flags writes RefFlag, Fflag and Qflag from the
        #   case columns RefFlag / Fflag / Qflag when they are filled in, otherwise from Qmode / Pmode with the
        #   corrected mapping, refuses Qflag = 0, and prints Excel / written / model values side by side.
        #   To go back: comment the set_ppc_flags line and un-comment the two OLD lines (their digits are fixed too).
        set_ppc_flags(psse_setup, case)
        # OLD: psse_setup.set_P_mode(case)
        # OLD: psse_setup.set_Q_mode(case)

        # Setup the system based on the event and initial parameters (e.g creation of the voltage source)
        plb_files_list, piece_wise_profiles = psse_setup.setup_events(case, plantSettings, event_blocks, case_folder_path)

        # Setup measurements creation
        psse_setup.measurement_channels()

        # Setup of the output file location
        # (CTUIL CHANGE 8 is inside set_output_file: it now checks the initial conditions. With config
        #  'IC suspect policy = skip_case' the case is skipped here and the batch goes on with the next case;
        #  with 'stop' (default) the exception ends the run; with 'warn' nothing is raised.)
        try:
            output_file_path = psse_setup.set_output_file(case, case_folder_path)
        except InitialConditionError:
            if getattr(config, 'ic_policy', 'stop') == 'skip_case':
                print(f"[WARNING] -- Case {case.rank} skipped: suspect initial conditions (see IC_suspects_case_{case.rank}.txt).")
                cleanup_list_file(plb_files_list)
                continue
            raise

        # ================================================================================================
        # CTUIL MODIFICATION 2026-09-24 (NEW) -- PURPOSE: F1 (revised), debug .sav/.snp before the
        #   dynamic simulation starts for this case (see save_debug_snapshot in sim_functions_psse.py
        #   for the naming scheme / why it cannot overwrite anything else).
        # ================================================================================================
        psse_setup.save_debug_snapshot(case, sav_case_path, "pre_run")

        # CTUIL CHANGE 11 (NEW): run the settle (flat) period 0 -> 'PSSE flat time' before the first event.
        #   The event times and PLB profiles are already shifted by the flat time, but nothing ran that interval,
        #   so the first event started while the model was still settling. run_event_blocks below is unchanged:
        #   it already starts at current_time = flat time. Remove: delete this one line to go back.
        #   Keep 'PSSE flat time' (Settings sheet) equal to 'psseflattime' (Plotter_code/config_plotter.ini).
        run_flat_period(psse_simulation, case, plantSettings)

        # Run the simulation
        psse_simulation.run_event_blocks(case, plantSettings, event_blocks)

        # ================================================================================================
        # CTUIL MODIFICATION 2026-09-24 (NEW) -- PURPOSE: F1 (revised), debug .sav/.snp after the
        #   dynamic simulation ends for this case, before the .outx is converted/moved below.
        # ================================================================================================
        psse_setup.save_debug_snapshot(case, sav_case_path, "post_run")

        # Copy the result file in the main repository
        # CTUIL CHANGE 7 (REPLACE): copy_file_repo -> copy_file_overwrite (PSSE_code/plb_v2.py). copy_file_repo does not
        #   copy when a file of the same name is already in the working folder, so after a crashed run the OLD .outx
        #   could be converted to csv and plotted as the result of this case. copy_file_overwrite always copies.
        copy_file_overwrite(output_file_path)
        # OLD: copy_file_repo(output_file_path)

        # Convert the results to csv files
        result_csv_filename = psse_setup.convert_out_to_csv(case, output_file_path)
        
        # Adjust the csv files for the plotting
        new_file_name = psse_results_preparation(result_csv_filename, case, plantSettings)

        # Copy the results (.csv) from the case folder to the common result folder 
        move_result_status = move_result_file(mtb_code_path, new_file_name, result_folder_path)
        print('Move result status:', move_result_status)

        # Clean the copied files
        cleanup_list_file(plb_files_list)
        result_files_list = [output_file_path, result_csv_filename]
        cleanup_list_file(result_files_list)

        case_end = time.perf_counter() 
        print(f"--- Finished simulation for case {case.rank} in {case_end - case_start:.2f} seconds ---")

    # Clean the dyr_file
    remove_lines_from_dyr_file(psse_mtb_dyr_path, plantSettings)

    # Write plotter metadata so the plotter can run without the testcases file.
    # Generator.mbase is populated by load_psse_model(), so this must come after the loop.
    if psseCases:
        meta_path = PlotterMeta.from_plant_settings(plantSettings, psseCases).save(result_folder_path)
        print(f'Plotter metadata written to {meta_path}')
    

if __name__ == "__main__":
    main()

# --------- Run function (used in the GUI interface) ---------
def run_psse(log_fn=print, overwrite_seven_cases=None):
    """
    Runs the main PSSE simulation loop and logs messages via log_fn
    """
    # Example of logging
    log_fn("Starting PSSE simulation...")

    main(overwrite_seven_cases=overwrite_seven_cases)   # CTUIL 2026-10-14