import AppKit
import MagpieCore
import SwiftUI

@MainActor
enum AppContext {
    static let store = JobsStore(launcher: ProcessPipelineRunner(), history: JobHistory(), opener: WorkspaceNoteOpener())
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated { AppContext.store.shutdown() }
    }
}

@main
struct MagpieApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        MenuBarExtra("Magpie", systemImage: "bird") {
            PopoverView(store: AppContext.store)
        }
        .menuBarExtraStyle(.window)
    }
}
