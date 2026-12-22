# MTB (Model Test Bench)

**MTB (Model Test Bench)** is an automation framework developed to support grid-compliance simulation studies using **PSSE and PSCAD**. It automates the preparation and execution of selected simulation test cases and supports the analysis of simulation results.

The CTUIL MTB is intended to help generating-station owners, consultants and model developers evaluate generating-plant simulation models with reference to applicable **Indian grid requirements**, including the relevant Central Electricity Authority (CEA) technical standards and the CTUIL List of Studies.

The framework provides a structured and repeatable process for preparing test cases, running simulations in PSSE and PSCAD, reviewing plant responses and identifying model issues that may require correction.

---

## MTB Compliance Workflow

The following workflow illustrates how MTB can be used for pre-submission verification and for addressing observations received during CTUIL's formal model review.

![MTB compliance workflow](https://raw.githubusercontent.com/ctuilconn4/MTB/main/images/Readme_images/mtb-compliance-workflow.png)

The process has two broad stages:

1. **Consultant / developer pre-submission verification:** Prepare the PSSE and PSCAD simulation models, execute the selected test cases through MTB, visualise the responses and review the results using the CON4 Analyser. If the results do not meet the applicable CEA criteria, the model can be tuned and the MTB checks repeated before submission.
2. **CTUIL formal review:** Submit the model and supporting MTB results for CTUIL review. If observations are issued, the developer can revise the model and return to the MTB testing stage before resubmitting the updated results.

The timelines shown in the workflow are indicative process durations, not guaranteed completion times.

> **Important**
>
> MTB is a supporting tool for systematic simulation testing and model evaluation. Execution of the predefined test cases, or satisfactory results in those cases, does not by itself establish complete compliance with applicable requirements or constitute CTUIL approval.
>
> The predefined test cases are based on the applicable CEA technical standards and CTUIL study requirements. They provide a structured basis for evaluation, but additional cases or analyses may be necessary depending on the generating plant, its control systems, the connection conditions and the specific study requirements.
>
> The responsibility for ensuring that the submitted models accurately represent the generating plant and satisfy the applicable requirements remains with the relevant project stakeholders. The assessment of grid security and model acceptability may require additional studies and technical review beyond the MTB test results.

---

## MTB Module Flow

MTB is organised as a sequence of modules. The process is iterative: developers can return to an earlier module to correct inputs, debug the setup, rerun simulations or investigate response differences before proceeding.

![MTB module flow](https://raw.githubusercontent.com/ctuilconn4/MTB/main/images/Readme_images/mtb-module-flow.png)

The main modules are:

1. **Build Scenarios** – Select and prepare the required test cases and verify the case setup and initial operating conditions.
2. **Batch Running of Simulation Cases** – Execute the selected PSCAD and PSSE cases through the MTB automation workflow.
3. **Visualization Tool** – View and inspect PSCAD and PSSE simulation results through a common HTML-based visualisation platform.
4. **CON4 Analyser** – Analyse compliance and non-compliance behaviour, identify response differences and determine areas where model tuning may be required.

The return arrows in the module-flow diagram represent the iterative debugging and refinement process. A developer can revisit the relevant preceding module, make corrections and repeat the required checks.

---

## MTB Wiki and Documentation

The MTB documentation is maintained in the project GitHub Wiki. The following pages provide the main entry points for users:

| Section | Documentation | Purpose |
|---|---|---|
| 1 | [MTB Wiki – Home](https://github.com/ctuilconn4/MTB/wiki) | Main documentation index and project guidance. |
| 2 | [PSSE: Overview and Documentation](https://github.com/ctuilconn4/MTB/wiki/1.-PSSE:-Overview-and-Documentation) | PSSE MTB workflow, testcase workbook, configuration and simulation guidance. |
| 3 | [PSCAD: Overview and Documentation](https://github.com/ctuilconn4/MTB/wiki/2.-PSCAD:-Overview-and-Documentation) | PSCAD MTB workflow, testcase workbook, configuration and EMT simulation guidance. |

Refer to the Wiki pages for the detailed setup instructions and the latest project-specific procedures.

---

## MTB Scope: What It Covers and Excludes

The MTB is a framework for dynamic simulation testing and evidence. It does not replace the other checks that sit around it.

**Table 1: MTB scope**

| Area | What the MTB covers | What the MTB does not cover |
|---|---|---|
| Simulation | Dynamic RMS (PSSE) and EMT (PSCAD) test cases, run in batches | Steady-state and power quality simulation studies; the seven PSSE operating points are used only as initial conditions for the dynamic tests |
| Model checks | Automated compliance checks of simulation outputs against configured criteria | Model sanity checks |
| Results | Interactive HTML plots and traceable evidence for each test, restricted to parameters at the POI | Review of unit-level simulation results; review of equipment-level plots in plant simulations benchmarking of PSSE and PSCAD result |
| Documentation | Run records linking cases, model revisions and criteria versions | Review of test reports and other documentation |
| Plant types | Renewable energy sources, with emphasis on dynamic requirements where re-tuning is time-consuming | Other plant types |

---

## Applicability and Responsibility for Compliance

Use of MTB in grid-integration processes is voluntary, though strongly recommended, as it helps expedite grid integration. The predefined test cases are designed to identify non-compliant behaviour broadly; they are not exhaustive or fixed. Existing cases can be edited, and new cases added when relevant to assess compliance for a specific plant. Using MTB, including its predefined case sets, does not guarantee model compliance. The plant owner remains responsible for ensuring that models comply with the requirements applicable at any time, regardless of which test cases were run.

Regardless of which test cases are run or passed, the connected plant must not cause grid instability or reduce grid security. Passing the predefined (or any) MTB test cases does not by itself constitute approval. A model will not be approved unless there is sufficient confidence, established through any additional analysis and testing required, that this condition is met.

---

## Requirements

The MTB requires the relevant simulation software and Python environment to be installed and configured.

### Python Version Requirement

**Required:** Python **3.14** or **3.13.4** only. 

Install the main MTB Python dependencies from the repository root:

```bash
python -m pip install -r requirements.txt
```

If the plotter has a separate dependency file, install those dependencies from its directory:

```bash
cd plotter
python -m pip install -r requirements.txt
```

The principal software requirements are:

- **PSSE** – for RMS simulation studies.
- **PSCAD** – for EMT simulation studies.
- **Python** – version 3.14 or 3.13.4, for MTB automation scripts and supporting utilities.
- **Plotter dependencies** – for generating interactive simulation reports.

Users must have the appropriate software installations, licences, model files and compiler dependencies required by their simulation environment.

We thank the Danish Energy Agency (DEA) for extensive its valuable technical support and Cooperation in the development of the Model Test Bench (MTB), tailored to meet the specific requirements of the Indian grid. The Cooperation has been part of the India Denmark Energy Partnership (INDEP)
