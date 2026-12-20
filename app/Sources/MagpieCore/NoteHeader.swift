import Foundation

/// What the Library's header card shows for a note, worked out from the note's own text.
/// Pure; every key is optional, so a note filed by an older build still reads.
public struct NoteHeader: Equatable {
    public var title: String
    public var kind: String
    public var kindLabel: String
    public var byline: String
    public var duration: String
    public var topics: [String]
    public var summary: String
    public var source: URL?

    public init(title: String, kind: String, kindLabel: String, byline: String, duration: String,
                topics: [String], summary: String, source: URL?) {
        self.title = title; self.kind = kind; self.kindLabel = kindLabel; self.byline = byline
        self.duration = duration; self.topics = topics; self.summary = summary; self.source = source
    }

    public static func make(text: String, path: String, kind: String) -> NoteHeader {
        let front = NoteDocument.frontMatter(text)
        let blocks = NoteDocument.parse(text)

        var title = (front["title"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if title.isEmpty {
            for block in blocks {
                if case .heading(1, let inlines) = block {
                    title = NoteDocument.plainText(inlines).trimmingCharacters(in: .whitespacesAndNewlines)
                    break
                }
            }
        }
        if title.isEmpty { title = URL(fileURLWithPath: path).deletingPathExtension().lastPathComponent }

        var source: URL?
        if let raw = front["source"], let url = URL(string: raw.trimmingCharacters(in: .whitespaces)),
           ["http", "https"].contains(url.scheme?.lowercased() ?? "") {
            source = url
        }

        var byline = (front["channel"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if byline.isEmpty, kind == "article", var host = source?.host {
            if host.lowercased().hasPrefix("www.") { host = String(host.dropFirst(4)) }
            byline = host
        }

        var duration = (front["duration"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if duration.lowercased() == "unknown" { duration = "" }
        if duration.isEmpty, let raw = front["duration_seconds"],
           let seconds = Int(raw.trimmingCharacters(in: .whitespaces)) {
            duration = formatDuration(seconds: seconds)
        }

        let label: String
        switch kind {
        case "video": label = "Video"
        case "article": label = "Article"
        case "baseline": label = "Baseline"
        default: label = ""
        }

        return NoteHeader(
            title: title, kind: kind, kindLabel: label, byline: byline, duration: duration,
            topics: listValue(front["topics"] ?? ""),
            summary: (front["summary"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
            source: source
        )
    }

    /// `["a", "b"]`, `[a, b]` or a bare `a`, de-duplicated with the order kept.
    public static func listValue(_ raw: String) -> [String] {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return [] }
        var items: [String] = []
        if let data = trimmed.data(using: .utf8),
           let json = try? JSONSerialization.jsonObject(with: data) as? [Any] {
            items = json.compactMap { $0 as? String }
        } else {
            var inner = trimmed
            if inner.hasPrefix("[") { inner.removeFirst() }
            if inner.hasSuffix("]") { inner.removeLast() }
            items = inner.split(separator: ",").map { $0 }.map {
                String($0).trimmingCharacters(in: CharacterSet.whitespaces.union(CharacterSet(charactersIn: "\"'")))
            }
        }
        var seen = Set<String>()
        return items.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty && seen.insert($0).inserted }
    }

    /// `H:MM:SS` from an hour up, else `M:SS`; mirrors `magpie/youtube_ingest.py`.
    public static func formatDuration(seconds: Int) -> String {
        guard seconds >= 0 else { return "" }
        let h = seconds / 3600, m = (seconds % 3600) / 60, s = seconds % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%d:%02d", m, s)
    }

    public static func topicLabel(_ slug: String, facets: [Facet]) -> String {
        if let facet = facets.first(where: { $0.value == slug }), !facet.label.isEmpty { return facet.label }
        let spaced = slug.replacingOccurrences(of: "-", with: " ")
        guard let first = spaced.first else { return spaced }
        return first.uppercased() + spaced.dropFirst()
    }

    /// The note without its first H1 (the card already shows the title).
    public static func bodyWithoutTitle(_ blocks: [NoteBlock]) -> [NoteBlock] {
        guard let index = blocks.firstIndex(where: { if case .heading(1, _) = $0 { return true } else { return false } }) else { return blocks }
        var out = blocks
        out.remove(at: index)
        return out
    }

    /// The note without its `## Every frame` section, and that section's blocks after its
    /// heading, so the reader can fold the frames away at the bottom. No such section: whole, no frames.
    public static func splitFrames(_ blocks: [NoteBlock]) -> (body: [NoteBlock], frames: [NoteBlock]) {
        func isLevel2(_ block: NoteBlock) -> Bool {
            if case .heading(let level, _) = block { return level <= 2 }
            return false
        }
        guard let start = blocks.firstIndex(where: {
            if case .heading(2, let inlines) = $0 {
                return NoteDocument.plainText(inlines).trimmingCharacters(in: .whitespaces).lowercased() == "every frame"
            }
            return false
        }) else { return (blocks, []) }
        let end = blocks[(start + 1)...].firstIndex(where: isLevel2) ?? blocks.count
        return (Array(blocks[..<start] + blocks[end...]), Array(blocks[(start + 1)..<end]))
    }
}
