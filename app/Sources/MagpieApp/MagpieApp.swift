import AppKit
import MagpieCore
import SwiftUI

@MainActor
enum AppContext {
    static let command = PipelineCommand.live()
    static let store: JobsStore = {
        let opener = WorkspaceNoteOpener()
        // The notification centre raises an exception in an unbundled binary (swift run).
        let notifier: Notifier = Bundle.main.bundleIdentifier != nil ? UserNotificationNotifier(opener: opener) : SilentNotifier()
        let store = JobsStore(launcher: ProcessPipelineRunner(), history: JobHistory(), opener: opener, notifier: notifier)
        let command = AppContext.command
        Task.detached {
            let loaded = command.loadSettings()
            await MainActor.run { store.applySettings(loaded) }
        }
        return store
    }()
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        MainActor.assumeIsolated { RebuildController.shared.installRightClickMenu() }
    }

    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated { AppContext.store.shutdown() }
    }
}

private struct MenuBarLabel: View {
    @ObservedObject var store: JobsStore

    var body: some View {
        let running = store.runningCount, queued = store.queuedCount
        HStack(spacing: 2) {
            Image(systemName: menuBarSymbol(running: running, queued: queued))
            let badge = menuBarBadge(running: running, queued: queued)
            if !badge.isEmpty { Text(badge) }
        }
    }
}

@main
struct MagpieApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        MenuBarExtra {
            PopoverView(store: AppContext.store)
        } label: {
            MenuBarLabel(store: AppContext.store)
        }
        .menuBarExtraStyle(.window)

        Window("Magpie Settings", id: "settings") {
            SettingsView(store: AppContext.store, command: AppContext.command)
        }
        .windowResizability(.contentSize)

        Window("Magpie Doctor", id: "doctor") {
            DoctorView(command: AppContext.command)
        }
        .windowResizability(.contentSize)
    }
}
