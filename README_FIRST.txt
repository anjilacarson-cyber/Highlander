HIGHLANDER CONTINUOUS CODING — INTEGRATION BUILD

IMPORTANT
- This is an integration build, not a verified production release.
- Test on a disposable project first.
- Save all open VS Code work before starting.
- Highlander types generated text into the VS Code editor and saves with Ctrl+S.
- It does NOT execute generated programs or terminal commands.
- VS Code must be installed separately.
- Only use the app while you can supervise the visible desktop session.

INSTALL / RUN FROM YOUR EXISTING PROJECT
1. Back up your current Highlander folder.
2. Extract this archive.
3. Copy the folders app, agent, integrations, scripts, installer and requirements.txt
   into C:\Users\USER\Documents\highlander, replacing the matching files.
4. Keep your existing .venv and your Gemini key in Windows Credential Manager.
5. Open VS Code at the Highlander folder and activate .venv.
6. Run:
   python -m pip install -r requirements.txt
   python -m py_compile .\app\main_window.py .\agent\coding_engine.py .\integrations\vscode_typing.py
   python -m app.main

FIRST TEST
- Select a disposable test folder, not an important project.
- Use a short instruction and a low typing pace (e.g. 2–4 characters/sec).
- Click START.
- Keep the VS Code target file visible. If you switch away, typing waits until the correct editor is active.
- PAUSE/RESUME/STOP are available in Highlander.
- The session limit is a maximum run time; it does not guarantee the AI needs that entire time.
- The agent stops when Gemini returns no further changes or after 60 iterations.

BUILD
1. Run scripts\build_windows.ps1 from PowerShell.
2. Install Inno Setup separately.
3. Open installer\Highlander.iss in Inno Setup Compiler and compile.
4. Installer output is release\Highlander-Setup.exe.

LIMITATIONS TO VERIFY
- Initial visible typing supports ASCII characters only. Unicode content is rejected rather than typed incorrectly.
- VS Code title/focus detection depends on the standard Windows VS Code window title.
- This version uses a bounded AI loop; it does not guarantee a project will be completed autonomously.
- Review generated changes and test the project yourself after the session.
