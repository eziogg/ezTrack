import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

GITHUB_LATEST_API = "https://api.github.com/repos/eziogg/ezTrack/releases/latest"
GITHUB_RELEASES_URL = "https://github.com/eziogg/ezTrack/releases"


def _parse_ver(text: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(text or ""))]
    return tuple(nums) if nums else (0,)


def _is_newer(remote_tag: str, current_ver: str) -> bool:
    r = _parse_ver(remote_tag)
    c = _parse_ver(current_ver)
    n = max(len(r), len(c))
    return r + (0,) * (n - len(r)) > c + (0,) * (n - len(c))


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _fetch_latest_release() -> dict | None:
    req = urllib.request.Request(
        GITHUB_LATEST_API,
        headers={
            "User-Agent": "ezTrack-AutoUpdater",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _pick_zip_asset(release_data: dict) -> tuple[str | None, str | None]:
    for asset in release_data.get("assets", []):
        name = asset.get("name", "")
        if name.lower().endswith(".zip"):
            return asset.get("browser_download_url"), name
    return None, None


def _download_and_apply(root, url: str, asset_name: str, remote_tag: str, status_label=None) -> None:
    from tkinter import messagebox

    if status_label is not None:
        try:
            status_label.configure(text=f"Downloading {remote_tag}...", text_color="#60a5fa")
        except Exception:
            pass

    def _worker():
        try:
            tmp_dir = Path(tempfile.mkdtemp(prefix="eztrack_upd_"))
            zip_path = tmp_dir / (asset_name or "ezTrack_update.zip")
            req = urllib.request.Request(url, headers={"User-Agent": "ezTrack-AutoUpdater"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as f:
                shutil.copyfileobj(resp, f)

            extract_dir = tmp_dir / "extracted"
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            src_root = None
            for exe in extract_dir.rglob("ezTrack.exe"):
                src_root = exe.parent
                break

            if src_root is None:
                root.after(
                    0,
                    lambda: (
                        messagebox.showinfo(
                            "Update Downloaded",
                            f"Downloaded {remote_tag}, but could not locate ezTrack.exe inside the archive. Opening Releases page.",
                        ),
                        webbrowser.open(GITHUB_RELEASES_URL),
                    ),
                )
                return

            app_dir = _app_dir()
            if not getattr(sys, "frozen", False):
                root.after(
                    0,
                    lambda: (
                        messagebox.showinfo(
                            "Update Ready",
                            f"Downloaded {remote_tag} to:\n{src_root}\n\nRunning from Python source, so auto-overwrite was skipped.",
                        ),
                        os.startfile(str(src_root)),
                    ),
                )
                return

            bat_path = tmp_dir / "apply_update.bat"
            pid = os.getpid()
            bat_code = f"""@echo off
setlocal
title Updating ezTrack to {remote_tag}...
echo Applying ezTrack update ({remote_tag})...
:WAIT_EXIT
tasklist /FI "PID eq {pid}" /NH | find "{pid}" >nul
if not errorlevel 1 (
    timeout /t 1 /nobreak >nul
    goto WAIT_EXIT
)

set "SRC={src_root}"
set "DST={app_dir}"

if exist "%DST%\\ezTrack_settings.json" copy /y "%DST%\\ezTrack_settings.json" "%TEMP%\\ezTrack_settings.json.upd" >nul
if exist "%DST%\\reflex2_config.json" copy /y "%DST%\\reflex2_config.json" "%TEMP%\\reflex2_config.json.upd" >nul
if exist "%SRC%\\_internal" if exist "%DST%\\_internal" rmdir /s /q "%DST%\\_internal" >nul 2>&1

xcopy /E /I /Y /Q "%SRC%\\*" "%DST%\\" >nul

if exist "%TEMP%\\ezTrack_settings.json.upd" move /y "%TEMP%\\ezTrack_settings.json.upd" "%DST%\\ezTrack_settings.json" >nul
if exist "%TEMP%\\reflex2_config.json.upd" move /y "%TEMP%\\reflex2_config.json.upd" "%DST%\\reflex2_config.json" >nul

start "" "%DST%\\ezTrack.exe"
rmdir /s /q "{tmp_dir}" >nul 2>&1
exit /b 0
"""
            bat_path.write_text(bat_code, encoding="utf-8")

            def _launch_updater_and_quit():
                subprocess.Popen(
                    ["cmd", "/c", str(bat_path)],
                    creationflags=subprocess.CREATE_NEW_CONSOLE,
                    close_fds=True,
                )
                try:
                    root.destroy()
                finally:
                    os._exit(0)

            root.after(0, _launch_updater_and_quit)
        except Exception as exc:
            root.after(
                0,
                lambda e=str(exc): messagebox.showerror(
                    "Update Failed",
                    f"Could not download/install the update:\n{e}\n\nOpening GitHub Releases page instead.",
                )
                or webbrowser.open(GITHUB_RELEASES_URL),
            )

    threading.Thread(target=_worker, daemon=True).start()


def check_for_updates_async(root, current_ver: str = "1.1", status_label=None) -> None:
    def _set_lbl(text: str, color: str, on_click=None):
        if status_label is None:
            return
        try:
            status_label.configure(text=text, text_color=color)
            if on_click is not None:
                status_label.configure(cursor="hand2")
                status_label.bind("<Button-1>", lambda _e: on_click())
        except Exception:
            pass

    def _worker():
        try:
            data = _fetch_latest_release()
            if not data:
                root.after(0, lambda: _set_lbl(f"Latest version (v{current_ver} Beta)", "#4ade80"))
                return

            tag = data.get("tag_name") or data.get("name") or ""
            if not tag or not _is_newer(tag, current_ver):
                root.after(0, lambda: _set_lbl(f"Latest version (v{current_ver} Beta)", "#4ade80"))
                return

            zip_url, asset_name = _pick_zip_asset(data)
            html_url = data.get("html_url") or GITHUB_RELEASES_URL
            body = (data.get("body") or "").strip()
            if len(body) > 260:
                body = body[:260].rstrip() + "..."

            def _prompt():
                from tkinter import messagebox

                notes_part = f"\n\nNotes:\n{body}" if body else ""
                ans = messagebox.askyesno(
                    "ezTrack Update Available",
                    f"New version {tag} is already out!\n\nCurrent: v{current_ver} Beta\nLatest:  {tag}{notes_part}\n\nDo you want to update now?",
                )
                if ans:
                    if zip_url:
                        _download_and_apply(root, zip_url, asset_name, tag, status_label=status_label)
                    else:
                        webbrowser.open(html_url)

            root.after(
                0,
                lambda: (
                    _set_lbl(f"New update {tag} out! (Click)", "#fbbf24", on_click=_prompt),
                    _prompt(),
                ),
            )
        except Exception:
            root.after(0, lambda: _set_lbl("Update check offline", "#6b7280"))

    threading.Thread(target=_worker, daemon=True).start()