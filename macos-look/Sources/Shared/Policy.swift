import Foundation

/// When the live desktop may draw. Every reason is a separate flag so the log names what paused it.
struct DesktopState: Equatable {
    var onBattery = false
    var lowPowerMode = false
    var memoryPressure = false
    var locked = false
    var displayAsleep = false
    var screenSaverRunning = false
}

enum Policy {
    /// Returns nil to run, or the reason it is paused.
    static func pauseReason(_ s: DesktopState) -> String? {
        if s.locked { return "locked" }
        if s.screenSaverRunning { return "screensaver" }
        if s.displayAsleep { return "display-asleep" }
        if s.onBattery { return "battery" }
        if s.lowPowerMode { return "low-power-mode" }
        if s.memoryPressure { return "memory-pressure" }
        return nil
    }
}

/// When the saver starts closing to black so it reaches black as the display turns off.
enum SaverTiming {
    /// Seconds after the saver starts at which the close begins, or nil when the display never turns off
    /// (or already would have) so the saver just shows the open state. The display turns off a fixed time
    /// after the last input, so `idleElapsed_s` (time since the last input when the saver started) is
    /// right whether the saver began on idle or from a hot corner.
    static func fadeStart(displaySleep_s: Double, idleElapsed_s: Double, fade_s: Double, testOverride: Double?) -> Double? {
        if let o = testOverride { return o }
        if displaySleep_s <= 0 { return nil }
        let runs = displaySleep_s - idleElapsed_s
        if runs <= 0 { return nil }
        return max(0, runs - fade_s)
    }

    /// How long the close takes: the configured time, or the time left before the display turns off when less
    /// remains, so it still reaches black in time.
    static func closeDuration(displaySleep_s: Double, idleElapsed_s: Double, fade_s: Double, testOverride: Double?) -> Double {
        if testOverride != nil || displaySleep_s <= 0 { return max(fade_s, 1) }
        return max(1, min(fade_s, displaySleep_s - idleElapsed_s))
    }
}

/// A login session is identified by the loginwindow process serving it; a new login starts a new one.
enum SessionMarker {
    static func shouldPlayOpening(current: String, stored: String?) -> Bool { stored != current }
}
