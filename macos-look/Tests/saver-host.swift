import AppKit
import ScreenSaver

// Loads GateRoom.saver in a small window (never full screen), runs it, then posts
// com.apple.screensaver.willstop. The host must exit by itself within 2 s of the post, as legacyScreenSaver does.
// usage: saver-host SAVER_PATH RUN_SECONDS
let path = CommandLine.arguments[1]
let runFor = Double(CommandLine.arguments[2]) ?? 3
guard let bundle = Bundle(path: path), bundle.load(), let cls = bundle.principalClass as? ScreenSaverView.Type else {
    print("cannot load saver"); exit(2)
}
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let frame = NSRect(x: 80, y: 80, width: 480, height: 300)
let win = NSWindow(contentRect: frame, styleMask: [.titled], backing: .buffered, defer: false)
win.isReleasedWhenClosed = false
guard let view = cls.init(frame: NSRect(origin: .zero, size: frame.size), isPreview: false) else { print("no view"); exit(2) }
win.contentView = view
win.orderFrontRegardless()
view.startAnimation()
DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
    // animateOneFrame sets the drawable size to half of the view in pixels, so a stretched value proves it drew.
    let sz = (view.layer as? CAMetalLayer)?.drawableSize ?? .zero
    print("drawable size after 1 s: \(Int(sz.width)) x \(Int(sz.height))")
    if sz.width < 100 { print("FAIL: saver never drew"); exit(4) }
}
DispatchQueue.main.asyncAfter(deadline: .now() + runFor) {
    print("posting willstop")
    DistributedNotificationCenter.default().postNotificationName(NSNotification.Name("com.apple.screensaver.willstop"), object: nil, userInfo: nil, deliverImmediately: true)
    DispatchQueue.main.asyncAfter(deadline: .now() + 2) { print("host still alive 2 s after willstop"); exit(3) }
}
app.run()
