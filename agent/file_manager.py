import shutil
import time
from pathlib import Path

IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", "dist", "build", ".highlander_backups"
}


def validate_path(project_root, relative_path):
    root = Path(project_root).resolve()
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Unsafe project-relative path.")
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or target == root:
        raise ValueError("File path is outside the project folder.")
    if any(part in IGNORED_DIRS or part.startswith(".") for part in relative.parts):
        raise ValueError("This project path is protected.")
    if target.is_symlink():
        raise ValueError("Symbolic links cannot be edited.")
    return target


def backup_file(project_root, target):
    root = Path(project_root).resolve()
    target = Path(target).resolve()
    if not target.exists():
        return None
    relative = target.relative_to(root)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = root / ".highlander_backups" / stamp / relative
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(target, backup)
    return backup
