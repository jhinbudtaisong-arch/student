from __future__ import annotations

import argparse
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from pathlib import Path

import pystray
import tkinter as tk
from PIL import Image, ImageDraw
from pystray import MenuItem as item
from tkinter import ttk


APP_NAME = "Korpor Student Client"
SESSION_COOKIE_NAME = "korpor_session"
LOCK_HOST = "127.0.0.1"
LOCK_PORT = 49587
APP_DIR = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "KorporClassroom"
CONFIG_PATH = APP_DIR / "student-tray-config.json"
PID_PATH = APP_DIR / "student-tray.pid"
LOG_PATH = APP_DIR / "student-tray.log"
DEFAULT_CONFIG = {
    "base_url": "http://localhost:8000",
    "room_code": "",
    "username": "",
    "session_token": "",
    "student_id": "",
    "student_name": "",
    "voice_enabled": True,
    "auto_hide_on_start": True,
}
CREATE_NO_WINDOW = 0x08000000
LOCK_SOCKET: socket.socket | None = None


class ApiError(Exception):
    def __init__(self, message: str, status_code: int = 0) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class contextlib_suppress:
    def __init__(self, *exceptions) -> None:
        self.exceptions = exceptions or (Exception,)

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return exc_type is not None and issubclass(exc_type, self.exceptions)


def ensure_app_dir() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)


def log(message: str) -> None:
    ensure_app_dir()
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with LOG_PATH.open("a", encoding="utf-8") as log_file:
        log_file.write(f"[{timestamp}] {message}\n")


def normalize_base_url(raw_value: str | None) -> str:
    clean_value = str(raw_value or "").strip()
    if not clean_value:
        clean_value = DEFAULT_CONFIG["base_url"]
    if "://" not in clean_value:
        clean_value = f"http://{clean_value}"
    return clean_value.rstrip("/")


def normalize_room_code(raw_value: str | None) -> str:
    return "".join(character for character in str(raw_value or "").upper() if character.isalnum())[:12]


def load_config() -> dict:
    ensure_app_dir()
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG.copy())
        return DEFAULT_CONFIG.copy()

    try:
        payload = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {}

    config = {
        "base_url": normalize_base_url(payload.get("base_url")),
        "room_code": normalize_room_code(payload.get("room_code")),
        "username": str(payload.get("username") or "").strip().lower(),
        "session_token": str(payload.get("session_token") or "").strip(),
        "student_id": str(payload.get("student_id") or "").strip(),
        "student_name": str(payload.get("student_name") or "").strip(),
        "voice_enabled": bool(payload.get("voice_enabled", True)),
        "auto_hide_on_start": bool(payload.get("auto_hide_on_start", True)),
    }
    save_config(config)
    return config


def save_config(config: dict) -> None:
    ensure_app_dir()
    normalized = {
        "base_url": normalize_base_url(config.get("base_url")),
        "room_code": normalize_room_code(config.get("room_code")),
        "username": str(config.get("username") or "").strip().lower(),
        "session_token": str(config.get("session_token") or "").strip(),
        "student_id": str(config.get("student_id") or "").strip(),
        "student_name": str(config.get("student_name") or "").strip(),
        "voice_enabled": bool(config.get("voice_enabled", True)),
        "auto_hide_on_start": bool(config.get("auto_hide_on_start", True)),
    }
    CONFIG_PATH.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")


class ApiClient:
    def __init__(self, base_url: str, session_token: str = "") -> None:
        self._lock = threading.Lock()
        self.base_url = normalize_base_url(base_url)
        self.session_token = session_token.strip()

    def configure(self, base_url: str | None = None, session_token: str | None = None) -> None:
        with self._lock:
            if base_url is not None:
                self.base_url = normalize_base_url(base_url)
            if session_token is not None:
                self.session_token = session_token.strip()

    def current_session_token(self) -> str:
        with self._lock:
            return self.session_token

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        with self._lock:
            token = self.session_token
        if token:
            headers["Cookie"] = f"{SESSION_COOKIE_NAME}={token}"
        return headers

    def _remember_cookies(self, headers) -> None:
        cookie_headers = headers.get_all("Set-Cookie") or []
        if not cookie_headers:
            return
        cookie = SimpleCookie()
        for raw_cookie in cookie_headers:
            cookie.load(raw_cookie)
        morsel = cookie.get(SESSION_COOKIE_NAME)
        if morsel is None:
            return
        with self._lock:
            self.session_token = morsel.value.strip()

    def request_json(self, method: str, path: str, payload: dict | None = None, timeout: int = 10) -> dict:
        with self._lock:
            base_url = self.base_url

        data = None
        headers = self._headers()
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        url = urllib.parse.urljoin(f"{base_url}/", path.lstrip("/"))
        request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())

        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw_body = response.read().decode("utf-8")
                self._remember_cookies(response.headers)
                if not raw_body:
                    return {}
                try:
                    return json.loads(raw_body)
                except json.JSONDecodeError as exc:
                    raise ApiError("เซิร์ฟเวอร์ส่งข้อมูลกลับมาไม่ถูกต้อง") from exc
        except urllib.error.HTTPError as exc:
            response_body = exc.read().decode("utf-8", errors="replace")
            self._remember_cookies(exc.headers)
            detail = response_body.strip()
            try:
                payload_obj = json.loads(response_body) if response_body else {}
            except json.JSONDecodeError:
                payload_obj = {}
            if isinstance(payload_obj, dict):
                detail = str(payload_obj.get("detail") or payload_obj.get("message") or detail)
            if not detail:
                detail = f"HTTP {exc.code}"
            raise ApiError(detail, exc.code) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError(f"เชื่อมต่อเซิร์ฟเวอร์ไม่ได้: {reason}") from exc

    def login(self, username: str, password: str) -> dict:
        payload = self.request_json(
            "POST",
            "/api/auth/login",
            {"role": "student", "username": username, "password": password},
        )
        return payload["user"]

    def logout(self) -> None:
        self.request_json("POST", "/api/auth/logout")

    def session(self) -> dict:
        payload = self.request_json("GET", "/api/auth/session")
        return payload["user"]

    def health(self) -> dict:
        return self.request_json("GET", "/health")

    def join_room(self, room_code: str, display_name: str) -> dict:
        return self.request_json(
            "POST",
            f"/api/rooms/{urllib.parse.quote(normalize_room_code(room_code))}/students",
            {"name": display_name},
        )

    def get_student_state(self, room_code: str, student_id: str) -> dict:
        query = urllib.parse.urlencode({"role": "student", "student_id": student_id})
        return self.request_json(
            "GET",
            f"/api/rooms/{urllib.parse.quote(normalize_room_code(room_code))}/state?{query}",
        )

    def submit_answer(self, room_code: str, question_id: str, student_id: str, option_id: str) -> dict:
        return self.request_json(
            "POST",
            f"/api/rooms/{urllib.parse.quote(normalize_room_code(room_code))}/questions/{urllib.parse.quote(question_id)}/answers",
            {"student_id": student_id, "option_id": option_id},
        )


class StudentNativeClient:
    def __init__(self, show_on_start: bool = False) -> None:
        self.config = load_config()
        self.api = ApiClient(self.config["base_url"], self.config["session_token"])
        self.show_on_start = show_on_start
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        self.root.geometry("560x690")
        self.root.minsize(520, 620)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_control_panel)

        self.queue: queue.Queue[tuple[str, dict | str | None]] = queue.Queue()
        self.stop_event = threading.Event()
        self.poll_wakeup = threading.Event()
        self.state_payload: dict | None = None
        self.current_user: dict | None = None
        self.tray_icon: pystray.Icon | None = None
        self.tts_process: subprocess.Popen | None = None
        self.question_window: tk.Toplevel | None = None
        self.question_radio_buttons: list[ttk.Radiobutton] = []
        self.busy = False
        self.window_visible = False
        self.connection_ok = False
        self.last_notice = ""
        self.last_result_signature = ""
        self.last_announced_question_id = ""

        self.base_url_var = tk.StringVar(value=self.config["base_url"])
        self.room_code_var = tk.StringVar(value=self.config["room_code"])
        self.username_var = tk.StringVar(value=self.config["username"])
        self.password_var = tk.StringVar()
        self.auto_hide_var = tk.BooleanVar(value=bool(self.config["auto_hide_on_start"]))
        self.selected_option_var = tk.StringVar()

        self.status_var = tk.StringVar(value="กำลังเริ่มโปรแกรม...")
        self.account_var = tk.StringVar(value="ยังไม่ได้เข้าสู่ระบบ")
        self.room_status_var = tk.StringVar(value="ยังไม่ได้เข้าห้องเรียน")
        self.summary_var = tk.StringVar(value="ยังไม่มีข้อมูลนักเรียน")
        self.linked_teachers_var = tk.StringVar(value="ยังไม่มีครูที่เชื่อมกับบัญชีนี้")
        self.last_result_var = tk.StringVar(value="ยังไม่มีผลการตอบล่าสุด")
        self.active_question_var = tk.StringVar(value="ยังไม่มีคำถามเปิดอยู่")
        self.voice_status_var = tk.StringVar()

        self.question_header_var = tk.StringVar(value="รอคำถามจากครู")
        self.question_prompt_var = tk.StringVar(value="เมื่อมีคำถามใหม่ หน้าต่างนี้จะเด้งขึ้นมาเอง")
        self.question_tags_var = tk.StringVar(value="")
        self.question_status_var = tk.StringVar(value="")

        self.status_label: tk.Label | None = None
        self.login_button: ttk.Button | None = None
        self.logout_button: ttk.Button | None = None
        self.join_button: ttk.Button | None = None
        self.save_button: ttk.Button | None = None
        self.hide_button: ttk.Button | None = None
        self.open_question_button: ttk.Button | None = None
        self.voice_button: ttk.Button | None = None
        self.question_submit_button: ttk.Button | None = None
        self.question_voice_button: ttk.Button | None = None
        self.question_replay_button: ttk.Button | None = None
        self.question_hide_button: ttk.Button | None = None
        self.question_options_frame: ttk.Frame | None = None

        self._build_styles()
        self._build_main_window()
        self._build_question_window()

        self.root.after(200, self._process_queue)
        self.root.after(500, self._bootstrap_session)

        self.poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self.poll_thread.start()
        self._start_tray_icon()

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        with contextlib_suppress():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("CardTitle.TLabel", font=("Segoe UI", 11, "bold"))
        style.configure("Muted.TLabel", foreground="#5b5b5b")
        style.configure("Wide.TButton", padding=(12, 8))

    def _build_main_window(self) -> None:
        container = ttk.Frame(self.root, padding=18)
        container.pack(fill="both", expand=True)

        ttk.Label(container, text="Korpor Student Client", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            container,
            text="โปรแกรมนักเรียนแบบ native ที่รันซ่อนใน tray และเด้งหน้าต่างคำถามเองเมื่อครูส่งมา",
            style="Muted.TLabel",
            wraplength=500,
        ).pack(anchor="w", pady=(4, 12))

        self.status_label = tk.Label(
            container,
            textvariable=self.status_var,
            anchor="w",
            justify="left",
            bg="#eef5ff",
            fg="#12467a",
            padx=12,
            pady=10,
        )
        self.status_label.pack(fill="x", pady=(0, 14))

        connection_card = ttk.LabelFrame(container, text="การเชื่อมต่อและห้องเรียน", padding=14)
        connection_card.pack(fill="x", pady=(0, 12))
        connection_card.columnconfigure(1, weight=1)

        ttk.Label(connection_card, text="Base URL").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 10))
        ttk.Entry(connection_card, textvariable=self.base_url_var).grid(row=0, column=1, sticky="ew", pady=(0, 10))

        ttk.Label(connection_card, text="Room Code").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=(0, 10))
        ttk.Entry(connection_card, textvariable=self.room_code_var).grid(row=1, column=1, sticky="ew", pady=(0, 10))

        ttk.Checkbutton(
            connection_card,
            text="เริ่มโปรแกรมแบบซ่อนใน tray",
            variable=self.auto_hide_var,
            command=self._persist_form_config,
        ).grid(row=2, column=0, columnspan=2, sticky="w")

        account_card = ttk.LabelFrame(container, text="บัญชีนักเรียน", padding=14)
        account_card.pack(fill="x", pady=(0, 12))
        account_card.columnconfigure(1, weight=1)

        ttk.Label(account_card, text="Username").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 10))
        ttk.Entry(account_card, textvariable=self.username_var).grid(row=0, column=1, sticky="ew", pady=(0, 10))

        ttk.Label(account_card, text="Password").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=(0, 10))
        ttk.Entry(account_card, textvariable=self.password_var, show="*").grid(row=1, column=1, sticky="ew", pady=(0, 10))

        button_row = ttk.Frame(account_card)
        button_row.grid(row=2, column=0, columnspan=2, sticky="ew")
        button_row.columnconfigure(0, weight=1)
        button_row.columnconfigure(1, weight=1)
        button_row.columnconfigure(2, weight=1)

        self.login_button = ttk.Button(
            button_row,
            text="เข้าสู่ระบบ",
            style="Wide.TButton",
            command=self._login_clicked,
        )
        self.login_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.logout_button = ttk.Button(
            button_row,
            text="ออกจากระบบ",
            style="Wide.TButton",
            command=self._logout_clicked,
        )
        self.logout_button.grid(row=0, column=1, sticky="ew", padx=(0, 6))

        self.join_button = ttk.Button(
            button_row,
            text="เข้าห้อง / เชื่อมใหม่",
            style="Wide.TButton",
            command=self._join_room_clicked,
        )
        self.join_button.grid(row=0, column=2, sticky="ew")

        util_row = ttk.Frame(container)
        util_row.pack(fill="x", pady=(0, 12))
        util_row.columnconfigure(0, weight=1)
        util_row.columnconfigure(1, weight=1)
        util_row.columnconfigure(2, weight=1)
        util_row.columnconfigure(3, weight=1)

        self.save_button = ttk.Button(util_row, text="บันทึกค่า", command=self._persist_form_config)
        self.save_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.voice_button = ttk.Button(util_row, text="ปิดเสียงเอไอ", command=self._toggle_voice)
        self.voice_button.grid(row=0, column=1, sticky="ew", padx=(0, 6))

        self.open_question_button = ttk.Button(util_row, text="เปิดคำถามล่าสุด", command=self._open_active_question)
        self.open_question_button.grid(row=0, column=2, sticky="ew", padx=(0, 6))

        self.hide_button = ttk.Button(util_row, text="ซ่อนลง Tray", command=self.hide_control_panel)
        self.hide_button.grid(row=0, column=3, sticky="ew")

        status_card = ttk.LabelFrame(container, text="สถานะปัจจุบัน", padding=14)
        status_card.pack(fill="x", pady=(0, 12))
        ttk.Label(status_card, textvariable=self.account_var, wraplength=500).pack(anchor="w", pady=(0, 6))
        ttk.Label(status_card, textvariable=self.room_status_var, wraplength=500).pack(anchor="w", pady=(0, 6))
        ttk.Label(status_card, textvariable=self.voice_status_var, wraplength=500).pack(anchor="w")

        summary_card = ttk.LabelFrame(container, text="สรุปนักเรียน", padding=14)
        summary_card.pack(fill="x", pady=(0, 12))
        ttk.Label(summary_card, textvariable=self.summary_var, justify="left", wraplength=500).pack(anchor="w")

        question_card = ttk.LabelFrame(container, text="คำถามที่เปิดอยู่", padding=14)
        question_card.pack(fill="x", pady=(0, 12))
        ttk.Label(question_card, textvariable=self.active_question_var, justify="left", wraplength=500).pack(anchor="w")

        linked_card = ttk.LabelFrame(container, text="ครูที่เชื่อมกับบัญชีนี้", padding=14)
        linked_card.pack(fill="x", pady=(0, 12))
        ttk.Label(linked_card, textvariable=self.linked_teachers_var, justify="left", wraplength=500).pack(anchor="w")

        last_result_card = ttk.LabelFrame(container, text="ผลล่าสุด", padding=14)
        last_result_card.pack(fill="x")
        ttk.Label(last_result_card, textvariable=self.last_result_var, justify="left", wraplength=500).pack(anchor="w")

    def _build_question_window(self) -> None:
        self.question_window = tk.Toplevel(self.root)
        self.question_window.withdraw()
        self.question_window.title("คำถามจากครู")
        self.question_window.geometry("620x560")
        self.question_window.minsize(520, 460)
        self.question_window.attributes("-topmost", True)
        self.question_window.protocol("WM_DELETE_WINDOW", self._hide_question_window)

        container = ttk.Frame(self.question_window, padding=18)
        container.pack(fill="both", expand=True)

        ttk.Label(container, textvariable=self.question_header_var, style="Title.TLabel", wraplength=560).pack(anchor="w")
        ttk.Label(container, textvariable=self.question_prompt_var, wraplength=560, justify="left").pack(anchor="w", pady=(6, 10))
        ttk.Label(container, textvariable=self.question_tags_var, style="Muted.TLabel", wraplength=560, justify="left").pack(anchor="w", pady=(0, 10))

        self.question_options_frame = ttk.Frame(container)
        self.question_options_frame.pack(fill="both", expand=True, pady=(0, 10))

        ttk.Label(container, textvariable=self.question_status_var, wraplength=560, justify="left").pack(anchor="w", pady=(0, 10))

        button_row = ttk.Frame(container)
        button_row.pack(fill="x")
        button_row.columnconfigure(0, weight=1)
        button_row.columnconfigure(1, weight=1)
        button_row.columnconfigure(2, weight=1)
        button_row.columnconfigure(3, weight=1)

        self.question_submit_button = ttk.Button(button_row, text="ส่งคำตอบ", command=self._submit_answer_clicked)
        self.question_submit_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.question_replay_button = ttk.Button(button_row, text="อ่านซ้ำ", command=self._replay_question_voice)
        self.question_replay_button.grid(row=0, column=1, sticky="ew", padx=(0, 6))

        self.question_voice_button = ttk.Button(button_row, text="ปิดเสียงเอไอ", command=self._toggle_voice)
        self.question_voice_button.grid(row=0, column=2, sticky="ew", padx=(0, 6))

        self.question_hide_button = ttk.Button(button_row, text="ซ่อนหน้าต่าง", command=self._hide_question_window)
        self.question_hide_button.grid(row=0, column=3, sticky="ew")

        self._render_question_window()

    def _start_tray_icon(self) -> None:
        icon = pystray.Icon("korpor_student_client", self._create_icon_image(), APP_NAME, self._build_tray_menu())
        self.tray_icon = icon
        threading.Thread(target=icon.run, daemon=True).start()

    def _build_tray_menu(self) -> pystray.Menu:
        return pystray.Menu(
            item("เปิด Control Panel", lambda icon, menu_item: self._enqueue_ui("show_control_panel")),
            item("เปิดคำถามปัจจุบัน", lambda icon, menu_item: self._enqueue_ui("show_question_window")),
            item("เช็คเซิร์ฟเวอร์", lambda icon, menu_item: self._run_background(self._background_health_check)),
            item(
                "เสียงอ่านคำถาม",
                lambda icon, menu_item: self._enqueue_ui("toggle_voice"),
                checked=lambda menu_item: bool(self.config.get("voice_enabled", True)),
            ),
            item("ออกจากโปรแกรม", lambda icon, menu_item: self._enqueue_ui("shutdown")),
        )

    def _create_icon_image(self) -> Image.Image:
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((4, 4, 60, 60), radius=16, fill=(17, 90, 166, 255))
        draw.rounded_rectangle((14, 14, 50, 50), radius=10, fill=(255, 255, 255, 245))
        draw.rounded_rectangle((18, 20, 46, 28), radius=4, fill=(17, 90, 166, 255))
        draw.rounded_rectangle((18, 34, 30, 42), radius=4, fill=(17, 90, 166, 210))
        draw.rounded_rectangle((34, 34, 46, 42), radius=4, fill=(17, 90, 166, 120))
        return image

    def _enqueue_ui(self, action: str, payload: dict | None = None) -> None:
        self.queue.put((action, payload or {}))

    def _persist_form_config(self) -> None:
        self.config["base_url"] = normalize_base_url(self.base_url_var.get())
        self.config["room_code"] = normalize_room_code(self.room_code_var.get())
        self.config["username"] = self.username_var.get().strip().lower()
        self.config["voice_enabled"] = bool(self.config.get("voice_enabled", True))
        self.config["auto_hide_on_start"] = bool(self.auto_hide_var.get())
        self.config["session_token"] = self.api.current_session_token()
        save_config(self.config)
        self.api.configure(self.config["base_url"], self.config["session_token"])
        self._update_voice_labels()
        self._set_status("บันทึกค่าของโปรแกรมแล้ว", "info")
        self._refresh_tray_menu()

    def _save_runtime_state(self) -> None:
        self.config["base_url"] = normalize_base_url(self.base_url_var.get())
        self.config["room_code"] = normalize_room_code(self.room_code_var.get())
        self.config["username"] = self.username_var.get().strip().lower()
        self.config["session_token"] = self.api.current_session_token()
        self.config["student_id"] = str(self.config.get("student_id") or "")
        self.config["student_name"] = str(self.config.get("student_name") or "")
        self.config["voice_enabled"] = bool(self.config.get("voice_enabled", True))
        self.config["auto_hide_on_start"] = bool(self.auto_hide_var.get())
        save_config(self.config)
        self._refresh_tray_menu()

    def _set_status(self, message: str, level: str = "info") -> None:
        self.last_notice = message
        self.status_var.set(message)
        if not self.status_label:
            return

        palette = {
            "info": ("#eef5ff", "#12467a"),
            "ok": ("#e9f8ef", "#0f6b36"),
            "warn": ("#fff7e3", "#8b6110"),
            "error": ("#fdeced", "#8f2432"),
        }
        bg, fg = palette.get(level, palette["info"])
        self.status_label.configure(bg=bg, fg=fg)

    def _set_busy(self, value: bool) -> None:
        self.busy = value
        state = "disabled" if value else "normal"
        for button in (
            self.login_button,
            self.logout_button,
            self.join_button,
            self.save_button,
            self.hide_button,
            self.open_question_button,
            self.voice_button,
            self.question_submit_button,
            self.question_voice_button,
            self.question_replay_button,
            self.question_hide_button,
        ):
            if button is not None:
                button.configure(state=state)

        if not value:
            self._update_voice_labels()
            self._render_question_window()

    def show_control_panel(self) -> None:
        self.window_visible = True
        self.root.deiconify()
        self.root.lift()
        self.root.after(50, self.root.focus_force)

    def hide_control_panel(self) -> None:
        self.window_visible = False
        self.root.withdraw()
        self._set_status("โปรแกรมยังทำงานอยู่ใน system tray", "info")

    def _show_question_window(self) -> None:
        if self.question_window is None:
            return
        self._render_question_window()
        self.question_window.deiconify()
        self.question_window.lift()
        self.question_window.after(50, self.question_window.focus_force)

    def _hide_question_window(self) -> None:
        if self.question_window is not None:
            self.question_window.withdraw()

    def _update_voice_labels(self) -> None:
        voice_on = bool(self.config.get("voice_enabled", True))
        toggle_text = "ปิดเสียงเอไอ" if voice_on else "เปิดเสียงเอไอ"
        if self.voice_button is not None:
            self.voice_button.configure(text=toggle_text)
        if self.question_voice_button is not None:
            self.question_voice_button.configure(text=toggle_text)
        self.voice_status_var.set(f"เสียงเอไอ: {'เปิดอยู่' if voice_on else 'ปิดอยู่'}")
        self._refresh_tray_menu()

    def _login_clicked(self) -> None:
        if self.busy:
            return
        username = self.username_var.get().strip().lower()
        password = self.password_var.get().strip()
        room_code = normalize_room_code(self.room_code_var.get())
        base_url = normalize_base_url(self.base_url_var.get())

        if not username or not password:
            self._set_status("กรุณากรอก Username และ Password", "warn")
            return

        self._set_busy(True)
        self._set_status("กำลังเข้าสู่ระบบนักเรียน...", "info")
        self._run_background(self._background_login, username=username, password=password, room_code=room_code, base_url=base_url)

    def _logout_clicked(self) -> None:
        if self.busy:
            return
        if not self.api.current_session_token():
            self._clear_session_state()
            self._set_status("ออกจากระบบแล้ว", "ok")
            return

        self._set_busy(True)
        self._set_status("กำลังออกจากระบบ...", "info")
        self._run_background(self._background_logout)

    def _join_room_clicked(self) -> None:
        if self.busy:
            return
        if not self.current_user:
            self._set_status("กรุณาเข้าสู่ระบบก่อนเข้าห้องเรียน", "warn")
            return

        room_code = normalize_room_code(self.room_code_var.get())
        if not room_code:
            self._set_status("กรุณากรอกรหัสห้องเรียน", "warn")
            return

        self._set_busy(True)
        self._set_status(f"กำลังเข้าห้อง {room_code}...", "info")
        self._run_background(self._background_join_room, room_code=room_code, display_name=self.current_user["display_name"])

    def _open_active_question(self) -> None:
        if self.state_payload and self.state_payload.get("active_question"):
            self._show_question_window()
            return
        self._set_status("ตอนนี้ยังไม่มีคำถามเปิดอยู่", "warn")

    def _toggle_voice(self) -> None:
        self.config["voice_enabled"] = not bool(self.config.get("voice_enabled", True))
        self._save_runtime_state()
        self._update_voice_labels()
        if not self.config["voice_enabled"]:
            self._stop_speaking()
            self._set_status("ปิดเสียงอ่านคำถามแล้ว", "ok")
        else:
            self._set_status("เปิดเสียงอ่านคำถามแล้ว", "ok")
            question = self.state_payload.get("active_question") if self.state_payload else None
            if question:
                self._speak_question(question)

    def _replay_question_voice(self) -> None:
        question = self.state_payload.get("active_question") if self.state_payload else None
        if not question:
            self._set_status("ตอนนี้ยังไม่มีคำถามให้ระบบอ่าน", "warn")
            return
        if not self.config.get("voice_enabled", True):
            self._set_status("เปิดเสียงเอไอก่อน แล้วค่อยสั่งอ่านซ้ำ", "warn")
            return
        self._speak_question(question)
        self._set_status("กำลังอ่านคำถามซ้ำ", "ok")

    def _submit_answer_clicked(self) -> None:
        if self.busy:
            return
        question = self.state_payload.get("active_question") if self.state_payload else None
        if not question:
            self._set_status("ตอนนี้ยังไม่มีคำถามให้ตอบ", "warn")
            return
        if question.get("submitted"):
            self._set_status("คุณตอบคำถามข้อนี้ไปแล้ว", "warn")
            return

        option_id = self.selected_option_var.get().strip()
        if not option_id:
            self._set_status("กรุณาเลือกคำตอบก่อนส่ง", "warn")
            return

        self._set_busy(True)
        self._set_status("กำลังส่งคำตอบ...", "info")
        self._run_background(
            self._background_submit_answer,
            room_code=self.config["room_code"],
            question_id=question["id"],
            student_id=self.config["student_id"],
            option_id=option_id,
        )

    def _bootstrap_session(self) -> None:
        should_show = self.show_on_start or not self.config.get("auto_hide_on_start", True)
        if should_show or not self.config.get("session_token"):
            self.show_control_panel()
        else:
            self.hide_control_panel()

        self._update_voice_labels()
        self._render_main_summary()
        self._render_question_window()

        session_token = self.config.get("session_token", "")
        if not session_token:
            self._set_status("พร้อมใช้งาน กรุณาเข้าสู่ระบบบัญชีนักเรียน", "info")
            return

        self._set_status("กำลังกู้คืนเซสชันนักเรียน...", "info")
        self._run_background(self._background_restore_session)

    def _background_login(self, username: str, password: str, room_code: str, base_url: str) -> None:
        try:
            self.api.configure(base_url=base_url)
            user = self.api.login(username, password)
        except ApiError as exc:
            self.queue.put(("background_error", {"message": exc.message, "show_control_panel": True}))
            return

        payload = {
            "user": user,
            "room_code": room_code,
            "session_token": self.api.current_session_token(),
        }
        if room_code:
            try:
                join_data = self.api.join_room(room_code, user["display_name"])
                payload["join"] = join_data
            except ApiError as exc:
                payload["post_login_notice"] = exc.message
                payload["show_control_panel"] = True
        self.queue.put(("login_success", payload))

    def _background_restore_session(self) -> None:
        try:
            self.api.configure(self.config["base_url"], self.config["session_token"])
            user = self.api.session()
        except ApiError as exc:
            self.queue.put(("restore_failed", {"message": exc.message}))
            return

        payload = {
            "user": user,
            "room_code": self.config.get("room_code", ""),
            "session_token": self.api.current_session_token(),
        }
        if payload["room_code"]:
            try:
                join_data = self.api.join_room(payload["room_code"], user["display_name"])
                payload["join"] = join_data
            except ApiError as exc:
                payload["post_login_notice"] = exc.message
                payload["show_control_panel"] = True
        self.queue.put(("login_success", payload))

    def _background_logout(self) -> None:
        try:
            self.api.logout()
        except ApiError as exc:
            self.queue.put(("background_warning", {"message": exc.message}))
        self.queue.put(("logout_success", {}))

    def _background_join_room(self, room_code: str, display_name: str) -> None:
        try:
            join_payload = self.api.join_room(room_code, display_name)
            self.queue.put(("join_success", {"room_code": room_code, "join": join_payload}))
        except ApiError as exc:
            self.queue.put(("background_error", {"message": exc.message, "show_control_panel": True}))

    def _background_submit_answer(self, room_code: str, question_id: str, student_id: str, option_id: str) -> None:
        try:
            self.api.submit_answer(room_code, question_id, student_id, option_id)
            try:
                state = self.api.get_student_state(room_code, student_id)
            except ApiError:
                state = None
            self.queue.put(("answer_submitted", {"state": state}))
        except ApiError as exc:
            self.queue.put(("background_error", {"message": exc.message}))

    def _background_health_check(self) -> None:
        try:
            payload = self.api.health()
            self.queue.put(("background_notice", {"message": f"เชื่อมต่อเซิร์ฟเวอร์ได้แล้ว ({payload.get('status', 'ok')})", "level": "ok"}))
        except ApiError as exc:
            self.queue.put(("background_notice", {"message": exc.message, "level": "error"}))

    def _run_background(self, target, **kwargs) -> None:
        threading.Thread(target=target, kwargs=kwargs, daemon=True).start()

    def _poll_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                room_code = self.config.get("room_code", "")
                student_id = self.config.get("student_id", "")
                if self.current_user and room_code and student_id:
                    state = self.api.get_student_state(room_code, student_id)
                    self.queue.put(("state_update", {"state": state}))
                    self.connection_ok = True
                else:
                    self.connection_ok = False
            except ApiError as exc:
                if self.connection_ok:
                    self.queue.put(("background_notice", {"message": exc.message, "level": "warn"}))
                self.connection_ok = False
                if exc.status_code in {401, 403}:
                    self.queue.put(("restore_failed", {"message": exc.message}))
            except Exception as exc:
                log(f"Unexpected poll error: {exc}")
            finally:
                self.poll_wakeup.wait(1.0)
                self.poll_wakeup.clear()

    def _process_queue(self) -> None:
        while True:
            try:
                action, payload = self.queue.get_nowait()
            except queue.Empty:
                break

            if action == "show_control_panel":
                self.show_control_panel()
            elif action == "show_question_window":
                self._show_question_window()
            elif action == "toggle_voice":
                self._toggle_voice()
            elif action == "shutdown":
                self.shutdown()
                return
            elif action == "login_success":
                self._handle_login_success(payload if isinstance(payload, dict) else {})
            elif action == "join_success":
                self._handle_join_success(payload if isinstance(payload, dict) else {})
            elif action == "logout_success":
                self._handle_logout_success()
            elif action == "state_update":
                state_payload = payload["state"] if isinstance(payload, dict) else None
                if state_payload:
                    self._ingest_state(state_payload)
            elif action == "answer_submitted":
                data = payload if isinstance(payload, dict) else {}
                state = data.get("state")
                if state:
                    self._ingest_state(state)
                self._set_status("ส่งคำตอบแล้ว รอครูสรุปผล", "ok")
                self._set_busy(False)
                self._hide_question_window()
            elif action == "restore_failed":
                message = payload["message"] if isinstance(payload, dict) else "เซสชันหมดอายุ"
                self._clear_session_state()
                self._set_busy(False)
                self.show_control_panel()
                self._set_status(f"ต้องเข้าสู่ระบบใหม่: {message}", "warn")
            elif action == "background_error":
                data = payload if isinstance(payload, dict) else {}
                self._set_busy(False)
                self._set_status(str(data.get("message") or "เกิดข้อผิดพลาด"), "error")
                if data.get("show_control_panel"):
                    self.show_control_panel()
            elif action == "background_warning":
                data = payload if isinstance(payload, dict) else {}
                self._set_status(str(data.get("message") or "มีคำเตือน"), "warn")
                self._set_busy(False)
            elif action == "background_notice":
                data = payload if isinstance(payload, dict) else {}
                self._set_status(str(data.get("message") or ""), str(data.get("level") or "info"))

        self.root.after(200, self._process_queue)

    def _handle_login_success(self, payload: dict) -> None:
        self.current_user = payload.get("user")
        self.config["session_token"] = payload.get("session_token", self.api.current_session_token())
        if self.current_user:
            self.account_var.set(
                f"เข้าสู่ระบบแล้ว: {self.current_user['display_name']} (@{self.current_user['username']})"
            )
        self.password_var.set("")
        self._save_runtime_state()
        join_payload = payload.get("join")
        post_login_notice = str(payload.get("post_login_notice") or "").strip()
        if join_payload:
            room_code = payload.get("room_code") or self.config.get("room_code", "")
            self._apply_join_payload(room_code, join_payload)
            self._set_status(f"เข้าสู่ระบบและเข้าห้อง {room_code} แล้ว", "ok")
        elif post_login_notice:
            self._set_status(f"เข้าสู่ระบบแล้ว แต่ยังเข้าห้องไม่ได้: {post_login_notice}", "warn")
        else:
            self._set_status("เข้าสู่ระบบสำเร็จ", "ok")
        self._set_busy(False)
        if payload.get("show_control_panel"):
            self.show_control_panel()
        elif self.config.get("auto_hide_on_start", True) and not self.show_on_start:
            self.hide_control_panel()
        self.notify("Korpor Student Client พร้อมใช้งาน")

    def _handle_join_success(self, payload: dict) -> None:
        room_code = payload.get("room_code", self.config.get("room_code", ""))
        join_payload = payload.get("join")
        if join_payload:
            self._apply_join_payload(room_code, join_payload)
            self._set_status(f"เข้าห้อง {room_code} เรียบร้อยแล้ว", "ok")
        self._set_busy(False)

    def _handle_logout_success(self) -> None:
        self._clear_session_state()
        self._set_busy(False)
        self.show_control_panel()
        self._set_status("ออกจากระบบแล้ว", "ok")

    def _apply_join_payload(self, room_code: str, join_payload: dict) -> None:
        student = join_payload.get("student") or {}
        self.config["room_code"] = normalize_room_code(room_code)
        self.config["student_id"] = str(student.get("id") or "")
        self.config["student_name"] = str(student.get("name") or "")
        self.room_code_var.set(self.config["room_code"])
        self._save_runtime_state()
        state = join_payload.get("state")
        if state:
            self._ingest_state(state)
        self.poll_wakeup.set()

    def _clear_session_state(self) -> None:
        self.current_user = None
        self.state_payload = None
        self.selected_option_var.set("")
        self.config["session_token"] = ""
        self.config["student_id"] = ""
        self.config["student_name"] = ""
        self.last_announced_question_id = ""
        self.last_result_signature = ""
        self.api.configure(session_token="")
        self._save_runtime_state()
        self.account_var.set("ยังไม่ได้เข้าสู่ระบบ")
        self.room_status_var.set("ยังไม่ได้เข้าห้องเรียน")
        self.summary_var.set("ยังไม่มีข้อมูลนักเรียน")
        self.linked_teachers_var.set("ยังไม่มีครูที่เชื่อมกับบัญชีนี้")
        self.last_result_var.set("ยังไม่มีผลการตอบล่าสุด")
        self.active_question_var.set("ยังไม่มีคำถามเปิดอยู่")
        self._render_question_window()
        self._stop_speaking()
        self._hide_question_window()

    def _ingest_state(self, payload: dict) -> None:
        previous_question_id = ""
        previous_result_signature = self.last_result_signature
        if self.state_payload and self.state_payload.get("active_question"):
            previous_question_id = self.state_payload["active_question"].get("id") or ""

        self.state_payload = payload
        student = payload.get("student") or {}
        self.config["student_id"] = str(student.get("id") or self.config.get("student_id") or "")
        self.config["student_name"] = str(student.get("name") or self.config.get("student_name") or "")
        self._save_runtime_state()
        self._render_main_summary()
        self._render_question_window()

        current_question = payload.get("active_question")
        current_question_id = current_question.get("id") if current_question else ""

        if current_question and current_question.get("submitted"):
            self.selected_option_var.set(current_question.get("selected_option_id") or "")
        elif current_question_id != previous_question_id:
            self.selected_option_var.set("")

        if current_question and current_question_id != previous_question_id:
            self._announce_new_question(current_question)
        elif not current_question and previous_question_id:
            self._stop_speaking()
            self._hide_question_window()

        self.last_result_signature = self._signature_for_last_result(payload.get("last_result"))
        if self.last_result_signature and self.last_result_signature != previous_result_signature:
            last_result = payload.get("last_result") or {}
            status_text = "ตอบถูก" if last_result.get("is_correct") else "ตอบผิด"
            self.notify(f"ผลล่าสุด: {status_text} ได้ {last_result.get('score_awarded', 0)} คะแนน")

    def _render_main_summary(self) -> None:
        if not self.current_user:
            self.account_var.set("ยังไม่ได้เข้าสู่ระบบ")
        else:
            self.account_var.set(
                f"เข้าสู่ระบบแล้ว: {self.current_user['display_name']} (@{self.current_user['username']})"
            )

        if not self.state_payload:
            self.room_status_var.set("ยังไม่ได้เข้าห้องเรียน")
            self.summary_var.set("ยังไม่มีข้อมูลนักเรียน")
            self.linked_teachers_var.set("ยังไม่มีครูที่เชื่อมกับบัญชีนี้")
            self.last_result_var.set("ยังไม่มีผลการตอบล่าสุด")
            self.active_question_var.set("ยังไม่มีคำถามเปิดอยู่")
            self._update_voice_labels()
            return

        room = self.state_payload.get("room") or {}
        student = self.state_payload.get("student") or {}
        self.room_status_var.set(
            f"ห้อง {room.get('code', self.config.get('room_code', '-'))} | ครู {room.get('teacher_label', '-')}"
        )
        self.summary_var.set(
            "\n".join(
                [
                    f"ชื่อ: {student.get('name', '-')}",
                    f"กลุ่ม: {student.get('group_label') or '-'}",
                    f"คะแนนรวม: {student.get('total_score', 0)}",
                    f"ตอบถูก: {student.get('correct_count', 0)}",
                    f"ตอบผิด: {student.get('wrong_count', 0)}",
                    f"ความแม่นยำ: {student.get('accuracy', 0)}%",
                ]
            )
        )

        linked_teachers = self.state_payload.get("linked_teachers") or []
        if linked_teachers:
            self.linked_teachers_var.set(
                "\n".join(
                    f"- {teacher.get('display_name', '-')} (@{teacher.get('username', '-')}) ห้องล่าสุด {teacher.get('last_room_code') or '-'}"
                    for teacher in linked_teachers
                )
            )
        else:
            self.linked_teachers_var.set("ยังไม่มีครูที่เชื่อมกับบัญชีนี้")

        last_result = self.state_payload.get("last_result")
        if last_result:
            correctness = "ตอบถูก" if last_result.get("is_correct") else "ตอบผิด"
            self.last_result_var.set(
                "\n".join(
                    [
                        f"คำถาม: {last_result.get('question_prompt', '-')}",
                        f"ผลลัพธ์: {correctness}",
                        f"คำตอบของคุณ: {last_result.get('selected_option_label', '-')} {last_result.get('selected_option_text', '')}",
                        f"เฉลย: {last_result.get('correct_option_label', '-')} {last_result.get('correct_option_text', '')}",
                        f"คะแนนที่ได้: {last_result.get('score_awarded', 0)}",
                    ]
                )
            )
        else:
            self.last_result_var.set("ยังไม่มีผลการตอบล่าสุด")

        question = self.state_payload.get("active_question")
        if question:
            question_status = "ตอบแล้ว" if question.get("submitted") else "ยังไม่ตอบ"
            self.active_question_var.set(
                "\n".join(
                    [
                        f"คำถาม: {question.get('prompt', '-')}",
                        f"กลุ่มเป้าหมาย: {question.get('audience_label', 'ทั้งห้อง')}",
                        f"คะแนน: {question.get('points', 0)}",
                        f"สถานะ: {question_status}",
                    ]
                )
            )
        else:
            self.active_question_var.set("ยังไม่มีคำถามเปิดอยู่")

        self._update_voice_labels()

    def _render_question_window(self) -> None:
        question = self.state_payload.get("active_question") if self.state_payload else None
        if question is None:
            self.question_header_var.set("รอคำถามจากครู")
            self.question_prompt_var.set("เมื่อครูส่งคำถาม โปรแกรมจะเด้งหน้าต่างนี้ขึ้นมาเอง")
            self.question_tags_var.set("")
            self.question_status_var.set("ตอนนี้ยังไม่มีคำถามเปิดอยู่")
            if self.question_options_frame is not None:
                for child in self.question_options_frame.winfo_children():
                    child.destroy()
            if self.question_submit_button is not None:
                self.question_submit_button.configure(state="disabled")
            if self.question_replay_button is not None:
                self.question_replay_button.configure(state="disabled")
            self._update_voice_labels()
            return

        room = self.state_payload.get("room") or {}
        teacher_label = room.get("teacher_label", "ครู")
        self.question_header_var.set(
            f"{teacher_label} ส่งคำถามใหม่ | ห้อง {room.get('code', self.config.get('room_code', '-'))} | {question.get('audience_label', 'ทั้งห้อง')}"
        )
        self.question_prompt_var.set(question.get("prompt", "-"))
        tags = question.get("tags") or []
        if tags:
            self.question_tags_var.set("Tag: " + ", ".join(str(tag) for tag in tags))
        else:
            self.question_tags_var.set("ไม่มี tag สำหรับข้อนี้")

        submitted = bool(question.get("submitted"))
        if submitted:
            self.question_status_var.set(
                f"คุณตอบแล้ว: {question.get('selected_option_label', '-')} {question.get('selected_option_text', '')} | รอครูปิดคำถาม"
            )
        else:
            self.question_status_var.set("เลือกคำตอบแล้วกดส่งได้ทันที")

        if self.question_options_frame is not None:
            for child in self.question_options_frame.winfo_children():
                child.destroy()
            self.question_radio_buttons = []
            for option in question.get("options") or []:
                radio = ttk.Radiobutton(
                    self.question_options_frame,
                    text=f"{option.get('label', '-')} . {option.get('text', '')}",
                    variable=self.selected_option_var,
                    value=option.get("id", ""),
                )
                radio.pack(anchor="w", fill="x", pady=4)
                if submitted:
                    radio.configure(state="disabled")
                self.question_radio_buttons.append(radio)

        if self.question_submit_button is not None:
            self.question_submit_button.configure(state="disabled" if submitted or self.busy else "normal")
        if self.question_replay_button is not None:
            self.question_replay_button.configure(
                state="normal" if self.config.get("voice_enabled", True) and not self.busy else "disabled"
            )
        self._update_voice_labels()

    def _announce_new_question(self, question: dict) -> None:
        question_id = str(question.get("id") or "")
        if not question_id or question_id == self.last_announced_question_id:
            return

        self.last_announced_question_id = question_id
        self._show_question_window()
        self.root.bell()
        self.notify("มีคำถามใหม่จากครู")
        self._speak_question(question)
        self._set_status("ครูส่งคำถามใหม่แล้ว", "ok")

    def _signature_for_last_result(self, payload: dict | None) -> str:
        if not payload:
            return ""
        parts = [
            str(payload.get("question_prompt") or ""),
            str(payload.get("closed_at") or ""),
            str(payload.get("answered_at") or ""),
            str(payload.get("score_awarded") or ""),
            str(payload.get("selected_option_label") or ""),
        ]
        return "|".join(parts)

    def _build_speech_text(self, question: dict) -> str:
        options_text = ". ".join(
            f"ข้อ {option.get('label', '-')} {option.get('text', '')}"
            for option in (question.get("options") or [])
        )
        return f"ครูส่งคำถามใหม่ {question.get('prompt', '')}. {options_text}. กรุณาเลือกคำตอบที่ถูกต้อง"

    def _speak_question(self, question: dict) -> None:
        if not self.config.get("voice_enabled", True):
            return

        text = self._build_speech_text(question).strip()
        if not text:
            return

        self._stop_speaking()

        command = (
            "Add-Type -AssemblyName System.Speech; "
            "$text = [Console]::In.ReadToEnd(); "
            "$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$speaker.Rate = 0; "
            "try { "
            "$culture = [System.Globalization.CultureInfo]::GetCultureInfo('th-TH'); "
            "$speaker.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::NotSet, "
            "[System.Speech.Synthesis.VoiceAge]::NotSet, 0, $culture); "
            "} catch { } "
            "$speaker.Speak($text);"
        )

        try:
            self.tts_process = subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    command,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=CREATE_NO_WINDOW,
            )
            if self.tts_process.stdin:
                self.tts_process.stdin.write(text)
                self.tts_process.stdin.close()
        except OSError as exc:
            log(f"TTS failed: {exc}")

    def _stop_speaking(self) -> None:
        process = self.tts_process
        if not process:
            return
        if process.poll() is None:
            with contextlib_suppress():
                process.kill()
        self.tts_process = None

    def notify(self, message: str, title: str = APP_NAME) -> None:
        if not self.tray_icon:
            return
        try:
            self.tray_icon.notify(message, title)
        except Exception as exc:
            log(f"Tray notify failed: {exc}")

    def _refresh_tray_menu(self) -> None:
        if not self.tray_icon:
            return
        try:
            self.tray_icon.menu = self._build_tray_menu()
            self.tray_icon.update_menu()
        except Exception as exc:
            log(f"Tray menu refresh failed: {exc}")

    def run(self) -> int:
        self.root.mainloop()
        return 0

    def shutdown(self) -> None:
        self.stop_event.set()
        self.poll_wakeup.set()
        self._stop_speaking()
        self._hide_question_window()
        remove_pid_file()
        release_single_instance()

        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass

        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass


def write_pid_file() -> None:
    ensure_app_dir()
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")


def remove_pid_file() -> None:
    try:
        PID_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def acquire_single_instance() -> bool:
    global LOCK_SOCKET
    LOCK_SOCKET = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    LOCK_SOCKET.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        LOCK_SOCKET.bind((LOCK_HOST, LOCK_PORT))
        LOCK_SOCKET.listen(1)
        return True
    except OSError:
        return False


def release_single_instance() -> None:
    global LOCK_SOCKET
    if LOCK_SOCKET:
        with contextlib_suppress(OSError):
            LOCK_SOCKET.close()
    LOCK_SOCKET = None


def validate_configuration() -> int:
    config = load_config()
    payload = {
        "config_path": str(CONFIG_PATH),
        "pid_path": str(PID_PATH),
        "base_url": config["base_url"],
        "room_code": config["room_code"],
        "username": config["username"],
        "has_session_token": bool(config["session_token"]),
        "voice_enabled": bool(config["voice_enabled"]),
        "auto_hide_on_start": bool(config["auto_hide_on_start"]),
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Korpor native student tray client")
    parser.add_argument("--validate", action="store_true", help="Validate the local native client configuration and exit")
    parser.add_argument("--show", action="store_true", help="Show the control panel immediately on startup")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.validate:
        return validate_configuration()

    if not acquire_single_instance():
        log("Student native client is already running")
        return 0

    write_pid_file()
    client = StudentNativeClient(show_on_start=args.show)
    try:
        return client.run()
    finally:
        client.shutdown()


if __name__ == "__main__":
    sys.exit(main())
