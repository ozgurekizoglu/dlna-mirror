"""Ekran yakalamadan çalışan testler: ffmpeg, ses yardımcısı ve TV sahte süreçlerle taklit edilir.

Çalıştırma: python3 -m unittest -v
"""
import errno
import http.client
import http.server
import json
import os
import queue
import socket
import stat
import struct
import sys
import tempfile
import threading
import time
import unittest

import cast
import panel
import web

TMP = tempfile.mkdtemp(prefix="tvcast-test-")


def box(kind, body=b""):
    return struct.pack(">I4s", 8 + len(body), kind) + body


INIT = box(b"ftyp", b"isom") + box(b"moov", b"avcC\x01\x64\x00\x29")

# Sahte ffmpeg: başlangıç parçası, sonra sürekli moof+mdat yazar.
FAKE_MP4 = r"""
import struct, sys, time
def box(k, b=b""): return struct.pack(">I4s", 8 + len(b), k) + b
o = sys.stdout.buffer
o.write(box(b"ftyp", b"isom") + box(b"moov", b"avcC\x01\x64\x00\x29")); o.flush()
n = 0
while True:
    o.write(box(b"moof", b"m") + box(b"mdat", b"frame%d" % n)); o.flush()
    n += 1
    time.sleep(0.02)
"""
FAKE_TS = r"""
import sys, time
while True:
    sys.stdout.buffer.write(b"G" * 188); sys.stdout.buffer.flush(); time.sleep(0.02)
"""


def script(name, body):
    path = os.path.join(TMP, name)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


FAKE_AUDIO = script("audio.sh", "#!/bin/sh\nexec sleep 60\n")
AUDIO_CMD = [FAKE_AUDIO]
MP4_CMD = [sys.executable, "-c", FAKE_MP4]
FAIL_CMD = [sys.executable, "-c", "import sys; sys.exit(1)"]


def dead(procs, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if all(p.poll() is not None for p in procs):
            return True
        time.sleep(0.05)
    return False


class BoxTests(unittest.TestCase):
    def test_read_boxes(self):
        import io
        big = struct.pack(">I4sQ", 1, b"mdat", 16 + 3) + b"abc"
        data = box(b"ftyp", b"x") + big + box(b"moof")[:5]  # sonuncusu kesik
        out = list(web.read_boxes(io.BytesIO(data)))
        self.assertEqual([k for k, _ in out], [b"ftyp", b"mdat"])
        self.assertEqual(out[1][1], big)

    def test_bad_size_stops(self):
        import io
        self.assertEqual(list(web.read_boxes(io.BytesIO(struct.pack(">I4s", 4, b"moov")))), [])

    def test_codec_of(self):
        self.assertEqual(web.codec_of(INIT), 'video/mp4; codecs="avc1.640029,mp4a.40.2"')
        with self.assertRaises(ValueError):
            web.codec_of(box(b"ftyp") + box(b"moov"))

    def test_device_of(self):
        self.assertEqual(web.device_of("Mozilla/5.0 (iPhone; CPU iPhone OS 17_1)"), "iPhone")
        self.assertEqual(web.device_of("Mozilla/5.0 (Linux; Android 14)"), "Android")
        self.assertEqual(web.device_of(""), "Bilinmiyor")

    def test_token(self):
        t = web.new_token()
        self.assertEqual(len(t), 8)
        self.assertTrue(set(t) <= set(web.ALPHABET))
        self.assertNotEqual(t, web.new_token())


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.hub = web.Hub(lambda: (AUDIO_CMD, MP4_CMD))

    def tearDown(self):
        self.hub.stop()

    def test_join_gets_init_then_parts(self):
        cap, q = self.hub.join()
        self.assertEqual(q.get(timeout=5), INIT)
        part = q.get(timeout=5)
        self.assertTrue(part.startswith(box(b"moof", b"m")))
        self.assertIn(b"mdat", part)

    def test_late_viewer_gets_init_first(self):
        cap, q1 = self.hub.join()
        q1.get(timeout=5)
        q1.get(timeout=5)
        cap2, q2 = self.hub.join()
        self.assertIs(cap, cap2)  # tek yakalama
        self.assertEqual(q2.get(timeout=5), INIT)
        cap.leave(q1)
        cap.leave(q2)

    def test_last_viewer_stops_pipeline(self):
        cap, q = self.hub.join()
        q.get(timeout=5)
        procs = list(cap.procs)
        self.assertEqual(len(procs), 3, "ffmpeg, ses ve caffeinate")
        cap.leave(q)
        self.assertTrue(dead(procs))
        self.assertIsNone(self.hub.error())

    def test_new_capture_after_old_is_dead(self):
        cap, q = self.hub.join()
        q.get(timeout=5)
        cap.leave(q)
        cap2, q2 = self.hub.join()
        self.assertIsNot(cap, cap2)
        self.assertTrue(all(p.poll() is not None for p in cap.procs), "eski hat yenisinden önce ölmeli")
        cap2.leave(q2)

    def test_slow_viewer_is_dropped(self):
        cap, q = self.hub.join()
        _, fast = self.hub.join()
        end = time.time() + 5
        while q in cap.viewers and time.time() < end:
            fast.get(timeout=5)  # hızlı izleyici okumaya devam eder
        self.assertNotIn(q, cap.viewers)
        self.assertIsNone(q.get(timeout=1), "atılan izleyici None ile kapanır")
        self.assertIn(fast, cap.viewers)
        cap.leave(fast)
        cap.leave(q)

    def test_failed_capture_reports_error(self):
        hub = web.Hub(lambda: (AUDIO_CMD, FAIL_CMD))
        cap, q = hub.join()
        self.assertIsNone(q.get(timeout=5))
        self.assertTrue(dead(cap.procs))
        self.assertIn("Ekran Kaydı", hub.error())
        cap.leave(q)
        self.assertIn("Ekran Kaydı", hub.error(), "izleyici çıkışı hatayı silmez")

    def test_no_capture_after_stop(self):
        cap, q = self.hub.join()
        q.get(timeout=5)
        self.hub.stop()
        self.assertTrue(dead(cap.procs))
        with self.assertRaises(OSError):  # durdurma anında içeride kalan istek yakalamayı açmamalı
            self.hub.join()
        self.assertIs(self.hub.cap, cap)

    def test_missing_ffmpeg_raises_and_cleans_up(self):
        with self.assertRaises(OSError):
            web.spawn(AUDIO_CMD, [os.path.join(TMP, "yok")])


class WebServerTests(unittest.TestCase):
    def setUp(self):
        self.hub = web.Hub(lambda: (AUDIO_CMD, MP4_CMD))
        self.token = web.new_token()
        self.srv = web.make_server("127.0.0.1", 0, self.hub, self.token)
        self.port = self.srv.server_port

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.hub.stop()

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers={"User-Agent": "Mozilla/5.0 (iPhone)"})
        return c, c.getresponse()

    def test_wrong_token_404(self):
        for path in ("/", "/abc", "/" + self.token[:-1], "/" + self.token + "x/stream"):
            c, r = self.get(path)
            self.assertEqual(r.status, 404, path)
            c.close()

    def test_page(self):
        c, r = self.get("/" + self.token)
        self.assertEqual(r.status, 200)
        self.assertIn("default-src 'none'", r.getheader("Content-Security-Policy"))
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        self.assertIn(b"<video", r.read())
        c.close()

    def test_unknown_subpath_404(self):
        c, r = self.get("/" + self.token + "/other")
        self.assertEqual(r.status, 404)
        c.close()

    def test_stream_and_viewer_list(self):
        c, r = self.get("/" + self.token + "/stream")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("X-Codec"), 'video/mp4; codecs="avc1.640029,mp4a.40.2"')
        self.assertEqual(r.read(len(INIT)), INIT)
        self.assertIn(b"moof", r.read(64))
        viewers = self.hub.viewers()
        self.assertEqual([(v["ip"], v["device"]) for v in viewers], [("127.0.0.1", "iPhone")])
        procs = list(self.hub.cap.procs)
        c.close()
        r.close()
        end = time.time() + 10
        while self.hub.viewers() and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(self.hub.viewers(), [])
        self.assertTrue(dead(procs), "izleyici gidince yakalama durur")

    def test_no_capture_without_viewer(self):
        self.get("/" + self.token)[0].close()
        self.assertIsNone(self.hub.cap)


class CommandTests(unittest.TestCase):
    def test_audio_timed_by_samples_from_shared_start(self):
        for cmd in (cast.ffmpeg_cmd("high", 1234.5), cast.ffmpeg_web_cmd("low", 1234.5)):
            self.assertNotIn("-use_wallclock_as_timestamps", cmd)  # okuma anı sesi bozuyordu
            self.assertFalse(any("aresample" in a for a in cmd))
            self.assertEqual(cmd[cmd.index("-itsoffset") + 1], "1234.500000")
            self.assertEqual(cmd[cmd.index("-output_ts_offset") + 1], "-1234.500000")
        self.assertEqual(cast.audio_cmd(1234.5)[1:], ["--start", "1234.500000"])

    def test_low_resolutions(self):
        for q, size in (("480p", "854:480"), ("360p", "640:360")):
            cmd = cast.ffmpeg_cmd(q, 0)
            vf = cmd[cmd.index("-vf") + 1]
            self.assertIn("scale=" + size, vf)
            self.assertIn("pad=" + size, vf)
            self.assertEqual(cmd[cmd.index("-muxrate") + 1], cast.QUALITY[q][4])
            web_cmd = cast.ffmpeg_web_cmd(q, 0)
            self.assertIn("scale=" + size, web_cmd[web_cmd.index("-vf") + 1])


class RelayTest(unittest.TestCase):
    """ffmpeg çıktısı TV'ye tamponla gider; yavaş TV ffmpeg'i bekletmemeli."""

    def pipe(self, data):
        r, w = os.pipe()
        def feed():
            with os.fdopen(w, "wb") as f:
                f.write(data)
        threading.Thread(target=feed, daemon=True).start()
        return os.fdopen(r, "rb")

    def test_slow_receiver_does_not_block_source(self):
        src, got = self.pipe(b"x" * 1_000_000), []
        def slow_write(c):
            time.sleep(0.05)  # ilk yazma sürerken kaynağın tamamı okunmuş olmalı
            got.append(c)
        t0 = time.time()
        threading.Thread(target=lambda: cast.relay(src, slow_write), daemon=True).start()
        while not src.closed and time.time() - t0 < 2:
            time.sleep(0.01)
        self.assertTrue(src.closed)  # 64 KB'lık boru tıkanmadan 1 MB okundu
        self.assertLess(time.time() - t0, 1)

    def test_delivers_everything(self):
        got = bytearray()
        self.assertTrue(cast.relay(self.pipe(b"abc" * 100_000), got.extend))
        self.assertEqual(bytes(got), b"abc" * 100_000)

    def test_overflow_gives_up(self):
        stuck = threading.Event()
        def write(c):
            stuck.wait(2)
        self.assertFalse(cast.relay(self.pipe(b"x" * 1_000_000), write, limit=100_000))
        stuck.set()

    def test_write_error_propagates(self):
        def write(c):
            raise BrokenPipeError(errno.EPIPE, "kapandı")
        src = self.pipe(b"x" * 1000)
        with self.assertRaises(BrokenPipeError):
            cast.relay(src, write)


class FakeRenderer:
    """AVTransport kontrol adresini taklit eder; istenen yanıt kodlarını sırayla verir."""

    def __init__(self, codes=None):
        self.calls, self.codes = [], list(codes or [])
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                action = self.headers["SOAPAction"].split("#")[1].strip('"')
                outer.calls.append((action, body))
                code = outer.codes.pop(0) if outer.codes else 200
                reply = (b"<CurrentTransportState>PLAYING</CurrentTransportState>" if code == 200
                         else b"<errorCode>501</errorCode>")
                self.send_response(code)
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.control = f"http://127.0.0.1:{self.srv.server_port}/ctl"

    def actions(self):
        return [a for a, _ in self.calls]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class SoapTests(unittest.TestCase):
    def test_retry_after_501(self):
        r = FakeRenderer([501])
        try:
            self.assertIn("PLAYING", cast.soap(r.control, "GetTransportInfo", tries=2))
            self.assertEqual(r.actions(), ["GetTransportInfo"] * 2)
        finally:
            r.close()

    def test_gives_up(self):
        r = FakeRenderer([501, 501])
        try:
            with self.assertRaisesRegex(RuntimeError, "HTTP 501"):
                cast.soap(r.control, "Play", tries=2)
        finally:
            r.close()

    def test_cancel_stops_retries(self):
        r = FakeRenderer([501] * 5)
        stop = threading.Event()
        stop.set()
        t = time.time()
        try:
            with self.assertRaisesRegex(RuntimeError, "durduruldu"):
                cast.soap(r.control, "SetAVTransportURI", tries=5, cancel=stop)
            self.assertLess(time.time() - t, 2)
            self.assertEqual(len(r.calls), 1)
        finally:
            r.close()


class TvCastTests(unittest.TestCase):
    def setUp(self):
        self.saved = cast.AUDIO, cast.ffmpeg_cmd
        cast.AUDIO = FAKE_AUDIO
        cast.ffmpeg_cmd = lambda quality, start: [sys.executable, "-c", FAKE_TS]
        self.r = FakeRenderer()
        self.logs = []
        self.tv = cast.TvCast(("Test TV", "127.0.0.1", self.r.control), "high", self.logs.append)

    def tearDown(self):
        self.tv.stop()
        self.r.close()
        cast.AUDIO, cast.ffmpeg_cmd = self.saved

    def wait_for(self, cond, timeout=5):
        end = time.time() + timeout
        while not cond() and time.time() < end:
            time.sleep(0.05)
        return cond()

    def get(self, path="/screen.ts"):
        c = http.client.HTTPConnection("127.0.0.1", self.tv.srv.server_port, timeout=10)
        c.request("GET", path)
        return c, c.getresponse()

    def test_sets_uri_and_plays(self):
        self.assertTrue(self.wait_for(lambda: "Play" in self.r.actions()))
        self.assertEqual(self.r.actions()[0], "SetAVTransportURI")
        self.assertIn(self.tv.url, self.r.calls[0][1])

    def test_only_screen_path(self):
        c, r = self.get("/other")
        self.assertEqual(r.status, 404)
        c.close()

    def test_stream_and_stop(self):
        c, r = self.get()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("transferMode.dlna.org"), "Streaming")
        self.assertEqual(r.read(188), b"G" * 188)
        procs = list(self.tv.procs)
        self.tv.stop()
        self.assertTrue(dead(procs))
        self.assertIn("Stop", self.r.actions())
        self.assertFalse(self.tv.running)
        c.close()
        with socket.socket() as s:  # sunucu kapandı
            self.assertNotEqual(s.connect_ex(("127.0.0.1", self.tv.srv.server_port)), 0)

    def test_newest_request_wins(self):
        c1, r1 = self.get()
        r1.read(188)
        first = list(self.tv.procs)
        c2, r2 = self.get()
        r2.read(188)
        self.assertTrue(dead(first), "TV'ye aynı anda tek yakalama gider")
        self.assertIsNot(self.tv.procs, None)
        self.assertTrue(all(p.poll() is None for p in self.tv.procs[:2]))
        c1.close()
        c2.close()


class PanelTests(unittest.TestCase):
    def setUp(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.saved = panel.PORT, panel.ALLOWED_HOSTS
        panel.PORT = port
        panel.ALLOWED_HOSTS = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.ctl = panel.Controller()
        self.quit = threading.Event()
        self.srv = panel.make_server(self.ctl, self.quit)
        self.host = f"127.0.0.1:{port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        panel.PORT, panel.ALLOWED_HOSTS = self.saved

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", panel.PORT, timeout=10)
        h = {"Host": self.host}
        h.update(headers or {})
        c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def post(self, path, body=None, headers=None):
        h = {"X-TV-Cast": "1", "Content-Type": "application/json"}
        h.update(headers or {})
        return self.req("POST", path, body or {}, h)

    def test_page_and_state(self):
        r, body = self.req("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
        r, body = self.req("GET", "/api/state")
        s = json.loads(body)
        self.assertEqual(s["mode"], "idle")
        self.assertIn(s["screen_access"], (True, False, None))
        self.assertIsInstance(s["problems"], list)

    def test_rejects_foreign_host_and_origin(self):
        self.assertEqual(self.req("GET", "/", headers={"Host": "evil.example:80"})[0].status, 403)
        self.assertEqual(self.req("GET", "/api/state", headers={"Origin": "http://evil.example"})[0].status, 403)
        self.assertEqual(self.post("/api/stop", headers={"Origin": "http://evil.example"})[0].status, 403)

    def test_post_needs_custom_header(self):
        r, _ = self.req("POST", "/api/stop", {}, {"Content-Type": "application/json"})
        self.assertEqual(r.status, 403)

    def test_low_quality_accepted(self):
        got = []
        self.ctl.start_web = got.append  # gerçek yayın açılmaz
        for q in ("480p", "360p"):
            r, _ = self.post("/api/web/start", {"quality": q})
            self.assertEqual(r.status, 200)
        self.assertEqual(got, ["480p", "360p"])

    def test_bad_quality(self):
        r, body = self.post("/api/web/start", {"quality": "ultra"})
        self.assertEqual(r.status, 400)
        self.assertIn("kalite", json.loads(body)["error"])

    def test_tv_must_be_scanned(self):
        r, body = self.post("/api/tv/start", {"ip": "192.0.2.10"})
        self.assertEqual(r.status, 400)
        self.assertIn("listede yok", json.loads(body)["error"])
        self.assertIsNone(self.ctl.cast)

    def test_error_messages(self):
        for code, text in ((errno.EADDRINUSE, "8765"), (errno.ENETUNREACH, "Ağ bağlantısı yok")):
            def boom(quality, code=code):
                raise OSError(code, os.strerror(code))
            self.ctl.start_web = boom
            r, body = self.post("/api/web/start")
            self.assertEqual(r.status, 400)
            self.assertIn(text, json.loads(body)["error"])

    def test_stop_when_idle(self):
        r, body = self.post("/api/stop")
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(body)["mode"], "idle")

    def test_quit(self):
        r, _ = self.post("/api/quit")
        self.assertEqual(r.status, 200)
        self.assertTrue(self.quit.wait(2))

    def test_outdated_helper_is_flagged(self):
        saved = cast.AUDIO
        src = script("helper.swift", "")
        cast.AUDIO = script("helper", "#!/bin/sh\nexit 0\n")
        try:
            os.utime(cast.AUDIO, (1, 1))
            self.assertTrue(panel.helper_outdated())
            self.assertTrue(any("güncel değil" in p for p in self.ctl.problems()))
            self.ctl.access_at = 0
            self.assertIsNone(self.ctl.screen_access(), "eski yardımcı çalıştırılmaz")
        finally:
            cast.AUDIO = saved
            os.remove(src)


if __name__ == "__main__":
    unittest.main()
