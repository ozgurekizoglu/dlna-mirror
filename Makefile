APP = TV Cast.app
# Ekran Kaydı izni imzaya bağlıdır. Ad-hoc imza (-) her derlemede değişir ve izin kaybolur;
# anahtarlıkta geliştirici sertifikası varsa onunla imzalanır, izin derlemeler arasında kalır.
SIGN ?= $(or $(shell security find-identity -v -p codesigning 2>/dev/null | awk -F'"' '/Apple Development|Developer ID Application/ {print $$2; exit}'),-)

all: sysaudio qrcode

sysaudio: sysaudio.swift
	swiftc -O $< -o $@

qrcode: qrcode.swift
	swiftc -O $< -o $@

# Depo klasörünün yolu uygulamaya yazılır; depoyu taşırsan yeniden oluştur.
app: all launcher.swift
	rm -rf "$(APP)"
	mkdir -p "$(APP)/Contents/MacOS"
	swiftc -O launcher.swift -o "$(APP)/Contents/MacOS/tv-cast"
	printf '%s\n' '<?xml version="1.0" encoding="UTF-8"?>' \
	  '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">' \
	  '<plist version="1.0"><dict>' \
	  '<key>CFBundleName</key><string>TV Cast</string>' \
	  '<key>CFBundleIdentifier</key><string>local.tvcast.panel</string>' \
	  '<key>CFBundleExecutable</key><string>tv-cast</string>' \
	  '<key>CFBundlePackageType</key><string>APPL</string>' \
	  '<key>CFBundleVersion</key><string>2</string>' \
	  '<key>LSMinimumSystemVersion</key><string>13.0</string>' \
	  '<key>LSUIElement</key><true/>' \
	  '<key>NSScreenCaptureUsageDescription</key><string>Ekranını aynı ağdaki cihazlara yayınlamak için.</string>' \
	  '<key>TVCastRepo</key><string></string>' \
	  '</dict></plist>' > "$(APP)/Contents/Info.plist"
	plutil -replace TVCastRepo -string "$(CURDIR)" "$(APP)/Contents/Info.plist"
	codesign --force --sign "$(SIGN)" "$(APP)"

.PHONY: all app clean
clean:
	rm -rf sysaudio qrcode "$(APP)"
