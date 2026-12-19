import Foundation

public struct HighlightSegment: Equatable {
    public let text: String
    public let isMatch: Bool
    public init(text: String, isMatch: Bool) { self.text = text; self.isMatch = isMatch }
}

/// The rule behind the marked words in the Library: which words, and where they sit in a text.
public enum SearchHighlight {
    private static let options: String.CompareOptions = [.caseInsensitive, .diacriticInsensitive]
    private static let trimSet = CharacterSet(charactersIn: "\"'(),.")

    public static func terms(_ query: String) -> [String] {
        var seen = Set<String>()
        var kept: [String] = []
        for word in query.split(whereSeparator: { $0.isWhitespace }) {
            let w = String(word).trimmingCharacters(in: trimSet)
            guard w.count >= 2 else { continue }
            let key = w.folding(options: options, locale: nil)
            if seen.insert(key).inserted { kept.append(w) }
        }
        // Stable sort: longest first, ties keep query order.
        return kept.enumerated().sorted { a, b in
            a.element.count != b.element.count ? a.element.count > b.element.count : a.offset < b.offset
        }.map { $0.element }
    }

    public static func segments(_ text: String, terms: [String]) -> [HighlightSegment] {
        if text.isEmpty { return [] }
        var ranges: [Range<String.Index>] = []
        for term in terms where !term.isEmpty {
            var from = text.startIndex
            while from < text.endIndex, let r = text.range(of: term, options: options, range: from..<text.endIndex) {
                ranges.append(r)
                from = r.upperBound > r.lowerBound ? r.upperBound : text.index(after: r.lowerBound)
            }
        }
        if ranges.isEmpty { return [HighlightSegment(text: text, isMatch: false)] }
        ranges.sort { $0.lowerBound < $1.lowerBound }
        var merged: [Range<String.Index>] = []
        for r in ranges {
            if let last = merged.last, r.lowerBound <= last.upperBound {
                if r.upperBound > last.upperBound { merged[merged.count - 1] = last.lowerBound..<r.upperBound }
            } else {
                merged.append(r)
            }
        }
        var out: [HighlightSegment] = []
        var cursor = text.startIndex
        for r in merged {
            if cursor < r.lowerBound { out.append(HighlightSegment(text: String(text[cursor..<r.lowerBound]), isMatch: false)) }
            out.append(HighlightSegment(text: String(text[r]), isMatch: true))
            cursor = r.upperBound
        }
        if cursor < text.endIndex { out.append(HighlightSegment(text: String(text[cursor...]), isMatch: false)) }
        return out
    }

    public static func containsMatch(_ blocks: [NoteBlock], terms: [String]) -> Bool {
        guard !terms.isEmpty else { return false }
        for block in blocks {
            switch block {
            case .heading(_, let inlines), .paragraph(let inlines), .bullet(let inlines):
                if segments(NoteDocument.plainText(inlines), terms: terms).contains(where: { $0.isMatch }) { return true }
            case .image:
                continue
            }
        }
        return false
    }
}

public struct NoteImage: Equatable {
    public let alt: String
    public let target: String
    /// Where the picture sits in the note's blocks: the same file can be drawn twice (a video
    /// note's "What the video shows" and its "Every frame" timeline), so the block, not the
    /// file, says which one was clicked.
    public let block: Int
    public let inEveryFrame: Bool
    public init(alt: String, target: String, block: Int = 0, inEveryFrame: Bool = false) {
        self.alt = alt; self.target = target; self.block = block; self.inEveryFrame = inEveryFrame
    }
}

/// The pictures of one note in reading order, and stepping through them.
public enum NoteImages {
    public static func isLocal(_ target: String) -> Bool { !target.contains(":") && !target.hasPrefix("/") }

    /// Body pictures first, then the folded `## Every frame` ones (the order the reader draws them).
    public static func gallery(_ blocks: [NoteBlock]) -> [NoteImage] {
        let frames = everyFrameRange(blocks)
        var body: [NoteImage] = [], folded: [NoteImage] = []
        for (i, block) in blocks.enumerated() {
            guard case .image(let alt, let target) = block, isLocal(target) else { continue }
            let inFrames = frames?.contains(i) ?? false
            let item = NoteImage(alt: alt, target: target, block: i, inEveryFrame: inFrames)
            if inFrames { folded.append(item) } else { body.append(item) }
        }
        return body + folded
    }

    /// The gallery position of the picture drawn by block `block`.
    public static func index(ofBlock block: Int, in gallery: [NoteImage]) -> Int? {
        gallery.firstIndex { $0.block == block }
    }

    public static func step(_ index: Int, by delta: Int, count: Int) -> Int {
        guard count > 0 else { return 0 }
        return min(max(index + delta, 0), count - 1)
    }

    /// The `## Every frame` section's blocks: after that level-2 heading up to the next heading
    /// of level 2 or less (or the end). Nil when the note has no such section.
    private static func everyFrameRange(_ blocks: [NoteBlock]) -> Range<Int>? {
        let start = blocks.firstIndex { block in
            if case .heading(2, let inlines) = block {
                return NoteDocument.plainText(inlines).trimmingCharacters(in: .whitespacesAndNewlines).lowercased() == "every frame"
            }
            return false
        }
        guard let s = start else { return nil }
        var end = blocks.count
        var i = s + 1
        while i < blocks.count {
            if case .heading(let level, _) = blocks[i], level <= 2 { end = i; break }
            i += 1
        }
        return (s + 1)..<end
    }
}
