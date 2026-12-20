import AppKit
import MagpieCore
import SwiftUI

struct WorkspaceNoteOpener: NoteOpening {
    func open(path: String) {
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }

    /// The editor can take a few seconds to launch; `done` fires once macOS reports the open finished.
    func open(path: String, done: @escaping () -> Void) {
        NSWorkspace.shared.open(URL(fileURLWithPath: path), configuration: NSWorkspace.OpenConfiguration()) { _, _ in
            done()
        }
    }
}

/// The way into the Library window from outside a view: the popover hands
/// over its `openWindow` the first time it shows.
@MainActor
enum LibraryWindowDoor {
    static var openWindow: OpenWindowAction?
}

/// Opens a filed note in Magpie's own Library window (20 Dec 2026).
///
/// Handing the `.md` to the Mac's default app was the old route, and on a Mac
/// whose default for Markdown is Xcode it cold-started Xcode: macOS reported the
/// open as finished the moment Xcode launched, the Open button came back after
/// a split second, and the note was nowhere to be seen for many seconds. The
/// Library reader shows the note at once. A folder (the knowledge base), a
/// non-Markdown file, or a click before the popover has ever shown (so the
/// window cannot be opened yet) still goes to the default app.
struct LibraryNoteOpener: NoteOpening {
    private let fallback = WorkspaceNoteOpener()

    func open(path: String) {
        onMainThread { show(path) }
    }

    func open(path: String, done: @escaping () -> Void) {
        onMainThread {
            show(path)
            done()
        }
    }

    /// The Library window takes a Markdown note; anything else goes to the default app.
    @MainActor
    private func show(_ path: String) {
        guard path.lowercased().hasSuffix(".md"), let openWindow = LibraryWindowDoor.openWindow else {
            fallback.open(path: path)
            return
        }
        AppContext.library.show(path: path)
        openWindow(id: "library")
        NSApp.activate(ignoringOtherApps: true)
    }

    private func onMainThread(_ work: @escaping @MainActor () -> Void) {
        if Thread.isMainThread {
            MainActor.assumeIsolated { work() }
        } else {
            DispatchQueue.main.async { MainActor.assumeIsolated { work() } }
        }
    }
}
