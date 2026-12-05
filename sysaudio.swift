// Sistem sesini stdout'a f32le 48 kHz stereo olarak yazar.
// --start <sn>: örnekler bu andan (CLOCK_UPTIME_RAW) başlayarak yakalandıkları yere yazılır; boşluk
// sessizlikle dolar, çakışan örnek atılır. Böylece n. örneğin zamanı tam start + n/48000 olur ve ffmpeg
// okuma anına bakmadan sesi görüntüye bağlayabilir. Verilmezse ilk ses parçasından başlar.
// --check: Ekran Kaydı izni varsa 0, yoksa 1 ile çıkar; yakalama yapmaz.
// --request: izni ister (macOS soruyu gösterir, uygulamayı ayar listesine ekler) ve --check gibi çıkar.
import AVFoundation
import CoreGraphics
import ScreenCaptureKit

switch CommandLine.arguments.dropFirst().first {
case "--check": exit(CGPreflightScreenCaptureAccess() ? 0 : 1)
case "--request": exit(CGRequestScreenCaptureAccess() ? 0 : 1)
default: break
}

func put(_ out: [Float]) {
    out.withUnsafeBytes { raw in
        var off = 0
        while off < raw.count {
            let w = write(1, raw.baseAddress! + off, raw.count - off)
            if w <= 0 { exit(0) }
            off += w
        }
    }
}
let rate = 48000.0
var start: Double? = CommandLine.arguments.firstIndex(of: "--start").flatMap {
    $0 + 1 < CommandLine.arguments.count ? Double(CommandLine.arguments[$0 + 1]) : nil }
var written = 0  // start'tan beri yazılan örnek (kare) sayısı
let slack = 960  // 20 ms: saat oynamasına her seferinde dokunma

final class Out: NSObject, SCStreamOutput, SCStreamDelegate {
    func stream(_ s: SCStream, didOutputSampleBuffer b: CMSampleBuffer, of t: SCStreamOutputType) {
        guard t == .audio, b.isValid else { return }
        try? b.withAudioBufferList { list, _ in
            let n = Int(b.numSamples)
            var out = [Float](repeating: 0, count: n * 2)
            for ch in 0..<2 {
                if list.count == 1, list[0].mNumberChannels == 2 {
                    let p = list[0].mData!.assumingMemoryBound(to: Float.self)
                    for i in 0..<n { out[i * 2 + ch] = p[i * 2 + ch] }
                } else {
                    let p = list[min(ch, list.count - 1)].mData!.assumingMemoryBound(to: Float.self)
                    for i in 0..<n { out[i * 2 + ch] = p[i] }
                }
            }
            // Ses parçasının zamanı sistem saatindedir (mach_absolute_time = CLOCK_UPTIME_RAW).
            let pts = b.presentationTimeStamp.seconds
            if start == nil { start = pts }
            let behind = Int(((pts - start!) * rate).rounded()) - written
            var skip = 0
            if behind > slack {  // yakalama koptu veya geç başladı: aradaki süre sessiz
                var left = behind
                while left > 0 {
                    let k = min(left, 4800)
                    put([Float](repeating: 0, count: k * 2))
                    left -= k
                }
                written += behind
            } else if behind < -slack {  // fazla örnek: zamanı geçmiş kısmı at
                skip = min(n, -behind)
            }
            if skip < n {
                put(Array(out[(skip * 2)...]))
                written += n - skip
            }
        }
    }
    func stream(_ s: SCStream, didStopWithError e: Error) { fputs("ses koptu, yeniden baslatiliyor: \(e)\n", stderr); Task { await start() } }
}
signal(SIGPIPE, SIG_IGN)
let out = Out()
var stream: SCStream?
func start() async {
    for _ in 0..<30 {
        do {
            let d = try await SCShareableContent.current.displays[0]
            let c = SCStreamConfiguration()
            c.capturesAudio = true; c.sampleRate = 48000; c.channelCount = 2
            c.width = 2; c.height = 2; c.minimumFrameInterval = CMTime(value: 1, timescale: 1)
            let s = SCStream(filter: SCContentFilter(display: d, excludingWindows: []), configuration: c, delegate: out)
            try s.addStreamOutput(out, type: .audio, sampleHandlerQueue: q)
            try await s.startCapture()
            stream = s
            return
        } catch {
            fputs("ses hatasi: \(error)\n", stderr)
            try? await Task.sleep(nanoseconds: 1_000_000_000)
        }
    }
    exit(1)
}
let q = DispatchQueue(label: "a")
Task { await start() }
dispatchMain()
