"""Ekranı aynı ağdaki tarayıcılara yayınlar: tek yakalama, çok izleyici."""
import hmac
import http.server
import os
import queue
import secrets
import socket
import struct
import subprocess
import threading
import time

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "viewer.html")
PORT = 8765
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # karışan harfler yok; kod elle yazılıyor


def read_boxes(stream):
    """MP4 kutularını (tür, bayt) olarak verir; kesik kutuda durur."""
    while True:
        head = stream.read(8)
        if len(head) < 8:
            return
        size, kind = struct.unpack(">I4s", head)
        if size == 1:
            ext = stream.read(8)
            if len(ext) < 8:
                return
            head += ext
            size = struct.unpack(">Q", ext)[0]
        if size < len(head):
            return
        body = stream.read(size - len(head))
        if len(body) < size - len(head):
            return
        yield kind, head + body


def codec_of(init):
    """Başlangıç parçasındaki avcC'den tarayıcının istediği codec adını çıkarır."""
    i = init.find(b"avcC")
    if i < 0 or len(init) < i + 8:
        raise ValueError("başlangıç parçasında avcC yok")
    return f'video/mp4; codecs="avc1.{init[i + 5:i + 8].hex()},mp4a.40.2"'


def spawn(audio_cmd, video_cmd):
    """`ses | ffmpeg` hattını başlatır: [ffmpeg, ses, uyanık tutucu]. stop_all ile durdurulmalı."""
    audio = subprocess.Popen(audio_cmd, stdout=subprocess.PIPE)
    try:
        video = subprocess.Popen(video_cmd, stdin=audio.stdout, stdout=subprocess.PIPE)
    except OSError:
        stop_all([audio])
        raise
    finally:
        audio.stdout.close()
    procs = [video, audio]
    try:
        # Mac veya ekran uyursa yakalama kararır. caffeinate ffmpeg bitince kendiliğinden çıkar.
        procs.append(subprocess.Popen(["caffeinate", "-di", "-w", str(video.pid)]))
    except OSError:
        pass
    return procs


def stop_all(procs):
    for p in procs:
        p.kill()
        p.wait()


class Capture:
    """Tek ffmpeg hattı. Her parça anahtar kareyle başlar, izleyici her parçadan katılabilir."""

    def __init__(self, audio_cmd, video_cmd):
        self.lock = threading.Lock()
        self.viewers = set()
        self.init = None
        self.done = False
        self.failed = False  # ffmpeg ilk parçayı vermeden kendiliğinden bitti
        self.procs = spawn(audio_cmd, video_cmd)
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        head, moof = b"", b""
        for kind, data in read_boxes(self.procs[0].stdout):
            if kind in (b"ftyp", b"moov"):
                head += data
                if kind == b"moov":
                    with self.lock:
                        self.init = head
                        for q in self.viewers:
                            q.put(head)
            elif kind == b"moof":
                moof = data
            elif kind == b"mdat":
                with self.lock:
                    for q in list(self.viewers):
                        try:
                            q.put_nowait(moof + data)
                        except queue.Full:  # geride kaldı: kapat, sayfa canlı noktadan yeniden bağlanır
                            self.drop(q)
        self.procs[0].stdout.close()
        with self.lock:
            self.failed = not self.done and self.init is None
            self.done = True
            for q in list(self.viewers):
                self.drop(q)
        self.stop()

    def drop(self, q):
        self.viewers.discard(q)
        while True:
            try:
                q.get_nowait()
            except queue.Empty:
                break
        q.put(None)

    def join(self):
        """Yakalama bittiyse None döner."""
        q = queue.Queue(maxsize=8)
        with self.lock:
            if self.done:
                return None
            if self.init:
                q.put(self.init)
            self.viewers.add(q)
        return q

    def leave(self, q):
        with self.lock:
            self.viewers.discard(q)
            if self.viewers:
                return
            self.done = True
        self.stop()

    def stop(self):
        with self.lock:
            self.done = True
        stop_all(self.procs)


def device_of(user_agent):
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "Mac"),
                      ("Windows", "Windows"), ("SmartTV", "TV"), ("Tizen", "TV"), ("Web0S", "TV"),
                      ("CrOS", "Chromebook"), ("Linux", "Linux")):
        if key in user_agent:
            return name
    return "Bilinmiyor"


class Hub:
    """İlk izleyicide yakalamayı başlatır, son izleyici çıkınca durdurur."""

    def __init__(self, make_cmds):
        """make_cmds: her yakalamada yeni (ses komutu, ffmpeg komutu)."""
        self.make_cmds = make_cmds
        self.lock = threading.Lock()
        self.cap = None
        self.closed = False  # stop sonrası yeni yakalama açılmaz
        self.watching = {}

    def seen(self, ip, user_agent):
        key = object()
        with self.lock:
            self.watching[key] = {"ip": ip, "device": device_of(user_agent), "since": time.time()}
        print("İzleyici bağlandı:", ip, flush=True)
        return key

    def gone(self, key):
        with self.lock:
            v = self.watching.pop(key)
        print("İzleyici ayrıldı:", v["ip"], flush=True)

    def viewers(self):
        with self.lock:
            return sorted(self.watching.values(), key=lambda v: v["since"])

    def error(self):
        with self.lock:
            if self.cap and self.cap.failed:
                return ("Ekran yakalanamadı. Ekran Kaydı iznini kontrol et; ayrıntı için "
                        "~/Library/Logs/TV Cast.log dosyasına bak.")
            return None

    def join(self):
        with self.lock:
            if self.closed:  # sunucu kapanırken içeride kalmış istek yakalamayı yeniden açmasın
                raise OSError("yayın durduruldu")
            q = self.cap.join() if self.cap else None
            if q is None:
                if self.cap:
                    self.cap.stop()  # eski hat ölmeden yenisi açılmasın: paralel yakalama takılıyor
                self.cap = Capture(*self.make_cmds())
                q = self.cap.join()
            if q is None:
                raise OSError("ekran yakalama başlamadı")
            return self.cap, q

    def stop(self):
        with self.lock:
            self.closed = True
            if self.cap:
                self.cap.stop()


def make_server(host, port, hub, token):
    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 20

        def do_GET(self):
            parts = self.path.split("?")[0].strip("/").split("/")
            if not hmac.compare_digest(parts[0].encode(), token.encode()):
                return self.send_error(404)
            if parts[1:] == []:
                self.page()
            elif parts[1:] == ["stream"]:
                self.stream()
            else:
                self.send_error(404)

        def page(self):
            with open(PAGE, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; media-src blob:; frame-ancestors 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def stream(self):
            key = None
            try:
                cap, q = hub.join()
            except OSError as e:
                return self.send_error(503, explain=str(e))
            try:
                try:
                    init = q.get(timeout=20)
                except queue.Empty:
                    init = None
                try:
                    codec = codec_of(init) if init else None
                except ValueError:
                    codec = None  # ffmpeg beklenmeyen çıktı verdi; tarayıcı yanlış codec'le takılmasın
                if codec is None:
                    return self.send_error(503)
                key = hub.seen(self.client_address[0], self.headers.get("User-Agent", ""))
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("X-Codec", codec)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(init)
                while True:
                    part = q.get(timeout=20)
                    if part is None:
                        break
                    self.wfile.write(part)
            except (OSError, queue.Empty):
                pass
            finally:
                self.close_connection = True
                cap.leave(q)
                if key:
                    hub.gone(key)

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def new_token():
    return "".join(secrets.choice(ALPHABET) for _ in range(8))
