
import sys
import time
import subprocess
import ctypes
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QSettings, QAbstractNativeEventFilter
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QTreeWidget, QTreeWidgetItem,
    QFrame, QSplitter, QProgressBar, QFileDialog, QDialog,
    QLineEdit, QCheckBox, QMessageBox, QFormLayout, QSpinBox,
    QTabWidget, QComboBox
)

from agent.gemini_client import (
    get_api_key, get_model, save_api_key, save_model,
    list_available_models, test_connection,
)
from agent.coding_engine import generate_changes
from agent.file_manager import validate_path, backup_file
from integrations.vscode_typing import VSCodeTyper

from integrations.spreadsheet_engine import (
    generate_workbook_actions,
    apply_workbook_actions,
    SpreadsheetTyper,
)


class GlobalF8Filter(QAbstractNativeEventFilter):
    """Receives the registered F8 hotkey even when another app is active."""

    HOTKEY_ID = 0x4849
    WM_HOTKEY = 0x0312

    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        try:
            address = int(message)
            if not address:
                return False, 0

            msg = ctypes.cast(
                address,
                ctypes.POINTER(wintypes.MSG),
            ).contents

            if (
                msg.message == self.WM_HOTKEY
                and int(msg.wParam) == self.HOTKEY_ID
            ):
                self.callback()
                return True, 0

        except Exception:
            # Ignore unrelated native messages; Qt must continue processing them.
            pass

        return False, 0
from app.version import APP_VERSION
from app.updater import UpdateChecker



class CodingWorker(QThread):
    log = Signal(str)
    status = Signal(str)
    progress = Signal(int)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        project_path,
        instruction,
        speed,
        duration_hours,
        break_interval_min=25,
        break_interval_max=40,
        break_duration_min=3,
        break_duration_max=7
    ):
        super().__init__()

        self.project_path = Path(project_path).resolve()
        self.instruction = instruction
        self.speed = speed
        self.duration_hours = duration_hours

        self.typer = VSCodeTyper(
            characters_per_second=speed,
            break_interval_min=break_interval_min,
            break_interval_max=break_interval_max,
            break_duration_min=break_duration_min,
            break_duration_max=break_duration_max
        )

        self.typer.set_status_callback(self.status.emit)

    def pause(self):
        self.typer.pause()

    def resume(self):
        self.typer.resume()

    def stop(self):
        self.typer.stop()

    def wait_if_paused(self, deadline):
        """Block the worker while paused without freezing the GUI thread."""
        if self.typer.stopped:
            return False
        if self.typer.paused:
            self.status.emit("Paused — waiting for RESUME")
            return self.typer.wait_for_resume(deadline)
        return not self.typer.stopped and time.monotonic() < deadline

    def run(self):
        started = time.monotonic()
        deadline = started + self.duration_hours * 3600

        previous_summary = ""
        iteration = 0
        changed_files = 0

        try:
            self.status.emit("Opening VS Code...")

            self.typer.open_project(self.project_path)

            self.log.emit(
                f"Opened project in VS Code: {self.project_path}"
            )

            self.status.emit("Gemini is planning the first coding task")

            while not self.typer.stopped and time.monotonic() < deadline:

                if not self.wait_if_paused(deadline):
                    break

                iteration += 1

                if iteration > 60:
                    self.log.emit(
                        "Safety limit of 60 AI iterations reached."
                    )
                    break

                self.status.emit(
                    f"Gemini planning — iteration {iteration}"
                )

                self.log.emit(
                    f"Iteration {iteration}: reading the latest saved project files."
                )

                result = generate_changes(
                    self.project_path,
                    self.instruction,
                    iteration,
                    previous_summary
                )

                # A pause pressed during Gemini planning takes effect here,
                # as soon as the current network request has returned.
                if not self.wait_if_paused(deadline):
                    break

                summary = result.get(
                    "summary",
                    "Coding update received."
                )

                previous_summary = summary

                self.log.emit("Gemini: " + summary)

                proposals = result.get("changes", [])

                if not proposals:
                    self.completed.emit(
                        f"Finished: Gemini reported no further changes "
                        f"after {iteration} iteration(s). "
                        f"{changed_files} file update(s) were typed."
                    )
                    return

                for proposal in proposals:

                    if not self.wait_if_paused(deadline):
                        break

                    target = validate_path(
                        self.project_path,
                        proposal["path"]
                    )

                    target.parent.mkdir(
                        parents=True,
                        exist_ok=True
                    )

                    if target.exists() and not target.is_file():
                        raise RuntimeError(
                            f"{proposal['path']} is not a regular file."
                        )

                    backup = backup_file(
                        self.project_path,
                        target
                    )

                    if backup:
                        self.log.emit(
                            f"Backup created: "
                            f"{backup.relative_to(self.project_path)}"
                        )
                    else:
                        target.touch()

                    self.status.emit(
                        f"Typing {proposal['path']} in VS Code"
                    )

                    self.log.emit(
                        f"Typing {proposal['path']} at "
                        f"{self.speed} characters per second."
                    )

                    def char_progress(
                        done,
                        total,
                        name=proposal["path"]
                    ):
                        self.progress.emit(
                            int(done * 100 / max(total, 1))
                        )

                    ok = self.typer.type_file(
                        target,
                        proposal["content"],
                        deadline,
                        char_progress
                    )

                    if not ok:

                        if self.typer.stopped:
                            break

                        if time.monotonic() >= deadline:
                            break

                        raise RuntimeError(
                            f"Typing of {proposal['path']} did not complete. "
                            "Check that the correct VS Code editor is active."
                        )

                    changed_files += 1

                    self.progress.emit(100)

                    self.log.emit(
                        f"Saved {proposal['path']} in VS Code."
                    )

                    time.sleep(0.4)

                if self.typer.stopped:
                    break

                if time.monotonic() >= deadline:
                    break

            elapsed = int(
                (time.monotonic() - started) / 60
            )

            reason = (
                "Stopped by user"
                if self.typer.stopped
                else "Session time limit reached"
            )

            self.completed.emit(
                f"{reason}. Runtime: {elapsed} minute(s). "
                f"Completed file updates: {changed_files}."
            )

        except Exception as error:
            try:
                import pyautogui
                if isinstance(error, pyautogui.FailSafeException):
                    self.typer.stop()
                    self.failed.emit(
                        "PyAutoGUI safety stop was triggered. "
                        "The coding session has stopped safely. "
                        "Move the pointer away from the screen corner before starting again."
                    )
                    return
            except Exception:
                pass
            self.failed.emit(str(error))



class SpreadsheetWorker(QThread):
    log = Signal(str)
    status = Signal(str)
    progress = Signal(int)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        workbook_path,
        instruction,
        speed=6,
        duration_hours=1,
        break_interval_min=25,
        break_interval_max=40,
        break_duration_min=3,
        break_duration_max=7,
    ):
        super().__init__()
        self.workbook_path = str(workbook_path)
        self.instruction = instruction
        self.duration_hours = max(1, int(duration_hours))
        self.typer = SpreadsheetTyper(
            app="Excel",
            characters_per_second=speed,
            break_interval_min=break_interval_min,
            break_interval_max=break_interval_max,
            break_duration_min=break_duration_min,
            break_duration_max=break_duration_max,
        )
        self.typer.set_status_callback(self.status.emit)

    def pause(self):
        self.typer.pause()

    def resume(self):
        self.typer.resume()

    def stop(self):
        self.typer.stop()

    def wait_if_paused(self, deadline):
        while self.typer.paused and not self.typer.stopped and time.monotonic() < deadline:
            self.status.emit("Spreadsheet paused — waiting for RESUME")
            self.typer._pause_event.wait(0.5)
        return not self.typer.stopped and time.monotonic() < deadline

    def run(self):
        started = time.monotonic()
        deadline = started + self.duration_hours * 3600
        try:
            from openpyxl import Workbook
            workbook_file = Path(self.workbook_path).expanduser().resolve()
            workbook_file.parent.mkdir(parents=True, exist_ok=True)
            if not workbook_file.exists():
                Workbook().save(workbook_file)
                self.log.emit(f"Created blank workbook: {workbook_file}")

            if workbook_file.is_dir() or workbook_file.suffix.lower() != ".xlsx":
                raise ValueError("Select a valid .xlsx workbook file.")

            self.status.emit("Gemini is analysing the workbook...")
            self.log.emit(f"Runtime limit: {self.duration_hours} hour(s).")
            self.log.emit(f"Visible cell-entry speed: {self.typer.speed} characters per second.")
            self.log.emit("Reading workbook structure and sample data.")

            plan = generate_workbook_actions(self.workbook_path, self.instruction)
            if not self.wait_if_paused(deadline):
                self.completed.emit("Spreadsheet task stopped or runtime limit reached after Gemini planning.")
                return
            if time.monotonic() >= deadline:
                self.completed.emit("Spreadsheet runtime limit reached before workbook changes began.")
                return

            actions = plan.get("actions", [])
            self.log.emit("Gemini plan: " + plan.get("summary", "Spreadsheet plan prepared."))
            if not actions:
                self.completed.emit("No workbook changes were requested by the generated plan.")
                return

            setup_actions = [a for a in actions if a.get("type") in ("add_sheet", "format_range")]
            cell_actions = []
            for action in actions:
                kind = action.get("type")
                if kind == "set_cell":
                    cell_actions.append(action)
                elif kind == "set_formula":
                    cell_actions.append({
                        "type": "formula", "sheet": action.get("sheet"),
                        "cell": action.get("cell"), "formula": action.get("formula")
                    })
                elif kind == "write_table":
                    cell_actions.append({
                        "type": "write_range", "sheet": action.get("sheet"),
                        "range": action.get("start_cell", "A1"),
                        "values": action.get("values", [])
                    })
                elif kind not in ("add_sheet", "format_range"):
                    raise ValueError(f"Unsupported spreadsheet action: {kind}")

            if not self.wait_if_paused(deadline):
                self.completed.emit("Spreadsheet task stopped or runtime limit reached before workbook setup.")
                return

            setup_result = apply_workbook_actions(self.workbook_path, setup_actions)
            for message in setup_result.get("messages", []):
                self.log.emit(message)
            if setup_result.get("backup"):
                self.log.emit("Backup created: " + setup_result["backup"])

            if self.typer.stopped:
                self.completed.emit("Spreadsheet task stopped after workbook setup.")
                return
            if time.monotonic() >= deadline:
                self.completed.emit("Spreadsheet runtime limit reached after workbook setup.")
                return

            # Launch a visible spreadsheet program even if the plan only changes formatting.
            try:
                self.typer.find_executable("Excel")
                self.typer.app = "Excel"
            except FileNotFoundError:
                try:
                    self.typer.find_executable("WPS")
                    self.typer.app = "WPS"
                except FileNotFoundError:
                    self.typer.app = "DEFAULT"

            self.log.emit(f"Opening workbook visibly using {self.typer.app}...")
            self.typer.open_workbook(self.workbook_path)

            if not cell_actions:
                self.completed.emit(
                    f"Workbook structure and formatting updated and opened. Workbook: {self.workbook_path}"
                )
                return

            if not self.typer.wait_until_ready(self.workbook_path, deadline):
                if self.typer.stopped:
                    self.completed.emit("Spreadsheet task stopped before visible entry.")
                elif time.monotonic() >= deadline:
                    self.completed.emit("Spreadsheet runtime limit reached while waiting for the workbook.")
                else:
                    raise RuntimeError(
                        "Highlander opened the workbook but could not confirm its window is active. "
                        "Bring the selected workbook to the foreground and try again."
                    )
                return

            self.log.emit(
                f"Visible cell entry started at {self.typer.speed} characters/second. "
                "Keep the workbook in the foreground. F8 pauses/resumes."
            )
            success = self.typer.type_actions(
                cell_actions,
                self.workbook_path,
                deadline,
                progress=self.progress.emit,
            )
            if not success:
                self.typer.save_if_active(self.workbook_path)
                if self.typer.stopped:
                    reason = "Stopped by user"
                else:
                    reason = "Runtime limit reached"
                self.completed.emit(
                    f"{reason}. Any entered data was saved when the workbook remained active. "
                    f"Workbook: {self.workbook_path}"
                )
                return

            self.progress.emit(100)
            elapsed = int((time.monotonic() - started) / 60)
            self.completed.emit(
                f"Spreadsheet updated and saved. {len(actions)} planned operation(s) processed. "
                f"Runtime: {elapsed} minute(s). Workbook: {self.workbook_path}"
            )
        except Exception as error:
            self.failed.emit(str(error))


class GeminiSettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Highlander | Gemini Setup")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        heading = QLabel("GEMINI CONFIGURATION")
        heading.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(heading)

        form = QFormLayout()
        self.key = QLineEdit(get_api_key() or "")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste your Gemini API key")
        self.show_key = QCheckBox("Show API key")
        self.show_key.toggled.connect(
            lambda visible: self.key.setEchoMode(
                QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
            )
        )
        key_box = QVBoxLayout()
        key_box.addWidget(self.key)
        key_box.addWidget(self.show_key)
        form.addRow("API key:", key_box)

        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.addItem(get_model())
        self.model.setCurrentText(get_model())
        self.model.setToolTip("Choose a model returned by your API key, or enter a model ID manually.")
        form.addRow("Gemini model:", self.model)
        layout.addLayout(form)

        model_row = QHBoxLayout()
        self.refresh_button = QPushButton("Refresh Available Models")
        self.refresh_button.clicked.connect(self.refresh_models)
        model_row.addWidget(self.refresh_button)
        self.test_button = QPushButton("Test Selected Model")
        self.test_button.clicked.connect(self.test_connection)
        model_row.addWidget(self.test_button)
        layout.addLayout(model_row)

        self.status = QLabel(
            "Models are loaded from Google's API using your key. Test the selected model before saving."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        save = QPushButton("Save")
        cancel = QPushButton("Cancel")
        save.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def refresh_models(self):
        key = self.key.text().strip()
        if not key:
            self.status.setText("Enter your Gemini API key first.")
            return
        self.refresh_button.setEnabled(False)
        self.status.setText("Checking models available to this API key...")
        QApplication.processEvents()
        try:
            current = self.model.currentText().strip()
            models = list_available_models(key)
            self.model.clear()
            if current and current not in models:
                self.model.addItem(current)
            self.model.addItems(models)
            if current:
                self.model.setCurrentText(current)
            elif models:
                self.model.setCurrentIndex(0)
            self.status.setText(
                f"Found {len(models)} model(s) available for generateContent with this key. "
                "Select one and test it. Availability does not guarantee freedom from temporary overload."
            )
        except Exception as exc:
            self.status.setText("Could not refresh models: " + str(exc))
        finally:
            self.refresh_button.setEnabled(True)

    def test_connection(self):
        key = self.key.text().strip()
        model = self.model.currentText().strip()
        if not key or not model:
            self.status.setText("Enter an API key and select a model.")
            return
        self.test_button.setEnabled(False)
        self.status.setText(f"Testing {model}...")
        QApplication.processEvents()
        try:
            response = test_connection(key, model)
            self.status.setText(f"Connected successfully with {model}: {response}")
        except Exception as exc:
            self.status.setText("Connection failed: " + str(exc))
        finally:
            self.test_button.setEnabled(True)

    def save(self):
        key = self.key.text().strip()
        model = self.model.currentText().strip()
        if not key or not model:
            self.status.setText("API key and model are required.")
            return
        try:
            save_api_key(key)
            save_model(model)
            self.accept()
        except Exception as exc:
            self.status.setText("Could not save settings: " + str(exc))


class HighlanderWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.project_path = None
        self.worker = None

        self.spreadsheet_worker = None

        self.update_checker = None
        self.latest_release_url = None


        self.setWindowTitle(
            "Highlander | AI Workspace"
        )

        self.resize(1450, 900)
        self.setMinimumSize(1100, 700)

        self.setStyleSheet("""
            QMainWindow, QWidget {
                background:#111318;
                color:#E5E7EB;
                font-family:Segoe UI;
                font-size:13px;
            }

            QFrame#panel {
                background:#191D25;
                border:1px solid #292F3A;
                border-radius:9px;
            }

            QLabel#heading {
                font-size:17px;
                font-weight:bold;
                color:white;
            }

            QPushButton {
                background:#272E3A;
                border:1px solid #384252;
                border-radius:6px;
                padding:9px 14px;
            }

            QPushButton:hover {
                background:#354256;
            }

            QPushButton#start {
                background:#16834A;
                border:none;
                font-weight:bold;
            }

            QPushButton#stop {
                background:#A83232;
                border:none;
                font-weight:bold;
            }

            QLineEdit, QTextEdit, QTreeWidget,
            QSpinBox {
                background:#10141B;
                border:1px solid #303846;
                border-radius:6px;
                padding:8px;
            }

            QProgressBar {
                background:#252B35;
                border:none;
                border-radius:4px;
                height:9px;
            }

            QProgressBar::chunk {
                background:#20A56A;
                border-radius:4px;
            }
        """)

        self.build_interface()

        # In-app shortcuts remain available if Windows cannot register F8 globally.
        self.pause_shortcut = QShortcut(
            QKeySequence("Ctrl+Shift+P"),
            self,
        )
        self.pause_shortcut.setContext(Qt.ApplicationShortcut)
        self.pause_shortcut.activated.connect(self.toggle_pause_session)

        self.f8_fallback_shortcut = QShortcut(
            QKeySequence("F8"),
            self,
        )
        self.f8_fallback_shortcut.setContext(Qt.ApplicationShortcut)
        self.f8_fallback_shortcut.activated.connect(self.toggle_pause_session)
        self.f8_fallback_shortcut.setEnabled(sys.platform != "win32")

        # Register F8 globally so it also works while VS Code is in front.
        self.global_f8_filter = GlobalF8Filter(self.toggle_pause_session)
        self.global_f8_registered = False

        if sys.platform == "win32":
            app = QApplication.instance()
            app.installNativeEventFilter(self.global_f8_filter)

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.RegisterHotKey.restype = wintypes.BOOL
            user32.RegisterHotKey.argtypes = [
                wintypes.HWND,
                ctypes.c_int,
                wintypes.UINT,
                wintypes.UINT,
            ]

            MOD_NOREPEAT = 0x4000
            VK_F8 = 0x77

            self.global_f8_registered = bool(
                user32.RegisterHotKey(
                    None,
                    GlobalF8Filter.HOTKEY_ID,
                    MOD_NOREPEAT,
                    VK_F8,
                )
            )
            self.f8_fallback_shortcut.setEnabled(
                not self.global_f8_registered
            )

            if not self.global_f8_registered:
                error_code = ctypes.get_last_error()
                self.f8_fallback_shortcut.setEnabled(True)
                QMessageBox.warning(
                    self,
                    "Global F8 unavailable",
                    "Windows could not reserve F8 globally. "
                    f"Windows error code: {error_code}. "
                    "F8 will work only while Highlander is active. "
                    "Use Ctrl+Shift+P or the PAUSE/RESUME buttons otherwise.",
                )

        self.update_connection_status()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1800, self.check_for_updates)

    def panel(self):

        frame = QFrame()
        frame.setObjectName("panel")

        return frame

    def build_interface(self):

        root = QWidget()
        main = QVBoxLayout(root)

        main.setContentsMargins(14, 14, 14, 14)
        main.setSpacing(12)

        top = QHBoxLayout()

        brand = QLabel("HIGHLANDER")
        brand.setObjectName("heading")

        subtitle = QLabel(
            "AI DEVELOPMENT WORKSPACE"
        )
        subtitle.setStyleSheet("color:#8D9AAA;")

        top.addWidget(brand)
        top.addSpacing(12)
        top.addWidget(subtitle)
        top.addStretch()

        self.connection = QLabel()
        top.addWidget(self.connection)

        settings = QPushButton("Gemini API Setup")
        settings.clicked.connect(self.open_settings)

        top.addWidget(settings)

        self.version_label = QLabel(f"Version {APP_VERSION}")
        self.version_label.setStyleSheet("color:#8D9AAA; padding-left:8px;")
        top.addWidget(self.version_label)

        self.update_button = QPushButton("Check for Updates")
        self.update_button.clicked.connect(self.check_for_updates)
        top.addWidget(self.update_button)

        main.addLayout(top)

        splitter = QSplitter(
            Qt.Orientation.Horizontal
        )

        explorer = self.panel()
        ex_layout = QVBoxLayout(explorer)

        label = QLabel("PROJECT EXPLORER")
        label.setObjectName("heading")

        ex_layout.addWidget(label)

        self.project_tree = QTreeWidget()
        self.project_tree.setHeaderHidden(True)

        self.project_tree.itemDoubleClicked.connect(
            self.open_selected_file
        )

        ex_layout.addWidget(self.project_tree, 1)

        open_button = QPushButton("Open Project")
        open_button.clicked.connect(self.select_project)

        ex_layout.addWidget(open_button)

        splitter.addWidget(explorer)

        agent = self.panel()
        ag_layout = QVBoxLayout(agent)

        label = QLabel("HIGHLANDER AGENT")
        label.setObjectName("heading")

        ag_layout.addWidget(label)

        self.agent_status = QLabel(
            "Ready for instructions"
        )
        self.agent_status.setStyleSheet(
            "color:#20C985;"
        )

        self.agent_status.setWordWrap(True)

        ag_layout.addWidget(self.agent_status)

        self.chat = QTextEdit()
        self.chat.setReadOnly(True)

        self.chat.setPlaceholderText(
            "Agent planning, coding activity and progress "
            "will appear here."
        )

        ag_layout.addWidget(self.chat, 1)

        self.prompt = QTextEdit()
        self.prompt.setMaximumHeight(115)

        self.prompt.setPlaceholderText(
            "Choose a project, describe what to build, "
            "then press START..."
        )

        ag_layout.addWidget(self.prompt)

        self.start_button = QPushButton("START")
        self.start_button.setObjectName("start")

        self.start_button.clicked.connect(
            self.start_session
        )

        ag_layout.addWidget(self.start_button)

        splitter.addWidget(agent)

        workspace = self.panel()
        ws_layout = QVBoxLayout(workspace)

        label = QLabel("CODING WORKSPACE")
        label.setObjectName("heading")

        ws_layout.addWidget(label)

        self.workspace_info = QLabel(
            "No project selected"
        )
        self.workspace_info.setWordWrap(True)

        ws_layout.addWidget(self.workspace_info)

        self.editor_info = QTextEdit()
        self.editor_info.setReadOnly(True)

        self.editor_info.setPlaceholderText(
            "Files changed, backups and VS Code activity "
            "will appear here."
        )

        ws_layout.addWidget(self.editor_info, 1)

        form = QFormLayout()

        self.duration = QSpinBox()
        self.duration.setRange(1, 24)
        self.duration.setValue(1)
        self.duration.setSuffix(" hour(s)")

        form.addRow(
            "Session limit:",
            self.duration
        )

        self.speed = QSpinBox()
        self.speed.setRange(1, 100)
        self.speed.setValue(6)
        self.speed.setSuffix(" characters/sec")

        form.addRow(
            "Typing pace:",
            self.speed
        )

        self.break_interval_min = QSpinBox()
        self.break_interval_min.setRange(1, 240)
        self.break_interval_min.setValue(25)
        self.break_interval_min.setSuffix(" minutes")

        self.break_interval_max = QSpinBox()
        self.break_interval_max.setRange(1, 240)
        self.break_interval_max.setValue(40)
        self.break_interval_max.setSuffix(" minutes")

        form.addRow(
            "Break interval (min):",
            self.break_interval_min
        )

        form.addRow(
            "Break interval (max):",
            self.break_interval_max
        )

        self.break_duration_min = QSpinBox()
        self.break_duration_min.setRange(1, 60)
        self.break_duration_min.setValue(3)
        self.break_duration_min.setSuffix(" minutes")

        self.break_duration_max = QSpinBox()
        self.break_duration_max.setRange(1, 60)
        self.break_duration_max.setValue(7)
        self.break_duration_max.setSuffix(" minutes")

        form.addRow(
            "Break duration (min):",
            self.break_duration_min
        )

        form.addRow(
            "Break duration (max):",
            self.break_duration_max
        )

        ws_layout.addLayout(form)

        controls = QHBoxLayout()

        self.pause_button = QPushButton("PAUSE")
        self.pause_button.setEnabled(False)
        self.pause_button.clicked.connect(
            self.pause_session
        )

        self.resume_button = QPushButton("RESUME")
        self.resume_button.setEnabled(False)
        self.resume_button.clicked.connect(
            self.resume_session
        )

        self.stop_button = QPushButton("STOP")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(
            self.stop_session
        )

        controls.addWidget(self.pause_button)
        controls.addWidget(self.resume_button)
        controls.addWidget(self.stop_button)

        ws_layout.addLayout(controls)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

        ws_layout.addWidget(self.progress)

        splitter.addWidget(workspace)

        splitter.setSizes([270, 510, 470])

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)

        coding_page = QWidget()
        coding_layout = QVBoxLayout(coding_page)
        coding_layout.setContentsMargins(0, 0, 0, 0)
        coding_layout.addWidget(splitter)

        self.tabs.addTab(coding_page, "VS Code Coding")

        spreadsheet_page = self.build_spreadsheet_page()
        self.tabs.addTab(spreadsheet_page, "Spreadsheet Mode")

        main.addWidget(self.tabs, 1)

        footer = QLabel(
            "Highlander | Gemini-powered coding and spreadsheet workspace | "
            "F8: Global pause/resume"
        )
        footer.setStyleSheet("color:#718096;")

        main.addWidget(footer)

        self.setCentralWidget(root)


    def build_spreadsheet_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        heading = QLabel("SPREADSHEET MODE")
        heading.setObjectName("heading")
        layout.addWidget(heading)

        description = QLabel(
            "Create and update .xlsx workbooks with Gemini. Highlander opens "
            "Excel or WPS and visibly enters cell contents at your selected "
            "typing speed. Formatting and workbook setup are applied safely "
            "before visible entry. F8 pauses or resumes the task."
        )
        description.setWordWrap(True)
        description.setStyleSheet("color:#9AA7B7;")
        layout.addWidget(description)

        file_row = QHBoxLayout()
        self.workbook_path_input = QLineEdit()
        self.workbook_path_input.setReadOnly(True)
        self.workbook_path_input.setPlaceholderText(
            "Choose an existing .xlsx workbook or create a new one..."
        )
        file_row.addWidget(self.workbook_path_input, 1)

        open_workbook_button = QPushButton("Open Workbook")
        open_workbook_button.clicked.connect(self.select_workbook)
        file_row.addWidget(open_workbook_button)

        new_workbook_button = QPushButton("New Workbook")
        new_workbook_button.clicked.connect(self.create_workbook_path)
        file_row.addWidget(new_workbook_button)

        layout.addLayout(file_row)

        prompt_label = QLabel("WHAT SHOULD HIGHLANDER DO?")
        prompt_label.setStyleSheet("font-weight:bold;color:#DCE4EF;")
        layout.addWidget(prompt_label)

        self.spreadsheet_prompt = QTextEdit()
        self.spreadsheet_prompt.setMinimumHeight(105)
        self.spreadsheet_prompt.setPlaceholderText(
            "Example: Create a monthly sales tracker with columns for date, "
            "product, quantity, unit price and total. Add formulas, format "
            "the heading row and create a sales chart."
        )
        layout.addWidget(self.spreadsheet_prompt)

        settings_form = QFormLayout()
        self.spreadsheet_speed = QSpinBox()
        self.spreadsheet_speed.setRange(1, 100)
        self.spreadsheet_speed.setValue(6)
        self.spreadsheet_speed.setSuffix(" characters/sec")
        settings_form.addRow("Visible typing speed:", self.spreadsheet_speed)

        self.spreadsheet_duration = QSpinBox()
        self.spreadsheet_duration.setRange(1, 24)
        self.spreadsheet_duration.setValue(1)
        self.spreadsheet_duration.setSuffix(" hour(s)")
        settings_form.addRow("Maximum running time:", self.spreadsheet_duration)
        layout.addLayout(settings_form)

        action_row = QHBoxLayout()

        self.spreadsheet_run_button = QPushButton("RUN SPREADSHEET TASK")
        self.spreadsheet_run_button.setObjectName("start")
        self.spreadsheet_run_button.clicked.connect(
            self.start_spreadsheet_task
        )
        action_row.addWidget(self.spreadsheet_run_button)

        self.spreadsheet_status = QLabel("Ready for spreadsheet instructions")
        self.spreadsheet_status.setStyleSheet("color:#20C985;")
        action_row.addWidget(self.spreadsheet_status, 1)

        layout.addLayout(action_row)

        spreadsheet_controls = QHBoxLayout()
        self.spreadsheet_pause_button = QPushButton("PAUSE")
        self.spreadsheet_pause_button.setEnabled(False)
        self.spreadsheet_pause_button.clicked.connect(self.pause_session)
        self.spreadsheet_resume_button = QPushButton("RESUME")
        self.spreadsheet_resume_button.setEnabled(False)
        self.spreadsheet_resume_button.clicked.connect(self.resume_session)
        self.spreadsheet_stop_button = QPushButton("STOP")
        self.spreadsheet_stop_button.setObjectName("stop")
        self.spreadsheet_stop_button.setEnabled(False)
        self.spreadsheet_stop_button.clicked.connect(self.stop_session)
        spreadsheet_controls.addWidget(self.spreadsheet_pause_button)
        spreadsheet_controls.addWidget(self.spreadsheet_resume_button)
        spreadsheet_controls.addWidget(self.spreadsheet_stop_button)
        layout.addLayout(spreadsheet_controls)

        self.spreadsheet_progress = QProgressBar()
        self.spreadsheet_progress.setRange(0, 100)
        self.spreadsheet_progress.setValue(0)
        layout.addWidget(self.spreadsheet_progress)

        output_label = QLabel("ACTIVITY AND RESULTS")
        output_label.setStyleSheet("font-weight:bold;color:#DCE4EF;")
        layout.addWidget(output_label)

        self.spreadsheet_output = QTextEdit()
        self.spreadsheet_output.setReadOnly(True)
        self.spreadsheet_output.setPlaceholderText(
            "Workbook analysis, operations, backup location and results "
            "will appear here."
        )
        layout.addWidget(self.spreadsheet_output, 1)

        note = QLabel(
            "Supported format: .xlsx. Formulas are written into the workbook; "
            "Excel or another compatible spreadsheet app calculates them "
            "when the file is opened."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#718096;")
        layout.addWidget(note)

        return page

    def select_workbook(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Excel Workbook",
            str(Path.home()),
            "Excel Workbook (*.xlsx)",
        )
        if path:
            self.workbook_path_input.setText(path)
            self.spreadsheet_output.append(
                "Selected workbook: " + path
            )

    def create_workbook_path(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Create Excel Workbook",
            str(Path.home() / "Documents" / "Highlander-Workbook.xlsx"),
            "Excel Workbook (*.xlsx)",
        )
        if path:
            if not path.lower().endswith(".xlsx"):
                path += ".xlsx"
            self.workbook_path_input.setText(path)
            self.spreadsheet_output.append(
                "New workbook will be created at: " + path
            )

    def start_spreadsheet_task(self):
        if self.spreadsheet_worker and self.spreadsheet_worker.isRunning():
            QMessageBox.information(
                self,
                "Spreadsheet task active",
                "A spreadsheet task is already running.",
            )
            return

        if self.worker and self.worker.isRunning():
            QMessageBox.information(
                self,
                "Coding session active",
                "Wait for the VS Code coding session to finish first.",
            )
            return

        workbook_path = self.workbook_path_input.text().strip()
        instruction = self.spreadsheet_prompt.toPlainText().strip()

        if not workbook_path:
            QMessageBox.warning(
                self,
                "Workbook required",
                "Choose an existing workbook or create a new workbook first.",
            )
            return

        if not workbook_path.lower().endswith(".xlsx"):
            QMessageBox.warning(
                self,
                "Unsupported workbook",
                "Spreadsheet Mode currently supports .xlsx files only.",
            )
            return

        if not instruction:
            QMessageBox.warning(
                self,
                "Instruction required",
                "Describe the spreadsheet task first.",
            )
            return

        if not get_api_key():
            QMessageBox.warning(
                self,
                "Gemini setup required",
                "Configure your Gemini API key first.",
            )
            return

        self.spreadsheet_run_button.setEnabled(False)
        self.spreadsheet_speed.setEnabled(False)
        self.spreadsheet_duration.setEnabled(False)
        self.set_session_controls_enabled(False)
        self.spreadsheet_pause_button.setEnabled(True)
        self.spreadsheet_resume_button.setEnabled(False)
        self.spreadsheet_stop_button.setEnabled(True)
        self.spreadsheet_progress.setValue(0)
        self.spreadsheet_status.setText("Starting spreadsheet task...")
        self.spreadsheet_output.append(
            "\\nYOU: " + instruction
        )
        self.spreadsheet_output.append(
            "HIGHLANDER: Preparing spreadsheet operations..."
        )
        self.spreadsheet_output.append(
            f"Settings: {self.spreadsheet_speed.value()} characters/sec; "
            f"maximum runtime {self.spreadsheet_duration.value()} hour(s)."
        )

        self.spreadsheet_worker = SpreadsheetWorker(
            workbook_path,
            instruction,
            self.spreadsheet_speed.value(),
            self.spreadsheet_duration.value(),
            self.break_interval_min.value(),
            self.break_interval_max.value(),
            self.break_duration_min.value(),
            self.break_duration_max.value(),
        )
        self.spreadsheet_worker.log.connect(
            self.spreadsheet_output.append
        )
        self.spreadsheet_worker.status.connect(
            self.spreadsheet_status.setText
        )
        self.spreadsheet_worker.progress.connect(
            self.spreadsheet_progress.setValue
        )
        self.spreadsheet_worker.completed.connect(
            self.spreadsheet_task_completed
        )
        self.spreadsheet_worker.failed.connect(
            self.spreadsheet_task_failed
        )
        self.spreadsheet_worker.finished.connect(
            self.spreadsheet_worker_finished
        )
        self.spreadsheet_worker.start()

    def spreadsheet_task_completed(self, message):
        self.spreadsheet_status.setText("Spreadsheet task completed")
        self.spreadsheet_output.append("HIGHLANDER: " + message)
        QMessageBox.information(
            self,
            "Spreadsheet task completed",
            message,
        )

    def spreadsheet_task_failed(self, message):
        self.spreadsheet_status.setText("Spreadsheet task failed")
        self.spreadsheet_output.append("ERROR: " + message)
        QMessageBox.warning(
            self,
            "Spreadsheet task failed",
            message,
        )

    def spreadsheet_worker_finished(self):
        self.spreadsheet_run_button.setEnabled(True)
        self.spreadsheet_speed.setEnabled(True)
        self.spreadsheet_duration.setEnabled(True)
        self.set_session_controls_enabled(True)
        self.spreadsheet_pause_button.setEnabled(False)
        self.spreadsheet_resume_button.setEnabled(False)
        self.spreadsheet_stop_button.setEnabled(False)
        self.spreadsheet_worker = None


    def check_for_updates(self):
        if self.update_checker and self.update_checker.isRunning():
            return

        self.update_button.setEnabled(False)
        self.update_button.setText("Checking...")
        self.update_checker = UpdateChecker()
        self.update_checker.update_available.connect(self.on_update_available)
        self.update_checker.up_to_date.connect(self.on_up_to_date)
        self.update_checker.check_failed.connect(self.on_update_check_failed)
        self.update_checker.finished.connect(self.update_check_finished)
        self.update_checker.start()

    def on_update_available(self, version, release_url):
        self.latest_release_url = release_url
        self.version_label.setText(f"Update available: {version}")
        self.version_label.setStyleSheet("color:#20C985; font-weight:bold;")
        answer = QMessageBox.question(
            self,
            "Highlander update available",
            f"Highlander {version} is available. You are using {APP_VERSION}.\n\nOpen the official release page to download and install the update?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )
        if answer == QMessageBox.StandardButton.Yes:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(release_url))

    def on_up_to_date(self, version):
        self.version_label.setText(f"Up to date · {APP_VERSION}")
        self.version_label.setStyleSheet("color:#20C985;")

    def on_update_check_failed(self, message):
        self.version_label.setText(f"Version {APP_VERSION} · update check unavailable")
        self.version_label.setStyleSheet("color:#E0A34A;")
        self.chat.append("HIGHLANDER: Update check unavailable: " + message)

    def update_check_finished(self):
        self.update_button.setEnabled(True)
        self.update_button.setText("Check for Updates")

    def update_connection_status(self):

        if get_api_key():
            self.connection.setText(
                "● Gemini key saved"
            )
            self.connection.setStyleSheet(
                "color:#20C985;"
            )
        else:
            self.connection.setText(
                "● Gemini not configured"
            )
            self.connection.setStyleSheet(
                "color:#E0A34A;"
            )

    def open_settings(self):

        dialog = GeminiSettingsDialog(self)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.update_connection_status()
            self.chat.append(
                "HIGHLANDER: Gemini settings saved."
            )

    def select_project(self):

        if self.worker and self.worker.isRunning():
            QMessageBox.warning(
                self,
                "Session active",
                "Stop the current session first."
            )
            return

        folder = QFileDialog.getExistingDirectory(
            self,
            "Select your coding project",
            str(Path.home() / "Documents")
        )

        if not folder:
            return

        self.project_path = Path(folder).resolve()

        self.refresh_project_tree()

        self.workspace_info.setText(
            f"Project: {self.project_path.name}\n"
            f"{self.project_path}"
        )

        self.editor_info.append(
            f"Workspace opened: {self.project_path}"
        )

        self.chat.append(
            "HIGHLANDER: Workspace opened. "
            "I'll inspect files as needed."
        )

        self.agent_status.setText("Project loaded")

    def populate_tree(self, parent, folder, depth):

        if depth >= 5:
            return

        ignored = {
            ".git",
            ".venv",
            "venv",
            "__pycache__",
            "node_modules",
            "dist",
            "build",
            ".highlander_backups"
        }

        try:
            entries = sorted(
                folder.iterdir(),
                key=lambda p: (
                    p.is_file(),
                    p.name.lower()
                )
            )

            for entry in entries:

                if (
                    entry.is_symlink()
                    or entry.name in ignored
                    or entry.name.startswith(".")
                ):
                    continue

                item = QTreeWidgetItem([entry.name])

                item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    str(entry)
                )

                parent.addChild(item)

                if entry.is_dir():
                    self.populate_tree(
                        item,
                        entry,
                        depth + 1
                    )

        except OSError:
            pass

    def refresh_project_tree(self):

        if not self.project_path:
            return

        self.project_tree.clear()

        root_item = QTreeWidgetItem(
            [self.project_path.name]
        )

        self.project_tree.addTopLevelItem(root_item)

        self.populate_tree(
            root_item,
            self.project_path,
            0
        )

        root_item.setExpanded(True)

    def open_selected_file(self, item, column):

        raw_path = item.data(
            0,
            Qt.ItemDataRole.UserRole
        )

        if not raw_path:
            return

        path = Path(raw_path)

        if not path.is_file():
            return

        try:
            exe = VSCodeTyper.executable()

            subprocess.Popen([
                exe,
                "--reuse-window",
                str(path)
            ])

            self.editor_info.append(
                f"Opened in VS Code: {path.name}"
            )

        except Exception as exc:
            QMessageBox.warning(
                self,
                "VS Code launch failed",
                str(exc)
            )

    def set_session_controls_enabled(self, enabled):

        self.duration.setEnabled(enabled)
        self.speed.setEnabled(enabled)

        self.break_interval_min.setEnabled(enabled)
        self.break_interval_max.setEnabled(enabled)

        self.break_duration_min.setEnabled(enabled)
        self.break_duration_max.setEnabled(enabled)

    def start_session(self):

        if self.worker and self.worker.isRunning():
            QMessageBox.information(
                self,
                "Session active",
                "A coding session is already running."
            )
            return

        if self.spreadsheet_worker and self.spreadsheet_worker.isRunning():
            QMessageBox.information(
                self,
                "Spreadsheet task active",
                "Wait for the spreadsheet task to finish first."
            )
            return

        if not self.project_path:
            QMessageBox.warning(
                self,
                "Project required",
                "Select a project folder first."
            )
            return

        instruction = self.prompt.toPlainText().strip()

        if not instruction:
            QMessageBox.warning(
                self,
                "Instruction required",
                "Describe what you want Highlander to build."
            )
            return

        if not get_api_key():
            QMessageBox.warning(
                self,
                "Gemini setup required",
                "Configure your Gemini API key first."
            )
            return

        if self.break_interval_min.value() > self.break_interval_max.value():
            QMessageBox.warning(
                self,
                "Invalid break interval",
                "The minimum break interval cannot exceed the maximum."
            )
            return

        if self.break_duration_min.value() > self.break_duration_max.value():
            QMessageBox.warning(
                self,
                "Invalid break duration",
                "The minimum break duration cannot exceed the maximum."
            )
            return

        try:
            VSCodeTyper.executable()

        except Exception as exc:
            QMessageBox.critical(
                self,
                "VS Code not found",
                str(exc)
            )
            return

        self.chat.append("YOU: " + instruction)

        self.chat.append(
            "HIGHLANDER: Starting coding session. "
            "Save your open work first."
        )

        self.chat.append(
            f"Scheduled breaks: every "
            f"{self.break_interval_min.value()}–"
            f"{self.break_interval_max.value()} minutes, "
            f"lasting "
            f"{self.break_duration_min.value()}–"
            f"{self.break_duration_max.value()} minutes."
        )

        self.editor_info.append(
            "Coding session started."
        )

        self.agent_status.setText(
            "Starting VS Code..."
        )

        self.start_button.setEnabled(False)

        self.pause_button.setEnabled(True)
        self.resume_button.setEnabled(False)
        self.stop_button.setEnabled(True)

        self.set_session_controls_enabled(False)

        self.progress.setValue(0)

        self.worker = CodingWorker(
            self.project_path,
            instruction,
            self.speed.value(),
            self.duration.value(),
            self.break_interval_min.value(),
            self.break_interval_max.value(),
            self.break_duration_min.value(),
            self.break_duration_max.value()
        )

        self.worker.log.connect(self.on_log)

        self.worker.status.connect(
            self.on_status
        )

        self.worker.progress.connect(
            self.progress.setValue
        )

        self.worker.completed.connect(
            self.session_completed
        )

        self.worker.failed.connect(
            self.session_failed
        )

        self.worker.finished.connect(
            self.worker_finished
        )

        self.worker.start()

    def on_log(self, message):

        self.chat.append(
            "HIGHLANDER: " + message
        )

        self.editor_info.append(message)

    def on_status(self, message):

        self.agent_status.setText(message)

        if "Interrupted" in message or "Waiting" in message:
            self.agent_status.setStyleSheet("color:#E0A34A;")
            self.editor_info.append("INTERRUPTION: " + message)

        elif "Paused" in message:
            self.agent_status.setStyleSheet("color:#E0A34A;")

        elif "coding" in message.lower():
            self.agent_status.setStyleSheet("color:#20C985;")

        elif "saved" in message.lower():
            self.agent_status.setStyleSheet("color:#20C985;")
            self.editor_info.append(message)


    def pause_session(self):
        if self.worker and self.worker.isRunning():
            self.worker.pause()
            self.pause_button.setEnabled(False)
            self.resume_button.setEnabled(True)
            self.agent_status.setText("Pause requested")
            self.chat.append("HIGHLANDER: Session paused.")
        elif self.spreadsheet_worker and self.spreadsheet_worker.isRunning():
            self.spreadsheet_worker.pause()
            self.spreadsheet_pause_button.setEnabled(False)
            self.spreadsheet_resume_button.setEnabled(True)
            self.spreadsheet_status.setText("Spreadsheet paused")
            self.spreadsheet_output.append("HIGHLANDER: Spreadsheet task paused.")

    def resume_session(self):
        if self.worker and self.worker.isRunning():
            self.worker.resume()
            self.pause_button.setEnabled(True)
            self.resume_button.setEnabled(False)
            self.agent_status.setText("Resume requested")
            self.chat.append("HIGHLANDER: Session resumed.")
        elif self.spreadsheet_worker and self.spreadsheet_worker.isRunning():
            self.spreadsheet_worker.resume()
            self.spreadsheet_pause_button.setEnabled(True)
            self.spreadsheet_resume_button.setEnabled(False)
            self.spreadsheet_status.setText("Resuming spreadsheet task...")
            self.spreadsheet_output.append("HIGHLANDER: Spreadsheet task resumed.")

    def toggle_pause_session(self):
        if self.worker and self.worker.isRunning():
            paused = self.worker.typer.paused
        elif self.spreadsheet_worker and self.spreadsheet_worker.isRunning():
            paused = self.spreadsheet_worker.typer.paused
        else:
            return
        if paused:
            self.resume_session()
        else:
            self.pause_session()

    def stop_session(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.stop_button.setEnabled(False)
            self.agent_status.setText("Stopping...")
            self.chat.append("HIGHLANDER: Stop requested.")
        elif self.spreadsheet_worker and self.spreadsheet_worker.isRunning():
            self.spreadsheet_worker.stop()
            self.spreadsheet_stop_button.setEnabled(False)
            self.spreadsheet_status.setText("Stopping spreadsheet task...")
            self.spreadsheet_output.append("HIGHLANDER: Stop requested.")

    def session_completed(self, message):

        self.agent_status.setText(
            "Session finished"
        )

        self.chat.append(
            "HIGHLANDER: " + message
        )

        self.editor_info.append(message)

        self.refresh_project_tree()

        self.progress.setValue(100)

    def session_failed(self, message):

        self.agent_status.setText(
            "Session error"
        )

        self.chat.append(
            "HIGHLANDER ERROR: " + message
        )

        self.editor_info.append(
            "Error: " + message
        )

        QMessageBox.warning(
            self,
            "Highlander error",
            message
        )

    def worker_finished(self):

        self.start_button.setEnabled(True)

        self.pause_button.setEnabled(False)
        self.resume_button.setEnabled(False)
        self.stop_button.setEnabled(False)

        self.set_session_controls_enabled(True)

        self.worker = None

    def closeEvent(self, event):

        coding_running = self.worker and self.worker.isRunning()
        spreadsheet_running = (
            self.spreadsheet_worker and self.spreadsheet_worker.isRunning()
        )

        if coding_running or spreadsheet_running:
            active_task = (
                "spreadsheet task" if spreadsheet_running else "coding session"
            )
            QMessageBox.warning(
                self,
                "Task active",
                f"Wait for the {active_task} to finish before closing Highlander."
            )
            event.ignore()
            return

        if sys.platform == "win32":
            if self.global_f8_registered:
                ctypes.windll.user32.UnregisterHotKey(
                    None,
                    GlobalF8Filter.HOTKEY_ID,
                )
                self.global_f8_registered = False

            app = QApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self.global_f8_filter)

        event.accept()


def main():

    app = QApplication(sys.argv)

    window = HighlanderWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
