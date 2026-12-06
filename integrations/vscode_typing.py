
import ctypes
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil
import pyautogui


class VSCodeTyper:
    def __init__(
        self,
        characters_per_second=6,
        break_interval_min=25,
        break_interval_max=40,
        break_duration_min=3,
        break_duration_max=7,
    ):
        self.speed = max(1, min(100, int(characters_per_second)))

        self.break_interval_min = max(1, int(break_interval_min))
        self.break_interval_max = max(
            self.break_interval_min,
            int(break_interval_max),
        )

        self.break_duration_min = max(1, int(break_duration_min))
        self.break_duration_max = max(
            self.break_duration_min,
            int(break_duration_max),
        )

        self.stopped = False
        self._pause_event = threading.Event()
        self._pause_event.set()
        self.status_callback = None

        self.last_known_position = 0
        self.last_content = ""
        self.active_filename = None

        pyautogui.PAUSE = 0
        pyautogui.FAILSAFE = True

    def set_status_callback(self, callback):
        self.status_callback = callback

    def report_status(self, message):
        if self.status_callback:
            self.status_callback(message)

    @staticmethod
    def executable():
        candidates = [
            Path.home()
            / "AppData/Local/Programs/Microsoft VS Code/Code.exe",
            Path("C:/Program Files/Microsoft VS Code/Code.exe"),
            Path("C:/Program Files (x86)/Microsoft VS Code/Code.exe"),
        ]

        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)

        command = shutil.which("code")

        if command:
            return command

        raise FileNotFoundError("VS Code was not found.")

    def open_project(self, project_path):
        exe = self.executable()

        subprocess.Popen(
            [exe, "--new-window", str(Path(project_path).resolve())]
        )

        return exe

    def open_file(self, file_path):
        exe = self.executable()
        target = Path(file_path).resolve()

        subprocess.Popen(
            [exe, "--reuse-window", "--goto", f"{target}:1:1"]
        )

    @property
    def paused(self):
        return not self._pause_event.is_set()

    def pause(self):
        if not self.stopped:
            self._pause_event.clear()
            self.report_status("Paused manually")

    def resume(self):
        if not self.stopped:
            self._pause_event.set()
            self.report_status("Resume requested")

    def toggle_pause(self):
        if self.paused:
            self.resume()
        else:
            self.pause()

    def stop(self):
        self.stopped = True
        self._pause_event.set()
        self.report_status("Stopping")

    @staticmethod
    def foreground_window():
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()

            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)

            user32.GetWindowTextW(hwnd, buffer, length + 1)

            pid = ctypes.c_ulong()

            user32.GetWindowThreadProcessId(
                hwnd,
                ctypes.byref(pid),
            )

            process_name = ""

            try:
                process_name = (
                    psutil.Process(pid.value).name().lower()
                )
            except (psutil.Error, OSError):
                pass

            return buffer.value.lower(), process_name

        except Exception:
            return "", ""

    def target_is_active(self, filename):
        title, process_name = self.foreground_window()

        return (
            process_name == "code.exe"
            and Path(filename).name.lower() in title
        )

    def wait_for_editor(self, filename, deadline, timeout=90):
        end = min(
            deadline,
            time.monotonic() + timeout,
        )

        while time.monotonic() < end:
            if self.stopped:
                return False

            if self.paused:
                if not self.wait_for_resume(deadline):
                    return False
                continue

            if self.target_is_active(filename):
                return True

            time.sleep(0.25)

        return False

    def wait_for_resume(self, deadline):
        while not self._pause_event.is_set():
            if self.stopped or time.monotonic() >= deadline:
                return False

            self.report_status("Paused manually")
            self._pause_event.wait(timeout=0.2)

        return not self.stopped and time.monotonic() < deadline

    def wait_for_active_editor(self, filename, deadline):
        while time.monotonic() < deadline:
            if self.stopped:
                return False

            if self.paused:
                if not self.wait_for_resume(deadline):
                    return False

                continue

            if self.target_is_active(filename):
                self.report_status("VS Code active — coding")
                return True

            self.report_status(
                "Interrupted — return to the target VS Code file"
            )

            time.sleep(0.25)

        return False

    def scheduled_break(self, duration_minutes, deadline):
        remaining = float(duration_minutes * 60)

        self.report_status("Scheduled break started")

        while remaining > 0:
            if self.stopped or time.monotonic() >= deadline:
                return False

            if self.paused:
                if not self.wait_for_resume(deadline):
                    return False

                continue

            display_remaining = max(0, int(remaining))

            minutes = display_remaining // 60
            seconds = display_remaining % 60

            self.report_status(
                f"Scheduled break — {minutes:02d}:"
                f"{seconds:02d} remaining"
            )

            started = time.monotonic()
            time.sleep(min(1.0, remaining))
            elapsed = time.monotonic() - started

            if not self.paused:
                remaining = max(0.0, remaining - elapsed)

        self.report_status("Scheduled break finished")

        return not self.stopped

    def type_text(self, content, filename, deadline, progress=None):
        interval = 1.0 / self.speed

        next_break_at = (
            time.monotonic()
            + random.randint(
                self.break_interval_min,
                self.break_interval_max,
            ) * 60
        )

        self.last_content = content
        self.last_known_position = 0
        self.active_filename = filename

        for index, character in enumerate(content):
            if self.stopped or time.monotonic() >= deadline:
                self.last_known_position = index
                return False

            if self.paused:
                self.last_known_position = index

                if not self.wait_for_resume(deadline):
                    return False

            if not self.target_is_active(filename):
                self.last_known_position = index

                self.report_status(
                    "Interrupted — typing stopped safely"
                )

                if not self.wait_for_active_editor(
                    filename,
                    deadline,
                ):
                    return False

            if time.monotonic() >= next_break_at:
                self.last_known_position = index

                duration = random.randint(
                    self.break_duration_min,
                    self.break_duration_max,
                )

                if not self.scheduled_break(duration, deadline):
                    return False

                next_break_at = (
                    time.monotonic()
                    + random.randint(
                        self.break_interval_min,
                        self.break_interval_max,
                    ) * 60
                )

                if not self.wait_for_active_editor(
                    filename,
                    deadline,
                ):
                    return False

            if character == "\r":
                continue

            elif character == "\n":
                pyautogui.press("enter")

            elif character == "\t":
                pyautogui.press("tab")

            elif ord(character) < 128:
                pyautogui.write(character)

            else:
                self.report_status(
                    "Unsupported non-ASCII character detected"
                )
                return False

            self.last_known_position = index + 1

            if progress and index % 100 == 0:
                progress(index + 1, len(content))

            time.sleep(interval)

        if not self.target_is_active(filename):
            self.report_status(
                "Interrupted before save — review the file manually"
            )
            return False

        pyautogui.hotkey("ctrl", "s")

        self.report_status("File saved")

        return True

    def type_file(self, file_path, content, deadline, progress=None):
        target = Path(file_path).resolve()

        self.open_file(target)

        if not self.wait_for_editor(target.name, deadline):
            if self.stopped:
                return False

            raise RuntimeError(
                f"VS Code did not focus {target.name}. "
                "Bring that file to the front and resume."
            )

        if not self.target_is_active(target.name):
            raise RuntimeError(
                "VS Code lost focus before typing. "
                "No text was entered."
            )

        pyautogui.hotkey("ctrl", "a")

        return self.type_text(
            content,
            target.name,
            deadline,
            progress,
        )
