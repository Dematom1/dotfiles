import ScreenSaver
import Metal
import IOKit.ps

/// The Gate Room saver. It shows the open state, then in the last saverFade_s before the display turns off
/// shuts the pool, locks the symbols and closes to black. It quits the host on com.apple.screensaver.willstop
/// so the legacy screen saver process does not linger.
@objc(GateSaverView)
final class GateSaverView: ScreenSaverView {
    private var renderer: GateRenderer?
    private var metalLayer: CAMetalLayer?
    private var cfg = LookConfig()
    private var ch = Choreography(settings: LookSettings())
    private var startTime = CFAbsoluteTimeGetCurrent()
    private var fadeStart: Double?
    private var stopObserver: NSObjectProtocol?

    override init?(frame: NSRect, isPreview: Bool) {
        super.init(frame: frame, isPreview: isPreview)
        setUp()
    }
    required init?(coder: NSCoder) {
        super.init(coder: coder)
        setUp()
    }

    private func setUp() {
        let bundle = Bundle(for: GateSaverView.self)
        cfg = LookConfig.load(from: bundle)
        ch = Choreography(settings: cfg.settings)
        animationTimeInterval = 1.0 / 20.0
        wantsLayer = true
        guard let r = GateRenderer(bundle: bundle) else { return }
        renderer = r
        let layer = makeMetalLayer(device: r.device, scale: 1)
        layer.frame = bounds
        layer.autoresizingMask = [.layerWidthSizable, .layerHeightSizable]
        self.layer = layer
        metalLayer = layer
        stopObserver = DistributedNotificationCenter.default().addObserver(
            forName: NSNotification.Name("com.apple.screensaver.willstop"), object: nil, queue: .main) { _ in
            // Hosted in legacyScreenSaver, which macOS leaves running after the saver stops.
            exit(0)
        }
    }

    private func displaySleep() -> Double {
        let info = IOPSCopyPowerSourcesInfo().takeRetainedValue()
        let type = IOPSGetProvidingPowerSourceType(info)?.takeUnretainedValue() as String?
        return type == kIOPSBatteryPowerValue ? cfg.displaySleepBattery_s : cfg.displaySleepAC_s
    }

    override func startAnimation() {
        super.startAnimation()
        startTime = CFAbsoluteTimeGetCurrent()
        fadeStart = SaverTiming.fadeStart(displaySleep_s: displaySleep(), saverIdle_s: cfg.saverIdle_s,
                                          fade_s: cfg.settings.saverFade_s, testOverride: cfg.testFadeStart_s)
    }

    override func animateOneFrame() {
        guard let r = renderer, let layer = metalLayer else { return }
        let scale = window?.backingScaleFactor ?? 2
        let size = CGSize(width: max(2, bounds.width * scale / 2), height: max(2, bounds.height * scale / 2))
        if layer.drawableSize != size { layer.drawableSize = size }
        let e = CFAbsoluteTimeGetCurrent() - startTime
        let t = e * cfg.settings.speed_x
        let sz = (Double(size.width), Double(size.height))
        var u: Uniforms
        if let fs = fadeStart, e >= fs {
            let p = min(1, (e - fs) / max(cfg.settings.saverFade_s, 1))
            u = ch.sleep(size: sz, time: t, progress: p)
        } else {
            u = ch.open(size: sz, time: t)
        }
        r.draw(u, to: layer)
    }

    override var hasConfigureSheet: Bool { false }
    override var configureSheet: NSWindow? { nil }
}
