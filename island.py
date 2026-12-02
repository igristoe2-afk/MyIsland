"""Call Island: плавающий «остров» со звонками для Windows.
Звонок = приложение, которое сейчас использует микрофон (Windows хранит это в реестре)."""
import base64, io, ctypes, json, math, os, random, re, struct, subprocess, sys, threading, time, winreg, winsound, zlib
import tkinter as tk
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageGrab, ImageTk
from tkinter import messagebox
from ctypes import wintypes

KEY = "#010101"   # этот цвет Tk делает прозрачным
CAP = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
CFG = os.path.join(os.environ.get("APPDATA", "."), "CallIsland.json")
IGNORE = ("obs", "audiodg", "recorder", "voicemod", "nvidia")   # части имён exe, которые не считаем звонками
APPS = [("telegram", "Telegram", "#2AABEE"), ("max", "MAX", "#7B3FF2"), ("whatsapp", "WhatsApp", "#25D366"),
        ("discord", "Discord", "#5865F2"), ("zoom", "Zoom", "#2D8CFF"), ("teams", "Teams", "#6264A7"),
        ("skype", "Skype", "#00AFF0"), ("viber", "Viber", "#7360F2"), ("vk", "VK", "#0077FF"),
        ("chrome", "Браузер", "#F4B400"), ("msedge", "Браузер", "#0F9D58"), ("firefox", "Браузер", "#FF7139"),
        ("yandex", "Браузер", "#FC3F1D"), ("browser", "Браузер", "#FC3F1D"), ("opera", "Браузер", "#FF1B2D")]
BROWSERS = ("chrome", "msedge", "firefox", "yandex", "browser", "opera", "brave")
SUFFIX = re.compile(r"\s*[-–—|]\s*(Google Chrome|Microsoft.{0,3}Edge|Mozilla Firefox|Яндекс.*|Opera|Brave|Telegram.*|Discord|MAX|WhatsApp)\s*$", re.I)
GENERIC = ("telegram", "max", "whatsapp", "discord", "zoom", "skype", "viber", "teams")

u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
u32.EnumWindows.argtypes = [ENUM, wintypes.LPARAM]
u32.IsWindowVisible.argtypes = [wintypes.HWND]
u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.GetParent.argtypes = [wintypes.HWND]; u32.GetParent.restype = wintypes.HWND
u32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]


def users(cap):
    """{имя_ключа: время_начала FILETIME} приложений, которые сейчас используют capability (microphone, webcam...)."""
    out = {}
    def scan(key):
        i = 0
        while True:
            try: name = winreg.EnumKey(key, i)
            except OSError: break
            i += 1
            if name == "NonPackaged": scan(winreg.OpenKey(key, name)); continue
            try:
                k = winreg.OpenKey(key, name)
                start = winreg.QueryValueEx(k, "LastUsedTimeStart")[0]
                stop = winreg.QueryValueEx(k, "LastUsedTimeStop")[0]
            except OSError: continue
            if start and stop == 0: out[name] = start
    try: scan(winreg.OpenKey(winreg.HKEY_CURRENT_USER, CAP + "\\" + cap))
    except OSError: pass
    return out


RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"

def autostart_on():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k: winreg.QueryValueEx(k, "CallIsland"); return True
    except OSError: return False

def autostart_set(on):
    if getattr(sys, "frozen", False): cmd = f'"{sys.executable}"'
    else: cmd = f'"{sys.executable.replace("python.exe", "pythonw.exe")}" "{os.path.abspath(__file__)}"'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        if on: winreg.SetValueEx(k, "CallIsland", 0, winreg.REG_SZ, cmd)
        else:
            try: winreg.DeleteValue(k, "CallIsland")
            except OSError: pass


_ep = []

def mic_dev():
    from pycaw.pycaw import AudioUtilities
    try: dev = AudioUtilities.GetMicrophone()
    except Exception: dev = AudioUtilities.GetDeviceEnumerator().GetDefaultAudioEndpoint(1, 1)
    return getattr(dev, "_dev", dev)


_meter, _meter2 = [], []

def mic_level():
    """Пиковая громкость микрофона 0..1 или None, если датчик недоступен."""
    try:
        if not _meter:
            from pycaw.api.endpointvolume import IAudioMeterInformation
            from comtypes import CLSCTX_ALL
            _meter.append(ctypes.cast(mic_dev().Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None), ctypes.POINTER(IAudioMeterInformation)))
        return _meter[0].GetPeakValue()
    except Exception: _meter.clear(); return None


def render_level():
    """Пиковая громкость динамиков (голос собеседника) 0..1 или None."""
    try:
        if not _meter2:
            from pycaw.api.endpointvolume import IAudioMeterInformation
            from pycaw.pycaw import AudioUtilities
            from comtypes import CLSCTX_ALL
            dev = AudioUtilities.GetSpeakers()
            dev = getattr(dev, "_dev", dev)
            _meter2.append(ctypes.cast(dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None), ctypes.POINTER(IAudioMeterInformation)))
        return _meter2[0].GetPeakValue()
    except Exception: _meter2.clear(); return None


def mic_ep():
    if not _ep:
        from pycaw.pycaw import IAudioEndpointVolume
        from comtypes import CLSCTX_ALL
        dev = mic_dev()
        _ep.append(ctypes.cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), ctypes.POINTER(IAudioEndpointVolume)))
    return _ep[0]

def mic_muted():
    try: return bool(mic_ep().GetMute())
    except Exception: _ep.clear(); return None

def toggle_mute():
    try: ep = mic_ep(); ep.SetMute(0 if ep.GetMute() else 1, None); return True
    except Exception: _ep.clear(); return False


shell32, gdi32 = ctypes.windll.shell32, ctypes.windll.gdi32

class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xH", wintypes.DWORD), ("yH", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]

class BMI(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG), ("planes", wintypes.WORD),
                ("bpp", wintypes.WORD), ("comp", wintypes.DWORD), ("img", wintypes.DWORD), ("xp", wintypes.LONG),
                ("yp", wintypes.LONG), ("used", wintypes.DWORD), ("imp", wintypes.DWORD)]

shell32.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), wintypes.UINT]
u32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
u32.DestroyIcon.argtypes = [wintypes.HICON]
u32.GetDC.argtypes = [wintypes.HWND]; u32.GetDC.restype = wintypes.HDC
u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(BMI), wintypes.UINT]


THEMES = {"none": ("#0b0b0f", "#2a2a30"), "newyear": ("#0a1020", "#3DDC84"), "halloween": ("#150a02", "#FF8A00"),
          "valentine": ("#16070f", "#FF5C8D"), "spring": ("#120a10", "#FFB7D5"), "space": ("#05051a", "#7B6CFF")}
THEME_NAMES = [("auto", "Авто по дате"), ("none", "Без украшений"), ("newyear", "Новый год"), ("halloween", "Хеллоуин"),
               ("valentine", "14 февраля"), ("spring", "Весна"), ("space", "Космос")]


VOICES = [("wave", "Волна"), ("cat", "Кот"), ("robot", "Робот"), ("snowman", "Снеговик"),
          ("panda", "Панда"), ("ghost", "Привидение"), ("dragon", "Дракон"), ("off", "Без героя")]


def voice(cv, kind, x, y, r, lv, t, state="idle", bump=0):
    """Герой. state: sleep, yawn, idle, talk (говорите вы), listen (говорит собеседник); lv 0..1 — громкость; bump — подпрыгивание."""
    if kind == "off": return
    y -= bump
    w, closed = max(1, r * .1), state in ("sleep", "yawn")
    mo = lv if state == "talk" else .12 if state == "listen" else .9 if state == "yawn" else 0
    if kind == "wave":
        for i, dx in enumerate((-1, 0, 1)):
            hh = r * (.18 if closed else .22 if state == "idle" else .22 + 1.3 * lv * (.55 + .45 * math.sin(t * 11 + i * 2.1)))
            bx = x + dx * r * .65
            rrect(cv, bx - r * .2, y - hh, bx + r * .2, y + hh, r * .2, fill="#4a4a52" if closed else "#4DA3FF" if state == "listen" else "#FF8A1F")
    else:
        def eyes(dx, dy, rad, col):
            k = 1.35 if state == "listen" else 1
            for sx in (-1, 1):
                ex, ey = x + sx * dx, y + dy
                if closed: cv.create_line(ex - rad, ey, ex + rad, ey, fill=col, width=w)
                else: cv.create_oval(ex - rad * k, ey - rad * 1.3 * k, ex + rad * k, ey + rad * 1.3 * k, fill=col, outline="")
        def mouth(my, half, col="#5a1f1f"): cv.create_oval(x - half, y + r * my, x + half, y + r * (my + .08 + .5 * mo), fill=col, outline="")
        if kind == "cat":
            ear = 1.35 + (.2 + .05 * math.sin(t * 10) if state == "listen" else 0)
            for sx in (-1, 1): cv.create_polygon(x + sx * r * .9, y - r * .1, x + sx * r * .75, y - r * ear, x + sx * r * .1, y - r * .8, fill="#F5A55C")
            cv.create_oval(x - r, y - r * .85, x + r, y + r * .85, fill="#F5A55C", outline="")
            eyes(r * .4, -r * .2, r * .1, "#222")
            cv.create_oval(x - r * .1, y - r * .02, x + r * .1, y + r * .12, fill="#FF8FA3", outline="")
            mouth(.22, r * .25)
        elif kind == "robot":
            p = r * (.13 + (.07 * math.sin(t * 12) if state == "listen" else 0))
            cv.create_line(x, y - r * .8, x, y - r * 1.25, fill="#9AA4B2", width=w)
            cv.create_oval(x - p, y - r * 1.27 - p, x + p, y - r * 1.27 + p, fill="#4a2020" if closed else "#FF3B30", outline="")
            rrect(cv, x - r, y - r * .8, x + r, y + r * .85, r * .25, fill="#9AA4B2")
            for sx in (-1, 1):
                ex = x + sx * r * .45
                if closed: cv.create_line(ex - r * .17, y - r * .25, ex + r * .17, y - r * .25, fill="#2a6b44", width=w)
                else: cv.create_rectangle(ex - r * .17, y - r * (.55 if state == "listen" else .4), ex + r * .17, y - r * .1,
                                          fill="#4DA3FF" if state == "listen" else "#3DDC84", outline="")
            cv.create_rectangle(x - r * .5, y + r * .2, x + r * .5, y + r * (.28 + .5 * mo), fill="#222", outline="")
        elif kind == "snowman":
            cv.create_oval(x - r * .6, y - r * .15, x + r * .6, y + r * 1.05, fill="white", outline="#C9D6E8")
            cv.create_oval(x - r * .5, y - r * .9, x + r * .5, y + r * .1, fill="white", outline="#C9D6E8")
            cv.create_rectangle(x - r * .55, y - r * 1.1, x + r * .55, y - r * .88, fill="#222", outline="")
            cv.create_rectangle(x - r * .32, y - r * 1.5, x + r * .32, y - r * 1.08, fill="#222", outline="")
            cv.create_line(x - r * .45, y + r * .12, x + r * .45, y + r * .12, fill="#E5383B", width=max(2, r * .22))
            eyes(r * .2, -r * .55, r * .06, "#222")
            cv.create_polygon(x, y - r * .42, x + r * .55, y - r * .33, x, y - r * .27, fill="#FF8A1F")
            cv.create_oval(x - r * .15, y - r * .2, x + r * .15, y - r * (.14 - .2 * mo), fill="#5a1f1f", outline="")
        elif kind == "panda":
            for sx in (-1, 1): cv.create_oval(x + sx * r * .75 - r * .3, y - r * .95, x + sx * r * .75 + r * .3, y - r * .45, fill="#222", outline="")
            cv.create_oval(x - r, y - r * .85, x + r, y + r * .85, fill="white", outline="#ddd")
            for sx in (-1, 1): cv.create_oval(x + sx * r * .42 - r * .24, y - r * .5, x + sx * r * .42 + r * .24, y + r * .05, fill="#222", outline="")
            eyes(r * .42, -r * .22, r * .07, "white")
            cv.create_oval(x - r * .12, y, x + r * .12, y + r * .15, fill="#222", outline="")
            mouth(.27, r * .22)
        elif kind == "ghost":
            cv.create_polygon(x - r * .8, y + r * .9, x - r * .8, y - r * .1, x - r * .6, y - r * .7, x, y - r, x + r * .6, y - r * .7, x + r * .8, y - r * .1,
                              x + r * .8, y + r * .9, x + r * .53, y + r * .65, x + r * .27, y + r * .9, x, y + r * .65, x - r * .27, y + r * .9,
                              x - r * .53, y + r * .65, fill="#F2F4FF")
            eyes(r * .3, -r * .2, r * .1, "#222")
            mouth(.15, r * .17, "#555")
        elif kind == "dragon":
            for sx in (-1, 1): cv.create_polygon(x + sx * r * .45, y - r * .6, x + sx * r * .5, y - r * 1.25, x + sx * r * .8, y - r * .5, fill="#FFD93D")
            cv.create_oval(x - r, y - r * .85, x + r, y + r * .85, fill="#4CC38A", outline="")
            eyes(r * .4, -r * .2, r * .1, "#222")
            for sx in (-1, 1): cv.create_oval(x + sx * r * .22 - r * .05, y + r * .05, x + sx * r * .22 + r * .05, y + r * .15, fill="#1d6b4b", outline="")
            mouth(.3, r * .3, "#7a1f1f")
    if state == "sleep":
        for i in range(2):
            q = (t * .5 + i * .5) % 1
            cv.create_text(x + r * (1.1 + .3 * q), y - r * (.3 + .9 * q), text="z", fill="#8E8E93", font=("Segoe UI", max(1, round(r * (.4 + .2 * i)))))
    elif state == "listen" and kind != "wave":
        for k in (0, 1):
            rr = r * (1.2 + .25 * k + .06 * math.sin(t * 8))
            for st in (-35, 145): cv.create_arc(x - rr, y - rr, x + rr, y + rr, start=st, extent=70, style="arc", outline="#4DA3FF", width=w)


def decor_back(cv, th, w, h, t, s):
    """Украшения под содержимым: снег, сердечки, лепестки, звёзды, летучие мыши."""
    g = {"newyear": ("❄", "#DCEBFF", 16, 1), "valentine": ("♥", "#FF5C8D", 9, -1),
         "spring": ("✿", "#FFB7D5", 12, 1), "space": ("✦", "#B7B0FF", 14, 0)}.get(th)
    if g:
        ch, col, n, d = g
        for i in range(n):
            if d == 0 and math.sin(t * 2 + i) < 0: continue   # мерцание звёзд
            x = (i * 53 % 97) / 97 * w + (math.sin(t + i) * 4 * s if d else 0)
            y = (i * 31 % 89) / 89 * h + d * t * 14 * s
            cv.create_text(x, y % h, text=ch, fill=col, font=("Segoe UI Symbol", max(1, round((7 + i % 3 * 2) * s))))
    elif th == "halloween":
        for i in range(2):
            x = (t * 35 * s + i * w / 2) % (w + 40 * s) - 20 * s
            y, fl = h * (.35 + .3 * i) + math.sin(t * 2 + i) * 5 * s, math.sin(t * 14) * 4 * s
            cv.create_polygon(x, y, x - 9 * s, y - fl - 3 * s, x - 4 * s, y + 2 * s, x, y + 3 * s,
                              x + 4 * s, y + 2 * s, x + 9 * s, y - fl - 3 * s, fill="#8a5bd6")


def decor_front(cv, th, w, h, t, s):
    """Украшения поверх: гирлянда и тыква."""
    if th == "newyear":
        n = max(6, int(w / (28 * s)))
        for i in range(n):
            x, y = 14 * s + i * (w - 28 * s) / (n - 1), 4 * s + (3 * s if i % 2 else 0)
            col = ("#FF4D4D", "#FFD93D", "#3DDC84", "#4DA3FF")[i % 4] if (int(t * 2) + i) % 2 else "#3a3a3a"
            cv.create_oval(x - 3 * s, y - 3 * s, x + 3 * s, y + 3 * s, fill=col, outline="")
    elif th == "halloween":
        x, y, r = w - 18 * s, 15 * s, 9 * s
        cv.create_oval(x - r, y - r * .85, x + r, y + r * .85, fill="#FF8A00", outline="#B34700")
        for sx in (-1, 1):
            cv.create_polygon(x + sx * 5 * s, y - 2 * s, x + sx * 2 * s, y - 2 * s, x + sx * 3.5 * s, y - 5 * s, fill="#1a0a00")
        cv.create_line(x - 4 * s, y + 3 * s, x - 2 * s, y + 5 * s, x, y + 3 * s, x + 2 * s, y + 5 * s, x + 4 * s, y + 3 * s, fill="#1a0a00")
        cv.create_line(x, y - r * .85, x + 2 * s, y - r - 2 * s, fill="#3DDC84", width=max(1, 2 * s))


MUSIC_EXE = ("spotify", "yandexmusic", "яндекс", "itunes", "aimp", "foobar", "vlc", "musicbee", "winamp", "applemusic")
NOT_TRACK = ("spotify", "spotify premium", "spotify free", "яндекс музыка", "yandex music", "itunes", "vlc media player", "aimp")


def music_now():
    """Трек из заголовка окна плеера (Spotify и т. п.) или None."""
    found = []
    def cb(h, _):
        try:
            n = u32.GetWindowTextLengthW(h) if u32.IsWindowVisible(h) else 0
            if n:
                pid = wintypes.DWORD(); u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                hp = k32.OpenProcess(0x1000, False, pid.value)
                if hp:
                    buf = ctypes.create_unicode_buffer(1024); size = wintypes.DWORD(1024)
                    k32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(size)); k32.CloseHandle(hp)
                    if any(m in buf.value.lower() for m in MUSIC_EXE):
                        t = ctypes.create_unicode_buffer(n + 1); u32.GetWindowTextW(h, t, n + 1)
                        title = re.sub(r"\s*[-–—]\s*(VLC media player|AIMP|foobar2000|iTunes)\s*$", "", t.value).strip()
                        if title and title.lower() not in NOT_TRACK: found.append(title)
        except Exception: pass
        return True
    u32.EnumWindows(ENUM(cb), 0)
    return found[0] if found else None


def media_key(vk):
    """Нажимает мультимедийную клавишу: 0xB1 назад, 0xB3 пауза/играть, 0xB0 вперёд."""
    u32.keybd_event(vk, 0, 0, 0); u32.keybd_event(vk, 0, 2, 0)


def png(w, h, rgba):
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def icon_png(path):
    """PNG с иконкой exe-файла (или None)."""
    n, big = u32.GetSystemMetrics(11), wintypes.HICON()
    if shell32.ExtractIconExW(path, 0, ctypes.byref(big), None, 1) < 1 or not big: return None
    ii = ICONINFO(); u32.GetIconInfo(big, ctypes.byref(ii))
    hdc, bmi = u32.GetDC(None), BMI(40, n, -n, 1, 32, 0, 0, 0, 0, 0, 0)
    col, msk = ctypes.create_string_buffer(n * n * 4), ctypes.create_string_buffer(n * n * 4)
    gdi32.GetDIBits(hdc, ii.hbmColor, 0, n, col, ctypes.byref(bmi), 0)
    gdi32.GetDIBits(hdc, ii.hbmMask, 0, n, msk, ctypes.byref(bmi), 0)
    u32.ReleaseDC(None, hdc); gdi32.DeleteObject(ii.hbmColor); gdi32.DeleteObject(ii.hbmMask); u32.DestroyIcon(big)
    px, m = bytearray(col.raw), msk.raw
    solid = not any(px[3::4])
    px[0::4], px[2::4] = px[2::4], px[0::4]   # BGRA -> RGBA
    if solid: px[3::4] = bytes(0 if m[i] else 255 for i in range(0, n * n * 4, 4))
    return png(n, n, bytes(px))


def windows_of(path):
    """Видимые окна процесса: [(hwnd, заголовок, площадь)]."""
    res, want = [], path.lower()
    def cb(h, _):
        try:
            n = u32.GetWindowTextLengthW(h) if u32.IsWindowVisible(h) else 0
            if n:
                pid = wintypes.DWORD(); u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                hp = k32.OpenProcess(0x1000, False, pid.value)
                if hp:
                    buf = ctypes.create_unicode_buffer(1024); size = wintypes.DWORD(1024)
                    k32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(size)); k32.CloseHandle(hp)
                    if buf.value.lower() == want:
                        t = ctypes.create_unicode_buffer(n + 1); u32.GetWindowTextW(h, t, n + 1)
                        r = wintypes.RECT(); u32.GetWindowRect(h, ctypes.byref(r))
                        res.append((h, t.value, max(1, (r.right - r.left) * (r.bottom - r.top))))
        except Exception: pass
        return True
    u32.EnumWindows(ENUM(cb), 0)
    return res


def contact(disp, wins):
    for _, t, _a in sorted(wins, key=lambda w: w[2]):
        c = SUFFIX.sub("", t).strip()
        if c and c.lower() != disp.lower() and c.lower() not in GENERIC: return c
    return ""


def try_uia(call, pat=None):
    """Ищем кнопку «Завершить/Сбросить/Положить трубку» в окнах приложения и нажимаем её."""
    try:
        import uiautomation as auto
        pat = re.compile(pat or HANG, re.I)
        with auto.UIAutomationInitializerInThread():
            for hwnd, _t, _a in call["wins"]:
                stack, seen = [(auto.ControlFromHandle(hwnd), 0)], 0
                while stack and seen < 3000:
                    c, d = stack.pop(); seen += 1
                    if c.ControlTypeName == "ButtonControl" and pat.search(c.Name or ""):
                        try: c.GetInvokePattern().Invoke()
                        except Exception: c.GetLegacyIAccessiblePattern().DoDefaultAction()
                        return "Готово"
                    if d < 14: stack.extend((ch, d + 1) for ch in c.GetChildren())
    except Exception: pass
    return None


def try_close(call):
    """Запасной вариант: закрыть отдельное маленькое окно звонка (для браузеров не делаем)."""
    if call["browser"] or len(call["wins"]) < 2: return None
    u32.PostMessageW(min(call["wins"], key=lambda w: w[2])[0], 0x0010, 0, 0)
    return "Закрыл окно звонка"


def rrect(cv, x1, y1, x2, y2, r, **kw):
    if hasattr(cv, "rounded"): return cv.rounded(x1, y1, x2, y2, r, **kw)
    p = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
         x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(p, smooth=True, **kw)


def fmt(sec):
    m, s = divmod(max(0, int(sec)), 60); h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


SS = 2          # во сколько раз рисуем крупнее, чтобы края были гладкими
_fonts = {}
NAMED = {"white": "#FFFFFF", "black": "#000000"}
MESSENGERS = ("telegram", "max", "whatsapp", "viber", "discord", "skype", "zoom", "teams", "vk")
HANG = r"заверш|сброс|положи|отклон|end call|hang ?up|leave|decline"
ANSWER = r"ответ|принять|answer|accept"


def get_font(kind, px):
    if (kind, px) not in _fonts:
        names = {"n": "segoeui.ttf", "b": "segoeuib.ttf", "s": "seguisym.ttf", "m": "consolab.ttf"}
        try: _fonts[(kind, px)] = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", names[kind]), max(1, int(px)))
        except Exception: _fonts[(kind, px)] = ImageFont.load_default()
    return _fonts[(kind, px)]


def col(c, k=1.0):
    c = NAMED.get(c, c)
    if not c: return None
    v = c.lstrip("#")
    if len(v) == 3: v = "".join(ch * 2 for ch in v)
    a = int(v[6:8], 16) if len(v) == 8 else 255
    return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16), int(a * k))


class Pen:
    """Холст с тем же набором методов, что у tk.Canvas, но с плавными краями: рисует в двойном размере и сжимает."""
    def __init__(self, w, h):
        self.w, self.h = int(w), int(h)
        self.im = Image.new("RGBA", (self.w * SS, self.h * SS), (0, 0, 0, 0)); self.d = ImageDraw.Draw(self.im)

    def box(self, x1, y1, x2, y2): return [min(x1, x2) * SS, min(y1, y2) * SS, max(x1, x2) * SS, max(y1, y2) * SS]
    def delete(self, *a): pass
    def result(self): return self.im.resize((self.w, self.h), Image.BOX)

    def create_oval(self, x1, y1, x2, y2, fill="", outline="", width=1, **kw):
        self.d.ellipse(self.box(x1, y1, x2, y2), fill=col(fill), outline=col(outline), width=max(1, int(width * SS)) if outline else 0)

    def create_rectangle(self, x1, y1, x2, y2, fill="", outline="", width=1, **kw):
        self.d.rectangle(self.box(x1, y1, x2, y2), fill=col(fill), outline=col(outline), width=max(1, int(width * SS)) if outline else 0)

    def rounded(self, x1, y1, x2, y2, r, fill="", outline="", width=1):
        r = max(0, min(r, abs(x2 - x1) / 2, abs(y2 - y1) / 2))
        self.d.rounded_rectangle(self.box(x1, y1, x2, y2), radius=r * SS, fill=col(fill), outline=col(outline), width=max(1, int(width * SS)) if outline else 0)

    def create_polygon(self, *pts, fill="", outline="", **kw):
        self.d.polygon([v * SS for v in pts], fill=col(fill), outline=col(outline))

    def create_line(self, *pts, fill="", width=1, **kw):
        self.d.line([v * SS for v in pts], fill=col(fill), width=max(1, int(width * SS)), joint="curve")

    def create_arc(self, x1, y1, x2, y2, start=0, extent=90, outline="", width=1, **kw):
        self.d.arc(self.box(x1, y1, x2, y2), -(start + extent), -start, fill=col(outline), width=max(1, int(width * SS)))

    def create_image(self, x, y, image=None, **kw):
        self.im.paste(image, (int(x * SS - image.width / 2), int(y * SS - image.height / 2)), image)

    def create_text(self, x, y, text="", fill="", font=("Segoe UI", 10), anchor="center", **kw):
        fam, size, wt = (tuple(font) + ("normal",))[:3]
        kind, px, runs = "m" if fam == "Consolas" else "b" if wt == "bold" else "n", size * 1.333 * SS, []
        for ch in str(text):
            sym = ord(ch) > 0x2000
            if runs and runs[-1][2] == sym: runs[-1][1] += ch
            else: runs.append([None, ch, sym])
        segs = []
        for _, txt, sym in runs:
            ft = get_font("s" if sym else kind, px); segs.append((ft, txt, self.d.textlength(txt, font=ft)))
        total = sum(sg[2] for sg in segs)
        x0 = x * SS - (total if anchor == "e" else total / 2 if anchor == "center" else 0)
        for ft, txt, wd in segs:
            try: self.d.text((x0, y * SS), txt, font=ft, fill=col(fill), anchor="lm")
            except Exception: self.d.text((x0, y * SS - px / 2), txt, font=ft, fill=col(fill))
            x0 += wd


def pen_photo(w, h, art, bg):
    p = Pen(w, h); art(p); r = p.result()
    im = Image.new("RGB", (w, h), bg); im.paste(r.convert("RGB"), mask=r.getchannel("A"))
    return ImageTk.PhotoImage(im)


def mic_icon(cv, x, y, r, muted):
    """Микрофон: овальная капсула, дуга-держатель и ножка."""
    cv.create_oval(x - r, y - r, x + r, y + r, fill="#FF9F0A" if muted else "#34353d")
    k, w = r / 3, max(1, r / 7)
    cv.rounded(x - k * .62, y - k * 1.75, x + k * .62, y + k * .55, k * .62, fill="white")
    cv.create_arc(x - k * 1.15, y - k * 1.05, x + k * 1.15, y + k * 1.25, start=180, extent=180, outline="white", width=w)
    cv.create_line(x, y + k * 1.25, x, y + k * 1.8, fill="white", width=w)
    cv.create_line(x - k * .55, y + k * 1.8, x + k * .55, y + k * 1.8, fill="white", width=w)
    if muted: cv.create_line(x - k * 1.4, y - k * 1.5, x + k * 1.4, y + k * 1.7, fill="#FF3B30", width=max(2, k * .38))


def audio_apps():
    """{имя_exe: путь} мессенджеров, которые прямо сейчас что-то воспроизводят (так звучит рингтон входящего)."""
    from pycaw.pycaw import AudioUtilities
    out = {}
    for ses in AudioUtilities.GetAllSessions():
        p = ses.Process
        if p and ses.State == 1:
            exe = p.name().lower()
            if any(m in exe for m in MESSENGERS):
                try: out[exe] = p.exe()
                except Exception: out[exe] = ""
    return out


BG, SIDE, CARD, CARD2, FG, DIM, ACC, BW = "#17181d", "#101114", "#22232b", "#2c2d36", "#ECECF1", "#8E8E93", "#5B8DEF", 640
COLORS = ("#0b0b0f", "#1c2541", "#3a0ca3", "#7b2cbf", "#9d0208", "#0b6e4f", "#f5f5f7")
TH_GLYPH = {"auto": "◌", "none": "○", "newyear": "❄", "halloween": "☠", "valentine": "♥", "spring": "✿", "space": "✦"}


def mix(a, b, t):
    A, B = col(a), col(b)
    return "#%02x%02x%02x" % tuple(int(A[i] + (B[i] - A[i]) * t) for i in range(3))


def rmask(w, h, r):
    m = Image.new("L", (int(w) * SS, int(h) * SS), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, int(w) * SS - 1, int(h) * SS - 1), radius=r * SS, fill=255)
    return m.resize((int(w), int(h)), Image.BOX)


def island_bg(c, s, w, h, raw, blur):
    """Фон острова: маска со скруглением и заливка (обычная или liquid glass)."""
    mask = rmask(w, h, min(c["radius"] * s, h / 2))
    base, white = Image.new("RGB", (w, h), c["color"]), Image.new("RGB", (w, h), "white")
    if c["style"] == "glass":
        g = Image.blend(blur, base, .12 + .4 * c["alpha"]) if blur else base
        sheen = ImageChops.invert(Image.linear_gradient("L").resize((w, h))).point(lambda v: int(max(0, v - 110) * .5))
        g = Image.composite(white, g, ImageChops.multiply(sheen, mask))
        rim = ImageChops.subtract(mask, mask.filter(ImageFilter.GaussianBlur(max(1, 5 * s)))).point(lambda v: int(min(255, v * 1.5) * .5))
        g = Image.composite(white, g, rim)
    else: g = Image.blend(raw, base, c["alpha"]) if raw else base
    return mask, g


def wallpaper(w, h):
    im = Image.new("RGB", (w, h)); d = ImageDraw.Draw(im)
    stops = ("#243b8f", "#7b4fc9", "#ef8e7d")
    for x in range(w):
        t = x / (w - 1) * 2; i = min(1, int(t)); d.line([(x, 0), (x, h)], fill=mix(stops[i], stops[i + 1], t - i))
    return im


class Settings:
    """Окно настроек: сглаженные карточки, ползунки и переключатели, живой предпросмотр острова."""
    def __init__(self, isl):
        self.i, self.cfg, self.page, self.hv, self.sw = isl, isl.cfg, 0, None, {}
        w = self.w = tk.Toplevel(isl.root)
        w.title("Call Island — настройки"); w.geometry("930x700"); w.configure(bg=BG); w.update_idletasks()
        for attr in (20, 19):   # тёмный заголовок окна
            try: ctypes.windll.dwmapi.DwmSetWindowAttribute(u32.GetParent(w.winfo_id()) or w.winfo_id(), attr, ctypes.byref(ctypes.c_int(1)), 4)
            except Exception: pass
        side = tk.Frame(w, bg=SIDE, width=230); side.pack(side="left", fill="y"); side.pack_propagate(False)
        logo = self.canvas(side, 206, 70, SIDE, False); logo.pack(padx=12, pady=(10, 6))
        self.img(logo, 206, 70, lambda p: (p.rounded(10, 20, 54, 50, 15, fill=ACC), p.create_oval(18, 29, 28, 39, fill="white"),
                                           p.create_text(66, 35, anchor="w", text="Call Island", fill=FG, font=("Segoe UI", 15, "bold"))), SIDE)
        self.pages = [("Персонаж", "☺", "Кто живёт в острове", self.p_hero), ("Праздники", "❄", "Украшения острова", self.p_theme),
                      ("Вид", "◐", "Цвет, стекло, скругление", self.p_look), ("Звук и музыка", "♪", "Сигналы, плеер, реакции", self.p_sound),
                      ("Общее", "⚙", "Запуск, статистика, выход", self.p_main)]
        self.nav = []
        for i, (name, ic, _, _f) in enumerate(self.pages):
            c = self.canvas(side, 206, 46, SIDE); c.pack(padx=12, pady=1)
            c.bind("<Button-1>", lambda e, i=i: self.show(i))
            c.bind("<Enter>", lambda e, i=i: self.hover(i)); c.bind("<Leave>", lambda e: self.hover(None))
            self.nav.append(c)
        self.body = tk.Frame(w, bg=BG); self.body.pack(side="left", fill="both", expand=True, padx=30, pady=24)
        self.show(0)

    def canvas(self, parent, w, h, bg=CARD, hand=True):
        return tk.Canvas(parent, width=w, height=h, bg=bg, highlightthickness=0, cursor="hand2" if hand else "")

    def img(self, c, w, h, art, bg=CARD):
        c.img = pen_photo(w, h, art, bg); c.delete("all"); c.create_image(0, 0, anchor="nw", image=c.img)

    def hover(self, i): self.hv = i; self.draw_nav()

    def draw_nav(self):
        for i, c in enumerate(self.nav):
            name, ic, _, _f = self.pages[i]; sel, hv = i == self.page, i == self.hv
            def art(p, name=name, ic=ic, sel=sel, hv=hv):
                if sel or hv: p.rounded(0, 0, 206, 46, 14, fill="#262836" if sel else "#1b1c23")
                if sel: p.rounded(0, 12, 4, 34, 2, fill=ACC)
                p.create_text(26, 23, text=ic, fill=ACC if sel else DIM, font=("Segoe UI", 13))
                p.create_text(48, 23, anchor="w", text=name, fill=FG if sel or hv else "#B4B4BC", font=("Segoe UI", 11, "bold" if sel else "normal"))
            self.img(c, 206, 46, art, SIDE)

    def show(self, i):
        self.page, self.sw = i, {}
        for c in self.body.winfo_children(): c.destroy()
        self.draw_nav()
        tk.Label(self.body, text=self.pages[i][0], bg=BG, fg=FG, font=("Segoe UI", 22, "bold")).pack(anchor="w")
        tk.Label(self.body, text=self.pages[i][2], bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(anchor="w", pady=(0, 10))
        self.pv = self.canvas(self.body, BW, 124, BG, False); self.pv.pack(anchor="w", pady=(0, 8))
        self.preview(); self.pages[i][3]()

    def set(self, key, v):
        self.cfg[key] = v; self.i.apply(); self.preview()

    def preview(self):
        """Живой предпросмотр: остров на цветном фоне — стекло и цвет видны сразу."""
        c, W, H, iw, ih = self.cfg, BW, 124, 300, 48
        bg, x, y = wallpaper(W, H), (BW - 300) // 2, 38
        box = (x, y, x + iw, y + ih)
        raw, blur = bg.crop(box), bg.filter(ImageFilter.GaussianBlur(14)).crop(box)
        mask, g = island_bg(c, 1.0, iw, ih, raw, blur)
        pen = Pen(iw, ih); voice(pen, c["voice"], 30, ih / 2, 14, 0, time.time(), "idle")
        pen.create_text(56, ih / 2, anchor="w", text="Нет звонков · сегодня 12 мин", fill="#8E8E93", font=("Segoe UI", 10))
        res = pen.result(); g.paste(res.convert("RGB"), mask=res.getchannel("A")); bg.paste(g, (x, y), mask)
        out = Image.new("RGB", (W, H), BG); out.paste(bg, (0, 0), rmask(W, H, 18))
        self.pv.img = ImageTk.PhotoImage(out); self.pv.delete("all"); self.pv.create_image(0, 0, anchor="nw", image=self.pv.img)

    def row(self, title, desc=""):
        h = 74 if desc else 58
        c = self.canvas(self.body, BW, h, BG, False); c.pack(pady=3, anchor="w")
        self.img(c, BW, h, lambda p: p.rounded(0, 0, BW, h, 16, fill=CARD), BG)
        f = tk.Frame(c, bg=CARD); c.create_window(10, 6, anchor="nw", window=f, width=BW - 20, height=h - 12)
        t = tk.Frame(f, bg=CARD); t.place(x=8, rely=.5, anchor="w")
        tk.Label(t, text=title, bg=CARD, fg=FG, font=("Segoe UI", 11, "bold")).pack(anchor="w")
        if desc: tk.Label(t, text=desc, bg=CARD, fg=DIM, font=("Segoe UI", 9), wraplength=330, justify="left").pack(anchor="w")
        return f

    def button(self, parent, text, cmd, color="#3a3b45"):
        w = 34 + int(len(text) * 8)
        c = self.canvas(parent, w, 36); c.pack(side="right", padx=8)
        def draw(hv=False):
            self.img(c, w, 36, lambda p: (p.rounded(0, 0, w, 36, 18, fill=mix(color, "#ffffff", .14 if hv else 0)),
                                          p.create_text(w / 2, 18, text=text, fill="white", font=("Segoe UI", 10, "bold"))))
        c.bind("<Enter>", lambda e: draw(True)); c.bind("<Leave>", lambda e: draw()); c.bind("<Button-1>", lambda e: cmd()); draw()

    def toggle(self, title, key, desc="", hook=None):
        c = self.canvas(self.row(title, desc), 54, 30); c.pack(side="right", padx=8)
        st = {"p": 1.0 if self.cfg[key] else 0.0}
        def draw():
            q = st["p"]
            self.img(c, 54, 30, lambda p: (p.rounded(1, 2, 53, 28, 13, fill=mix("#4a4b55", ACC, q)), p.create_oval(5 + 24 * q, 5, 25 + 24 * q, 25, fill="white")))
        def step():   # плавное движение кружка
            tgt = 1.0 if self.cfg[key] else 0.0
            st["p"] = tgt if abs(tgt - st["p"]) < .03 else st["p"] + (tgt - st["p"]) * .4
            draw()
            if st["p"] != tgt: c.after(16, step)
        def click(_):
            self.cfg[key] = not self.cfg[key]; self.i.apply(); step()
            if hook: hook()
        c.bind("<Button-1>", click); draw()

    def slider(self, title, key, lo, hi, mul, desc=""):
        f = self.row(title, desc)
        c = self.canvas(f, 250, 30); c.pack(side="right", padx=(0, 8))
        lab = tk.Label(f, bg=CARD, fg=DIM, width=5, font=("Segoe UI", 10)); lab.pack(side="right")
        val, big = (lambda: self.cfg[key] * mul if mul > 1 else self.cfg[key]), [False]
        def draw():
            kx, r = 12 + (val() - lo) / (hi - lo) * 226, 11 if big[0] else 10
            def art(p):
                p.rounded(10, 12, 240, 18, 3, fill="#3a3b45"); p.rounded(10, 12, max(11, kx), 18, 3, fill=ACC)
                p.create_oval(kx - r - 2, 7, kx + r + 2, 7 + 2 * r + 4, fill="#00000066"); p.create_oval(kx - r, 5, kx + r, 5 + 2 * r, fill="white")
            self.img(c, 250, 30, art); lab.config(text=str(int(val())))
        def drag(e):
            v = lo + min(1, max(0, (e.x - 12) / 226)) * (hi - lo)
            self.set(key, v / mul if mul > 1 else int(v)); draw()
        def hv(on): big[0] = on; draw()
        c.bind("<Button-1>", lambda e: (hv(True), drag(e))); c.bind("<B1-Motion>", drag); c.bind("<ButtonRelease-1>", lambda e: hv(False)); draw()

    def segment(self, title, key, options, desc=""):
        c = self.canvas(self.row(title, desc), 260, 38); c.pack(side="right", padx=8)
        n = len(options)
        def draw():
            def art(p):
                p.rounded(0, 0, 260, 38, 19, fill="#363744")
                for i, (v, label) in enumerate(options):
                    sel, x0 = self.cfg[key] == v, 3 + i * 254 / n
                    if sel: p.rounded(x0, 3, x0 + 254 / n, 35, 16, fill=ACC)
                    p.create_text(x0 + 127 / n, 19, text=label, fill="white" if sel else DIM, font=("Segoe UI", 10, "bold"))
            self.img(c, 260, 38, art)
        def click(e): self.set(key, options[min(n - 1, int(e.x / 260 * n))][0]); draw()
        c.bind("<Button-1>", click); draw()

    def cards(self, items, cols, w, h, art_fn, key, hook):
        """Сетка карточек с подсветкой при наведении и выбором."""
        grid = tk.Frame(self.body, bg=BG); grid.pack(anchor="w")
        self.cd, self.cdh = {}, None
        def draw_all():
            for k, (c, lab) in self.cd.items():
                self.img(c, w, h, art_fn(k, lab, self.cfg[key] == k, self.cdh == k), BG)
        for n, (k, lab) in enumerate(items):
            c = self.canvas(grid, w, h, BG); c.grid(row=n // cols, column=n % cols, padx=4, pady=4)
            c.bind("<Button-1>", lambda e, k=k: (hook(k), draw_all()))
            c.bind("<Enter>", lambda e, k=k: (setattr(self, "cdh", k), draw_all())); c.bind("<Leave>", lambda e: (setattr(self, "cdh", None), draw_all()))
            self.cd[k] = (c, lab)
        draw_all()

    def p_hero(self):
        def art(k, lab, sel, hv):
            def a(p):
                p.rounded(1, 1, 147, 133, 18, fill=CARD2 if not hv else "#33343f", outline=ACC if sel else CARD2, width=2)
                if k == "off": p.create_text(74, 58, text="—", fill=DIM, font=("Segoe UI", 28))
                else: voice(p, k, 74, 62, 30, .6, 1.0, "talk")
                p.create_text(74, 114, text=lab, fill=FG, font=("Segoe UI", 10, "bold"))
            return a
        self.cards(VOICES, 4, 148, 134, art, "voice", lambda k: self.set("voice", k))

    def p_theme(self):
        def art(k, lab, sel, hv):
            edge = "#8E8E93" if k in ("auto", "none") else THEMES[k][1]
            def a(p):
                p.rounded(1, 1, 199, 71, 16, fill=CARD2 if not hv else "#33343f", outline=ACC if sel else CARD2, width=2)
                p.create_oval(16, 14, 54, 52, fill="#14151a", outline=edge, width=2.5)
                p.create_text(35, 33, text=TH_GLYPH[k], fill=edge, font=("Segoe UI", 15))
                p.create_text(68, 33, anchor="w", text=lab, fill=FG, font=("Segoe UI", 11, "bold"))
            return a
        self.cards(THEME_NAMES, 3, 202, 74, art, "theme", lambda k: self.set("theme", k))

    def p_look(self):
        self.segment("Стиль", "style", [("solid", "Обычный"), ("glass", "Liquid Glass")], "Стекло размывает то, что за островом")
        f = self.row("Цвет острова", "Готовый цвет или свой")
        self.button(f, "Свой…", self.custom_color)
        def draw_sw():
            for color, c in self.sw.items():
                sel = self.cfg["color"].lower() == color
                self.img(c, 30, 30, lambda p, color=color, sel=sel: p.create_oval(2, 2, 28, 28, fill=color, outline=ACC if sel else "#6a6b75", width=2.5 if sel else 1))
        for color in COLORS:
            c = self.canvas(f, 30, 30); c.pack(side="right", padx=2); self.sw[color] = c
            c.bind("<Button-1>", lambda e, color=color: (self.set("color", color), draw_sw()))
        self.draw_sw = draw_sw; draw_sw()
        self.slider("Прозрачность, %", "alpha", 20, 100, 100, "Фон прозрачнее, надписи остаются чёткими")
        self.slider("Скругление углов", "radius", 0, 100, 1, "Большое значение делает остров капсулой")
        self.slider("Размер, %", "scale", 50, 250, 100)

    def custom_color(self):
        from tkinter import colorchooser
        c = colorchooser.askcolor(self.cfg["color"], parent=self.w)[1]
        if c: self.set("color", c); self.draw_sw()

    def p_sound(self):
        self.toggle("Звуки событий", "sound", "Сигнал, когда звонок начался или закончился")
        self.toggle("Музыка в острове", "music", "Трек из Spotify и других плееров и кнопки управления")
        self.toggle("Реакции героя", "react", "Подпрыгивает по клику, зевает, когда долго нет звонков")
        self.toggle("Входящие звонки", "incoming", "Определяются по рингтону, иногда срабатывает на голосовые")

    def p_main(self):
        self.cfg["autostart"] = autostart_on()
        self.toggle("Запускать вместе с Windows", "autostart", hook=lambda: autostart_set(self.cfg["autostart"]))
        self.toggle("Прятать, когда нет звонков", "autohide", "Остров уезжает за верхний край, если стоит у верха")
        st = self.cfg["stats"]; day = lambda i: time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * i))
        self.row("Статистика звонков", f"Сегодня: {st.get(day(0), 0) // 60} мин · за 7 дней: {sum(st.get(day(i), 0) for i in range(7)) // 60} мин")
        self.button(self.row("Положение острова"), "Вернуть наверх", self.i.home)
        self.button(self.row("Выход"), "Выйти из Call Island", self.i.root.destroy, "#8a2f2f")


class Island:
    def __init__(self):
        try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception: pass
        self.cfg = {"cx": None, "y": 12, "scale": 1.0, "autohide": False, "stats": {}, "voice": "wave", "theme": "auto",
                    "color": "#0b0b0f", "alpha": 1.0, "radius": 30, "sound": True, "music": True, "react": True,
                    "style": "solid", "incoming": True}
        try: self.cfg.update(json.load(open(CFG, encoding="utf-8")))
        except Exception: pass
        if self.cfg.get("v", 0) < 4: self.cfg["alpha"], self.cfg["v"] = 1.0, 4
        r = self.root = tk.Tk()
        r.overrideredirect(True); r.attributes("-topmost", True)
        r.configure(bg=KEY); r.attributes("-transparentcolor", KEY)
        self.cv = tk.Canvas(r, bg=KEY, bd=0, highlightthickness=0); self.cv.pack()
        if self.cfg["cx"] is None: self.cfg["cx"] = r.winfo_screenwidth() // 2
        s = self.cfg["scale"]
        self.cur, self.hide, self.hover, self.drag = [290 * s, 46 * s], 1.0, False, None
        self.calls, self.ring, self.items, self.hits, self.seen, self.icons = [], [], [], [], {}, {}
        self.muted, self.msg, self.msg_t, self.alive, self.alive_t = None, "", 0, None, 0
        self.level, self.state, self.hold, self.retry = 0.0, "sleep", 0, [0, 0]
        self.last, self.tick_n, self.t_prev, self.slow_n = (0, 0, 0, 0), 0, time.time(), 0
        self.music, self.ready, self.bump_t, self.yawn_until, self.next_yawn, self.win = None, False, 0, 0, time.time() + 15, None
        self.since, self.expand, self.exp_until = {}, False, 0
        self.strip, self.busy, self.fails, self.photo, self.bg_cache = None, False, 0, None, None
        r.update_idletasks()
        try:   # исключаем остров из захвата экрана, чтобы «стекло» могло видеть то, что за ним
            hwnd = u32.GetParent(r.winfo_id()) or r.winfo_id()
            self.can_grab = bool(u32.SetWindowDisplayAffinity(hwnd, 0x11))
        except Exception: self.can_grab = False
        cv = self.cv
        cv.bind("<ButtonPress-1>", self.press); cv.bind("<B1-Motion>", self.move); cv.bind("<ButtonRelease-1>", self.release)
        cv.bind("<MouseWheel>", lambda e: self.zoom(1.1 if e.delta > 0 else 1 / 1.1))
        cv.bind("<Double-Button-1>", lambda e: self.open_settings())
        m = tk.Menu(r, tearoff=0)
        m.add_command(label="Настройки…", command=self.open_settings)
        m.add_separator(); m.add_command(label="Выход", command=r.destroy)
        cv.bind("<Button-3>", lambda e: m.tk_popup(e.x_root, e.y_root))
        self.slow(); self.frame()
    def apply(self): self.save()
    def open_settings(self):
        if self.win and self.win.w.winfo_exists(): self.win.w.lift(); return
        self.win = Settings(self)

    def beep(self, kind):
        if not self.cfg["sound"]: return
        seq = {"start": ((880, 70), (1175, 110)), "end": ((1175, 70), (784, 130)), "poke": ((988, 45),)}[kind]
        threading.Thread(target=lambda: [winsound.Beep(f, d) for f, d in seq], daemon=True).start()

    def poke(self):
        if self.cfg["react"]: self.bump_t = time.time(); self.beep("poke")

    def media_buttons(self, cv, w, h, s):
        y, q = h / 2, 6 * s
        for x, vk, kind in ((w - 108 * s, 0xB1, "prev"), (w - 72 * s, 0xB3, "pp"), (w - 36 * s, 0xB0, "next")):
            if kind == "pp":
                for dx in (-.8, .2): cv.create_rectangle(x + q * dx, y - q, x + q * (dx + .6), y + q, fill="white", outline="")
            else:
                d = 1 if kind == "next" else -1
                cv.create_polygon(x - d * q, y - q, x - d * q, y + q, x + d * q * .6, y, fill="white")
                cv.create_rectangle(x + d * q * .7, y - q, x + d * q, y + q, fill="white", outline="")
            self.hits.append((x - 14 * s, y - 14 * s, x + 14 * s, y + 14 * s, lambda v=vk: media_key(v)))

    def answer(self, call):
        threading.Thread(target=lambda: self.say(try_uia(call, ANSWER) or "Не вышло ответить, ответьте в приложении"), daemon=True).start()

    def ring_item(self, exe, path):
        name, color = next(((n, c) for sub, n, c in APPS if sub in exe), (exe.split(".")[0].capitalize(), "#8E8E93"))
        wins = windows_of(path) if path else []
        return {"key": "ring:" + exe, "name": name, "color": color, "start": 0, "wins": wins, "path": path, "who": contact(name, wins),
                "browser": False, "cam": False, "screen": False, "incoming": True}

    def refresh_strip(self):
        """Снимок экрана вокруг острова (чёткий и размытый) — для «стекла» и мягких краёв. Работает в фоне."""
        s = self.cfg["scale"]
        x0, y0 = max(0, int(self.cfg["cx"] - 420 * s)), max(0, int(self.cfg["y"] - 20 * s))
        try:
            raw = ImageGrab.grab(bbox=(x0, y0, x0 + int(840 * s), y0 + int(380 * s))).convert("RGB")
            blur = ImageEnhance.Color(raw.filter(ImageFilter.GaussianBlur(16 * s))).enhance(1.5)
            self.strip, self.fails = (time.time(), x0, y0, raw, blur), 0
        except Exception:
            self.fails += 1
            if self.fails > 3: self.can_grab = False
        self.busy = False

    def compose(self, content, w, h, x, y):
        """Фон острова (обычный или liquid glass) + нарисованное содержимое."""
        c, s, st = self.cfg, self.cfg["scale"], self.strip
        key = (w, h, x, y, c["style"], c["color"], c["alpha"], c["radius"], s, st and st[0])
        if not self.bg_cache or self.bg_cache[0] != key:
            raw = blur = None
            if st:
                box = (x - st[1], y - st[2], x - st[1] + w, y - st[2] + h); raw, blur = st[3].crop(box), st[4].crop(box)
            mask, g = island_bg(c, s, w, h, raw, blur)
            self.bg_cache = (key, mask, g, raw or Image.new("RGB", (w, h), KEY))
        _, mask, g, under = self.bg_cache
        out = g.copy(); out.paste(content.convert("RGB"), mask=content.getchannel("A"))
        out = Image.composite(out, under, mask)
        return Image.composite(out, Image.new("RGB", (w, h), KEY), mask.point(lambda v: 255 if v > 6 else 0))
    def save(self):
        try: json.dump(self.cfg, open(CFG, "w", encoding="utf-8"))
        except Exception: pass

    def say(self, text): self.msg, self.msg_t = text, time.time() + 4
    def note(self): return self.msg if time.time() < self.msg_t else ""

    def pick(self):
        self.cfg["voice"], self.cfg["theme"] = self.voice_var.get(), self.theme_var.get(); self.save()

    def theme(self):
        if self.cfg["theme"] != "auto": return self.cfg["theme"]
        d = time.localtime(); md = d.tm_mon * 100 + d.tm_mday
        return ("newyear" if md >= 1201 or md <= 110 else "halloween" if 1020 <= md <= 1102
                else "valentine" if 210 <= md <= 215 else "spring" if 301 <= md <= 310 else "none")

    def peak(self, fn, i):
        if time.time() < self.retry[i]: return None
        p = fn()
        if p is None: self.retry[i] = time.time() + 3; return None
        return min(1.0, (p ** 0.6) * 1.4)

    def update_voice(self):
        """sleep/yawn — звонков нет; idle — тишина или играет музыка; talk — говорите вы; listen — говорит собеседник или вам звонят."""
        now, tgt = time.time(), 0.0
        if not self.items:
            if self.music: self.state = "idle"
            elif self.cfg["react"] and now < self.yawn_until: self.state = "yawn"
            else:
                self.state = "sleep"
                if self.cfg["react"] and now > self.next_yawn: self.yawn_until, self.next_yawn = now + 2.4, now + random.uniform(20, 40)
        elif not self.calls: self.state, tgt = "listen", .4 + .3 * math.sin(now * 8)
        else:
            mic = 0.0 if self.muted else self.peak(mic_level, 0)
            spk = self.peak(render_level, 1) or 0.0
            if mic is None: mic = 0.15 + 0.5 * abs(math.sin(now * 6.1) * math.sin(now * 2.3))   # датчика нет: запасная анимация
            if mic > .25: self.state, self.hold, tgt = "talk", now + .35, mic
            elif spk > .08: self.state, self.hold, tgt = "listen", now + .35, spk
            elif now > self.hold: self.state = "idle"
        self.level += (tgt - self.level) * .5
    def toggle_auto(self):
        try: autostart_set(self.auto_var.get())
        except Exception: self.say("Не удалось изменить автозапуск")

    def toggle_hide(self): self.cfg["autohide"] = self.hide_var.get(); self.save()

    def show_stats(self):
        st = self.cfg["stats"]
        day = lambda i: time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * i))
        messagebox.showinfo("Статистика звонков", f"Сегодня: {st.get(day(0), 0) // 60} мин\nЗа 7 дней: {sum(st.get(day(i), 0) for i in range(7)) // 60} мин")

    def zoom(self, k):
        self.cfg["scale"] = 1.0 if k == 0 else min(3.0, max(0.5, self.cfg["scale"] * k)); self.save()

    def home(self):
        self.cfg["cx"], self.cfg["y"] = self.root.winfo_screenwidth() // 2, 12; self.save()

    def press(self, e):
        for x1, y1, x2, y2, fn in self.hits:
            if x1 <= e.x <= x2 and y1 <= e.y <= y2: self.drag = None; fn(); return
        self.drag = (e.x_root - self.cfg["cx"], e.y_root - self.cfg["y"])

    def move(self, e):
        if self.drag: self.cfg["cx"], self.cfg["y"] = e.x_root - self.drag[0], e.y_root - self.drag[1]

    def release(self, e):
        if self.drag: self.drag = None; self.save()

    def mute(self):
        self.muted = mic_muted() if toggle_mute() else None
        if self.muted is None: self.say("Не вышло переключить микрофон")

    def hang_up(self, call):
        def work(): self.say(try_uia(call) or try_close(call) or "Не вышло, завершите звонок в приложении")
        threading.Thread(target=work, daemon=True).start()

    def alive_set(self):
        if time.time() - self.alive_t > 5:
            self.alive_t = time.time()
            try:
                out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, creationflags=0x08000000).stdout
                self.alive = {l.split('","')[0].strip('"').lower() for l in out.decode("cp866", "ignore").splitlines() if l}
            except Exception: self.alive = None
        return self.alive

    def get_calls(self):
        alive, calls = self.alive_set(), []
        cams = users("webcam")
        scr = {**users("graphicsCaptureProgrammatic"), **users("graphicsCaptureWithoutBorder")}
        for key, start in users("microphone").items():
            np = "#" in key
            path = key.replace("#", "\\") if np else key
            exe = os.path.basename(path).lower() if np else key.lower()
            if any(x in exe for x in IGNORE): continue
            if np and alive is not None and exe not in alive: continue
            name, color = next(((n, c) for sub, n, c in APPS if sub in exe),
                               (os.path.splitext(exe)[0].split(".")[-1].capitalize(), "#8E8E93"))
            wins = windows_of(path) if np else []
            calls.append({"key": key, "name": name, "color": color, "start": start, "wins": wins, "path": path if np else "",
                          "who": contact(name, wins), "browser": any(b in exe for b in BROWSERS),
                          "cam": key in cams, "screen": key in scr})
        return sorted(calls, key=lambda c: c["start"])

    def track(self, calls):
        now, keys = time.time(), {c["key"]: c for c in calls}
        if self.ready:
            if any(k not in self.seen for k in keys): self.beep("start")
            if any(k not in keys for k in self.seen): self.beep("end")
        self.ready = True
        for k, c in list(self.seen.items()):
            if k not in keys:
                st, d = self.cfg["stats"], time.strftime("%Y-%m-%d")
                st[d] = st.get(d, 0) + int(max(0, now - (c["start"] / 1e7 - 11644473600)))
                for old in sorted(st)[:-14]: del st[old]
                del self.seen[k]; self.save()
        self.seen.update(keys)
    def slow(self):
        now = time.time()
        try: calls = self.get_calls()
        except Exception: calls = []
        self.track(calls); self.calls = calls
        self.muted = mic_muted() if calls else None
        act = {}
        if self.cfg["incoming"]:
            try: act = audio_apps()
            except Exception: pass
        self.since = {e: self.since.get(e, now) for e in act}
        busy = {os.path.basename(c["path"]).lower() for c in calls if c["path"]}
        self.ring = [self.ring_item(e, act[e]) for e, t0 in self.since.items() if now - t0 >= 1.2 and e not in busy]
        self.items = self.ring + self.calls
        self.slow_n += 1
        if self.slow_n % 2 == 0:
            try: self.music = music_now() if self.cfg["music"] and not self.items else None
            except Exception: self.music = None
        self.root.after(1000, self.slow)
    def icon(self, path):
        key = (path, round(self.cfg["scale"], 2))
        if not path: return None
        if key not in self.icons:
            img = None
            try:
                data = icon_png(path)
                if data: n = int(30 * self.cfg["scale"] * SS); img = Image.open(io.BytesIO(data)).convert("RGBA").resize((n, n), Image.LANCZOS)
            except Exception: pass
            self.icons[key] = img
        return self.icons[key]
    def target(self):
        s = self.cfg["scale"]
        if not self.items: return (390 if self.music else 290) * s, 46 * s
        return (420 if self.expand or self.ring else 340) * s, 66 * s * len(self.items) + 12 * s + (24 * s if self.note() else 0)
    def frame(self):
        now = time.time(); dt = min(.1, now - self.t_prev); self.t_prev = now
        k = 1 - math.exp(-dt * 14)   # плавность не зависит от частоты кадров
        s = self.cfg["scale"]
        px, py = self.root.winfo_pointerxy()
        zone = 10 * s if self.hide > .5 else self.cfg["y"] + self.cur[1] + 10 * s
        self.hover = abs(px - self.cfg["cx"]) < self.cur[0] / 2 and py <= zone
        if self.hover and self.hide < .5 and py >= self.cfg["y"] - 6 * s: self.exp_until = now + .35   # наведённая мышь раскрывает управление
        self.expand = now < self.exp_until
        tw, th = self.target()
        self.update_voice()
        for i, t in enumerate((tw, th)):
            self.cur[i] += (t - self.cur[i]) * k
            if abs(t - self.cur[i]) < 0.3: self.cur[i] = t
        near_top = self.cfg["y"] < 150 * s
        want = 1.0 if self.cfg["autohide"] and near_top and not self.items and not self.hover and not self.drag else 0.0
        self.hide += (want - self.hide) * k
        w, h = int(self.cur[0]), int(self.cur[1])
        x, y = int(self.cfg["cx"] - w / 2), int(self.cfg["y"] * (1 - self.hide) + (8 * s - h) * self.hide)
        st = self.strip
        if self.can_grab and not self.busy and (not st or now - st[0] > .8 or x < st[1] or y < st[2] or x + w > st[1] + st[3].width or y + h > st[2] + st[3].height):
            self.busy = True; threading.Thread(target=self.refresh_strip, daemon=True).start()
        pen = Pen(w, h); self.draw(pen, tw, th)
        self.photo = ImageTk.PhotoImage(self.compose(pen.result(), w, h, x, y))
        self.cv.config(width=w, height=h); self.cv.delete("all"); self.cv.create_image(0, 0, anchor="nw", image=self.photo)
        if (x, y, w, h) != self.last: self.root.geometry(f"+{x}+{y}"); self.last = (x, y, w, h)
        self.tick_n += 1
        if self.tick_n % 120 == 0: self.root.attributes("-topmost", True)
        self.root.after(16, self.frame)
    def draw(self, cv, tw, th):
        s, (w, h) = self.cfg["scale"], self.cur
        w, h, self.hits = int(w), int(h), []
        f = lambda n, wt="normal", fam="Segoe UI": (fam, max(1, round(n * s)), wt)
        thm, t, glass = self.theme(), time.time(), self.cfg["style"] == "glass"
        cv.rounded(1, 1, w - 1, h - 1, min(self.cfg["radius"] * s, h / 2),
                   outline="#FFFFFF59" if glass and thm == "none" else THEMES[thm][1], width=1.5 if glass or thm != "none" else 1)
        decor_back(cv, thm, w, h, t, s)
        note = self.note()
        bump = math.sin((t - self.bump_t) / .6 * math.pi) * 9 * s if t - self.bump_t < .6 else 0
        if not self.items:
            today = self.cfg["stats"].get(time.strftime("%Y-%m-%d"), 0)
            bob = abs(math.sin(t * 7)) * 3 * s if self.music else 0
            voice(cv, self.cfg["voice"], 28 * s, h / 2, 14 * s, 0, t, self.state, bump + bob)
            self.hits.append((10 * s, 0, 48 * s, h, self.poke))
            if self.music:
                cv.create_text(54 * s, h / 2, anchor="w", text="♪ " + self.music[:26], fill="#E8E8ED", font=f(10))
                self.media_buttons(cv, w, h, s)
            else:
                text = note or "Нет звонков" + (f" · сегодня {today // 60} мин" if today >= 60 else "")
                cv.create_text(54 * s, h / 2, anchor="w", text=text, fill="#8E8E93", font=f(10))
            decor_front(cv, thm, w, h, t, s); return
        now, ex = (t + 11644473600) * 1e7, min(1.0, max(0.0, (w - 340 * s) / (80 * s)))
        for i, c in enumerate(self.items):
            cy, r, ax, ring = 6 * s + i * 66 * s + 33 * s, 22 * s, 36 * s, c.get("incoming")
            e = 1.0 if ring else ex
            cv.create_oval(ax - r, cy - r, ax + r, cy + r, fill="#1c1c21", outline=c["color"], width=2)
            img = self.icon(c["path"])
            if img: cv.create_image(ax, cy, image=img)
            else: cv.create_text(ax, cy, text=c["name"][0], fill="white", font=f(15, "bold"))
            pr = r + (1 + math.sin(t * (10 if ring else 4))) * 2 * s   # пульсирующее кольцо
            cv.create_oval(ax - pr, cy - pr, ax + pr, cy + pr, outline="#FF9F0A" if ring else "#34C759", width=2 if ring else 1)
            if ring:
                cv.create_text(76 * s, cy - 12 * s, anchor="w", text="Входящий звонок", fill="#34C759", font=f(9, "bold"))
                cv.create_text(76 * s, cy + 8 * s, anchor="w", text=(c["who"] or c["name"])[:13], fill="white", font=f(12, "bold"))
            else:
                tags = (c["name"] + ("  · камера" if c["cam"] else "") + ("  · экран" if c["screen"] else ""))[:18]
                cv.create_text(76 * s, cy - 12 * s, anchor="w", text=tags, fill="#8E8E93", font=f(9))
                cv.create_text(76 * s, cy + 8 * s, anchor="w", text=(c["who"] or "Идёт звонок")[:13], fill="white", font=f(12, "bold"))
                cv.create_text(w - 18 * s - 82 * s * e, cy, anchor="e", text=fmt((now - c["start"]) / 1e7), fill="#34C759", font=f(13, "bold", "Consolas"))
            hx = w - 112 * s - 82 * e * s
            if not ring or e > .5:
                voice(cv, self.cfg["voice"], hx, cy, 17 * s, self.level, t, self.state, bump)
                self.hits.append((hx - 22 * s, cy - 28 * s, hx + 22 * s, cy + 28 * s, self.poke))
            if e > .5:   # кнопки управления появляются, когда наведёна мышь
                mx, bx, br = w - 78 * s, w - 34 * s, 17 * s
                if ring:
                    cv.create_oval(mx - br, cy - br, mx + br, cy + br, fill="#34C759")
                    cv.create_text(mx, cy, text="✓", fill="white", font=f(14, "bold"))
                    self.hits.append((mx - br, cy - br, mx + br, cy + br, lambda c=c: self.answer(c)))
                else:
                    mic_icon(cv, mx, cy, br, self.muted)
                    self.hits.append((mx - br, cy - br, mx + br, cy + br, self.mute))
                cv.create_oval(bx - br, cy - br, bx + br, cy + br, fill="#FF3B30")
                cv.create_text(bx, cy, text="✕", fill="white", font=f(13, "bold"))
                self.hits.append((bx - br, cy - br, bx + br, cy + br, lambda c=c: self.hang_up(c)))
        if note: cv.create_text(w / 2, h - 16 * s, text=note, fill="#FF9F0A", font=f(9))
        decor_front(cv, thm, w, h, t, s)

if __name__ == "__main__":
    Island().root.mainloop()
