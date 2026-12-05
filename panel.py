#!/usr/bin/env python3
"""Yayını tarayıcıdan kontrol eden panel. Yalnızca bu Mac'ten açılır: http://127.0.0.1:8764"""
import argparse
import base64
import errno
import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import cast

PORT = 8764
HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "panel.html")
QR = os.path.join(HERE, "qrcode")
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
SCREEN_SETTINGS = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def helper_outdated():
    """Derlenmiş ses yardımcısı kaynağından eskiyse True (git pull sonrası make unutulmuş)."""
    try:
        return os.path.getmtime(cast.AUDIO) < os.path.getmtime(cast.AUDIO + ".swift")
    except OSError:
        return False


def qr_data_url(text):
    try:
        png = subprocess.run([QR, text], capture_output=True, check=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return "data:image/png;base64," + base64.b64encode(png).decode()


class Controller:
    """Aynı anda tek yayın: ekran yakalama paralel çalışınca takılıyor."""

    def __init__(self):
        self.lock = threading.Lock()  # durum alanları
        self.op = threading.Lock()  # başlat/durdur sırayla
        self.cast = None
        self.qr = None
        self.devices = []
        self.scanning = False
        self.notice = None
        self.access, self.access_at = None, 0.0

    def problems(self):
        out = []
        if not shutil.which("ffmpeg"):
            out.append("ffmpeg bulunamadı. Terminalde: brew install ffmpeg")
        if not os.access(cast.AUDIO, os.X_OK):
            out.append("Ses yardımcısı derlenmemiş. Depo klasöründe: make")
        elif helper_outdated():
            out.append("Ses yardımcısı güncel değil. Depo klasöründe: make")
        return out

    def screen_access(self):
        """Ekran Kaydı izni: True, False veya bilinmiyorsa None. 10 sn önbellekli."""
        if time.time() - self.access_at > 10:
            ok = None
            if os.access(cast.AUDIO, os.X_OK) and not helper_outdated():  # eski sürüm --check'i tanımaz, yakalar
                try:
                    code = subprocess.run([cast.AUDIO, "--check"], capture_output=True, timeout=5).returncode
                    ok = {0: True, 1: False}.get(code)
                except (OSError, subprocess.SubprocessError):
                    pass
            self.access, self.access_at = ok, time.time()
        return self.access

    def ask_access(self):
        """macOS izin sorusunu gösterir ve Ekran Kaydı ayarını açar."""
        if os.access(cast.AUDIO, os.X_OK) and not helper_outdated():
            try:
                subprocess.run([cast.AUDIO, "--request"], capture_output=True, timeout=5)
            except subprocess.SubprocessError:
                pass
        subprocess.run(["open", SCREEN_SETTINGS], check=True, timeout=10)
        self.access_at = 0.0  # sonraki durumda yeniden sor

    def state(self):
        access = self.screen_access()
        with self.lock:
            c = self.cast
            if c and not c.running:  # TV kendi tarafından durdu veya hata verdi
                self.notice = f"TV yayını bitti: {c.error}" if getattr(c, "error", None) else "TV yayını durdu."
                self.cast = c = None
            try:
                mac_ip = cast.route_ip()
            except OSError:
                mac_ip = None
            out = {
                "mode": c.kind if c else "idle",
                "since": c.since if c else None,
                "quality": c.quality if c else None,
                "mac_ip": mac_ip,
                "devices": [{"name": n, "ip": ip} for n, ip, _ in self.devices],
                "scanning": self.scanning,
                "notice": self.notice,
                "problems": self.problems(),
                "screen_access": access,
                "now": time.time(),
            }
            if c and c.kind == "web":
                out["web"] = {"url": c.url, "qr": self.qr, "viewers": c.viewers(), "error": c.error}
            if c and c.kind == "tv":
                out["tv"] = {"name": c.name, "ip": c.ip, "state": c.state}
            return out

    def _replace(self, make):
        with self.op:
            self._replace_locked(make)

    def _replace_locked(self, make):
        with self.lock:
            old, self.cast, self.qr, self.notice = self.cast, None, None, None
        if old:
            old.stop()
        new = make()
        with self.lock:
            self.cast = new
            if new.kind == "web":
                self.qr = qr_data_url(new.url)
        log(f"Yayın başladı: {new.kind}")

    def start_web(self, quality):
        self._replace(lambda: cast.WebCast(quality))

    def start_tv(self, ip, quality):
        with self.lock:
            tv = next((d for d in self.devices if d[1] == ip), None)
        if not tv:
            raise ValueError("Bu cihaz listede yok. Önce cihazları tara.")
        self._replace(lambda: cast.TvCast(tv, quality, log))

    def scan(self):
        with self.lock:
            if self.scanning:
                return
            self.scanning = True

        def run():
            try:
                found = cast.discover()
            except OSError as e:
                log(f"Tarama hatası: {e}")
                found = []
            with self.lock:
                self.devices, self.scanning = found, False
        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        with self.op:
            with self.lock:
                old, self.cast, self.qr, self.notice = self.cast, None, None, None
            if old:
                old.stop()
                log("Yayın durduruldu")


def make_server(ctl, quit_event):
    class Handler(http.server.BaseHTTPRequestHandler):
        def trusted(self):
            # Başka sitelerin ve DNS rebinding'in paneli kullanmasını engeller.
            if self.headers.get("Host") not in ALLOWED_HOSTS:
                return False
            origin = self.headers.get("Origin")
            return origin is None or origin in {f"http://{h}" for h in ALLOWED_HOSTS}

        def reply(self, code, body, ctype="application/json; charset=utf-8"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "img-src data:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.trusted():
                return self.send_error(403)
            if self.path == "/":
                with open(PAGE, "rb") as f:
                    return self.reply(200, f.read(), "text/html; charset=utf-8")
            if self.path == "/api/state":
                return self.reply(200, ctl.state())
            self.send_error(404)

        def do_POST(self):
            # Özel başlık, tarayıcıyı başka sitelerden gelen isteklerde ön kontrole zorlar.
            if not self.trusted() or self.headers.get("X-TV-Cast") != "1":
                return self.send_error(403)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(min(n, 10_000)) or b"{}")
                quality = data.get("quality", "high")
                if quality not in cast.QUALITY:
                    raise ValueError("Geçersiz kalite")
                if self.path == "/api/web/start":
                    ctl.start_web(quality)
                elif self.path == "/api/tv/start":
                    ctl.start_tv(str(data.get("ip", "")), quality)
                elif self.path == "/api/tv/scan":
                    ctl.scan()
                elif self.path == "/api/stop":
                    ctl.stop()
                elif self.path == "/api/screen-access":
                    ctl.ask_access()
                elif self.path == "/api/quit":
                    self.reply(200, {"ok": True})
                    quit_event.set()
                    return
                else:
                    return self.send_error(404)
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as e:
                log(f"İstek hatası {self.path}: {e}")
                msg = str(e)
                if isinstance(e, OSError) and e.errno == errno.EADDRINUSE:
                    msg = "Yayın portu (8765) kullanımda. Terminalden başlatılmış bir yayın açık olabilir."
                elif isinstance(e, OSError) and e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EADDRNOTAVAIL):
                    msg = "Ağ bağlantısı yok. Mac'i izleyecek cihazla aynı Wi-Fi'a bağla."
                return self.reply(400, {"error": msg})
            self.reply(200, ctl.state())

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-browser", action="store_true", help="paneli tarayıcıda açma")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{PORT}/"
    ctl, quit_event = Controller(), threading.Event()
    try:
        srv = make_server(ctl, quit_event)
    except OSError:
        with socket.socket() as s:
            running = s.connect_ex(("127.0.0.1", PORT)) == 0
        if not running:
            raise
        if not a.no_browser:
            webbrowser.open(url)  # panel zaten açık
        return
    signal.signal(signal.SIGTERM, lambda *_: quit_event.set())
    signal.signal(signal.SIGINT, lambda *_: quit_event.set())
    log(f"Panel açık: {url}")
    if not a.no_browser:
        webbrowser.open(url)
    quit_event.wait()
    ctl.stop()
    srv.shutdown()
    srv.server_close()
    log("Panel kapandı")


if __name__ == "__main__":
    sys.exit(main())
