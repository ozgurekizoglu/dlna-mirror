# dlna-mirror

Mac ekranını ve sistem sesini DLNA ile televizyona canlı gönderir. Kullanıcıyla Türkçe konuş; README, yorumlar, çıktı ve commit mesajları Türkçe.

## Komutlar

```bash
make                           # sysaudio'yu derler
python3 mirror.py --list       # TV'yi bulur; yayın başlatmaz
python3 mirror.py              # yayını başlatır, Ctrl-C ile durur
pkill -TERM -f mirror.py       # arka plandaki yayını durdurur
python3 -I -m py_compile mirror.py
```

Otomatik test yok. `mirror.py` gerçek TV'de kullanıcının ekranını gösterir ve oynayanı keser; kullanıcı istemeden çalıştırma.

## Mimari

- `mirror.py`: SSDP ile TV'yi bulur, HTTP sunucusunu açar, AVTransport komutlarını gönderir. Her GET isteği kendi `sysaudio | ffmpeg` hattını başlatır. Yalnızca standart kütüphane; Python 3.9 ile uyumlu kalmalı.
- `sysaudio.swift`: ScreenCaptureKit ile sistem sesini stdout'a f32le 48 kHz stereo yazar. Koparsa yeniden bağlanır, boşluğu sessizlikle doldurur.
- `sysaudio` derlenmiş dosyadır, git'e girmez.

## Korunacak kurallar

- Yayın sunucusu yalnızca TV'nin IP'sine ve `/screen.ts` yoluna yanıt verir; `0.0.0.0` değil, TV'ye giden arayüzün adresine bağlanır. Yayın ekranın tamamını şifresiz taşır.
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
- `--quality low`, sabit hızlı akışla denenmedi. Ses yeniden bağlanması ayrıca denenmedi.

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

Kalan gecikme büyük olasılıkla TV'nin tamponu. Denenmemiş fikir: TV tarayıcısında açılan bir sayfadan yayın; tarayıcı DIAL'de denenen adlarla uzaktan açılamadı.
