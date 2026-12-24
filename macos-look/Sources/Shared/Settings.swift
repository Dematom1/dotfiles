import Foundation

/// The staged look settings (settings.json). Missing keys keep the defaults chosen on the plan card.
struct LookSettings: Codable {
    var hueShift_deg: Double = 0
    var speed_x: Double = 1
    var detail_pct: Double = 70
    var brightness_pct: Double = 80
    var symbols: Int = 7
    var saverFade_s: Double = 90
    var unlockOpen_s: Double = 1.5
    var opening_s: Double = 6

    init() {}
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Key.self)
        let d = LookSettings()
        hueShift_deg = try c.decodeIfPresent(Double.self, forKey: .hueShift_deg) ?? d.hueShift_deg
        speed_x = try c.decodeIfPresent(Double.self, forKey: .speed_x) ?? d.speed_x
        detail_pct = try c.decodeIfPresent(Double.self, forKey: .detail_pct) ?? d.detail_pct
        brightness_pct = try c.decodeIfPresent(Double.self, forKey: .brightness_pct) ?? d.brightness_pct
        symbols = try c.decodeIfPresent(Int.self, forKey: .symbols) ?? d.symbols
        saverFade_s = try c.decodeIfPresent(Double.self, forKey: .saverFade_s) ?? d.saverFade_s
        unlockOpen_s = try c.decodeIfPresent(Double.self, forKey: .unlockOpen_s) ?? d.unlockOpen_s
        opening_s = try c.decodeIfPresent(Double.self, forKey: .opening_s) ?? d.opening_s
        symbols = min(9, max(1, symbols))
    }
    enum Key: String, CodingKey {
        case hueShift_deg, speed_x, detail_pct, brightness_pct, symbols, saverFade_s, unlockOpen_s, opening_s
    }
}

/// Install-time data the saver cannot read from the system itself, written next to settings.json.
struct LookConfig: Codable {
    var settings = LookSettings()
    var displaySleepAC_s: Double = 0       // 0 = never
    var displaySleepBattery_s: Double = 0
    var saverIdle_s: Double = 1200
    /// Test hook: begin the saver's close this many seconds after it starts.
    var testFadeStart_s: Double? = nil

    static func load(from bundle: Bundle) -> LookConfig {
        var cfg = LookConfig()
        if let url = bundle.url(forResource: "settings", withExtension: "json"),
           let data = try? Data(contentsOf: url),
           let s = try? JSONDecoder().decode(LookSettings.self, from: data) { cfg.settings = s }
        if let url = bundle.url(forResource: "timing", withExtension: "json"),
           let data = try? Data(contentsOf: url),
           let t = try? JSONDecoder().decode(Timing.self, from: data) {
            cfg.displaySleepAC_s = t.displaySleepAC_s
            cfg.displaySleepBattery_s = t.displaySleepBattery_s
            cfg.saverIdle_s = t.saverIdle_s
            cfg.testFadeStart_s = t.testFadeStart_s
        }
        return cfg
    }
    struct Timing: Codable {
        var displaySleepAC_s: Double
        var displaySleepBattery_s: Double
        var saverIdle_s: Double
        var testFadeStart_s: Double?
    }
}
