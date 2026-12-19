import AppKit
import MagpieCore

/// The right-click menu on the menu-bar icon, and "Rebuild & Restart": build the app from
/// the repo it was built from, then quit (so running jobs are cancelled cleanly) and let
/// `scripts/install-app.sh` swap the bundle in and reopen it.
@MainActor
final class RebuildController: NSObject {
    static let shared = RebuildController()

    private var monitor: Any?
    private var building: Process? { didSet { NotificationCenter.default.post(name: RebuildController.changed, object: nil) } }
    static let changed = Notification.Name("MagpieRebuildChanged")
    private var startedAt = Date()

    /// SwiftUI's MenuBarExtra has no right-click hook; catch right-clicks (and control-clicks)
    /// aimed at our status-bar window and show a plain menu instead of the panel.
    func installRightClickMenu() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.rightMouseDown, .leftMouseDown]) { event in
            guard let window = event.window,
                  String(describing: type(of: window)).contains("NSStatusBarWindow") else { return event }
            if event.type == .leftMouseDown && !event.modifierFlags.contains(.control) { return event }
            MainActor.assumeIsolated { RebuildController.shared.showMenu(for: event, in: window) }
            return nil
        }
    }

    private func showMenu(for event: NSEvent, in window: NSWindow) {
        let menu = NSMenu()
        let rebuild = NSMenuItem(title: building == nil ? "Rebuild & Restart" : "Rebuilding\u{2026}",
                                 action: #selector(rebuildAndRestart), keyEquivalent: "")
        rebuild.target = self
        rebuild.isEnabled = building == nil && RebuildPlan.make(info: Bundle.main.infoDictionary ?? [:]) != nil
        if !rebuild.isEnabled && building == nil { rebuild.toolTip = "This copy was not built by scripts/build-app.sh" }
        menu.addItem(rebuild)
        let log = NSMenuItem(title: "Show Rebuild Log", action: #selector(showLog), keyEquivalent: "")
        log.target = self
        menu.addItem(log)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "Quit Magpie", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(quit)
        guard let view = window.contentView else { return }
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: view.bounds.minY - 4), in: view)
    }

    var isBuilding: Bool { building != nil }
    var canRebuild: Bool { RebuildPlan.make(info: Bundle.main.infoDictionary ?? [:]) != nil }

    @objc func rebuildAndRestart() {
        guard building == nil, let plan = RebuildPlan.make(info: Bundle.main.infoDictionary ?? [:]) else { return }
        let running = AppContext.store.runningCount + AppContext.store.queuedCount
        if running > 0 {
            let alert = NSAlert()
            alert.messageText = "Rebuild and restart Magpie?"
            alert.informativeText = "\(running) job(s) are running or waiting. They will be cancelled when Magpie restarts."
            alert.addButton(withTitle: "Rebuild & Restart")
            alert.addButton(withTitle: "Cancel")
            NSApp.activate(ignoringOtherApps: true)
            guard alert.runModal() == .alertFirstButtonReturn else { return }
        }
        Analytics.track("app_rebuild_requested", ["jobs_active": .int(running)])

        guard let log = openLog(plan.logPath, header: "rebuild from \(plan.repo)") else {
            finish(.launchFailed, plan: plan); return
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/bash")
        process.arguments = plan.buildArguments
        process.currentDirectoryURL = URL(fileURLWithPath: plan.repo)
        process.environment = PipelineLocator.environment(base: ProcessInfo.processInfo.environment)
        process.standardOutput = log
        process.standardError = log
        process.terminationHandler = { proc in
            let ok = proc.terminationStatus == 0
            Task { @MainActor in
                try? log.close()
                RebuildController.shared.buildEnded(ok: ok, plan: plan)
            }
        }
        startedAt = Date()
        do {
            try process.run()
            building = process
        } catch {
            try? log.close()
            finish(.launchFailed, plan: plan)
        }
    }

    private enum Outcome: String { case restarting, buildFailed = "build_failed", launchFailed = "launch_failed" }

    private func buildEnded(ok: Bool, plan: RebuildPlan) {
        building = nil
        guard ok else { finish(.buildFailed, plan: plan); return }
        guard let log = openLog(plan.logPath, header: "install and reopen") else { finish(.launchFailed, plan: plan); return }
        let helper = Process()
        helper.executableURL = URL(fileURLWithPath: "/bin/bash")
        helper.arguments = plan.installArguments(waitPid: ProcessInfo.processInfo.processIdentifier,
                                                 destination: Bundle.main.bundlePath)
        helper.standardOutput = log
        helper.standardError = log
        do {
            try helper.run()
        } catch {
            try? log.close()
            finish(.launchFailed, plan: plan); return
        }
        finish(.restarting, plan: plan)
        NSApp.terminate(nil)
    }

    private func finish(_ outcome: Outcome, plan: RebuildPlan) {
        let ms = Int(Date().timeIntervalSince(startedAt) * 1000)
        Analytics.track("app_rebuild_finished", ["outcome": .string(outcome.rawValue), "duration_ms": .int(ms)])
        guard outcome != .restarting else { return }
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = outcome == .buildFailed ? "Magpie did not build" : "Magpie could not start the rebuild"
        alert.informativeText = "The running copy is unchanged. The log is at \(plan.logPath)."
        alert.addButton(withTitle: "Show Log")
        alert.addButton(withTitle: "OK")
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertFirstButtonReturn { showLog() }
    }

    @objc private func showLog() {
        let path = RebuildPlan.make(info: Bundle.main.infoDictionary ?? [:])?.logPath
            ?? NSHomeDirectory() + "/Library/Logs/Magpie/rebuild.log"
        if FileManager.default.fileExists(atPath: path) {
            NSWorkspace.shared.open(URL(fileURLWithPath: path))
        } else {
            NSSound.beep()
        }
    }

    /// Appends to the log (the latest run at the bottom) and returns a handle for a child's output.
    private func openLog(_ path: String, header: String) -> FileHandle? {
        let url = URL(fileURLWithPath: path)
        let fm = FileManager.default
        try? fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !fm.fileExists(atPath: path) { _ = fm.createFile(atPath: path, contents: nil) }
        guard let handle = try? FileHandle(forWritingTo: url) else { return nil }
        _ = try? handle.seekToEnd()
        let stamp = ISO8601DateFormatter().string(from: Date())
        try? handle.write(contentsOf: Data("\n== \(stamp) \(header)\n".utf8))
        return handle
    }
}
