# macos-look: the Gate Room look

An original sci-fi look for this Mac: a great ring in a dark hall, with a pool of light that ripples when the
gate is open. No footage, logos, fonts or sounds from any show; the art is drawn by `Sources/Shared/Gate.metal`.

| Place | What it shows | How |
| --- | --- | --- |
| Desktop on the power adapter | Gate open, pool rippling, half resolution, 20 fps | `LookDesktop.app`, a window at desktop level on every display and Space, started by a user LaunchAgent |
| Desktop on battery, Low Power Mode, memory pressure, locked | The still (windows are removed, so nothing draws) | the wallpaper itself |
| Lock screen and FileVault screen | The waiting still: ring dialed, every symbol lit | macOS copies the wallpaper |
| Screen saver | Gate open; in the last `saverFade_s` before display off the pool shuts, `symbols` symbols lock, then it closes to black | `GateRoom.saver`; quits on `com.apple.screensaver.willstop` |
| First launch after login | A 6 s full-screen opening, a click skips it; skipped under Reduce Motion and on a relaunch in the same login session | borderless non-activating panel per display at screen-saver level |
| Unlock | The gate opens for `unlockOpen_s` at desktop level | `com.apple.screenIsUnlocked` |

Settings live in `settings.json` (the values chosen on the plan card). Edit and run `just look-install` again.
The saver learns the display-off time at install; rerun the install after changing Energy settings. It counts from the last key or mouse input, so it reaches black as the display turns off however it started.

## Commands

- `just look-install` builds (`build.sh`) and installs. It records the earlier wallpaper store and screen saver
  settings once, before the first install.
  The still goes on every Space of every display, and new Spaces start with it. macOS sets only the Space in front,
  so `wallpaper-spaces.py` copies that entry to the others in the wallpaper store. The install then lists any
  Space without the still and exits 1.
- `just look-uninstall` stops and removes the agent, app, saver and opening, and restores the recorded wallpaper
  and Apple aerial saver. It is safe to run twice or with nothing installed.
- `just look-test` runs `test.sh` (choreography, pause policy, saver timing, session marker, off-screen renders,
  the still on every Space of a recorded wallpaper store)
  and `test-saver.sh` (loads the saver in a 480x300 window and checks it quits on willstop).

By hand, without the script: run `launchctl bootout gui/$(id -u)/local.macoslook.desktop`, delete
`~/Library/LaunchAgents/local.macoslook.desktop.plist`, `~/Library/Screen Savers/GateRoom.saver` and
`~/Library/Application Support/MacOSLook`; then in System Settings pick your old picture under Wallpaper and an
Apple aerial under Screen Saver.

## Limits

- The screen saver choice cannot be written from a script (macOS resets an undecodable entry in the wallpaper
  store). After install, pick Gate Room once under System Settings, Screen Saver.
- The lock screen clock font cannot be set by a script. Pick a thin sans weight under Wallpaper, Clock Appearance.
- The Metal compiler is a separate Xcode download (`xcodebuild -downloadComponent MetalToolchain`). Without it the
  build ships the shader source and compiles it at launch, which uses more memory.
- Ad hoc signing only. Nothing here touches System Integrity Protection, Apple's aerial files, an
  authorization plug-in, the login window or the password.

## Test-only environment variables for `LookDesktop`

`LOOK_FORCE` (comma list of `battery`, `power`, `lowpower`, `pressure`, `locked`), `LOOK_STATE_DIR`,
`LOOK_FORCE_INTRO`, `LOOK_NO_DESKTOP`, `LOOK_FORCE_REDUCE_MOTION`, `LOOK_IGNORE_OCCLUSION` (draw even when a full-screen app covers the desktop),
`LOOK_TEST_CLICK_AFTER` (seconds; clicks the opening panel through AppKit), `LOOK_STATUS_LOG`.
