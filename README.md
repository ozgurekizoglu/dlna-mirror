# dlna-mirror

Mac ekranını ve sistem sesini aynı ağdaki cihazlara canlı yayınlar:

- **Tarayıcı:** telefon, tablet, bilgisayar veya tarayıcısı olan TV; aynı anda birden fazla izleyici.
- **DLNA TV:** Vestel MB181X (yazılım 2.71.2.0) ile denendi.

Yayın cihazda kendiliğinden açılmaz (DLNA TV hariç); izleyen, bağlantıyı kendisi açar.
TV'deki "Wireless Display" (Miracast) bağlantısı değildir; macOS Miracast desteklemez.

## Gereksinimler

- macOS 13 veya üstü, Xcode komut satırı araçları, Python 3.9+
- `brew install ffmpeg`
- Yayını başlatan uygulama (TV Cast veya Terminal) için **Ekran Kaydı** izni: Sistem Ayarları → Gizlilik ve Güvenlik

## Kontrol paneli

```bash
make app
```

Bu, depo klasöründe **TV Cast** uygulamasını oluşturur. Aç; panel tarayıcında `http://127.0.0.1:8764` adresinde açılır. Buradan:

- telefon ve tarayıcı yayınını başlatıp QR kodu gösterebilir,
- ağdaki TV'leri tarayıp birine yayın yapabilir,
- izleyen cihazları görebilir, yayını durdurabilir, kaliteyi seçebilirsin.

Uygulama açıkken menü çubuğunda TV simgesi durur: **Paneli aç** ve **TV Cast'i kapat**. Uygulamayı yeniden açmak da paneli gösterir. Kapatınca açık yayın da durur. Panel yalnızca bu Mac'ten açılır.

- İlk yayında macOS, TV Cast için Ekran Kaydı izni ister. İzni verdikten sonra uygulamayı kapatıp yeniden açman gerekebilir.
- Uygulama depo klasörünün yolunu içinde tutar. Depoyu taşırsan `make app`'i yeniden çalıştır. Uygulamayı Programlar klasörüne kopyalayabilirsin.
- İzin yoksa panel uyarır; **Ayarları aç** düğmesi izni ister ve Ekran Kaydı ayarını açar.
- Yayın sürerken **Yeni adresle yeniden başlat** herkesin bağlantısını keser ve yeni kod üretir; seçili kaliteyi de uygular. Kalite seçimi hatırlanır.
- Ekran yakalanırken Mac ve ekranı uyumaz (`caffeinate`); yakalama bitince normale döner.
- `git pull` sonrası `make` unutulursa panel "Ses yardımcısı güncel değil" der.
- Kayıtlar: `~/Library/Logs/TV Cast.log`

## Komut satırı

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
| `--quality low` | 720p, 1,5 Mbit/s; varsayılan 1080p, 8 Mbit/s (her izleyici için). `480p` (800 kbit/s) ve `360p` (500 kbit/s) çok zayıf ağ içindir |

Durdurmak için Ctrl-C.

## Testler

```bash
python3 -m unittest -v
```

Ekran yakalamaz, TV'ye bağlanmaz: ffmpeg, ses yardımcısı ve TV sahte süreçlerle taklit edilir.

## Nasıl çalışır

- `cast.py` yayın motorudur; `mirror.py` (komut satırı) ve `panel.py` (kontrol paneli) onu kullanır.

- `sysaudio` (ScreenCaptureKit) sistem sesini, ffmpeg ekranı yakalar ve H.264/AAC üretir.
- **Tarayıcı:** tek yakalama parçalı MP4 olarak bütün izleyicilere dağıtılır. İlk izleyicide başlar, son izleyici çıkınca durur. Adresteki rastgele kod olmadan sayfa açılmaz.
- **TV:** SSDP ile bulunur, MPEG-TS yalnızca TV'nin IP'sine verilir, AVTransport ile oynatılır.

## Bilinen sınırlar

- Tarayıcıda gecikme 1-2 sn civarı beklenir. MB181X'te DLNA gecikmesi yaklaşık 7 sn; çoğu TV'nin kendi DLNA tamponundan gelir, buradan kaldırılamaz. Ses Mac'ten de çıkar; yankı olursa Mac'in sesini kıs.
- Okul ve iş yeri ağları cihazların birbirini görmesini engelleyebilir; o zaman telefon hotspot'u kullan.
- iPhone için iOS 17.1 veya üstü gerekir. Eski TV tarayıcıları desteklemeyebilir.
- Yalnızca ana ekran yansıtılır.
- TV ağdan düşerse yayın kendiliğinden yeniden başlamaz. Tarayıcıda Mac yeni yayın başlatınca eski adres "Yayın bitti" der; yeni adresi açmak gerekir. Wireless Display menüsünü açmak TV'yi ağdan düşürebilir.
- Adresi bilen herkes izleyebilir; kod her başlatmada değişir. Yayın şifresizdir ve bildirimler dahil ekrandaki her şeyi içerir. Güvenilmeyen ağda kullanma.
- TV, komutu ara sıra `501` ile reddeder; birkaç kez yeniden denenir.
- Aynı anda tek yayın açılır: panelde yeni yayın başlatmak eskisini durdurur. Terminalden açık bir yayın varken panel tarayıcı yayını başlatamaz.
- Aynı anda ikinci bir ekran kaydı, ses yakalamayı koparabilir veya kaydı takabilir.
