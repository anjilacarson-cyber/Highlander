# Highlander

Highlander is a Windows desktop AI workspace powered by Google Gemini. It includes a visible VS Code coding workspace and a separate Excel Spreadsheet Mode.

## Download Highlander for Windows

Download the latest published Windows installer from the official
[Highlander Releases page](https://github.com/anjilacarson-cyber/Highlander/releases/latest).
The direct installer download is
[Highlander-Setup.exe](https://github.com/anjilacarson-cyber/Highlander/releases/latest/download/Highlander-Setup.exe).

The desktop app checks GitHub Releases for newer versions at startup and
also provides a **Check for Updates** button. When an update is available,
it opens the official release page so you can review and install it.

## Current status

Integration build — testing and verification are still required. This is not a verified production release.

## Features

- Desktop interface built with PySide6.
- Gemini-powered code generation.
- Visible code typing in VS Code.
- Configurable typing speed.
- Pause, resume and stop controls for VS Code coding sessions.
- Bounded coding sessions.
- Separate Spreadsheet Mode for `.xlsx` workbooks.
- Create new workbooks or edit existing workbooks.
- Add data, formulas, formatting, filters, tables, charts and data validation.
- Back up existing workbooks before applying changes.
- Secure API key storage through Windows Credential Manager.

## Requirements

- Windows 10 or Windows 11, 64-bit.
- Python 3.12 or later.
- Visual Studio Code installed separately for Coding Mode.
- A Google Gemini API key.

## Build from source

1. Install Python.
2. Clone this repository.
3. Create and activate a virtual environment.
4. Install dependencies:

   `pip install -r requirements.txt`

5. Start Highlander:

   `python -m app.main`

## Spreadsheet Mode notes

- Spreadsheet Mode currently supports `.xlsx` files.
- It edits workbook files directly; Microsoft Excel does not need to be installed for the edits.
- Formulas are saved as formulas. Excel or another compatible spreadsheet application calculates them when the workbook is opened.
- Existing workbooks are copied into a `.highlander_backups` folder before changes are saved.
- Review AI-generated workbook changes before using the workbook for important work.

## Safety and limitations

- Supervise the visible desktop session while Coding Mode is running.
- Save your work before starting a coding session.
- Test using a disposable project and workbook first.
- Highlander does not execute generated programs or terminal commands.
- Generated code and spreadsheet changes must be reviewed by the user.
- The coding loop is bounded and does not guarantee project completion.
- Initial visible typing supports ASCII characters only.
- Spreadsheet Mode does not currently support `.xls`, `.xlsm`, macros or live Excel automation.

## Windows installer

Windows installers are published through the GitHub Actions release workflow when a version tag such as `v1.0.1` is pushed. See the [latest release](https://github.com/anjilacarson-cyber/Highlander/releases/latest).

## License

See [LICENSE](LICENSE).
