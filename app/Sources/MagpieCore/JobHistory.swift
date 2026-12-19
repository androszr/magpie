import Foundation

/// The last few jobs, kept between launches. Loading never throws: a missing, old or
/// damaged file gives whatever can be read.
public struct JobHistory {
    public static let cap = 10
    public let url: URL

    public init(url: URL? = nil) {
        self.url = url ?? Self.defaultURL(environment: ProcessInfo.processInfo.environment)
    }

    public static func defaultURL(environment: [String: String]) -> URL {
        if let p = environment["MAGPIE_APP_HISTORY"], !p.isEmpty { return URL(fileURLWithPath: p) }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Magpie/app-history.json")
    }

    public func load() -> [Job] {
        guard let data = try? Data(contentsOf: url),
              let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let items = root["jobs"] as? [Any] else { return [] }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        var jobs: [Job] = []
        for item in items {
            guard JSONSerialization.isValidJSONObject(item),
                  let raw = try? JSONSerialization.data(withJSONObject: item),
                  var job = try? decoder.decode(Job.self, from: raw) else { continue }
            if !job.state.isTerminal { job.state = .failed(reason: .interrupted) }
            jobs.append(job)
        }
        return jobs
    }

    /// Keeps the 10 newest, written atomically. Returns false when it could not write.
    @discardableResult
    public func save(_ jobs: [Job]) -> Bool {
        let newest = jobs.enumerated()
            .sorted { a, b in a.element.createdAt != b.element.createdAt ? a.element.createdAt > b.element.createdAt : a.offset < b.offset }
            .prefix(Self.cap).map { $0.element }
        struct File: Encodable { let schema = 1; let jobs: [Job] }
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        do {
            let data = try encoder.encode(File(jobs: Array(newest)))
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try data.write(to: url, options: .atomic)
            return true
        } catch {
            return false
        }
    }
}
