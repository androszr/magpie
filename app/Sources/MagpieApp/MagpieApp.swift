import AppKit
import MagpieCore
import SwiftUI

@MainActor
enum AppContext {
    static let command = PipelineCommand.live()
    static let store: JobsStore = {
        // A filed note opens in the Library window, never by cold-starting an editor.
        let opener = LibraryNoteOpener()
        // The notification centre raises an exception in an unbundled binary (swift run).
        let notifier: Notifier = Bundle.main.bundleIdentifier != nil ? UserNotificationNotifier(opener: opener) : SilentNotifier()
        let store = JobsStore(launcher: ProcessPipelineRunner(), history: JobHistory(), opener: opener, notifier: notifier)
        let command = AppContext.command
        Task.detached {
            let loaded = command.loadSettings()
            let bases = command.loadBases(kbDir: loaded.kbDir)
            await MainActor.run {
                store.applySettings(loaded)
                store.applyBases(bases)
            }
        }
        return store
    }()
    static let library: LibraryStore = {
        let library = LibraryStore(
            runner: ProcessLibraryRunner(), opener: WorkspaceNoteOpener(),
            openWeb: { NSWorkspace.shared.open($0) }, defaults: .standard,
            askHistory: AskHistory()
        )
        return library
    }()
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        MainActor.assumeIsolated {
            RebuildController.shared.installRightClickMenu()
            InboxWatcher.shared.start(store: AppContext.store)
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated {
            InboxWatcher.shared.stop()
            AppContext.library.shutdown()
            AppContext.store.shutdown()
        }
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

        Window("Magpie Library", id: "library") {
            LibraryWindow(library: AppContext.library, jobs: AppContext.store)
        }
        .defaultSize(width: 1100, height: 700)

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
