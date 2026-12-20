import Foundation

public enum Inline: Equatable {
    case text(String)
    case bold(String)
    case italic(String)
    case code(String)
    case link(label: String, target: String)
}

public enum NoteBlock: Equatable {
    case heading(level: Int, inlines: [Inline])
    case paragraph(inlines: [Inline])
    case bullet(inlines: [Inline])
    case image(alt: String, target: String)
}

/// Turns a note's plain text into the few pieces the window draws. Never throws; linear in
/// the length of the text.
public enum NoteDocument {
    public static func parse(_ text: String) -> [NoteBlock] {
        var lines = text.replacingOccurrences(of: "\r\n", with: "\n").split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        if let first = lines.first, first.trimmingCharacters(in: .whitespaces) == "---" {
            if let end = lines.dropFirst().firstIndex(where: { $0.trimmingCharacters(in: .whitespaces) == "---" }) {
                lines.removeSubrange(0...end)
            }
        }
        var blocks: [NoteBlock] = []
        var run: [String] = []
        func flush() {
            if !run.isEmpty { blocks.append(.paragraph(inlines: parseInlines(run.joined(separator: " ")))) }
            run = []
        }
        for raw in lines {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.hasPrefix("<!-- magpie:") { continue }
            if line.isEmpty { flush(); continue }
            if line.hasPrefix("#") {
                let hashes = line.prefix { $0 == "#" }.count
                let rest = line.dropFirst(hashes)
                if rest.hasPrefix(" ") {
                    flush()
                    blocks.append(.heading(level: min(hashes, 3), inlines: parseInlines(rest.trimmingCharacters(in: .whitespaces))))
                    continue
                }
            }
            if line.hasPrefix("- ") || line.hasPrefix("* ") {
                flush()
                let item = String(line.dropFirst(2)).trimmingCharacters(in: .whitespaces)
                // `- **[00:03]** ![00:03](x-frames/f.jpg)`: the Every frame timeline puts the
                // picture on the bullet's own line. Draw it as a picture, not as `!` and a link.
                if let start = item.range(of: "![", options: .backwards), let image = parseImage(String(item[start.lowerBound...])) {
                    let lead = item[..<start.lowerBound].trimmingCharacters(in: .whitespaces)
                    if !lead.isEmpty { blocks.append(.bullet(inlines: parseInlines(lead))) }
                    blocks.append(image)
                    continue
                }
                blocks.append(.bullet(inlines: parseInlines(item)))
                continue
            }
            if let image = parseImage(line) {
                flush()
                blocks.append(image)
                continue
            }
            run.append(line)
        }
        flush()
        return blocks
    }

    private static func parseImage(_ line: String) -> NoteBlock? {
        guard line.hasPrefix("!["), line.hasSuffix(")"), let mid = line.range(of: "](") else { return nil }
        let alt = String(line[line.index(line.startIndex, offsetBy: 2)..<mid.lowerBound])
        var target = String(line[mid.upperBound..<line.index(before: line.endIndex)])
        if target.contains("](") || alt.contains("]") { return nil }
        if target.hasPrefix("<") && target.hasSuffix(">") && target.count >= 2 { target = String(target.dropFirst().dropLast()) }
        return .image(alt: alt, target: target)
    }

    /// `key: value` lines of the front matter block, unquoted. Empty when there is none.
    public static func frontMatter(_ text: String) -> [String: String] {
        let lines = text.replacingOccurrences(of: "\r\n", with: "\n").split(separator: "\n", omittingEmptySubsequences: false)
        guard let first = lines.first, first.trimmingCharacters(in: .whitespaces) == "---" else { return [:] }
        var out: [String: String] = [:]
        for line in lines.dropFirst() {
            if line.trimmingCharacters(in: .whitespaces) == "---" { break }
            guard let colon = line.firstIndex(of: ":"), !line.hasPrefix(" "), !line.hasPrefix("-") else { continue }
            let key = String(line[..<colon]).trimmingCharacters(in: .whitespaces)
            var value = String(line[line.index(after: colon)...]).trimmingCharacters(in: .whitespaces)
            if value.count >= 2, let f = value.first, let l = value.last, (f == "\"" && l == "\"") || (f == "'" && l == "'") {
                value = String(value.dropFirst().dropLast())
            }
            out[key] = value
        }
        return out
    }

    // MARK: inline

    public static func parseInlines(_ text: String) -> [Inline] {
        let s = Array(text.unicodeScalars)
        // `\` before ASCII punctuation is an escape (magpie/mdsafe.py writes them into outside
        // text): the character after it is drawn as itself, opens or closes nothing, and the
        // backslash is not drawn. Code spans keep their text as written.
        var escaped = [Bool](repeating: false, count: s.count)
        var k = 0
        while k + 1 < s.count {
            if s[k] == "\\" && isASCIIPunctuation(s[k + 1]) { escaped[k + 1] = true; k += 2 } else { k += 1 }
        }
        var out: [Inline] = []
        var plain = String.UnicodeScalarView()
        func flushPlain() {
            if !plain.isEmpty { out.append(.text(String(plain))); plain = String.UnicodeScalarView() }
        }
        // A closer that was not found once cannot be found from any later position either.
        var noBoldCloser = false, noItalicCloser = false, noCodeCloser = false, noLinkMiddle = false, noLinkEnd = false
        func find(_ needle: [Unicode.Scalar], from: Int) -> Int? {
            guard from <= s.count - needle.count else { return nil }
            var i = from
            while i <= s.count - needle.count {
                if s[i] == needle[0] && !escaped[i] && (needle.count == 1 || (s[i + 1] == needle[1] && !escaped[i + 1])) { return i }
                i += 1
            }
            return nil
        }
        func slice(_ a: Int, _ b: Int) -> String {
            var v = String.UnicodeScalarView(); v.append(contentsOf: s[a..<b]); return String(v)
        }
        func plainSlice(_ a: Int, _ b: Int) -> String {
            var v = String.UnicodeScalarView()
            var j = a
            while j < b {
                if j + 1 < b && escaped[j + 1] { v.append(s[j + 1]); j += 2 } else { v.append(s[j]); j += 1 }
            }
            return String(v)
        }
        var i = 0
        while i < s.count {
            let c = s[i]
            if c == "\\", i + 1 < s.count, escaped[i + 1] {
                plain.append(s[i + 1])
                i += 2
                continue
            }
            if c == "*", i + 1 < s.count, s[i + 1] == "*", !noBoldCloser {
                if let end = find(["*", "*"], from: i + 2) {
                    if end > i + 2 { flushPlain(); out.append(.bold(plainSlice(i + 2, end))); i = end + 2; continue }
                } else { noBoldCloser = true }
            } else if c == "*", !(i + 1 < s.count && s[i + 1] == "*"), !noItalicCloser {
                if let end = find(["*"], from: i + 1) {
                    if end > i + 1 { flushPlain(); out.append(.italic(plainSlice(i + 1, end))); i = end + 1; continue }
                } else { noItalicCloser = true }
            } else if c == "`", !noCodeCloser {
                if let end = find(["`"], from: i + 1) {
                    if end > i + 1 { flushPlain(); out.append(.code(slice(i + 1, end))); i = end + 1; continue }
                } else { noCodeCloser = true }
            } else if c == "[", !noLinkMiddle, !noLinkEnd {
                if let mid = find(["]", "("], from: i + 1) {
                    if let end = find([")"], from: mid + 2) {
                        flushPlain()
                        var target = slice(mid + 2, end)
                        if target.hasPrefix("<") && target.hasSuffix(">") && target.count >= 2 { target = String(target.dropFirst().dropLast()) }
                        out.append(.link(label: plainSlice(i + 1, mid), target: target))
                        i = end + 1
                        continue
                    } else { noLinkEnd = true }
                } else { noLinkMiddle = true }
            }
            plain.append(c)
            i += 1
        }
        flushPlain()
        return merge(out)
    }

    private static func isASCIIPunctuation(_ c: Unicode.Scalar) -> Bool {
        switch c.value {
        case 0x21...0x2F, 0x3A...0x40, 0x5B...0x60, 0x7B...0x7E: return true
        default: return false
        }
    }

    private static func merge(_ inlines: [Inline]) -> [Inline] {
        var out: [Inline] = []
        for item in inlines {
            if case .text(let b) = item, case .text(let a)? = out.last { out[out.count - 1] = .text(a + b) } else { out.append(item) }
        }
        return out
    }

    /// The note without its `## Every frame` section, and that section's blocks after its
    /// heading, so the reader can fold the frames away at the bottom of the note.
    /// A note with no such section comes back whole, with no frames.
    public static func splitFrames(_ blocks: [NoteBlock]) -> (body: [NoteBlock], frames: [NoteBlock]) {
        let split = splitFrameIndices(blocks)
        return (split.body.map { blocks[$0] }, split.frames.map { blocks[$0] })
    }

    /// `splitFrames` as positions in `blocks`, so a reader can still tell which block of the
    /// whole note it is showing (a frame is enlarged by its position in the note).
    public static func splitFrameIndices(_ blocks: [NoteBlock]) -> (body: [Int], frames: [Int]) {
        func isLevel2(_ block: NoteBlock) -> Bool {
            if case .heading(let level, _) = block { return level <= 2 }
            return false
        }
        guard let start = blocks.firstIndex(where: {
            if case .heading(2, let inlines) = $0 {
                return plainText(inlines).trimmingCharacters(in: .whitespaces).lowercased() == "every frame"
            }
            return false
        }) else { return (Array(blocks.indices), []) }
        let end = blocks[(start + 1)...].firstIndex(where: isLevel2) ?? blocks.count
        return (Array(0..<start) + Array(end..<blocks.count), Array((start + 1)..<end))
    }

    /// Plain text of inlines, for a heading or a title.
    public static func plainText(_ inlines: [Inline]) -> String {
        inlines.map { item -> String in
            switch item {
            case .text(let t), .bold(let t), .italic(let t), .code(let t): return t
            case .link(let label, _): return label
            }
        }.joined()
    }
}
