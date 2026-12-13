import json
import os
import subprocess
import sys
from pathlib import Path

BLOCKING_PROCS = ("vodka.exe", "vodka-launcher.exe", "larp.exe", "larp-launcher.exe", "FrameWarpPresenter.exe")
ADDON_ENABLED = "FrameWarp.addon64"
ADDON_DISABLED = "FrameWarp.addon64.disabled"


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


CONFIG_FILE = _app_dir() / "reflex2_config.json"


def _load_saved_dir() -> Path | None:
    try:
        if CONFIG_FILE.exists():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            p = Path(data.get("game_dir", ""))
            if p.is_dir():
                return p
    except Exception:
        pass
    return None


def save_game_dir(folder: str | Path) -> None:
    p = Path(folder)
    CONFIG_FILE.write_text(json.dumps({"game_dir": str(p)}, indent=2), encoding="utf-8")


def _has_framewarp(folder: Path) -> bool:
    return (folder / ADDON_ENABLED).exists() or (folder / ADDON_DISABLED).exists()


def find_game_dir() -> Path | None:
    saved = _load_saved_dir()
    if saved and _has_framewarp(saved):
        return saved

    candidates = [
        Path(r"C:\vodka-win64"),
        Path(r"D:\vodka-win64"),
        Path(r"E:\vodka-win64"),
        Path(r"C:\larp"),
        Path(r"D:\larp"),
        Path(r"C:\larp-win64"),
        Path(r"D:\larp-win64"),
        Path.home() / "Desktop" / "vodka-win64",
        Path.home() / "Desktop" / "larp",
        _app_dir(),
        _app_dir().parent,
    ]
    for c in candidates:
        try:
            if c.is_dir() and _has_framewarp(c):
                return c
        except OSError:
            pass
    return None


def get_running_blocking_processes() -> list[str]:
    running = []
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

    for proc in BLOCKING_PROCS:
        res = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {proc}", "/NH"],
            capture_output=True,
            text=True,
            startupinfo=startupinfo,
        )
        if proc.lower() in res.stdout.lower():
            running.append(proc)
    return running


def is_reflex2_enabled() -> bool:
    gdir = find_game_dir()
    if not gdir:
        return False
    return (gdir / ADDON_ENABLED).exists()


def _check_config_warnings(gdir: Path) -> str:
    notes = []
    try:
        reshade_ini = gdir / "ReShade.ini"
        if reshade_ini.exists():
            txt = reshade_ini.read_text(encoding="utf-8", errors="ignore")
            if "ShowFPS=0" in txt:
                notes.append("Note: Keep ShowFPS=1 in ReShade.ini to prevent black screens.")
    except OSError:
        pass

    try:
        appdata = Path(os.environ.get("APPDATA", ""))
        for app_id in ("app.skuza.vodka", "app.skuza.larp"):
            settings_ini = appdata / app_id / "data" / "7952987A" / "settings.ini"
            if settings_ini.exists():
                txt = settings_ini.read_text(encoding="utf-8", errors="ignore").lower()
                if "frame_generator = xess" in txt or "frame_generator=xess" in txt:
                    notes.append(f"Note: Switch {app_id} settings.ini from XeSS to DLSS/FSR/Off.")
    except OSError:
        pass
    return (" " + " ".join(notes)) if notes else ""


def set_reflex2_enabled(enable: bool, game_dir: str | Path | None = None) -> tuple[bool, str]:
    active = get_running_blocking_processes()
    if active:
        return False, f"Close {', '.join(active)} before toggling Reflex 2."

    gdir = Path(game_dir) if game_dir else find_game_dir()
    if not gdir or not _has_framewarp(gdir):
        return False, "NEED_DIR"

    enabled_path = gdir / ADDON_ENABLED
    disabled_path = gdir / ADDON_DISABLED

    try:
        if enable:
            if enabled_path.exists():
                return True, "Reflex 2 enabled." + _check_config_warnings(gdir)
            if not disabled_path.exists():
                return False, f"FrameWarp addon not found in {gdir}"
            os.replace(disabled_path, enabled_path)
            return True, "Reflex 2 enabled." + _check_config_warnings(gdir)
        else:
            if disabled_path.exists() and not enabled_path.exists():
                return True, "Reflex 2 disabled."
            if not enabled_path.exists():
                return False, f"FrameWarp addon not found in {gdir}"
            os.replace(enabled_path, disabled_path)
            return True, "Reflex 2 disabled."
    except OSError as exc:
        return False, f"Failed to toggle Reflex 2: {exc}"