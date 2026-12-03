// Sistem sesini stdout'a f32le 48 kHz stereo olarak yazar.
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
// Kopma suresini sessizlikle doldurur ki ses goruntuden one kaymasin.
var last: Date?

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
            if let l = last {
                let gap = Date().timeIntervalSince(l) - Double(n) / 48000
                if gap > 0.5 { put([Float](repeating: 0, count: Int(gap * 48000) * 2)) }
            }
            put(out)
            last = Date()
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
