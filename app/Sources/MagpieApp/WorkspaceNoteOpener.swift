import AppKit
import MagpieCore

struct WorkspaceNoteOpener: NoteOpening {
    func open(path: String) {
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }
}
