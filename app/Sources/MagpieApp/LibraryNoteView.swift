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
                Text("Choose a note to read it.").font(Signal.prose(13)).foregroundStyle(Signal.muted).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    // Lazy: a long video note holds hundreds of frames; only the visible ones load.
                    LazyVStack(alignment: .leading, spacing: 10) {
                        if let header = library.header {
                            LibraryHeaderCard(
                                header: header,
                                topicFacets: library.facets.facets(for: "topic"),
                                onTopic: { library.setFilter("topic", $0) },
                                onOpenSource: { library.openSource(placement: "header") }
                            )
                        }
                        if let message = library.documentMessage {
                            Text(message).font(Signal.prose(13)).foregroundStyle(Signal.muted)
                        }
                        let split = NoteHeader.splitFrames(library.documentBlocks)
                        let shown = library.header != nil ? NoteHeader.bodyWithoutTitle(split.body) : split.body
                        ForEach(Array(shown.enumerated()), id: \.offset) { _, block in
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
        .background(Signal.canvas)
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
                if library.sourceLink != nil {
                    Button { library.openSource(placement: "toolbar") } label: { Label("Source", systemImage: "link") }
                }
            }
        }
    }

    @ViewBuilder private func blockView(_ block: NoteBlock) -> some View {
        switch block {
        case .heading(let level, let inlines):
            Text(attributed(inlines))
                .font(level == 1 ? Signal.prose(24, weight: .bold) : level == 2 ? Signal.prose(18, weight: .bold) : Signal.prose(15, weight: .semibold))
                .foregroundStyle(Signal.text)
                .padding(.top, level == 1 ? 0 : 8)
        case .paragraph(let inlines):
            Text(attributed(inlines)).font(Signal.prose(14)).foregroundStyle(Signal.text)
        case .bullet(let inlines):
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\u{2022}").font(Signal.prose(14)).foregroundStyle(Signal.accent)
                Text(attributed(inlines)).font(Signal.prose(14)).foregroundStyle(Signal.text)
            }
        case .image(let alt, let target):
            if let image = localImage(target) {
                Image(nsImage: image).resizable().scaledToFit().frame(maxWidth: 360, alignment: .leading)
            } else {
                Text(alt).font(Signal.prose(11)).foregroundStyle(Signal.subtle)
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
                a.foregroundColor = Signal.accent
                out += a
            }
        }
        return out
    }

    /// One row with a chevron: the frames stay out of the way until asked for.
    private func framesToggle(count: Int) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Rectangle().fill(Signal.line).frame(height: 1).padding(.vertical, 6)
            Button { framesOpen.toggle() } label: {
                HStack(spacing: 8) {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(Signal.text)
                        .rotationEffect(.degrees(framesOpen ? 90 : 0))
                    Text("Every frame").font(Signal.prose(15, weight: .semibold)).foregroundStyle(Signal.text)
                    Text("\(count)").font(Signal.mono(11)).foregroundStyle(Signal.subtle)
                    Spacer()
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(framesOpen ? "Hide every frame" : "Show every frame, \(count) pictures")
        }
    }

    @ViewBuilder private var relatedSection: some View {
        Rectangle().fill(Signal.line).frame(height: 1).padding(.vertical, 6)
        Text("Related notes").font(Signal.prose(15, weight: .semibold)).foregroundStyle(Signal.text)
        if let message = library.relatedMessage {
            Text(message).font(Signal.prose(13)).foregroundStyle(Signal.muted)
        } else if library.related.isEmpty {
            ProgressView().controlSize(.small)
        } else {
            ForEach(library.related) { row in
                Button { library.openRelated(row) } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text(row.displayTitle).font(Signal.prose(13, weight: .semibold)).foregroundStyle(Signal.text)
                            if row.duplicate {
                                Text("Possible duplicate")
                                    .font(Signal.prose(10, weight: .semibold))
                                    .foregroundStyle(Signal.attention)
                                    .padding(.horizontal, 6).padding(.vertical, 1)
                                    .background(Capsule().fill(Signal.attention.opacity(0.14)))
                                    .overlay(Capsule().strokeBorder(Signal.attention.opacity(0.35), lineWidth: 1))
                            }
                        }
                        if !row.shared.isEmpty {
                            Text(row.shared.joined(separator: ", ")).font(Signal.prose(11)).foregroundStyle(Signal.muted)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Signal.Space.sm)
                    .padding(.vertical, 4)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .quietHover()
            }
        }
    }
}
