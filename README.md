# ezTrack (v1.0 Beta)

Free, low-latency **webcam head + eye tracking** for Larp, Vodka, and compatible builds — no TrackIR hardware/software, no OpenTrack, and no Python install required for end users.

## Features
- **Webcam Head + Eye Tracking:** Powered by MediaPipe FaceLandmarker + `OneEuro` filtering over shared memory (`FT_SharedMem`) with 500 Hz interpolation via our custom `ezTrack_Plugin.asi`.
- **3 Camera Modes:**
  - **Stay On Target:** Turns the camera outward and locks it when you return your head to center.
  - **Rate (Joystick):** Continuous thumbstick-style rotation past a 5° deadzone.
  - **1:1 Peek:** Classic direct head mirror that springs back to center.
- **Angle Snapping & Edge Turn:** Smoothly flattens horizontal pans and supports 360° continuous turning past the edge zone.
- **Low-Light Boost:** Adaptive brightness + gamma boost for dim rooms.
- **Auto-Yield & Clutch:** Automatically yields 85% weight when aiming with mouse or right stick, plus instant Clutch on `~` or **D-Pad Left**.
- **Auto-Wake:** Optional standby mode that wakes your webcam when a supported build (`larp.exe`, `vodka.exe`, or compatible) opens and sleeps when it closes.

## Quick Install (End Users)
1. Download **`ezTrack_v1.0_Beta.zip`** from [**Releases**](../../releases) and extract it anywhere.
2. Double-click **`Install_Game_Plugin.bat`** to copy `ezTrack_Plugin.asi` and `ezTrack_Plugin.ini` into your build's `mods\` folder.
3. Open **`ezTrack.exe`**, click **Start Tracking** (or toggle **Auto-Wake**), and launch your build.

## Controls
| Key / Input | Action |
|---|---|
| `F2` | Recenter head & eye origin |
| `F3` | Pause / Resume tracking |
| `~` or `D-Pad Left` (Hold) | Clutch (freeze camera while adjusting posture) |
| `Calib` button | 5-point manual-click eye gaze calibration (`Click` or `Space` per circle) |

*(Hover or click any **`?`** button in the app for built-in tooltips.)*

## Building from Source
Requires Windows 10/11 (x64), Python 3.10–3.12, and Visual Studio C++ Build Tools:

    .\scripts\build_release.ps1