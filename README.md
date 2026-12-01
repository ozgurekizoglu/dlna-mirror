# dlna-mirror

Mac ekranını ve sistem sesini, AirPlay veya Chromecast'i olmayan bir televizyona Wi-Fi üzerinden canlı gönderir.
Vestel MB181X (yazılım 2.71.2.0) ile denendi; başka DLNA televizyonlarda denenmedi.

Bu, televizyondaki "Wireless Display" (Miracast) bağlantısı değildir; macOS Miracast desteklemez.

## Gereksinimler

- macOS 13 veya üstü, Xcode komut satırı araçları, Python 3.9+
- `brew install ffmpeg`
- Terminal uygulaması için **Ekran Kaydı** izni (Sistem Ayarları → Gizlilik ve Güvenlik)

## Kullanım

```bash
make
python3 mirror.py
```

| Seçenek | Anlamı |
|---|---|
| `--list` | Ağdaki cihazları göster |
| `--tv AD_VEYA_IP` | Birden fazla cihaz varsa seç |
| `--quality low` | 720p, 1,5 Mbit/s (hat üzerinde sabit 2,5; takılırsa); varsayılan 1080p, 8 Mbit/s (hat üzerinde sabit 10 Mbit/s) |

Durdurmak için Ctrl-C.

## Nasıl çalışır

1. SSDP ile ağdaki DLNA oynatıcıyı (MediaRenderer) bulur.
2. `sysaudio` (ScreenCaptureKit) sistem sesini, ffmpeg ekranı yakalar; H.264/AAC MPEG-TS üretir.
3. Yayını yalnızca TV'nin IP adresine açık bir HTTP sunucusundan verir ve AVTransport ile oynatmasını ister.

## Bilinen sınırlar

- Gecikme MB181X'te yaklaşık 7 sn; çoğu TV'nin kendi DLNA tamponundan gelir, buradan kaldırılamaz. Ses Mac'ten de çıkar; yankı olursa Mac'in sesini kıs.
- Yalnızca ana ekran yansıtılır.
- TV ağdan düşerse yayın kendiliğinden yeniden başlamaz. Wireless Display menüsünü açmak TV'yi ağdan düşürebilir.
- Yayın şifresizdir ve bildirimler dahil ekrandaki her şeyi içerir. Güvenilmeyen ağda kullanma.
- TV, komutu ara sıra `501` ile reddeder; birkaç kez yeniden denenir.
- Aynı anda ikinci bir ekran kaydı, ses yakalamayı koparabilir veya kaydı takabilir.
