import Foundation

/// Which kind of question an entry was. A raw value written by a newer build is kept as it is.
public struct AskHistoryKind: RawRepresentable, Codable, Hashable {
    public let rawValue: String
    public init(rawValue: String) { self.rawValue = rawValue }
    public init(_ mode: DigestMode) {
        switch mode {
        case .topic: self = .topic
        case .thisMonth: self = .thisMonth
        case .baseline: self = .baseline
        case .disagreements: self = .disagreements
        }
    }
    public init(from decoder: Decoder) throws {
        rawValue = try decoder.singleValueContainer().decode(String.self)
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        try c.encode(rawValue)
    }

    public static let ask = AskHistoryKind(rawValue: "ask")
    public static let topic = AskHistoryKind(rawValue: "digest_topic")
    public static let thisMonth = AskHistoryKind(rawValue: "digest_month")
    public static let baseline = AskHistoryKind(rawValue: "digest_baseline")
    public static let disagreements = AskHistoryKind(rawValue: "digest_disagreements")
    public static let known: [AskHistoryKind] = [.ask, .topic, .thisMonth, .baseline, .disagreements]
}

/// One answered question or digest, as kept on disk.
public struct AskHistoryEntry: Codable, Equatable, Identifiable {
    public var id: UUID
    public var kind: AskHistoryKind
    public var question: String
    public var topic: String?
    public var since: String?
    public var askedAt: Date
    public var answer: AnswerResponse
    /// Keys a newer build wrote that this one does not know; written back on save.
    public var unknownFields: Data?

    enum CodingKeys: String, CodingKey {
        case id, kind, question, topic, since, answer
        case askedAt = "asked_at"
    }
    static let knownKeys: Set<String> = ["id", "kind", "question", "topic", "since", "asked_at", "answer"]

    public init(id: UUID = UUID(), kind: AskHistoryKind, question: String = "", topic: String? = nil,
                since: String? = nil, askedAt: Date, answer: AnswerResponse, unknownFields: Data? = nil) {
        self.id = id; self.kind = kind; self.question = question; self.topic = topic; self.since = since
        self.askedAt = askedAt; self.answer = answer; self.unknownFields = unknownFields
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.lenient(.id, UUID()); kind = c.lenient(.kind, .ask); question = c.lenient(.question, "")
        topic = c.optionalLenient(.topic); since = c.optionalLenient(.since)
        askedAt = c.lenient(.askedAt, Date.distantPast)
        if let a: AnswerResponse = c.optionalLenient(.answer) {
            answer = a
        } else {
            answer = AnswerResponse.empty
        }
        unknownFields = nil
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id); try c.encode(kind, forKey: .kind); try c.encode(question, forKey: .question)
        try c.encodeIfPresent(topic, forKey: .topic); try c.encodeIfPresent(since, forKey: .since)
        try c.encode(askedAt, forKey: .askedAt); try c.encode(answer, forKey: .answer)
    }

    public var digestMode: DigestMode? {
        switch kind {
        case .topic: return topic.map { DigestMode.topic($0) }
        case .thisMonth: return .thisMonth
        case .baseline: return .baseline
        case .disagreements: return .disagreements
        default: return nil
        }
    }

    public var canAskAgain: Bool {
        (kind == .ask && !question.isEmpty) || digestMode != nil
    }

    public var title: String {
        switch kind {
        case .ask: return question.isEmpty ? "Earlier question" : question
        case .topic: return "Digest: \(topic ?? "topic")"
        case .thisMonth: return "Digest: since \(since ?? "this month")"
        case .baseline: return "Digest: against where we are today"
        case .disagreements: return "Digest: disagreements"
        default: return "Earlier question"
        }
    }
}

extension AnswerResponse {
    static var empty: AnswerResponse {
        // `{}` always decodes: every field has a fallback.
        try! JSONDecoder().decode(AnswerResponse.self, from: Data("{}".utf8))
    }
}

/// The answered questions, kept between launches (newest first, at most `cap`). Loading never
/// throws and never rewrites the file: a missing or damaged file gives whatever can be read.
public struct AskHistory {
    public static let cap = 200
    public let url: URL

    public init(url: URL? = nil) {
        self.url = url ?? Self.defaultURL(environment: ProcessInfo.processInfo.environment)
    }

    public static func defaultURL(environment: [String: String]) -> URL {
        if let p = environment["MAGPIE_ASK_HISTORY"], !p.isEmpty { return URL(fileURLWithPath: p) }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Magpie/ask-history.json")
    }

    public func load() -> [AskHistoryEntry] {
        guard let data = try? Data(contentsOf: url),
              let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let items = root["entries"] as? [Any] else { return [] }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        var entries: [AskHistoryEntry] = []
        for item in items {
            guard let dict = item as? [String: Any], JSONSerialization.isValidJSONObject(dict),
                  let raw = try? JSONSerialization.data(withJSONObject: dict),
                  var entry = try? decoder.decode(AskHistoryEntry.self, from: raw) else { continue }
            let extra = dict.filter { !AskHistoryEntry.knownKeys.contains($0.key) }
            if !extra.isEmpty { entry.unknownFields = try? JSONSerialization.data(withJSONObject: extra) }
            entries.append(entry)
        }
        return Self.newestFirst(entries)
    }

    static func newestFirst(_ entries: [AskHistoryEntry]) -> [AskHistoryEntry] {
        entries.enumerated()
            .sorted { a, b in a.element.askedAt != b.element.askedAt ? a.element.askedAt > b.element.askedAt : a.offset < b.offset }
            .map { $0.element }
    }

    /// Keeps the `cap` newest, written atomically with owner-only permissions.
    @discardableResult
    public func save(_ entries: [AskHistoryEntry]) -> Bool {
        let kept = Self.newestFirst(entries).prefix(Self.cap)
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        do {
            var items: [[String: Any]] = []
            for entry in kept {
                let data = try encoder.encode(entry)
                guard var dict = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
                if let extra = entry.unknownFields,
                   let more = (try? JSONSerialization.jsonObject(with: extra)) as? [String: Any] {
                    for (k, v) in more where dict[k] == nil { dict[k] = v }
                }
                items.append(dict)
            }
            let root: [String: Any] = ["schema": 1, "entries": items]
            let out = try JSONSerialization.data(withJSONObject: root, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try out.write(to: url, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
            return true
        } catch {
            return false
        }
    }
}
