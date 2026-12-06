import ctypes
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil
import pyautogui


class SpreadsheetTyper:

    def __init__(
        self,
        app="WPS",
        characters_per_second=6,
        break_interval_min=25,
        break_interval_max=40,
        break_duration_min=3,
        break_duration_max=7,
    ):
        self.app = app
        self.speed = max(1, min(100, int(characters_per_second)))

        self.break_interval_min = max(1, int(break_interval_min))
        self.break_interval_max = max(
            self.break_interval_min, int(break_interval_max)
        )
        self.break_duration_min = max(1, int(break_duration_min))
        self.break_duration_max = max(
            self.break_duration_min, int(break_duration_max)
        )

        self.stopped = False
        self.paused = False
        self._pause_event = threading.Event()
        self._pause_event.set()

        self.status_callback = None
        self.last_break = time.monotonic()
        self.next_break = random.uniform(
            self.break_interval_min * 60,
            self.break_interval_max * 60,
        )

        pyautogui.FAILSAFE = True

    def set_status_callback(self, callback):
        self.status_callback = callback

    def report(self, message):
        if self.status_callback:
            self.status_callback(message)

    def pause(self):
        if not self.stopped:
            self.paused = True
            self._pause_event.clear()
            self.report("Paused manually")

    def resume(self):
        if not self.stopped:
            self.paused = False
            self._pause_event.set()
            self.report("Resume requested")

    def toggle_pause(self):
        if self.paused:
            self.resume()
        else:
            self.pause()

    def stop(self):
        self.stopped = True
        self._pause_event.set()
        self.report("Stop requested")

    @staticmethod
    def find_executable(app):
        app = app.lower()

        if app == "excel":
            names = ["EXCEL.EXE"]
            folders = [
                Path("C:/Program Files/Microsoft Office"),
                Path("C:/Program Files (x86)/Microsoft Office"),
                Path("C:/Program Files/Microsoft Office/root/Office16"),
                Path("C:/Program Files (x86)/Microsoft Office/root/Office16"),
            ]
        else:
            names = ["et.exe"]
            folders = [
                Path("C:/Program Files/WPS Office"),
                Path("C:/Program Files (x86)/WPS Office"),
                Path("C:/Program Files/Kingsoft/WPS Office"),
                Path("C:/Program Files (x86)/Kingsoft/WPS Office"),
                Path.home() / "AppData/Local/Kingsoft/WPS Office",
            ]

        for name in names:
            found = shutil.which(name)
            if found:
                return found

        for folder in folders:
            if folder.exists():
                try:
                    matches = list(folder.rglob(names[0]))
                except OSError:
                    matches = []
                if matches:
                    return str(matches[0])

        raise FileNotFoundError(
            f"{app.upper()} Spreadsheet executable was not found. "
            "Install Excel or WPS, or use the Windows default .xlsx application."
        )

    def open_workbook(self, workbook_path):
        path = Path(workbook_path).resolve()

        if not path.exists():
            raise FileNotFoundError(f"Workbook not found: {path}")

        try:
            executable = self.find_executable(self.app)
            subprocess.Popen([executable, str(path)])
        except FileNotFoundError:
            if not hasattr(__import__("os"), "startfile"):
                raise
            import os
            os.startfile(str(path))
            self.app = "DEFAULT"

        self.report(f"Opening workbook with {self.app} Spreadsheet... ")
        return path

    def target_is_active(self, workbook_path):
        if not hasattr(ctypes, "windll"):
            return False

        try:
            hwnd = ctypes.windll.user32.GetForegroundWindow()

            if not hwnd:
                return False

            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)

            ctypes.windll.user32.GetWindowTextW(
                hwnd, buffer, length + 1
            )

            title = buffer.value.lower()
            filename = Path(workbook_path).name.lower()

            if filename not in title:
                return False

            active_pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(
                hwnd, ctypes.byref(active_pid)
            )

            process = psutil.Process(active_pid.value)
            process_name = process.name().lower()

            if self.app.lower() == "excel":
                return "excel" in process_name
            if self.app.lower() == "wps":
                return process_name in ("et.exe", "wps.exe")
            return process_name in ("excel.exe", "et.exe", "wps.exe", "soffice.bin")

        except Exception:
            return False

    def wait_until_ready(self, workbook_path, deadline):
        while not self.stopped and time.monotonic() < deadline:

            if not self._pause_event.is_set():
                self.report("Paused — waiting for resume")
                self._pause_event.wait(0.5)
                continue

            if self.target_is_active(workbook_path):
                return True

            self.report(
                f"Waiting for the target {self.app} workbook. "
                "Return to the workbook to continue."
            )
            time.sleep(0.5)

        return False

    def wait(self, seconds, workbook_path, deadline):
        end = min(time.monotonic() + seconds, deadline)

        while not self.stopped and time.monotonic() < end:

            if not self._pause_event.is_set():
                self._pause_event.wait(0.5)
                continue

            if not self.target_is_active(workbook_path):
                self.report("Workbook inactive — typing paused")
                if not self.wait_until_ready(workbook_path, deadline):
                    return False

            time.sleep(0.1)

        return not self.stopped

    def check_break(self, workbook_path, deadline):
        elapsed = time.monotonic() - self.last_break

        if elapsed < self.next_break:
            return True

        minutes = random.randint(
            self.break_duration_min,
            self.break_duration_max,
        )

        self.report(f"Scheduled break: {minutes} minute(s)")

        if not self.wait(minutes * 60, workbook_path, deadline):
            return False

        self.last_break = time.monotonic()
        self.next_break = random.uniform(
            self.break_interval_min * 60,
            self.break_interval_max * 60,
        )

        return True

    @staticmethod
    def go_to_cell(reference):
        pyautogui.hotkey("ctrl", "g")
        time.sleep(0.15)
        pyautogui.write(str(reference), interval=0.01)
        pyautogui.press("enter")
        time.sleep(0.1)

    @staticmethod
    def cell_reference(sheet, cell):
        safe_sheet = str(sheet).replace("'", "''")
        return f"'{safe_sheet}'!{cell}"

    def enter_value(self, value, workbook_path, deadline):
        if not self.wait_until_ready(workbook_path, deadline):
            return False

        value = "" if value is None else str(value)

        if value:
            try:
                pyautogui.write(
                    value,
                    interval=1 / self.speed,
                )
            except Exception as exc:
                raise RuntimeError(
                    "Could not type this cell value. "
                    "Check whether it contains unsupported characters."
                ) from exc

        pyautogui.press("enter")
        return True

    def save_if_active(self, workbook_path):
        if self.target_is_active(workbook_path):
            pyautogui.hotkey("ctrl", "s")
            self.report("Workbook saved.")
            return True
        self.report("Workbook is not active; partial changes were left in the open workbook.")
        return False

    def type_actions(
        self,
        actions,
        workbook_path,
        deadline,
        progress=None,
    ):
        visible_actions = [
            action for action in actions
            if action.get("type") in (
                "set_cell",
                "formula",
                "write_range",
            )
        ]

        total = 0
        for item in visible_actions:
            if item.get("type") == "write_range":
                values = item.get("values", [])
                total += sum(len(row) for row in values if isinstance(row, list))
            else:
                total += 1
        completed = 0

        if not total:
            self.report("No cell-entry actions to type.")
            return True

        for action in visible_actions:

            if self.stopped or time.monotonic() >= deadline:
                return False

            if not self.wait_until_ready(workbook_path, deadline):
                return False

            action_type = action.get("type")
            sheet = action.get("sheet", "Sheet1")

            if action_type in ("set_cell", "formula"):
                cell = action.get("cell")

                if not cell:
                    raise ValueError(
                        f"{action_type} action is missing its cell address."
                    )

                value = (
                    action.get("formula")
                    if action_type == "formula"
                    else action.get("value")
                )

                reference = self.cell_reference(sheet, cell)
                self.go_to_cell(reference)

                remaining = max(0, int(deadline - time.monotonic()))
                self.report(f"Typing {sheet}!{cell} — {remaining // 60}m {remaining % 60}s remaining")

                if not self.enter_value(
                    value, workbook_path, deadline
                ):
                    return False

                completed += 1
                if progress:
                    progress(int(completed * 100 / max(total, 1)))

            elif action_type == "write_range":
                start = action.get("range")
                values = action.get("values")

                if not start or not isinstance(values, list):
                    raise ValueError(
                        "write_range requires a range and a values list."
                    )

                from openpyxl.utils.cell import (
                    range_boundaries,
                    get_column_letter,
                )

                min_col, min_row, _, _ = range_boundaries(start)

                for row_index, row in enumerate(values):
                    if not isinstance(row, list):
                        raise ValueError(
                            "Every write_range row must be a list."
                        )

                    for col_index, value in enumerate(row):
                        if self.stopped or time.monotonic() >= deadline:
                            return False

                        cell = (
                            f"{get_column_letter(min_col + col_index)}"
                            f"{min_row + row_index}"
                        )

                        if not self.wait_until_ready(workbook_path, deadline):
                            return False
                        reference = self.cell_reference(sheet, cell)
                        self.report(f"Typing {sheet}!{cell}")
                        self.go_to_cell(reference)

                        if not self.enter_value(
                            value, workbook_path, deadline
                        ):
                            return False

                        completed += 1
                        self.report(f"Entered {sheet}!{cell}")

                        if progress:
                            progress(
                                int(completed * 100 / max(total, 1))
                            )

                        if not self.check_break(
                            workbook_path, deadline
                        ):
                            return False

            if progress:
                progress(int(completed * 100 / max(total, 1)))

            if not self.check_break(workbook_path, deadline):
                return False

        self.save_if_active(workbook_path)
        return not self.stopped and time.monotonic() < deadline

# Gemini-powered workbook planning and safe XLSX editing.
import json
from copy import copy
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils.cell import range_boundaries
from agent.gemini_client import get_api_key, generate_response


def _workbook_context(workbook_path):
    path = Path(workbook_path).expanduser()
    if path.exists():
        if path.suffix.lower() != ".xlsx":
            raise ValueError("Spreadsheet Mode supports .xlsx files only.")
        workbook = load_workbook(path, read_only=True, data_only=False)
    else:
        workbook = Workbook()
    result = []
    for sheet in workbook.worksheets[:8]:
        rows = []
        for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row or 1, 15),
                                   min_col=1, max_col=min(sheet.max_column or 1, 12),
                                   values_only=True):
            rows.append(list(row))
        result.append({
            "name": sheet.title,
            "max_row": sheet.max_row,
            "max_column": sheet.max_column,
            "sample": rows,
        })
    workbook.close()
    return result


def generate_workbook_actions(workbook_path, instruction):
    """Ask Gemini for a constrained JSON plan; does not modify the workbook."""
    api_key = get_api_key()
    if not api_key:
        raise ValueError("Gemini API key has not been configured.")
    instruction = str(instruction or "").strip()
    if not instruction:
        raise ValueError("Enter a spreadsheet instruction first.")

    context = _workbook_context(workbook_path)
    prompt = f"""
You are Highlander Spreadsheet Assistant. Create a safe, precise plan for an
.xlsx workbook. User request:
{instruction}

Current workbook structure and sample:
{json.dumps(context, ensure_ascii=False, default=str)}

Return ONLY valid JSON with this exact shape:
{{
  "summary": "short explanation",
  "actions": [
    {{"type":"add_sheet","name":"Sheet2"}},
    {{"type":"set_cell","sheet":"Sheet1","cell":"A1","value":"Heading"}},
    {{"type":"set_formula","sheet":"Sheet1","cell":"D2","formula":"=SUM(B2:C2)"}},
    {{"type":"write_table","sheet":"Sheet1","start_cell":"A1","values":[["A","B"],[1,2]]}},
    {{"type":"format_range","sheet":"Sheet1","range":"A1:D1","bold":true,
      "font_color":"FFFFFF","fill_color":"244062","horizontal":"center",
      "wrap_text":true}}
  ]
}}
Allowed action types only: add_sheet, set_cell, set_formula, write_table,
format_range. Use existing sheet names where possible. Create a sheet before
using it if needed. Do not invent workbook data. For formula requests use
Excel formulas. Keep tables reasonably sized. No macros, external links,
scripts, or file operations. Return an empty actions array if no safe change
is needed.
"""
    raw = generate_response(prompt)
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        plan = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gemini returned invalid spreadsheet JSON. Try again.") from exc
    if not isinstance(plan, dict) or not isinstance(plan.get("actions"), list):
        raise RuntimeError("Gemini returned an invalid spreadsheet plan.")
    if len(plan["actions"]) > 100:
        raise RuntimeError("The spreadsheet plan contains too many operations.")
    return {
        "summary": str(plan.get("summary", "Spreadsheet plan prepared.")),
        "actions": plan["actions"],
    }


def apply_workbook_actions(workbook_path, actions):
    """Validate and apply a limited set of openpyxl operations with a backup."""
    path = Path(workbook_path).expanduser().resolve()
    if path.suffix.lower() != ".xlsx":
        raise ValueError("Spreadsheet Mode supports .xlsx files only.")
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists():
        if path.is_dir() or path.is_symlink():
            raise ValueError("The workbook path is not a regular file.")
        stamp = time.strftime("%Y%m%d_%H%M%S")
        backup_dir = path.parent / ".highlander_backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"{path.stem}_{stamp}{path.suffix}"
        shutil.copy2(path, backup_path)
        workbook = load_workbook(path)
        backup = str(backup_path)
    else:
        workbook = Workbook()
        backup = None

    messages = []
    try:
        for index, action in enumerate(actions):
            if not isinstance(action, dict):
                raise ValueError(f"Operation {index + 1} is invalid.")
            kind = action.get("type")
            if kind == "add_sheet":
                name = str(action.get("name", "")).strip()
                if not name or len(name) > 31 or any(c in name for c in r'[]:*?/\\'):
                    raise ValueError(f"Operation {index + 1}: invalid sheet name.")
                if name not in workbook.sheetnames:
                    workbook.create_sheet(title=name)
                messages.append(f"Created/confirmed sheet: {name}")

            elif kind in {"set_cell", "set_formula", "write_table", "format_range"}:
                sheet_name = str(action.get("sheet", "")).strip()
                if sheet_name not in workbook.sheetnames:
                    raise ValueError(f"Operation {index + 1}: sheet '{sheet_name}' does not exist.")
                ws = workbook[sheet_name]

                if kind == "set_cell":
                    cell = str(action.get("cell", "")).strip()
                    if not cell or len(cell) > 20:
                        raise ValueError(f"Operation {index + 1}: invalid cell reference.")
                    ws[cell] = action.get("value")
                    messages.append(f"Set {sheet_name}!{cell}")

                elif kind == "set_formula":
                    cell = str(action.get("cell", "")).strip()
                    formula = action.get("formula")
                    if not cell or not isinstance(formula, str) or not formula.startswith("="):
                        raise ValueError(f"Operation {index + 1}: invalid formula.")
                    if len(formula) > 2000:
                        raise ValueError("Formula is too long.")
                    ws[cell] = formula
                    messages.append(f"Added formula at {sheet_name}!{cell}")

                elif kind == "write_table":
                    start = str(action.get("start_cell", "A1")).strip()
                    values = action.get("values")
                    if not isinstance(values, list) or not values or len(values) > 500:
                        raise ValueError(f"Operation {index + 1}: invalid table data.")
                    if any(not isinstance(row, list) or len(row) > 50 for row in values):
                        raise ValueError(f"Operation {index + 1}: invalid table rows.")
                    for r, row in enumerate(values):
                        for c, value in enumerate(row):
                            ws.cell(row=ws[start].row + r, column=ws[start].column + c, value=value)
                    messages.append(f"Wrote {len(values)} table row(s) to {sheet_name}")

                elif kind == "format_range":
                    cell_range = str(action.get("range", "")).strip()
                    if not cell_range or len(cell_range) > 40:
                        raise ValueError(f"Operation {index + 1}: invalid formatting range.")
                    min_col, min_row, max_col, max_row = range_boundaries(cell_range)
                    if max_col - min_col > 100 or max_row - min_row > 1000:
                        raise ValueError("Formatting range is too large.")
                    for row in ws.iter_rows(min_row=min_row, max_row=max_row,
                                            min_col=min_col, max_col=max_col):
                        for cell in row:
                            if action.get("bold") is not None:
                                cell.font = copy(cell.font)
                                cell.font = Font(name=cell.font.name, sz=cell.font.sz,
                                    bold=bool(action["bold"]), italic=cell.font.italic,
                                    color=cell.font.color)
                            if action.get("font_color"):
                                cell.font = Font(name=cell.font.name, sz=cell.font.sz,
                                    bold=cell.font.bold, italic=cell.font.italic,
                                    color=str(action["font_color"]).lstrip("#"))
                            if action.get("fill_color"):
                                cell.fill = PatternFill("solid",
                                    fgColor=str(action["fill_color"]).lstrip("#"))
                            if action.get("horizontal") in {"left", "center", "right"}:
                                cell.alignment = Alignment(
                                    horizontal=action["horizontal"],
                                    vertical=cell.alignment.vertical,
                                    wrap_text=bool(action.get("wrap_text", cell.alignment.wrap_text)))
                            elif action.get("wrap_text") is not None:
                                cell.alignment = Alignment(
                                    horizontal=cell.alignment.horizontal,
                                    vertical=cell.alignment.vertical,
                                    wrap_text=bool(action["wrap_text"]))
                    messages.append(f"Formatted {sheet_name}!{cell_range}")
            else:
                raise ValueError(f"Operation {index + 1}: unsupported action '{kind}'.")

        workbook.save(path)
    finally:
        workbook.close()

    return {"saved": True, "backup": backup, "messages": messages}
