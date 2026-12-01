#!/usr/bin/env python3
"""Mac ekranını ve sesini aynı ağdaki tarayıcılara veya DLNA televizyona yayınlar. Durdurmak: Ctrl-C."""
import argparse
import html
import http.server
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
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
}


def encode_cmd(quality, gop):
    """Komut üretildiği ana bağlıdır; hemen çalıştırılmalı."""
    w, h, vb, ab, _ = QUALITY[quality]
    # avfoundation sistem saatini kullanır. Sesi de ona bağla; yoksa ffmpeg'in açılış süresi kadar geri kalır.
    uptime = time.clock_gettime(time.CLOCK_UPTIME_RAW)
    probe = ["-probesize", "32", "-analyzeduration", "0"]
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-copyts",
        *probe, "-use_wallclock_as_timestamps", "1", "-itsoffset", f"{uptime - time.time():.6f}",
        "-thread_queue_size", "1024", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "pipe:0",
        *probe, "-thread_queue_size", "64", "-f", "avfoundation", "-framerate", "30",
        "-pixel_format", "bgr0", "-capture_cursor", "1", "-i", "Capture screen 0:none",
        "-map", "1:v", "-map", "0:a", "-output_ts_offset", f"{-uptime:.6f}",
        "-af", "aresample=async=1000:min_hard_comp=0.1",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos:"
               f"out_color_matrix=bt709:out_range=tv,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
        "-r", "30", "-c:v", "h264_videotoolbox", "-realtime", "1", "-profile:v", "high", "-level", "4.1",
        "-b:v", vb, "-maxrate", vb, "-bufsize", vb, "-g", str(gop),
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "aac", "-b:a", ab, "-max_interleave_delta", "200000", "-flush_packets", "1",
    ]


def ffmpeg_cmd(quality):
    """TV için MPEG-TS."""
    # Sabit hız, TV'nin başlangıç tamponunu erken doldurur: MB181X'te ~8,9 sn yerine ~7 sn gecikme.
    return encode_cmd(quality, 30) + [
        "-muxdelay", "0", "-muxpreload", "0", "-muxrate", QUALITY[quality][4], "-f", "mpegts", "pipe:1"]


def ffmpeg_web_cmd(quality):
    """Tarayıcı için parçalı MP4; her parça yarım saniye ve anahtar kareyle başlar."""
    return encode_cmd(quality, 15) + [
        "-movflags", "frag_keyframe+empty_moov+default_base_moof+frag_discont", "-f", "mp4", "pipe:1"]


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


def find_tv(want, wait=240):
    end = time.time() + wait
    while True:
        tvs = [t for t in discover() if not want or want == t[1] or want.lower() in t[0].lower()]
        if len(tvs) == 1:
            return tvs[0]
        if len(tvs) > 1:
            sys.exit("Birden fazla cihaz var, --tv ile seç:\n" + "\n".join(f"  {n}  {ip}" for n, ip, _ in tvs))
        if time.time() > end:
            sys.exit("TV bulunamadı. Açık ve aynı ağda mı?")


def soap(control, action, args="", tries=8):
    body = (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            f's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:{action} xmlns:u="{AVT}">'
            f"<InstanceID>0</InstanceID>{args}</u:{action}></s:Body></s:Envelope>").encode()
    err = None
    for i in range(tries):
        if i:
            time.sleep(3)
        try:
            req = urllib.request.Request(control, body, {
                "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{AVT}#{action}"'})
            with urllib.request.urlopen(req, timeout=45) as r:
                return r.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code} {re.findall(r'<error[^>]*>([^<]*)', e.read().decode(errors='replace'))}"
        except OSError as e:
            err = repr(e)
    raise RuntimeError(f"{action}: {err}")


def make_server(tv_ip, quality):
    children = set()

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
            print("TV yayını almaya başladı", flush=True)
            self.connection.settimeout(60)
            audio = subprocess.Popen([AUDIO], stdout=subprocess.PIPE)
            video = subprocess.Popen(ffmpeg_cmd(quality), stdin=audio.stdout, stdout=subprocess.PIPE)
            audio.stdout.close()
            children.update((audio, video))
            try:
                while True:
                    chunk = video.stdout.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except OSError as e:
                print("TV bağlantıyı kapattı:", e, flush=True)
            finally:
                for p in (video, audio):
                    p.kill()
                    p.wait()
                    children.discard(p)

        def log_message(self, *args):
            pass

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((tv_ip, 9))  # paket göndermez; TV'ye giden arayüzün adresini verir
        me = s.getsockname()[0]
    srv = http.server.ThreadingHTTPServer((me, 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, children, f"http://{me}:{srv.server_port}/screen.ts"


def mirror(control, url):
    meta = ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
            '<item id="1" parentID="0" restricted="1"><dc:title>Mac</dc:title>'
            "<upnp:class>object.item.videoItem</upnp:class>"
            f'<res protocolInfo="http-get:*:video/mpeg:*">{url}</res></item></DIDL-Lite>')
    soap(control, "SetAVTransportURI",
         f"<CurrentURI>{url}</CurrentURI><CurrentURIMetaData>{html.escape(meta)}</CurrentURIMetaData>")
    try:
        soap(control, "Play", "<Speed>1</Speed>", tries=1)
    except RuntimeError as e:
        print("Play yanıtı gelmedi, durum izleniyor:", e, flush=True)
    last = None
    while True:
        time.sleep(10)
        try:
            found = re.search(r"<CurrentTransportState>([^<]*)", soap(control, "GetTransportInfo", tries=2))
        except RuntimeError as e:
            print(e, flush=True)
            continue
        state = found[1] if found else "?"
        if state != last:
            print("TV durumu:", state, flush=True)
            last = state
        if state in ("STOPPED", "NO_MEDIA_PRESENT"):
            return


def broadcast(quality):
    host, token = web.lan_ip(), web.new_token()
    hub = web.Hub([AUDIO], lambda: ffmpeg_web_cmd(quality))
    try:
        srv = web.make_server(host, web.PORT, hub, token)
    except OSError as e:
        sys.exit(f"Yayın açılamadı ({host}:{web.PORT}): {e}")
    try:
        print(f"Aynı ağdaki cihazın tarayıcısında aç:\n\n  http://{host}:{web.PORT}/{token}\n\n"
              "Bu adresi bilen herkes ekranını görür. Durdurmak: Ctrl-C", flush=True)
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        hub.stop()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tv", nargs="?", const="", metavar="AD_VEYA_IP",
                    help="tarayıcı yerine DLNA TV'ye gönder; birden fazlaysa adı veya IP'si")
    ap.add_argument("--quality", choices=QUALITY, default="high", help="high: 1080p 8M, low: 720p 1,5M")
    ap.add_argument("--list", action="store_true", help="ağdaki DLNA TV'leri göster ve çık")
    a = ap.parse_args()
    if a.list:
        for name, ip, _ in discover():
            print(f"{name}  {ip}")
        return
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg yok: brew install ffmpeg")
    if not os.access(AUDIO, os.X_OK):
        sys.exit("sysaudio derlenmemiş: make")

    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)

    if a.tv is None:
        return broadcast(a.quality)
    try:
        name, ip, control = find_tv(a.tv)
    except KeyboardInterrupt:
        return
    print(f"TV bulundu: {name} ({ip})", flush=True)
    srv, children, url = make_server(ip, a.quality)
    code = 0
    try:
        mirror(control, url)
    except KeyboardInterrupt:
        pass
    except RuntimeError as e:
        print("HATA", e, file=sys.stderr, flush=True)
        code = 1
    finally:
        try:
            soap(control, "Stop", tries=2)
        except RuntimeError as e:
            print(e, file=sys.stderr, flush=True)
        srv.shutdown()
        for p in list(children):
            p.kill()
    sys.exit(code)


if __name__ == "__main__":
    main()
