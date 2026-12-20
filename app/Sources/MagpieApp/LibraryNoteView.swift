import AppKit
import MagpieCore
import SwiftUI

struct LibraryNoteView: View {
    @ObservedObject var library: LibraryStore
    /// The frames are folded away under a chevron at the bottom of the note, and fold again per note.
    @State private var framesOpen = false

    var body: some View {
        Group {
            if library.selectedPath == nil {
                Text("Choose a note to read it.").foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    // Lazy: a long video note holds hundreds of frames; only the visible ones load.
                    LazyVStack(alignment: .leading, spacing: 10) {
                        if let message = library.documentMessage { Text(message).foregroundStyle(.secondary) }
                        let split = NoteDocument.splitFrames(library.documentBlocks)
                        ForEach(Array(split.body.enumerated()), id: \.offset) { _, block in
                            blockView(block)
                        }
                        relatedSection
                        if !split.frames.isEmpty {
                            framesToggle(count: split.frames.filter { if case .image = $0 { return true } else { return false } }.count)
                            if framesOpen {
                                ForEach(Array(split.frames.enumerated()), id: \.offset) { _, block in
                                    blockView(block)
                                }
                            }
                        }
                    }
                    .padding(20)
                    .frame(maxWidth: 720, alignment: .leading)
                    .frame(maxWidth: .infinity, alignment: .center)
                    .textSelection(.enabled)
                }
                .onChange(of: library.selectedPath) { _, _ in framesOpen = false }
                .environment(\.openURL, OpenURLAction { url in
                    if url.scheme == "magpie-link", let raw = url.absoluteString.dropFirst("magpie-link:".count).removingPercentEncoding {
                        library.handleLink(raw)
                        return .handled
                    }
                    return .discarded
                })
            }
        }
        .navigationTitle(library.documentTitle.isEmpty ? "Note" : library.documentTitle)
        .toolbar {
            ToolbarItemGroup {
                Button { library.goBack() } label: { Label("Back", systemImage: "chevron.left") }
                    .disabled(!library.canGoBack)
                Button { library.openSelectedInEditor() } label: { Label("Open in editor", systemImage: "square.and.pencil") }
                    .disabled(library.selectedPath == nil)
                Button {
                    if let p = library.selectedPath { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: p)]) }
                } label: { Label("Show in Finder", systemImage: "folder") }
                    .disabled(library.selectedPath == nil)
                if let url = library.sourceLink {
                    Button { NSWorkspace.shared.open(url) } label: { Label("Source", systemImage: "link") }
                }
            }
        }
    }

    @ViewBuilder private func blockView(_ block: NoteBlock) -> some View {
        switch block {
        case .heading(let level, let inlines):
            Text(attributed(inlines))
                .font(level == 1 ? .largeTitle.bold() : level == 2 ? .title2.bold() : .title3.bold())
                .padding(.top, level == 1 ? 0 : 8)
        case .paragraph(let inlines):
            Text(attributed(inlines))
        case .bullet(let inlines):
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\u{2022}")
                Text(attributed(inlines))
            }
        case .image(let alt, let target):
            if let image = localImage(target) {
                Image(nsImage: image).resizable().scaledToFit().frame(maxWidth: 360, alignment: .leading)
            } else {
                Text(alt).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    /// A thumbnail only from a file under the note's own folder; nothing remote is ever loaded.
    private func localImage(_ target: String) -> NSImage? {
        guard let note = library.selectedPath, !target.contains(":"), !target.hasPrefix("/") else { return nil }
        let folder = URL(fileURLWithPath: note).deletingLastPathComponent()
        let file = folder.appendingPathComponent(target.removingPercentEncoding ?? target).standardized.resolvingSymlinksInPath()
        guard file.path.hasPrefix(folder.standardized.resolvingSymlinksInPath().path + "/") else { return nil }
        if let cached = Self.images.object(forKey: file.path as NSString) { return cached }
        guard let image = NSImage(contentsOf: file) else { return nil }
        Self.images.setObject(image, forKey: file.path as NSString)
        return image
    }

    /// Frames read once, not on every redraw (typing in the search box redraws this view).
    private static let images: NSCache<NSString, NSImage> = {
        let cache = NSCache<NSString, NSImage>()
        cache.countLimit = 200
        return cache
    }()

    private func attributed(_ inlines: [Inline]) -> AttributedString {
        var out = AttributedString()
        for item in inlines {
            switch item {
            case .text(let t): out += AttributedString(t)
            case .bold(let t):
                var a = AttributedString(t); a.inlinePresentationIntent = .stronglyEmphasized; out += a
            case .italic(let t):
                var a = AttributedString(t); a.inlinePresentationIntent = .emphasized; out += a
            case .code(let t):
                var a = AttributedString(t); a.inlinePresentationIntent = .code; out += a
            case .link(let label, let target):
                var a = AttributedString(label.isEmpty ? target : label)
                let encoded = target.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? target
                a.link = URL(string: "magpie-link:" + encoded)
                out += a
            }
        }
        return out
    }

    /// One row with a chevron: the frames stay out of the way until asked for.
    private func framesToggle(count: Int) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Divider().padding(.vertical, 6)
            Button { framesOpen.toggle() } label: {
                HStack(spacing: 8) {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .rotationEffect(.degrees(framesOpen ? 90 : 0))
                    Text("Every frame").font(.title3.bold())
                    Text("\(count)").foregroundStyle(.secondary).monospacedDigit()
                    Spacer()
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(framesOpen ? "Hide every frame" : "Show every frame, \(count) pictures")
        }
    }

    @ViewBuilder private var relatedSection: some View {
        Divider().padding(.vertical, 6)
        Text("Related notes").font(.title3.bold())
        if let message = library.relatedMessage {
            Text(message).foregroundStyle(.secondary)
        } else if library.related.isEmpty {
            ProgressView().controlSize(.small)
        } else {
            ForEach(library.related) { row in
                Button { library.openRelated(row) } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text(row.displayTitle).font(.headline)
                            if row.duplicate {
                                Text("Possible duplicate").font(.caption).padding(.horizontal, 6).padding(.vertical, 1)
                                    .background(Color.orange.opacity(0.25), in: Capsule())
                            }
                        }
                        if !row.shared.isEmpty { Text(row.shared.joined(separator: ", ")).font(.caption).foregroundStyle(.secondary) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
    }
}
