# Debug_tools -- how to use this folder

This folder is a completely separate, standalone set of Python scripts for testing any of the
CTUIL-added functions **on their own**, with parameters you choose, without running a full
batch of PSS/E cases. Nothing in the rest of the project reads this folder or imports from it,
and nothing in this folder changes any of the other project files. It exists purely so that when
a run behaves unexpectedly, you can pull the ONE function that misbehaved out of the batch and
run it by itself, as many times as you like, with whatever inputs you want to try.

## The idea in one paragraph

A batch run calls dozens of functions across hundreds of cases, so when something looks wrong in
the results it is hard to tell which function, and which input, caused it. The scripts here let
you call any single function directly: you either use the ready-made SAMPLE_* values already in
the file, or you open the real project file the failing run used, add one `print(...)` line right
before the call that misbehaved (printing the exact arguments going into it -- `case.rank`,
`case.P0`, `sav_in`, whatever that function takes), run the batch once to get those real values
printed in the log, and then paste them into the matching `SAMPLE_*` block in the matching
`debug_*.py` file here. Now you can run that ONE function, alone, as many times as you want,
changing one value at a time, without waiting for the rest of the batch.

## Two ways to run these scripts: MOCK mode and REAL mode

**MOCK mode** (the default in every script here) needs no PSS/E installation at all. Every script
builds a small stand-in for `psspy` (a Python class called `MockPsspy`, defined once in
`_debug_common.py`) that answers PSS/E-style calls with made-up but consistent numbers. This lets
you:
- run these scripts on any computer, including one without PSS/E, e.g. to understand what a
  function does or to try out the debug tools themselves;
- see the exact sequence of PSS/E calls a function makes (`env['psspy'].print_calls()` in most
  scripts) -- often the fastest way to spot that a function is reading the wrong bus, or not
  calling something you expected it to call at all;
- get a fast, safe first look at a function's behaviour before trying it against the real model.

The numbers MOCK mode produces are illustrative, not a substitute for PSS/E's own load-flow /
dynamics solution. Use it to rehearse a call and understand a function's logic, then confirm the
real answer with REAL mode on a machine that has PSS/E.

**REAL mode** connects to your actual PSS/E installation, following exactly the same startup
steps as `PSSE_code/execute_psse.py`'s `main()`: it reads your real `config.ini`, reads your real
Excel case sheet, and starts PSS/E through the same `PSSESetupFunctionsFinal` /
`PSSESimulationsFunctionsFinal` classes the batch itself uses. `_debug_common.py`'s
`connect_real()` function does all of this in one call. Use REAL mode when MOCK mode's simplified
numbers are not good enough to reproduce your issue, or when you want the true PSS/E answer for a
specific case.

**Important: pick ONE mode per Python run.** `psspy` and `PSSE_code/set_dispatch.py` are only
ever imported once per Python process (Python caches modules on import), so switching between
MOCK and REAL mode in the middle of one script run can leave some functions still talking to the
first mode's psspy object. If you want to compare MOCK and REAL answers, run the script twice --
two separate `python ...` commands -- once with `USE_REAL = False` and once with `True` (or, for
`debug_set_dispatch.py`, by editing which lines run in `if __name__ == "__main__":`).

## How to run a script

From the project's own Python (the one that has `pandas` and, for REAL mode, PSS/E's `psspy`
importable), from the project root folder:

```
python Debug_tools/debug_dispatch_adapter.py
```

Each `debug_*.py` file runs, by default, every `debug_xxx()` function it defines, one after
another, and prints a labelled section for each. To run only ONE function while you are chasing a
specific problem, open the file, scroll to the `if __name__ == "__main__":` block at the bottom,
and comment out the calls you do not need right now.

## The one workflow you will actually use

1. A batch run produces a wrong or unexpected result for some case.
2. Open `MTB_PSSE_File_Guide_Process_Flow.docx` (Part D, file location quick reference) or the
   file-header comment at the top of each new `PSSE_code/*.py` / `Plotter_code/*.py` file to find
   which function is responsible for the behaviour you are chasing.
3. Open that project file (not this folder) and add one `print(...)` right before the call that
   worries you, printing exactly what is being passed in. For example, in
   `PSSE_code/sim_functions_psse.py`, right before `dispatch_with_poi_voltage(self, case, sav_in)`
   is called:
   ```python
   print("DEBUG", case.rank, case.P0, case.V_POI, sav_in)
   ```
4. Run the batch once (just for this one case, if you can -- comment out the other cases in the
   Excel sheet, or let it run and find this case's line in the log).
5. Copy the printed values into the matching `SAMPLE_*` block in the matching `debug_*.py` file
   here (for this example, `debug_dispatch_adapter.py`'s `SAMPLE_CASE` / `SAMPLE_CASE_WITH_V_POI`
   and `SAMPLE_SAV_IN`).
6. Remove the temporary `print(...)` line from the project file (step 3) -- it does not belong in
   the delivered code.
7. Run `python Debug_tools/debug_dispatch_adapter.py` and read the output. Change one value at a
   time and re-run to isolate what is causing the behaviour.
8. If you need the TRUE PSS/E answer rather than the mock's illustrative one, switch that script
   to REAL mode (see the `USE_REAL` flag near the top of the file, or the `connect_real()` block
   commented out in `__main__`) and point it at the real `.sav` for that case.

## Which file covers which part of the project

| Debug script | Covers (from) | Needs psspy? |
|---|---|---|
| `debug_dispatch_adapter.py` | `PSSE_code/dispatch_adapter.py` -- `apply_grid_source`, `read_generator_ratings`, `dispatch_generators_legacy`, `legacy_qref_to_pf`, `case_to_dispatch_options`, `collect_dispatch_outputs`, `check_machine_set`, `dispatch_operating_point`, `read_poi_voltage`, `dispatch_with_poi_voltage` | Yes (mocked) |
| `debug_set_dispatch.py` | `PSSE_code/set_dispatch.py` (your own file, unmodified) -- `convert_case`, `read_machines`, `q_for_pf`, `distribute_q`, `solve_and_measure`, `set_p`, `set_q`, `report`, `run_case` | Yes (mocked) |
| `debug_grid_checks.py` | `PSSE_code/grid_checks.py` -- `check_grid_model`, `apply_fault_at_poi` | Yes (mocked) |
| `debug_ic_check.py` | `PSSE_code/ic_check.py` -- `start_dynamics_checked` (and the `SUSPECT_PATTERN` / `NEGATION_PATTERN` regexes) | Yes (mocked) |
| `debug_ppc_flags.py` | `PSSE_code/ppc_flags.py` -- `legacy_flags_from_modes`, `set_ppc_flags`, `audit_ppc_flags`, `add_case_dyr_blocks` | Yes (mocked) |
| `debug_run_control.py` | `PSSE_code/run_control.py` -- `run_flat_period` | Yes (mocked) |
| `debug_pref_step_verification.py` | `PSSE_code/helper_functions.py` (`process_case_events`, `create_piecewise_signal`) and `PSSE_code/sim_functions_psse.py` (`run_event_blocks`, `Pref_change`) -- proves a `'Pref'` event is applied as a single instantaneous VAR step, never a Python-built ramp, and gives tools to check a real run's log/csv the same way | Yes (mocked); log/csv checks need no psspy |
| `debug_pref_audit.py` | Reads the Pref VAR **back** from the loaded model right after `PSSE_code/sim_functions_psse.py`'s `Pref_change()` writes it (new `audit_pref_value` / `write_and_audit_pref`, mirroring `ppc_flags.audit_ppc_flags`'s Excel/written/in-model pattern for a VAR instead of an ICON) -- built to settle whether two differently-targeted Pref cases genuinely receive different values. Read-back verified only for Multimachine Enable = True; the `dsrval` VAR-reader name is unverified against the PSS/E API manual (see the file's own docstring) | Yes (mocked); REAL-mode read-back API name needs confirming against your PSS/E version |
| `debug_snap_vs_ppc_flags.py` | Runs the REAL, unmodified `PSSE_code/sim_functions_psse.py`'s `PSSESetupFunctionsFinal.load_psse_model()` followed by `PSSE_code/ppc_flags.py`'s `set_ppc_flags()` -- the exact two calls and order `PSSE_code/execute_psse.py`'s `main()` makes -- and prints the full, numbered list of every psspy call made, marking exactly where `snap(...)` (the .snp file write) falls relative to the RefFlag/Fflag/Qflag ICON write(s). Proves, from the real code, that the snapshot is always saved BEFORE that case's PPC flag correction is written -- for every case, not one specific one | Yes (mocked); ordering is a property of the code's call sequence, not of PSS/E's numbers, so this needs no REAL-mode confirmation |
| `debug_case_extras.py` | `PSSE_code/case_extras.py` -- `read_extra_columns`, `read_extra_settings`, `read_extra_config` | No (pure Python + pandas) |
| `debug_plb_v2.py` | `PSSE_code/plb_v2.py` -- `write_plb_file`, `copy_file_overwrite` | No (pure Python) |
| `debug_svg_plots.py` | `Plotter_code/svg_plots.py` -- `set_svg_indices`, `skip_generator_trace` | No (pure Python) |

Every function these scripts call is imported UNMODIFIED from the real project file
(`from PSSE_code.dispatch_adapter import apply_grid_source`, and so on) -- you are always
exercising the exact same code the batch run uses, never a copy.

## `_debug_common.py` -- the shared foundation

You should not normally need to edit this file, but it is worth knowing what it gives every
`debug_*.py` script:

- `make_case(**overrides)`, `make_generator(**overrides)`, `make_generators_sample()`,
  `make_plant_settings(**overrides)`, `make_config(**overrides)` -- lightweight stand-ins for
  `case_setup.Case`, `.Generator`, `.PlantSettings` and `PSSE_code.setup.ReadConfig`, pre-filled
  with sensible defaults so you only have to override the fields your scenario actually needs.
- `MockPsspy` -- the mock PSS/E described above. Its `__init__` parameters (machine list, slack
  bus, base voltage, whether the load flow "converges", whether it reports suspect initial
  conditions, and so on) are the knobs you turn to build a scenario. `print_calls()` on any
  MockPsspy instance shows every call made to it, in order, with its exact arguments.
- `MockSetup` / `MockSim` -- minimal stand-ins for `PSSESetupFunctionsFinal` /
  `PSSESimulationsFunctionsFinal`, enough for every function in this folder to run against.
- `make_mock(...)` -- the one-call convenience most scripts use: builds a MockPsspy plus matching
  plantSettings / config / setup / sim objects, and installs the mock as `psspy` itself so that
  even code that does `import psspy` internally (like `PSSE_code/set_dispatch.py`) picks it up.
- `connect_real(config_path=None, sav_path=None)` -- the REAL-mode bootstrap described above.
- `section(title)` / `kv(**values)` -- the small print helpers you see used throughout every
  script, to keep debug output easy to scan.

## Known mock simplifications (do not mistake these for real PSS/E behaviour)

- `MockPsspy.brnflo` (used for reading P/Q at a measurement branch) simply sums the P and Q of
  every machine in its list -- it ignores which buses you actually asked for and has no network
  losses. This is why `debug_set_dispatch.py`'s `set_p` demo converges in fewer passes than a
  real case with real losses would.
- `MockPsspy.busdat('PU')` (POI voltage) is a straight-line approximation,
  `V = E - voltage_drop_per_unit_e`, not a real load-flow solution -- good enough to exercise
  `dispatch_with_poi_voltage`'s voltage-correction loop, not a substitute for the real answer.
- `MockSim.fault_type_analysis` (the OLD, untouched fault function that `apply_fault_at_poi` falls
  back to for non-3-phase faults) is a stub that only prints a note. To actually exercise that old
  code path, use REAL mode.
- Every `SAMPLE OUTPUT` comment block in these files was captured by actually running that script
  in MOCK mode (not written by hand) -- if your own run prints something different after you
  change a `SAMPLE_*` value, that is expected: the comment shows what the DEFAULT values produce,
  as a reference point.

## If you change a real project file

These scripts import the real functions, so if `PSSE_code/dispatch_adapter.py` (or any other
covered file) is ever edited, re-run the matching `debug_*.py` script afterwards -- if its
behaviour changed, the printed output will differ from the `SAMPLE OUTPUT` comment, which is
itself a quick regression check.
