import AppKit
import MagpieCore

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
