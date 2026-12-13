import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

BLOCKING_PROCS = ("vodka.exe", "vodka-launcher.exe", "larp.exe", "larp-launcher.exe", "FrameWarpPresenter.exe")
ADDON_ENABLED = "FrameWarp.addon64"
ADDON_DISABLED = "FrameWarp.addon64.disabled"
LATEWARP_DLL = "nvngx_latewarp.dll"
XPAR_ENGINE_VAL = 1
LATEWARP_ENGINE_VAL = 0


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


def _read_warp_engine(gdir: Path) -> int:
    ini = gdir / "ReShade.ini"
    try:
        if ini.exists():
            m = re.search(r"(?m)^\s*WarpEngine\s*=\s*(\d+)", ini.read_text(encoding="utf-8", errors="ignore"))
            if m:
                return int(m.group(1))
    except OSError:
        pass
    return XPAR_ENGINE_VAL


def _set_warp_engine(gdir: Path, val: int) -> None:
    ini = gdir / "ReShade.ini"
    if not ini.exists():
        return
    txt = ini.read_text(encoding="utf-8", errors="ignore")
    if re.search(r"(?m)^\s*WarpEngine\s*=", txt):
        txt = re.sub(r"(?m)^(\s*WarpEngine\s*=).*$", rf"\g<1>{val}", txt)
    elif "[FrameWarp]" in txt:
        txt = txt.replace("[FrameWarp]", f"[FrameWarp]\nWarpEngine={val}", 1)
    else:
        txt += f"\n[FrameWarp]\nWarpEngine={val}\n"
    ini.write_text(txt, encoding="utf-8")


def has_latewarp_dll(gdir: Path | None = None) -> Path | None:
    d = gdir or find_game_dir()
    search = []
    if d:
        search.extend([d / LATEWARP_DLL, d / "FrameWarp" / LATEWARP_DLL])
    search.extend([_app_dir() / LATEWARP_DLL, _app_dir() / "reflex2" / LATEWARP_DLL])
    for p in search:
        try:
            if p.is_file():
                return p
        except OSError:
            pass
    return None


def install_latewarp_dll(src_dll: str | Path, gdir: Path) -> tuple[bool, str]:
    src = Path(src_dll)
    if not src.is_file() or src.name.lower() != LATEWARP_DLL:
        return False, f"Please select a valid {LATEWARP_DLL} file."
    try:
        shutil.copy2(src, gdir / LATEWARP_DLL)
        fw_dir = gdir / "FrameWarp"
        if fw_dir.is_dir():
            shutil.copy2(src, fw_dir / LATEWARP_DLL)
        return True, "Installed nvngx_latewarp.dll."
    except OSError as exc:
        return False, f"Failed to copy {LATEWARP_DLL}: {exc}"


def get_active_mode() -> str:
    gdir = find_game_dir()
    if not gdir or not (gdir / ADDON_ENABLED).exists():
        return "none"
    if _read_warp_engine(gdir) == LATEWARP_ENGINE_VAL and has_latewarp_dll(gdir) is not None:
        return "latewarp"
    return "xpar"


def is_reflex2_enabled() -> bool:
    return get_active_mode() != "none"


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


def set_mode(mode: str, game_dir: str | Path | None = None, dll_path: str | Path | None = None) -> tuple[bool, str]:
    active = get_running_blocking_processes()
    if active:
        return False, f"Close {', '.join(active)} before changing FrameWarp / Reflex 2."

    gdir = Path(game_dir) if game_dir else find_game_dir()
    if not gdir or not _has_framewarp(gdir):
        return False, "NEED_DIR"

    enabled_path = gdir / ADDON_ENABLED
    disabled_path = gdir / ADDON_DISABLED

    try:
        if mode == "none":
            if enabled_path.exists():
                os.replace(enabled_path, disabled_path)
            return True, "FrameWarp / Reflex 2 disabled."

        if mode == "latewarp":
            if dll_path:
                ok_cp, msg_cp = install_latewarp_dll(dll_path, gdir)
                if not ok_cp:
                    return False, msg_cp
            existing_dll = has_latewarp_dll(gdir)
            if existing_dll is None:
                return False, "NEED_LATEWARP_DLL"
            # Ensure DLL exists in both root and FrameWarp\ subfolder
            if not (gdir / LATEWARP_DLL).exists():
                shutil.copy2(existing_dll, gdir / LATEWARP_DLL)
            if (gdir / "FrameWarp").is_dir() and not (gdir / "FrameWarp" / LATEWARP_DLL).exists():
                shutil.copy2(existing_dll, gdir / "FrameWarp" / LATEWARP_DLL)

            _set_warp_engine(gdir, LATEWARP_ENGINE_VAL)
            if disabled_path.exists() and not enabled_path.exists():
                os.replace(disabled_path, enabled_path)
            return True, "NVIDIA Reflex 2 (Latewarp) enabled." + _check_config_warnings(gdir)

        if mode == "xpar":
            _set_warp_engine(gdir, XPAR_ENGINE_VAL)
            if disabled_path.exists() and not enabled_path.exists():
                os.replace(disabled_path, enabled_path)
            return True, "Reflex 2-style FrameWarp (XPAR) enabled." + _check_config_warnings(gdir)

        return False, f"Unknown mode: {mode}"
    except OSError as exc:
        return False, f"Failed to update FrameWarp: {exc}"


def set_reflex2_enabled(enable: bool, game_dir: str | Path | None = None) -> tuple[bool, str]:
    return set_mode("xpar" if enable else "none", game_dir=game_dir)