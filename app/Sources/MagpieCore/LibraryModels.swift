import Foundation

extension KeyedDecodingContainer {
    /// A key that is missing, null or of the wrong type gives `fallback`; it never throws.
    func lenient<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
    func optionalLenient<T: Decodable>(_ key: Key) -> T? {
        (try? decodeIfPresent(T.self, forKey: key)) ?? nil
    }
}

public enum LibraryJSON {
    /// Decodes a reply that is a JSON object; anything else (empty, text, an array) is nil.
    public static func decode<T: Decodable>(_ type: T.Type, from data: Data) -> T? {
        guard let object = try? JSONSerialization.jsonObject(with: data), object is [String: Any] else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }
}

/// `scan` for anything that is not `fts`.
public func libraryBackend(_ raw: String) -> String { raw == "fts" ? "fts" : "scan" }

public struct SearchResult: Decodable, Equatable {
    public var title = "", path = "", line = "", ingested = "", kind = ""
    public var hits = 0
    public var score: Double?
    public var topics: [String] = []
    public var summary = "", source = "", channel = ""
    public var durationSeconds = 0
    public init() {}
    enum CodingKeys: String, CodingKey {
        case title, path, hits, line, score, ingested, kind, topics, summary, source, channel
        case durationSeconds = "duration_seconds"
    }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        title = c.lenient(.title, ""); path = c.lenient(.path, ""); line = c.lenient(.line, "")
        ingested = c.lenient(.ingested, ""); kind = c.lenient(.kind, "")
        hits = c.lenient(.hits, 0); score = c.optionalLenient(.score); topics = c.lenient(.topics, [])
        summary = c.lenient(.summary, ""); source = c.lenient(.source, ""); channel = c.lenient(.channel, "")
        durationSeconds = c.lenient(.durationSeconds, 0)
    }
}

public struct SearchResponse: Decodable, Equatable {
    public var terms: [String] = []
    public var backend = "scan"
    public var results: [SearchResult] = []
    enum CodingKeys: String, CodingKey { case terms, backend, results }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        terms = c.lenient(.terms, []); backend = libraryBackend(c.lenient(.backend, "")); results = c.lenient(.results, [])
    }
}

public struct ListResult: Decodable, Equatable {
    public var title = "", path = "", ingested = "", kind = "", summary = "", baseline = ""
    public var topics: [String] = [], vendors: [String] = [], models: [String] = [], tools: [String] = [], tags: [String] = []
    public var source = "", channel = ""
    public var durationSeconds = 0
    enum CodingKeys: String, CodingKey {
        case title, path, ingested, kind, summary, topics, vendors, models, tools, tags, baseline, source, channel
        case durationSeconds = "duration_seconds"
    }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        title = c.lenient(.title, ""); path = c.lenient(.path, ""); ingested = c.lenient(.ingested, "")
        kind = c.lenient(.kind, ""); summary = c.lenient(.summary, ""); baseline = c.lenient(.baseline, "")
        topics = c.lenient(.topics, []); vendors = c.lenient(.vendors, []); models = c.lenient(.models, [])
        tools = c.lenient(.tools, []); tags = c.lenient(.tags, [])
        source = c.lenient(.source, ""); channel = c.lenient(.channel, ""); durationSeconds = c.lenient(.durationSeconds, 0)
    }
}

public struct ListResponse: Decodable, Equatable {
    public var backend = "scan"
    public var total = 0
    public var results: [ListResult] = []
    enum CodingKeys: String, CodingKey { case backend, total, results }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        backend = libraryBackend(c.lenient(.backend, "")); results = c.lenient(.results, [])
        total = c.lenient(.total, results.count)
    }
}

/// The list's common row, built from either a search result or a list result.
public struct NoteRow: Equatable, Identifiable {
    public var title: String
    public var path: String
    public var ingested: String
    public var kind: String
    public var summary: String
    public var topics: [String]
    public var source: String
    public var channel: String
    public var durationSeconds: Int
    public var id: String { path }

    public init(title: String, path: String, ingested: String = "", kind: String = "", summary: String = "",
                topics: [String] = [], source: String = "", channel: String = "", durationSeconds: Int = 0) {
        self.title = title; self.path = path; self.ingested = ingested; self.kind = kind
        self.summary = summary; self.topics = topics
        self.source = source; self.channel = channel; self.durationSeconds = durationSeconds
    }
    public init(_ r: SearchResult) {
        self.init(title: r.title, path: r.path, ingested: r.ingested, kind: r.kind,
                  summary: r.line.isEmpty ? r.summary : r.line, topics: r.topics,
                  source: r.source, channel: r.channel, durationSeconds: r.durationSeconds)
    }
    public init(_ r: ListResult) {
        self.init(title: r.title, path: r.path, ingested: r.ingested, kind: r.kind, summary: r.summary,
                  topics: r.topics, source: r.source, channel: r.channel, durationSeconds: r.durationSeconds)
    }

    /// `11:47` or `1:02:12`; empty when the length is not known.
    public var durationText: String {
        guard durationSeconds > 0 else { return "" }
        let h = durationSeconds / 3600, m = (durationSeconds % 3600) / 60, sec = durationSeconds % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, sec) : String(format: "%d:%02d", m, sec)
    }

    /// The site of an article's link; nothing for a file path or anything that is not http(s).
    public var host: String {
        guard let url = URL(string: source), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https", var host = url.host, !host.isEmpty else { return "" }
        if host.lowercased().hasPrefix("www.") { host = String(host.dropFirst(4)) }
        return host
    }

    /// Where it came from: a video's channel, an article's site.
    public var origin: String {
        switch kind {
        case "video": return channel.caseInsensitiveCompare("unknown") == .orderedSame ? "" : channel
        case "article": return host
        default: return ""
        }
    }

    public var hasSummary: Bool { !summary.isEmpty }
    /// The line under the title: the summary, or a stand-in so no row has a gap.
    public var subtitle: String { hasSummary ? summary : "No summary yet" }
    public var detailLine: String { [durationText, origin, ingested].filter { !$0.isEmpty }.joined(separator: " \u{00B7} ") }

    public var symbolName: String {
        switch kind {
        case "video": return "play.rectangle"
        case "article": return "doc.text"
        default: return "note.text"
        }
    }
    public var kindLabel: String {
        switch kind {
        case "video": return "Video"
        case "article": return "Article"
        default: return "Note"
        }
    }

    /// What the window shows when a note has no title of its own.
    public var displayTitle: String {
        title.isEmpty ? URL(fileURLWithPath: path).deletingPathExtension().lastPathComponent : title
    }
}

/// One choice in the side column with its count.
public struct Facet: Decodable, Equatable, Identifiable {
    public var value = ""   // what goes back to the command
    public var label = ""   // what the column shows
    public var count = 0
    public var id: String { value }
    public init(value: String, label: String? = nil, count: Int = 0) { self.value = value; self.label = label ?? value; self.count = count }
    enum CodingKeys: String, CodingKey { case slug, name, value, count, month }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let slug: String = c.lenient(.slug, ""), name: String = c.lenient(.name, "")
        let value: String = c.lenient(.value, ""), month: String = c.lenient(.month, "")
        self.value = [slug, name, value, month].first { !$0.isEmpty } ?? ""
        self.label = [name, value, slug, month].first { !$0.isEmpty } ?? ""
        self.count = c.lenient(.count, 0)
    }
}

public struct FacetsResponse: Decodable, Equatable {
    public var backend = "scan"
    public var notes = 0
    public var topics: [Facet] = [], kinds: [Facet] = [], vendors: [Facet] = [], models: [Facet] = []
    public var tools: [Facet] = [], tags: [Facet] = [], baseline: [Facet] = [], months: [Facet] = []
    public init() {}
    enum CodingKeys: String, CodingKey { case backend, notes, topics, kinds, vendors, models, tools, tags, baseline, months }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        backend = libraryBackend(c.lenient(.backend, "")); notes = c.lenient(.notes, 0)
        topics = c.lenient(.topics, []); kinds = c.lenient(.kinds, []); vendors = c.lenient(.vendors, [])
        models = c.lenient(.models, []); tools = c.lenient(.tools, []); tags = c.lenient(.tags, [])
        baseline = c.lenient(.baseline, []); months = c.lenient(.months, [])
    }

    /// The choices for one filter name (`topic`, `kind`, …).
    public func facets(for name: String) -> [Facet] {
        switch name {
        case "topic": return topics
        case "kind": return kinds
        case "vendor": return vendors
        case "model": return models
        case "tool": return tools
        case "tag": return tags
        case "baseline": return baseline
        default: return []
        }
    }
}

public struct RelatedRow: Decodable, Equatable, Identifiable {
    public var title = "", path = ""
    public var score: Double?
    public var shared: [String] = []
    public var duplicate = false
    public var id: String { path }
    enum CodingKeys: String, CodingKey { case title, path, score, shared, duplicate }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        title = c.lenient(.title, ""); path = c.lenient(.path, ""); score = c.optionalLenient(.score)
        duplicate = c.lenient(.duplicate, false)
        if let list: [String] = c.optionalLenient(.shared) { shared = list }
        else if let one: String = c.optionalLenient(.shared) { shared = [one] }
    }
    public var displayTitle: String {
        title.isEmpty ? URL(fileURLWithPath: path).deletingPathExtension().lastPathComponent : title
    }
}

public struct RelatedResponse: Decodable, Equatable {
    public var note = ""
    public var results: [RelatedRow] = []
    public var error: String?
    enum CodingKeys: String, CodingKey { case note, results, error }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        note = c.lenient(.note, ""); results = c.lenient(.results, []); error = c.optionalLenient(.error)
    }
}

/// What `magpie archive --json` printed: the success shape or the failure shape; both decode tolerantly.
public struct ArchiveResponse: Decodable, Equatable {
    public var archived: String?
    public var note: String?
    public var kept: String?
    public var moved: [String] = []
    public var reindexed = false
    public var warnings: [String] = []
    public var error: String?
    public var left: [String] = []
    enum CodingKeys: String, CodingKey { case archived, note, kept, moved, reindexed, warnings, error, left }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        archived = c.optionalLenient(.archived); note = c.optionalLenient(.note); kept = c.optionalLenient(.kept)
        moved = c.lenient(.moved, []); reindexed = c.lenient(.reindexed, false); warnings = c.lenient(.warnings, [])
        error = c.optionalLenient(.error); left = c.lenient(.left, [])
    }
}

/// `magpie ask` writes `&`, `<` and `>` as entities; the window draws plain text, so undo that
/// (`&amp;` last, so `&amp;lt;` stays the text `&lt;`).
public func unescapeAnswerText(_ s: String) -> String {
    guard s.contains("&") else { return s }
    return s.replacingOccurrences(of: "&lt;", with: "<").replacingOccurrences(of: "&gt;", with: ">")
        .replacingOccurrences(of: "&amp;", with: "&")
}

/// The exact inverse of `unescapeAnswerText` (`&` first), so a saved answer reads back unchanged.
public func escapeAnswerText(_ s: String) -> String {
    s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
        .replacingOccurrences(of: ">", with: "&gt;")
}

public struct AnswerParagraph: Codable, Equatable {
    public var text = ""
    public var sources: [Int] = []
    enum CodingKeys: String, CodingKey { case text, sources }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        text = unescapeAnswerText(c.lenient(.text, "")); sources = c.lenient(.sources, [])
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(escapeAnswerText(text), forKey: .text); try c.encode(sources, forKey: .sources)
    }
}

public struct AnswerSource: Codable, Equatable, Identifiable {
    public var n = 0
    public var title = "", path = "", label = ""
    public var id: Int { n }
    enum CodingKeys: String, CodingKey { case n, title, path, label }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        n = c.lenient(.n, 0); title = unescapeAnswerText(c.lenient(.title, "")); path = c.lenient(.path, "")
        label = unescapeAnswerText(c.lenient(.label, ""))
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(n, forKey: .n); try c.encode(escapeAnswerText(title), forKey: .title)
        try c.encode(path, forKey: .path); try c.encode(escapeAnswerText(label), forKey: .label)
    }
}

public struct AnswerResponse: Codable, Equatable {
    public var status = "failed"
    public var mode = "ask"
    public var paragraphs: [AnswerParagraph] = []
    public var sources: [AnswerSource] = []
    public var notCovered: [String] = []
    public var uncited: [String] = []
    public var savedPath: String?
    public var warnings: [String] = []
    public var error: String?
    enum CodingKeys: String, CodingKey {
        case status, mode, paragraphs, sources, uncited, warnings, error
        case notCovered = "not_covered", savedPath = "saved_path"
    }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        status = c.lenient(.status, "failed"); mode = c.lenient(.mode, "ask")
        paragraphs = c.lenient(.paragraphs, []); sources = c.lenient(.sources, [])
        notCovered = c.lenient(.notCovered, [String]()).map(unescapeAnswerText); uncited = c.lenient(.uncited, [String]()).map(unescapeAnswerText)
        let saved: String? = c.optionalLenient(.savedPath)
        savedPath = (saved?.isEmpty ?? true) ? nil : saved
        warnings = c.lenient(.warnings, []); error = c.optionalLenient(.error)
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(status, forKey: .status); try c.encode(mode, forKey: .mode)
        try c.encode(paragraphs, forKey: .paragraphs); try c.encode(sources, forKey: .sources)
        try c.encode(notCovered.map(escapeAnswerText), forKey: .notCovered)
        try c.encode(uncited.map(escapeAnswerText), forKey: .uncited)
        try c.encodeIfPresent(savedPath, forKey: .savedPath)
        try c.encode(warnings, forKey: .warnings); try c.encodeIfPresent(error, forKey: .error)
    }

    public func source(_ n: Int) -> AnswerSource? { sources.first { $0.n == n } }
    public var citedCount: Int { Set(paragraphs.flatMap { $0.sources }).count }
}
