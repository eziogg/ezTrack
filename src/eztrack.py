import ctypes
from ctypes import wintypes
import json
import math
import mmap
import os
import sys
import threading
import time
import tkinter as tk
import cv2
import numpy as np
import mediapipe as mp
import customtkinter as ctk
from PIL import Image
import reflex2_toggle
import ez_updater

BaseOptions = mp.tasks.BaseOptions
FaceLandmarker = mp.tasks.vision.FaceLandmarker
FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
VisionRunningMode = mp.tasks.vision.RunningMode

C_BG        = "#191918"
C_CARD      = "#22211F"
C_ELEVATED  = "#2B2A27"
C_BORDER    = "#363430"
C_BORDER_HI = "#4A4640"
C_ACCENT    = "#D97757"
C_ACCENT_HI = "#E68A6B"
C_TEXT      = "#F4F1EA"
C_MUTED     = "#A8A298"
C_TRACK_OFF = "#3A3834"
C_DANGER    = "#C94A4A"
C_DANGER_HI = "#DC5C5C"

APP_VERSION = "v1.1 Beta"

def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def resource_path(name):
    base = getattr(sys, "_MEIPASS", app_dir())
    p = os.path.join(base, name)
    return p if os.path.exists(p) else os.path.join(app_dir(), name)

SETTINGS_PATH = os.path.join(app_dir(), "eztrack_settings.json")

TH32CS_SNAPPROCESS = 0x00000002
class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(wintypes.ULONG)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]

_k32 = ctypes.windll.kernel32
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]

def is_game_running():
    targets = {"vodka.exe", "larp.exe", "game_scarlett_master.exe"}
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == wintypes.HANDLE(-1).value:
        return False
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if pe.szExeFile.lower() in targets:
                return True
            ok = _k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        _k32.CloseHandle(snap)
    return False

class FTData(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("DataID", ctypes.c_uint32),
        ("CamWidth", ctypes.c_int32),
        ("CamHeight", ctypes.c_int32),
        ("Yaw", ctypes.c_float),
        ("Pitch", ctypes.c_float),
        ("Roll", ctypes.c_float),
        ("X", ctypes.c_float),
        ("Y", ctypes.c_float),
        ("Z", ctypes.c_float),
        ("RawYaw", ctypes.c_float),
        ("RawPitch", ctypes.c_float),
        ("RawRoll", ctypes.c_float),
        ("RawX", ctypes.c_float),
        ("RawY", ctypes.c_float),
        ("RawZ", ctypes.c_float),
        ("X1", ctypes.c_float), ("Y1", ctypes.c_float),
        ("X2", ctypes.c_float), ("Y2", ctypes.c_float),
        ("X3", ctypes.c_float), ("Y3", ctypes.c_float),
        ("X4", ctypes.c_float), ("Y4", ctypes.c_float),
    ]

class OneEuro:
    def __init__(self, min_cutoff=3.8, beta=0.30, d_cutoff=1.5):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.x_prev = None
        self.dx_prev = 0.0
        self.t_prev = None

    def reset(self):
        self.x_prev = None
        self.dx_prev = 0.0
        self.t_prev = None

    @staticmethod
    def _alpha(cutoff, dt):
        r = 2.0 * math.pi * cutoff * dt
        return r / (r + 1.0)

    def filter(self, x, t, min_cutoff):
        if self.t_prev is None:
            self.t_prev = t
            self.x_prev = x
            return x
        dt = min(max(t - self.t_prev, 1e-4), 0.1)
        self.t_prev = t
        dx = (x - self.x_prev) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self.dx_prev
        cutoff = max(0.3, min_cutoff) + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1.0 - a) * self.x_prev
        self.x_prev = x_hat
        self.dx_prev = dx_hat
        return x_hat

def soft_deadzone(v, dz):
    av = abs(v)
    if av <= dz:
        return 0.0
    excess = av - dz
    if excess < dz:
        mag = (excess * excess) / (2.0 * dz)
    else:
        mag = excess - 0.5 * dz
    return math.copysign(mag, v)

def snap_axes_delta(dy, dp, vy, vp):
    ay, ap = abs(vy), abs(vp)
    if ay > math.radians(3.0):
        ratio = ap / ay
        if ratio < 0.40:
            w = (ratio / 0.40) ** 2
            dp *= w
    if ap > math.radians(3.0):
        ratio = ay / ap
        if ratio < 0.28:
            w = (ratio / 0.28) ** 2
            dy *= w
    return dy, dp

DEFAULT_CFG = {
    "cfg_version": "1.0-beta",
    "camera_index": 0,
    "track_mode": "Stay On Target",
    "head_and_eye": True,
    "edge_turn": True,
    "angle_snap": True,
    "low_light_boost": True,
    "exposure_lock": False,
    "auto_wake": False,
    "head_gain": 1.35,
    "head_smooth": 28.0,
    "eye_gain": 25.0,
    "eye_smooth": 55.0,
    "edge_speed": 45.0,
    "edge_zone_deg": 17.0,
    "invert_yaw": False,
    "invert_pitch": False,
    "show_preview": True,
    "calib_scale": [1.0, 1.0],
}

def load_cfg():
    cfg = DEFAULT_CFG.copy()
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for k in DEFAULT_CFG:
                    if k in loaded and k != "cfg_version":
                        cfg[k] = loaded[k]
        except Exception:
            pass
    return cfg

def save_cfg(cfg):
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass

def compute_eye_2d(lms, w_img, h_img):
    aspect_img = float(h_img) / max(float(w_img), 1.0)

    def one_eye(l_idx, r_idx, t_idx, b_idx, iris_idx):
        pl, pr = lms[l_idx], lms[r_idx]
        pt, pb = lms[t_idx], lms[b_idx]
        pi     = lms[iris_idx]

        ew = math.hypot(pr.x - pl.x, (pr.y - pl.y) * aspect_img)
        eh = math.hypot(pb.x - pt.x, (pb.y - pt.y) * aspect_img)
        if ew < 0.008 or (eh / ew) < 0.07:
            return None

        cx = 0.5 * (pl.x + pr.x)
        cy = 0.5 * (pl.y + pr.y)
        gx = (pi.x - cx) / ew
        gy = ((pi.y - cy) * aspect_img) / ew
        return np.array([gx, gy], dtype=np.float64)

    v_l = one_eye(33, 133, 159, 145, 468)
    v_r = one_eye(362, 263, 386, 374, 473)
    if v_l is not None and v_r is not None:
        return 0.5 * (v_l + v_r)
    return v_l if v_l is not None else v_r

class HelpTipManager:
    def __init__(self, root):
        self.root = root
        self.win = None
        self.after_id = None

    def hide(self, *_):
        if self.after_id is not None:
            try:
                self.root.after_cancel(self.after_id)
            except Exception:
                pass
            self.after_id = None
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None

    def schedule(self, widget, title, body):
        self.hide()
        self.after_id = self.root.after(140, lambda: self.show(widget, title, body))

    def show(self, widget, title, body):
        self.hide()
        try:
            wx = widget.winfo_rootx() + 26
            wy = widget.winfo_rooty() - 6
        except Exception:
            return

        tw = tk.Toplevel(self.root)
        tw.overrideredirect(True)
        tw.attributes("-topmost", True)
        tw.configure(bg=C_ACCENT)

        inner = tk.Frame(tw, bg="#1C1B19", padx=11, pady=8)
        inner.pack(padx=1, pady=1)

        tk.Label(
            inner, text=title, bg="#1C1B19", fg=C_ACCENT_HI,
            font=("Segoe UI", 10, "bold"), anchor="w", justify="left"
        ).pack(fill="x", pady=(0, 3))
        tk.Label(
            inner, text=body, bg="#1C1B19", fg=C_TEXT,
            font=("Segoe UI", 9), wraplength=270, anchor="w", justify="left"
        ).pack(fill="x")

        tw.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        ww = tw.winfo_reqwidth()
        wh = tw.winfo_reqheight()
        if wx + ww > sw - 12:
            wx = max(12, widget.winfo_rootx() - ww - 8)
        if wy + wh > sh - 12:
            wy = max(12, sh - wh - 12)
        tw.geometry(f"+{wx}+{wy}")
        self.win = tw

class CalibrationWindow(ctk.CTkToplevel):
    def __init__(self, parent, on_complete):
        super().__init__(parent)
        self.app = parent
        self.on_complete = on_complete
        self.cancelled = False
        self.waiting_click = False
        self.capturing = False
        self.attributes("-fullscreen", True)
        self.attributes("-topmost", True)
        self.configure(fg_color=C_BG)

        self.canvas = ctk.CTkCanvas(self, bg=C_BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        self.bind("<Escape>", self.cancel)
        self.bind("<space>", self.on_trigger)
        self.bind("<Button-1>", self.on_trigger)
        self.canvas.bind("<Button-1>", self.on_trigger)

        self.step = 0
        self.samples = []
        self.cur_buf = []
        self.dot_id = None
        self.txt_id = None
        self.pts = [
            (0.50, 0.50, "Center"),
            (0.08, 0.09, "Top-Left"),
            (0.92, 0.09, "Top-Right"),
            (0.08, 0.91, "Bottom-Left"),
            (0.92, 0.91, "Bottom-Right"),
        ]
        self.after(60, lambda: (self.lift(), self.focus_force()))
        self.after(200, self.wait_for_face)

    def cancel(self, *_):
        self.cancelled = True
        self.destroy()

    def wait_for_face(self):
        if self.cancelled:
            return
        if self.app.status_text == "TRACKING":
            self.draw_step()
        else:
            self.canvas.delete("all")
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            self.canvas.create_text(
                sw // 2, sh // 2,
                text="Waiting for webcam & face detection...  [Esc = Cancel]",
                fill=C_TEXT, font=("Segoe UI", 22, "bold")
            )
            self.after(100, self.wait_for_face)

    def draw_step(self):
        if self.cancelled:
            return
        if self.step >= len(self.pts):
            self.destroy()
            self.on_complete(self.samples)
            return

        self.canvas.delete("all")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        rx, ry, name = self.pts[self.step]
        cx, cy = int(rx * sw), int(ry * sh)

        self.dot_id = self.canvas.create_oval(
            cx - 22, cy - 22, cx + 22, cy + 22,
            fill=C_ACCENT, outline=C_TEXT, width=3
        )
        self.txt_id = self.canvas.create_text(
            sw // 2, sh // 2 - 48,
            text=f"Look at the ORANGE circle ({name} {self.step + 1}/5), hold head still, and LEFT-CLICK or SPACE   [Esc = Cancel]",
            fill=C_TEXT, font=("Segoe UI", 20, "bold")
        )
        self.waiting_click = True
        self.capturing = False

    def on_trigger(self, *_):
        if self.cancelled or not self.waiting_click or self.capturing:
            return
        self.waiting_click = False
        self.capturing = True
        self.cur_buf = []
        if self.dot_id:
            self.canvas.itemconfig(self.dot_id, fill="#4ADE80")
        if self.txt_id:
            self.canvas.itemconfig(self.txt_id, text="Hold steady... capturing gaze samples...")
        self.after(30, self.sample_tick)

    def sample_tick(self):
        if self.cancelled:
            return
        vec = self.app.get_uncalib_eye()
        if vec is not None:
            self.cur_buf.append(vec)
        if len(self.cur_buf) < 10:
            self.after(33, self.sample_tick)
        else:
            self.samples.append(np.median(np.array(self.cur_buf), axis=0))
            self.step += 1
            self.capturing = False
            self.after(60, self.draw_step)

class EzTrackApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"ezTrack \u2014 Head & Eye Tracker ({APP_VERSION})")
        self.geometry("540x890")
        self.resizable(False, False)
        self.configure(fg_color=C_BG)

        self.cfg = load_cfg()
        self.running = False
        self.auto_started = False
        self.worker_thread = None
        self.stop_evt = threading.Event()
        self.recenter_evt = threading.Event()
        self.cam_settings_evt = threading.Event()
        self.lock = threading.Lock()
        self.latest_img = None
        self.status_text = "STANDBY"
        self.status_color = C_MUTED
        self.status_bg = C_ELEVATED
        self.status_border = C_BORDER_HI
        self.telemetry_text = "Head  +0.0\u00b0 / +0.0\u00b0   \u2022   Eye  +0.0\u00b0   \u2022   0.0 FPS"
        self.uncalib_eye_vec = None
        self.tips = HelpTipManager(self)

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(33, self.ui_tick)
        self.after(1500, self.auto_wake_checker)

    def get_uncalib_eye(self):
        with self.lock:
            return None if self.uncalib_eye_vec is None else np.copy(self.uncalib_eye_vec)

    def _qbtn(self, parent, title, desc):
        btn = ctk.CTkButton(
            parent, text="?", width=20, height=20, corner_radius=10,
            fg_color=C_ELEVATED, hover_color=C_ACCENT,
            border_width=1, border_color=C_BORDER_HI,
            text_color=C_MUTED, font=("Segoe UI", 11, "bold"),
            command=lambda: self.tips.show(btn, title, desc)
        )
        btn.bind("<Enter>", lambda _e: self.tips.schedule(btn, title, desc))
        btn.bind("<Leave>", self.tips.hide)
        return btn

    def _card(self, padx=16, pady=4):
        f = ctk.CTkFrame(
            self, fg_color=C_CARD,
            border_width=1, border_color=C_BORDER, corner_radius=12
        )
        f.pack(fill="x", padx=padx, pady=pady)
        return f

    def _build_ui(self):
        hdr = self._card(pady=(10, 4))
        left_h = ctk.CTkFrame(hdr, fg_color="transparent")
        left_h.pack(side="left", padx=14, pady=8)
        ctk.CTkLabel(left_h, text="\u2726", text_color=C_ACCENT, font=("Segoe UI", 20, "bold")).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(left_h, text="ezTrack", text_color=C_TEXT, font=("Segoe UI", 20, "bold")).pack(side="left")
        _upd_status_lbl = ctk.CTkLabel(left_h, text='Checking updates...', font=('Segoe UI', 11), text_color='#9ca3af')
        _upd_status_lbl.pack(side='left', padx=(8, 4))
        self.after(700, lambda: ez_updater.check_for_updates_async(self, '1.1', _upd_status_lbl))

        ver_pill = ctk.CTkFrame(left_h, fg_color=C_ELEVATED, border_width=1, border_color=C_BORDER_HI, corner_radius=8)
        ver_pill.pack(side="left", padx=(8, 0))
        ctk.CTkLabel(ver_pill, text=APP_VERSION, text_color=C_ACCENT_HI, font=("Segoe UI", 11, "bold")).pack(padx=8, pady=1)

        self.badge_pill = ctk.CTkFrame(hdr, fg_color=C_ELEVATED, border_width=1, border_color=C_BORDER_HI, corner_radius=999)
        self.badge_pill.pack(side="right", padx=14, pady=8)
        self.badge = ctk.CTkLabel(self.badge_pill, text="STANDBY", text_color=C_MUTED, font=("Segoe UI", 12, "bold"))
        self.badge.pack(padx=12, pady=3)

        prev_card = self._card(pady=4)
        prev_frame = ctk.CTkFrame(prev_card, fg_color="#121211", border_width=1, border_color=C_BORDER_HI, corner_radius=10)
        prev_frame.pack(pady=(9, 5))
        self.preview_lbl = ctk.CTkLabel(
            prev_frame, text="Camera Preview Off / Standby",
            width=252, height=189, text_color=C_MUTED, font=("Segoe UI", 12)
        )
        self.preview_lbl.pack(padx=2, pady=2)

        self.telem_lbl = ctk.CTkLabel(prev_card, text=self.telemetry_text, text_color=C_MUTED, font=("Consolas", 12))
        self.telem_lbl.pack(pady=(0, 8))

        ctrl = self._card(pady=4)
        top_row = ctk.CTkFrame(ctrl, fg_color="transparent")
        top_row.pack(fill="x", padx=12, pady=(9, 5))

        ctk.CTkLabel(top_row, text="Cam", text_color=C_MUTED, font=("Segoe UI", 12)).pack(side="left", padx=(0, 5))
        self.cam_var = ctk.StringVar(value=str(self.cfg["camera_index"]))
        ctk.CTkOptionMenu(
            top_row, values=["0", "1", "2", "3"], variable=self.cam_var, width=52,
            fg_color=C_ELEVATED, button_color=C_BORDER_HI, button_hover_color=C_ACCENT,
            dropdown_fg_color=C_CARD, dropdown_hover_color=C_ACCENT,
            dropdown_text_color=C_TEXT, text_color=C_TEXT
        ).pack(side="left", padx=(0, 6))

        self.start_btn = ctk.CTkButton(
            top_row, text="Start Tracking", width=118, height=30, corner_radius=8,
            fg_color=C_ACCENT, hover_color=C_ACCENT_HI, text_color="#191918",
            font=("Segoe UI", 12, "bold"), command=lambda: self.toggle_run(manual=True)
        )
        self.start_btn.pack(side="left", padx=4)

        ctk.CTkButton(
            top_row, text="Recenter (F2)", width=98, height=30, corner_radius=8,
            fg_color=C_ELEVATED, hover_color=C_BORDER_HI, border_width=1, border_color=C_BORDER_HI,
            text_color=C_TEXT, font=("Segoe UI", 12), command=self.trigger_recenter
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            top_row, text="Calib", width=56, height=30, corner_radius=8,
            fg_color=C_ELEVATED, hover_color=C_ACCENT, border_width=1, border_color=C_ACCENT,
            text_color=C_ACCENT_HI, font=("Segoe UI", 12, "bold"), command=self.start_calib
        ).pack(side="left", padx=(4, 3))
        self._qbtn(
            top_row, "Eye Gaze Calibration",
            "5-point manual-click calibration. Look at each orange circle while holding your head still, then left-click or press Space."
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            top_row, text="Cam Props", width=78, height=30, corner_radius=8,
            fg_color=C_ELEVATED, hover_color=C_BORDER_HI, border_width=1, border_color=C_BORDER_HI,
            text_color=C_MUTED, font=("Segoe UI", 11), command=self.open_cam_props
        ).pack(side="right")

        mode_row = ctk.CTkFrame(ctrl, fg_color="transparent")
        mode_row.pack(fill="x", padx=12, pady=(2, 9))
        ctk.CTkLabel(mode_row, text="Camera Mode", text_color=C_TEXT, font=("Segoe UI", 12, "bold")).pack(side="left", padx=(0, 8))
        self.mode_var = ctk.StringVar(value=self.cfg.get("track_mode", "Stay On Target"))
        ctk.CTkOptionMenu(
            mode_row,
            values=["Stay On Target", "Rate (Joystick)", "1:1 Peek"],
            variable=self.mode_var, width=155,
            fg_color=C_ELEVATED, button_color=C_BORDER_HI, button_hover_color=C_ACCENT,
            dropdown_fg_color=C_CARD, dropdown_hover_color=C_ACCENT,
            dropdown_text_color=C_TEXT, text_color=C_TEXT,
            command=self.save_from_ui
        ).pack(side="left", padx=(0, 5))
        self._qbtn(
            mode_row, "Camera Modes",
            "\u2022 Stay On Target: Turns camera outward & holds position when your head returns to center.\n"
            "\u2022 Rate (Joystick): Tilting past 5\u00b0 spins camera continuously like a thumbstick.\n"
            "\u2022 1:1 Peek: Directly mirrors your head angle and snaps back to center."
        ).pack(side="left")

        self._qbtn(
            mode_row, "Auto-Wake",
            "Automatically starts webcam tracking when vodka.exe, larp.exe, or game_scarlett_master.exe opens, and returns to Standby when closed."
        ).pack(side="right", padx=(4, 0))
        self.wake_sw = ctk.CTkSwitch(
            mode_row, text="Auto-Wake",
            progress_color=C_ACCENT, fg_color=C_TRACK_OFF, button_color=C_TEXT, button_hover_color="#FFFFFF",
            text_color=C_TEXT, font=("Segoe UI", 12), command=self.save_from_ui
        )
        if self.cfg.get("auto_wake", False): self.wake_sw.select()
        self.wake_sw.pack(side="right")

        toggles = self._card(pady=4)
        t_grid = ctk.CTkFrame(toggles, fg_color="transparent")
        t_grid.pack(fill="x", padx=12, pady=7)
        t_grid.columnconfigure(0, weight=1)
        t_grid.columnconfigure(1, weight=1)

        def add_sw(row, col, text, val, tip_title, tip_body):
            cell = ctk.CTkFrame(t_grid, fg_color="transparent")
            cell.grid(row=row, column=col, sticky="ew", padx=4, pady=3)
            sw = ctk.CTkSwitch(
                cell, text=text,
                progress_color=C_ACCENT, fg_color=C_TRACK_OFF, button_color=C_TEXT, button_hover_color="#FFFFFF",
                text_color=C_TEXT, font=("Segoe UI", 12), command=self.save_from_ui
            )
            if val: sw.select()
            sw.pack(side="left")
            self._qbtn(cell, tip_title, tip_body).pack(side="right", padx=(4, 6))
            return sw

        self.eye_sw = add_sw(
            0, 0, "Head + Eye", self.cfg["head_and_eye"],
            "Head + Eye Tracking",
            "Adds forgiving iris gaze offset on top of head rotation for natural peripheral glancing. Turn OFF for head-only tracking."
        )
        self.prev_sw = add_sw(
            0, 1, "Show Preview", self.cfg["show_preview"],
            "Camera Preview",
            "Displays live webcam feed and terracotta tracking dots. Turning OFF saves a small amount of CPU while gaming."
        )
        self.edge_sw = add_sw(
            1, 0, "Edge Turn", self.cfg["edge_turn"],
            "Edge Turn",
            "Continuously rotates the camera when you hold your head past the Edge Zone angle so you can look 360\u00b0."
        )
        self.snap_sw = add_sw(
            1, 1, "Angle Snap", self.cfg.get("angle_snap", True),
            "Angle Snapping",
            "Smoothly locks horizontal pans flat on the horizon (removing tiny vertical head bob) and straightens pure up/down tilts."
        )
        self.lowlight_sw = add_sw(
            2, 0, "Low-Light Boost", self.cfg["low_light_boost"],
            "Low-Light Boost",
            "Applies adaptive gain + gamma brightening automatically in dark rooms so MediaPipe stays locked onto your face."
        )
        self.exp_sw = add_sw(
            2, 1, "Exp Lock", self.cfg.get("exposure_lock", False),
            "Exposure Lock (Bright Rooms Only)",
            "Locks manual shutter (-4.0) at 30 FPS to prevent auto-exposure FPS drops. Keep OFF in dim rooms or image goes dark."
        )

        inv_cell = ctk.CTkFrame(t_grid, fg_color="transparent")
        inv_cell.grid(row=3, column=0, columnspan=2, sticky="ew", padx=4, pady=(4, 2))
        self.inv_y = ctk.CTkCheckBox(
            inv_cell, text="Inv Yaw", width=85,
            fg_color=C_ACCENT, hover_color=C_ACCENT_HI, border_color=C_BORDER_HI,
            checkmark_color="#191918", text_color=C_TEXT, font=("Segoe UI", 12), command=self.save_from_ui
        )
        if self.cfg["invert_yaw"]: self.inv_y.select()
        self.inv_y.pack(side="left", padx=(0, 14))

        self.inv_p = ctk.CTkCheckBox(
            inv_cell, text="Inv Pitch", width=90,
            fg_color=C_ACCENT, hover_color=C_ACCENT_HI, border_color=C_BORDER_HI,
            checkmark_color="#191918", text_color=C_TEXT, font=("Segoe UI", 12), command=self.save_from_ui
        )
        if self.cfg["invert_pitch"]: self.inv_p.select()
        self.inv_p.pack(side="left")
        self._qbtn(
            inv_cell, "Invert Axes",
            "Flips horizontal (Yaw) or vertical (Pitch) camera direction."
        ).pack(side="right", padx=(4, 6))

        sliders = self._card(pady=4)
        sl_inner = ctk.CTkFrame(sliders, fg_color="transparent")
        sl_inner.pack(fill="x", padx=12, pady=7)

        # --- Reflex 2 (FrameWarp) Toggle ---
        _reflex2_row = ctk.CTkFrame(t_grid, fg_color='transparent')
        _reflex2_row.grid(row=4, column=0, columnspan=2, sticky='ew', padx=6, pady=(4, 2))
        _active_fw_mode = reflex2_toggle.get_active_mode()
        _xpar_var = tk.BooleanVar(value=(_active_fw_mode == 'xpar'))
        _latewarp_var = tk.BooleanVar(value=(_active_fw_mode == 'latewarp'))
        def _sync_fw_switches():
            m = reflex2_toggle.get_active_mode()
            _xpar_var.set(m == 'xpar')
            _latewarp_var.set(m == 'latewarp')
        def _apply_fw_mode(target_mode: str):
            from tkinter import filedialog, messagebox
            ok, msg = reflex2_toggle.set_mode(target_mode)
            picked_dir = None
            if not ok and msg == 'NEED_DIR':
                picked_dir = filedialog.askdirectory(title='Select your Vodka / Larp build folder (containing vodka.exe / larp.exe)')
                if picked_dir:
                    reflex2_toggle.save_game_dir(picked_dir)
                    ok, msg = reflex2_toggle.set_mode(target_mode, game_dir=picked_dir)
                else:
                    msg = 'No build folder selected.'
            if not ok and msg == 'NEED_LATEWARP_DLL':
                ask = messagebox.askyesno('NVIDIA Reflex 2 (nvngx_latewarp.dll)', 'Real NVIDIA Reflex 2 requires NVIDIA\'s nvngx_latewarp.dll (cannot be bundled in the public download).\n\nDo you want to select nvngx_latewarp.dll from your PC now?\n(Tip: you can get it from THE FINALS on Steam via DepotDownloader -app 2073850)')
                if ask:
                    dll_pick = filedialog.askopenfilename(title='Select NVIDIA nvngx_latewarp.dll', filetypes=[('NVIDIA Latewarp DLL', 'nvngx_latewarp.dll'), ('DLL files', '*.dll')])
                    if dll_pick:
                        ok, msg = reflex2_toggle.set_mode('latewarp', game_dir=picked_dir, dll_path=dll_pick)
                    else:
                        msg = 'No nvngx_latewarp.dll selected.'
                else:
                    msg = 'NVIDIA Reflex 2 requires nvngx_latewarp.dll.'
            _sync_fw_switches()
            if not ok:
                messagebox.showwarning('FrameWarp / Reflex 2', msg)
        def _on_xpar_toggle():
            _apply_fw_mode('xpar' if _xpar_var.get() else 'none')
        def _on_latewarp_toggle():
            _apply_fw_mode('latewarp' if _latewarp_var.get() else 'none')
        def _show_xpar_help():
            from tkinter import messagebox
            messagebox.showinfo('Reflex 2-style FrameWarp (XPAR)', 'Open-source asynchronous reprojection via ReShade.\n\nSupported GPUs: NVIDIA, AMD & Intel (Built-in).\nAdapts to your monitor refresh rate. Best in First-Person; close the game before toggling.')
        def _show_latewarp_help():
            from tkinter import messagebox
            messagebox.showinfo('NVIDIA Reflex 2 (Latewarp)', 'Uses NVIDIA\'s official nvngx_latewarp.dll inside FrameWarp for cleaner inpainting.\n\nSupported GPUs: NVIDIA RTX Only.\nRequires nvngx_latewarp.dll (copy from THE FINALS / Steam). Close the game before toggling.')
        _xpar_line = ctk.CTkFrame(_reflex2_row, fg_color='transparent')
        _xpar_line.pack(fill='x', pady=(2, 3))
        _xpar_left = ctk.CTkFrame(_xpar_line, fg_color='transparent')
        _xpar_left.pack(side='left', fill='x', expand=True)
        _xpar_sw = ctk.CTkSwitch(_xpar_left, text='Reflex 2-style FrameWarp (XPAR)', variable=_xpar_var, command=_on_xpar_toggle, progress_color='#e86f38')
        _xpar_sw.pack(anchor='w')
        ctk.CTkLabel(_xpar_left, text='Supports: NVIDIA, AMD & Intel GPUs (Built-in)', font=('Segoe UI', 10), text_color='#9ca3af').pack(anchor='w', padx=(46, 0))
        _xpar_help = ctk.CTkButton(_xpar_line, text='?', width=22, height=22, corner_radius=11, fg_color='#2b2b2b', hover_color='#3b3b3b', command=_show_xpar_help)
        _xpar_help.pack(side='right', anchor='n', pady=(2, 0))
        _nv_line = ctk.CTkFrame(_reflex2_row, fg_color='transparent')
        _nv_line.pack(fill='x', pady=(3, 2))
        _nv_left = ctk.CTkFrame(_nv_line, fg_color='transparent')
        _nv_left.pack(side='left', fill='x', expand=True)
        _nv_sw = ctk.CTkSwitch(_nv_left, text='NVIDIA Reflex 2 (Latewarp)', variable=_latewarp_var, command=_on_latewarp_toggle, progress_color='#e86f38')
        _nv_sw.pack(anchor='w')
        ctk.CTkLabel(_nv_left, text='Supports: NVIDIA RTX GPUs Only (Needs nvngx_latewarp.dll)', font=('Segoe UI', 10), text_color='#9ca3af').pack(anchor='w', padx=(46, 0))
        _reflex2_help = ctk.CTkButton(_nv_line, text='?', width=22, height=22, corner_radius=11, fg_color='#2b2b2b', hover_color='#3b3b3b', command=_show_latewarp_help)
        _reflex2_help.pack(side='right', anchor='n', pady=(2, 0))

        self.s_hgain = self._slider(
            sl_inner, "Head Speed", 0.3, 2.5, self.cfg["head_gain"],
            "Head Speed", "Multiplier for how much the in-game camera rotates per degree of head turn (1.2 \u2013 1.5 recommended)."
        )
        self.s_hsmooth = self._slider(
            sl_inner, "Head Smoothing", 0, 95, self.cfg["head_smooth"],
            "Head Smoothing", "Filters small webcam head jitter. Higher = silkier stops; lower = snappier response."
        )
        self.s_egain = self._slider(
            sl_inner, "Eye Gaze Strength", 0, 80, self.cfg["eye_gain"],
            "Eye Gaze Strength", "Controls how far eye glances nudge the camera (20 \u2013 35 is forgiving and natural; 0 disables)."
        )
        self.s_esmooth = self._slider(
            sl_inner, "Eye Smoothing", 0, 95, self.cfg["eye_smooth"],
            "Eye Smoothing", "Smooths out pixel-level iris jitter. Keep around 45 \u2013 65 for steady gaze."
        )
        self.s_espeed = self._slider(
            sl_inner, "Edge Turn Speed", 0, 120, self.cfg["edge_speed"],
            "Edge Turn Speed", "Rotation speed (deg/s) while holding your head past the Edge Zone angle."
        )
        self.s_ezone = self._slider(
            sl_inner, "Edge Zone (deg)", 8, 35, self.cfg["edge_zone_deg"],
            "Edge Zone Angle", "How far (in degrees) you must turn your head before continuous Edge Turn spinning starts."
        )

        ctk.CTkLabel(
            self,
            text="F2 Recenter   \u2022   F3 Pause   \u2022   Hold ~ or D-Pad Left = Clutch",
            font=("Segoe UI", 11),
            text_color=C_MUTED,
        ).pack(pady=(3, 8))

    def _slider(self, parent, label, mn, mx, val, tip_title, tip_body):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=2)
        lbl = ctk.CTkLabel(row, text=f"{label}: {val:.1f}", width=155, anchor="w", text_color=C_TEXT, font=("Segoe UI", 12))
        lbl.pack(side="left")

        q = self._qbtn(row, tip_title, tip_body)
        q.pack(side="right", padx=(8, 0))

        sl = ctk.CTkSlider(
            row, from_=mn, to=mx,
            fg_color=C_TRACK_OFF, progress_color=C_ACCENT,
            button_color=C_ACCENT_HI, button_hover_color=C_TEXT
        )
        sl.set(min(max(val, mn), mx))
        def on_chg(v):
            lbl.configure(text=f"{label}: {float(v):.1f}")
            self.save_from_ui()
        sl.configure(command=on_chg)
        sl.pack(side="right", fill="x", expand=True, padx=(8, 0))
        return sl

    def save_from_ui(self, *_):
        with self.lock:
            self.cfg["cfg_version"]     = "1.0-beta"
            self.cfg["camera_index"]    = int(self.cam_var.get())
            self.cfg["track_mode"]      = self.mode_var.get()
            self.cfg["auto_wake"]       = bool(self.wake_sw.get())
            self.cfg["head_and_eye"]    = bool(self.eye_sw.get())
            self.cfg["edge_turn"]       = bool(self.edge_sw.get())
            self.cfg["angle_snap"]      = bool(self.snap_sw.get())
            self.cfg["low_light_boost"] = bool(self.lowlight_sw.get())
            self.cfg["exposure_lock"]   = bool(self.exp_sw.get())
            self.cfg["show_preview"]    = bool(self.prev_sw.get())
            self.cfg["invert_yaw"]      = bool(self.inv_y.get())
            self.cfg["invert_pitch"]    = bool(self.inv_p.get())
            self.cfg["head_gain"]       = float(self.s_hgain.get())
            self.cfg["head_smooth"]     = float(self.s_hsmooth.get())
            self.cfg["eye_gain"]        = float(self.s_egain.get())
            self.cfg["eye_smooth"]      = float(self.s_esmooth.get())
            self.cfg["edge_speed"]      = float(self.s_espeed.get())
            self.cfg["edge_zone_deg"]   = float(self.s_ezone.get())
            snap = dict(self.cfg)
        save_cfg(snap)

    def trigger_recenter(self):
        self.recenter_evt.set()

    def open_cam_props(self):
        if not self.running:
            self.toggle_run(manual=True)
        self.cam_settings_evt.set()

    def start_calib(self):
        self.tips.hide()
        if not self.running:
            self.toggle_run(manual=True)
        CalibrationWindow(self, self.on_calib_finish)

    def on_calib_finish(self, samples):
        if len(samples) >= 5:
            dx = 0.5 * ((samples[2][0] - samples[1][0]) + (samples[4][0] - samples[3][0]))
            dy = 0.5 * ((samples[3][1] - samples[1][1]) + (samples[4][1] - samples[2][1]))
            if abs(dx) > 0.04 and abs(dy) > 0.025:
                sx = max(0.5, min(1.5, 0.24 / abs(dx)))
                sy = max(0.5, min(1.5, 0.14 / abs(dy)))
                with self.lock:
                    self.cfg["cfg_version"] = "1.0-beta"
                    self.cfg["calib_scale"] = [float(sx), float(sy)]
                    snap = dict(self.cfg)
                save_cfg(snap)
                self.trigger_recenter()

    def auto_wake_checker(self):
        with self.lock:
            wake = self.cfg.get("auto_wake", False)
        if wake:
            found = is_game_running()
            if found and not self.running:
                self.auto_started = True
                self.toggle_run(manual=False)
            elif not found and self.running and self.auto_started:
                self.auto_started = False
                self.toggle_run(manual=False)
        self.after(2000, self.auto_wake_checker)

    def toggle_run(self, manual=True):
        if manual:
            self.auto_started = False
        if not self.running:
            if self.worker_thread is not None and self.worker_thread.is_alive():
                self.stop_evt.set()
                self.worker_thread.join(timeout=2.0)
            self.save_from_ui()
            self.stop_evt.clear()
            self.running = True
            self.status_text = "STARTING"
            self.status_color = C_ACCENT_HI
            self.status_bg = "#33221B"
            self.status_border = C_ACCENT
            self.start_btn.configure(text="Stop Tracking", fg_color=C_DANGER, hover_color=C_DANGER_HI, text_color=C_TEXT)
            self.worker_thread = threading.Thread(target=self.worker, daemon=True)
            self.worker_thread.start()
        else:
            self.stop_evt.set()
            self.running = False
            self.start_btn.configure(text="Start Tracking", fg_color=C_ACCENT, hover_color=C_ACCENT_HI, text_color="#191918")
            self.status_text = "STANDBY"
            self.status_color = C_MUTED
            self.status_bg = C_ELEVATED
            self.status_border = C_BORDER_HI
            self.preview_lbl.configure(image=None, text="Camera Preview Off / Standby")

    def worker(self):
        shm = mmap.mmap(-1, ctypes.sizeof(FTData), tagname="FT_SharedMem")
        ft = FTData.from_buffer(shm)

        with self.lock:
            cam_idx = int(self.cfg["camera_index"])
            exp_lock = bool(self.cfg.get("exposure_lock", False))

        if not exp_lock:
            try:
                tmp = cv2.VideoCapture(cam_idx, cv2.CAP_MSMF)
                if tmp.isOpened():
                    tmp.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1)
                    tmp.set(cv2.CAP_PROP_AUTO_EXPOSURE, 3)
                tmp.release()
            except Exception:
                pass

        cap = cv2.VideoCapture(cam_idx, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(cam_idx)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 30)

        if exp_lock:
            cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)
            cap.set(cv2.CAP_PROP_EXPOSURE, -4.0)
        else:
            cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75)

        if not cap.isOpened():
            self.status_text = "CAMERA ERROR"
            self.status_color = "#F59E0B"
            self.status_bg = "#2E2312"
            self.status_border = "#926011"
            shm.close()
            return

        def f2_poll():
            was = False
            while not self.stop_evt.is_set():
                down = (ctypes.windll.user32.GetAsyncKeyState(0x71) & 0x8000) != 0
                if down and not was:
                    self.recenter_evt.set()
                was = down
                time.sleep(0.01)
        threading.Thread(target=f2_poll, daemon=True).start()

        gamma_lut = np.array([((i / 255.0) ** 0.72) * 255.0 for i in range(256)], dtype=np.uint8)
        model_file = resource_path("face_landmarker.task")
        opts = FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=model_file),
            running_mode=VisionRunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=0.30,
            min_face_presence_confidence=0.30,
            min_tracking_confidence=0.30,
            output_facial_transformation_matrixes=True,
            output_face_blendshapes=False,
        )

        fy, fp, fr = OneEuro(5.0, 0.35), OneEuro(5.0, 0.35), OneEuro(4.0, 0.20)
        fex, fey   = OneEuro(1.8, 0.05, d_cutoff=1.0), OneEuro(1.8, 0.05, d_cutoff=1.0)

        dead_y, hyst_y = math.radians(0.6), math.radians(0.7)
        dead_p, hyst_p = math.radians(0.5), math.radians(0.6)

        zero_y = zero_p = zero_r = 0.0
        zero_nx = zero_ny = 0.5
        zero_ex = zero_ey = 0.0
        stay_y = stay_p = 0.0
        peak_pos_y, peak_neg_y = dead_y, -dead_y
        peak_pos_p, peak_neg_p = dead_p, -dead_p
        rate_acc_y = rate_acc_p = 0.0
        edge_acc_y = edge_acc_p = 0.0
        prev_head_y = prev_head_p = None
        vel_hy = vel_hp = 0.0

        has_zero = False
        no_face_since = None
        last_ts = -1
        prev_now = time.monotonic()
        fps_t = prev_now
        last_prev_t = 0.0
        fps_cnt = 0
        fps_val = 0.0
        last_ex = last_ey = 0.0
        has_eye = False

        with FaceLandmarker.create_from_options(opts) as detector:
            while not self.stop_evt.is_set():
                if self.cam_settings_evt.is_set():
                    self.cam_settings_evt.clear()
                    try:
                        cap.set(cv2.CAP_PROP_SETTINGS, 1)
                    except Exception:
                        pass

                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.005)
                    continue

                now = time.monotonic()
                dt = min(max(now - prev_now, 1e-4), 0.1)
                prev_now = now

                ts_ms = int(now * 1000)
                if ts_ms <= last_ts:
                    ts_ms = last_ts + 1
                last_ts = ts_ms

                if self.recenter_evt.is_set():
                    self.recenter_evt.clear()
                    has_zero = False
                    stay_y = stay_p = 0.0
                    peak_pos_y, peak_neg_y = dead_y, -dead_y
                    peak_pos_p, peak_neg_p = dead_p, -dead_p
                    rate_acc_y = rate_acc_p = 0.0
                    edge_acc_y = edge_acc_p = 0.0
                    prev_head_y = prev_head_p = None
                    vel_hy = vel_hp = 0.0
                    fy.reset(); fp.reset(); fr.reset(); fex.reset(); fey.reset()

                with self.lock:
                    cfg = dict(self.cfg)

                if cfg["low_light_boost"]:
                    mean_luma = float(frame[::8, ::8].mean())
                    if mean_luma < 105.0:
                        alpha = min(5.5, 115.0 / max(mean_luma, 8.0))
                        frame = cv2.LUT(cv2.convertScaleAbs(frame, alpha=alpha, beta=12), gamma_lut)

                rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                h_img, w_img, _ = rgb.shape
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                res = detector.detect_for_video(mp_img, ts_ms)

                fps_cnt += 1
                if now - fps_t >= 0.5:
                    fps_val = fps_cnt / (now - fps_t)
                    fps_cnt = 0
                    fps_t = now

                if res.facial_transformation_matrixes and res.face_landmarks:
                    if no_face_since is not None and (now - no_face_since) > 0.50:
                        fy.reset(); fp.reset(); fr.reset(); fex.reset(); fey.reset()
                        prev_head_y = prev_head_p = None
                        vel_hy = vel_hp = 0.0
                    no_face_since = None

                    lms = res.face_landmarks[0]
                    R = np.array(res.facial_transformation_matrixes[0][:3, :3], dtype=np.float64)

                    sy = math.sqrt(R[0, 0] * R[0, 0] + R[1, 0] * R[1, 0])
                    if sy > 1e-6:
                        raw_p = math.atan2(R[2, 1], R[2, 2])
                        raw_y = math.atan2(-R[2, 0], sy)
                        raw_r = math.atan2(R[1, 0], R[0, 0])
                    else:
                        raw_p = math.atan2(-R[1, 2], R[1, 1])
                        raw_y = math.atan2(-R[2, 0], sy)
                        raw_r = 0.0

                    nx, ny = lms[1].x, lms[1].y
                    eye_dist = max(math.hypot(lms[263].x - lms[33].x, lms[263].y - lms[33].y), 0.03)

                    gaze_vec = compute_eye_2d(lms, w_img, h_img)
                    if gaze_vec is not None:
                        with self.lock:
                            self.uncalib_eye_vec = np.copy(gaze_vec)
                        cs = cfg.get("calib_scale", [1.0, 1.0])
                        cand_ex = float(gaze_vec[0] * cs[0])
                        cand_ey = float(gaze_vec[1] * cs[1])
                        if not has_eye:
                            last_ex, last_ey = cand_ex, cand_ey
                            has_eye = True
                        else:
                            last_ex += max(-0.07, min(0.07, cand_ex - last_ex))
                            last_ey += max(-0.07, min(0.07, cand_ey - last_ey))

                    if not has_zero:
                        zero_y, zero_p, zero_r = raw_y, raw_p, raw_r
                        zero_nx, zero_ny = nx, ny
                        zero_ex, zero_ey = last_ex, last_ey
                        has_zero = True

                    pt_y = ((nx - zero_nx) / eye_dist) * 0.85
                    pt_p = ((ny - zero_ny) / eye_dist) * 0.85
                    blend_y = 0.85 * (raw_y - zero_y) + 0.15 * pt_y
                    blend_p = 0.85 * (raw_p - zero_p) + 0.15 * pt_p
                    if blend_p > 0.0:
                        blend_p *= 1.35

                    h_cut = 8.0 - (cfg["head_smooth"] / 95.0) * 6.6
                    e_cut = 3.0 - (cfg["eye_smooth"]  / 95.0) * 2.4

                    hy = fy.filter(blend_y * cfg["head_gain"], now, h_cut) * (-1.0 if cfg["invert_yaw"] else 1.0)
                    hp = fp.filter(blend_p * cfg["head_gain"], now, h_cut) * (-1.0 if cfg["invert_pitch"] else 1.0)
                    hr = fr.filter((raw_r - zero_r), now, h_cut)

                    if prev_head_y is not None:
                        vel_hy = 0.70 * vel_hy + 0.30 * ((hy - prev_head_y) / dt)
                        vel_hp = 0.70 * vel_hp + 0.30 * ((hp - prev_head_p) / dt)
                    prev_head_y, prev_head_p = hy, hp

                    if cfg["head_and_eye"] and cfg["eye_gain"] > 0.0:
                        rel_ex = soft_deadzone(last_ex - zero_ex, 0.028)
                        rel_ey = soft_deadzone(last_ey - zero_ey, 0.028)
                        if cfg.get("angle_snap", True):
                            aex, aey = abs(rel_ex), abs(rel_ey)
                            if aex > 0.02 and aey < 0.38 * aex:
                                rel_ey *= (aey / (0.38 * aex)) ** 2
                            elif aey > 0.02 and aex < 0.25 * aey:
                                rel_ex *= (aex / (0.25 * aey)) ** 2
                        ex_deg = rel_ex * (cfg["eye_gain"] * 1.65) * (-1.0 if cfg["invert_yaw"] else 1.0)
                        ey_deg = rel_ey * (cfg["eye_gain"] * 1.85) * (-1.0 if cfg["invert_pitch"] else 1.0)
                        if ey_deg > 0.0:
                            ey_deg *= 1.20
                        ex = fex.filter(math.radians(ex_deg), now, e_cut)
                        ey = fey.filter(math.radians(ey_deg), now, e_cut)
                    else:
                        ex = ey = 0.0

                    mode = cfg.get("track_mode", "Stay On Target")
                    if mode == "Stay On Target":
                        dy_step = 0.0
                        dp_step = 0.0

                        if hy > peak_pos_y:
                            dy_step += (hy - peak_pos_y)
                            peak_pos_y = hy
                        else:
                            peak_pos_y = max(dead_y, min(peak_pos_y, hy + hyst_y))

                        if hy < peak_neg_y:
                            dy_step += (hy - peak_neg_y)
                            peak_neg_y = hy
                        else:
                            peak_neg_y = min(-dead_y, max(peak_neg_y, hy - hyst_y))

                        if hp > peak_pos_p:
                            dp_step += (hp - peak_pos_p)
                            peak_pos_p = hp
                        else:
                            peak_pos_p = max(dead_p, min(peak_pos_p, hp + hyst_p))

                        if hp < peak_neg_p:
                            dp_step += (hp - peak_neg_p)
                            peak_neg_p = hp
                        else:
                            peak_neg_p = min(-dead_p, max(peak_neg_p, hp - hyst_p))

                        if cfg.get("angle_snap", True):
                            dy_step, dp_step = snap_axes_delta(dy_step, dp_step, vel_hy, vel_hp)

                        stay_y += dy_step
                        stay_p += dp_step
                        out_y = stay_y + ex
                        out_p = stay_p + ey
                    elif mode == "Rate (Joystick)":
                        dz_r = math.radians(5.0)
                        spd_r = math.radians(55.0)
                        ay, ap = hy + ex, hp + ey
                        dy_r = math.copysign(spd_r * ((abs(ay) - dz_r) / math.radians(15.0)) * dt, ay) if abs(ay) > dz_r else 0.0
                        ap_r = math.copysign(spd_r * 0.75 * ((abs(ap) - dz_r) / math.radians(12.0)) * dt, ap) if abs(ap) > dz_r else 0.0
                        if cfg.get("angle_snap", True):
                            dy_r, ap_r = snap_axes_delta(dy_r, ap_r, vel_hy, vel_hp)
                        rate_acc_y += dy_r
                        rate_acc_p += ap_r
                        out_y, out_p = rate_acc_y, rate_acc_p
                    else:
                        if cfg.get("angle_snap", True) and abs(vel_hy) > math.radians(3.0) and abs(vel_hp) < 0.35 * abs(vel_hy):
                            out_y, out_p = hy + ex, (hp * 0.35) + ey
                        else:
                            out_y, out_p = hy + ex, hp + ey

                    if mode != "Rate (Joystick)" and cfg["edge_turn"] and cfg["edge_speed"] > 0.0:
                        ez = math.radians(cfg["edge_zone_deg"])
                        spd = math.radians(cfg["edge_speed"])
                        de_y = 0.0
                        de_p = 0.0
                        turning_back_y = (hy * vel_hy < 0.0) and (abs(vel_hy) > math.radians(6.0))
                        if abs(hy) > ez and not turning_back_y:
                            frac_y = min((abs(hy) - ez) / max(ez, 0.05), 1.5)
                            de_y = math.copysign(spd * frac_y * dt, hy)

                        ez_p = ez * 0.78
                        turning_back_p = (hp * vel_hp < 0.0) and (abs(vel_hp) > math.radians(6.0))
                        if abs(hp) > ez_p and not turning_back_p:
                            frac_p = min((abs(hp) - ez_p) / max(ez_p, 0.05), 1.2)
                            de_p = math.copysign(spd * 0.75 * frac_p * dt, hp)

                        if cfg.get("angle_snap", True):
                            de_y, de_p = snap_axes_delta(de_y, de_p, vel_hy, vel_hp)

                        edge_acc_y += de_y
                        edge_acc_p += de_p
                        out_y += edge_acc_y
                        out_p += edge_acc_p

                    ft.CamWidth  = w_img
                    ft.CamHeight = h_img
                    ft.Yaw       = float(out_y)
                    ft.Pitch     = float(out_p)
                    ft.Roll      = float(hr)
                    ft.DataID    = (ft.DataID + 1) & 0xFFFFFFFF

                    self.status_text = "TRACKING"
                    self.status_color = "#4ADE80"
                    self.status_bg = "#172A1E"
                    self.status_border = "#2A5839"
                    self.telemetry_text = (
                        f"Head  {math.degrees(hy):+5.1f}\u00b0 / {math.degrees(hp):+5.1f}\u00b0   \u2022   "
                        f"Eye  {math.degrees(ex):+4.1f}\u00b0   \u2022   {fps_val:4.1f} FPS"
                    )

                    if cfg["show_preview"] and (now - last_prev_t >= 0.066):
                        last_prev_t = now
                        for idx in (468, 473, 1):
                            cv2.circle(rgb, (int(lms[idx].x * w_img), int(lms[idx].y * h_img)), 3, (217, 119, 87), -1)
                        pil = Image.fromarray(cv2.flip(rgb, 1))
                        with self.lock:
                            self.latest_img = pil
                else:
                    if no_face_since is None:
                        no_face_since = now
                    self.status_text = "NO FACE"
                    self.status_color = "#F59E0B"
                    self.status_bg = "#2E2312"
                    self.status_border = "#855812"
                    if cfg["show_preview"] and (now - last_prev_t >= 0.066):
                        last_prev_t = now
                        pil = Image.fromarray(cv2.flip(rgb, 1))
                        with self.lock:
                            self.latest_img = pil

        cap.release()
        shm.close()

    def ui_tick(self):
        self.badge.configure(text=self.status_text, text_color=self.status_color)
        self.badge_pill.configure(fg_color=self.status_bg, border_color=self.status_border)
        self.telem_lbl.configure(text=self.telemetry_text)
        with self.lock:
            prev_on = self.cfg["show_preview"]
        if self.running and prev_on:
            img = None
            with self.lock:
                if self.latest_img is not None:
                    img = self.latest_img
                    self.latest_img = None
            if img is not None:
                cimg = ctk.CTkImage(light_image=img, dark_image=img, size=(252, 189))
                self.preview_lbl.configure(image=cimg, text="")
                self.preview_lbl._img_ref = cimg
        elif self.running and not prev_on:
            self.preview_lbl.configure(image=None, text="Preview Paused (Low CPU Mode)")
        self.after(33, self.ui_tick)

    def on_close(self):
        self.tips.hide()
        self.stop_evt.set()
        if self.worker_thread is not None and self.worker_thread.is_alive():
            self.worker_thread.join(timeout=1.5)
        self.destroy()

if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    EzTrackApp().mainloop()