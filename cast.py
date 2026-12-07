"""Yayın motoru: ekranı ve sesi tarayıcılara veya DLNA TV'ye gönderir."""
import collections
import html
import http.server
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit

import web

AVT = "urn:schemas-upnp-org:service:AVTransport:1"
RENDERER = "urn:schemas-upnp-org:device:MediaRenderer:1"
UPNP = "{urn:schemas-upnp-org:device-1-0}"
AUDIO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sysaudio")
QUALITY = {  # genişlik, yükseklik, video, ses, sabit toplam bit hızı
    "high": (1920, 1080, "8M", "192k", "10M"),
    "low": (1280, 720, "1500k", "128k", "2500k"),
    "480p": (854, 480, "800k", "96k", "1200k"),  # 480p ve 360p gerçek yayınla denenmedi
    "360p": (640, 360, "500k", "64k", "800k"),
}
BACKLOG = 16 * 1024 * 1024  # TV'ye gidemeyen en fazla veri; 10 Mbit/s'de ~13 sn


def capture_start():
    """Ses ve görüntünün ortak başlangıç anı. avfoundation bu saati (CLOCK_UPTIME_RAW) kullanır."""
    return time.clock_gettime(time.CLOCK_UPTIME_RAW)


def audio_cmd(start):
    """sysaudio, n. örneği tam start + n/48000 anına denk gelecek biçimde yazar."""
    return [AUDIO, "--start", f"{start:.6f}"]


def encode_cmd(quality, gop, start):
    """start, sesin audio_cmd(start) ile aldığı değer olmalı."""
    w, h, vb, ab, _ = QUALITY[quality]
    # Sesin zamanı örnek sayısından gelir; ffmpeg'in okuma anına bakılmaz. Okuma anı (duvar saati) ağ
    # veya yük yüzünden ffmpeg sesi geç okuyunca sıkışıyordu: aresample sesi esnetip kesiyordu.
    probe = ["-probesize", "32", "-analyzeduration", "0"]
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-copyts",
        *probe, "-itsoffset", f"{start:.6f}",
        "-thread_queue_size", "1024", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "pipe:0",
        *probe, "-thread_queue_size", "64", "-f", "avfoundation", "-framerate", "30",
        "-pixel_format", "bgr0", "-capture_cursor", "1", "-i", "Capture screen 0:none",
        "-map", "1:v", "-map", "0:a", "-output_ts_offset", f"{-start:.6f}",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos:"
               f"out_color_matrix=bt709:out_range=tv,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
        "-r", "30", "-c:v", "h264_videotoolbox", "-realtime", "1", "-profile:v", "high", "-level", "4.1",
        "-b:v", vb, "-maxrate", vb, "-bufsize", vb, "-g", str(gop),
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "aac", "-b:a", ab, "-max_interleave_delta", "200000", "-flush_packets", "1",
    ]


def ffmpeg_cmd(quality, start):
    """TV için MPEG-TS."""
    # Sabit hız, TV'nin başlangıç tamponunu erken doldurur: MB181X'te ~8,9 sn yerine ~7 sn gecikme.
    return encode_cmd(quality, 30, start) + [
        "-muxdelay", "0", "-muxpreload", "0", "-muxrate", QUALITY[quality][4], "-f", "mpegts", "pipe:1"]


def ffmpeg_web_cmd(quality, start):
    """Tarayıcı için parçalı MP4; her parça yarım saniye ve anahtar kareyle başlar."""
    return encode_cmd(quality, 15, start) + [
        "-movflags", "frag_keyframe+empty_moov+default_base_moof+frag_discont", "-f", "mp4", "pipe:1"]


def relay(src, write, limit=BACKLOG):
    """src'yi (ffmpeg çıktısı) hemen okuyup write ile gönderir; src bitince onu kapatır.
    Ağ takılınca ffmpeg ve yakalama beklememeli; TV'nin kendi tamponu kısa takılmaları karşılar.
    Veri bitince True, bekleyen veri limit'i aşınca False döner; write'ın hatası yukarı çıkar."""
    chunks, cond = collections.deque(), threading.Condition()
    state = {"size": 0, "end": None}  # end: eof, overflow veya closed

    def pump():
        with src:
            while True:
                try:
                    c = src.read1(65536)
                except (OSError, ValueError):
                    c = b""
                with cond:
                    if not state["end"]:
                        if not c:
                            state["end"] = "eof"
                        elif state["size"] + len(c) > limit:
                            state["end"] = "overflow"
                        else:
                            chunks.append(c)
                            state["size"] += len(c)
                        cond.notify()
                if not c:
                    return  # gönderici bıraksa da ffmpeg ölene kadar okunur, boru tıkanmaz

    threading.Thread(target=pump, daemon=True).start()
    try:
        while True:
            with cond:
                while not chunks and not state["end"]:
                    cond.wait()
                if state["end"] == "overflow" or not chunks:
                    return state["end"] == "eof"
                c = chunks.popleft()
                state["size"] -= len(c)
            write(c)
    finally:
        with cond:
            state["end"] = state["end"] or "closed"


def discover(seconds=4):
    """Ağdaki DLNA oynatıcıları: [(ad, ip, AVTransport kontrol adresi)]."""
    msg = (f'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\n'
           f"MX: 2\r\nST: {RENDERER}\r\n\r\n").encode()
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.5)
        for _ in range(2):
            s.sendto(msg, ("239.255.255.250", 1900))
        end = time.time() + seconds
        while time.time() < end:
            try:
                data, (ip, _) = s.recvfrom(4096)
            except socket.timeout:
                continue
            m = re.search(rb"^location:\s*(\S+)", data, re.I | re.M)
            if m:
                found[m[1].decode(errors="replace")] = ip
    out = []
    for url, ip in found.items():
        if urlsplit(url).hostname != ip:  # cihaz yalnızca kendini tanıtabilir
            continue
        try:
            with urllib.request.urlopen(url, timeout=8) as r:
                root = ET.fromstring(r.read(200_000))
        except (OSError, ET.ParseError):
            continue
        name = root.findtext(f".//{UPNP}friendlyName") or ip
        for svc in root.iter(f"{UPNP}service"):
            if svc.findtext(f"{UPNP}serviceType") == AVT:
                control = urljoin(url, svc.findtext(f"{UPNP}controlURL") or "")
                if urlsplit(control).hostname == ip:
                    out.append((name, ip, control))
    return out


def soap(control, action, args="", tries=8, timeout=45, cancel=None):
    """cancel (threading.Event) kurulunca denemeler bırakılır."""
    body = (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            f's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:{action} xmlns:u="{AVT}">'
            f"<InstanceID>0</InstanceID>{args}</u:{action}></s:Body></s:Envelope>").encode()
    err = None
    pause = cancel.wait if cancel else time.sleep
    for i in range(tries):
        if i and pause(3):
            raise RuntimeError(f"{action}: durduruldu")
        try:
            req = urllib.request.Request(control, body, {
                "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{AVT}#{action}"'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code} {re.findall(r'<error[^>]*>([^<]*)', e.read().decode(errors='replace'))}"
        except OSError as e:
            err = repr(e)
    raise RuntimeError(f"{action}: {err}")


def route_ip(dest="192.0.2.1"):
    """Hedefe giden ağ arayüzünün adresi; paket göndermez."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((dest, 9))
        return s.getsockname()[0]


class WebCast:
    """Aynı ağdaki tarayıcılara yayın. Ekran yalnızca izleyici varken yakalanır."""

    kind = "web"

    def __init__(self, quality):
        self.quality, self.since = quality, time.time()
        self.host, token = route_ip(), web.new_token()
        def cmds():
            start = capture_start()
            return audio_cmd(start), ffmpeg_web_cmd(quality, start)
        self.hub = web.Hub(cmds)
        self.srv = web.make_server(self.host, web.PORT, self.hub, token)  # port doluysa OSError
        self.url = f"http://{self.host}:{web.PORT}/{token}"

    @property
    def running(self):
        return True

    @property
    def error(self):
        return self.hub.error()

    def viewers(self):
        return self.hub.viewers()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.hub.stop()


class TvCast:
    """DLNA TV'ye yayın. Yayın yalnızca TV'nin IP'sine verilir."""

    kind = "tv"
    ENDED = ("STOPPED", "NO_MEDIA_PRESENT")

    def __init__(self, tv, quality, log=print):
        self.name, self.ip, self.control = tv
        self.quality, self.since, self.log = quality, time.time(), log
        self.state, self.error = "Bağlanıyor", None
        self.procs = None  # TV'ye giden tek hat
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.srv = self.serve()
        self.url = f"http://{self.srv.server_address[0]}:{self.srv.server_port}/screen.ts"
        threading.Thread(target=self.run, daemon=True).start()

    @property
    def running(self):
        return not self.done.is_set()

    def viewers(self):
        return []

    def serve(self):
        tv_ip, quality, cast = self.ip, self.quality, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def begin(self):
                if self.client_address[0] != tv_ip or self.path != "/screen.ts":
                    self.send_error(404)
                    return False
                self.send_response(200)
                self.send_header("Content-Type", "video/mpeg")
                self.send_header("transferMode.dlna.org", "Streaming")
                self.send_header("contentFeatures.dlna.org", "DLNA.ORG_OP=00;DLNA.ORG_CI=1")
                self.send_header("Connection", "close")
                self.end_headers()
                return True

            def do_HEAD(self):
                self.begin()

            def do_GET(self):
                if not self.begin():
                    return
                with cast.lock:
                    if cast.done.is_set():
                        return
                    if cast.procs:  # TV yeniden bağlandı; iki yakalama aynı anda takılıyor, yenisi kazanır
                        web.stop_all(cast.procs)
                    try:
                        start = capture_start()
                        procs = cast.procs = web.spawn(audio_cmd(start), ffmpeg_cmd(quality, start))
                    except OSError as e:
                        cast.procs = None
                        cast.log(f"Yakalama başlamadı: {e}")
                        return
                cast.log("TV yayını almaya başladı")
                self.connection.settimeout(60)
                try:
                    if not relay(procs[0].stdout, self.wfile.write):
                        cast.log("TV yayını yetiştiremiyor, bağlantı kesildi; ağ yavaş olabilir, düşük kaliteyi deneyin")
                except OSError as e:
                    cast.log(f"TV bağlantıyı kapattı: {e}")
                finally:
                    web.stop_all(procs)  # relay stdout'u ffmpeg bitince kendisi kapatır
                    with cast.lock:
                        if cast.procs is procs:
                            cast.procs = None

            def log_message(self, *args):
                pass

        srv = http.server.ThreadingHTTPServer((route_ip(self.ip), 0), Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv

    def run(self):
        meta = ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
                '<item id="1" parentID="0" restricted="1"><dc:title>Mac</dc:title>'
                "<upnp:class>object.item.videoItem</upnp:class>"
                f'<res protocolInfo="http-get:*:video/mpeg:*">{self.url}</res></item></DIDL-Lite>')
        try:
            soap(self.control, "SetAVTransportURI",
                 f"<CurrentURI>{self.url}</CurrentURI><CurrentURIMetaData>{html.escape(meta)}</CurrentURIMetaData>",
                 cancel=self.done)
            if self.done.is_set():
                return
            try:
                soap(self.control, "Play", "<Speed>1</Speed>", tries=1)
            except RuntimeError as e:
                self.log(f"Play yanıtı gelmedi, durum izleniyor: {e}")
            while not self.done.wait(10):
                try:
                    found = re.search(r"<CurrentTransportState>([^<]*)",
                                      soap(self.control, "GetTransportInfo", tries=2, cancel=self.done))
                except RuntimeError as e:
                    self.log(str(e))
                    continue
                state = found[1] if found else "?"
                if state != self.state:
                    self.log(f"TV durumu: {state}")
                    self.state = state
                if state in self.ENDED:
                    self.close()  # TV'den durduruldu
        except RuntimeError as e:
            if self.done.is_set():  # kullanıcı durdurdu
                return
            self.error = str(e)
            self.log(f"HATA {e}")
            self.close()

    def close(self):
        with self.lock:
            if self.done.is_set():
                return
            self.done.set()
            procs, self.procs = self.procs, None
        self.srv.shutdown()
        self.srv.server_close()
        if procs:
            web.stop_all(procs)

    def stop(self):
        was_running = self.running
        self.close()
        if was_running:
            try:
                soap(self.control, "Stop", tries=2, timeout=8)
            except RuntimeError as e:
                self.log(str(e))
