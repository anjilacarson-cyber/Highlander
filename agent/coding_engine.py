import json
from pathlib import Path

from google import genai
from agent.gemini_client import get_api_key, get_model

IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", "dist", "build", ".highlander_backups"
}
MAX_FILES = 40
MAX_FILE_SIZE = 40000
MAX_CONTEXT_SIZE = 160000
MAX_OUTPUT_FILES = 12


def read_project(project_path):
    root = Path(project_path).resolve()
    if not root.is_dir():
        raise ValueError("The selected project folder is invalid.")

    files = []
    total_size = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root)
        if any(part in IGNORED_DIRS for part in relative.parts):
            continue
        if any(part.startswith(".") for part in relative.parts):
            continue
        if path.suffix.lower() in {
            ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf",
            ".exe", ".dll", ".zip", ".pyc", ".mp4", ".mp3",
            ".sqlite", ".db", ".pyd", ".so"
        }:
            continue
        try:
            size = path.stat().st_size
            if size > MAX_FILE_SIZE or total_size + size > MAX_CONTEXT_SIZE:
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            files.append({"path": relative.as_posix(), "content": content})
            total_size += size
            if len(files) >= MAX_FILES:
                break
        except OSError:
            continue
    return files


def generate_changes(project_path, instruction, iteration=1, previous_summary=""):
    api_key = get_api_key()
    if not api_key:
        raise ValueError("Gemini API key has not been configured.")
    instruction = instruction.strip()
    if not instruction:
        raise ValueError("Enter an instruction first.")

    project_files = read_project(project_path)
    project_context = json.dumps(project_files, ensure_ascii=False)

    prompt = f"""
You are Highlander, an AI software development agent working in an existing project.
The user's overall instruction is:
{instruction}

This is autonomous coding iteration {iteration}.
Previous iteration summary:
{previous_summary or "This is the first iteration."}

Current project files (the latest saved state):
{project_context}

Work on the next useful, incomplete part of the user's overall instruction.
Make coherent, incremental progress. Do not repeat completed work.
If the full instruction is already fulfilled, return an empty changes array and explain that it is complete.
Return complete file contents for every changed file. Preserve existing functionality.
Use only relative paths inside the selected project. Never delete files.
Do not create or modify credentials, API keys, passwords, or secrets.
Do not run commands, execute programs, install packages, or claim tests were run.
Do not modify .git, virtual environments, node_modules, build output, hidden folders,
or .highlander_backups.
Limit this iteration to {MAX_OUTPUT_FILES} files. Keep each file below 1 MB.
Return ONLY valid JSON:
{{
  "summary": "What this iteration changes and what remains",
  "changes": [
    {{"path": "relative/file.ext", "content": "complete file contents"}}
  ]
}}
If no safe useful change remains, return an empty changes array.
"""
    with genai.Client(api_key=api_key) as client:
        response = client.models.generate_content(
            model=get_model(),
            contents=prompt
        )
    if not response.text:
        raise RuntimeError("Gemini returned an empty coding response.")

    raw = response.text.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1]
        raw = raw.rsplit("```", 1)[0].strip()
    try:
        result = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gemini returned invalid JSON. Try the instruction again.") from exc

    if not isinstance(result, dict) or not isinstance(result.get("changes", []), list):
        raise RuntimeError("Gemini returned an unexpected coding response.")

    changes = result.get("changes", [])
    if len(changes) > MAX_OUTPUT_FILES:
        raise RuntimeError("Gemini proposed too many files in one iteration.")

    root = Path(project_path).resolve()
    validated = []
    seen = set()
    for change in changes:
        if not isinstance(change, dict):
            raise RuntimeError("Invalid file change returned by Gemini.")
        rel_text = change.get("path")
        content = change.get("content")
        if not isinstance(rel_text, str) or not isinstance(content, str):
            raise RuntimeError("A proposed file is missing its path or content.")
        relative = Path(rel_text)
        if not relative.parts or relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError("Gemini proposed an unsafe file path.")
        if any(part.startswith(".") or part in IGNORED_DIRS for part in relative.parts):
            raise RuntimeError("Gemini proposed a protected or hidden path.")
        destination = (root / relative).resolve()
        if not destination.is_relative_to(root):
            raise RuntimeError("A proposed path escapes the selected project.")
        if destination.exists() and (destination.is_dir() or destination.is_symlink()):
            raise RuntimeError("A proposed path is not a regular file.")
        if len(content) > 1_000_000:
            raise RuntimeError("A proposed file is larger than 1 MB.")
        key = relative.as_posix().lower()
        if key in seen:
            raise RuntimeError("Gemini proposed the same file more than once.")
        seen.add(key)
        current = ""
        if destination.is_file():
            current = destination.read_text(encoding="utf-8", errors="replace")
        if current != content:
            validated.append({"path": relative.as_posix(), "content": content})

    return {
        "summary": str(result.get("summary", "Coding iteration completed.")),
        "changes": validated
    }
