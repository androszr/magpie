import Foundation

public enum LinkAction: Equatable {
    case openNote(String)
    case filterTopic(String)
    case filterFact(kind: String, slug: String)
    case openBaseline(String)
    case openSideFile(String)
    case openWeb(URL)
    case ignore
}

/// Decides what a link inside a note may do. Only http(s) goes to the browser; a relative
/// target must land inside the knowledge base folder; everything else is ignored.
public enum LinkRouter {
    public static func route(target rawTarget: String, from notePath: String, kbDir: String) -> LinkAction {
        let trimmed = rawTarget.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return .ignore }
        if let colon = trimmed.firstIndex(of: ":"), isScheme(trimmed[..<colon]) {
            let scheme = trimmed[..<colon].lowercased()
            guard scheme == "http" || scheme == "https", let url = URL(string: trimmed), url.host?.isEmpty == false else { return .ignore }
            return .openWeb(url)
        }
        var decoded = trimmed.removingPercentEncoding ?? trimmed
        if let cut = decoded.firstIndex(where: { $0 == "#" || $0 == "?" }) { decoded = String(decoded[..<cut]) }
        if decoded.isEmpty || decoded.hasPrefix("/") || decoded.hasPrefix("~") || decoded.contains("\0") { return .ignore }
        if decoded.contains(":") { return .ignore }

        let folder = URL(fileURLWithPath: notePath).deletingLastPathComponent()
        // Both sides through the same symlink resolution: the pipeline reports real paths, and a
        // link that leaves the folder through a symlink is caught too.
        let resolved = folder.appendingPathComponent(decoded).standardized.resolvingSymlinksInPath().path
        let kb = URL(fileURLWithPath: (kbDir as NSString).expandingTildeInPath).standardized.resolvingSymlinksInPath().path
        let prefix = kb.hasSuffix("/") ? kb : kb + "/"
        guard resolved.hasPrefix(prefix) else { return .ignore }
        let rel = String(resolved.dropFirst(prefix.count))
        let parts = rel.split(separator: "/").map(String.init)
        guard let last = parts.last, last.hasSuffix(".md") else { return .ignore }
        let stem = String(last.dropLast(3))

        if parts.count == 1, last == "baseline.md" { return .openBaseline(resolved) }
        if parts.count == 2, parts[0] == "topics", !stem.isEmpty { return .filterTopic(stem) }
        if parts.count == 2, parts[0] == "entities", let dash = stem.firstIndex(of: "-") {
            let kind = String(stem[..<dash]), slug = String(stem[stem.index(after: dash)...])
            if !kind.isEmpty, !slug.isEmpty { return .filterFact(kind: kind, slug: slug) }
            return .ignore
        }
        if parts.count == 2, parts[0] == "notes" {
            if last.hasSuffix(".source.md") || last.hasSuffix(".transcript.md") { return .openSideFile(resolved) }
            return .openNote(resolved)
        }
        return .ignore
    }

    /// The transcript a video note names in its front matter, only when it resolves to a
    /// `.transcript.md` inside the knowledge base (the same containment rule as a link).
    public static func transcriptPath(frontValue: String?, notePath: String, kbDir: String) -> String? {
        guard let value = frontValue?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty else { return nil }
        if case .openSideFile(let p) = route(target: value, from: notePath, kbDir: kbDir), p.hasSuffix(".transcript.md") { return p }
        return nil
    }

    private static func isScheme(_ s: Substring) -> Bool {
        guard let f = s.unicodeScalars.first, CharacterSet.letters.contains(f), f.isASCII else { return false }
        return s.unicodeScalars.allSatisfy { $0.isASCII && (CharacterSet.alphanumerics.contains($0) || "+-.".unicodeScalars.contains($0)) }
    }
}
