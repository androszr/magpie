import AppKit
import MagpieCore
import SwiftUI

/// One picture of a note, large, with Previous / Next through the note's pictures.
struct FrameViewer: View {
    let gallery: [NoteImage]
    @State var index: Int
    let load: (String) -> NSImage?
    var onClose: () -> Void

    init(gallery: [NoteImage], start: Int, load: @escaping (String) -> NSImage?, onClose: @escaping () -> Void) {
        self.gallery = gallery
        self._index = State(initialValue: start)
        self.load = load
        self.onClose = onClose
    }

    private var current: NoteImage? { gallery.indices.contains(index) ? gallery[index] : nil }

    var body: some View {
        VStack(spacing: 12) {
            Group {
                if let item = current, let image = load(item.target) {
                    Image(nsImage: image).resizable().scaledToFit()
                } else {
                    Text(current?.alt ?? "").foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            if let item = current, !item.alt.isEmpty { Text(item.alt).font(.callout) }
            HStack {
                Button { index = NoteImages.step(index, by: -1, count: gallery.count) } label: { Label("Previous", systemImage: "chevron.left") }
                    .keyboardShortcut(.leftArrow, modifiers: [])
                    .disabled(index <= 0)
                Text("\(index + 1) of \(gallery.count)").monospacedDigit().foregroundStyle(.secondary)
                Button { index = NoteImages.step(index, by: 1, count: gallery.count) } label: { Label("Next", systemImage: "chevron.right") }
                    .keyboardShortcut(.rightArrow, modifiers: [])
                    .disabled(index >= gallery.count - 1)
                Spacer()
                Button("Done") { onClose() }.keyboardShortcut(.cancelAction)
            }
        }
        .padding(16)
        .frame(width: size.width, height: size.height)
    }

    private var size: CGSize {
        if let f = NSScreen.main?.visibleFrame { return CGSize(width: f.width * 0.8, height: f.height * 0.8) }
        return CGSize(width: 1100, height: 760)
    }
}
