import Foundation
import MagpieCore

/// Moves links from Magpie's inbox folder (`magpie enqueue`) into the app's queue: once at
/// launch, then every 2 s. A timer rather than a folder watch because the folder is written
/// by another process with atomic renames, which a folder event source can miss; one
/// directory listing per tick costs nothing.
@MainActor
final class InboxWatcher {
    static let shared = InboxWatcher()

    private var timer: Timer?
    private var folder: URL?
    private weak var store: JobsStore?

    func start(store: JobsStore) {
        guard timer == nil else { return }
        self.store = store
        folder = InboxIntake.defaultFolder(environment: ProcessInfo.processInfo.environment)
        tick()
        let timer = Timer(timeInterval: 2, repeats: true) { _ in
            MainActor.assumeIsolated { InboxWatcher.shared.tick() }
        }
        timer.tolerance = 0.5
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    func stop() {
        timer?.invalidate()
        timer = nil
    }

    private func tick() {
        guard let folder, let store else { return }
        InboxIntake.drain(folder: folder) { entry in
            store.enqueueExternal(entry.input, source: entry.source, kbId: entry.kbId)
        }
    }
}
