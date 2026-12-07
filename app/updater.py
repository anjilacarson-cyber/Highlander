import json
import re
import urllib.error
import urllib.request

from PySide6.QtCore import QThread, Signal

from app.version import APP_VERSION, GITHUB_OWNER, GITHUB_REPOSITORY


def version_tuple(value):
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", str(value))
    if not match:
        return (0, 0, 0)
    return tuple(int(part) for part in match.groups())


class UpdateChecker(QThread):
    update_available = Signal(str, str)
    up_to_date = Signal(str)
    check_failed = Signal(str)

    def run(self):
        url = (
            f"https://api.github.com/repos/{GITHUB_OWNER}/"
            f"{GITHUB_REPOSITORY}/releases/latest"
        )
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "Highlander-Updater"
            }
        )

        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                release = json.loads(response.read().decode("utf-8"))

            tag = str(release.get("tag_name", "")).strip()
            latest = tag[1:] if tag.lower().startswith("v") else tag
            release_url = release.get("html_url", "")

            if not latest or not release_url:
                raise RuntimeError("The latest GitHub release has incomplete version information.")

            if version_tuple(latest) > version_tuple(APP_VERSION):
                self.update_available.emit(latest, release_url)
            else:
                self.up_to_date.emit(APP_VERSION)

        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self.check_failed.emit("No public GitHub release has been published yet.")
            else:
                self.check_failed.emit(f"GitHub returned HTTP {exc.code}.")
        except Exception as exc:
            self.check_failed.emit(str(exc))
