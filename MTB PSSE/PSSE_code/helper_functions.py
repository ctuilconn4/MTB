"""
File including the helper functions used for the simulations setup in PSSE-based power system studies.

Features:
    - Calculation of grid impedance and fault impedance for short-circuit scenario setup.
    - Generation of PLB (*.plb) signal profile files for event-driven simulation (voltage, frequency, etc).
    - Piecewise/discrete event processing: supports building piecewise signals and simulation event blocks from user input.
    - Utility routines for validating, transforming, and assembling simulation event data.
    - Type-safe ID formatting for PSSE API compatibility.

Main Functions & Classes:
    - calculate_R_X_grid: Computes grid resistance/reactance from SCR and X/R ratio and plant parameters.
    - calculate_R_X_fault: Determines fault impedance given grid impedance, residual voltage, and event type.
    - create_plb_file: Writes signal profile files (time, voltage, frequency columns) for PSSE simulations.
    - Event: Class to generalize a simulation event with attributes and parameters.
    - create_piecewise_signal, process_case_events: Assemble event blocks, generate piecewise signals for simulation input.

External dependencies:
    - Imports from 'case_setup'.
    - Relies on standard libraries: os, math, typing, collections.

"""

# --------- Import necessary packages ---------
from __future__ import annotations 
import os
import math
from typing import Union, List
import math

# --------- Import necessary files ---------
import case_setup as cs

# --------- Resistance and reactance calculation function ---------
def calculate_R_X_grid(scr: float, xr: float, plantSettings: cs. PlantSettings):
    """
    Calculate grid impedance and reactance seen from fault using scr and xr ratio as well as plant settings.
    
    Input:
    - scr: Short Circuit Ratio at PoC. 
    - xr: X/R ratio. 
    - Uc: Voltage [kV]. Input from plantSettings
    - Pn: Nominal power [MVA]. Input from plantSettings

    Returns:
    - Rg
    - Xg 
    """
    try:
        # Read the inputs from the plantSettings
        Uc = plantSettings.Uc
        Un = plantSettings.Un
        Pn = plantSettings.Pn
        S_base = plantSettings.S_base

        # Calculate the reference parameters
        Z_base = (Un**2)/S_base
        scr_ = max(scr, 0.001)

        # Compute the grid resistance and reactance
        if (scr < 0.0):
            Rg = 0.0
            Rg_ = 0.0
            Xg = 0.0001
        else:
            denom = math.sqrt(1 + xr ** 2) * scr_
            if denom == 0 or Z_base == 0:
                raise ZeroDivisionError("Division by zero in the calculation of Rg and Xg")
            Rg_ = (Uc ** 2) / Pn / denom
            Rg = Rg_/Z_base
            Xg = (Rg_ * xr)/Z_base

        return Rg, Xg, Z_base
    
    except Exception as e:
        raise ValueError(f"[ERROR] Problem in grid impedance calculation: {e}")

def calculate_R_X_fault(Rg: float, Xg: float, resVf: float, fault_type: str, vth = float):
    """
    Calculate fault impedance (Rf, Xf) based on grid impedance and reactance, residual voltage at the fault and fault type.
    Results used as an input for PSSE fault analysis API
    Input:
    - Rg, Xg grid resistance and reactance from calculate_R_X_grid (ohm)
    - resVf: Residual voltage at the fault (X1 parameter of the corresponding event expressed in %)
    - vth: Voltage (thevenin) from the case, case.U0 (pu)
    - fault_type: fault scenario name (e.g., '3p fault', '1p fault', etc.) related to the name of thr event considered

    Returns:
    - Rfault, Xfault
    """
    res_ = min(max(resVf, 1e-6), vth - 1e-6)

    # Ratio calculation using thevenin equivalent model
    k_ =  res_ / (vth - res_)  

    # Fault resistance and reactance calculation for a 3-phase balanced fault
    Xf = k_ * Xg
    Rf = max(k_*Rg, Xf*0.01) # Floor to avoid zero resistance fault

    # The calculation made are accurate for balanced 3-phase faults. Approximate for the other fault types
    if fault_type == '3p fault':
        pass  

    elif fault_type in ['2p fault', '2p-g fault', '1p fault']:
        print(f'Fault resistance and reactance for {fault_type} are approximated in PSSE as only positive sequence are considered.')
    
    else:
        raise ValueError(f"Unknown fault type: {fault_type}")

    return Rf, Xf

# --------- Helping functions related to the simulation ---------
def create_plb_file(filename: str, folder_path: str, time_points: List, voltage_points: List, frequency_points: List):
    """
    Creates a .plb file for PSSE with columns: time, voltage, frequency. This is then used by PSSE to make the simulations. The plb file defines the voltage and frequency at the PoC at each timesets considered

    Args:
        filename (str): The name of the output .plb file (e.g., 'input_data.plb').
        folder_path (str): Path to the folder where the file will be saved.
        time_points (list): List of time values.
        voltage_points (list): List of voltage values (same length as time_points).
        frequency_points (list): List of frequency values (same length as time_points).
    """
    if not (len(time_points) == len(voltage_points) == len(frequency_points)):
        raise ValueError("All input lists must be of the same length. Check the input data")

    try:
        os.makedirs(folder_path, exist_ok=True)
        full_path = os.path.join(folder_path, filename)
        with open(full_path, "w") as f:
            for t, v, fr in zip(time_points, voltage_points, frequency_points):
                line = f"{t} {v} {fr}\n"
                f.write(line)
    except Exception as e:
        raise IOError(f"[ERROR] Could not create PLB file '{full_path}': {e}")
    
    return full_path

class Event:
    def __init__(self, event_type: str, start: Union[float, int], x1: Union[float, int],
                x2: Union[float, int]):
        """
        Class generalizing an event with named parameters.
        """
        self.event_type = event_type
        self.start = start
        self.x1 = x1
        self.x2 = x2

def is_missing(x):
        return x is None or (isinstance(x, float) and math.isnan(x)) or x == "" 

def create_piecewise_signal(events, flat_time, initial_value=1):
    """
    Creates a piecewise signals based on discrete values.
    """
    if not events:
        return [0], [initial_value]

    evs = sorted(events, key=lambda e: e.start)
    times = [0]
    vals  = [initial_value]
    curr  = initial_value

    for i, ev in enumerate(evs):
        t0 = ev.start + flat_time
        # 1) hold constant up to the event
        if times[-1] != t0:
            times.append(t0)
            vals.append(curr)

        # 2) if there's a step value, apply it
        if not is_missing(ev.x1):
            curr = float(ev.x1)
            # record the step
            times.append(t0)
            vals.append(curr)

        # 3) figure out how long to ramp until next event
        if i + 1 < len(evs):
            t1 = evs[i+1].start + flat_time
            dt = t1 - t0
        else:
            t1 = t0
            dt = 0

        # 4) if there's a ramp rate, integrate it
        if not is_missing(ev.x2) and float(ev.x2) != 0:
            curr = curr + float(ev.x2) * dt
            # emit the end of ramp
            if t1 != times[-1] or curr != vals[-1]:
                times.append(t1)
                vals.append(curr)

    # cleanup duplicates
    ct, cv = [times[0]], [vals[0]]
    for t, v in zip(times[1:], vals[1:]):
        if t != ct[-1] or v != cv[-1]:
            ct.append(t); cv.append(v)

    return ct, cv

def process_case_events(case: cs.Case, plantSettings: cs.PlantSettings):
    """
    Returns a time ordered list of simulation blocks.  All “piecewise”
    event types get collected into a single piecewise block each,
    and all other (discrete) events stand alone.
    """

    flat_time = plantSettings.PSSE_flat_time

    # Extract the raw events
    raw = [Event(*e[:4]) for e in case.Events 
        if str(e[0]).lower() != 'nan']
    raw.sort(key=lambda event: event.start)

    # Piecewise definition type
    piecewise_types = {"Voltage", "dVoltage", "Frequency", "Phase"}  
    piecewise_buckets = {t: [] for t in piecewise_types}
    discrete_blocks   = []

    for ev in raw:
        if ev.event_type in piecewise_types:
            piecewise_buckets[ev.event_type].append(ev)
        else:
            # Block related to single event
            param = {
                "type": ev.event_type,
                "time":       ev.start + flat_time,
                "x1":         ev.x1,
                "x2":         ev.x2,
            }
            discrete_blocks.append((ev.start + flat_time, ev.event_type, param))

    # Combine the piecewise sections in one block
    piecewise_blocks = []
    for typ, event_list in piecewise_buckets.items():
        if not event_list:
            continue
        # first timestamp is where this block “starts”
        t0 = event_list[0].start + flat_time

        # initial value: choose per‐type
        init = {"Voltage": case.U0,  "dVoltage": case.U0, "Frequency": plantSettings.Freq, "Phase": 0.0}[typ]

        if typ == "dVoltage":
            # Transform dVoltage events into cumulative Voltage events
            voltage_events = []
            for ev in sorted(event_list, key=lambda e: e.start):
                dv = float(ev.x1) if not is_missing(ev.x1) else 0.0
                real_v = init + dv
                voltage_events.append(Event("dVoltage", ev.start, real_v, 0.0))
            # Now build piecewise signal using the voltage_events
            times, vals = create_piecewise_signal(voltage_events, flat_time, initial_value=init)
            piecewise_blocks.append((t0, "dVoltage piecewise", (times, vals)))
        
        else:
            times, vals = create_piecewise_signal(event_list, flat_time, initial_value=init)
            piecewise_blocks.append((t0, f"{typ} piecewise", (times, vals)))

    # 5) merge & sort everything by their start time
    all_blocks = discrete_blocks + piecewise_blocks
    all_blocks.sort(key=lambda block: block[0])

    # 6) strip off the time‐key (we only need [block_type, params])
    result = []
    for _, btype, params in all_blocks:
        result.append((btype, params))

    return result

def psse_id(val: int) -> str:
    """
    PSSE API expects string-wrapped IDs. E.g. 1 -> '1'
    """
    sval = str(val)
    return sval





