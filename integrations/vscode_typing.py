
import ctypes
import shutil
import subprocess
import time
from pathlib import Path

import psutil
import pyautogui


class VSCodeTyper:
    """Visible typing into VS Code with scheduled coding pauses."""

    def __init__(
        self,
        characters_per_second=6,
        pause_every_seconds=180,
        pause_durations=(10, 5, 2),
    ):
        self.speed = max(1, min(100, int(characters_per_second)))
        self.pause_every_seconds = max(30, int(pause_every_seconds))
        self.pause_durations = tuple(max(1, int(x)) for x in pause_durations)
        self.pause_index = 0

        self.stopped = False
        self.paused = False

        pyautogui.PAUSE = 0
        pyautogui.FAILSAFE = True

    @staticmethod
    def executable():
        candidates = [
            Path.home() / "AppData/Local/Programs/Microsoft VS Code/Code.exe",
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

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def stop(self):
        self.stopped = True

    @staticmethod
    def foreground_window():
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)

            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

            process_name = ""
            try:
                process_name = psutil.Process(pid.value).name().lower()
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
        end = min(deadline, time.monotonic() + timeout)

        while time.monotonic() < end:
            if self.stopped:
                return False

            if self.target_is_active(filename):
                return True

            time.sleep(0.25)

        return False

    def wait_during_pause(self, duration, deadline):
        end = time.monotonic() + duration

        while time.monotonic() < end:
            if self.stopped or time.monotonic() >= deadline:
                return False

            time.sleep(0.1)

        return True

    def type_text(self, content, filename, deadline, progress=None):
        interval = 1.0 / self.speed
        last_auto_pause = time.monotonic()

        for index, character in enumerate(content):
            if self.stopped or time.monotonic() >= deadline:
                return False

            while self.paused or not self.target_is_active(filename):
                if self.stopped or time.monotonic() >= deadline:
                    return False
                time.sleep(0.2)

            # Scheduled pauses during the actual coding session.
            if (
                time.monotonic() - last_auto_pause
                >= self.pause_every_seconds
            ):
                duration = self.pause_durations[
                    self.pause_index % len(self.pause_durations)
                ]
                self.pause_index += 1

                if not self.wait_during_pause(duration, deadline):
                    return False

                last_auto_pause = time.monotonic()

                if not self.target_is_active(filename):
                    return False

            if character == "\r":
                continue

            if character == "\n":
                pyautogui.press("enter")
            elif character == "\t":
                pyautogui.press("tab")
            elif ord(character) < 128:
                pyautogui.write(character)
            else:
                raise RuntimeError(
                    "This file contains non-ASCII characters. "
                    "Edit those characters manually."
                )

            if progress and index % 100 == 0:
                progress(index + 1, len(content))

            time.sleep(interval)

        if not self.target_is_active(filename):
            return False

        pyautogui.hotkey("ctrl", "s")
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
                "VS Code lost focus before typing. No text was entered."
            )

        pyautogui.hotkey("ctrl", "a")

        return self.type_text(
            content,
            target.name,
            deadline,
            progress,
        )
