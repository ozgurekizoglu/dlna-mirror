# dlna-mirror

Mac ekranını ve sistem sesini aynı ağdaki tarayıcılara veya DLNA televizyona canlı gönderir. Kullanıcıyla Türkçe konuş; README, yorumlar, çıktı ve commit mesajları Türkçe.

## Komutlar

```bash
make                           # sysaudio ve qrcode'u derler
make app                       # TV Cast.app (paneli açan uygulama)
python3 panel.py --no-browser  # kontrol paneli: http://127.0.0.1:8764
python3 mirror.py --list       # TV'yi bulur; yayın başlatmaz
python3 mirror.py              # tarayıcı yayını, Ctrl-C ile durur
python3 mirror.py --tv         # DLNA TV yayını
pkill -TERM -f 'mirror.py|panel.py'  # arka plandaki yayını/paneli durdurur
python3 -m py_compile cast.py mirror.py panel.py web.py
python3 -m unittest -v         # testler, ~20 sn; ekran yakalamaz
./sysaudio --check             # Ekran Kaydı izni: 0 var, 1 yok; yakalama yapmaz
```

`test_cast.py` ffmpeg, ses yardımcısı ve TV'yi sahte süreçlerle taklit eder; gerçek yakalamayı, gerçek TV'yi ve tarayıcıda MSE oynatmayı sınamaz. Yayın kullanıcının ekranını ağa açar, `--tv` ayrıca TV'de oynayanı keser; kullanıcı istemeden çalıştırma. Python dosyalarını `-I` ile çalıştırma, yerel modüller bulunamaz. Panelde yayın başlatmak ekranı yakalar; denemeyi yalnızca kullanıcı isterse yap.

## Mimari

- `cast.py`: yayın motoru. ffmpeg komutları, SSDP keşfi, `soap`, `WebCast` ve `TvCast`. TV yolunda her GET isteği kendi `sysaudio | ffmpeg` hattını başlatır; yeni istek gelince eski hat öldürülür (aynı anda tek yakalama). ffmpeg çıktısı `relay` ile tamponlanarak gönderilir; ağ takılınca ffmpeg ve yakalama beklemez.
- `web.spawn` / `web.stop_all`: iki yolun ortak `sysaudio | ffmpeg | caffeinate -di -w <ffmpeg>` hattı. caffeinate yakalama sürerken Mac'in ve ekranın uyumasını engeller, ffmpeg bitince kendisi çıkar.
- `mirror.py`: komut satırı. `panel.py` + `panel.html`: kontrol paneli; `Controller` aynı anda tek yayın tutar, başlat/durdur sırayla çalışır.
- `qrcode.swift`: paneldeki QR kodu üretir. `launcher.swift`: TV Cast.app'in kendisi; paneli alt süreç olarak başlatır, menü çubuğunda durur, panel kapanınca çıkar. Depo yolu Info.plist'teki `TVCastRepo` anahtarındadır. Kabuk betiği uygulama yapma: macOS onu takip edemiyor, ikinci açılışta "artık açık değil" hatası veriyor. Ekran Kaydı izni uygulamanın imzasına bağlı: ad-hoc imzada (`-`) her `make app` izni düşürüyor, Ayarlar'da anahtar açık görünse de panel "izin yok" diyor. Makefile bu yüzden anahtarlıktaki geliştirici sertifikasıyla imzalar (`SIGN=` ile değiştirilebilir); sertifika yoksa ad-hoc'a döner.
- `web.py` + `viewer.html`: tarayıcı yolu. `Hub` tek `Capture` hattını bütün izleyicilere dağıtır; `Hub.stop()` sonrası yeni yakalama açılmaz (kapanırken içeride kalan istek yakalamayı yeniden başlatıyordu); geride kalan izleyici kapatılır, sayfa yeniden bağlanır. Sayfa MSE / ManagedMediaSource kullanır. Sayfa canlı noktanın ~1,5 sn gerisinde oynatır (eskiden ~0,4 sn), geride kalınca atlamak yerine 1,1× hızla yetişir; `autoplay` bu yedeği bozar.
- Yalnızca standart kütüphane; Python 3.9 ile uyumlu kalmalı.
- `sysaudio.swift`: ScreenCaptureKit ile sistem sesini stdout'a f32le 48 kHz stereo yazar. `--start <CLOCK_UPTIME_RAW>` ile her örneği ScreenCaptureKit zaman damgasındaki yerine yazar: boşluk sessizlikle dolar, fazlası atılır; n. örnek tam start + n/48000 anıdır. Koparsa yeniden bağlanır. `--check` / `--request` Ekran Kaydı iznini sorar/ister; panel bunu kullanır. Panel `sysaudio` kaynağından eskiyse onu çalıştırmaz (eski sürüm bayrağı tanımaz, yakalamaya başlar) ve "make" uyarısı gösterir.
- `sysaudio`, `qrcode` ve `TV Cast.app` derlenmiş dosyalardır, git'e girmez.

## Korunacak kurallar

- Panel yalnızca 127.0.0.1'e bağlanır; Host ve Origin kontrolü ile POST'taki `X-TV-Cast: 1` başlığı başka sitelerin paneli kullanmasını engeller. Bunları gevşetme.
- Panel TV yayınını yalnızca son taramada bulunan cihazlara yapar; istekten gelen adrese doğrudan yayın yapma.
- Yayın sunucusu durdurulunca `server_close()` çağrılmalı, yoksa 8765 dolu kalır ve panel yeniden başlatamaz.
- Tarayıcı yayınında her yol rastgele kodla korunur; kod sabitlenmez, CORS açılmaz, yakalama izleyici yokken çalışmaz.
- İki yayında da tek arayüz adresine bağlan, `0.0.0.0` kullanma.
- Ses ve görüntü aynı saate (CLOCK_UPTIME_RAW) bağlıdır: `capture_start()` değeri hem `audio_cmd` hem ffmpeg `-itsoffset` için aynı olmalı. Sesin zamanını ffmpeg'in okuma anından alma (`-use_wallclock_as_timestamps` + `aresample=async`): ffmpeg sesi düzensiz okuyunca (ağ, yük) ses her 0,33 sn'de 0,16 sn kesiliyor ve perdesi düşüyordu; TV'de ve telefonda 1080p'de görüldü, gerçek yakalamayla ölçüldü. Örnek sayısıyla zamanlama telefonda, Mac tarayıcısında ve Samsung TV'de (TV Cast.app'ten, 1080p ve 720p) dinlenerek doğrulandı; ses-görüntü senkronu ölçülmedi.
- TV yayın sunucusu yalnızca TV'nin IP'sine ve `/screen.ts` yoluna yanıt verir. Yayın ekranın tamamını şifresiz taşır.
- `discover()` yalnızca yanıtı veren IP'deki adresleri kabul eder.
- Depoya IP, MAC, kullanıcı yolu, ekran kaydı veya log koyma.
- Durdurma `Stop` göndermeli ve `ffmpeg`/`sysaudio` süreci bırakmamalı.

## Denenmiş bilgiler (Vestel MB181X, yazılım 2.71.2.0)

- macOS Miracast desteklemez. TV'de AirPlay ve Chromecast bulunamadı.
- Açık portlar: 2870 (DLNA), 56789 (DIAL), 56790 (cihaz bilgisi), 12345 (Vewd). Bütün portların taraması sonuç vermedi.
- TV ağdan düşüp dönebiliyor. Wireless Display menüsü buna yol açıyor olabilir (doğrulanmadı).
- `SetAVTransportURI` ara sıra `501` döner; yeniden deneme bu yüzden var. `Play` yanıtı geç gelebilir; zaman aşımı yayını durdurmamalı.
- `PLAYING` tek başına kanıt değil: ses yardımcısı ölmüşken de geldi. Veri akışını (`netstat -anb -p tcp`) ve `sysaudio` sürecini de kontrol et.
- Yayın sürerken ikinci ekran/ses yakalama takıldı, o sırada yayının ses yakalaması da koptu. Test için paralel yakalama başlatma.
- avfoundation'da `nv12` takıldı, `bgr0` çalışıyor.
- Saat düzeltmesinden sonra DLNA yolu gerçek TV'de denenmedi (dosyada ses farkı 0,11 sn ölçüldü).
- Aşağıdaki gecikmeler ffmpeg'in eski açılış süresini de içerir.
- Panel bu Mac'te tarayıcıyla uçtan uca denendi (başlat, izleyici listesi, durdur, kapat). TV Cast.app'ten TV yayını Samsung UE43TU8000'de 1080p ve 720p ile denendi, ses temiz; Vestel'de denenmedi.
- `--quality low`, sabit hızlı akışla denenmedi. `480p` ve `360p` (2026-12): izleyici sayfası, ekran yakalamadan ffmpeg test deseniyle (`testsrc2`, aynı kodlayıcı ve bit hızları) Chrome tabanlı tarayıcıda oynatıldı; gerçek ekranla, telefonda ve TV'de denenmedi, bit hızları tahmindir. Ses yeniden bağlanması ayrıca denenmedi.
- Gerçek yayınla denenmedi (yalnızca testlerle): caffeinate, TV'de "yeni istek eskisini öldürür", panelde "Ayarları aç" düğmesi (`sysaudio --request`), izleyici sayfasının "Yayın bitti" iletisi.

### Gecikme

Yöntem: GET anından geçen süre eksi `GetPositionInfo` RelTime. Yaklaşıktır; aynı ayar 6,6–7,4 sn arasında oynadı, daha küçük farklara güvenme.

| Ayar | Gecikme |
|---|---|
| Sabit hız yok | 8,8–8,9 sn |
| Yalnızca mux gecikmesi 0 | 8,4 sn |
| Sabit 10 Mbit/s (şimdiki) | 6,6 sn, bir kez 7,4 |
| Ek olarak GOP 6 / 60 fps | 6,4 / 6,2 sn (oynama payında) |
| Sabit hız, sessiz yayın | 8,3 sn |
| Sabit 20 Mbit/s | 9,6 sn |
| Başta boş TS paketi | 6,6–8,6 sn, tutarsız |

Kalan gecikme büyük olasılıkla TV'nin tamponu. TV tarayıcısında `web.py` sayfası denenmedi; tarayıcı DIAL'de denenen adlarla uzaktan açılamadı.
