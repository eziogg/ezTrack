#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <atomic>
#include <cmath>
#include <algorithm>
#include <string>

#ifndef CREATE_WAITABLE_TIMER_HIGH_RESOLUTION
#define CREATE_WAITABLE_TIMER_HIGH_RESOLUTION 0x00000002
#endif

#pragma pack(push, 1)
struct FTData {
    uint32_t DataID;
    int32_t  CamWidth, CamHeight;
    float Yaw, Pitch, Roll;
    float X, Y, Z;
    float RawYaw, RawPitch, RawRoll, RawX, RawY, RawZ;
    float X1, Y1, X2, Y2, X3, Y3, X4, Y4;
};
#pragma pack(pop)

struct XINPUT_GAMEPAD_LITE {
    uint16_t wButtons;
    uint8_t  bLeftTrigger, bRightTrigger;
    int16_t  sThumbLX, sThumbLY, sThumbRX, sThumbRY;
};
struct XINPUT_STATE_LITE {
    uint32_t dwPacketNumber;
    XINPUT_GAMEPAD_LITE Gamepad;
};
using PF_XInputGetState = uint32_t(__stdcall*)(uint32_t, XINPUT_STATE_LITE*);

static constexpr ULONG_PTR kEzMagic = 0x455A5452;
static HMODULE g_hMod = nullptr;
static std::atomic<bool> g_running{true};
static std::atomic<uint64_t> g_lastUserMouseMs{0};
static std::atomic<DWORD> g_hookTid{0};

struct Config {
    float sensYawDeg      = 28.0f;
    float sensPitchDeg    = 20.0f;
    float startEaseRate   = 55.0f;
    float stopEaseRate    = 24.0f;
    float accel           = 0.18f;
    float maxJumpDeg      = 80.0f;
    bool  invertY         = false;
    bool  onlyFocused     = true;
    bool  freezeOnCursor  = true;
    bool  autoYieldOnAim  = true;
    bool  showToast       = true;
    int   centerVk        = VK_F2;
    int   toggleVk        = VK_F3;
    int   clutchVk        = VK_OEM_3;
    uint16_t padClutchMask = 4;
};

static std::wstring ModuleDir() {
    wchar_t buf[MAX_PATH]{};
    GetModuleFileNameW(g_hMod, buf, MAX_PATH);
    std::wstring s(buf);
    auto pos = s.find_last_of(L"\\/");
    return (pos == std::wstring::npos) ? L".\\" : s.substr(0, pos + 1);
}

static float ReadIniFloat(const wchar_t* ini, const wchar_t* sec, const wchar_t* key, float defVal) {
    wchar_t buf[64]{};
    GetPrivateProfileStringW(sec, key, L"", buf, 64, ini);
    return buf[0] ? (float)_wtof(buf) : defVal;
}

static Config LoadConfig(const std::wstring& iniPath, FILETIME& outWriteTime) {
    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (GetFileAttributesExW(iniPath.c_str(), GetFileExInfoStandard, &fad)) {
        outWriteTime = fad.ftLastWriteTime;
    }
    Config c;
    const wchar_t* p = iniPath.c_str();
    const wchar_t* sec = L"ezTrack";
    c.sensYawDeg      = ReadIniFloat(p, sec, L"SensYawDeg", 28.0f);
    c.sensPitchDeg    = ReadIniFloat(p, sec, L"SensPitchDeg", 20.0f);
    c.startEaseRate   = ReadIniFloat(p, sec, L"StartEaseRate", 55.0f);
    c.stopEaseRate    = ReadIniFloat(p, sec, L"StopEaseRate", 24.0f);
    c.accel           = ReadIniFloat(p, sec, L"Accel", 0.18f);
    c.maxJumpDeg      = ReadIniFloat(p, sec, L"MaxJumpDeg", 80.0f);
    c.invertY         = GetPrivateProfileIntW(sec, L"InvertY", 0, p) != 0;
    c.onlyFocused     = GetPrivateProfileIntW(sec, L"OnlyWhenFocused", 1, p) != 0;
    c.freezeOnCursor  = GetPrivateProfileIntW(sec, L"FreezeOnCursor", 1, p) != 0;
    c.autoYieldOnAim  = GetPrivateProfileIntW(sec, L"AutoYieldOnAim", 1, p) != 0;
    c.showToast       = GetPrivateProfileIntW(sec, L"ShowToast", 1, p) != 0;
    c.centerVk        = GetPrivateProfileIntW(sec, L"CenterVK", VK_F2, p);
    c.toggleVk        = GetPrivateProfileIntW(sec, L"ToggleVK", VK_F3, p);
    c.clutchVk        = GetPrivateProfileIntW(sec, L"ClutchVK", VK_OEM_3, p);
    c.padClutchMask   = (uint16_t)GetPrivateProfileIntW(sec, L"PadClutchMask", 4, p);
    return c;
}

static DWORD WINAPI ToastThread(LPVOID) {
    FILETIME ft{};
    Config cfg = LoadConfig(ModuleDir() + L"ezTrack_Plugin.ini", ft);
    if (!cfg.showToast) return 0;

    HWND gameHwnd = nullptr;
    for (int i = 0; i < 300 && g_running.load(); ++i) {
        HWND fg = GetForegroundWindow();
        DWORD pid = 0;
        if (fg) GetWindowThreadProcessId(fg, &pid);
        if (pid == GetCurrentProcessId()) {
            RECT r{};
            GetWindowRect(fg, &r);
            if ((r.right - r.left) >= 400 && (r.bottom - r.top) >= 300) {
                gameHwnd = fg;
                break;
            }
        }
        Sleep(100);
    }
    if (!g_running.load()) return 0;
    Sleep(1500);
    if (!g_running.load()) return 0;

    WNDCLASSEXW wc{};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = DefWindowProcW;
    wc.hInstance = g_hMod;
    wc.lpszClassName = L"EzTrackToastDIB";
    RegisterClassExW(&wc);

    const int w = 420, h = 64;
    int x = 40, y = 44;
    if (gameHwnd) {
        RECT gr{};
        GetWindowRect(gameHwnd, &gr);
        x = gr.left + ((gr.right - gr.left) - w) / 2;
        y = gr.top + 44;
    }

    HWND hwnd = CreateWindowExW(
        WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
        wc.lpszClassName, L"", WS_POPUP, x, y, w, h, nullptr, nullptr, g_hMod, nullptr);
    if (!hwnd) {
        UnregisterClassW(wc.lpszClassName, g_hMod);
        return 0;
    }

    BITMAPINFO bmi{};
    bmi.bmiHeader.biSize        = sizeof(BITMAPINFOHEADER);
    bmi.bmiHeader.biWidth       = w;
    bmi.bmiHeader.biHeight      = -h;
    bmi.bmiHeader.biPlanes      = 1;
    bmi.bmiHeader.biBitCount    = 32;
    bmi.bmiHeader.biCompression = BI_RGB;

    void* bits = nullptr;
    HDC scrDC = GetDC(nullptr);
    HDC memDC = CreateCompatibleDC(scrDC);
    HBITMAP dib = CreateDIBSection(memDC, &bmi, DIB_RGB_COLORS, &bits, nullptr, 0);
    HGDIOBJ oldBmp = SelectObject(memDC, dib);

    PatBlt(memDC, 0, 0, w, h, BLACKNESS);
    SetBkMode(memDC, TRANSPARENT);
    HFONT fTitle = CreateFontW(-20, 0, 0, 0, FW_BOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                               OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY, DEFAULT_PITCH, L"Segoe UI");
    HFONT fSub   = CreateFontW(-13, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                               OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY, DEFAULT_PITCH, L"Segoe UI");

    HGDIOBJ oldFont = SelectObject(memDC, fTitle);
    SetTextColor(memDC, RGB(244, 241, 234));
    RECT r1 = { 18, 9, w - 12, 34 };
    DrawTextW(memDC, L"ezTrack Loaded", -1, &r1, DT_LEFT | DT_SINGLELINE);

    SelectObject(memDC, fSub);
    SetTextColor(memDC, RGB(180, 174, 164));
    RECT r2 = { 18, 36, w - 12, h - 8 };
    DrawTextW(memDC, L"F2 Recenter  |  F3 Pause  |  Hold ~ or D-Pad Left Clutch", -1, &r2, DT_LEFT | DT_SINGLELINE);

    SelectObject(memDC, oldFont);
    DeleteObject(fTitle);
    DeleteObject(fSub);
    GdiFlush();

    auto* px = reinterpret_cast<uint32_t*>(bits);
    for (int py = 0; py < h; ++py) {
        for (int pxX = 0; pxX < w; ++pxX) {
            uint32_t c = px[py * w + pxX];
            uint32_t r = (c >> 16) & 0xFF, g = (c >> 8) & 0xFF, b = c & 0xFF;
            uint32_t br = 25, bg = 24, bb = 23, ba = 238;
            if (pxX < 5) { br = 217; bg = 119; bb = 87; ba = 255; }
            else if (pxX == 0 || pxX == w - 1 || py == 0 || py == h - 1) { br = 72; bg = 68; bb = 62; ba = 255; }
            uint32_t cov = std::max({ r, g, b });
            if (cov > 0) {
                uint32_t fr = (r * cov + br * (255 - cov)) / 255;
                uint32_t fg = (g * cov + bg * (255 - cov)) / 255;
                uint32_t fb = (b * cov + bb * (255 - cov)) / 255;
                px[py * w + pxX] = (255u << 24) | (fr << 16) | (fg << 8) | fb;
            } else {
                px[py * w + pxX] = (ba << 24) | (((br * ba) / 255) << 16) | (((bg * ba) / 255) << 8) | ((bb * ba) / 255);
            }
        }
    }

    POINT ptDst = { x, y };
    SIZE  sz    = { w, h };
    POINT ptSrc = { 0, 0 };
    BLENDFUNCTION bf{ AC_SRC_OVER, 0, 255, AC_SRC_ALPHA };
    UpdateLayeredWindow(hwnd, scrDC, &ptDst, &sz, memDC, &ptSrc, 0, &bf, ULW_ALPHA);
    ShowWindow(hwnd, SW_SHOWNOACTIVATE);

    uint64_t startMs = GetTickCount64();
    while (g_running.load()) {
        MSG msg{};
        while (PeekMessageW(&msg, hwnd, 0, 0, PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        uint64_t elapsed = GetTickCount64() - startMs;
        if (elapsed >= 10000) break;
        if (elapsed > 8000) {
            double t = (double)(elapsed - 8000) / 2000.0;
            bf.SourceConstantAlpha = (BYTE)std::max(0, (int)std::round(255.0 * (1.0 - t)));
            UpdateLayeredWindow(hwnd, nullptr, nullptr, nullptr, nullptr, nullptr, 0, &bf, ULW_ALPHA);
        }
        Sleep(16);
    }

    SelectObject(memDC, oldBmp);
    DeleteObject(dib);
    DeleteDC(memDC);
    ReleaseDC(nullptr, scrDC);
    DestroyWindow(hwnd);
    UnregisterClassW(wc.lpszClassName, g_hMod);
    return 0;
}

static LRESULT CALLBACK LowLevelMouseProc(int nCode, WPARAM wParam, LPARAM lParam) {
    if (nCode == HC_ACTION && wParam == WM_MOUSEMOVE) {
        auto* ms = reinterpret_cast<MSLLHOOKSTRUCT*>(lParam);
        if (ms && ms->dwExtraInfo != kEzMagic) {
            g_lastUserMouseMs.store(GetTickCount64(), std::memory_order_relaxed);
        }
    }
    return CallNextHookEx(nullptr, nCode, wParam, lParam);
}

static DWORD WINAPI MouseHookThread(LPVOID) {
    g_hookTid.store(GetCurrentThreadId());
    HHOOK hk = SetWindowsHookExW(WH_MOUSE_LL, LowLevelMouseProc, g_hMod, 0);
    MSG msg{};
    while (g_running.load() && GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    if (hk) UnhookWindowsHookEx(hk);
    return 0;
}

static DWORD WINAPI TrackerThread(LPVOID) {
    std::wstring iniPath = ModuleDir() + L"ezTrack_Plugin.ini";
    FILETIME lastIniTime{};
    Config cfg = LoadConfig(iniPath, lastIniTime);

    HMODULE xiMod = LoadLibraryA("xinput1_4.dll");
    if (!xiMod) xiMod = LoadLibraryA("xinput9_1_0.dll");
    PF_XInputGetState xiGet = xiMod ? (PF_XInputGetState)GetProcAddress(xiMod, "XInputGetState") : nullptr;

    HANDLE ftMap = nullptr;
    const FTData* ftView = nullptr;
    auto connect = [&]() {
        if (!ftView) {
            ftMap = OpenFileMappingA(FILE_MAP_READ, FALSE, "FT_SharedMem");
            if (ftMap) ftView = (const FTData*)MapViewOfFile(ftMap, FILE_MAP_READ, 0, 0, sizeof(FTData));
        }
    };
    connect();

    HANDLE hTimer = CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
    auto wait2ms = [&]() {
        if (hTimer) {
            LARGE_INTEGER due{};
            due.QuadPart = -20000LL;
            if (SetWaitableTimer(hTimer, &due, 0, nullptr, nullptr, FALSE)) {
                WaitForSingleObject(hTimer, 10);
                return;
            }
        }
        Sleep(2);
    };

    constexpr float kRadToDeg = 180.0f / 3.14159265f;
    bool enabled = true, wasToggle = false, wasCenter = false, hasTarget = false;
    uint32_t lastFrameId = 0;
    float targetYaw = 0, targetPitch = 0, currYaw = 0, currPitch = 0;
    float velYaw = 0, velPitch = 0, smoothVelY = 0, smoothVelP = 0, avgCamPeriodSec = 0.033f;
    float accX = 0, accY = 0, intentWeight = 1.0f;
    int tickCount = 0, cooldownTicks = 0, staleTicks = 0;

    LARGE_INTEGER qpcFreq{}, prevQpc{}, lastCamQpc{};
    QueryPerformanceFrequency(&qpcFreq);
    QueryPerformanceCounter(&prevQpc);
    lastCamQpc = prevQpc;

    while (g_running.load()) {
        LARGE_INTEGER nowQpc{};
        QueryPerformanceCounter(&nowQpc);
        float dt = std::clamp((float)((double)(nowQpc.QuadPart - prevQpc.QuadPart) / (double)qpcFreq.QuadPart), 0.0005f, 0.05f);
        prevQpc = nowQpc;
        uint64_t nowMs = GetTickCount64();

        if (++tickCount >= 250) {
            tickCount = 0;
            WIN32_FILE_ATTRIBUTE_DATA fad{};
            if (GetFileAttributesExW(iniPath.c_str(), GetFileExInfoStandard, &fad) &&
                CompareFileTime(&fad.ftLastWriteTime, &lastIniTime) != 0) {
                cfg = LoadConfig(iniPath, lastIniTime);
            }
            if (!ftView) connect();
        }

        if (!ftView) { wait2ms(); continue; }

        bool focused = true;
        if (cfg.onlyFocused) {
            DWORD fgPid = 0;
            GetWindowThreadProcessId(GetForegroundWindow(), &fgPid);
            focused = (fgPid == GetCurrentProcessId());
        }

        if (focused) {
            bool toggleDown = (GetAsyncKeyState(cfg.toggleVk) & 0x8000) != 0;
            if (toggleDown && !wasToggle) {
                enabled = !enabled;
                hasTarget = false;
                velYaw = velPitch = smoothVelY = smoothVelP = accX = accY = 0.0f;
            }
            wasToggle = toggleDown;

            bool centerDown = (GetAsyncKeyState(cfg.centerVk) & 0x8000) != 0;
            if (centerDown && !wasCenter) {
                cooldownTicks = 100;
                hasTarget = false;
                velYaw = velPitch = smoothVelY = smoothVelP = accX = accY = 0.0f;
            }
            wasCenter = centerDown;
        } else {
            wasToggle = false;
            wasCenter = false;
        }

        bool clutchHeld = focused && (cfg.clutchVk > 0) && ((GetAsyncKeyState(cfg.clutchVk) & 0x8000) != 0);
        bool manualAiming = (nowMs - g_lastUserMouseMs.load(std::memory_order_relaxed)) < 300;

        if (xiGet && focused) {
            XINPUT_STATE_LITE xs{};
            for (uint32_t i = 0; i < 4; ++i) {
                if (xiGet(i, &xs) == 0) {
                    if (cfg.padClutchMask != 0 && (xs.Gamepad.wButtons & cfg.padClutchMask) == cfg.padClutchMask)
                        clutchHeld = true;
                    if (std::abs(xs.Gamepad.sThumbRX) > 5000 || std::abs(xs.Gamepad.sThumbRY) > 5000 || xs.Gamepad.bLeftTrigger > 60)
                        manualAiming = true;
                }
            }
        }
        if (cooldownTicks > 0) --cooldownTicks;

        float yawDeg   = -ftView->Yaw   * kRadToDeg;
        float pitchDeg =  ftView->Pitch * kRadToDeg;
        uint32_t frameId = ftView->DataID;

        if (frameId != lastFrameId) {
            lastFrameId = frameId;
            staleTicks = 0;
            float camGap = (float)((double)(nowQpc.QuadPart - lastCamQpc.QuadPart) / (double)qpcFreq.QuadPart);
            lastCamQpc = nowQpc;
            if (camGap >= 0.008f && camGap <= 0.120f) {
                avgCamPeriodSec = avgCamPeriodSec * 0.75f + camGap * 0.25f;
            }

            if (!hasTarget || std::fabs(yawDeg - targetYaw) > cfg.maxJumpDeg || std::fabs(pitchDeg - targetPitch) > cfg.maxJumpDeg) {
                targetYaw = currYaw = yawDeg;
                targetPitch = currPitch = pitchDeg;
                velYaw = velPitch = smoothVelY = smoothVelP = 0.0f;
                hasTarget = true;
            } else {
                targetYaw = yawDeg;
                targetPitch = pitchDeg;
                float span = std::clamp(avgCamPeriodSec * 1.25f, 0.025f, 0.110f);
                velYaw   = (targetYaw   - currYaw)   / span;
                velPitch = (targetPitch - currPitch) / span;
            }
        } else if (++staleTicks > 250) {
            velYaw = velPitch = 0.0f;
            if (staleTicks > 1000) hasTarget = false;
        }

        bool cursorShowing = false;
        if (cfg.freezeOnCursor) {
            CURSORINFO ci{};
            ci.cbSize = sizeof(ci);
            if (GetCursorInfo(&ci)) cursorShowing = (ci.flags & CURSOR_SHOWING) != 0;
        }

        if (!enabled || !focused || cursorShowing || clutchHeld || cooldownTicks > 0 || !hasTarget) {
            currYaw = targetYaw;
            currPitch = targetPitch;
            velYaw = velPitch = smoothVelY = smoothVelP = accX = accY = 0.0f;
        } else {
            float targetIntent = (cfg.autoYieldOnAim && manualAiming) ? 0.15f : 1.0f;
            intentWeight += (targetIntent - intentWeight) * std::min(1.0f, dt * 10.0f);

            float dYaw = velYaw * dt;
            float remY = targetYaw - currYaw;
            if (std::fabs(dYaw) >= std::fabs(remY) || (dYaw * remY <= 0.0f)) {
                dYaw = remY;
                velYaw = 0.0f;
            }
            currYaw += dYaw;

            float dPitch = velPitch * dt;
            float remP = targetPitch - currPitch;
            if (std::fabs(dPitch) >= std::fabs(remP) || (dPitch * remP <= 0.0f)) {
                dPitch = remP;
                velPitch = 0.0f;
            }
            currPitch += dPitch;

            float rawVelY = dYaw / dt;
            float rateY = (std::fabs(rawVelY) >= std::fabs(smoothVelY)) ? cfg.startEaseRate : cfg.stopEaseRate;
            smoothVelY += (rawVelY - smoothVelY) * (1.0f - std::exp(-dt * rateY));

            float rawVelP = dPitch / dt;
            float rateP = (std::fabs(rawVelP) >= std::fabs(smoothVelP)) ? cfg.startEaseRate : cfg.stopEaseRate;
            smoothVelP += (rawVelP - smoothVelP) * (1.0f - std::exp(-dt * rateP));

            float outDYaw   = smoothVelY * dt;
            float outDPitch = smoothVelP * dt;

            float spdDeg = std::sqrt(smoothVelY * smoothVelY + smoothVelP * smoothVelP);
            float accelGain = 1.0f + cfg.accel * std::min(spdDeg / 55.0f, 1.5f);

            accX += outDYaw   * cfg.sensYawDeg   * accelGain * intentWeight;
            accY += outDPitch * cfg.sensPitchDeg * accelGain * intentWeight * (cfg.invertY ? -1.0f : 1.0f);

            LONG dx = (LONG)accX;
            LONG dy = (LONG)accY;
            accX -= (float)dx;
            accY -= (float)dy;
            if (dx != 0 || dy != 0) {
                INPUT inp{};
                inp.type = INPUT_MOUSE;
                inp.mi.dx = dx;
                inp.mi.dy = dy;
                inp.mi.dwFlags = MOUSEEVENTF_MOVE;
                inp.mi.dwExtraInfo = kEzMagic;
                SendInput(1, &inp, sizeof(INPUT));
            }
        }
        wait2ms();
    }

    if (hTimer) CloseHandle(hTimer);
    if (xiMod) FreeLibrary(xiMod);
    if (ftView) UnmapViewOfFile(ftView);
    if (ftMap) CloseHandle(ftMap);
    return 0;
}

BOOL APIENTRY DllMain(HMODULE hMod, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_hMod = hMod;
        DisableThreadLibraryCalls(hMod);
        CreateThread(nullptr, 0, MouseHookThread, nullptr, 0, nullptr);
        CreateThread(nullptr, 0, ToastThread, nullptr, 0, nullptr);
        CreateThread(nullptr, 0, TrackerThread, nullptr, 0, nullptr);
    } else if (reason == DLL_PROCESS_DETACH) {
        g_running.store(false);
        DWORD tid = g_hookTid.load();
        if (tid) PostThreadMessageW(tid, WM_QUIT, 0, 0);
    }
    return TRUE;
}