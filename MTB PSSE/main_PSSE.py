"""
Graphical frontend for configuration and execution of PSSE-based simulation workflows.

Features:
    - Provides a PyQt5-based user interface for editing, validating, and saving simulation configuration options.
    - Facilitates robust file and folder browsing for all user-editable config paths.
    - Integrates a threaded runner for launching PSSE batch simulations without freezing the GUI.
    - Redirects Python stdout/stderr to a QTextEdit log pane, enabling real-time monitoring of simulation execution and logs.
    - Performs input validation (file paths, folder paths, numeric entries) before saving or launching a simulation.
    - Displays logo branding and basic usage feedback with message dialogs and status reporting.

Main Classes & Functions:
    - EmittingStream: Routes print/log outputs directly to the GUI log pane.
    - RunThread: QThread subclass to execute PSSE simulations in the background and emit progress/status messages to the GUI asynchronously.
    - MainWindow: Central widget managing form fields, config mapping, validation, saving/loading config, and launching simulations.

External dependencies:
    - PyQt5 widgets, core, and GUI modules.
    - Standard libraries: sys, os, io, time, configparser
    - Imports project modules: case_setup, PSSE_code.setup (ReadConfig), PSSE_code.execute_psse (run_psse)

"""
# Import necessary packages
import sys
import os
import io
import time
import urllib.parse
from PyQt5.QtWidgets import *
from configparser import ConfigParser
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QPixmap, QFont

from Plotter_code.read_configs import CONFIG_PATH as PLOTTER_CONFIG_PATH
PSSE_CONFIG_PATH = "config.ini"

from PSSE_code.execute_psse import run_psse
# CTUIL CHANGE 14 (NEW): exception raised when PSS/E reports suspect initial conditions (PSSE_code/ic_check.py).
# The file imports neither psspy nor PyQt, so it is safe to import here.
from PSSE_code.ic_check import InitialConditionError
from Plotter_code.plotter import main as plotter_main


# ---- Utility function: Surgical INI line update ----
def update_ini_file_preserving_comments(ini_path, updates, section):
    with open(ini_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    out_lines = []
    in_section = False
    updated_keys = set()
    section_header = f'[{section}]'
    for i, line in enumerate(lines):
        stripped = line.strip()
        # Section detection
        if stripped.lower() == section_header.lower():
            in_section = True
            out_lines.append(line)
            continue
        elif in_section and stripped.startswith('[') and stripped.endswith(']') and stripped.lower() != section_header.lower():
            in_section = False
        # Inside section and key line
        written = False
        if in_section and '=' in line and not line.lstrip().startswith(";"):
            k, sep, v = line.partition('=')
            key = k.strip()
            if key in updates:
                if key not in updated_keys:
                    new_val = updates[key]
                    updated_keys.add(key)
                    out_lines.append(f"{key} = {new_val}\n")
                # SKIP ALL FURTHER OCCURRENCES for this key!
                written = True
        if not written:
            out_lines.append(line)
    # If section is at end and missing keys, add them at the end of section
    if in_section:
        missing_keys = set(updates) - updated_keys
        for key in missing_keys:
            val = updates[key]
            out_lines.append(f"{key} = {val}\n")
    # If section not found at all, append with fresh keys
    if section_header not in [l.strip() for l in lines]:
        out_lines.append(f"\n{section_header}\n")
        for key, val in updates.items():
            out_lines.append(f"{key} = {val}\n")
    with open(ini_path, 'w', encoding='utf-8') as f:
        f.writelines(out_lines)

# ---- Threaded stubs ----
class RunThread(QThread):
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(str)
    # CTUIL CHANGE 14 (NEW): carries the message of a suspect-initial-conditions stop to the main thread.
    # A dialog must be created in the main (GUI) thread, never inside this worker thread, so the worker only
    # emits this signal and PSSEConfigPanel.on_ic_error (below) shows the dialog.
    ic_signal = pyqtSignal(str)

    def __init__(self, config_path):
        super().__init__()
        self.config_path = config_path

    def run(self):
        import sys

        class StreamRedirector:
            def __init__(self, emit_fn):
                self.emit = emit_fn
                self._buf = ""
            def write(self, text):
                self._buf += text
                while "\n" in self._buf:
                    line, self._buf = self._buf.split("\n", 1)
                    if line.strip():
                        self.emit(line)
            def flush(self):
                if self._buf.strip():
                    self.emit(self._buf.strip())
                self._buf = ""

        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = StreamRedirector(self.log_signal.emit)
        try:
            run_psse()   # this runs the actual PSSE simulation
            self.finished_signal.emit("PSSE executed successfully!")
        # CTUIL CHANGE 14 (NEW): a case stopped because of suspect initial conditions gets its own clear dialog
        # (before: the general handler below showed only "Error: ..." in an information box).
        # Remove this except block to go back to the old behaviour.
        except InitialConditionError as e:
            self.log_signal.emit(f"STOPPED - {e}")
            self.ic_signal.emit(str(e))
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self.log_signal.emit(f"Error:\n{tb}")
            self.finished_signal.emit(f"Error: {e}")
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr

class PlotterThread(QThread):
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(str)

    def __init__(self, config_path):
        super().__init__()
        self.config_path = config_path

    def run(self):
        import sys

        class StreamRedirector:
            def __init__(self, emit_fn):
                self.emit = emit_fn
                self._buf = ""
            def write(self, text):
                self._buf += text
                while "\n" in self._buf:
                    line, self._buf = self._buf.split("\n", 1)
                    if line.strip():
                        self.emit(line)
            def flush(self):
                if self._buf.strip():
                    self.emit(self._buf.strip())
                self._buf = ""

        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = StreamRedirector(self.log_signal.emit)
        try:
            plotter_main()   # this runs the actual plotter/main.py workflow
            self.finished_signal.emit("Plotter executed successfully!")
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self.log_signal.emit(f"Error:\n{tb}")
            self.finished_signal.emit(f"Error: {e}")
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr

# ---- PSSE Config Panel ----
class PSSEConfigPanel(QWidget):
    KEY_MAP = {
        'Casesheet path':         'Casesheet path',
        'PSSE Location':          'PSSE Location',
        'PSSE Project folder path':   'PSSE Project folder path',
        'File PSSE base sav path':'File PSSE base sav path',
        'File PSSE base dyr path':'File PSSE base dyr path'
    }
    # Optional fields
    OPTIONAL = ['PSSE Location']

    FILE_FIELDS = [
        'Casesheet path',
        'File PSSE base sav path',
        'File PSSE base dyr path',
    ]
    FOLDER_FIELDS = [
        'PSSE Location',
        'PSSE Project folder path'
    ]

    def __init__(self, main_window, config_path=PSSE_CONFIG_PATH, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.config_path = config_path
        self.fields = {}
        layout = QVBoxLayout()
        header = QHBoxLayout()
        title = QLabel("Configure & Execute PSSE")
        title.setFont(QFont("Arial", 15, QFont.Bold))
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        form = QFormLayout()
        add_line = self._add_line_factory(form)
        add_line('Casesheet path', is_file=True)
        add_line('PSSE Location', is_folder=True)
        add_line('PSSE Project folder path', is_folder=True)
        add_line('File PSSE base sav path', is_file=True)
        add_line('File PSSE base dyr path', is_file=True)
 
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.save_btn = QPushButton("Save Config")
        self.save_btn.clicked.connect(self.save)
        self.run_btn = QPushButton("Run execute_psse")
        self.run_btn.clicked.connect(self.run_sim)
        self.reload_btn = QPushButton("Reload Config")
        self.reload_btn.clicked.connect(self.load_config)
        btn_row.addWidget(self.save_btn)
        btn_row.addWidget(self.run_btn)
        btn_row.addWidget(self.reload_btn)
        layout.addLayout(btn_row)

        self.setLayout(layout)
        self.sim_thread = None
        self.load_config()

    def _add_line_factory(self, form):
        def add_line(key, is_file=False, is_folder=False):
            row = QHBoxLayout()
            le = QLineEdit()
            row.addWidget(le)
            if is_file:
                btn = QPushButton("Browse...")
                btn.clicked.connect(lambda _, l=le: self.browse_file(l))
                row.addWidget(btn)
            elif is_folder:
                btn = QPushButton("Browse...")
                btn.clicked.connect(lambda _, l=le: self.browse_folder(l))
                row.addWidget(btn)
            form.addRow(QLabel(key), row)
            self.fields[key] = le
        return add_line

    def browse_file(self, lineedit):
        fname, _ = QFileDialog.getOpenFileName(self, "Select file", lineedit.text())
        if fname:
            lineedit.setText(fname)
    def browse_folder(self, lineedit):
        folder = QFileDialog.getExistingDirectory(self, "Select folder", lineedit.text())
        if folder:
            lineedit.setText(folder)

    def load_config(self):
        if not os.path.exists(self.config_path):
            return
        # Robust field loading: preserve all original keys/case
        with open(self.config_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        current_section = None
        values = {}
        for line in lines:
            line_stripped = line.strip()
            if line_stripped.startswith("[") and line_stripped.endswith("]"):
                current_section = line_stripped.strip("[]")
            if current_section == "config" and '=' in line and not line.lstrip().startswith(";"):
                k, _, v = line.partition('=')
                values[k.strip()] = v.strip()
        for key in self.KEY_MAP:
            ini_key = self.KEY_MAP[key]
            self.fields[key].setText(values.get(ini_key, ""))

    def validate_inputs(self):
        errors = []
        for key, le in self.fields.items():
            val = le.text().strip()
            if key in self.OPTIONAL:
                continue
            if not val:
                errors.append(f"{key} cannot be empty.")
                continue
            if key in self.FILE_FIELDS and not os.path.isfile(val):
                errors.append(f"{key} must be a valid file path.")
            if key in self.FOLDER_FIELDS and not os.path.isdir(val):
                errors.append(f"{key} must be a valid folder path.")
        if errors:
            QMessageBox.warning(self, "Validation Error", "\n".join(errors))
            return False
        return True

    def save(self):
        if not self.validate_inputs():
            return
        updates = {self.KEY_MAP[k]: self.fields[k].text().strip() for k in self.KEY_MAP}
        update_ini_file_preserving_comments(self.config_path, updates, section="config")
        QMessageBox.information(self, "Saved", "PSSE configuration saved successfully!")
        self.load_config()

    def run_sim(self):
        if not self.validate_inputs():
            return
        self.save()
        self.main_window.log_box.clear()
        self.run_btn.setEnabled(False)
        self.sim_thread = RunThread(self.config_path)
        self.sim_thread.log_signal.connect(self.main_window.log_box.append)
        self.sim_thread.finished_signal.connect(self.on_sim_finished)
        self.sim_thread.ic_signal.connect(self.on_ic_error)      # CTUIL CHANGE 14 (NEW)
        self.sim_thread.start()

    def on_sim_finished(self, msg):
        self.main_window.show_execution_msg(msg)
        self.run_btn.setEnabled(True)

    # CTUIL CHANGE 14 (NEW): dialog for a run that stopped because PSS/E reported suspect initial conditions.
    # It runs in the main thread (connected to RunThread.ic_signal) and re-enables the Run button.
    def on_ic_error(self, msg):
        QMessageBox.critical(self, "Suspect initial conditions",
                             msg + "\n\nThe run was stopped. Open the IC_suspects_case_<rank>.txt file in the case folder, "
                                   "fix the model, or set 'IC suspect policy' in config.ini to skip_case or warn.")
        self.run_btn.setEnabled(True)

# ---- Plotter Config Panel ----
class PlotterThread(QThread):
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(str)

    def __init__(self, config_path):
        super().__init__()
        self.config_path = config_path

    def run(self):
        import sys

        class StreamRedirector:
            def __init__(self, emit_fn):
                self.emit = emit_fn
                self._buf = ""
            def write(self, text):
                self._buf += text
                while "\n" in self._buf:
                    line, self._buf = self._buf.split("\n", 1)
                    if line.strip():
                        self.emit(line)
            def flush(self):
                if self._buf.strip():
                    self.emit(self._buf.strip())
                self._buf = ""

        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = StreamRedirector(self.log_signal.emit)
        try:
            plotter_main()
            self.finished_signal.emit("Plotter executed successfully!")
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self.log_signal.emit(f"Error:\n{tb}")
            self.finished_signal.emit(f"Error: {e}")
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr

class PlotterConfigPanel(QWidget):
    # Map: Label -> INI key (per-section)
    KEYS_DATA_PATHS = {
        'PSSE Results': 'PSSEResults',
        'PSCAD Results': 'PSCADResults',
        'PF Results': 'PFResults'
    }
    KEYS_CONFIG = {
        'Casesheet path': 'optionalcasesheet'
    }

    def __init__(self, main_window, config_path=PLOTTER_CONFIG_PATH, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.config_path = config_path
        self.fields = {}
        layout = QVBoxLayout()
        header = QHBoxLayout()
        title = QLabel("Configure & Run Plotter")
        title.setFont(QFont("Arial", 15))
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        form = QFormLayout()

        # File field for [config]
        for key in self.KEYS_CONFIG:
            row = QHBoxLayout()
            le = QLineEdit()
            row.addWidget(le)
            btn = QPushButton("Browse...")
            btn.clicked.connect(lambda _, l=le: self.browse_file(l))
            row.addWidget(btn)
            form.addRow(QLabel(key), row)
            self.fields[key] = le
        # Folder fields for [Simulation data paths]
        for key in self.KEYS_DATA_PATHS:
            row = QHBoxLayout()
            le = QLineEdit()
            row.addWidget(le)
            btn = QPushButton("Browse...")
            btn.clicked.connect(lambda _, l=le: self.browse_folder(l))
            row.addWidget(btn)
            form.addRow(QLabel(key), row)
            self.fields[key] = le

        # Unit display dropdown — writes to ini immediately on change
        self.unit_combo = QComboBox()
        self.unit_combo.addItem("Per-unit (pu)", userData="pu")
        self.unit_combo.addItem("Actual units (kV / kA / MW / MVAr)", userData="actual")
        self.unit_combo.currentIndexChanged.connect(self._save_unit_display)
        form.addRow(QLabel("Axis units"), self.unit_combo)

        # Output format selector — HTML and PDF are mutually exclusive
        self.output_format_combo = QComboBox()
        self.output_format_combo.addItem("HTML report", userData="html")
        self.output_format_combo.addItem("PDF report", userData="pdf")
        self.output_format_combo.currentIndexChanged.connect(self._save_output_format)
        form.addRow(QLabel("Output format"), self.output_format_combo)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.save_btn = QPushButton("Save Config")
        self.save_btn.clicked.connect(self.save_plotter_config)
        self.run_btn = QPushButton("Run Plotter")
        self.run_btn.clicked.connect(self.run_plotter)
        self.reload_btn = QPushButton("Reload Config")
        self.reload_btn.clicked.connect(self.load_plotter_config)
        btn_row.addWidget(self.save_btn)
        btn_row.addWidget(self.run_btn)
        btn_row.addWidget(self.reload_btn)
        layout.addLayout(btn_row)

        self.results_link_label = QLabel()
        self.results_link_label.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.results_link_label.setOpenExternalLinks(True)
        layout.addWidget(self.results_link_label)

        self.setLayout(layout)
        self.plot_thread = None
        self.load_plotter_config()

    def browse_folder(self, lineedit):
        folder = QFileDialog.getExistingDirectory(self, "Select folder", lineedit.text())
        if folder:
            lineedit.setText(folder)

    def browse_file(self, lineedit):
        fname, _ = QFileDialog.getOpenFileName(self, "Select file", lineedit.text())
        if fname:
            lineedit.setText(fname)

    def _save_unit_display(self):
        if os.path.exists(self.config_path):
            update_ini_file_preserving_comments(
                self.config_path, {'unitdisplay': self.unit_combo.currentData()}, section="config")

    def _save_output_format(self):
        if os.path.exists(self.config_path):
            fmt = self.output_format_combo.currentData()
            update_ini_file_preserving_comments(
                self.config_path,
                {'genhtml': str(fmt == 'html'), 'genpdf': str(fmt == 'pdf')},
                section="config")

    def load_plotter_config(self):
        if not os.path.exists(self.config_path):
            return
        with open(self.config_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        # Load [Simulation data paths]
        section_data = "Simulation data paths"
        values_data = {}
        section_conf = "config"
        values_conf = {}
        current_section = None
        for line in lines:
            line_stripped = line.strip()
            if line_stripped.startswith("[") and line_stripped.endswith("]"):
                current_section = line_stripped.strip("[]")
            if '=' in line and not line.lstrip().startswith(";"):
                k, _, v = line.partition('=')
                if current_section == section_data:
                    values_data[k.strip()] = v.strip()
                elif current_section == section_conf:
                    values_conf[k.strip()] = v.strip()
        for key in self.KEYS_DATA_PATHS:
            self.fields[key].setText(values_data.get(self.KEYS_DATA_PATHS[key], ""))
        for key in self.KEYS_CONFIG:
            self.fields[key].setText(values_conf.get(self.KEYS_CONFIG[key], ""))
        unit_val = values_conf.get('unitdisplay', 'pu').strip().lower()
        self.unit_combo.setCurrentIndex(0 if unit_val != 'actual' else 1)
        gen_pdf_val = values_conf.get('genpdf', 'False').strip().lower() == 'true'
        self.output_format_combo.setCurrentIndex(1 if gen_pdf_val else 0)

    def validate_inputs(self):
        errors = []
        # At least one results folder (exclude the casesheet path field)
        if not any(le.text().strip() for name, le in self.fields.items() if name in self.KEYS_DATA_PATHS):
            errors.append("Please select at least one results folder (PSSE, PSCAD or PF).")
        # Casesheet: if not empty, must point to an existing file
        testfile_val = self.fields['Casesheet path'].text().strip()
        if testfile_val and not os.path.isfile(testfile_val):
            errors.append("Casesheet file must be a valid file.")
        if errors:
            QMessageBox.warning(self, "Validation Error", "\n".join(errors))
            return False
        return True

    def save_plotter_config(self):
        if not self.validate_inputs():
            return
        # Save results folders in [Simulation data paths]
        updates_data = {self.KEYS_DATA_PATHS[k]: self.fields[k].text().strip()
                        for k in self.KEYS_DATA_PATHS}
        update_ini_file_preserving_comments(self.config_path, updates_data, section="Simulation data paths")
        # Save testcases file, unit display, and output format in [config]
        updates_config = {self.KEYS_CONFIG[k]: self.fields[k].text().strip()
                          for k in self.KEYS_CONFIG}
        updates_config['unitdisplay'] = self.unit_combo.currentData()
        fmt = self.output_format_combo.currentData()
        updates_config['genhtml'] = str(fmt == 'html')
        updates_config['genpdf'] = str(fmt == 'pdf')
        update_ini_file_preserving_comments(self.config_path, updates_config, section="config")
        QMessageBox.information(self, "Saved", "Plotter configuration saved successfully!")
        self.load_plotter_config()

    def run_plotter(self):
        cfg_path = self.config_path
        if not os.path.exists(cfg_path):
            QMessageBox.warning(self, "Error", "Plotter config file does not exist. Save config first.")
            return
        self.main_window.log_box.clear()
        self.run_btn.setEnabled(False)
        self.plot_thread = PlotterThread(cfg_path)
        self.plot_thread.log_signal.connect(self.main_window.log_box.append)
        self.plot_thread.finished_signal.connect(self.on_plotter_finished)
        self.plot_thread.start()

    def on_plotter_finished(self, msg):
        self.main_window.show_execution_msg(msg)
        self.run_btn.setEnabled(True)
        # Add results folder link presentation
        results_dir = self.get_results_dir_from_config()
        if results_dir and os.path.isdir(results_dir):
            link = self.make_file_link(results_dir)
            self.results_link_label.setText(link)
        else:
            self.results_link_label.setText('')

    def get_results_dir_from_config(self):
        if not os.path.exists(self.config_path):
            return ""
        parser = ConfigParser()
        parser.read(self.config_path, encoding='utf-8')
        if parser.has_option('config', 'resultsdir'):
            return parser.get('config', 'resultsdir')
        return os.path.abspath('results')

    @staticmethod
    def make_file_link(path, label="Open results folder"):
        path = os.path.abspath(path)
        href = urllib.parse.urljoin("file:", urllib.parse.quote(path.replace("\\", "/")))
        return f'<a href="{href}" style="color: #0070a9;">{label}</a>'
    
# ---- Main Window ----
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MTB simulation tool for PSSE")
        main_layout = QVBoxLayout()
        # --- TOP BANNER ---
        banner_layout = QHBoxLayout()
        title_label = QLabel("MTB simulation tool for PSSE - User interface")
        title_label.setFont(QFont("Arial", 20, QFont.Bold))
        title_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        title_label.setStyleSheet("color: #000000;")
        banner_layout.addWidget(title_label, stretch=1)
        logo_label = QLabel()
        logo_file = os.path.join(os.path.dirname(__file__), "cowi_logo.svg")
        if os.path.exists(logo_file):
            logo_pixmap = QPixmap(logo_file)
            logo_label.setPixmap(logo_pixmap.scaled(120, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            logo_label.setText("[logo missing]")
        logo_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        banner_layout.addWidget(logo_label, stretch=0)
        main_layout.addLayout(banner_layout)
        # --- HORIZONTAL LINE ---
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFixedHeight(2)  
        line.setStyleSheet("color: #000000; background-color: #000000")
        main_layout.addWidget(line)
        
        # --- PANELS ---
        panel_layout = QHBoxLayout()

        self.psse_panel = PSSEConfigPanel(main_window=self)
        self.plotter_panel = PlotterConfigPanel(main_window=self)

        # Align layouts inside panels to top
        self.psse_panel.layout().setAlignment(Qt.AlignTop)
        self.plotter_panel.layout().setAlignment(Qt.AlignTop)

        # Add left panel
        panel_layout.addWidget(self.psse_panel)

        # Add thin vertical line
        vline = QFrame()
        vline.setFrameShape(QFrame.VLine)
        vline.setFixedWidth(2)
        vline.setStyleSheet("background-color: black;")
        panel_layout.addWidget(vline)

        # Add right panel
        panel_layout.addWidget(self.plotter_panel)

        main_layout.addLayout(panel_layout)

        # --- LOG BOX ---
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        main_layout.addWidget(self.log_box)

        self.setLayout(main_layout)

    def show_execution_msg(self, msg):
        QMessageBox.information(self, "Execution Finished", msg)

# ---- App Entry ----
def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.resize(1000, 500)
    win.show()
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()