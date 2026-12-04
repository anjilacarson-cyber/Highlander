
import sys
import time
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QSettings
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QTreeWidget, QTreeWidgetItem,
    QFrame, QSplitter, QProgressBar, QFileDialog, QDialog,
    QLineEdit, QCheckBox, QMessageBox, QFormLayout, QSpinBox
)

from google import genai

from agent.gemini_client import get_api_key, get_model, save_api_key
from agent.coding_engine import generate_changes
from agent.file_manager import validate_path, backup_file
from integrations.vscode_typing import VSCodeTyper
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

                    if self.typer.stopped or time.monotonic() >= deadline:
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
            self.failed.emit(str(error))


class GeminiSettingsDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowTitle("Highlander | Gemini Setup")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)

        heading = QLabel("GEMINI CONFIGURATION")
        heading.setStyleSheet(
            "font-size: 18px; font-weight: bold;"
        )

        layout.addWidget(heading)

        form = QFormLayout()

        self.key = QLineEdit(get_api_key() or "")
        self.key.setEchoMode(
            QLineEdit.EchoMode.Password
        )
        self.key.setPlaceholderText(
            "Paste your Gemini API key"
        )

        self.show_key = QCheckBox("Show API key")

        self.show_key.toggled.connect(
            lambda visible: self.key.setEchoMode(
                QLineEdit.EchoMode.Normal
                if visible
                else QLineEdit.EchoMode.Password
            )
        )

        key_box = QVBoxLayout()
        key_box.addWidget(self.key)
        key_box.addWidget(self.show_key)

        form.addRow("API key:", key_box)

        self.model = QLineEdit(get_model())
        self.model.setPlaceholderText(
            "Gemini model name"
        )

        form.addRow("Model:", self.model)

        layout.addLayout(form)

        self.status = QLabel(
            "Your API key is stored in Windows Credential Manager."
        )
        self.status.setWordWrap(True)

        layout.addWidget(self.status)

        buttons = QHBoxLayout()

        test = QPushButton("Test Connection")
        save = QPushButton("Save")
        cancel = QPushButton("Cancel")

        test.clicked.connect(self.test_connection)
        save.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)

        buttons.addWidget(test)
        buttons.addWidget(save)
        buttons.addWidget(cancel)

        layout.addLayout(buttons)

    def test_connection(self):

        key = self.key.text().strip()
        model = self.model.text().strip()

        if not key or not model:
            self.status.setText(
                "Enter both the API key and model."
            )
            return

        try:
            self.status.setText(
                "Testing Gemini connection..."
            )

            QApplication.processEvents()

            with genai.Client(api_key=key) as client:
                response = client.models.generate_content(
                    model=model,
                    contents="Reply with exactly: HIGHLANDER CONNECTED"
                )

            self.status.setText(
                response.text.strip()
                if response.text
                else "Empty response."
            )

        except Exception as exc:
            self.status.setText(
                "Connection failed: " + str(exc)
            )

    def save(self):

        key = self.key.text().strip()
        model = self.model.text().strip()

        if not key or not model:
            self.status.setText(
                "API key and model are required."
            )
            return

        try:
            save_api_key(key)

            QSettings(
                "Highlander",
                "Highlander"
            ).setValue("gemini_model", model)

            self.accept()

        except Exception as exc:
            self.status.setText(
                "Could not save settings: " + str(exc)
            )


class HighlanderWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.project_path = None
        self.worker = None
        self.update_checker = None
        self.latest_release_url = None

        self.setWindowTitle(
            "Highlander | AI Coding Workspace"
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

        self.pause_shortcut = QShortcut(
            QKeySequence("Ctrl+Shift+P"),
            self
        )

        self.pause_shortcut.activated.connect(
            self.toggle_pause_session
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
            "AI SOFTWARE DEVELOPMENT WORKSPACE"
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

        main.addWidget(splitter, 1)

        footer = QLabel(
            "Highlander | Gemini-powered visible coding workspace"
        )
        footer.setStyleSheet("color:#718096;")

        main.addWidget(footer)

        self.setCentralWidget(root)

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
            self.agent_status.setText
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

    def pause_session(self):

        if self.worker and self.worker.isRunning():

            self.worker.pause()

            self.pause_button.setEnabled(False)
            self.resume_button.setEnabled(True)

            self.agent_status.setText(
                "Paused — press RESUME when ready"
            )

            self.chat.append(
                "HIGHLANDER: Session paused."
            )

    def resume_session(self):

        if self.worker and self.worker.isRunning():

            self.worker.resume()

            self.pause_button.setEnabled(True)
            self.resume_button.setEnabled(False)

            self.agent_status.setText(
                "Resume requested — waiting for VS Code"
            )

            self.chat.append(
                "HIGHLANDER: Session resumed."
            )

    def toggle_pause_session(self):

        if not self.worker or not self.worker.isRunning():
            return

        if self.resume_button.isEnabled():
            self.resume_session()
        else:
            self.pause_session()

    def stop_session(self):

        if self.worker and self.worker.isRunning():

            self.worker.stop()

            self.stop_button.setEnabled(False)

            self.agent_status.setText("Stopping...")

            self.chat.append(
                "HIGHLANDER: Stop requested."
            )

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

        if self.worker and self.worker.isRunning():

            QMessageBox.warning(
                self,
                "Session active",
                "Press STOP and wait for the coding session "
                "to finish before closing Highlander."
            )

            event.ignore()
            return

        event.accept()


def main():

    app = QApplication(sys.argv)

    window = HighlanderWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
