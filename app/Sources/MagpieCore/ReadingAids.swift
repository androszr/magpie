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
    /// The section is found by `NoteDocument.splitFrameIndices`, the same rule the reader folds by.
    public static func gallery(_ blocks: [NoteBlock]) -> [NoteImage] {
        let split = NoteDocument.splitFrameIndices(blocks)
        func pictures(_ offsets: [Int], inEveryFrame: Bool) -> [NoteImage] {
            offsets.compactMap { i in
                guard case .image(let alt, let target) = blocks[i], isLocal(target) else { return nil }
                return NoteImage(alt: alt, target: target, block: i, inEveryFrame: inEveryFrame)
            }
        }
        return pictures(split.body, inEveryFrame: false) + pictures(split.frames, inEveryFrame: true)
    }

    /// The gallery position of the picture drawn by block `block`.
    public static func index(ofBlock block: Int, in gallery: [NoteImage]) -> Int? {
        gallery.firstIndex { $0.block == block }
    }

    public static func step(_ index: Int, by delta: Int, count: Int) -> Int {
        guard count > 0 else { return 0 }
        return min(max(index + delta, 0), count - 1)
    }
}
