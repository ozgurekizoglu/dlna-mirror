#!/usr/bin/env python3
"""Mac ekranını ve sesini aynı ağdaki tarayıcılara veya DLNA televizyona yayınlar. Durdurmak: Ctrl-C."""
import argparse
import os
import shutil
import signal
import sys
import time

import cast


def find_tv(want, wait=240):
    log("TV aranıyor… (en fazla 4 dk; durdurmak: Ctrl-C)")
    end = time.time() + wait
    while True:
        tvs = [t for t in cast.discover() if not want or want == t[1] or want.lower() in t[0].lower()]
        if len(tvs) == 1:
            return tvs[0]
        if len(tvs) > 1:
            sys.exit("Birden fazla cihaz var, --tv ile seç:\n" + "\n".join(f"  {n}  {ip}" for n, ip, _ in tvs))
        if time.time() > end:
            sys.exit("TV bulunamadı. Açık ve aynı ağda mı?")


def log(msg):
    print(msg, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tv", nargs="?", const="", metavar="AD_VEYA_IP",
                    help="tarayıcı yerine DLNA TV'ye gönder; birden fazlaysa adı veya IP'si")
    ap.add_argument("--quality", choices=cast.QUALITY, default="high", help="high: 1080p 8M, low: 720p 1,5M, 480p: 800k, 360p: 500k")
    ap.add_argument("--list", action="store_true", help="ağdaki DLNA TV'leri göster ve çık")
    a = ap.parse_args()
    if a.list:
        for name, ip, _ in cast.discover():
            print(f"{name}  {ip}")
        return
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg yok: brew install ffmpeg")
    if not os.access(cast.AUDIO, os.X_OK):
        sys.exit("sysaudio derlenmemiş: make")

    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)

    try:
        if a.tv is None:
            try:
                c = cast.WebCast(a.quality)
            except OSError as e:
                sys.exit(f"Yayın açılamadı: {e}")
            log(f"Aynı ağdaki cihazın tarayıcısında aç:\n\n  {c.url}\n\n"
                "Bu adresi bilen herkes ekranını görür. Durdurmak: Ctrl-C")
        else:
            tv = find_tv(a.tv)
            log(f"TV bulundu: {tv[0]} ({tv[1]})")
            c = cast.TvCast(tv, a.quality, log)
    except KeyboardInterrupt:
        return
    shown = None
    try:
        while c.running:
            time.sleep(1)
            if c.kind == "web" and c.error != shown:  # panel bunu gösterir; komut satırında sessiz kalıyordu
                shown = c.error
                if shown:
                    log(shown)
    except KeyboardInterrupt:
        pass
    finally:
        c.stop()
    sys.exit(1 if getattr(c, "error", None) else 0)


if __name__ == "__main__":
    main()
