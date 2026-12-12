"""Template HTML sederhana (tanpa framework) untuk dashboard."""
from __future__ import annotations

import html
from typing import Iterable, Optional

CSS = """
:root{
  --bg:#0b1220; --panel:#121c2e; --panel2:#0f1728; --line:#22304a;
  --text:#e6edf7; --muted:#8fa3c0; --accent:#3b82f6; --good:#22c55e;
  --warn:#f59e0b; --bad:#ef4444; --info:#38bdf8;
}
*{box-sizing:border-box}
body{margin:0;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,system-ui,sans-serif;
  background:radial-gradient(1200px 600px at 15% -10%,#16233a 0%,var(--bg) 55%);
  color:var(--text);min-height:100vh}
a{color:var(--info);text-decoration:none}
a:hover{text-decoration:underline}
.topbar{display:flex;align-items:center;gap:18px;padding:14px 22px;
  border-bottom:1px solid var(--line);background:rgba(11,18,32,.85);
  position:sticky;top:0;backdrop-filter:blur(8px);z-index:9}
.brand{font-weight:800;letter-spacing:.4px;font-size:15px}
.brand span{color:var(--accent)}
nav{display:flex;gap:14px;flex-wrap:wrap}
nav a{padding:6px 10px;border-radius:8px;color:var(--muted)}
nav a.active,nav a:hover{background:#182640;color:var(--text);text-decoration:none}
.spacer{flex:1}
.user{color:var(--muted);font-size:13px}
main{max-width:1180px;margin:24px auto 60px;padding:0 18px}
h1{font-size:20px;margin:0 0 4px}
h2{font-size:15px;margin:0 0 10px;color:#cfe0f7}
.sub{color:var(--muted);margin:0 0 18px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
  gap:12px;margin-bottom:20px}
.card{background:linear-gradient(180deg,var(--panel),var(--panel2));
  border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.card .label{color:var(--muted);font-size:12px;text-transform:uppercase;
  letter-spacing:.6px}
.card .value{font-size:26px;font-weight:750;margin-top:4px}
.panel{background:linear-gradient(180deg,var(--panel),var(--panel2));
  border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:18px}
table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:9px 8px;border-bottom:1px solid #1b2740;
  vertical-align:top}
th{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.5px}
tr:last-child td{border-bottom:none}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:11px;
  font-weight:700;letter-spacing:.3px;border:1px solid transparent}
.pill.READY,.pill.DONE,.pill.ONLINE,.pill.aktif{background:#0d2f1d;color:#6ee7a0;
  border-color:#1b5c37}
.pill.PENDING,.pill.NEW{background:#33260a;color:#fcd34d;border-color:#6b4e12}
.pill.RUNNING{background:#0b2b3d;color:#67d2f7;border-color:#155e75}
.pill.ERROR,.pill.FAILED,.pill.OFFLINE,.pill.NEEDS_LOGIN,.pill.SUSPENDED{
  background:#3a1414;color:#fca5a5;border-color:#7f1d1d}
.pill.CANCELLED{background:#1f2937;color:#9ca3af;border-color:#374151}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:18px}
@media(max-width:800px){.grid2{grid-template-columns:1fr}}
form.inline{display:inline}
button,.btn{font:inherit;cursor:pointer;border-radius:9px;border:1px solid var(--line);
  background:#182640;color:var(--text);padding:7px 12px}
button:hover,.btn:hover{background:#213356;text-decoration:none}
button.primary{background:var(--accent);border-color:#2563eb;color:#fff}
button.danger{background:#3a1414;border-color:#7f1d1d;color:#fca5a5}
button.small{padding:4px 9px;font-size:12px}
label{display:block;color:var(--muted);font-size:12px;margin:10px 0 4px}
input,select{width:100%;font:inherit;background:#0b1526;color:var(--text);
  border:1px solid var(--line);border-radius:9px;padding:8px 10px}
input[type=checkbox]{width:auto}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.form-actions{margin-top:14px;display:flex;gap:8px}
.alert{border-radius:10px;padding:10px 14px;margin-bottom:16px;border:1px solid}
.alert.ok{background:#0d2f1d;border-color:#1b5c37;color:#a7f3c1}
.alert.err{background:#3a1414;border-color:#7f1d1d;color:#fecaca}
.muted{color:var(--muted)}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}
.empty{color:var(--muted);padding:18px 4px}
.login-wrap{min-height:100vh;display:grid;place-items:center;padding:24px}
.login{width:min(420px,100%);background:linear-gradient(180deg,var(--panel),var(--panel2));
  border:1px solid var(--line);border-radius:18px;padding:26px}
.login h1{font-size:22px;margin-bottom:2px}
.foot{color:var(--muted);font-size:12px;text-align:center;margin-top:18px}
@media(max-width:600px){nav{gap:6px}.user{display:none}}
"""

PILL_LABELS = {
    "READY": "Siap", "NEW": "Baru", "ERROR": "Error",
    "NEEDS_LOGIN": "Perlu login", "SUSPENDED": "Nonaktif",
    "PENDING": "Menunggu", "RUNNING": "Jalan", "DONE": "Selesai",
    "FAILED": "Gagal", "CANCELLED": "Batal",
    "ONLINE": "Online", "OFFLINE": "Offline",
}


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def pill(status: str) -> str:
    status = (status or "").upper()
    return f'<span class="pill {esc(status)}">{esc(PILL_LABELS.get(status, status))}</span>'


def layout(title: str, body: str, user=None, active: str = "",
           refresh: int = 0, flash: Optional[dict] = None,
           csrf: str = "") -> str:
    nav_items = [
        ("/", "Ringkasan", "home"),
        ("/accounts", "Akun", "accounts"),
        ("/devices", "Device", "devices"),
        ("/jobs", "Antrian", "jobs"),
        ("/leads", "Lead", "leads"),
        ("/manual", "Perlu Manual", "manual"),
        ("/laporan", "Laporan", "laporan"),
        ("/settings", "Pengaturan", "settings"),
        ("/audit", "Audit", "audit"),
    ]
    nav = "".join(
        f'<a href="{href}" class="{"active" if name == active else ""}">{label}</a>'
        for href, label, name in nav_items
    )
    user_box = (
        f'<span class="user">{esc(user["username"])}</span>'
        f'<form method="post" action="/logout" class="inline">'
        f'{csrf_input(csrf)}'
        f'<button class="small">Keluar</button></form>'
        if user else ""
    )
    msgs = ""
    if flash:
        if flash.get("ok"):
            msgs += f'<div class="alert ok">{esc(flash["ok"])}</div>'
        if flash.get("err"):
            msgs += f'<div class="alert err">{esc(flash["err"])}</div>'
    meta = f'<meta http-equiv="refresh" content="{int(refresh)}">' if refresh else ""
    return f"""<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · RMP</title>
<link rel="stylesheet" href="/static/app.css">{meta}</head>
<body>
<header class="topbar">
  <div class="brand">RMP <span>Control</span></div>
  <nav>{nav}</nav>
  <div class="spacer"></div>{user_box}
</header>
<main>{msgs}{body}</main>
<footer class="foot">RMP multi-user · jadwal 11:00–22:00 WITA</footer>
</body></html>"""


def csrf_input(token: str) -> str:
    return f'<input type="hidden" name="csrf" value="{esc(token)}">'


def login_page(csrf: str, error: str = "", username: str = "") -> str:
    err = f'<div class="alert err">{esc(error)}</div>' if error else ""
    return f"""<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Masuk · RMP</title><link rel="stylesheet" href="/static/app.css"></head>
<body><div class="login-wrap"><div class="login">
  <h1>RMP <span style="color:var(--accent)">Control</span></h1>
  <p class="sub">Masuk untuk mengelola akun, device, dan antrian.</p>
  {err}
  <form method="post" action="/login">
    {csrf_input(csrf)}
    <label>Username</label>
    <input name="username" value="{esc(username)}" autofocus autocomplete="username">
    <label>Password</label>
    <input name="password" type="password" autocomplete="current-password">
    <div class="form-actions"><button class="primary" style="width:100%">Masuk</button></div>
  </form>
</div></div></body></html>"""


def dashboard(stats: dict, jobs: Iterable, devices: Iterable, settings: dict,
              user=None, csrf: str = "", flash=None) -> str:
    jobs = list(jobs)
    devices = list(devices)
    accounts_ready = stats["accounts"].get("READY", 0)
    accounts_total = sum(stats["accounts"].values())
    online = stats["devices"].get("ONLINE", 0) + stats["devices"].get("BUSY", 0)
    cards = [
        ("Akun siap", f"{accounts_ready}/{accounts_total}"),
        ("Device online", f"{online}/{sum(stats['devices'].values())}"),
        ("Job jalan", stats["running"]),
        ("Antrian", stats["pending"]),
        ("Lead selesai", stats["leads_done"]),
    ]
    card_html = "".join(
        f'<div class="card"><div class="label">{esc(label)}</div>'
        f'<div class="value">{esc(value)}</div></div>'
        for label, value in cards
    )

    alerts = []
    if accounts_ready == 0:
        alerts.append("Belum ada akun READY. Tambah akun di halaman Akun, "
                      "lalu jalankan verifikasi login.")
    if online == 0:
        alerts.append("Tidak ada device online. Jalankan device-launcher.sh "
                      "lalu worker.")
    alerts_html = "".join(
        f'<div class="alert err">{esc(a)}</div>' for a in alerts
    )

    device_rows = "".join(
        f"<tr><td class=mono>{esc(d['serial'])}</td><td>{esc(d['avd'])}</td>"
        f"<td>{pill(d['status'])}</td>"
        f"<td class=mono>{esc(d['current_account_id'] or '-')}</td>"
        f"<td class=muted>{esc(d['last_seen'] or '-')}</td></tr>"
        for d in devices
    ) or '<tr><td colspan="5" class="empty">Belum ada device terdaftar.</td></tr>'

    job_rows = "".join(
        f"<tr><td>#{j['id']}</td><td>{esc(j['account_label'])}</td>"
        f"<td>{esc(j['type'])}</td><td>{pill(j['status'])}</td>"
        f"<td>{esc(j['target_leads'] or '-')}</td>"
        f"<td class=mono>{esc(j['device_serial'] or '-')}</td>"
        f"<td class=muted>{esc((j['error'] or j['result'] or '')[:120])}</td></tr>"
        for j in jobs[:12]
    ) or '<tr><td colspan="7" class="empty">Antrian kosong.</td></tr>'

    body = f"""
<h1>Ringkasan</h1>
<p class="sub">Hari ini {esc(stats['day'])} · jendela operasi
  {esc(settings.get('window_start','11:00'))}–{esc(settings.get('window_end','22:00'))} WITA</p>
{alerts_html}
<div class="cards">{card_html}</div>
<div class="panel"><h2>Device</h2>
  <table><thead><tr><th>Serial</th><th>AVD</th><th>Status</th>
  <th>Akun aktif</th><th>Terakhir terlihat</th></tr></thead>
  <tbody>{device_rows}</tbody></table>
</div>
<div class="panel"><h2>Antrian terbaru</h2>
  <table><thead><tr><th>ID</th><th>Akun</th><th>Tipe</th><th>Status</th>
  <th>Target</th><th>Device</th><th>Catatan</th></tr></thead>
  <tbody>{job_rows}</tbody></table>
  <p class="muted">Halaman ini menyegarkan sendiri setiap 10 detik.</p>
</div>"""
    return layout("Ringkasan", body, user=user, active="home", refresh=10,
                  flash=flash, csrf=csrf)


def accounts_page(accounts: Iterable, settings: dict, user=None,
                  csrf: str = "", flash=None) -> str:
    rows = []
    for a in accounts:
        toggle = "Aktifkan" if a["status"] == "SUSPENDED" else "Nonaktifkan"
        rows.append(f"""<tr>
<td><strong>{esc(a['label'])}</strong><div class="muted mono">{esc(a['email'])}</div></td>
<td>{esc(a['branch'] or '-')}</td>
<td>{esc(a['quota_min'])}–{'full' if int(a['quota_max'] or 0) <= 0 else esc(a['quota_max'])}</td>
<td>{pill(a['status'])}
  {f'<div class="muted" style="max-width:220px">{esc(a["last_error"])}</div>' if a['last_error'] else ''}
</td>
<td class="muted">{esc(a['last_login_at'] or '-')}</td>
<td>
  <form method="post" action="/accounts/{a['id']}/absen" class="inline">
    {csrf_input(csrf)}<button class="small">Absen</button></form>
  <form method="post" action="/accounts/{a['id']}/rmp" class="inline">
    {csrf_input(csrf)}
    <input name="quota" placeholder="kuota" size="5" title="kosong = acak; 0 = full">
    <button class="small">RMP</button></form>
  <form method="post" action="/accounts/{a['id']}/verify" class="inline">
    {csrf_input(csrf)}<button class="small">Verifikasi</button></form>
  <form method="post" action="/accounts/{a['id']}/status" class="inline">
    {csrf_input(csrf)}<button class="small">{toggle}</button></form>
</td></tr>""")
    table = "".join(rows) or ('<tr><td colspan="6" class="empty">'
                              'Belum ada akun. Tambahkan di form atas.</td></tr>')
    body = f"""
<h1>Akun MateLine</h1>
<p class="sub">Tambah akun, verifikasi login, dan atur kuota lead harian.
Password disimpan terenkripsi dan tidak ditampilkan lagi.</p>

<div class="panel"><h2>Tambah akun</h2>
<form method="post" action="/accounts">
  {csrf_input(csrf)}
  <div class="row">
    <div><label>Label</label><input name="label" required placeholder="Nama sales / cabang"></div>
    <div><label>Email MateLine</label><input name="email" type="email" required></div>
    <div><label>Password</label><input name="password" type="password" required></div>
    <div><label>Cabang</label><input name="branch" placeholder="opsional"></div>
    <div><label>Kuota min</label><input name="quota_min" type="number"
      value="{esc(settings.get('quota_min','17'))}" min="1"></div>
    <div><label>Kuota max</label><input name="quota_max" type="number"
      value="{esc(settings.get('quota_max','20'))}" min="0"
      title="0 = full (semua lead OPEN)"></div>
  </div>
  <div class="form-actions"><button class="primary">Tambah akun</button></div>
</form></div>

<div class="panel"><h2>Jalankan semua</h2>
<form method="post" action="/run/absen-all" class="inline">
  {csrf_input(csrf)}<button class="small">Absen semua akun READY</button></form>
<form method="post" action="/run/rmp-all" class="inline">
  {csrf_input(csrf)}<button class="small">RMP semua akun READY</button></form>
<form method="post" action="/stop-all" class="inline">
  {csrf_input(csrf)}<button class="small">Stop semua job hari ini</button></form>
</div>

<div class="panel"><h2>Daftar akun</h2>
<table><thead><tr><th>Akun</th><th>Cabang</th><th>Kuota</th><th>Status</th>
<th>Login terakhir</th><th>Aksi</th></tr></thead>
<tbody>{table}</tbody></table></div>"""
    return layout("Akun", body, user=user, active="accounts",
                  flash=flash, csrf=csrf)


def devices_page(devices: Iterable, user=None, csrf: str = "",
                 flash=None) -> str:
    rows = "".join(
        f"<tr><td class=mono>{esc(d['serial'])}</td><td>{esc(d['avd'])}</td>"
        f"<td class=mono>{esc(d['stage_path'])}</td><td>{pill(d['status'])}</td>"
        f"<td class=muted>{esc(d['last_seen'] or '-')}</td></tr>"
        for d in devices
    ) or '<tr><td colspan="5" class="empty">Belum ada device.</td></tr>'
    body = f"""
<h1>Device / Emulator</h1>
<p class="sub">Daftar device yang dikenal dashboard. Jalankan
  <span class="mono">device-launcher.sh</span> untuk menyalakan emulator,
  lalu satu worker per serial.</p>
<div class="panel">
  <form method="post" action="/devices/sync" class="inline">
    {csrf_input(csrf)}<button>Sinkronkan devices.conf</button></form>
  <table style="margin-top:14px"><thead><tr><th>Serial</th><th>AVD</th>
  <th>Stage kamera</th><th>Status</th><th>Terakhir terlihat</th></tr></thead>
  <tbody>{rows}</tbody></table>
</div>
<div class="panel"><h2>Cara menjalankan</h2>
<pre class="mono">./device-launcher.sh            # nyalakan semua AVD di devices.conf
python3 -m web.worker --device emulator-5554
python3 -m web.worker --device emulator-5556
python3 -m web.scheduler        # pembuat batch harian</pre>
</div>"""
    return layout("Device", body, user=user, active="devices",
                  flash=flash, csrf=csrf)


def jobs_page(jobs: Iterable, user=None, csrf: str = "", flash=None) -> str:
    rows = []
    for j in jobs:
        aksi = ""
        if j["status"] in ("FAILED", "CANCELLED"):
            aksi += (f'<form method="post" action="/jobs/{j["id"]}/retry" '
                     f'class="inline">{csrf_input(csrf)}'
                     f'<button class="small">Ulangi</button></form>')
        if j["status"] in ("PENDING", "RUNNING", "FAILED"):
            aksi += (f'<form method="post" action="/jobs/{j["id"]}/cancel" '
                     f'class="inline">{csrf_input(csrf)}'
                     f'<button class="small danger">Batalkan</button></form>')
        rows.append(f"""<tr><td>#{j['id']}</td>
<td>{esc(j['account_label'])}<div class="muted mono">{esc(j['account_email'])}</div></td>
<td>{esc(j['type'])}</td><td>{pill(j['status'])}</td>
<td>{esc(j['target_leads'] or '-')}</td>
<td class=mono>{esc(j['device_serial'] or '-')}</td>
<td class=muted>{esc((j['error'] or j['result'] or '')[:200])}</td>
<td>{aksi or '-'}</td></tr>""")
    table = "".join(rows) or '<tr><td colspan="8" class="empty">Antrian kosong.</td></tr>'
    body = f"""
<h1>Antrian Job</h1>
<p class="sub">Satu batch = satu akun untuk satu hari. Device mengerjakan
  satu batch utuh sebelum ganti akun.</p>
<div class="panel">
<table><thead><tr><th>ID</th><th>Akun</th><th>Tipe</th><th>Status</th>
<th>Target</th><th>Device</th><th>Catatan</th><th>Aksi</th></tr></thead>
<tbody>{table}</tbody></table>
<p class="muted">Menyegarkan sendiri setiap 10 detik.</p>
</div>"""
    return layout("Antrian", body, user=user, active="jobs", refresh=10,
                  flash=flash, csrf=csrf)


def leads_page(leads: Iterable, user=None, flash=None, csrf: str = "") -> str:
    rows = "".join(
        f"<tr><td>{esc(l['day'])}</td><td>{esc(l['account_label'])}</td>"
        f"<td class=mono>{esc(l['lead_id'])}</td><td>{pill(l['status'])}</td>"
        f"<td class=muted>{esc(l['submitted_at'] or '-')}</td>"
        f"<td class=muted>{esc((l['error'] or '')[:140])}</td></tr>"
        for l in leads
    ) or '<tr><td colspan="6" class="empty">Belum ada lead diproses.</td></tr>'
    body = f"""
<h1>Lead</h1>
<p class="sub">Riwayat lead yang diproses worker (200 terakhir).</p>
<form method="post" action="/manual/retry-all" class="inline">
  {csrf_input(csrf)}<button class="small">Jalankan BUG untuk semua</button></form>
<div class="panel"><table><thead><tr><th>Hari</th><th>Akun</th><th>Lead</th>
<th>Status</th><th>Dikirim</th><th>Error</th></tr></thead>
<tbody>{rows}</tbody></table></div>"""
    return layout("Lead", body, user=user, active="leads", flash=flash, csrf=csrf)


def report_page(attendance: Iterable, lead_rows: Iterable, mulai: str,
                sampai: str, user=None, csrf: str = "", flash=None) -> str:
    def bukti(path):
        if not path:
            return "-"
        nama = esc(path).split("/")[-1]
        return f'<a href="/evidence/{nama}">lihat</a>'

    rows_att = "".join(
        f"<tr><td>{esc(a['day'])}</td><td>{esc(a['account_label'])}</td>"
        f"<td>{pill(a['status'])}</td>"
        f"<td class=muted>{esc((a['checked_at'] or '')[:19])}</td>"
        f"<td class=muted>{esc((a['error'] or '')[:80])}</td>"
        f"<td>{bukti(a['screenshot'])}</td></tr>"
        for a in attendance
    ) or '<tr><td colspan="6" class="empty">Belum ada data absensi.</td></tr>'
    rows_lead = "".join(
        f"<tr><td>{esc(l['day'])}</td><td>{esc(l['account_label'])}</td>"
        f"<td>{int(l['total'])}</td><td>{int(l['done'])}</td>"
        f"<td>{int(l['failed'])}</td></tr>"
        for l in lead_rows
    ) or '<tr><td colspan="5" class="empty">Belum ada lead.</td></tr>'
    body = f"""
<h1>Laporan</h1>
<p class="sub">Absensi dan lead per akun. Rentang {esc(mulai)} s/d {esc(sampai)}.</p>
<form method="get" action="/laporan" class="panel inline-form">
  <label>Dari <input type="date" name="dari" value="{esc(mulai)}"></label>
  <label>Sampai <input type="date" name="sampai" value="{esc(sampai)}"></label>
  <button class="small">Tampilkan</button>
  <a class="button small" href="/laporan.csv?dari={esc(mulai)}&sampai={esc(sampai)}">Unduh CSV</a>
</form>
<h2>Absensi</h2>
<div class="panel"><table><thead><tr><th>Hari</th><th>Akun</th><th>Status</th>
<th>Jam</th><th>Error</th><th>Bukti</th></tr></thead><tbody>{rows_att}</tbody></table></div>
<h2>Lead</h2>
<div class="panel"><table><thead><tr><th>Hari</th><th>Akun</th><th>Total</th>
<th>Sukses</th><th>Gagal</th></tr></thead><tbody>{rows_lead}</tbody></table></div>"""
    return layout("Laporan", body, user=user, active="laporan",
                  flash=flash, csrf=csrf)


def manual_page(leads: Iterable, user=None, csrf: str = "", flash=None) -> str:
    rows = "".join(
        f"<tr><td>{esc(l['day'])}</td><td>{esc(l['account_label'])}</td>"
        f"<td class=mono>{esc(l['lead_id'])}</td><td>{pill(l['status'])}</td>"
        f"<td class=muted>{esc((l['error'] or '')[:120])}</td>"
        f"<td><form method=post action=/manual/bug class=inline>"
        f"{csrf_input(csrf)}"
        f"<input type=hidden name=account_id value=\"{int(l['account_id'])}\">"
        f"<input type=hidden name=lead value=\"{esc(l['lead_id'])}\">"
        f"<button class=small>Jalankan BUG</button></form> "
        f"<form method=post action=/manual/skip class=inline>"
        f"{csrf_input(csrf)}"
        f"<input type=hidden name=lead_id value=\"{int(l['id'])}\">"
        f"<button class=small>Tandai selesai</button></form></td></tr>"
        for l in leads
    ) or '<tr><td colspan="6" class="empty">Tidak ada lead perlu manual.</td></tr>'
    body = f"""
<h1>Perlu Manual</h1>
<p class="sub">Lead yang gagal karena bug form/data. Tombol <b>Jalankan BUG</b>
memasukkan job flow BUG (tangga pemulihan) ke antrian worker.</p>
<form method="post" action="/manual/retry-all" class="inline">
  {csrf_input(csrf)}<button class="small">Jalankan BUG untuk semua</button></form>
<div class="panel"><table><thead><tr><th>Hari</th><th>Akun</th><th>Lead</th>
<th>Status</th><th>Error</th><th>Aksi</th></tr></thead>
<tbody>{rows}</tbody></table></div>"""
    return layout("Perlu Manual", body, user=user, active="manual",
                  flash=flash, csrf=csrf)


def settings_page(settings: dict, user=None, csrf: str = "", flash=None) -> str:
    def checked(key):
        return "checked" if settings.get(key) in ("1", "true", "on") else ""

    body = f"""
<h1>Pengaturan</h1>
<p class="sub">Jendela operasi, kuota, dan perilaku worker.</p>
<div class="panel"><form method="post" action="/settings">
  {csrf_input(csrf)}
  <div class="row">
    <div><label>Mulai batch</label><input name="window_start"
      value="{esc(settings.get('window_start','11:00'))}" placeholder="11:00"></div>
    <div><label>Akhir jendela</label><input name="window_end"
      value="{esc(settings.get('window_end','22:00'))}" placeholder="22:00"></div>
    <div><label>Stop batch baru</label><input name="last_batch_time"
      value="{esc(settings.get('last_batch_time','21:00'))}" placeholder="21:00"></div>
    <div><label>Kuota min</label><input name="quota_min" type="number" min="1"
      value="{esc(settings.get('quota_min','17'))}"></div>
    <div><label>Kuota max</label><input name="quota_max" type="number" min="0"
      title="0 = full (semua lead OPEN)"
      value="{esc(settings.get('quota_max','20'))}"></div>
    <div><label>Retry lead gagal</label><input name="lead_retry" type="number"
      min="0" max="5" value="{esc(settings.get('lead_retry','1'))}"></div>
  </div>
  <div style="margin-top:14px">
    <label><input type="checkbox" name="logout_after_batch" value="1"
      {checked('logout_after_batch')}> Logout setelah batch selesai</label>
    <label><input type="checkbox" name="attendance_enabled" value="1"
      {checked('attendance_enabled')}> Ikutkan absensi 08:00–09:00 WITA</label>
    <label><input type="checkbox" name="foto_pakai_ulang" value="1"
      {checked('foto_pakai_ulang')}> Boleh pakai ulang foto di "sudah dipakai"
      (kalau stok habis)</label>
  </div>
  <div class="form-actions"><button class="primary">Simpan</button></div>
</form></div>
<div class="panel"><h2>Catatan</h2>
<p class="muted">Absensi per akun hanya mungkin untuk akun yang sedang login.
Kalau diaktifkan, scheduler membuat job ABSEN pada jendela 08:00–09:00 WITA;
kapasitasnya terbatas karena device harus berganti akun satu per satu.</p>
</div>"""
    return layout("Pengaturan", body, user=user, active="settings",
                  flash=flash, csrf=csrf)


def audit_page(rows: Iterable, user=None, csrf: str = "") -> str:
    body_rows = "".join(
        f"<tr><td class=muted>{esc(r['created_at'])}</td><td>{esc(r['actor'])}</td>"
        f"<td>{esc(r['action'])}</td><td>{esc(r['target'])}</td>"
        f"<td class=muted>{esc(r['detail'])}</td></tr>"
        for r in rows
    ) or '<tr><td colspan="5" class="empty">Belum ada aktivitas.</td></tr>'
    body = f"""
<h1>Audit</h1>
<p class="sub">Jejak aksi admin dan scheduler.</p>
<div class="panel"><table><thead><tr><th>Waktu</th><th>Aktor</th><th>Aksi</th>
<th>Target</th><th>Detail</th></tr></thead><tbody>{body_rows}</tbody></table></div>"""
    return layout("Audit", body, user=user, active="audit", csrf=csrf)
