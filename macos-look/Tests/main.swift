import Foundation

// Intent sources: SCR-273 / SCR-291 approved specs (pause rules, saver timing, opening, continuity).
var failures = 0
func check(_ ok: Bool, _ name: String) {
    if ok { print("ok   \(name)") } else { print("FAIL \(name)"); failures += 1 }
}
func litSum(_ u: Uniforms) -> Float { u.lit.0 + u.lit.1 + u.lit.2 + u.lit.3 + u.lit.4 + u.lit.5 + u.lit.6 + u.lit.7 + u.lit.8 }

let s = LookSettings()          // the card's answers are the defaults
let ch = Choreography(settings: s)
let sz = (3456.0, 2234.0)

// Settings: the approved values.
check(s.symbols == 7 && s.saverFade_s == 90 && s.unlockOpen_s == 1.5 && s.opening_s == 6 && s.brightness_pct == 80 && s.detail_pct == 70, "defaults equal the approved look_settings")
let partial = try! JSONDecoder().decode(LookSettings.self, from: Data("{\"symbols\": 12}".utf8))
check(partial.symbols == 9 && partial.opening_s == 6, "symbols clamp to the nine clamps and missing keys keep defaults")

// Still: seven symbols lit, no pool.
let still = ch.still(size: sz)
check(litSum(still) == 7 && still.pool == 0, "still has all 7 symbols lit and no pool")
check(litSum(ch.still(size: sz)) == litSum(Choreography(settings: { var x = LookSettings(); x.symbols = 9; return x }()).still(size: sz)) - 2, "symbols setting changes the lit count")

// Continuity: no jump between states.
let open = ch.open(size: sz, time: 5)
let o0 = ch.opening(size: sz, time: 0, progress: 0)
check(o0.pool == 0 && o0.light == still.light && o0.burst == 0, "opening starts from the still's light and no pool")
let o1 = ch.opening(size: sz, time: 5, progress: 1)
check(o1.pool == open.pool && o1.energy == 0 && o1.light == open.light, "opening ends on the open state")
let i0 = ch.intro(size: sz, time: 0, progress: 0)
check(litSum(i0) == 7 && i0.pool == 0 && i0.spin == 0 && i0.light == still.light, "login opening's first frame equals the still")
let i1 = ch.intro(size: sz, time: 5, progress: 1)
check(i1.pool == 1 && i1.burst == 1 && litSum(i1) == 7, "login opening ends on the open desktop")
let s0 = ch.sleep(size: sz, time: 5, progress: 0)
check(s0.pool == 1 && s0.light == 1 && litSum(s0) == 7, "saver close begins from the open state")
let s1 = ch.sleep(size: sz, time: 5, progress: 1)
check(s1.fade == 1, "saver close ends fully black")
let sEnd = ch.sleep(size: sz, time: 5, progress: 4.6 / 6 - 0.0001)
check(litSum(sEnd) > 6.99 && sEnd.pool == 0, "last symbol locks just before the close")
let turns = Double(sEnd.spin) / (2 * .pi)
check(abs(turns - turns.rounded()) < 0.01, "dial finishes on a whole turn so the still follows without a jump")
var prev: Float = -1; var mono = true
for k in 0...60 { let u = ch.sleep(size: sz, time: 0, progress: Double(k) / 60); if u.fade < prev { mono = false }; prev = u.fade }
check(mono, "fade never goes backwards")
// Symbols are spread evenly: the count steps by one per 1/7 of the dial.
let c1 = ch.dial(1.0 / 7 * 0.99).count, c2 = ch.dial(3.0 / 7 * 0.99).count
check(c1 < 1 && c2 > 2 && c2 < 3.001, "symbols lock one per equal share of the dial")

// Pause policy: the five cases of the spec, each alone, then running.
var d = DesktopState()
check(Policy.pauseReason(d) == nil, "runs on power with nothing else")
d.onBattery = true; check(Policy.pauseReason(d) == "battery", "pauses on battery"); d = DesktopState()
d.lowPowerMode = true; check(Policy.pauseReason(d) == "low-power-mode", "pauses in Low Power Mode"); d = DesktopState()
d.memoryPressure = true; check(Policy.pauseReason(d) == "memory-pressure", "pauses under memory pressure"); d = DesktopState()
d.locked = true; check(Policy.pauseReason(d) == "locked", "pauses while locked"); d = DesktopState()
d.screenSaverRunning = true; check(Policy.pauseReason(d) == "screensaver", "pauses while the saver runs"); d = DesktopState()
d.displayAsleep = true; check(Policy.pauseReason(d) == "display-asleep", "pauses while the display is asleep"); d = DesktopState()

// Saver timing: reaches black exactly when the display turns off.
check(SaverTiming.fadeStart(displaySleep_s: 7200, idleElapsed_s: 1200, fade_s: 90, testOverride: nil) == 7200 - 1200 - 90, "fade starts saverFade_s before display off, counting from the last input")
check(SaverTiming.fadeStart(displaySleep_s: 0, idleElapsed_s: 1200, fade_s: 90, testOverride: nil) == nil, "no fade when the display never turns off")
check(SaverTiming.fadeStart(displaySleep_s: 1000, idleElapsed_s: 1200, fade_s: 90, testOverride: nil) == nil, "no fade when display off comes before the saver")
check(SaverTiming.closeDuration(displaySleep_s: 1250, idleElapsed_s: 1200, fade_s: 90, testOverride: nil) == 50, "the close is capped to the 50 s left before display off")
check(SaverTiming.closeDuration(displaySleep_s: 7200, idleElapsed_s: 1200, fade_s: 90, testOverride: nil) == 90, "the close keeps the configured time when enough remains")
check(SaverTiming.fadeStart(displaySleep_s: 1250, idleElapsed_s: 1200, fade_s: 90, testOverride: nil) == 0, "fade starts at once when less than saverFade_s remains")

// Per-session marker.
check(SessionMarker.shouldPlayOpening(current: "422-1", stored: nil), "opening plays on first launch in a session")
check(!SessionMarker.shouldPlayOpening(current: "422-1", stored: "422-1"), "opening skips on a relaunch in the same session")
check(SessionMarker.shouldPlayOpening(current: "977-2", stored: "422-1"), "opening plays again after a new login")

print(failures == 0 ? "all passed" : "\(failures) failed")
exit(failures == 0 ? 0 : 1)
