"""Open publisher lookups in a disposable, operator-controlled Chrome window."""

import os
import subprocess
import tempfile
from pathlib import Path
from threading import Thread


def batch_urls(evaluations):
    return tuple(dict.fromkeys(row.lookup_url for row in evaluations if row.portal_in_batch and row.lookup_url))


def open_official_portals(directory: Path, urls):
    chrome = next((path for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
                   if (base := os.environ.get(key))
                   and (path := Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe").is_file()), None)
    if chrome is None:
        return {"opened": 0, "detail": "Chrome is unavailable. Open the individual portal links below."}
    profile = tempfile.TemporaryDirectory(prefix="official-portals-", dir=directory, ignore_cleanup_errors=True)
    # Chrome uses Windows settings and the disposable profile. Keep worker credentials out of its environment.
    environment = {key: value for key, value in os.environ.items() if key.upper() in {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA",
        "USERPROFILE", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "PATH", "PATHEXT",
    }}
    try:
        browser = subprocess.Popen([str(chrome), "--incognito", "--new-window", "--no-first-run",
                                    "--no-default-browser-check", f"--user-data-dir={profile.name}", *urls],
                                   env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
    except OSError:
        profile.cleanup()
        return {"opened": 0, "detail": "Chrome could not start. Open the individual portal links below."}

    def clean_after_close():
        browser.wait()
        profile.cleanup()

    Thread(target=clean_after_close, daemon=True).start()
    return {"opened": len(urls)}
