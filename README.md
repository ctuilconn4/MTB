# MTB (Model Test Bench)

**MTB (Model Test Bench)** is an automation framework developed to support grid-compliance simulation studies using **PSS®E and PSCAD**. It automates the preparation and execution of selected simulation test cases and supports the analysis of simulation results.

The CTUIL MTB is intended to help generating-station owners, consultants and model developers evaluate generating-plant simulation models with reference to applicable **Indian grid requirements**, including the relevant Central Electricity Authority (CEA) technical standards and the CTUIL List of Studies.

The framework provides a structured and repeatable process for preparing test cases, running simulations in PSS®E and PSCAD, reviewing plant responses and identifying model issues that may require correction.

---

## MTB Compliance Workflow

The following workflow illustrates how MTB can be used for pre-submission verification and for addressing observations received during CTUIL's formal model review.

![MTB compliance workflow](https://raw.githubusercontent.com/ctuilconn4/MTB/main/images/Readme_images/mtb-compliance-workflow.png)

The process has two broad stages:

1. **Consultant / developer pre-submission verification:** Prepare the PSS®E and PSCAD simulation models, execute the selected test cases through MTB, visualise the responses and review the results using the CON4 Analyser. If the results do not meet the applicable CEA criteria, the model can be tuned and the MTB checks repeated before submission.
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

1. **Test Case Preparation** – Select and prepare the required test cases and verify the case setup and initial operating conditions.
2. **Batch Running of Simulation Cases** – Execute the selected PSCAD and PSS®E cases through the MTB automation workflow.
3. **Visualization Tool** – View and inspect PSCAD and PSS®E simulation results through a common HTML-based visualisation platform.
4. **CON4 Analyser** – Analyse compliance and non-compliance behaviour, identify response differences and determine areas where model tuning may be required.

The return arrows in the module-flow diagram represent the iterative debugging and refinement process. A developer can revisit the relevant preceding module, make corrections and repeat the required checks.

---

## MTB Wiki and Documentation

The MTB documentation is maintained in the project GitHub Wiki. The following pages provide the main entry points for users:

| Section | Documentation | Purpose |
|---|---|---|
| 1 | [MTB Wiki – Home](https://github.com/ctuilconn4/MTB/wiki) | Main documentation index and project guidance. |
| 2 | [PSSE: Overview and Documentation](https://github.com/ctuilconn4/MTB/wiki/1.-PSSE:-Overview-and-Documentation) | PSS®E MTB workflow, testcase workbook, configuration and simulation guidance. |
| 3 | [PSCAD: Overview and Documentation](https://github.com/ctuilconn4/MTB/wiki/2.-PSCAD:-Overview-and-Documentation) | PSCAD MTB workflow, testcase workbook, configuration and EMT simulation guidance. |

Refer to the Wiki pages for the detailed setup instructions and the latest project-specific procedures.

---

## Requirements

The MTB requires the relevant simulation software and Python environment to be installed and configured.

### Python Version Requirement

- **Required:** Python version below 3.14.
- **Recommended:** Python 3.14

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

- **PSS®E** – for RMS simulation studies.
- **PSCAD** – for EMT simulation studies.
- **Python** – Version below 3.14, preferably **Python 3.13.4**, for MTB automation scripts and supporting utilities.
- **Plotter dependencies** – for generating interactive simulation reports.

Users must have the appropriate software installations, licences, model files and compiler dependencies required by their simulation environment.
