// TV Cast.app: paneli başlatır, menü çubuğunda durur, panel kapanınca çıkar.
import AppKit

let panelURL = URL(string: "http://127.0.0.1:8764/")!

final class App: NSObject, NSApplicationDelegate {
    var panel: Process?
    var item: NSStatusItem!

    func applicationDidFinishLaunching(_ note: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.image = NSImage(systemSymbolName: "tv", accessibilityDescription: "TV Cast")
        let menu = NSMenu()
        menu.addItem(withTitle: "Paneli aç", action: #selector(openPanel), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "TV Cast'i kapat", action: #selector(quit), keyEquivalent: "q").target = self
        item.menu = menu
        startPanel()
    }

    func startPanel() {
        guard let repo = Bundle.main.object(forInfoDictionaryKey: "TVCastRepo") as? String else {
            return fail("Uygulama eksik oluşturulmuş. Depo klasöründe: make app")
        }
        let logURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/TV Cast.log")
        if !FileManager.default.fileExists(atPath: logURL.path) {
            FileManager.default.createFile(atPath: logURL.path, contents: nil)
        }
        let log = try? FileHandle(forWritingTo: logURL)
        log?.seekToEndOfFile()

        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = ["panel.py"]  // paneli tarayıcıda kendisi açar; zaten açıksa yalnızca gösterir
        p.currentDirectoryURL = URL(fileURLWithPath: repo)
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"  // Finder'dan açılınca ffmpeg yolu yok
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        p.standardOutput = log
        p.standardError = log
        p.terminationHandler = { _ in DispatchQueue.main.async { NSApp.terminate(nil) } }
        do {
            try p.run()
            panel = p
        } catch {
            fail("Panel başlatılamadı: \(error.localizedDescription)\nDepo klasörü: \(repo)")
        }
    }

    func fail(_ text: String) {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "TV Cast açılamadı"
        alert.informativeText = text
        alert.runModal()
        NSApp.terminate(nil)
    }

    @objc func openPanel() { NSWorkspace.shared.open(panelURL) }

    @objc func quit() {
        if let p = panel, p.isRunning { p.terminate() } else { NSApp.terminate(nil) }  // panel yayını durdurup çıkar
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        openPanel()
        return false
    }

    func applicationWillTerminate(_ note: Notification) {
        guard let p = panel, p.isRunning else { return }
        p.terminate()
        let deadline = Date().addingTimeInterval(20)  // TV'ye Stop göndermesi sürebilir
        while p.isRunning && Date() < deadline { usleep(100_000) }
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
