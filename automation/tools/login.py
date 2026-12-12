#!/usr/bin/env python3
"""Login / logout MateLine lewat adb (email + password), plus alat kalibrasi.

Alur yang dipakai worker:
    python3 tools/login.py status --device emulator-5554
    python3 tools/login.py login  --device emulator-5554 --email x@y.z
        (password dibaca dari environment RMP_PASSWORD)
    python3 tools/login.py logout --device emulator-5554

Label tombol/field bisa dikalibrasi tanpa mengubah kode: jalankan `probe`,
lalu salin nilai yang benar ke `data/login-ui.json` (lihat DEFAULT_UI).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ambil_koordinat as ak  # noqa: E402

PACKAGE = "com.huawei.matelinex.mobile"
SPLASH = ("com.huawei.matelinex.mobile/"
          "com.huawei.mateline.uiframework.temp1.SplashActivity")
UI_PATH = ROOT / "data" / "login-ui.json"

BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")

DEFAULT_UI = {
    "email_labels": ["email", "e-mail", "username", "nama pengguna",
                     "no. hp", "nomor hp", "phone", "akun"],
    "password_labels": ["password", "kata sandi", "sandi", "pin"],
    "login_labels": ["login", "log in", "masuk", "sign in", "selanjutnya",
                     "next", "lanjut", "verifikasi"],
    "home_labels": ["xl home", "pending saya", "homepage", "beranda", "leads"],
    "logout_labels": ["keluar", "logout", "log out", "sign out"],
    "menu_labels": ["profil", "akun", "menu", "pengaturan", "saya"],
    "login_activity": "LoginIndexActivity",
    "home_activity": "temp1.main.MainActivity",
    "guide_labels": ["skip", "lewati"],
    "env_save_labels": ["save", "simpan"],
    "env": "Production (HC Singapore)",
    "login_timeout": 150,
    "logout_mode": "auto",          # auto | ui | clear
    # Kalau UI MateLine berubah, isi langkah eksplisit di data/login-ui.json:
    # "login_steps": [
    #   {"tap": "Email", "type": "{email}"},
    #   {"tap": "Password", "type": "{password}"},
    #   {"tap": "Login"}
    # ],
    # "logout_steps": [{"tap": "Profil"}, {"tap": "Keluar"}],
    "login_steps": [],
    "logout_steps": [],
}

LOGIN_PERMS = [
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.ACCESS_COARSE_LOCATION",
    "android.permission.CAMERA",
    "android.permission.POST_NOTIFICATIONS",
    "android.permission.READ_MEDIA_IMAGES",
]


def sh(args: list, check: bool = True, timeout: int = 60,
       input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, capture_output=True, text=True, check=check, timeout=timeout,
        input=input_text,
    )


def adb(device: str, *args: str, check: bool = True) -> str:
    proc = sh(["adb", "-s", device, *args], check=check)
    return proc.stdout


def shell(device: str, command: str, check: bool = True) -> str:
    proc = sh(["adb", "-s", device, "shell", command], check=check)
    return proc.stdout


def load_ui() -> dict:
    ui = dict(DEFAULT_UI)
    try:
        data = json.loads(UI_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            ui.update(data)
    except (OSError, ValueError):
        pass
    if os.environ.get("RMP_ENV"):
        ui["env"] = os.environ["RMP_ENV"]
    return ui


# --------------------------------------------------------------------------
# deteksi layar
# --------------------------------------------------------------------------
def current_activity(device: str) -> str:
    out = adb(device, "shell", "dumpsys", "activity", "activities", check=False)
    for line in out.splitlines():
        if "mResumedActivity" in line or "topResumedActivity" in line:
            return line.strip()
    return ""


def is_login_screen(device: str, ui: dict | None = None) -> bool:
    ui = ui or load_ui()
    act = current_activity(device)
    if act:
        # Activity yang benar-benar di atas; dumpsys window bisa menyimpan
        # activity lama yang sudah tidak tampil (activity leak).
        return bool(ui.get("login_activity") and ui["login_activity"] in act)
    out = adb(device, "shell", "dumpsys", "window", check=False)
    return bool(ui.get("login_activity") and ui["login_activity"] in out)


def home_activity(device: str, ui: dict | None = None) -> bool:
    """True kalau activity teratas adalah halaman utama MateLine."""
    ui = ui or load_ui()
    act = current_activity(device)
    return bool(ui.get("home_activity") and ui["home_activity"] in act)


def home_visible(device: str, ui: dict | None = None) -> bool:
    ui = ui or load_ui()
    try:
        items = ak.ocr_screen(device)
    except Exception:
        return False
    teks = " ".join(str(it.get("text", "")) for it in items).lower()
    return any(label.lower() in teks for label in ui["home_labels"])


# --------------------------------------------------------------------------
# interaksi UI
# --------------------------------------------------------------------------
def parse_bounds(value: str):
    m = BOUNDS.search(value or "")
    if not m:
        return None
    x1, y1, x2, y2 = (int(v) for v in m.groups())
    return x1, y1, x2, y2


def tap_bounds(device: str, bounds: tuple) -> None:
    x1, y1, x2, y2 = bounds
    adb(device, "shell", "input", "tap", str((x1 + x2) // 2),
        str((y1 + y2) // 2))


def node_text(node) -> str:
    return " ".join(
        (node.get(attr) or "").strip()
        for attr in ("text", "content-desc", "hint")
    ).strip()


def subtree_text(node) -> str:
    parts = []
    for child in node.iter("node"):
        text = node_text(child)
        if text:
            parts.append(text)
    return " ".join(parts).strip()


def editables(root):
    out = []
    for node in root.iter("node"):
        cls = node.get("class", "")
        if "EditText" in cls or node.get("editable") == "true":
            bounds = parse_bounds(node.get("bounds", ""))
            if bounds:
                out.append({"node": node, "bounds": bounds,
                            "text": subtree_text(node)})
    return out


def clickables(root):
    out = []
    for node in root.iter("node"):
        if node.get("clickable") == "true" or node.get("class", "").endswith("Button"):
            bounds = parse_bounds(node.get("bounds", ""))
            if bounds:
                out.append({"node": node, "bounds": bounds,
                            "text": subtree_text(node)})
    return out


def find_by_labels(items, labels):
    labels = [x.lower() for x in labels if x]
    for item in items:
        teks = item["text"].lower()
        if any(label in teks for label in labels):
            return item
    return None


def find_editable(eds, labels, prefer_index: int | None = None):
    hit = find_by_labels(eds, labels)
    if hit:
        return hit
    if prefer_index is not None and len(eds) > prefer_index:
        return eds[prefer_index]
    return None


def find_password_field(eds, ui):
    for item in eds:
        if item["node"].get("password") == "true":
            return item
    return find_editable(eds, ui["password_labels"])


def tap_item(device: str, item) -> None:
    tap_bounds(device, item["bounds"])


def clear_field(device: str, panjang: int = 30) -> None:
    """Kosongkan field yang sedang fokus (CTRL+A lalu hapus berulang)."""
    shell(device, "input keycombination 113 29", check=False)  # CTRL+A
    shell(device, "input keyevent 67", check=False)            # DEL
    shell(device, "input keyevent 28", check=False)            # CLEAR
    # Fallback: UI MateLine kadang mengabaikan CTRL+A, jadi hapus per karakter.
    hapus = " ".join(["67"] * max(1, min(int(panjang) + 4, 80)))
    shell(device, "input keyevent " + hapus, check=False)


def type_text(device: str, text: str) -> None:
    """Ketik teks dengan aman untuk shell adb (spasi -> %s)."""
    encoded = text.replace(" ", "%s")
    shell(device, "input text " + shlex.quote(encoded))


KODE_TOMBOL = {chr(ord("a") + i): 29 + i for i in range(26)}
KODE_TOMBOL.update({str(n): 7 + n for n in range(10)})
KODE_TOMBOL.update({"@": 77, ".": 56, "-": 69, " ": 62, "#": 18,
                      "!": 8, "$": 11, "%": 12, "&": 14, "*": 17})


def type_secret(device: str, text: str) -> None:
    """Ketik password per karakter (keyevent), bukan ditempel sekaligus.

    Sebagian aplikasi memperlakukan teks hasil commit IME/`input text` berbeda
    dari pengetikan; field password MateLine termasuk yang begitu.
    """
    for ch in text:
        if ch == "_":
            shell(device, "input keycombination 59 69")
        elif ch.isupper() and ch.lower() in KODE_TOMBOL:
            shell(device, f"input keycombination 59 {KODE_TOMBOL[ch.lower()]}")
        elif ch in KODE_TOMBOL:
            shell(device, f"input keyevent {KODE_TOMBOL[ch]}")
        else:
            shell(device, "input text " + shlex.quote(ch))
        time.sleep(0.05)


def press_enter(device: str) -> None:
    shell(device, "input keyevent 66")


def tap_text_any(device: str, label: str) -> bool:
    """Ketuk elemen berlabel teks (UI dump dulu, OCR sebagai cadangan)."""
    root = dump_ui(device)
    if root is not None:
        item = (find_by_labels(editables(root), [label])
                or find_by_labels(clickables(root), [label]))
        if item:
            tap_item(device, item)
            return True
    try:
        items = ak.ocr_screen(device)
    except Exception:
        return False
    low = label.lower()
    for item in items:
        if low in str(item.get("text", "")).lower():
            x = item["x"] + item["w"] // 2
            y = item["y"] + item["h"] // 2
            adb(device, "shell", "input", "tap", str(int(x)), str(int(y)))
            return True
    return False


def jalankan_steps(device: str, steps: list, email: str = "",
                   password: str = "") -> None:
    """Jalankan langkah kalibrasi dari data/login-ui.json."""
    for step in steps:
        if not isinstance(step, dict):
            continue
        label = step.get("tap")
        if label and not tap_text_any(device, str(label)):
            raise RuntimeError(f"teks {label!r} tidak ditemukan di layar")
        if "type" in step:
            value = str(step["type"])
            value = value.replace("{email}", email).replace("{password}", password)
            clear_field(device)
            type_text(device, value)
        press = step.get("press")
        if press == "enter":
            press_enter(device)
        if step.get("key"):
            shell(device, f"input keyevent {int(step['key'])}")
        time.sleep(float(step.get("sleep", 0.8)))


def start_app(device: str, wait: float = 5.0) -> None:
    adb(device, "shell", "am", "force-stop", PACKAGE, check=False)
    adb(device, "shell", "am", "start", "-f", "0x10008000",
        "-n", SPLASH, check=False)
    time.sleep(wait)


def grant_permissions(device: str) -> None:
    for perm in LOGIN_PERMS:
        adb(device, "shell", "pm", "grant", PACKAGE, perm, check=False)


def dump_ui(device: str):
    root = ak.dump_ui(device)
    return root


def _semua_node(root):
    """Iterasi (node, bounds) yang punya bounds valid."""
    for node in root.iter("node"):
        bounds = parse_bounds(node.get("bounds", ""))
        if bounds:
            yield node, bounds


def _teks_halaman(root) -> str:
    return " ".join(subtree_text(n).lower() for n in root.iter("node")).strip()


def _tap_teks(device: str, root, labels, area_maks: int | None = None) -> bool:
    """Ketuk node berlabel teks (klikabel atau tidak) dengan area terkecil."""
    labels = [x.lower() for x in labels if x]
    if not labels:
        return False
    kandidat = []
    for node, bounds in _semua_node(root):
        teks = node_text(node).lower()
        if not teks or not any(label in teks for label in labels):
            continue
        x1, y1, x2, y2 = bounds
        luas = (x2 - x1) * (y2 - y1)
        if area_maks and luas > area_maks:
            continue
        kandidat.append((luas, bounds))
    if not kandidat:
        return False
    kandidat.sort(key=lambda item: item[0])
    tap_bounds(device, kandidat[0][1])
    return True


def _ada_dialog(root) -> bool:
    teks = _teks_halaman(root)
    return ("information" in teks
            or "environment migration" in teks
            or "select the environment manually" in teks)


def setujui_privacy(device: str, root, ui: dict, paksa: bool = False) -> bool:
    """Centang "I have read and agree" lalu OK pada dialog informasinya.

    `paksa=True` mencentang ulang walau percobaan sebelumnya sudah menandai
    selesai; dipakai kalau klik LOG IN tidak bereaksi (state checkbox tidak
    bisa dibaca dari uiautomator).
    """
    if ui.get("_privacy_ok") and not paksa:
        return False
    target = None
    for node, bounds in _semua_node(root):
        rid = (node.get("resource-id") or "").lower()
        teks = node_text(node).lower()
        if rid.endswith("privacy_checkbox") or "read and agree" in teks \
                or "telah membaca" in teks:
            target = bounds
            break
    if target is None:
        ui["_privacy_ok"] = True
        return False
    tap_bounds(device, target)
    time.sleep(1.5)
    root2 = dump_ui(device)
    if root2 is not None and _ada_dialog(root2):
        _tap_teks(device, root2, ["ok", "agree", "setuju", "iya"])
        time.sleep(1.0)
    ui["_privacy_ok"] = True
    return True


def urus_environment(device: str, ui: dict, percobaan: int = 3) -> bool:
    """Pilih environment (Auto Addressing / EnvConfigure) lalu SAVE."""
    target = (ui.get("env") or "").strip().lower()
    for _ in range(percobaan):
        act = current_activity(device)
        if "EnvAutoDetectActivity" not in act and "EnvConfigureActivity" not in act:
            return True
        root = dump_ui(device)
        if root is None:
            time.sleep(2)
            continue
        teks = _teks_halaman(root)
        if _ada_dialog(root):
            _tap_teks(device, root, ["ok", "agree", "iya", "setuju"])
            time.sleep(1.5)
            continue

        # Cari baris environment; utamakan nama yang persis.
        persis = dekat = None
        for node, bounds in _semua_node(root):
            label = node_text(node).strip().lower()
            if not label:
                continue
            if label == target:
                persis = bounds
                break
            if dekat is None and target and target in label:
                dekat = bounds
        pilih = persis or dekat

        if pilih is not None:
            tap_bounds(device, pilih)
            time.sleep(1.2)
            for node, b in _semua_node(root):
                rid = (node.get("resource-id") or "").lower()
                cls = (node.get("class") or "").lower()
                if (rid.endswith("be_checked") or "radiobutton" in cls
                        or "checkbox" in cls) and b[1] <= pilih[3] and b[3] >= pilih[1]:
                    tap_bounds(device, b)
                    time.sleep(0.8)
                    break
            root = dump_ui(device) or root
            if _ada_dialog(root):
                _tap_teks(device, root, ["ok", "agree", "iya", "setuju"])
                time.sleep(1.5)
                root = dump_ui(device) or root
            _tap_teks(device, root, ui.get("env_save_labels") or ["save", "simpan"],
                      area_maks=1080 * 400)
            time.sleep(3.0)
            continue

        if "query failed" in teks or "no environments recommended" in teks \
                or "available environments" in teks:
            # Daftar gagal dimuat / kosong: buka daftar lengkap atau ulangi.
            if not _tap_teks(device, root, ["more", "manually select"],
                             area_maks=1080 * 300):
                tap_bounds(device, (540, 900, 540, 900))
            time.sleep(3.0)
            continue
        break
    return "EnvAutoDetectActivity" not in current_activity(device) \
        and "EnvConfigureActivity" not in current_activity(device)


def siapkan_layar_login(device: str, ui: dict, batas: int = 10) -> str:
    """Lewati onboarding/privacy/environment sampai form login atau home.

    Return: "home" | "login" | "guide" | "env" | "dialog" | "lain".
    """
    tahap = "lain"
    for _ in range(batas):
        if home_activity(device, ui):
            return "home"
        root = dump_ui(device)
        if root is None:
            time.sleep(2)
            continue
        teks = _teks_halaman(root)
        if _ada_dialog(root):
            if _tap_teks(device, root, ["ok", "agree", "iya", "setuju"]):
                tahap = "dialog"
                time.sleep(1.5)
                continue
        if ("environment" in teks or "addressing" in teks) and (
                "save" in teks or "simpan" in teks
                or "available environments" in teks
                or "query failed" in teks):
            if urus_environment(device, ui):
                tahap = "env"
                continue
        guide = find_by_labels(clickables(root), ui.get("guide_labels") or ["skip"])
        if guide:
            tap_item(device, guide)
            tahap = "guide"
            time.sleep(2)
            continue
        if len(editables(root)) >= 2:
            return "login"
        time.sleep(2)
    return tahap


def _klik_login(device: str, ui: dict) -> bool:
    root = dump_ui(device)
    if root is None:
        press_enter(device)
        return False
    tombol = find_by_labels(clickables(root), ui["login_labels"])
    if tombol:
        tap_item(device, tombol)
        return True
    press_enter(device)
    return False


def _logcat(device: str) -> str:
    return adb(device, "shell", "logcat", "-d", check=False)


def _klik_dan_cek(device: str, ui: dict, sabar: float = 10.0) -> str:
    """Klik LOG IN dan cek apakah app benar-benar mengirim permintaan.

    Return: "home" | "env" | "login" (permintaan terkirim) | "inert".
    """
    adb(device, "shell", "logcat", "-c", check=False)
    _klik_login(device, ui)
    batas = time.time() + sabar
    while time.time() < batas:
        act = current_activity(device)
        if home_activity(device, ui):
            return "home"
        if "EnvAutoDetectActivity" in act or "EnvConfigureActivity" in act:
            return "env"
        out = _logcat(device)
        if "[LOGIN]" in out and ("[HTTP]" in out or "register" in out
                                 or "login fail" in out or "login success" in out):
            return "login"
        time.sleep(2)
    return "inert"


def _pesan_gagal(device: str) -> str:
    """Ambil pesan kegagalan login terakhir dari logcat (tanpa password)."""
    for line in reversed(_logcat(device).splitlines()):
        if "login fail" in line:
            return line.split("]")[-1].strip()[:200]
    return ""


def _env_terpilih(device: str) -> bool:
    """True kalau layar login sudah menampilkan environment (bukan Auto Addressing)."""
    root = dump_ui(device)
    if root is None:
        return False
    for node, _ in _semua_node(root):
        if (node.get("resource-id") or "").endswith("env_btn"):
            teks = node_text(node).lower()
            return bool(teks) and "addressing" not in teks
    return False


def _tunggu_masuk(device: str, ui: dict, deadline: float) -> str:
    """Tunggu sampai MainActivity. Return "home" | "env" | "timeout"."""
    while time.time() < deadline:
        act = current_activity(device)
        if ui.get("home_activity") and ui["home_activity"] in act:
            return "home"
        if "EnvAutoDetectActivity" in act or "EnvConfigureActivity" in act:
            return "env"
        if act and not is_login_screen(device, ui) and home_visible(device, ui):
            return "home"
        if "login fail" in _logcat(device):
            return "gagal"
        time.sleep(2)
    return "timeout"


def _isi_kredensial(device: str, ui: dict, email: str, password: str) -> bool:
    """Isi email + password; bersihkan dulu dan verifikasi hasilnya."""
    root = dump_ui(device)
    if root is None:
        return False
    eds = editables(root)
    if not eds:
        return False
    email_field = find_editable(eds, ui["email_labels"], prefer_index=0)
    if email_field is not None:
        sudah = node_text(email_field["node"]).strip().lower()
        if sudah != (email or "").strip().lower():
            tap_item(device, email_field)
            clear_field(device, max(len(sudah), 30))
            type_text(device, email)
            time.sleep(0.6)

    for _ in range(2):
        eds = editables(dump_ui(device) or root)
        password_field = find_password_field(eds, ui)
        if password_field is None:
            return False
        tap_item(device, password_field)
        clear_field(device, max(len(node_text(password_field["node"])), len(password)))
        type_secret(device, password)
        time.sleep(0.6)
        eds = editables(dump_ui(device) or root)
        password_field = find_password_field(eds, ui)
        if password_field is not None and \
                len(node_text(password_field["node"])) == len(password):
            return True
    return False


def pastikan_xl_home(device: str, ui: dict) -> bool:
    """Setelah login, XL Home hilang dari My tools; tambahkan lewat menu Add.

    Tanpa XL Home, menu Pending Saya tidak ada dan alur RMP tidak bisa jalan.
    """
    act = current_activity(device)
    # Jangan menyentuh layar login/MFA/environment: bukan urusan XL Home.
    if any(k in act for k in ("LoginIndexActivity", "MFAActivity",
                              "EnvAutoDetectActivity", "EnvConfigureActivity")):
        return False
    if not act or "nexuslauncher" in act.lower() or "matelinex.mobile" not in act:
        start_app(device, wait=8.0)
        grant_permissions(device)
    for _ in range(5):
        root = dump_ui(device)
        if root is None:
            return False
        teks = _teks_halaman(root)
        # Sudah di dalam XL Home (webview Pending Saya / My Leads) = tool ada.
        if "pending saya" in teks or "my leads" in teks:
            return True
        if "my tools" in teks:
            if "xl home" in teks and "edit my tools" not in teks:
                return True
            if "edit my tools" in teks:
                _tap_teks(device, root, ["xl home"], area_maks=1080 * 220)
                time.sleep(1.5)
                root = dump_ui(device) or root
                _tap_teks(device, root, ["save"], area_maks=1080 * 220)
                time.sleep(2.5)
                continue
            if _tap_teks(device, root, ["add"], area_maks=1080 * 220):
                time.sleep(2.5)
                continue
            return False
        # Sedang di webview (XL Home/Pending Saya): ketuk panah kembali.
        kembali = None
        for node, b in _semua_node(root):
            if (node.get("class") or "").endswith("ImageView") \
                    and b[0] < 200 and b[3] < 400:
                kembali = b
                break
        if kembali is not None:
            tap_bounds(device, kembali)
        else:
            shell(device, "input keyevent 4")
        time.sleep(2.5)
    root = dump_ui(device)
    return root is not None and "xl home" in _teks_halaman(root)


def lewati_guide(device: str, ui: dict | None = None, batas: int = 8) -> bool:
    """Tutup layar onboarding "One-touch navigation" (tombol SKIP)."""
    ui = ui or load_ui()
    for _ in range(batas):
        root = dump_ui(device)
        if root is None:
            time.sleep(1)
            continue
        tombol = find_by_labels(clickables(root),
                                ui.get("guide_labels") or ["skip"])
        if not tombol:
            return True
        tap_item(device, tombol)
        time.sleep(2)
    return True


def wait_login_done(device: str, ui: dict, timeout: int | None = None) -> bool:
    timeout = int(timeout or ui.get("login_timeout", 150))
    return _tunggu_masuk(device, ui, time.time() + timeout) == "home"


# --------------------------------------------------------------------------
# aksi
# --------------------------------------------------------------------------
def status(device: str) -> dict:
    ui = load_ui()
    act = current_activity(device)
    login = is_login_screen(device, ui)
    running = bool(shell(device, f"pidof {PACKAGE}", check=False).strip())
    mfa = "MFAActivity" in act
    env = "EnvAutoDetectActivity" in act or "EnvConfigureActivity" in act
    # Layar pra-login: privacy/guide/splash bukan berarti sesi aktif.
    pra = any(k in act for k in ("PrivacyStatementActivity", "GuideActivity",
                                 "SplashActivity"))
    home = home_activity(device, ui) or (
        home_visible(device, ui) if not login else False)
    # Konservatif: hanya anggap login kalau benar-benar di home MateLine.
    # False positive di sini berbahaya (worker lanjut tanpa sesi).
    logged_in = (running and not login and not mfa and not env and not pra
                 and home and "matelinex.mobile" in act)
    return {
        "device": device,
        "logged_in": logged_in,
        "login_screen": login,
        "mfa": mfa,
        "app_running": running,
        "home_visible": home,
        "activity": act,
    }


def login(device: str, email: str, password: str,
          timeout: int | None = None) -> dict:
    debug = bool(os.environ.get("RMP_LOGIN_DEBUG"))

    def dbg(pesan: str) -> None:
        if debug:
            act = current_activity(device)
            act = act.split("com.huawei.matelinex.mobile/")[-1].rstrip("}")
            print(f"[login] {pesan} | {act}", flush=True)

    ui = load_ui()
    ui["_privacy_ok"] = False
    start_app(device, wait=6.0)
    grant_permissions(device)
    batas = time.time() + int(timeout or ui.get("login_timeout", 150))

    errors = []
    steps = ui.get("login_steps") or []
    if steps:
        try:
            jalankan_steps(device, steps, email, password)
            if wait_login_done(device, ui, timeout):
                return {"ok": True, "device": device, "email": email,
                        "hasil": "login sukses (login_steps)"}
            errors.append("login_steps selesai tetapi belum masuk")
        except Exception as exc:
            errors.append(f"login_steps: {exc}")

    # RMP_LOGIN_ONCE=1: cukup satu percobaan (hindari menghabiskan
    # jatah percobaan akun saat menguji password).
    maks_putaran = 1 if os.environ.get("RMP_LOGIN_ONCE") else 4
    for putaran in range(maks_putaran):
        tahap = siapkan_layar_login(device, ui)
        dbg(f"putaran {putaran + 1}: tahap={tahap} privacy={ui.get('_privacy_ok')}")
        if tahap == "home":
            xl = pastikan_xl_home(device, ui)
            return {"ok": True, "device": device, "email": email,
                    "hasil": "sudah login", "xl_home": xl}
        if tahap != "login":
            errors.append(f"putaran {putaran + 1}: layar {tahap} belum dilewati")
            continue
        if not _isi_kredensial(device, ui, email, password):
            errors.append(f"putaran {putaran + 1}: field login tidak ditemukan")
            continue

        hasil = _klik_dan_cek(device, ui)
        dbg(f"klik: {hasil}")
        if hasil == "inert":
            # Privacy belum tercentang: centang lalu kirim sekali lagi.
            root = dump_ui(device)
            if root is not None:
                setujui_privacy(device, root, {"_privacy_ok": False}, paksa=True)
            time.sleep(1)
            hasil = _klik_dan_cek(device, ui)
            dbg(f"klik ulang: {hasil}")
        if hasil == "login":
            hasil = _tunggu_masuk(device, ui, min(batas, time.time() + 120))
            dbg(f"tunggu login: {hasil}")

        if hasil == "home":
            xl = pastikan_xl_home(device, ui)
            return {"ok": True, "device": device, "email": email,
                    "hasil": "login sukses", "putaran": putaran + 1,
                    "xl_home": xl}
        if hasil == "env":
            urus_environment(device, ui)
            continue
        pesan = _pesan_gagal(device) if hasil == "gagal" else ""
        dbg(f"putaran {putaran + 1}: gagal ({hasil}) {pesan}")
        errors.append(f"putaran {putaran + 1}: {pesan or 'masih di layar login'}")
        if hasil == "gagal":
            # Password ditolak server: berhenti, jangan habiskan jatah percobaan.
            break

    # bukti untuk kalibrasi
    try:
        ak.simpan_bukti(device, "login-gagal", ak.ocr_screen(device))
    except Exception:
        pass
    return {"ok": False, "device": device, "email": email,
            "hasil": "login gagal", "errors": errors}


def logout(device: str, mode: str | None = None) -> dict:
    """Logout akun aktif.

    mode=ui    : cari tombol keluar di layar sekarang (kalau app punya).
    mode=clear : `pm clear` (deterministik, tapi izin aplikasi direset).
    auto       : coba ui, lalu clear.
    """
    ui = load_ui()
    mode = (mode or ui.get("logout_mode") or "auto").lower()
    if mode in ("auto", "ui"):
        steps = ui.get("logout_steps") or []
        if steps:
            try:
                jalankan_steps(device, steps)
                time.sleep(2)
                if is_login_screen(device, ui):
                    return {"ok": True, "device": device, "mode": "ui"}
            except Exception:
                pass
            if mode == "ui":
                return {"ok": False, "device": device, "mode": "ui",
                        "hasil": "logout_steps gagal"}
        try:
            items = ak.ocr_screen(device)
            hit = next((it for it in items
                        if any(label in str(it.get("text", "")).lower()
                               for label in ui["logout_labels"])), None)
        except Exception:
            hit = None
        if hit:
            x = hit["x"] + hit["w"] // 2
            y = hit["y"] + hit["h"] // 2
            adb(device, "shell", "input", "tap", str(int(x)), str(int(y)))
            time.sleep(3)
            if is_login_screen(device, ui):
                return {"ok": True, "device": device, "mode": "ui"}
            if mode == "ui":
                return {"ok": False, "device": device, "mode": "ui",
                        "hasil": "tombol keluar diketuk tetapi sesi masih aktif"}
            # auto: lanjut ke pm clear di bawah

    adb(device, "shell", "pm", "clear", PACKAGE, check=False)
    grant_permissions(device)
    start_app(device, wait=5.0)
    return {"ok": True, "device": device, "mode": "clear"}


def probe(device: str) -> dict:
    start_app(device, wait=6.0)
    items = []
    try:
        items = ak.ocr_screen(device)
        ak.simpan_bukti(device, "login-probe", items)
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}
    root = dump_ui(device)
    dump_path = None
    if root is not None:
        dump_path = ROOT / "data" / "log" / f"login-probe-{int(time.time())}.xml"
        dump_path.write_text(
            ET.tostring(root, encoding="unicode"), encoding="utf-8"
        )
    return {
        "ok": True,
        "device": device,
        "login_screen": is_login_screen(device),
        "activity": current_activity(device),
        "editables": [e["text"] for e in editables(root)] if root is not None else [],
        "clickables": [c["text"] for c in clickables(root) if c["text"]]
        if root is not None else [],
        "ocr": [it.get("text") for it in items],
        "dump": str(dump_path) if dump_path else None,
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("aksi", choices=["status", "login", "logout", "probe",
                                    "ensure-xl-home", "skip-guide"])
    p.add_argument("--device", default=os.environ.get("DEVICE", ""))
    p.add_argument("--email", default=os.environ.get("RMP_EMAIL", ""))
    p.add_argument("--password", default=None,
                   help="hindari; lebih aman lewat env RMP_PASSWORD")
    p.add_argument("--mode", default=None, help="mode logout: auto|ui|clear")
    p.add_argument("--timeout", type=int, default=None)
    p.add_argument("--pretty", action="store_true")
    args = p.parse_args(argv)

    device = args.device or (subprocess.run(
        ["adb", "devices"], capture_output=True, text=True
    ).stdout.splitlines()[1:2] or [""])[0].split("\t")[0]
    if not device:
        print(json.dumps({"ok": False, "error": "device tidak ditemukan"}))
        return 2

    if args.aksi == "status":
        hasil = status(device)
    elif args.aksi == "skip-guide":
        ok = lewati_guide(device)
        hasil = {"ok": ok, "device": device, "guide": ok}
    elif args.aksi == "ensure-xl-home":
        ui = load_ui()
        ok = pastikan_xl_home(device, ui)
        hasil = {"ok": ok, "device": device, "xl_home": ok}
    elif args.aksi == "probe":
        hasil = probe(device)
    elif args.aksi == "logout":
        hasil = logout(device, args.mode)
    else:
        password = args.password or os.environ.get("RMP_PASSWORD", "")
        if not args.email or not password:
            print(json.dumps({"ok": False, "error": "email/password kosong"}))
            return 2
        hasil = login(device, args.email, password, args.timeout)

    print(json.dumps(hasil, ensure_ascii=False,
                     indent=2 if args.pretty else None))
    return 0 if hasil.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
