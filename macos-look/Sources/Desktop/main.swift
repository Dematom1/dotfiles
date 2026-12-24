import AppKit
import IOKit.ps
import Metal

// LookDesktop: the live Gate Room desktop, the unlock opening and the login opening.
// Started by a user LaunchAgent. Environment overrides exist for testing only:
//   LOOK_FORCE=battery,power,lowpower,pressure,locked   force pause reasons (power = ignore the battery)
//   LOOK_STATE_DIR=dir                            where the per-session marker lives
//   LOOK_FORCE_INTRO=1                            play the login opening regardless of marker
//   LOOK_NO_DESKTOP=1                             play only the opening, never start the desktop

func log(_ s: String) {
    FileHandle.standardError.write(Data("[look] \(s)\n".utf8))
}

final class ClickView: NSView {
    var onClick: (() -> Void)?
    override func mouseDown(with event: NSEvent) { onClick?() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}
final class IntroPanel: NSPanel {
    override var canBecomeKey: Bool { true }
}

final class Controller: NSObject {
    let cfg = LookConfig.load(from: .main)
    lazy var ch = Choreography(settings: cfg.settings)
    let env = ProcessInfo.processInfo.environment
    var state = DesktopState()
    var renderer: GateRenderer?
    var windows: [NSWindow] = []
    var layers: [CAMetalLayer] = []
    var timer: DispatchSourceTimer?
    var clockStart = CFAbsoluteTimeGetCurrent()
    var openStart: CFAbsoluteTime?
    var frames = 0
    var running: Bool { timer != nil }
    var pressureSource: DispatchSourceMemoryPressure?

    // Login opening
    var introPanels: [IntroPanel] = []
    var introLayers: [CAMetalLayer] = []
    var introTimer: DispatchSourceTimer?
    var introStart = CFAbsoluteTimeGetCurrent()
    var introActive: Bool { introTimer != nil }

    func start() {
        applyForced()
        screenSignature = signature()
        refreshPower()
        observe()
        if shouldPlayIntro() { startIntro() }
        update()
        let t = DispatchSource.makeTimerSource(queue: .main)
        t.schedule(deadline: .now() + 5, repeating: 5)
        t.setEventHandler { [weak self] in
            guard let s = self else { return }
            log("status occl=\(s.windows.map { $0.occlusionState.rawValue }) running=\(s.running) intro=\(s.introActive) reason=\(Policy.pauseReason(s.state) ?? "none") frames=\(s.frames)")
        }
        t.resume()
        statusTimer = t
    }
    var statusTimer: DispatchSourceTimer?

    func applyForced() {
        for f in (env["LOOK_FORCE"] ?? "").split(separator: ",") {
            switch f {
            case "battery": state.onBattery = true
            case "lowpower": state.lowPowerMode = true
            case "pressure": state.memoryPressure = true
            case "locked": state.locked = true
            default: break
            }
        }
    }
    var forced: Set<String> { Set((env["LOOK_FORCE"] ?? "").split(separator: ",").map(String.init)) }
    var forcedBattery: Bool { forced.contains("battery") }
    var forcedPower: Bool { forced.contains("power") }
    var screenSignature = ""
    func signature() -> String { NSScreen.screens.map { "\($0.frame)" }.joined(separator: "|") }

    func refreshPower() {
        if forcedPower { state.onBattery = false; state.lowPowerMode = false; return }
        if !forcedBattery {
            let info = IOPSCopyPowerSourcesInfo().takeRetainedValue()
            let type = IOPSGetProvidingPowerSourceType(info)?.takeUnretainedValue() as String?
            state.onBattery = (type == kIOPSBatteryPowerValue)
        }
        if !forced.contains("lowpower") {
            state.lowPowerMode = ProcessInfo.processInfo.isLowPowerModeEnabled
        }
    }

    func observe() {
        let dn = DistributedNotificationCenter.default()
        let on: (String, @escaping () -> Void) -> Void = { name, f in
            dn.addObserver(forName: NSNotification.Name(name), object: nil, queue: .main) { _ in f() }
        }
        on("com.apple.screenIsLocked") { [self] in state.locked = true; update() }
        on("com.apple.screenIsUnlocked") { [self] in
            if !forced.contains("locked") { state.locked = false }
            update()
        }
        on("com.apple.screensaver.didstart") { [self] in state.screenSaverRunning = true; update() }
        on("com.apple.screensaver.didstop") { [self] in state.screenSaverRunning = false; update() }
        let ws = NSWorkspace.shared.notificationCenter
        ws.addObserver(forName: NSWorkspace.screensDidSleepNotification, object: nil, queue: .main) { [self] _ in state.displayAsleep = true; update() }
        ws.addObserver(forName: NSWorkspace.screensDidWakeNotification, object: nil, queue: .main) { [self] _ in state.displayAsleep = false; update() }
        NotificationCenter.default.addObserver(forName: .NSProcessInfoPowerStateDidChange, object: nil, queue: .main) { [self] _ in refreshPower(); update() }
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [self] _ in
            // Fires at launch too; only a real change in the displays needs new windows.
            let sig = signature()
            if sig == screenSignature { return }
            screenSignature = sig
            if running { rebuildWindows() }
            if introActive { endIntro() }
        }
        let ctx = Unmanaged.passUnretained(self).toOpaque()
        if let src = IOPSNotificationCreateRunLoopSource({ c in
            let me = Unmanaged<Controller>.fromOpaque(c!).takeUnretainedValue()
            DispatchQueue.main.async { me.refreshPower(); me.update() }
        }, ctx)?.takeRetainedValue() {
            CFRunLoopAddSource(CFRunLoopGetMain(), src, .defaultMode)
        }
        let ps = DispatchSource.makeMemoryPressureSource(eventMask: [.normal, .warning, .critical], queue: .main)
        ps.setEventHandler { [self] in
            if !forced.contains("pressure") {
                state.memoryPressure = !ps.data.contains(.normal) || ps.data.contains(.warning) || ps.data.contains(.critical)
                if ps.data == .normal { state.memoryPressure = false }
            }
            update()
        }
        ps.resume()
        pressureSource = ps
    }

    // MARK: desktop

    func update() {
        if introActive { return }
        let reason = Policy.pauseReason(state)
        if reason == nil && !running {
            log("resume")
            startDesktop(bloom: true)
        } else if let r = reason, running {
            log("pause: \(r)")
            stopDesktop()
        }
    }

    func startDesktop(bloom: Bool) {
        if env["LOOK_NO_DESKTOP"] != nil { return }
        guard let r = GateRenderer(bundle: .main) else { log("no renderer"); return }
        renderer = r
        openStart = bloom ? CFAbsoluteTimeGetCurrent() : nil
        buildWindows()
        let t = DispatchSource.makeTimerSource(queue: .main)
        t.schedule(deadline: .now(), repeating: .milliseconds(50), leeway: .milliseconds(2))
        t.setEventHandler { [weak self] in self?.tick() }
        t.resume()
        timer = t
    }

    func stopDesktop() {
        timer?.cancel(); timer = nil
        windows.forEach { $0.orderOut(nil); $0.close() }
        windows.removeAll(); layers.removeAll()
        renderer = nil
    }

    func rebuildWindows() {
        windows.forEach { $0.orderOut(nil); $0.close() }
        windows.removeAll(); layers.removeAll()
        buildWindows()
    }

    func buildWindows() {
        guard let r = renderer else { return }
        for screen in NSScreen.screens {
            let w = NSWindow(contentRect: screen.frame, styleMask: .borderless, backing: .buffered, defer: false, screen: screen)
            w.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopWindow)) + 1)
            w.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
            w.isOpaque = true; w.hasShadow = false; w.ignoresMouseEvents = true
            w.backgroundColor = .black
            w.isReleasedWhenClosed = false
            let scale = screen.backingScaleFactor
            let layer = makeMetalLayer(device: r.device, scale: scale)
            // Half resolution: the layer stretches the smaller drawable over the window.
            layer.drawableSize = CGSize(width: screen.frame.width * scale / 2, height: screen.frame.height * scale / 2)
            layer.frame = CGRect(origin: .zero, size: screen.frame.size)
            let v = NSView(frame: CGRect(origin: .zero, size: screen.frame.size))
            v.wantsLayer = true
            v.layer = layer
            w.contentView = v
            w.orderFrontRegardless()
            windows.append(w); layers.append(layer)
        }
    }

    func tick() {
        guard let r = renderer else { return }
        let now = CFAbsoluteTimeGetCurrent()
        let t = (now - clockStart) * cfg.settings.speed_x
        for (i, layer) in layers.enumerated() where i < windows.count {
            if !windows[i].occlusionState.contains(.visible) { continue }
            let size = (Double(layer.drawableSize.width), Double(layer.drawableSize.height))
            var u: Uniforms
            if let s = openStart {
                let b = (now - s) / max(cfg.settings.unlockOpen_s, 0.1)
                if b >= 1 { openStart = nil; u = ch.open(size: size, time: t) }
                else { u = ch.opening(size: size, time: t, progress: b) }
            } else { u = ch.open(size: size, time: t) }
            r.draw(u, to: layer)
            frames += 1
        }
    }

    // MARK: login opening

    func sessionIdentity() -> String {
        if let app = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.loginwindow").first {
            return "\(app.processIdentifier)-\(Int(app.launchDate?.timeIntervalSince1970 ?? 0))"
        }
        let p = Process(); p.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        p.arguments = ["-u", "\(getuid())", "-x", "loginwindow"]
        let pipe = Pipe(); p.standardOutput = pipe
        try? p.run(); p.waitUntilExit()
        let out = String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
        return out.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    func markerURL() -> URL {
        let dir = env["LOOK_STATE_DIR"].map { URL(fileURLWithPath: $0) }
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/MacOSLook")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("session-marker")
    }

    func shouldPlayIntro() -> Bool {
        if NSWorkspace.shared.accessibilityDisplayShouldReduceMotion { log("opening skipped: reduce motion"); return false }
        if state.locked { return false }
        let id = sessionIdentity()
        let url = markerURL()
        let stored = try? String(contentsOf: url, encoding: .utf8)
        let play = env["LOOK_FORCE_INTRO"] != nil || SessionMarker.shouldPlayOpening(current: id, stored: stored)
        if !play { log("opening skipped: already played this session") }
        try? id.write(to: url, atomically: true, encoding: .utf8)
        return play
    }

    func startIntro() {
        guard let r = GateRenderer(bundle: .main) else { return }
        renderer = r
        introStart = CFAbsoluteTimeGetCurrent()
        clockStart = introStart
        for screen in NSScreen.screens {
            let p = IntroPanel(contentRect: screen.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false, screen: screen)
            p.level = .screenSaver
            p.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
            p.isOpaque = true; p.hasShadow = false; p.hidesOnDeactivate = false
            p.backgroundColor = .black
            p.isReleasedWhenClosed = false
            let layer = makeMetalLayer(device: r.device, scale: 1)
            layer.drawableSize = CGSize(width: screen.frame.width, height: screen.frame.height)
            layer.frame = CGRect(origin: .zero, size: screen.frame.size)
            let v = ClickView(frame: CGRect(origin: .zero, size: screen.frame.size))
            v.wantsLayer = true; v.layer = layer
            v.onClick = { [weak self] in self?.endIntro() }
            p.contentView = v
            p.orderFrontRegardless()
            introPanels.append(p); introLayers.append(layer)
        }
        let t = DispatchSource.makeTimerSource(queue: .main)
        t.schedule(deadline: .now(), repeating: .milliseconds(33), leeway: .milliseconds(2))
        t.setEventHandler { [weak self] in self?.introTick() }
        t.resume()
        introTimer = t
        log("opening start")
    }

    func introTick() {
        guard let r = renderer else { return }
        let now = CFAbsoluteTimeGetCurrent()
        let e = now - introStart
        let total = cfg.settings.opening_s
        if e >= total { endIntro(); return }
        let alpha = min(1, (total - e) / 0.4)
        for (i, layer) in introLayers.enumerated() {
            introPanels[i].alphaValue = CGFloat(alpha)
            let size = (Double(layer.drawableSize.width), Double(layer.drawableSize.height))
            r.draw(ch.intro(size: size, time: e * cfg.settings.speed_x, progress: e / total), to: layer)
        }
    }

    func endIntro() {
        guard introActive else { return }
        introTimer?.cancel(); introTimer = nil
        introPanels.forEach { $0.orderOut(nil); $0.contentView = nil; $0.close() }
        introPanels.removeAll(); introLayers.removeAll()
        renderer = nil
        log("opening end")
        update()
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let controller = Controller()
DispatchQueue.main.async { controller.start() }
signal(SIGTERM) { _ in exit(0) }
app.run()
