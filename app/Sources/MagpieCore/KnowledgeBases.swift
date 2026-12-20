import Foundation

/// One topic of a knowledge base, as `magpie kb list --json` gives it.
public struct KnowledgeBaseTopic: Equatable, Hashable {
    public var slug: String
    public var name: String
    public var description: String

    public init(slug: String, name: String, description: String = "") {
        self.slug = slug
        self.name = name
        self.description = description
    }
}

/// One knowledge base: AI Corporate (the built-in one, the `kb_dir` folder) or one the person added.
public struct KnowledgeBase: Equatable, Identifiable, Hashable {
    public static let builtinID = "ai-corporate"
    public static let builtinName = "AI Corporate"

    public var id: String
    public var name: String
    public var path: String
    public var about: String
    public var topics: [KnowledgeBaseTopic]
    public var builtin: Bool
    public var exists: Bool

    public init(id: String, name: String, path: String, about: String = "", topics: [KnowledgeBaseTopic] = [],
                builtin: Bool = false, exists: Bool = true) {
        self.id = id
        self.name = name
        self.path = path
        self.about = about
        self.topics = topics
        self.builtin = builtin
        self.exists = exists
    }

    /// The folder with `~` expanded.
    public var url: URL { URL(fileURLWithPath: (path as NSString).expandingTildeInPath) }
}

/// Every knowledge base and the current one, decoded tolerantly from `magpie kb list --json`.
/// A missing or broken answer is one AI Corporate entry, so the panel always has a name to show.
public struct KnowledgeBaseList: Equatable {
    public var current: String
    public var bases: [KnowledgeBase]
    /// True only for a real `kb list` answer. The fallback (not loaded yet, or the command
    /// failed) does not know the current base, so a job queued then names none.
    public var loaded: Bool

    public init(current: String, bases: [KnowledgeBase], loaded: Bool = true) {
        self.current = current
        self.bases = bases
        self.loaded = loaded
    }

    public static func fallback(kbDir: String = MagpieSettings.defaultKbDir) -> KnowledgeBaseList {
        KnowledgeBaseList(current: KnowledgeBase.builtinID, bases: [
            KnowledgeBase(id: KnowledgeBase.builtinID, name: KnowledgeBase.builtinName, path: kbDir, builtin: true),
        ], loaded: false)
    }

    public var count: Int { bases.count }

    /// The base new links go into; never nil (the first listed when the current id is unknown).
    public var currentBase: KnowledgeBase {
        bases.first(where: { $0.id == current }) ?? bases.first
            ?? KnowledgeBaseList.fallback().bases[0]
    }

    public func base(id: String?) -> KnowledgeBase? {
        guard let id else { return nil }
        return bases.first(where: { $0.id == id })
    }

    /// The name to show for a job's base. A job with no id was queued before knowledge bases
    /// existed, so into AI Corporate; nil for one since unlisted.
    public func name(for id: String?) -> String? {
        base(id: id ?? KnowledgeBase.builtinID)?.name
    }

    public static func decode(_ data: Data, kbDir: String = MagpieSettings.defaultKbDir) -> KnowledgeBaseList {
        guard let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let raw = object["bases"] as? [Any] else { return fallback(kbDir: kbDir) }
        var bases: [KnowledgeBase] = []
        for item in raw {
            guard let d = item as? [String: Any],
                  let id = (d["id"] as? String).flatMap({ $0.isEmpty ? nil : $0 }),
                  let name = (d["name"] as? String).flatMap({ $0.trimmingCharacters(in: .whitespaces).isEmpty ? nil : $0 }),
                  let path = (d["path"] as? String).flatMap({ $0.isEmpty ? nil : $0 }),
                  !bases.contains(where: { $0.id == id }) else { continue }
            let topics: [KnowledgeBaseTopic] = ((d["topics"] as? [Any]) ?? []).compactMap { t in
                guard let t = t as? [String: Any], let slug = t["slug"] as? String, !slug.isEmpty else { return nil }
                return KnowledgeBaseTopic(slug: slug, name: (t["name"] as? String) ?? slug,
                                          description: (t["description"] as? String) ?? "")
            }
            bases.append(KnowledgeBase(id: id, name: name, path: path, about: (d["about"] as? String) ?? "",
                                       topics: topics, builtin: (d["builtin"] as? Bool) ?? (id == KnowledgeBase.builtinID),
                                       exists: (d["exists"] as? Bool) ?? true))
        }
        guard !bases.isEmpty else { return fallback(kbDir: kbDir) }
        let wanted = (object["current"] as? String) ?? KnowledgeBase.builtinID
        let current = bases.contains(where: { $0.id == wanted }) ? wanted
            : (bases.first(where: { $0.builtin }) ?? bases[0]).id
        return KnowledgeBaseList(current: current, bases: bases)
    }
}

/// The argument lists of `magpie kb ...`. Every value rides as `--flag=value` and names after
/// `--`, so text starting with a dash is never read as an option.
public enum KnowledgeBaseArguments {
    public static let list = ["kb", "list", "--json"]

    public static func use(id: String) -> [String] { ["kb", "use", "--json", "--", id] }

    public static func add(name: String, path: String?, about: String, topics: [String]) -> [String] {
        var a = ["kb", "add", "--json"]
        if let path, !path.isEmpty { a.append("--path=\(path)") }
        if !about.isEmpty { a.append("--about=\(about)") }
        a += topics.map { "--topic=\($0)" }
        return a + ["--", name]
    }

    public static func rename(id: String, name: String) -> [String] { ["kb", "rename", "--json", "--", id, name] }

    public static func edit(id: String, about: String?, topics: [String]?, path: String?) -> [String] {
        var a = ["kb", "edit", "--json"]
        if let about { a.append("--about=\(about)") }
        if let topics { a += topics.map { "--topic=\($0)" } }
        if let path { a.append("--path=\(path)") }
        return a + ["--", id]
    }

    public static func remove(id: String) -> [String] { ["kb", "remove", "--json", "--", id] }

    /// The topics an edit sends: an emptied list becomes the one topic "General", because
    /// `kb edit` without `--topic` would leave the old topics in place.
    public static func editTopics(_ names: [String]) -> [String] { names.isEmpty ? ["General"] : names }

    /// Topic names typed one per line: blank lines dropped, each line trimmed.
    public static func topicLines(_ text: String) -> [String] {
        text.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
    }
}
