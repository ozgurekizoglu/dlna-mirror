# dlna-mirror

Mac ekranını ve sistem sesini aynı ağdaki cihazlara canlı yayınlar:

- **Tarayıcı:** telefon, tablet, bilgisayar veya tarayıcısı olan TV; aynı anda birden fazla izleyici.
- **DLNA TV:** Vestel MB181X (yazılım 2.71.2.0) ile denendi.

Yayın cihazda kendiliğinden açılmaz (DLNA TV hariç); izleyen, bağlantıyı kendisi açar.
TV'deki "Wireless Display" (Miracast) bağlantısı değildir; macOS Miracast desteklemez.

## Gereksinimler

- macOS 13 veya üstü, Xcode komut satırı araçları, Python 3.9+
- `brew install ffmpeg`
- Terminal uygulaması için **Ekran Kaydı** izni (Sistem Ayarları → Gizlilik ve Güvenlik)

## Kullanım

```bash
make
python3 mirror.py          # tarayıcı: çıkan adresi diğer cihazda aç
python3 mirror.py --tv     # DLNA TV
```

Tarayıcıda video sessiz başlar; **Sesi aç** düğmesine bas.

| Seçenek | Anlamı |
|---|---|
| `--tv [AD_VEYA_IP]` | Tarayıcı yerine DLNA TV'ye gönder |
| `--list` | Ağdaki DLNA TV'leri göster (telefon ve bilgisayarlar çıkmaz) |
| `--quality low` | 720p, 1,5 Mbit/s; varsayılan 1080p, 8 Mbit/s (her izleyici için) |

Durdurmak için Ctrl-C.

## Nasıl çalışır

- `sysaudio` (ScreenCaptureKit) sistem sesini, ffmpeg ekranı yakalar ve H.264/AAC üretir.
- **Tarayıcı:** tek yakalama parçalı MP4 olarak bütün izleyicilere dağıtılır. İlk izleyicide başlar, son izleyici çıkınca durur. Adresteki rastgele kod olmadan sayfa açılmaz.
- **TV:** SSDP ile bulunur, MPEG-TS yalnızca TV'nin IP'sine verilir, AVTransport ile oynatılır.

## Bilinen sınırlar

- Tarayıcıda gecikme 1-2 sn civarı beklenir. MB181X'te DLNA gecikmesi yaklaşık 7 sn; çoğu TV'nin kendi DLNA tamponundan gelir, buradan kaldırılamaz. Ses Mac'ten de çıkar; yankı olursa Mac'in sesini kıs.
- Okul ve iş yeri ağları cihazların birbirini görmesini engelleyebilir; o zaman telefon hotspot'u kullan.
- iPhone için iOS 17.1 veya üstü gerekir. Eski TV tarayıcıları desteklemeyebilir.
- Yalnızca ana ekran yansıtılır.
- TV ağdan düşerse yayın kendiliğinden yeniden başlamaz. Wireless Display menüsünü açmak TV'yi ağdan düşürebilir.
- Adresi bilen herkes izleyebilir; kod her başlatmada değişir. Yayın şifresizdir ve bildirimler dahil ekrandaki her şeyi içerir. Güvenilmeyen ağda kullanma.
- TV, komutu ara sıra `501` ile reddeder; birkaç kez yeniden denenir.
- Aynı anda ikinci bir ekran kaydı, ses yakalamayı koparabilir veya kaydı takabilir.
