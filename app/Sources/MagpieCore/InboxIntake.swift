import Foundation

/// One link waiting in Magpie's inbox (`magpie enqueue`, docs/pipeline-contract.md,
/// "Inbox (links from outside)").
public struct InboxEntry: Equatable {
    public let fileURL: URL
    public let input: String
    public let source: String
    public let createdAt: Date?
    /// The knowledge base `magpie enqueue --base` named (its id), or nil: the current one.
    public var kbId: String? = nil
}

/// What one look at the inbox found: the links to queue, oldest first, at most
/// `InboxIntake.perPass`, and the files that can never be read (to delete).
public struct InboxPass: Equatable {
    public var entries: [InboxEntry]
    public var unreadable: [URL]
}

/// Reads the inbox folder. Pure file reading, no AppKit, no queue: `InboxWatcher` in the
/// app feeds what this finds to `JobsStore.enqueueExternal` and deletes the files.
public enum InboxIntake {
    public static let maxBytes = 16 * 1024
    public static let perPass = 50
    static let tmpPrefix = ".tmp-"

    /// `$MAGPIE_INBOX`, else `inbox` beside the pipeline's settings file
    /// (`$MAGPIE_SETTINGS`'s folder, else `~/Library/Application Support/Magpie`).
    public static func defaultFolder(environment: [String: String]) -> URL {
        if let p = environment["MAGPIE_INBOX"], !p.isEmpty {
            return URL(fileURLWithPath: (p as NSString).expandingTildeInPath)
        }
        if let s = environment["MAGPIE_SETTINGS"], !s.isEmpty {
            return URL(fileURLWithPath: (s as NSString).expandingTildeInPath)
                .deletingLastPathComponent().appendingPathComponent("inbox")
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Magpie/inbox")
    }

    public static func scan(folder: URL, fileManager: FileManager = .default) -> InboxPass {
        guard let names = try? fileManager.contentsOfDirectory(atPath: folder.path) else {
            return InboxPass(entries: [], unreadable: [])
        }
        var entries: [InboxEntry] = []
        var unreadable: [URL] = []
        for name in names where name.hasSuffix(".json") && !name.hasPrefix(tmpPrefix) {
            let url = folder.appendingPathComponent(name)
            // lstat: a symbolic link is never followed, a folder is never touched.
            guard let attrs = try? fileManager.attributesOfItem(atPath: url.path),
                  let type = attrs[.type] as? FileAttributeType else { continue }
            if type == .typeSymbolicLink { unreadable.append(url); continue }
            guard type == .typeRegular else { continue }
            let size = (attrs[.size] as? NSNumber)?.intValue ?? Int.max
            guard size <= maxBytes, let data = fileManager.contents(atPath: url.path),
                  let entry = decode(data, fileURL: url) else {
                unreadable.append(url)
                continue
            }
            entries.append(entry)
        }
        entries.sort(by: isOlder)
        return InboxPass(entries: Array(entries.prefix(perPass)),
                         unreadable: unreadable.sorted { $0.lastPathComponent < $1.lastPathComponent })
    }

    /// Tolerant: only `input` (a non-empty string) is required; `schema` is not checked so a
    /// newer writer's extra keys still read; a missing `source` is "unknown".
    static func decode(_ data: Data, fileURL: URL) -> InboxEntry? {
        guard data.count <= maxBytes,
              let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let raw = root["input"] as? String else { return nil }
        let input = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !input.isEmpty else { return nil }
        let source = (root["source"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "unknown"
        let created = (root["created_at"] as? String).flatMap(parseDate)
        var entry = InboxEntry(fileURL: fileURL, input: input, source: source, createdAt: created)
        entry.kbId = (root["kb"] as? String).flatMap(validBaseId)
        return entry
    }

    /// A base id has the pipeline's own shape (`^[a-z0-9][a-z0-9-]{0,39}$`); anything else is
    /// ignored, so the link goes to the current base rather than failing.
    static func validBaseId(_ text: String) -> String? {
        let allowed = Set("abcdefghijklmnopqrstuvwxyz0123456789-")
        guard (1...40).contains(text.count), let first = text.first, first != "-",
              text.allSatisfy({ allowed.contains($0) }) else { return nil }
        return text
    }

    static func parseDate(_ text: String) -> Date? {
        let plain = ISO8601DateFormatter()
        if let d = plain.date(from: text) { return d }
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return fractional.date(from: text)
    }

    /// Oldest first by `created_at` (an entry without one counts as oldest), then by file name.
    static func isOlder(_ a: InboxEntry, _ b: InboxEntry) -> Bool {
        let da = a.createdAt ?? .distantPast, db = b.createdAt ?? .distantPast
        if da != db { return da < db }
        return a.fileURL.lastPathComponent < b.fileURL.lastPathComponent
    }

    /// One pass: hand each entry to `feed` in order and delete its file afterwards; delete
    /// the unreadable files too. Returns how many were fed and how many were discarded.
    @discardableResult
    public static func drain(folder: URL, fileManager: FileManager = .default,
                             feed: (InboxEntry) -> Void) -> (fed: Int, discarded: Int) {
        let pass = scan(folder: folder, fileManager: fileManager)
        for entry in pass.entries {
            feed(entry)
            try? fileManager.removeItem(at: entry.fileURL)
        }
        for url in pass.unreadable {
            Analytics.track("inbox_link_received", ["outcome": "unreadable", "source": "unknown"])
            try? fileManager.removeItem(at: url)
        }
        return (pass.entries.count, pass.unreadable.count)
    }
}
