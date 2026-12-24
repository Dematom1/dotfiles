import Foundation
import AppKit

// look-still --out FILE [--size WxH] [--state still|open|opening|sleep|intro] [--at 0...1 | seconds for open]
// Default is the waiting still at 3456 x 2234 that becomes the wallpaper.
var stats = false, atGiven = false
var out = "", size = (3456, 2234), state = "still", at = 0.5, time = 3.0
var args = Array(CommandLine.arguments.dropFirst())
while !args.isEmpty {
    let a = args.removeFirst()
    func val() -> String { args.isEmpty ? "" : args.removeFirst() }
    switch a {
    case "--out": out = val()
    case "--size":
        let p = val().split(separator: "x").compactMap { Int($0) }
        if p.count == 2 { size = (p[0], p[1]) }
    case "--state": state = val()
    case "--at": at = Double(val()) ?? 0.5; atGiven = true
    case "--time": time = Double(val()) ?? 3
    case "--stats": stats = true
    default: FileHandle.standardError.write(Data("unknown option \(a)\n".utf8)); exit(2)
    }
}
guard !out.isEmpty else { FileHandle.standardError.write(Data("usage: look-still --out FILE\n".utf8)); exit(2) }

let bundle = Bundle(path: URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
    .deletingLastPathComponent().appendingPathComponent("resources").path) ?? Bundle.main
let cfg = LookConfig.load(from: bundle)
guard let renderer = GateRenderer(bundle: bundle) else {
    FileHandle.standardError.write(Data("look-still: no Metal renderer\n".utf8)); exit(1)
}
let ch = Choreography(settings: cfg.settings)
let sz = (Double(size.0), Double(size.1))
let u: Uniforms
switch state {
case "still": u = ch.still(size: sz)
case "open": u = ch.open(size: sz, time: atGiven ? at : time)
case "opening": u = ch.opening(size: sz, time: time, progress: at)
case "sleep": u = ch.sleep(size: sz, time: time, progress: at)
case "intro": u = ch.intro(size: sz, time: time, progress: at)
default: FileHandle.standardError.write(Data("unknown state \(state)\n".utf8)); exit(2)
}
guard var bytes = renderer.snapshot(u, width: size.0, height: size.1) else { exit(1) }
if stats {
    var mx = 0, sum = 0
    for i in stride(from: 0, to: bytes.count, by: 4) { let m = Int(max(bytes[i], bytes[i + 1], bytes[i + 2])); mx = max(mx, m); sum += m }
    print("max=\(mx) mean=\(Double(sum) / Double(bytes.count / 4))")
}
let cs = CGColorSpace(name: CGColorSpace.sRGB)!
// The context draws into `bytes`, which Swift keeps valid only inside this closure, so the image and PNG are made here.
let png: Data? = bytes.withUnsafeMutableBytes { raw in
    guard let ctx = CGContext(data: raw.baseAddress, width: size.0, height: size.1, bitsPerComponent: 8, bytesPerRow: size.0 * 4,
                              space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue),
          let img = ctx.makeImage() else { return nil }
    return NSBitmapImageRep(cgImage: img).representation(using: .png, properties: [:])
}
guard let png else { exit(1) }
try png.write(to: URL(fileURLWithPath: out))
