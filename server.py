import io
import os
import sys
import json
import time
import socket
import ctypes
import secrets
import platform
import threading
import subprocess
import webbrowser
import tkinter as tk
from tkinter import messagebox
import pyotp
import qrcode
import psutil
import pyautogui
from fastapi import FastAPI, HTTPException, Header, Body, UploadFile, File, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from PIL import ImageGrab, ImageTk, Image
import uvicorn
import pystray
import screen_brightness_control as sbc
from winotify import Notification
from pynput.keyboard import Controller as KeyboardController, Key

pyautogui.FAILSAFE = False
app = FastAPI(title="DesktopOn")

RESOURCE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(APP_DIR, "user_data.json")

FAILED_ATTEMPTS: dict[str, list] = {}

def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def save_data(data: dict):
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

def load_or_create_data() -> dict:
    if os.path.exists(DATA_PATH):
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            # миграция старых файлов без hotkeys
            if "hotkeys" not in data:
                data["hotkeys"] = {
                    "🗔 Свернуть всё": "win+d",
                    "🔁 Alt+Tab": "alt+tab",
                    "🔒 Блокировка": "win+l",
                    "♻️ Вернуть вкладку": "ctrl+shift+t"
                }
                save_data(data)
            return data

    default_data = {
        "totp_secret": pyotp.random_base32(),
        "session_tokens": [],
        "port": 8080,
        "apps": {
            "🧮 Калькулятор": "calc.exe",
            "📝 Блокнот": "notepad.exe"
        },
        "sites": {
            "▶️ YouTube": "https://youtube.com",
            "🔍 Google": "https://google.com"
        },
        "hotkeys": {
            "🗔 Свернуть всё": "win+d",
            "🔁 Alt+Tab": "alt+tab",
            "🔒 Блокировка": "win+l",
            "♻️ Вернуть вкладку": "ctrl+shift+t"
        }
    }
    save_data(default_data)
    return default_data

DATA = load_or_create_data()

def check_auth(request: Request, x_token: str | None):
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()
    if client_ip in FAILED_ATTEMPTS and now < FAILED_ATTEMPTS[client_ip][1]:
        raise HTTPException(status_code=429, detail="Слишком много попыток. Подождите 15 минут.")
    if not x_token or x_token not in DATA["session_tokens"]:
        raise HTTPException(status_code=401, detail="Требуется привязка устройства")

def press_key(vk_code: int):
    ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk_code, 0, 2, 0)

# ---------- Горячие клавиши ----------
keyboard = KeyboardController()

SPECIAL_KEYS = {
    "win": Key.cmd,
    "ctrl": Key.ctrl,
    "alt": Key.alt,
    "shift": Key.shift,
    "tab": Key.tab,
    "enter": Key.enter,
    "esc": Key.esc,
    "space": Key.space,
    "backspace": Key.backspace,
    "up": Key.up,
    "down": Key.down,
    "left": Key.left,
    "right": Key.right,
    "delete": Key.delete,
    "home": Key.home,
    "end": Key.end,
    "pageup": Key.page_up,
    "pagedown": Key.page_down,
    "f1": Key.f1, "f2": Key.f2, "f3": Key.f3, "f4": Key.f4,
    "f5": Key.f5, "f6": Key.f6, "f7": Key.f7, "f8": Key.f8,
    "f9": Key.f9, "f10": Key.f10, "f11": Key.f11, "f12": Key.f12,
}

def execute_hotkey(combo: str) -> bool:
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        return False
    keys_to_press = []
    for p in parts:
        if p in SPECIAL_KEYS:
            keys_to_press.append(SPECIAL_KEYS[p])
        elif len(p) == 1:
            keys_to_press.append(p)
        else:
            return False
    try:
        for k in keys_to_press:
            keyboard.press(k)
        for k in reversed(keys_to_press):
            keyboard.release(k)
        return True
    except Exception:
        return False
# ------------------------------------------

CACHED_GPU_NAME = None

def get_gpu_info() -> dict:
    global CACHED_GPU_NAME
    no_window = 0x08000000

    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu", "--format=csv,noheader,nounits"],
            encoding="utf-8", stderr=subprocess.DEVNULL, creationflags=no_window
        ).strip().splitlines()[0]
        parts = [p.strip() for p in out.split(",")]
        return {
            "name": parts[0],
            "load": f"{parts[1]}%",
            "vram": f"{parts[2]} / {parts[3]} МБ",
            "temp": f"{parts[4]}°C"
        }
    except Exception:
        pass

    if CACHED_GPU_NAME is None:
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name"],
                encoding="utf-8", stderr=subprocess.DEVNULL, creationflags=no_window
            ).strip()
            CACHED_GPU_NAME = out or "Встроенная видеокарта"
        except Exception:
            CACHED_GPU_NAME = "Не определена"

    return {"name": CACHED_GPU_NAME, "load": "Н/Д", "vram": "Н/Д", "temp": "Н/Д"}

@app.get("/", response_class=HTMLResponse)
def index():
    with open(os.path.join(RESOURCE_DIR, "index.html"), "r", encoding="utf-8") as f:
        return f.read()

@app.get("/app.js")
def get_js():
    with open(os.path.join(RESOURCE_DIR, "app.js"), "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read(), media_type="application/javascript")

@app.get("/icon.png")
def get_icon():
    ico_path = os.path.join(RESOURCE_DIR, "icon.ico")
    img = Image.open(ico_path).resize((192, 192))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")

@app.post("/api/pair")
def pair_device(request: Request, data: dict = Body(...)):
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()
    if client_ip in FAILED_ATTEMPTS and now < FAILED_ATTEMPTS[client_ip][1]:
        raise HTTPException(status_code=429, detail="Доступ заблокирован на 15 мин")

    code = str(data.get("code", "")).strip().replace(" ", "")
    if pyotp.TOTP(DATA["totp_secret"]).verify(code, valid_window=1):
        FAILED_ATTEMPTS.pop(client_ip, None)
        new_token = secrets.token_hex(32)
        DATA["session_tokens"].append(new_token)
        save_data(DATA)

        try:
            threading.Thread(
                target=lambda: Notification(
                    app_id="DesktopOn",
                    title="DesktopOn",
                    msg=f"📱 Новое подключение с {client_ip}",
                    duration="short"
                ).show(),
                daemon=True
            ).start()
        except Exception:
            pass

        return {"token": new_token}

    record = FAILED_ATTEMPTS.get(client_ip, [0, 0])
    record[0] += 1
    if record[0] >= 5:
        record[1] = now + 900
    FAILED_ATTEMPTS[client_ip] = record
    raise HTTPException(status_code=401, detail=f"Неверный код ({record[0]}/5)")

@app.get("/api/status")
def get_status(request: Request, x_token: str | None = Header(default=None)):
    check_auth(request, x_token)

    cpu_pct = psutil.cpu_percent(interval=0.1)
    cpu_freq = psutil.cpu_freq()
    freq_str = f"{round(cpu_freq.current)} МГц" if cpu_freq else "Н/Д"

    mem = psutil.virtual_memory()
    ram_used = round(mem.used / (1024**3), 1)
    ram_total = round(mem.total / (1024**3), 1)

    battery = psutil.sensors_battery()
    if battery:
        device_type = "Ноутбук"
        bat_info = f"💻 {battery.percent}% {'⚡' if battery.power_plugged else '🔋'}"
    else:
        device_type = "ПК"
        bat_info = "🖥 От сети"

    disks = []
    for part in psutil.disk_partitions():
        if 'cdrom' in part.opts or part.fstype == '':
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append({
                "device": part.device.replace("\\", ""),
                "used": round(usage.used / (1024**3), 1),
                "total": round(usage.total / (1024**3), 1),
                "percent": usage.percent
            })
        except Exception:
            pass

    uptime_sec = int(time.time() - psutil.boot_time())
    hours, rem = divmod(uptime_sec, 3600)
    minutes, _ = divmod(rem, 60)

    procs = []
    for p in psutil.process_iter(['pid', 'name', 'memory_info']):
        try:
            mem_mb = round(p.info['memory_info'].rss / (1024 * 1024))
            if mem_mb > 60 and p.info['name'] not in ("System Idle Process", "System", "svchost.exe"):
                procs.append({"pid": p.info['pid'], "name": p.info['name'], "mem": mem_mb})
        except Exception:
            pass
    procs.sort(key=lambda x: x["mem"], reverse=True)

    return {
        "cpu": cpu_pct,
        "cpu_cores": psutil.cpu_count(logical=True),
        "cpu_freq": freq_str,
        "ram_percent": mem.percent,
        "ram_text": f"{ram_used} / {ram_total} ГБ",
        "gpu": get_gpu_info(),
        "disks": disks,
        "battery": bat_info,
        "device_type": device_type,
        "uptime": f"{hours} ч {minutes} мин",
        "os": f"{platform.system()} {platform.release()}",
        "apps": list(DATA["apps"].keys()),
        "sites": list(DATA["sites"].keys()),
        "hotkeys": list(DATA.get("hotkeys", {}).keys()),
        "processes": procs[:6]
    }

@app.get("/api/brightness")
def get_brightness(request: Request, x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    try:
        values = sbc.get_brightness()
        return {"brightness": values[0] if values else 50, "supported": True}
    except Exception as e:
        return {"brightness": 50, "supported": False, "error": str(e)}

@app.post("/api/brightness")
def set_brightness(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    try:
        level = max(0, min(100, int(data.get("level", 50))))
        sbc.set_brightness(level)
        return {"status": "ok", "level": level}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Не удалось изменить яркость: {e}")

@app.post("/api/manage_item")
def manage_item(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    category, action, name = data.get("category"), data.get("action"), data.get("name", "").strip()
    if category not in ("apps", "sites", "hotkeys") or not name:
        raise HTTPException(status_code=400, detail="Некорректные данные")

    if action == "add":
        value = data.get("value", "").strip().strip('"')
        if not value:
            raise HTTPException(status_code=400, detail="Укажите путь или ссылку")
        DATA[category][name] = value
    elif action == "remove":
        DATA[category].pop(name, None)

    save_data(DATA)
    return {"status": "ok"}

@app.get("/api/screenshot")
def get_screenshot(request: Request, x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    img = ImageGrab.grab()
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75)
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/jpeg")

@app.post("/api/action")
def do_action(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    act = data.get("action")
    if act == "vol_up":
        for _ in range(3):
            press_key(0xAF)
    elif act == "vol_down":
        for _ in range(3):
            press_key(0xAE)
    elif act == "mute":
        press_key(0xAD)
    elif act == "play_pause":
        press_key(0xB3)
    elif act == "sleep":
        os.system("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
    elif act == "reboot":
        os.system("shutdown /r /t 5")
    elif act == "shutdown":
        os.system("shutdown /s /t 5")
    return {"status": "ok"}

@app.post("/api/hotkey")
def do_hotkey(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    combo = str(data.get("combo", "")).strip()
    if not combo:
        raise HTTPException(status_code=400, detail="Пустая комбинация")
    if not execute_hotkey(combo):
        raise HTTPException(status_code=400, detail=f"Неизвестная комбинация: {combo}")
    return {"status": "ok"}

@app.post("/api/run_hotkey")
def run_hotkey(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    name = data.get("name")
    combo = DATA.get("hotkeys", {}).get(name)
    if not combo:
        raise HTTPException(status_code=404, detail="Не найдено")
    if not execute_hotkey(combo):
        raise HTTPException(status_code=400, detail=f"Не удалось выполнить: {combo}")
    return {"status": "ok"}

@app.post("/api/mouse")
def control_mouse(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    m_type = data.get("type")
    if m_type == "move":
        pyautogui.moveRel(int(data.get("dx", 0)), int(data.get("dy", 0)), _pause=False)
    elif m_type == "click":
        pyautogui.click(button=data.get("button", "left"))
    elif m_type == "text":
        text = data.get("text", "")
        if text:
            subprocess.run(["clip"], input=text.encode("utf-16le"), check=True)
            time.sleep(0.05)
            ctypes.windll.user32.keybd_event(0x11, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x56, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x56, 0, 2, 0)
            ctypes.windll.user32.keybd_event(0x11, 0, 2, 0)
            if data.get("enter"):
                time.sleep(0.05)
                pyautogui.press("enter")
    return {"status": "ok"}

@app.post("/api/kill")
def kill_process(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    psutil.Process(int(data.get("pid"))).terminate()
    return {"status": "ok"}

@app.post("/api/upload")
async def upload_file(request: Request, file: UploadFile = File(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    downloads_dir = os.path.join(os.path.expanduser("~"), "Downloads")
    save_path = os.path.join(downloads_dir, file.filename)
    with open(save_path, "wb") as f:
        f.write(await file.read())
    return {"message": f"✅ Сохранено в Загрузки: {file.filename}"}

@app.post("/api/run_app")
def run_app(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    raw_path = DATA["apps"].get(data.get("name"))
    if not raw_path:
        raise HTTPException(status_code=404, detail="Не найдено")
    path = os.path.expandvars(raw_path).strip('"')
    if path.lower().endswith((".exe", ".lnk", ".bat")) and os.path.exists(path):
        os.startfile(path)
    else:
        subprocess.Popen(path, shell=True)
    return {"status": "ok"}

@app.post("/api/open_site")
def open_site(request: Request, data: dict = Body(...), x_token: str | None = Header(default=None)):
    check_auth(request, x_token)
    url = DATA["sites"].get(data.get("name"))
    if url:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        webbrowser.open(url)
    return {"status": "ok"}

def start_server():
    uvicorn.run(app, host="0.0.0.0", port=int(DATA.get("port", 8080)), log_config=None)

def add_to_startup():
    startup_dir = os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs\Startup")
    bat_path = os.path.join(startup_dir, "DesktopOn.bat")
    target = f'"{sys.executable}"' if getattr(sys, 'frozen', False) else f'pythonw.exe "{os.path.abspath(__file__)}"'
    with open(bat_path, "w", encoding="utf-8") as f:
        f.write(f'@echo off\nstart "" {target}\n')
    messagebox.showinfo("DesktopOn", "✅ Программа добавлена в автозагрузку Windows!")

def setup_tray(root):
    def on_open(icon, item):
        root.after(0, lambda: (root.deiconify(), root.lift(), root.focus_force()))

    def on_exit(icon, item):
        icon.stop()
        os._exit(0)

    ico_path = os.path.join(RESOURCE_DIR, "icon.ico")
    image = Image.open(ico_path)
    menu = pystray.Menu(
        pystray.MenuItem("Открыть", on_open, default=True),
        pystray.MenuItem("Выход", on_exit),
    )
    icon = pystray.Icon("DesktopOn", image, "DesktopOn", menu)
    threading.Thread(target=icon.run, daemon=True).start()
    return icon

def run_gui():
    local_ip = get_local_ip()
    port = DATA.get("port", 8080)
    url = f"http://{local_ip}:{port}"
    uri = pyotp.TOTP(DATA["totp_secret"]).provisioning_uri(name="PC", issuer_name="DesktopOn")

    root = tk.Tk()
    root.title("DesktopOn")
    root.geometry("380x585")
    root.resizable(False, False)
    root.configure(bg="#0f172a")

    ico_path = os.path.join(RESOURCE_DIR, "icon.ico")
    if os.path.exists(ico_path):
        root.iconbitmap(ico_path)

    root.update()
    hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)

    tk.Label(root, text="⚡ DesktopOn", font=("Segoe UI", 20, "bold"), bg="#0f172a", fg="#60a5fa").pack(pady=(16, 2))
    tk.Label(root, text="● Сервер активен и готов к работе", font=("Segoe UI", 10), bg="#0f172a", fg="#34d399").pack(pady=(0, 14))

    qr = qrcode.QRCode(box_size=6, border=2)
    qr.add_data(uri)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="#0f172a", back_color="#ffffff").resize((200, 200))
    tk_qr = ImageTk.PhotoImage(qr_img)

    qr_frame = tk.Frame(root, bg="#ffffff", padx=8, pady=8, highlightbackground="#3b82f6", highlightthickness=2)
    qr_frame.pack()
    qr_label = tk.Label(qr_frame, image=tk_qr, bg="#ffffff")
    qr_label.image = tk_qr
    qr_label.pack()

    tk.Label(root, text="1. Отсканируйте QR-код в аутентификаторе\n2. Откройте в браузере телефона этот адрес:", font=("Segoe UI", 9), bg="#0f172a", fg="#94a3b8", justify="center").pack(pady=(14, 6))

    url_entry = tk.Entry(root, font=("Segoe UI", 12, "bold"), justify="center", bg="#1e293b", fg="#38bdf8", bd=0, readonlybackground="#1e293b")
    url_entry.insert(0, url)
    url_entry.configure(state="readonly")
    url_entry.pack(ipady=7, padx=32, fill="x")

    def copy_url():
        root.clipboard_clear()
        root.clipboard_append(url)
        btn_copy.config(text="✅ Адрес скопирован!", bg="#10b981")
        root.after(2000, lambda: btn_copy.config(text="📋 Скопировать адрес", bg="#3b82f6"))

    btn_copy = tk.Button(root, text="📋 Скопировать адрес", font=("Segoe UI", 10, "bold"), bg="#3b82f6", fg="white", bd=0, cursor="hand2", command=copy_url)
    btn_copy.pack(pady=(10, 6), ipady=7, padx=32, fill="x")

    btn_startup = tk.Button(root, text="🚀 Добавить в автозагрузку Windows", font=("Segoe UI", 10), bg="#1e293b", fg="#e2e8f0", bd=0, cursor="hand2", command=add_to_startup)
    btn_startup.pack(pady=4, ipady=7, padx=32, fill="x")

    btn_exit = tk.Button(root, text="🛑 Остановить сервер и выйти", font=("Segoe UI", 10), bg="#ef4444", fg="white", bd=0, cursor="hand2", command=lambda: os._exit(0))
    btn_exit.pack(pady=(4, 16), ipady=7, padx=32, fill="x")

    root.protocol("WM_DELETE_WINDOW", root.withdraw)
    setup_tray(root)
    root.mainloop()

if __name__ == "__main__":
    threading.Thread(target=start_server, daemon=True).start()
    run_gui()