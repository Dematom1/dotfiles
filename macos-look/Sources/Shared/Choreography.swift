import Foundation

/// What to draw, as numbers for the shader. All art is original; the timelines follow the approved plan.
struct Uniforms {
    var resX: Float = 0, resY: Float = 0
    var time: Float = 0
    var hue: Float = 0
    var detail: Float = 0.7
    var brightness: Float = 0.8
    var pool: Float = 0
    var energy: Float = 0
    var light: Float = 0
    var spin: Float = 0
    var burst: Float = 1
    var fade: Float = 0
    var lit: (Float, Float, Float, Float, Float, Float, Float, Float, Float) = (0, 0, 0, 0, 0, 0, 0, 0, 0)
}

struct Choreography {
    let settings: LookSettings
    static let stillLight: Float = 0.12

    private static func clamp(_ x: Double, _ a: Double = 0, _ b: Double = 1) -> Double { max(a, min(b, x)) }
    static func ease(_ x: Double) -> Double {
        let x = clamp(x)
        return x < 0.5 ? 2 * x * x : 1 - pow(-2 * x + 2, 2) / 2
    }
    static func seg(_ p: Double, _ a: Double, _ b: Double) -> Double { clamp((p - a) / (b - a)) }

    /// Clamp order the lights come on in; 9 clamps, `symbols` of them lock.
    static func litOrder(_ n: Int) -> [Int] {
        var o = [1, 2, 3, 6, 7, 8]
        if n >= 8 { o.append(4) }
        if n >= 9 { o.append(5) }
        o.append(0)
        return o
    }
    static func litArray(symbols n: Int, count: Double) -> [Float] {
        var a = [Float](repeating: 0, count: 9)
        let o = litOrder(n)
        for (i, k) in o.enumerated() where i < n {
            let c = Double(i)
            a[k] = Float(count >= c + 1 ? 1 : (count >= c ? ease(count - c) : 0))
        }
        return a
    }

    /// Spin angle at the start of each of the n symbol steps, scaled so the last one lands on a whole turn.
    private func spins() -> [Double] {
        var s = [0.0], acc = 0.0, state: UInt64 = 5
        func next() -> Double { state = state &* 6364136223846793005 &+ 1442695040888963407; return Double(state >> 33) / Double(1 << 31) }
        let n = settings.symbols
        for i in 0..<n {
            acc += (i % 2 == 1 ? -1 : 1) * (1.2 + next() * 2.2)
            s.append(acc)
        }
        var turns = (acc / (2 * .pi)).rounded()
        if turns == 0 { turns = acc < 0 ? -1 : 1 }
        let k = turns * 2 * .pi / acc
        return s.map { $0 * k }
    }
    /// u 0...1 through the dial of n symbols: spin angle and lit count.
    func dial(_ u: Double) -> (spin: Double, count: Double) {
        let n = settings.symbols
        let u = Choreography.clamp(u)
        var i = min(n - 1, Int(floor(u * Double(n))))
        var f = u * Double(n) - Double(i)
        if u >= 1 { i = n - 1; f = 1 }
        let sp = spins()
        let spin = sp[i] + (sp[i + 1] - sp[i]) * Choreography.ease(f / 0.7)
        let cnt = Double(i) + (f > 0.72 ? Choreography.ease((f - 0.72) / 0.28) : 0)
        return (spin, cnt)
    }

    private func base(_ size: (Double, Double), _ t: Double) -> Uniforms {
        var u = Uniforms()
        u.resX = Float(size.0); u.resY = Float(size.1)
        u.time = Float(t)
        u.hue = Float(settings.hueShift_deg * .pi / 180)
        u.detail = Float(settings.detail_pct / 100)
        u.brightness = Float(settings.brightness_pct / 100)
        return u
    }
    private func setLit(_ u: inout Uniforms, _ a: [Float]) {
        u.lit = (a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], a[8])
    }

    /// Waiting: every symbol lit, no pool. The wallpaper, lock screen and FileVault screen show this.
    func still(size: (Double, Double)) -> Uniforms {
        var u = base(size, 0)
        u.light = Choreography.stillLight
        setLit(&u, Choreography.litArray(symbols: settings.symbols, count: Double(settings.symbols)))
        return u
    }
    /// Open: pool rippling. Desktop and the saver before its close.
    func open(size: (Double, Double), time t: Double) -> Uniforms {
        var u = base(size, t)
        u.light = 1; u.pool = 1
        setLit(&u, Choreography.litArray(symbols: settings.symbols, count: Double(settings.symbols)))
        return u
    }
    /// Opening: flash, surge past the ring, pool settles. b 0...1; b = 1 equals `open`.
    func opening(size: (Double, Double), time t: Double, progress b: Double) -> Uniforms {
        var u = base(size, t)
        let a = Choreography.clamp(b / 0.12)
        u.pool = Float(a)
        u.light = max(Choreography.stillLight, Float(a))
        u.energy = Float(max(0, 1 - Choreography.seg(b, 0.3, 1)))
        u.burst = Float(b)
        setLit(&u, Choreography.litArray(symbols: settings.symbols, count: Double(settings.symbols)))
        return u
    }
    /// Saver close: pool shuts, symbols lock one by one, then black. p 0...1 across saverFade_s.
    func sleep(size: (Double, Double), time t: Double, progress p: Double) -> Uniforms {
        let n = settings.symbols
        let p1 = 0.8 / 6, p2 = 4.6 / 6
        var u = base(size, t)
        if p < p1 {
            let q = 1 - p / p1
            u.light = Float(max(Double(Choreography.stillLight), q)); u.pool = Float(q)
            setLit(&u, Choreography.litArray(symbols: n, count: Double(n) * q))
        } else if p < p2 {
            let d = dial((p - p1) / (p2 - p1))
            u.light = Choreography.stillLight
            u.spin = Float(d.spin)
            setLit(&u, Choreography.litArray(symbols: n, count: d.count))
        } else {
            u = still(size: size)
            u.time = Float(t)
            u.fade = Float(Choreography.ease((p - p2) / (1 - p2)))
        }
        return u
    }
    /// Login opening over p 0...1 of opening_s: still, the ring turns and relights, the gate opens, then rest.
    func intro(size: (Double, Double), time t: Double, progress p: Double) -> Uniforms {
        let n = Double(settings.symbols)
        if p < 0.12 { var u = still(size: size); u.time = Float(t); return u }
        if p < 0.55 {
            let k = Choreography.seg(p, 0.12, 0.55)
            var u = base(size, t)
            u.light = Choreography.stillLight
            let cnt = k < 0.15 ? n * (1 - k / 0.15) : n * Choreography.seg(k, 0.25, 1)
            u.spin = Float(Choreography.ease(k) * 2 * .pi)
            setLit(&u, Choreography.litArray(symbols: settings.symbols, count: cnt))
            return u
        }
        if p < 0.85 { return opening(size: size, time: t, progress: Choreography.seg(p, 0.55, 0.85)) }
        return open(size: size, time: t)
    }
}
