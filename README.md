# Highlander

Highlander is a Windows desktop AI coding assistant that uses Google Gemini to generate code changes and type them visibly into Visual Studio Code.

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
- Pause, resume and stop controls.
- Bounded coding sessions.
- Secure API key storage through Windows Credential Manager.

## Requirements

- Windows 10 or Windows 11, 64-bit.
- Visual Studio Code installed separately.
- A Google Gemini API key.

## Build from source

1. Install Python 3.12.
2. Clone this repository.
3. Create and activate a virtual environment.
4. Install dependencies:

   `pip install -r requirements.txt`

5. Start Highlander:

   `python -m app.main`

## Safety and limitations

- Supervise the visible desktop session while Highlander is running.
- Save your work before starting a session.
- Test using a disposable project first.
- Highlander types generated code into VS Code and saves the file.
- It does not execute generated programs or terminal commands.
- Generated changes must be reviewed and tested by the user.
- The coding loop is bounded and does not guarantee project completion.
- Initial visible typing supports ASCII characters only.

## Windows installer

Windows installers are published through the GitHub Actions release workflow when a version tag such as `v1.0.1` is pushed. See the [latest release](https://github.com/anjilacarson-cyber/Highlander/releases/latest).

## License

See [LICENSE](LICENSE).
